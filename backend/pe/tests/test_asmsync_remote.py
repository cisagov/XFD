"""Tests for the remote ASM Sync orchestration step."""

# Standard Python Libraries
from contextlib import ExitStack
import ipaddress
import os
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import MagicMock, call, patch

PE_SOURCE_PATH = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(PE_SOURCE_PATH))
os.environ.setdefault("PE_DB_NAME", "test_pe")
os.environ.setdefault("PE_DB_USERNAME", "test_user")
os.environ.setdefault("PE_DB_PASSWORD", "_".join(("test", "value")))
os.environ.setdefault("DATABASE_NAME", "test_cyhy")
os.environ.setdefault("DATABASE_USER", "test_user")
os.environ.setdefault("DATABASE_PASSWORD", "_".join(("test", "value")))
os.environ.setdefault("WHOIS_XML_KEY", "test-key")
# Third-Party Libraries
import pandas as pd

with (
    patch("logging.basicConfig"),
    patch("logging.handlers.RotatingFileHandler"),
):
    # Third-Party Libraries
    from pe_asm.remote_step import asm_sync_remote, asm_sync_remote_query
    from pe_asm.remote_step.asm_sync_remote_helpers import (
        enum_subs_from_ips,
        enum_subs_from_roots,
        import_cyhy_from_s3,
        shodan_dedupe,
        upsert_cyhy_cidrs,
    )


class DecryptStringTests(unittest.TestCase):
    """Verify encrypted organization passwords can be recovered safely."""

    @staticmethod
    def encrypt_test_value(value, passphrase):
        """Create ciphertext compatible with the production decryption helper."""
        key = import_cyhy_from_s3.base64.urlsafe_b64encode(
            import_cyhy_from_s3.hashlib.sha256(passphrase.encode("utf-8")).digest()
        )
        return (
            import_cyhy_from_s3.Fernet(key)
            .encrypt(value.encode("utf-8"))
            .decode("utf-8")
        )

    def test_decrypts_value_with_matching_passphrase(self):
        """Decrypt ciphertext created with the matching passphrase."""
        passphrase = "_".join(("test", "passphrase"))
        encrypted_value = self.encrypt_test_value("organization-password", passphrase)

        result = import_cyhy_from_s3.decrypt_string(encrypted_value, passphrase)

        self.assertEqual(result, "organization-password")

    def test_rejects_incorrect_passphrase(self):
        """Raise a controlled error when authentication fails."""
        encrypted_value = self.encrypt_test_value(
            "organization-password", "correct-passphrase"
        )

        with self.assertRaisesRegex(ValueError, "Decryption failed"):
            import_cyhy_from_s3.decrypt_string(encrypted_value, "incorrect-passphrase")


class ImportCyhyFromS3Tests(unittest.TestCase):
    """Verify imported organization passwords are decrypted before insertion."""

    def test_decrypts_organization_passwords_before_insert(self):
        """Replace encrypted dataframe values before calling the database importer."""
        organizations_dataframe = pd.DataFrame(
            {
                "county_fips": [None, "001"],
                "password": ["encrypted-one", "encrypted-two"],
            }
        )
        assets_dataframe = pd.DataFrame()
        contacts_dataframe = pd.DataFrame()
        child_parent_dataframe = pd.DataFrame(
            {"child": ["CHILD"], "parent": ["PARENT"]}
        )
        sectors_info_dataframe = pd.DataFrame(
            {"children": ["[]"], "password": ["sector-password"]}
        )
        sectors_dataframe = pd.DataFrame({"sectors": ["SECTOR"]})
        dataframes = [
            organizations_dataframe,
            assets_dataframe,
            contacts_dataframe,
            child_parent_dataframe,
            sectors_info_dataframe,
            sectors_dataframe,
        ]
        connection = MagicMock(name="connection")

        with (
            patch.object(import_cyhy_from_s3.Path, "mkdir"),
            patch.object(import_cyhy_from_s3, "download_cyhy_data_from_s3"),
            patch.object(
                import_cyhy_from_s3.pd,
                "read_csv",
                side_effect=dataframes,
            ),
            patch.object(
                import_cyhy_from_s3,
                "decrypt_string",
                side_effect=lambda value, passphrase: "decrypted:{}:{}".format(
                    passphrase, value
                ),
            ) as decrypt_mock,
            patch.object(import_cyhy_from_s3, "connect", return_value=connection),
            patch.object(import_cyhy_from_s3, "insert_all_cyhy_data") as insert_mock,
            patch.object(
                import_cyhy_from_s3, "identify_org_asset_changes"
            ) as changes_mock,
            patch.object(import_cyhy_from_s3.boto3, "client"),
            patch.dict(
                os.environ,
                {
                    "PE_S3_BUCKET": "reports-bucket",
                    "PE_DB_PASSWORD_KEY": "decryption-passphrase",
                },
                clear=False,
            ),
        ):
            import_cyhy_from_s3.import_cyhy_from_s3()

        self.assertEqual(
            decrypt_mock.call_args_list,
            [
                call("encrypted-one", "decryption-passphrase"),
                call("encrypted-two", "decryption-passphrase"),
            ],
        )
        self.assertEqual(
            organizations_dataframe["password"].tolist(),
            [
                "decrypted:decryption-passphrase:encrypted-one",
                "decrypted:decryption-passphrase:encrypted-two",
            ],
        )
        insert_mock.assert_called_once_with(
            connection,
            assets_dataframe,
            {"CHILD": "PARENT"},
            contacts_dataframe,
            organizations_dataframe,
            sectors_info_dataframe.to_dict(orient="records"),
            ["SECTOR"],
        )
        changes_mock.assert_called_once_with(connection)


class RunAsmSyncRemoteTests(unittest.TestCase):
    """Verify organization selection and the per-organization sync workflow."""

    def setUp(self):
        """Create organizations representing report, demo, and explicit selections."""
        self.organizations = [
            {
                "organizations_uid": "uid-c",
                "cyhy_db_name": "C_ORG",
                "name": "C Organization",
                "agency_type": "Federal",
                "report_on": True,
                "demo": False,
            },
            {
                "organizations_uid": "uid-b",
                "cyhy_db_name": "B_DEMO",
                "name": "B Demo Organization",
                "agency_type": "Demo",
                "report_on": False,
                "demo": True,
            },
            {
                "organizations_uid": "uid-a",
                "cyhy_db_name": "A_ORG",
                "name": "A Organization",
                "agency_type": "Federal",
                "report_on": True,
                "demo": False,
            },
        ]
        self.workflow_names = [
            "upsert_cyhy_cidrs",
            "update_cidrs_status",
            "enum_subs_from_roots",
            "enum_subs_from_ips",
            "update_ips_status",
            "update_subs_status",
            "update_ips_subs_status",
            "update_subs_identified",
            "shodan_dedupe",
        ]

    def run_with_mocks(self, orgs_argument):
        """Run the remote workflow with database and enumeration calls mocked."""
        with ExitStack() as stack:
            get_orgs_mock = stack.enter_context(
                patch.object(
                    asm_sync_remote,
                    "get_orgs",
                    return_value=self.organizations,
                )
            )
            workflow_mocks = {
                name: stack.enter_context(patch.object(asm_sync_remote, name))
                for name in self.workflow_names
            }
            stack.enter_context(
                patch.object(asm_sync_remote.time, "time", return_value=100.0)
            )

            result = asm_sync_remote.run_asm_sync_remote(orgs_argument)

        get_orgs_mock.assert_called_once_with()
        self.assertIsNone(result)
        return workflow_mocks

    @staticmethod
    def dataframe_org_names(mock_function):
        """Return organization names passed in one-row dataframe arguments."""
        return [
            invocation.args[0].iloc[0]["cyhy_db_name"]
            for invocation in mock_function.call_args_list
        ]

    def assert_dataframe_workflow_orgs(self, workflow_mocks, expected_names):
        """Verify dataframe-based workflow helpers received selected orgs in order."""
        dataframe_helpers = [
            "upsert_cyhy_cidrs",
            "enum_subs_from_roots",
            "enum_subs_from_ips",
            "shodan_dedupe",
        ]
        for helper_name in dataframe_helpers:
            with self.subTest(helper=helper_name):
                self.assertEqual(
                    self.dataframe_org_names(workflow_mocks[helper_name]),
                    expected_names,
                )

    def assert_uid_workflow_calls(self, workflow_mocks, expected_uids):
        """Verify status helpers received one organization UID list per org."""
        uid_helpers = [
            "update_cidrs_status",
            "update_ips_status",
            "update_subs_status",
            "update_ips_subs_status",
            "update_subs_identified",
        ]
        expected_calls = [
            call([organization_uid]) for organization_uid in expected_uids
        ]
        for helper_name in uid_helpers:
            with self.subTest(helper=helper_name):
                self.assertEqual(
                    workflow_mocks[helper_name].call_args_list,
                    expected_calls,
                )

    def test_all_selects_reportable_organizations_in_sorted_order(self):
        """Process only report_on organizations and sort them by CyHy name."""
        workflow_mocks = self.run_with_mocks("all")

        self.assert_dataframe_workflow_orgs(
            workflow_mocks,
            ["A_ORG", "C_ORG"],
        )
        self.assert_uid_workflow_calls(
            workflow_mocks,
            ["uid-a", "uid-c"],
        )

    def test_demo_selects_only_demo_organizations(self):
        """Process organizations marked as demos for the DEMO shortcut."""
        workflow_mocks = self.run_with_mocks("DEMO")

        self.assert_dataframe_workflow_orgs(workflow_mocks, ["B_DEMO"])
        self.assert_uid_workflow_calls(workflow_mocks, ["uid-b"])

    def test_explicit_org_list_filters_and_sorts_requested_orgs(self):
        """Process only comma-separated organization names requested by the caller."""
        workflow_mocks = self.run_with_mocks("C_ORG,A_ORG")

        self.assert_dataframe_workflow_orgs(
            workflow_mocks,
            ["A_ORG", "C_ORG"],
        )
        self.assert_uid_workflow_calls(
            workflow_mocks,
            ["uid-a", "uid-c"],
        )

    def test_each_dataframe_contains_only_required_columns(self):
        """Pass a stable four-column organization dataframe to enumeration helpers."""
        workflow_mocks = self.run_with_mocks("A_ORG")

        dataframe = workflow_mocks["upsert_cyhy_cidrs"].call_args.args[0]
        pd.testing.assert_frame_equal(
            dataframe.reset_index(drop=True),
            pd.DataFrame(
                [
                    {
                        "organizations_uid": "uid-a",
                        "cyhy_db_name": "A_ORG",
                        "name": "A Organization",
                        "agency_type": "Federal",
                    }
                ]
            ),
        )


class EnumSubsFromIpsTests(unittest.TestCase):
    """Verify reverse DNS enumeration and IP chunk processing."""

    @patch.object(enum_subs_from_ips, "whoisxml_reverse_endpoint")
    @patch.object(enum_subs_from_ips, "upsert_ips")
    def test_reverse_lookup_returns_latest_whoisxml_domains(
        self,
        upsert_mock,
        endpoint_mock,
    ):
        """Return domains from the most recent WhoisXML observation."""
        endpoint_mock.return_value = {
            "result": {
                "records": [
                    {
                        "date": "2026-01-01",
                        "domains": [
                            {"domain": "old.example.gov"},
                        ],
                    },
                    {
                        "date": "2026-02-01",
                        "domains": [
                            {"domain": "host.example.co.uk"},
                            {"domain": "mail.example.gov"},
                        ],
                    },
                ]
            }
        }
        ip_object = {"ip": "192.0.2.1", "ip_hash": "hash"}

        domains, failures = enum_subs_from_ips.reverseLookup(
            ip_object,
            [],
            "Thread 1",
        )

        self.assertCountEqual(
            domains,
            [
                {
                    "sub_domain": "host.example.co.uk",
                    "root": "example.co.uk",
                },
                {
                    "sub_domain": "mail.example.gov",
                    "root": "example.gov",
                },
            ],
        )
        self.assertEqual(failures, [])
        endpoint_mock.assert_called_once_with("192.0.2.1", "Thread 1")
        upsert_mock.assert_called_once_with(ip_object)

    @patch.object(enum_subs_from_ips, "whoisxml_reverse_endpoint")
    @patch.object(enum_subs_from_ips, "upsert_ips")
    def test_reverse_lookup_handles_empty_records(
        self,
        upsert_mock,
        endpoint_mock,
    ):
        """Treat an empty records list as a valid zero-result response."""
        endpoint_mock.return_value = {
            "result": {
                "records": [],
            }
        }

        domains, failures = enum_subs_from_ips.reverseLookup(
            {"ip": "192.0.2.2"},
            [],
            "Thread 2",
        )

        self.assertEqual(domains, [])
        self.assertEqual(failures, [])
        upsert_mock.assert_not_called()

    @patch.object(enum_subs_from_ips, "whoisxml_reverse_endpoint")
    @patch.object(enum_subs_from_ips, "upsert_ips")
    def test_reverse_lookup_records_api_failure(
        self,
        upsert_mock,
        endpoint_mock,
    ):
        """Record an IP when the WhoisXML request fails."""
        endpoint_mock.return_value = None

        domains, failures = enum_subs_from_ips.reverseLookup(
            {"ip": "192.0.2.3"},
            [],
            "Thread 3",
        )

        self.assertEqual(domains, [])
        self.assertEqual(failures, ["192.0.2.3"])
        upsert_mock.assert_not_called()

    @patch.object(enum_subs_from_ips, "whoisxml_reverse_endpoint")
    @patch.object(enum_subs_from_ips, "upsert_ips")
    def test_reverse_lookup_combines_latest_date_records(
        self,
        upsert_mock,
        endpoint_mock,
    ):
        """Include domains from every record sharing the latest date."""
        endpoint_mock.return_value = {
            "result": {
                "records": [
                    {
                        "date": "2026-01-01",
                        "domains": [{"domain": "old.example.gov"}],
                    },
                    {
                        "date": "2026-02-01",
                        "domains": [{"domain": "one.example.gov"}],
                    },
                    {
                        "date": "2026-02-01",
                        "domains": [{"domain": "two.example.gov"}],
                    },
                ]
            }
        }
        ip_object = {"ip": "192.0.2.4", "ip_hash": "hash"}

        domains, failures = enum_subs_from_ips.reverseLookup(
            ip_object,
            [],
            "Thread 4",
        )

        self.assertCountEqual(
            domains,
            [
                {
                    "sub_domain": "one.example.gov",
                    "root": "example.gov",
                },
                {
                    "sub_domain": "two.example.gov",
                    "root": "example.gov",
                },
            ],
        )
        self.assertEqual(failures, [])
        upsert_mock.assert_called_once_with(ip_object)

    @patch.object(enum_subs_from_ips, "whoisxml_reverse_endpoint")
    @patch.object(enum_subs_from_ips, "upsert_ips")
    def test_reverse_lookup_filters_wildcard_domains(
        self,
        upsert_mock,
        endpoint_mock,
    ):
        """Exclude confirmed wildcard domains while retaining false and null."""
        endpoint_mock.return_value = {
            "result": {
                "records": [
                    {
                        "date": "2026-01-01",
                        "domains": [
                            {
                                "domain": "wildcard.example.gov",
                                "wildcard": True,
                            },
                            {
                                "domain": "explicit.example.gov",
                                "wildcard": False,
                            },
                            {
                                "domain": "unchecked.example.gov",
                                "wildcard": None,
                            },
                        ],
                    }
                ]
            }
        }
        ip_object = {
            "ip": "192.0.2.1",
            "ip_hash": "hash",
        }

        domains, failures = enum_subs_from_ips.reverseLookup(
            ip_object,
            [],
            "Thread 1",
        )

        self.assertCountEqual(
            domains,
            [
                {
                    "sub_domain": "explicit.example.gov",
                    "root": "example.gov",
                },
                {
                    "sub_domain": "unchecked.example.gov",
                    "root": "example.gov",
                },
            ],
        )
        self.assertEqual(failures, [])
        upsert_mock.assert_called_once_with(ip_object)

    @patch.object(enum_subs_from_ips, "whoisxml_reverse_endpoint")
    @patch.object(enum_subs_from_ips, "upsert_ips")
    def test_reverse_lookup_skips_malformed_domain_entries(
        self,
        upsert_mock,
        endpoint_mock,
    ):
        """Skip malformed nested WhoisXML domain entries."""
        endpoint_mock.return_value = {
            "result": {
                "records": [
                    {
                        "date": "2026-01-01",
                        "domains": [
                            None,
                            "not-a-domain-object",
                            {"domain": None, "wildcard": False},
                            {"domain": ["example.gov"], "wildcard": False},
                            {"domain": 123, "wildcard": False},
                            {
                                "domain": "valid.example.gov",
                                "wildcard": False,
                            },
                        ],
                    }
                ]
            }
        }
        ip_object = {
            "ip": "192.0.2.1",
            "ip_hash": "hash",
        }

        domains, failures = enum_subs_from_ips.reverseLookup(
            ip_object,
            [],
            "Thread 1",
        )

        self.assertEqual(
            domains,
            [
                {
                    "sub_domain": "valid.example.gov",
                    "root": "example.gov",
                }
            ],
        )
        self.assertEqual(failures, [])
        upsert_mock.assert_called_once_with(ip_object)

    @patch.object(enum_subs_from_ips, "limit_lookup_rate")
    @patch.object(enum_subs_from_ips.requests, "post")
    def test_whoisxml_endpoint_returns_successful_response(
        self,
        post_mock,
        rate_mock,
    ):
        """Return parsed JSON from a successful WhoisXML request."""
        response = MagicMock(status_code=200)
        response.json.return_value = {
            "result": {
                "count": 0,
                "records": [],
            }
        }
        post_mock.return_value = response

        result = enum_subs_from_ips.whoisxml_reverse_endpoint(
            "192.0.2.1",
            "Thread 1",
        )

        self.assertEqual(result, response.json.return_value)
        rate_mock.assert_called_once_with()
        post_mock.assert_called_once_with(
            "https://dns-history.whoisxmlapi.com/api/v1",
            json={
                "apiKey": "test-key",
                "searchType": "reverse",
                "recordType": "a",
                "ipAddress": "192.0.2.1",
            },
            timeout=(
                enum_subs_from_ips.WHOISXML_CONNECT_TIMEOUT,
                enum_subs_from_ips.WHOISXML_READ_TIMEOUT,
            ),
        )

    @patch.object(enum_subs_from_ips.time, "sleep")
    @patch.object(enum_subs_from_ips, "limit_lookup_rate")
    @patch.object(enum_subs_from_ips.requests, "post")
    def test_whoisxml_endpoint_retries_temporary_failure(
        self,
        post_mock,
        rate_mock,
        sleep_mock,
    ):
        """Retry a temporary API failure and return the later success."""
        failed_response = MagicMock(status_code=429)
        successful_response = MagicMock(status_code=200)
        successful_response.json.return_value = {
            "result": {
                "count": 0,
                "records": [],
            }
        }
        post_mock.side_effect = [
            failed_response,
            successful_response,
        ]

        result = enum_subs_from_ips.whoisxml_reverse_endpoint(
            "192.0.2.1",
            "Thread 1",
        )

        self.assertEqual(result, successful_response.json.return_value)
        self.assertEqual(post_mock.call_count, 2)
        self.assertEqual(rate_mock.call_count, 2)
        sleep_mock.assert_called_once_with(1)

    @patch.object(enum_subs_from_ips.time, "sleep")
    @patch.object(enum_subs_from_ips, "limit_lookup_rate")
    @patch.object(enum_subs_from_ips.requests, "post")
    def test_whoisxml_endpoint_does_not_retry_permanent_failure(
        self,
        post_mock,
        rate_mock,
        sleep_mock,
    ):
        """Raise immediately without retrying authentication failures."""
        post_mock.return_value = MagicMock(status_code=401)

        with self.assertRaisesRegex(
            PermissionError,
            r"WhoisXML authent./authoriz. failed: HTTP 401",
        ):
            enum_subs_from_ips.whoisxml_reverse_endpoint(
                "192.0.2.1",
                "Thread 1",
            )

        post_mock.assert_called_once()
        rate_mock.assert_called_once_with()
        sleep_mock.assert_not_called()

    def test_whoisxml_endpoint_requires_api_key(self):
        """Fail immediately when the WhoisXML API key is missing."""
        with patch.dict(
            os.environ,
            {"WHOIS_XML_KEY": ""},
            clear=False,
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "Missing required environment variable: WHOIS_XML_KEY",
            ):
                enum_subs_from_ips.whoisxml_reverse_endpoint(
                    "192.0.2.1",
                    "Thread 1",
                )

    @patch.object(enum_subs_from_ips, "limit_lookup_rate")
    @patch.object(enum_subs_from_ips.requests, "post")
    def test_whoisxml_reverse_endpoint_retrieves_all_pages(
        self,
        post_mock,
        rate_mock,
    ):
        """Combine records from every WhoisXML response page."""
        first_response = MagicMock(status_code=200)
        first_response.json.return_value = {
            "result": {
                "count": 2,
                "records": [
                    {
                        "date": "2026-01-01",
                        "domains": [{"domain": "first.example.gov"}],
                    }
                ],
                "after": {
                    "date": "2026-01-01",
                    "domain": "first.example.gov",
                },
            }
        }

        second_response = MagicMock(status_code=200)
        second_response.json.return_value = {
            "result": {
                "count": 1,
                "records": [
                    {
                        "date": "2026-02-01",
                        "domains": [{"domain": "second.example.gov"}],
                    }
                ],
            }
        }

        post_mock.side_effect = [first_response, second_response]

        result = enum_subs_from_ips.whoisxml_reverse_endpoint(
            "192.0.2.1",
            "Thread 1",
        )

        self.assertEqual(len(result["result"]["records"]), 2)
        self.assertEqual(post_mock.call_count, 2)
        self.assertEqual(rate_mock.call_count, 2)
        self.assertEqual(
            post_mock.call_args_list[1].kwargs["json"]["after"],
            {
                "date": "2026-01-01",
                "domain": "first.example.gov",
            },
        )

    @patch.object(enum_subs_from_ips, "reverseLookup")
    def test_link_domain_from_ip_links_each_found_domain(self, reverse_mock):
        """Call the link procedure for every reverse-lookup domain."""
        reverse_mock.return_value = (
            [
                {"sub_domain": "one.example.gov", "root": "example.gov"},
                {"sub_domain": "two.example.gov", "root": "example.gov"},
            ],
            [],
        )
        connection = MagicMock()
        cursor = connection.cursor.return_value
        ip_object = {"ip": "192.0.2.1", "ip_hash": "hash"}

        domains = enum_subs_from_ips.link_domain_from_ip(
            ip_object,
            "org-uid",
            "WhoisXML",
            [],
            connection,
            "Thread 1",
        )

        self.assertEqual(len(domains), 2)
        self.assertEqual(cursor.callproc.call_count, 2)
        self.assertEqual(connection.commit.call_count, 2)
        self.assertEqual(cursor.close.call_count, 2)

    @patch.object(enum_subs_from_ips, "link_domain_from_ip")
    @patch.object(enum_subs_from_ips, "connect")
    def test_run_ip_chunk_processes_rows_and_closes_connection(
        self,
        connect_mock,
        link_mock,
    ):
        """Pass every IP row to the linking helper using one connection."""
        connection = connect_mock.return_value
        failed_ips = []
        worker_errors = []
        stop_event = threading.Event()
        ips = pd.DataFrame(
            [
                {"ip": "192.0.2.1", "ip_hash": "hash-1"},
                {"ip": "192.0.2.2", "ip_hash": "hash-2"},
            ]
        )

        enum_subs_from_ips.run_ip_chunk(
            "ORG",
            "org-uid",
            ips,
            "Thread 1",
            failed_ips,
            worker_errors,
            stop_event,
        )

        self.assertEqual(link_mock.call_count, 2)
        for invocation in link_mock.call_args_list:
            self.assertEqual(
                invocation.args[1:3],
                ("org-uid", "WhoisXML"),
            )
            self.assertIs(invocation.args[3], failed_ips)
            self.assertIs(invocation.args[4], connection)

        self.assertEqual(worker_errors, [])
        self.assertFalse(stop_event.is_set())
        connection.close.assert_called_once_with()

    @patch.object(enum_subs_from_ips, "link_domain_from_ip")
    @patch.object(enum_subs_from_ips, "connect")
    def test_run_ip_chunk_stops_on_authentication_failure(
        self,
        connect_mock,
        link_mock,
    ):
        """Stop workers and propagate WhoisXML authentication failures."""
        connection = connect_mock.return_value
        authentication_error = PermissionError(
            "WhoisXML authentication/authorization failed: HTTP 401"
        )
        link_mock.side_effect = authentication_error

        ips = pd.DataFrame(
            [
                {"ip": "192.0.2.1"},
                {"ip": "192.0.2.2"},
            ]
        )
        failed_ips = []
        worker_errors = []
        stop_event = threading.Event()

        enum_subs_from_ips.run_ip_chunk(
            "ORG",
            "org-uid",
            ips,
            "Thread 1",
            failed_ips,
            worker_errors,
            stop_event,
        )

        link_mock.assert_called_once()
        self.assertEqual(worker_errors, [authentication_error])
        self.assertTrue(stop_event.is_set())
        connection.close.assert_called_once_with()

    @patch.object(enum_subs_from_ips, "link_domain_from_ip")
    @patch.object(enum_subs_from_ips, "connect")
    def test_run_ip_chunk_propagates_unexpected_worker_failure(
        self,
        connect_mock,
        link_mock,
    ):
        """Capture unexpected exceptions raised inside a worker thread."""
        connection = connect_mock.return_value
        worker_error = RuntimeError("Database operation failed")
        link_mock.side_effect = worker_error

        ips = pd.DataFrame([{"ip": "192.0.2.1"}])
        failed_ips = []
        worker_errors = []
        stop_event = threading.Event()

        enum_subs_from_ips.run_ip_chunk(
            "ORG",
            "org-uid",
            ips,
            "Thread 1",
            failed_ips,
            worker_errors,
            stop_event,
        )

        self.assertEqual(worker_errors, [worker_error])
        self.assertTrue(stop_event.is_set())
        connection.close.assert_called_once_with()

    @patch.object(enum_subs_from_ips.threading, "Thread")
    @patch.object(enum_subs_from_ips, "query_cidrs_by_org")
    def test_enum_subs_propagates_worker_failure(
        self,
        query_mock,
        thread_mock,
    ):
        """Raise after a worker reports an unexpected exception."""
        query_mock.return_value = pd.DataFrame(
            [{"network": "192.0.2.0/30", "cidr_uid": "cidr-uid"}]
        )
        organizations = pd.DataFrame(
            [{"organizations_uid": "org-uid", "cyhy_db_name": "ORG"}]
        )

        added_error = False

        def create_thread(*args, **kwargs):
            nonlocal added_error
            thread = MagicMock()
            worker_arguments = kwargs["args"]

            def start():
                nonlocal added_error
                if not added_error:
                    worker_arguments[5].append(RuntimeError("Worker database failure"))
                    worker_arguments[6].set()
                    added_error = True

            thread.start.side_effect = start
            return thread

        thread_mock.side_effect = create_thread

        with self.assertRaisesRegex(
            RuntimeError,
            "Worker failed while performing WhoisXML lookups for ORG",
        ):
            enum_subs_from_ips.enum_subs_from_ips(organizations)

    @patch.object(enum_subs_from_ips.threading, "Thread")
    @patch.object(enum_subs_from_ips, "query_cidrs_by_org")
    def test_enum_subs_propagates_accumulated_lookup_failures(
        self,
        query_mock,
        thread_mock,
    ):
        """Raise when every WhoisXML lookup for an org fails."""
        query_mock.return_value = pd.DataFrame(
            [{"network": "192.0.2.0/30", "cidr_uid": "cidr-uid"}]
        )
        organizations = pd.DataFrame(
            [{"organizations_uid": "org-uid", "cyhy_db_name": "ORG"}]
        )

        def create_thread(*args, **kwargs):
            thread = MagicMock()
            worker_arguments = kwargs["args"]
            ips_chunk = worker_arguments[2]
            failed_ips = worker_arguments[4]

            def start():
                failed_ips.extend(ips_chunk["ip"].tolist())

            thread.start.side_effect = start
            return thread

        thread_mock.side_effect = create_thread

        with self.assertRaisesRegex(
            RuntimeError,
            r"All 2 WhoisXML lookups failed for ORG",
        ):
            enum_subs_from_ips.enum_subs_from_ips(organizations)

    @patch.object(enum_subs_from_ips.threading, "Thread")
    @patch.object(enum_subs_from_ips, "query_cidrs_by_org")
    def test_enum_subs_builds_ip_rows_and_runs_ten_threads(
        self,
        query_mock,
        thread_mock,
    ):
        """Expand CIDR hosts, split them into ten dataframes, and join all threads."""
        query_mock.return_value = pd.DataFrame(
            [{"network": "192.0.2.0/30", "cidr_uid": "cidr-uid"}]
        )
        threads = [MagicMock() for _ in range(10)]
        thread_mock.side_effect = threads
        organizations = pd.DataFrame(
            [{"organizations_uid": "org-uid", "cyhy_db_name": "ORG"}]
        )

        enum_subs_from_ips.enum_subs_from_ips(organizations)

        query_mock.assert_called_once_with("org-uid")
        self.assertEqual(thread_mock.call_count, 10)
        chunk_lengths = [
            len(item.kwargs["args"][2]) for item in thread_mock.call_args_list
        ]
        self.assertEqual(sum(chunk_lengths), 2)
        for thread in threads:
            thread.start.assert_called_once_with()
            thread.join.assert_called_once_with()

    @patch.object(enum_subs_from_ips.LOGGER, "warning")
    @patch.object(enum_subs_from_ips.threading, "Thread")
    @patch.object(enum_subs_from_ips, "query_cidrs_by_org")
    def test_enum_subs_skips_ipv6_cidrs(
        self,
        query_mock,
        thread_mock,
        warning_mock,
    ):
        """Log and skip IPv6 CIDRs instead of expanding them."""
        query_mock.return_value = pd.DataFrame(
            [
                {
                    "network": "2001:db8::/64",
                    "cidr_uid": "ipv6-cidr",
                }
            ]
        )
        organizations = pd.DataFrame(
            [
                {
                    "organizations_uid": "org-uid",
                    "cyhy_db_name": "ORG",
                }
            ]
        )

        enum_subs_from_ips.enum_subs_from_ips(organizations)

        warning_mock.assert_called_once_with(
            "Skipping IPv6 CIDR %s found for org %s, unsupported",
            ipaddress.ip_network("2001:db8::/64"),
            "ORG",
        )
        thread_mock.assert_not_called()

    @patch.object(enum_subs_from_ips.threading, "Thread")
    @patch.object(
        enum_subs_from_ips,
        "query_cidrs_by_org",
        side_effect=RuntimeError("CIDR database unavailable"),
    )
    def test_cidr_lookup_failure_aborts_org(
        self,
        query_mock,
        thread_mock,
    ):
        """Abort the organization when CIDRs cannot be retrieved."""
        organizations = pd.DataFrame(
            [
                {
                    "organizations_uid": "org-uid",
                    "cyhy_db_name": "ORG",
                }
            ]
        )

        with self.assertRaisesRegex(
            RuntimeError,
            "CIDR database unavailable",
        ):
            enum_subs_from_ips.enum_subs_from_ips(organizations)

        query_mock.assert_called_once_with("org-uid")
        thread_mock.assert_not_called()

    @patch.object(enum_subs_from_ips.threading, "Thread")
    def test_enum_subs_requires_whoisxml_api_key(
        self,
        thread_mock,
    ):
        """Abort before starting workers when the API key is missing."""
        organizations = pd.DataFrame(
            [
                {
                    "organizations_uid": "org-uid",
                    "cyhy_db_name": "ORG",
                }
            ]
        )

        with patch.dict(
            os.environ,
            {"WHOIS_XML_KEY": ""},
            clear=False,
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "Missing required environment variable: WHOIS_XML_KEY",
            ):
                enum_subs_from_ips.enum_subs_from_ips(organizations)

        thread_mock.assert_not_called()


class EnumSubsFromRootsTests(unittest.TestCase):
    """Verify WhoisXML root-domain enumeration and insertion."""

    @patch.object(
        enum_subs_from_roots, "get_data_source_uid", return_value="source-uid"
    )
    @patch.object(enum_subs_from_roots.requests, "request")
    def test_whoisxml_enumeration_includes_root_and_excludes_www(
        self,
        request_mock,
        _source_mock,
    ):
        """Return the root and discovered non-www subdomains with shared metadata."""
        response = MagicMock(status_code=200)
        response.json.return_value = {
            "domainsList": ["www.example.gov", "mail.example.gov"]
        }
        request_mock.return_value = response

        with patch.dict(os.environ, {"WHOIS_XML_KEY": "test-key"}, clear=False):
            domains = enum_subs_from_roots.whoisxml_enum_subs_from_root(
                "example.gov",
                "root-uid",
            )

        self.assertEqual(
            [domain["sub_domain"] for domain in domains],
            ["example.gov", "mail.example.gov"],
        )
        self.assertTrue(
            all(domain["root_domain_uid"] == "root-uid" for domain in domains)
        )
        self.assertTrue(
            all(domain["data_source_uid"] == "source-uid" for domain in domains)
        )

    @patch.object(enum_subs_from_roots, "insert_sub_domains")
    @patch.object(enum_subs_from_roots, "whoisxml_enum_subs_from_root")
    @patch.object(enum_subs_from_roots, "query_roots")
    def test_enum_subs_queries_roots_and_inserts_each_result(
        self,
        query_mock,
        enumerate_mock,
        insert_mock,
    ):
        """Enumerate every queried root and insert its result dataframe."""
        query_mock.return_value = pd.DataFrame(
            [
                {"root_domain": "one.gov", "root_domain_uid": "root-1"},
                {"root_domain": "two.gov", "root_domain_uid": "root-2"},
            ]
        )
        enumerate_mock.side_effect = [
            [{"sub_domain": "one.gov"}],
            [{"sub_domain": "two.gov"}],
        ]
        organizations = pd.DataFrame([{"organizations_uid": "org-uid"}])

        enum_subs_from_roots.enum_subs_from_roots(organizations)

        query_mock.assert_called_once_with(["org-uid"])
        self.assertEqual(
            enumerate_mock.call_args_list,
            [call("one.gov", "root-1"), call("two.gov", "root-2")],
        )
        self.assertEqual(insert_mock.call_count, 2)
        self.assertEqual(
            insert_mock.call_args_list[0].args[0].loc[0, "sub_domain"],
            "one.gov",
        )


class ShodanDedupeTests(unittest.TestCase):
    """Verify Shodan filtering, deduplication, and orchestration."""

    def test_state_check_returns_matching_state_name(self):
        """Return a state name embedded in a Shodan organization string."""
        self.assertEqual(
            shodan_dedupe.state_check("State of Virginia Network"),
            "Virginia",
        )
        self.assertFalse(shodan_dedupe.state_check("Example Corporation"))
        self.assertFalse(shodan_dedupe.state_check(None))

    def test_search_filters_us_federal_results(self):
        """Exclude state-associated results for federal organizations."""
        api = MagicMock()
        api.search.return_value = {
            "total": 2,
            "matches": [
                {"org": "State of Virginia", "ip_str": "192.0.2.1"},
                {"org": "Example Corporation", "ip_str": "192.0.2.2"},
            ],
        }
        ip_objects = []

        total = shodan_dedupe.search_shodan_for_cidr(
            api,
            "net:192.0.2.0/24",
            ip_objects,
            "cidr-uid",
            "192.0.2.0/24",
            "FEDERAL",
        )

        self.assertEqual(total, 1)
        self.assertEqual([item["ip"] for item in ip_objects], ["192.0.2.2"])
        self.assertEqual(ip_objects[0]["origin_cidr"], "cidr-uid")

    @patch.object(shodan_dedupe, "update_shodan_ips")
    @patch.object(shodan_dedupe, "search_shodan_for_cidr")
    def test_cidr_dedupe_deduplicates_discovered_ips(self, search_mock, update_mock):
        """Consolidate duplicate IP results before updating the database."""

        def add_result(_api, _query, ip_objects, cidr_uid, _cidr_network, _org_type):
            ip_objects.append(
                {
                    "ip_hash": "hash",
                    "ip": "192.0.2.1",
                    "origin_cidr": cidr_uid,
                    "current": True,
                }
            )
            return 1

        search_mock.side_effect = add_result
        cidrs = pd.DataFrame(
            [
                {"network": "192.0.2.0/24", "cidr_uid": "cidr-1"},
                {"network": "192.0.2.0/25", "cidr_uid": "cidr-2"},
            ]
        )
        connection = MagicMock()

        shodan_dedupe.cidr_dedupe(cidrs, MagicMock(), "STATE", connection)

        dataframe = update_mock.call_args.args[1]
        self.assertEqual(len(dataframe), 1)
        self.assertEqual(dataframe.iloc[0]["ip"], "192.0.2.1")

    @patch.object(shodan_dedupe, "cidr_dedupe")
    @patch.object(shodan_dedupe, "query_cidrs_by_org")
    @patch.object(shodan_dedupe, "connect")
    @patch.object(shodan_dedupe, "shodan_api_init")
    def test_shodan_dedupe_runs_only_cidr_workflow(
        self,
        api_init_mock,
        connect_mock,
        cidr_query_mock,
        cidr_dedupe_mock,
    ):
        """Query and process only organization CIDRs."""
        api = MagicMock()
        api_init_mock.return_value = [api]
        connection = connect_mock.return_value
        cidrs = pd.DataFrame(
            [
                {
                    "network": "192.0.2.0/24",
                    "cidr_uid": "cidr-uid",
                }
            ]
        )
        cidr_query_mock.return_value = cidrs
        organizations = pd.DataFrame(
            [
                {
                    "organizations_uid": "org-uid",
                    "cyhy_db_name": "ORG",
                    "agency_type": "FEDERAL",
                }
            ]
        )

        shodan_dedupe.shodan_dedupe(organizations)

        cidr_query_mock.assert_called_once_with("org-uid")
        cidr_dedupe_mock.assert_called_once_with(
            cidrs,
            api,
            "FEDERAL",
            connection,
        )
        connection.close.assert_called_once_with()

    def test_search_rejects_ip_outside_queried_cidr(self):
        """Do not attribute an out-of-range Shodan result to the CIDR."""
        api = MagicMock()
        api.search.return_value = {
            "total": 1,
            "matches": [
                {
                    "org": "Example Corporation",
                    "ip_str": "198.51.100.10",
                }
            ],
        }
        ip_objects = []

        accepted = shodan_dedupe.search_shodan_for_cidr(
            api,
            "net:192.0.2.0/24",
            ip_objects,
            "cidr-uid",
            "192.0.2.0/24",
            "STATE",
        )

        self.assertEqual(accepted, 0)
        self.assertEqual(ip_objects, [])

    def test_search_requests_second_page(self):
        """Retrieve page 2 when Shodan reports more than 100 results."""
        api = MagicMock()
        api.search.side_effect = [
            {
                "total": 101,
                "matches": [
                    {
                        "org": "Example Corporation",
                        "ip_str": "192.0.2.1",
                    }
                ],
            },
            {
                "total": 101,
                "matches": [
                    {
                        "org": "Example Corporation",
                        "ip_str": "192.0.2.2",
                    }
                ],
            },
        ]
        ip_objects = []

        accepted = shodan_dedupe.search_shodan_for_cidr(
            api,
            "net:192.0.2.0/24",
            ip_objects,
            "cidr-uid",
            "192.0.2.0/24",
            "STATE",
        )

        self.assertEqual(accepted, 2)
        self.assertEqual(
            api.search.call_args_list,
            [
                call("net:192.0.2.0/24"),
                call("net:192.0.2.0/24", page=2),
            ],
        )

    @patch.object(shodan_dedupe.time, "sleep")
    def test_search_shodan_retries_then_succeeds(self, sleep_mock):
        """Retry temporary Shodan failures and return the successful response."""
        api = MagicMock()
        expected_response = {"total": 0, "matches": []}
        api.search.side_effect = [
            shodan_dedupe.shodan.APIError("Temporary failure"),
            shodan_dedupe.shodan.APIError("Temporary failure"),
            expected_response,
        ]
        result = shodan_dedupe.search_shodan(
            api,
            "net:192.0.2.0/24",
        )
        self.assertEqual(result, expected_response)
        self.assertEqual(api.search.call_count, 3)
        self.assertEqual(sleep_mock.call_args_list, [call(2), call(4)])

    @patch.object(shodan_dedupe.time, "sleep")
    def test_search_shodan_returns_none_after_max_attempts(self, sleep_mock):
        """Return None when every Shodan attempt fails."""
        api = MagicMock()
        api.search.side_effect = shodan_dedupe.shodan.APIError("Persistent failure")

        result = shodan_dedupe.search_shodan(
            api,
            "net:192.0.2.0/24",
            max_attempts=5,
        )

        self.assertIsNone(result)
        self.assertEqual(api.search.call_count, 5)
        self.assertEqual(
            sleep_mock.call_args_list,
            [call(2), call(4), call(8), call(16)],
        )

    def test_search_shodan_for_cidr_returns_zero_for_empty_response(self):
        """Return zero, rather than None, for a successful empty search."""
        api = MagicMock()
        api.search.return_value = {
            "total": 0,
            "matches": [],
        }

        result = shodan_dedupe.search_shodan_for_cidr(
            api,
            "net:192.0.2.0/24",
            [],
            "cidr-uid",
            "192.0.2.0/24",
            "STATE",
        )

        self.assertEqual(result, 0)
        self.assertIsNotNone(result)

    @patch.object(shodan_dedupe, "update_shodan_ips")
    @patch.object(
        shodan_dedupe,
        "search_shodan_for_cidr",
        return_value=None,
    )
    def test_cidr_dedupe_raises_on_shodan_failure(
        self,
        search_mock,
        update_mock,
    ):
        """Do not treat an exhausted API failure as an empty result."""
        cidrs = pd.DataFrame(
            [
                {
                    "network": "192.0.2.0/24",
                    "cidr_uid": "cidr-uid",
                }
            ]
        )

        with self.assertRaisesRegex(
            RuntimeError,
            "max retries reached",
        ):
            shodan_dedupe.cidr_dedupe(
                cidrs,
                MagicMock(),
                "STATE",
                MagicMock(),
            )

        search_mock.assert_called_once()
        update_mock.assert_not_called()


class UpsertCyhyCidrsTests(unittest.TestCase):
    """Verify CyHy CIDRs are batch-upserted directly without the stored procedure."""

    @patch.object(upsert_cyhy_cidrs.extras, "execute_values")
    @patch.object(upsert_cyhy_cidrs, "query_cyhy_assets")
    @patch.object(upsert_cyhy_cidrs, "connect")
    def test_batch_upserts_all_networks_and_closes_connection(
        self,
        connect_mock,
        query_mock,
        execute_mock,
    ):
        """Collect all networks into one batch call, commit once, and close the connection."""
        connection = connect_mock.return_value
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = ("data-source-uid",)
        query_mock.return_value = pd.DataFrame(
            [{"network": "192.0.2.0/24"}, {"network": "198.51.100.0/24"}]
        )
        organizations = pd.DataFrame(
            [{"organizations_uid": "org-uid", "cyhy_db_name": "ORG"}]
        )

        upsert_cyhy_cidrs.upsert_cyhy_cidrs(organizations)

        query_mock.assert_called_once_with("ORG")
        execute_mock.assert_called_once()
        records = execute_mock.call_args.args[2]
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0][0], "192.0.2.0/24")
        self.assertEqual(records[1][0], "198.51.100.0/24")
        connection.commit.assert_called_once_with()
        connection.rollback.assert_not_called()
        connection.close.assert_called_once_with()

    @patch.object(upsert_cyhy_cidrs.extras, "execute_values")
    @patch.object(upsert_cyhy_cidrs, "query_cyhy_assets")
    @patch.object(upsert_cyhy_cidrs, "connect")
    def test_batch_error_rolls_back_and_continues_to_next_org(
        self,
        connect_mock,
        query_mock,
        execute_mock,
    ):
        """Roll back on batch insert failure and continue processing the next org."""
        connection = connect_mock.return_value
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = ("data-source-uid",)
        execute_mock.side_effect = [RuntimeError("batch insert failed"), None]
        query_mock.return_value = pd.DataFrame([{"network": "192.0.2.0/24"}])
        organizations = pd.DataFrame(
            [
                {"organizations_uid": "org-uid-1", "cyhy_db_name": "ORG_A"},
                {"organizations_uid": "org-uid-2", "cyhy_db_name": "ORG_B"},
            ]
        )

        upsert_cyhy_cidrs.upsert_cyhy_cidrs(organizations)

        self.assertEqual(execute_mock.call_count, 2)
        connection.rollback.assert_called_once_with()
        connection.commit.assert_called_once_with()
        connection.close.assert_called_once_with()

    @patch.object(upsert_cyhy_cidrs, "query_cyhy_assets")
    @patch.object(upsert_cyhy_cidrs, "connect")
    def test_none_networks_raises_runtime_error_and_closes_connection(
        self,
        connect_mock,
        query_mock,
    ):
        """Raise RuntimeError and close the connection when query_cyhy_assets returns None."""
        connection = connect_mock.return_value
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = ("data-source-uid",)
        query_mock.return_value = None
        organizations = pd.DataFrame(
            [{"organizations_uid": "org-uid", "cyhy_db_name": "ORG"}]
        )

        with self.assertRaisesRegex(RuntimeError, "ORG"):
            upsert_cyhy_cidrs.upsert_cyhy_cidrs(organizations)

        connection.close.assert_called_once_with()

    @patch.object(upsert_cyhy_cidrs.extras, "execute_values")
    @patch.object(upsert_cyhy_cidrs, "query_cyhy_assets")
    @patch.object(upsert_cyhy_cidrs, "connect")
    def test_empty_networks_skips_org_and_continues_to_next(
        self,
        connect_mock,
        query_mock,
        execute_mock,
    ):
        """Skip an org with an empty DataFrame and continue processing the next org."""
        connection = connect_mock.return_value
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = ("data-source-uid",)
        query_mock.side_effect = [
            pd.DataFrame(),
            pd.DataFrame([{"network": "192.0.2.0/24"}]),
        ]
        organizations = pd.DataFrame(
            [
                {"organizations_uid": "org-uid-1", "cyhy_db_name": "ORG_A"},
                {"organizations_uid": "org-uid-2", "cyhy_db_name": "ORG_B"},
            ]
        )

        upsert_cyhy_cidrs.upsert_cyhy_cidrs(organizations)

        self.assertEqual(query_mock.call_count, 2)
        execute_mock.assert_called_once()
        connection.commit.assert_called_once_with()
        connection.close.assert_called_once_with()

    @patch.object(upsert_cyhy_cidrs, "query_cyhy_assets")
    @patch.object(upsert_cyhy_cidrs, "connect")
    def test_missing_data_source_raises_and_closes_connection(
        self,
        connect_mock,
        query_mock,
    ):
        """Raise ValueError and close the connection when the cyhy_db data source row is absent."""
        connection = connect_mock.return_value
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = None
        organizations = pd.DataFrame(
            [{"organizations_uid": "org-uid", "cyhy_db_name": "ORG"}]
        )

        with self.assertRaisesRegex(ValueError, "cyhy_db"):
            upsert_cyhy_cidrs.upsert_cyhy_cidrs(organizations)

        query_mock.assert_not_called()
        connection.close.assert_called_once_with()


class PeDatabaseQueryTests(unittest.TestCase):
    """Verify PE queries build dataframes using a DBAPI cursor."""

    def test_query_pe_sectors_returns_cursor_rows_as_dataframe(self):
        """Return sector rows without passing the DBAPI connection to pandas."""
        connection = MagicMock(name="connection")
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.description = [
            ("sector_uid",),
            ("id",),
            ("acronym",),
            ("run_scorecards",),
        ]
        cursor.fetchall.return_value = [("sector-uid", "SECTOR", "SEC", True)]

        result = asm_sync_remote_query.query_pe_sectors(connection)

        self.assertEqual(
            result.to_dict("records"),
            [
                {
                    "sector_uid": "sector-uid",
                    "id": "SECTOR",
                    "acronym": "SEC",
                    "run_scorecards": True,
                }
            ],
        )
        cursor.execute.assert_called_once()
        cursor.fetchall.assert_called_once_with()

    def test_query_pe_orgs_returns_cursor_rows_as_dataframe(self):
        """Return organization rows with column names from cursor metadata."""
        connection = MagicMock(name="connection")
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.description = [
            ("organizations_uid",),
            ("cyhy_db_name",),
            ("name",),
            ("agency_type",),
            ("report_on",),
            ("fceb",),
            ("scorecard",),
        ]
        cursor.fetchall.return_value = [
            ("org-uid", "ORG", "Organization", "Federal", True, False, True)
        ]

        result = asm_sync_remote_query.query_pe_orgs(connection)

        self.assertEqual(
            result.to_dict("records"),
            [
                {
                    "organizations_uid": "org-uid",
                    "cyhy_db_name": "ORG",
                    "name": "Organization",
                    "agency_type": "Federal",
                    "report_on": True,
                    "fceb": False,
                    "scorecard": True,
                }
            ],
        )
        cursor.execute.assert_called_once()
        cursor.fetchall.assert_called_once_with()

    @patch.object(asm_sync_remote_query, "connect")
    def test_query_cidrs_database_failure_is_propagated(
        self,
        connect_mock,
    ):
        """Raise CIDR query failures rather than returning an empty dataframe."""
        connection = connect_mock.return_value
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.execute.side_effect = RuntimeError("database unavailable")

        with self.assertRaisesRegex(
            RuntimeError,
            "database unavailable",
        ):
            asm_sync_remote_query.query_cidrs_by_org("org-uid")

        connection.close.assert_called_once_with()

    @patch.object(asm_sync_remote_query, "connect")
    def test_ips_not_seen_for_fifteen_days_become_non_current(
        self,
        connect_mock,
    ):
        """Mark IPs non-current when their last_seen value has aged out."""
        connection = connect_mock.return_value
        cursor = connection.cursor.return_value.__enter__.return_value

        asm_sync_remote_query.update_ips_status(["org-uid"])

        non_current_sql = " ".join(cursor.execute.call_args_list[1].args[0].split())

        self.assertIn("SET current = FALSE", non_current_sql)
        self.assertIn(
            "last_seen < CURRENT_DATE - INTERVAL '15 days'",
            non_current_sql,
        )
        self.assertIn("last_seen IS NULL", non_current_sql)
        self.assertIn(
            "organizations_uid = ANY(%s::uuid[])",
            non_current_sql,
        )

        cursor.execute.assert_any_call(
            cursor.execute.call_args_list[1].args[0],
            (["org-uid"],),
        )
        connection.commit.assert_called_once_with()
        connection.close.assert_called_once_with()

    @patch.object(asm_sync_remote_query, "connect")
    def test_recently_seen_ips_remain_current(
        self,
        connect_mock,
    ):
        """Keep IPs current when ASM Sync has recently refreshed last_seen."""
        connection = connect_mock.return_value
        cursor = connection.cursor.return_value.__enter__.return_value

        asm_sync_remote_query.update_ips_status(["org-uid"])

        current_sql = " ".join(cursor.execute.call_args_list[0].args[0].split())

        self.assertIn("SET current = TRUE", current_sql)
        self.assertIn(
            "last_seen > CURRENT_DATE - INTERVAL '15 days'",
            current_sql,
        )
        self.assertIn(
            "organizations_uid = ANY(%s::uuid[])",
            current_sql,
        )

        cursor.execute.assert_any_call(
            cursor.execute.call_args_list[0].args[0],
            (["org-uid"],),
        )
        connection.commit.assert_called_once_with()
        connection.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()

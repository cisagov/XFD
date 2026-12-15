"""Tests for bounded-memory Qualys report XML processing."""

# Standard Python Libraries
from copy import deepcopy
import csv
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

# Third-Party Libraries
from lxml import etree

# First-Party Libraries
from was_reports.qualys.qualys_client import QualysRequest
from was_reports.reporting import (
    report_artifacts,
    report_metrics,
    report_transformer,
    streaming_report,
)
from was_reports.reporting.exceptions import ReportXmlUnsafeContentError

FIXTURE_DIRECTORY = Path(__file__).parent / "fixtures"
CURRENT_TIME = datetime(2026, 8, 27, 13, 0, tzinfo=timezone.utc)


def _append_child_xml(parent, xml_text: str) -> None:
    """Append one test-only XML fragment to an element."""
    parent.append(etree.fromstring(xml_text.encode("utf-8")))


def _write_complete_report(path: Path) -> None:
    """Build one fixture containing every report section used in production."""
    root = etree.fromstring((FIXTURE_DIRECTORY / "was_report_sample.xml").read_bytes())
    metrics_root = etree.fromstring(
        (FIXTURE_DIRECTORY / "was_report_metrics.xml").read_bytes()
    )
    artifacts_root = etree.fromstring(
        (FIXTURE_DIRECTORY / "was_report_artifacts.xml").read_bytes()
    )
    root.insert(0, metrics_root.find("HEADER"))
    root.insert(1, metrics_root.find("SUMMARY"))
    root.find("./SUMMARY/GLOBAL_SUMMARY/SENSITIVE_CONTENT").text = "0"
    root.append(artifacts_root.find("APPENDIX"))

    first_definition = root.find("./GLOSSARY/QID_LIST/QID")
    _append_child_xml(first_definition, "<OWASP>A3</OWASP>")
    information_list = root.find("./RESULTS/WEB_APPLICATION/INFORMATION_GATHERED_LIST")
    information_values = (
        ("150009", "links", "aHR0cHM6Ly9leGFtcGxlLmdvdi9vbmU="),
        ("150054", "emails", "dXNlckBleGFtcGxlLmdvdg=="),
        ("150041", "rejected", "aHR0cHM6Ly9leGFtcGxlLmdvdi9yZWplY3RlZA=="),
    )
    glossary = root.find("./GLOSSARY/QID_LIST")
    for qid, suffix, encoded_data in information_values:
        _append_child_xml(
            information_list,
            "<INFORMATION_GATHERED>"
            "<ID>info-{}</ID><QID>{}</QID>"
            "<LAST_TIME_DETECTED>26 Aug 2026 01:00PM UTC</LAST_TIME_DETECTED>"
            "<DATA>{}</DATA></INFORMATION_GATHERED>".format(suffix, qid, encoded_data),
        )
        _append_child_xml(
            glossary,
            "<QID><QID>{}</QID><SEVERITY>1</SEVERITY>"
            "<TITLE>{}</TITLE><DESCRIPTION>description</DESCRIPTION>"
            "<IMPACT>impact</IMPACT><SOLUTION>solution</SOLUTION></QID>".format(
                qid, suffix
            ),
        )
    path.write_bytes(etree.tostring(root, xml_declaration=True, encoding="UTF-8"))


def _write_flat_report(path: Path) -> None:
    """Build a two-application report with overlapping IDs across finding types."""
    _write_complete_report(path)
    root = etree.fromstring(path.read_bytes())
    results = root.find("RESULTS")
    application = results.find("WEB_APPLICATION")
    definition = root.find("./GLOSSARY/QID_LIST/QID")
    definition.find("GROUP").text = "Information Disclosure"
    definition.find("OWASP").text = "A02:2025 Security Misconfiguration"
    vulnerabilities = application.find("VULNERABILITY_LIST")
    information = application.find("INFORMATION_GATHERED_LIST")
    vulnerabilities.append(deepcopy(vulnerabilities[0]))
    for finding, status in zip(vulnerabilities, ("New", "Fixed", "Active")):
        finding.find("STATUS").text = status
    information.append(deepcopy(information[1]))
    for finding_list in (vulnerabilities, information):
        for number, finding in enumerate(finding_list, start=1):
            finding.find("ID").text = str(number)
        results.append(finding_list)
    results.remove(application)
    path.write_bytes(etree.tostring(root))


def _flat_finding_response(request: QualysRequest) -> str:
    """Return fixture owners for the requested type; matching numeric IDs can differ."""
    first = ("Example Application", "https://example.gov")
    second = ("No OS Application", "https://no-os.example.gov")
    records = {
        "VULNERABILITY": (("1001", first), ("1001", first), ("1001", second)),
        "INFORMATION_GATHERED": (
            ("1002", second),
            ("150009", first),
            ("150054", first),
            ("150041", first),
            ("150009", second),
        ),
    }
    payload = etree.fromstring(request.payload.encode())
    finding_type = payload.findtext("./filters/Criteria[@field='type']")
    typed_records = records[finding_type]
    requested_ids = payload.findtext("./filters/Criteria[@field='id']").split(", ")
    response = etree.Element("ServiceResponse")
    etree.SubElement(response, "responseCode").text = "SUCCESS"
    etree.SubElement(response, "count").text = str(len(requested_ids))
    etree.SubElement(response, "hasMoreRecords").text = "false"
    data = etree.SubElement(response, "data")
    for number, (qid, (name, url)) in enumerate(typed_records, start=1):
        if str(number) not in requested_ids:
            continue
        finding = etree.SubElement(data, "Finding")
        etree.SubElement(finding, "id").text = str(number)
        etree.SubElement(finding, "qid").text = qid
        etree.SubElement(finding, "type").text = finding_type
        web_app = etree.SubElement(finding, "webApp")
        etree.SubElement(web_app, "name").text = name
        etree.SubElement(web_app, "url").text = url
    return etree.tostring(response, encoding="unicode")


class StreamingReportTests(unittest.TestCase):
    """Validate streaming results against the established in-memory pipeline."""

    def test_request_controls_survive_both_parsers_as_visible_escapes(self) -> None:
        """Preserve request text across chunk boundaries in grouped and flat reports."""
        prefix = "test" * 10_000
        payload = "a\x01\t&amp;" + prefix + "<![CDATA[<value>\x08\x10\n]]>\\x10"
        expected = "a\\x01\t&" + prefix + "<value>\\x08\\x10\n\\x10"
        for write_report in (_write_complete_report, _write_flat_report):
            with self.subTest(layout=write_report.__name__):
                with tempfile.TemporaryDirectory() as directory:
                    assets = Path(directory)
                    source = assets / "report.xml"
                    write_report(source)
                    root = etree.fromstring(source.read_bytes())
                    root.find(".//REQUEST/BODY").text = "request-sentinel"
                    original = etree.tostring(root).replace(
                        b"request-sentinel", payload.encode()
                    )
                    source.write_bytes(original)
                    parsed = report_transformer.parse_report(original)
                    self.assertEqual(parsed.find(".//REQUEST/BODY").text, expected)
                    client = Mock()
                    client.request.side_effect = _flat_finding_response
                    result = streaming_report.process_report_xml(
                        source, "CUSTOMER", assets, client, CURRENT_TIME
                    )
                    output = assets / result.transformation.vulnerability_filename
                    with output.open(encoding="utf-8", newline="") as stream:
                        record = next(csv.DictReader(stream))
                    self.assertTrue(record["PAYLOAD REQUEST"].endswith(expected))
                    self.assertEqual(source.read_bytes(), original)

    def test_control_repair_is_limited_to_vulnerability_request_text(self) -> None:
        """Reject damaged metadata, markup, and other XML syntax even inside BODY."""
        sample = (FIXTURE_DIRECTORY / "was_report_sample.xml").read_bytes()
        for replacement in (
            b'<BODY label="\x01"></BODY>',
            b"<BODY><!--\x08--></BODY>",
            b"<BODY><child>\x10</child></BODY>",
            b"<BODY>&#1;</BODY>",
            b"<BODY>\x01</OTHER>",
            b"<BODY>\x01</BODY><URL>\x08</URL>",
            b"<RESPONSE><BODY>\x01</BODY></RESPONSE>",
        ):
            with self.subTest(replacement=replacement):
                damaged = sample.replace(b"<BODY></BODY>", replacement)
                with self.assertRaises(etree.XMLSyntaxError):
                    report_transformer.parse_report(damaged)
                with self.assertRaises(etree.XMLSyntaxError):
                    list(streaming_report._iter_report(BytesIO(damaged)))

    def test_sensitive_content_excludes_fixed_in_both_parsers(self) -> None:
        """Filter complete grouped and flat records and flag incomplete status data."""
        cases = (
            ("4", ("FIXED", "Fixed", " fixed ", "Fixed"), "0"),
            ("4", ("New", "Active", "Re-Opened", "Fixed"), "3"),
            ("1", ("Protected",), "1"),
            ("0", (), "0"),
            ("4", (), "N/A"),
            ("4", ("Fixed",), "N/A"),
            ("1", (None,), "N/A"),
        )
        for flat in (False, True):
            for total, statuses, expected in cases:
                with self.subTest(flat=flat, total=total, statuses=statuses):
                    with tempfile.TemporaryDirectory() as directory:
                        xml_path = Path(directory) / "report.xml"
                        if flat:
                            _write_flat_report(xml_path)
                        else:
                            _write_complete_report(xml_path)
                        root = etree.fromstring(xml_path.read_bytes())
                        root.find(
                            "./SUMMARY/GLOBAL_SUMMARY/SENSITIVE_CONTENT"
                        ).text = total
                        parent = root.find(
                            "RESULTS" if flat else "RESULTS/WEB_APPLICATION"
                        )
                        records = etree.SubElement(parent, "SENSITIVE_CONTENT_LIST")
                        for status in statuses:
                            finding = etree.SubElement(records, "SENSITIVE_CONTENT")
                            if status is not None:
                                etree.SubElement(finding, "STATUS").text = status
                        report_bytes = etree.tostring(root)
                        xml_path.write_bytes(report_bytes)
                        client = Mock()
                        client.request.side_effect = _flat_finding_response
                        streamed = streaming_report.process_report_xml(
                            xml_path,
                            "CUSTOMER",
                            Path(directory) / "assets",
                            client,
                            CURRENT_TIME,
                        )
                        for summary in (
                            streamed.summary_metrics,
                            report_metrics.calculate_summary_metrics(report_bytes),
                        ):
                            self.assertEqual(summary.sensitive_content_count, expected)
                            if expected == "0":
                                self.assertEqual(summary.sensitive_color, "5e9732")

    def test_process_report_matches_existing_outputs_and_metrics(self) -> None:
        """Preserve all legacy outputs while parsing the source only twice."""
        with tempfile.TemporaryDirectory() as directory:
            base_directory = Path(directory)
            xml_path = base_directory / "report.xml"
            expected_directory = base_directory / "expected"
            actual_directory = base_directory / "actual"
            expected_directory.mkdir()
            _write_complete_report(xml_path)
            root = etree.fromstring(xml_path.read_bytes())
            root.find(
                "./RESULTS/WEB_APPLICATION/VULNERABILITY_LIST/VULNERABILITY/STATUS"
            ).text = " Re-Opened "
            xml_path.write_bytes(etree.tostring(root))
            report_bytes = xml_path.read_bytes()
            client = Mock()

            expected_transformation = report_transformer.transform_report_to_csv(
                report_bytes,
                "CUSTOMER",
                expected_directory,
                CURRENT_TIME,
            )
            expected_findings = report_metrics.calculate_finding_metrics(
                report_bytes, CURRENT_TIME
            )
            expected_summary = report_metrics.calculate_summary_metrics(report_bytes)
            expected_totals = report_metrics.calculate_severity_totals(report_bytes)
            expected_artifacts = report_artifacts.generate_report_artifacts(
                report_bytes,
                "CUSTOMER",
                expected_directory,
                client,
            )

            with patch.object(
                streaming_report,
                "_iter_report",
                wraps=streaming_report._iter_report,
            ) as iter_report, patch.object(
                streaming_report, "resolve_finding_details"
            ) as resolve_applications:
                actual = streaming_report.process_report_xml(
                    xml_path,
                    "CUSTOMER",
                    actual_directory,
                    client,
                    CURRENT_TIME,
                )

            self.assertEqual(iter_report.call_count, 2)
            resolve_applications.assert_not_called()
            self.assertEqual(actual.transformation, expected_transformation)
            self.assertEqual(actual.finding_metrics, expected_findings)
            self.assertEqual(actual.finding_metrics.reopened_count, 1)
            self.assertEqual(actual.transformation.severities, ["4"])
            self.assertEqual(actual.summary_metrics, expected_summary)
            self.assertEqual(actual.severity_totals, expected_totals)
            self.assertEqual(actual.artifacts, expected_artifacts)
            expected_files = sorted(path.name for path in expected_directory.iterdir())
            self.assertEqual(
                sorted(path.name for path in actual_directory.iterdir()),
                expected_files,
            )
            for filename in expected_files:
                self.assertEqual(
                    (actual_directory / filename).read_bytes(),
                    (expected_directory / filename).read_bytes(),
                    filename,
                )

    def test_process_report_uses_secure_iterparse_without_reading_whole_file(
        self,
    ) -> None:
        """Disable entity expansion and avoid Path whole-file read helpers."""
        with tempfile.TemporaryDirectory() as directory:
            base_directory = Path(directory)
            xml_path = base_directory / "report.xml"
            _write_complete_report(xml_path)
            real_iterparse = etree.iterparse
            calls = []

            def recording_iterparse(*args, **kwargs):
                calls.append(kwargs)
                return real_iterparse(*args, **kwargs)

            with patch.object(
                etree, "iterparse", side_effect=recording_iterparse
            ), patch.object(
                Path,
                "read_bytes",
                side_effect=AssertionError("whole-file read is not allowed"),
            ):
                streaming_report.process_report_xml(
                    xml_path,
                    "CUSTOMER",
                    base_directory / "assets",
                    Mock(),
                    CURRENT_TIME,
                )

        self.assertEqual(len(calls), 2)
        for arguments in calls:
            self.assertFalse(arguments["resolve_entities"])
            self.assertTrue(arguments["no_network"])
            self.assertFalse(arguments["load_dtd"])
            self.assertFalse(arguments["dtd_validation"])
            self.assertFalse(arguments["attribute_defaults"])
            self.assertTrue(arguments["huge_tree"])

    @patch.object(streaming_report, "write_sensitive_data_attachment")
    def test_flat_report_uses_verified_owners_and_normalizes_statuses(
        self, unused_sensitive_writer
    ) -> None:
        """Use typed owners for CSVs and links, and count mixed-case statuses."""
        with tempfile.TemporaryDirectory() as directory:
            base_directory = Path(directory)
            xml_path = base_directory / "flat.xml"
            assets = base_directory / "assets"
            _write_flat_report(xml_path)
            client = Mock()
            client.request.side_effect = _flat_finding_response
            result = streaming_report.process_report_xml(
                xml_path, "CUSTOMER", assets, client, CURRENT_TIME
            )
            self.assertEqual(client.request.call_count, 2)
            requested_ids = {}
            for request_call in client.request.call_args_list:
                payload = etree.fromstring(request_call.args[0].payload.encode())
                finding_type = payload.findtext("./filters/Criteria[@field='type']")
                requested_ids[finding_type] = set(
                    payload.findtext("./filters/Criteria[@field='id']").split(", ")
                )
            self.assertEqual(
                requested_ids,
                {
                    "VULNERABILITY": {"1", "3"},
                    "INFORMATION_GATHERED": {"1", "2", "3", "4", "5"},
                },
            )
            self.assertEqual(result.finding_metrics.total_count, 3)
            self.assertEqual(result.finding_metrics.new_count, 1)
            self.assertEqual(result.finding_metrics.fixed_count, 1)
            self.assertEqual(result.finding_metrics.fixed_monthly["August 2026"], 1)
            self.assertEqual(result.finding_metrics.active_count, 1)
            self.assertEqual(result.severity_totals, ("0", "0", "0", "2", "0"))
            self.assertEqual(result.transformation.severities, ["4", "4"])
            with (assets / result.artifacts.vulnerabilities_by_webapp).open() as file:
                severity_rows = list(csv.reader(file))[1:]
            self.assertEqual(
                severity_rows,
                [
                    ["Example Application", "0", "0", "0", "1", "0", "1"],
                    ["No OS Application", "0", "0", "0", "1", "0", "1"],
                ],
            )
            self.assertEqual(
                result.finding_metrics.group_counts["Information Disclosure"], 2
            )
            self.assertEqual(
                result.finding_metrics.owasp_counts["Security Misconfiguration"], 2
            )
            with (assets / result.transformation.vulnerability_filename).open() as file:
                vulnerability_rows = list(csv.reader(file))[1:]
            self.assertEqual(
                [(row[0], row[10]) for row in vulnerability_rows],
                [("1", "Example Application"), ("3", "No OS Application")],
            )
            with (assets / result.transformation.information_filename).open() as file:
                information_rows = list(csv.reader(file))[1:]
            self.assertEqual(
                [row[3] for row in information_rows],
                [
                    "No OS Application",
                    "Example Application",
                    "Example Application",
                    "Example Application",
                    "No OS Application",
                ],
            )
            self.assertEqual(
                (assets / result.artifacts.links_crawled).read_text().splitlines(),
                [
                    "",
                    "Links for web application Example Application:",
                    "https://example.gov/one",
                    "",
                    "Links for web application No OS Application:",
                    "https://example.gov/one",
                ],
            )
            with (assets / result.artifacts.emails_found).open(newline="") as file:
                self.assertEqual(
                    list(csv.reader(file)),
                    [
                        [],
                        ["Emails found for web application Example Application:"],
                        ["user@example.gov"],
                        [],
                        ["Emails found for web application No OS Application:"],
                    ],
                )

            with (assets / result.artifacts.rejected_links).open(newline="") as file:
                self.assertEqual(
                    list(csv.reader(file)),
                    [
                        [],
                        [
                            "Rejected Links found for web application Example Application:"
                        ],
                        ["https://example.gov/rejected"],
                        [],
                        ["Rejected Links found for web application No OS Application:"],
                    ],
                )

    def test_flat_fixed_only_report_preserves_trends_without_lookup(self) -> None:
        """Keep fixed XML counts, monthly trends, and empty application rows offline."""
        with tempfile.TemporaryDirectory() as directory:
            xml_path = Path(directory) / "flat.xml"
            assets = Path(directory) / "assets"
            _write_flat_report(xml_path)
            root = etree.fromstring(xml_path.read_bytes())
            root.find("./RESULTS/INFORMATION_GATHERED_LIST").clear()
            for status in root.findall(
                "./RESULTS/VULNERABILITY_LIST/VULNERABILITY/STATUS"
            ):
                status.text = " fIxEd "
            xml_path.write_bytes(etree.tostring(root))
            client = Mock()
            result = streaming_report.process_report_xml(
                xml_path, "CUSTOMER", assets, client, CURRENT_TIME
            )
            client.request.assert_not_called()
            self.assertEqual(result.finding_metrics.total_count, 3)
            self.assertEqual(result.finding_metrics.fixed_count, 3)
            self.assertEqual(result.finding_metrics.fixed_monthly["August 2026"], 3)
            self.assertEqual(result.finding_metrics.fixed_monthly["July 2026"], 0)
            self.assertEqual(result.severity_totals, ("0",) * 5)
            with (assets / result.artifacts.vulnerabilities_by_webapp).open() as file:
                self.assertEqual(
                    list(csv.reader(file))[1:],
                    [
                        ["Example Application"] + ["0"] * 6,
                        ["No OS Application"] + ["0"] * 6,
                    ],
                )

    def test_flat_email_attachment_lists_apps_when_all_have_zero_findings(self) -> None:
        """Retain one empty section per appendix application in a flat empty report."""
        with tempfile.TemporaryDirectory() as directory:
            xml_path = Path(directory) / "flat.xml"
            assets = Path(directory) / "assets"
            _write_flat_report(xml_path)
            root = etree.fromstring(xml_path.read_bytes())
            for finding_list in root.find("RESULTS"):
                finding_list.clear()
            xml_path.write_bytes(etree.tostring(root))
            client = Mock()
            result = streaming_report.process_report_xml(
                xml_path, "CUSTOMER", assets, client, CURRENT_TIME
            )
            with (assets / result.artifacts.emails_found).open(newline="") as file:
                self.assertEqual(
                    list(csv.reader(file)),
                    [
                        [],
                        ["Emails found for web application Example Application:"],
                        [],
                        ["Emails found for web application No OS Application:"],
                    ],
                )
            client.request.assert_not_called()

            with (assets / result.artifacts.rejected_links).open(newline="") as file:
                self.assertEqual(
                    list(csv.reader(file)),
                    [
                        [],
                        [
                            "Rejected Links found for web application Example Application:"
                        ],
                        [],
                        ["Rejected Links found for web application No OS Application:"],
                    ],
                )

    @patch.object(streaming_report, "write_sensitive_data_attachment")
    def test_flat_severity_keeps_same_name_owners_separate(
        self, unused_sensitive_writer
    ) -> None:
        """Keep zero rows and count reopened findings by the verified name/URL pair."""
        with tempfile.TemporaryDirectory() as directory:
            xml_path = Path(directory) / "flat.xml"
            assets = Path(directory) / "assets"
            _write_flat_report(xml_path)
            root = etree.fromstring(xml_path.read_bytes())
            root.findall("./APPENDIX/WEB_APPLICATION")[1].find(
                "NAME"
            ).text = "Example Application"
            findings = root.findall("./RESULTS/VULNERABILITY_LIST/VULNERABILITY")
            findings[0].find("STATUS").text = "Ignored"
            findings[2].find("STATUS").text = "Re-Opened"
            xml_path.write_bytes(etree.tostring(root))
            client = Mock()
            client.request.side_effect = lambda request: _flat_finding_response(
                request
            ).replace("No OS Application", "Example Application")

            result = streaming_report.process_report_xml(
                xml_path, "CUSTOMER", assets, client, CURRENT_TIME
            )
            with (assets / result.artifacts.vulnerabilities_by_webapp).open() as file:
                rows = list(csv.reader(file))[1:]
            self.assertEqual(
                rows,
                [
                    ["Example Application", "0", "0", "0", "0", "0", "0"],
                    ["Example Application", "0", "0", "0", "1", "0", "1"],
                ],
            )
            self.assertEqual(result.severity_totals, ("0", "0", "0", "1", "0"))
            self.assertEqual(result.transformation.severities, ["4"])
            self.assertEqual(len(result.transformation.ages), 1)
            self.assertEqual(result.finding_metrics.fixed_count, 1)
            self.assertEqual(result.finding_metrics.reopened_count, 1)
            with (assets / result.artifacts.emails_found).open(newline="") as file:
                heading = ["Emails found for web application Example Application:"]
                self.assertEqual(
                    list(csv.reader(file)),
                    [[], heading, ["user@example.gov"], [], heading],
                )

    def test_flat_report_reconciles_reopened_only_for_same_detection(self) -> None:
        """Reconcile unknown XML only with exact, nonignored Reopened evidence."""
        cases = (
            ("Unknown", "false", "2026-08-26T13:00:42Z", 1),
            ("Unknown", "false", "2026-08-26T13:01:00Z", 0),
            ("Unknown", "true", "2026-08-26T13:00:42Z", 0),
            ("Unknown", "false", None, 0),
            ("Protected", "false", "2026-08-26T13:00:42Z", 0),
        )
        for xml_status, ignored, detection, expected_reopened in cases:
            with self.subTest(status=xml_status, ignored=ignored, detection=detection):
                with tempfile.TemporaryDirectory() as directory:
                    xml_path = Path(directory) / "flat.xml"
                    _write_flat_report(xml_path)
                    root = etree.fromstring(xml_path.read_bytes())
                    finding = root.find("./RESULTS/VULNERABILITY_LIST/VULNERABILITY")
                    finding.find("STATUS").text = xml_status
                    xml_path.write_bytes(etree.tostring(root))

                    def respond(request: QualysRequest) -> str:
                        """Supply status metadata for the first typed vulnerability."""
                        response = etree.fromstring(_flat_finding_response(request))
                        record = response.find("./data/Finding[type='VULNERABILITY']")
                        if record is not None:
                            etree.SubElement(record, "status").text = "REOPENED"
                            etree.SubElement(record, "isIgnored").text = ignored
                            if detection is not None:
                                etree.SubElement(
                                    record, "lastDetectedDate"
                                ).text = detection
                        return etree.tostring(response, encoding="unicode")

                    client = Mock()
                    client.request.side_effect = respond
                    result = streaming_report.process_report_xml(
                        xml_path,
                        "CUSTOMER",
                        Path(directory) / "assets",
                        client,
                        CURRENT_TIME,
                    )
                    self.assertEqual(client.request.call_count, 2)
                    self.assertEqual(
                        result.finding_metrics.reopened_count, expected_reopened
                    )
                    self.assertEqual(result.finding_metrics.active_count, 1)
                    self.assertEqual(result.finding_metrics.fixed_count, 1)
                    expected_open = 1 + expected_reopened
                    self.assertEqual(
                        result.severity_totals, ("0", "0", "0", str(expected_open), "0")
                    )
                    self.assertEqual(
                        result.transformation.severities, ["4"] * expected_open
                    )
                    self.assertEqual(len(result.transformation.ages), expected_open)

    def test_flat_report_requires_one_matching_appendix_entry(self) -> None:
        """Reject both an unlisted app URL and duplicate name/URL pairs."""
        with tempfile.TemporaryDirectory() as directory:
            base_directory = Path(directory)
            xml_path = base_directory / "flat.xml"
            for mismatch in ("wrong URL", "duplicate pair"):
                with self.subTest(mismatch=mismatch):
                    _write_flat_report(xml_path)
                    root = etree.fromstring(xml_path.read_bytes())
                    appendix = root.find("APPENDIX")
                    application = appendix.find("WEB_APPLICATION")
                    if mismatch == "wrong URL":
                        application.find("URL").text = "https://different.example.gov"
                    else:
                        appendix.append(deepcopy(application))
                    xml_path.write_bytes(etree.tostring(root))
                    client = Mock()
                    client.request.side_effect = _flat_finding_response
                    with self.assertRaises(LookupError):
                        streaming_report.process_report_xml(
                            xml_path,
                            "CUSTOMER",
                            base_directory / "assets",
                            client,
                            CURRENT_TIME,
                        )

    def test_flat_report_rejects_conflicting_identity_fields(self) -> None:
        """Reject findings or appendix apps with competing identity values."""
        vulnerability = "./RESULTS/VULNERABILITY_LIST/VULNERABILITY"
        information = "./RESULTS/INFORMATION_GATHERED_LIST/INFORMATION_GATHERED"
        application = "./APPENDIX/WEB_APPLICATION"
        conflicts = (
            (vulnerability, "ID", "98"),
            (information, "QID", "9999"),
            (application, "NAME", "Different Application"),
            (application, "URL", "https://different.example.gov"),
        )
        with tempfile.TemporaryDirectory() as directory:
            base_directory = Path(directory)
            xml_path = base_directory / "flat.xml"
            for element_path, field, value in conflicts:
                with self.subTest(element=element_path, field=field):
                    _write_flat_report(xml_path)
                    root = etree.fromstring(xml_path.read_bytes())
                    etree.SubElement(root.find(element_path), field).text = value
                    xml_path.write_bytes(etree.tostring(root))
                    client = Mock()
                    client.request.side_effect = _flat_finding_response
                    with self.assertRaises(LookupError):
                        streaming_report.process_report_xml(
                            xml_path,
                            "CUSTOMER",
                            base_directory / "assets",
                            client,
                            CURRENT_TIME,
                        )

    def test_mixed_layouts_are_rejected_before_lookup(self) -> None:
        """Reject mixed nested and flat finding lists in either document order."""
        with tempfile.TemporaryDirectory() as directory:
            base_directory = Path(directory)
            xml_path = base_directory / "mixed.xml"
            for nested_list in ("INFORMATION_GATHERED_LIST", "VULNERABILITY_LIST"):
                for group_first in (True, False):
                    with self.subTest(nested_list=nested_list, group_first=group_first):
                        _write_flat_report(xml_path)
                        root = etree.fromstring(xml_path.read_bytes())
                        results = root.find("RESULTS")
                        application = etree.Element("WEB_APPLICATION")
                        etree.SubElement(
                            application, "NAME"
                        ).text = "Example Application"
                        application.append(results.find(nested_list))
                        results.insert(0 if group_first else len(results), application)
                        xml_path.write_bytes(etree.tostring(root))
                        client = Mock()
                        with self.assertRaises(LookupError):
                            streaming_report.process_report_xml(
                                xml_path,
                                "CUSTOMER",
                                base_directory / "assets",
                                client,
                                CURRENT_TIME,
                            )
                        client.request.assert_not_called()

    def test_invalid_flat_finding_ids_are_rejected_before_lookup(self) -> None:
        """Reject duplicate IDs within one type and malformed numeric IDs."""
        with tempfile.TemporaryDirectory() as directory:
            base_directory = Path(directory)
            xml_path = base_directory / "flat.xml"
            for invalid_id in ("1", "3", "2,3"):
                with self.subTest(invalid_id=invalid_id):
                    _write_flat_report(xml_path)
                    root = etree.fromstring(xml_path.read_bytes())
                    vulnerabilities = root.find("./RESULTS/VULNERABILITY_LIST")
                    vulnerabilities[1].find("ID").text = invalid_id
                    xml_path.write_bytes(etree.tostring(root))
                    client = Mock()
                    with self.assertRaises(LookupError):
                        streaming_report.process_report_xml(
                            xml_path,
                            "CUSTOMER",
                            base_directory / "assets",
                            client,
                            CURRENT_TIME,
                        )
                    client.request.assert_not_called()

    def test_process_report_rejects_unexpected_root(self) -> None:
        """Reject a valid XML document that is not a Qualys WAS report."""
        with tempfile.TemporaryDirectory() as directory:
            base_directory = Path(directory)
            xml_path = base_directory / "report.xml"
            xml_path.write_text("<UNEXPECTED />", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "unexpected root"):
                streaming_report.process_report_xml(
                    xml_path,
                    "CUSTOMER",
                    base_directory / "assets",
                    Mock(),
                    CURRENT_TIME,
                )

    def test_process_report_rejects_actual_document_doctype(self) -> None:
        """Reject a real document DTD before processing report content."""
        with tempfile.TemporaryDirectory() as directory:
            base_directory = Path(directory)
            xml_path = base_directory / "report.xml"
            _write_complete_report(xml_path)
            root = etree.fromstring(xml_path.read_bytes())
            root.insert(0, etree.Entity("probe"))
            xml_path.write_bytes(
                etree.tostring(
                    root,
                    xml_declaration=True,
                    encoding="UTF-8",
                    doctype=(
                        "<!DOCTYPE WAS_WEBAPP_REPORT "
                        '[<!ENTITY probe "EXPANSION_SENTINEL">]>'
                    ),
                )
            )

            with self.assertRaisesRegex(
                ReportXmlUnsafeContentError,
                "prohibited DTD declaration",
            ):
                streaming_report.process_report_xml(
                    xml_path,
                    "CUSTOMER",
                    base_directory / "assets",
                    Mock(),
                    CURRENT_TIME,
                )

    def test_process_report_accepts_literal_declarations_in_cdata_and_comment(
        self,
    ) -> None:
        """Treat declaration-like CDATA and comments as inert literal text."""
        with tempfile.TemporaryDirectory() as directory:
            base_directory = Path(directory)
            xml_path = base_directory / "report.xml"
            _write_complete_report(xml_path)
            root = etree.fromstring(xml_path.read_bytes())
            literal_text = (
                '<!DOCTYPE literal [<!ENTITY probe "EXPANSION_SENTINEL">]>' "&probe;"
            )
            root.text = etree.CDATA(literal_text)
            root.insert(0, etree.Comment("<!DOCTYPE comment> <!ENTITY comment>"))
            xml_path.write_bytes(
                etree.tostring(root, xml_declaration=True, encoding="UTF-8")
            )

            with xml_path.open("rb") as xml_file:
                parsed_root = None
                for event, element in streaming_report._iter_report(xml_file):
                    if event == "start" and parsed_root is None:
                        parsed_root = element
                self.assertIsNotNone(parsed_root)
                assert parsed_root is not None
                self.assertEqual(parsed_root.text, literal_text)

            result = streaming_report.process_report_xml(
                xml_path,
                "CUSTOMER",
                base_directory / "assets",
                Mock(),
                CURRENT_TIME,
            )
            self.assertEqual(
                result.transformation.vulnerability_filename,
                "vulnerability-list-CUSTOMER.csv",
            )

    def test_qid_definition_uses_cvss_v3_base_when_legacy_field_is_na(self) -> None:
        """Return CVSS_V3/BASE in the vulnerability CSV when Qualys sets CVSS_BASE to NA."""
        with tempfile.TemporaryDirectory() as directory:
            base_directory = Path(directory)
            xml_path = base_directory / "report.xml"
            assets = base_directory / "assets"
            _write_complete_report(xml_path)
            root = etree.fromstring(xml_path.read_bytes())
            glossary_qid = root.find("./GLOSSARY/QID_LIST/QID[QID='1001']")
            glossary_qid.find("CVSS_BASE").text = "NA"
            cvss_v3 = etree.SubElement(glossary_qid, "CVSS_V3")
            etree.SubElement(cvss_v3, "BASE").text = "10.0"
            xml_path.write_bytes(
                etree.tostring(root, xml_declaration=True, encoding="UTF-8")
            )
            result = streaming_report.process_report_xml(
                xml_path, "CUSTOMER", assets, Mock(), CURRENT_TIME
            )
            with (assets / result.transformation.vulnerability_filename).open(
                encoding="utf-8", newline=""
            ) as stream:
                rows = list(csv.DictReader(stream))

        self.assertGreater(len(rows), 0)
        self.assertEqual(rows[0]["BASE CVSS"], "10.0")

    def test_qid_definition_uses_legacy_cvss_base_when_no_v3_element(self) -> None:
        """Return CVSS_BASE in the vulnerability CSV when no CVSS_V3 element is present."""
        with tempfile.TemporaryDirectory() as directory:
            base_directory = Path(directory)
            xml_path = base_directory / "report.xml"
            assets = base_directory / "assets"
            _write_complete_report(xml_path)
            result = streaming_report.process_report_xml(
                xml_path, "CUSTOMER", assets, Mock(), CURRENT_TIME
            )
            with (assets / result.transformation.vulnerability_filename).open(
                encoding="utf-8", newline=""
            ) as stream:
                rows = list(csv.DictReader(stream))

        self.assertGreater(len(rows), 0)
        self.assertEqual(rows[0]["BASE CVSS"], "9.0")


if __name__ == "__main__":
    unittest.main()

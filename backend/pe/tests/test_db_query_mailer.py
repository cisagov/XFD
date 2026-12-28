"""Unit tests for PE mailer API query helpers."""

# Standard Python Libraries
import os
import unittest
from unittest.mock import patch

# Third-Party Libraries
from requests.exceptions import ConnectionError

# Set configuration values before importing the module under test.
os.environ.setdefault("PE_API_KEY", "test-key")

# Third-Party Libraries
# First-Party Libraries
from pe_mailer import db_query_mailer


class GetOrgContactsTests(unittest.TestCase):
    """Verify the mailer's organization-contact API helper."""

    @patch("pe_mailer.db_query_mailer.requests.post")
    def test_get_org_contacts_groups_emails_by_contact_type(self, post_mock):
        """Return DISTRO and TECHNICAL contacts grouped by contact type."""
        post_mock.return_value.json.return_value = [
            {"email": "distro@example.gov", "contact_type": "DISTRO"},
            {"email": "technical@example.gov", "contact_type": "TECHNICAL"},
            {"email": "second-distro@example.gov", "contact_type": "DISTRO"},
            {"email": None, "contact_type": "DISTRO"},
            {"email": "ignored@example.gov", "contact_type": "OTHER"},
        ]

        result = db_query_mailer.get_org_contacts("DHS")

        self.assertEqual(
            result,
            {
                "DISTRO": [
                    "distro@example.gov",
                    "second-distro@example.gov",
                ],
                "TECHNICAL": ["technical@example.gov"],
            },
        )

        post_mock.assert_called_once_with(
            db_query_mailer.pe_api_url + "org_contacts_by_cyhy_db_name",
            headers={
                "Content-Type": "application/json",
                "access_token": db_query_mailer.pe_api_key,
            },
            json={"cyhy_db_name": "DHS"},
            timeout=60,
        )

    @patch("pe_mailer.db_query_mailer.requests.post")
    def test_get_org_contacts_returns_empty_groups_on_connection_error(self, post_mock):
        """Return stable empty contact groups when the API is unavailable."""
        post_mock.side_effect = ConnectionError("offline")

        result = db_query_mailer.get_org_contacts("DHS")

        self.assertEqual(
            result,
            {
                "DISTRO": [],
                "TECHNICAL": [],
            },
        )


if __name__ == "__main__":
    unittest.main()

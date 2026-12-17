"""Tests for the in-container PE FastAPI surface."""

# Standard Python Libraries
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pe_reports_django.settings")
os.environ.setdefault("PE_DB_NAME", "pe")
os.environ.setdefault("PE_DB_USERNAME", "pe")
os.environ.setdefault("PE_DB_PASSWORD", "test")
os.environ.setdefault("PE_API_KEY", "test-key")

# Third-Party Libraries
from fastapi.testclient import TestClient
from pe_reports_django.asgi import app


class PeApiTests(unittest.TestCase):
    """Exercise PE API auth and health endpoints."""

    def setUp(self):
        """Create a FastAPI test client."""
        self.client = TestClient(app)

    def test_health_does_not_require_auth(self):
        """Health endpoint should be reachable without an API key."""
        response = self.client.get("/apiv1/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_protected_endpoint_requires_api_key(self):
        """Protected endpoints should reject requests without a valid API key."""
        response = self.client.get("/apiv1/organizations_demo_or_report_on")
        self.assertEqual(response.status_code, 403)

    def test_org_contacts_endpoint_requires_api_key(self):
        """Organization-contact endpoint should reject unauthenticated requests."""
        response = self.client.post(
            "/apiv1/org_contacts_by_cyhy_db_name",
            json={"cyhy_db_name": "DHS"},
        )

        self.assertEqual(response.status_code, 403)

    @patch("dataAPI.views.VwOrgsContactInfo")
    def test_org_contacts_endpoint_returns_expected_response(self, contacts_mock):
        """Organization-contact endpoint should return the expected JSON shape."""
        contacts_mock.objects.filter.return_value.values.return_value = [
            {
                "email": "distro@example.gov",
                "contact_type": "DISTRO",
            },
            {
                "email": "technical@example.gov",
                "contact_type": "TECHNICAL",
            },
        ]

        response = self.client.post(
            "/apiv1/org_contacts_by_cyhy_db_name",
            headers={"access_token": "test-key"},
            json={"cyhy_db_name": "DHS"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            [
                {
                    "email": "distro@example.gov",
                    "contact_type": "DISTRO",
                },
                {
                    "email": "technical@example.gov",
                    "contact_type": "TECHNICAL",
                },
            ],
        )

        contacts_mock.objects.filter.assert_called_once_with(
            cyhy_db_name="DHS",
            email__isnull=False,
            contact_type__in=["DISTRO", "TECHNICAL"],
        )

    def test_org_contacts_endpoint_requires_cyhy_db_name(self):
        """Organization-contact endpoint should validate its required input."""
        response = self.client.post(
            "/apiv1/org_contacts_by_cyhy_db_name",
            headers={"access_token": "test-key"},
            json={},
        )

        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()

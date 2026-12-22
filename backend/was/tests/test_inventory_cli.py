"""Tests for the WAS stakeholder inventory command."""

# Standard Python Libraries
from contextlib import redirect_stderr, redirect_stdout
import io
import unittest
from unittest.mock import Mock, call, patch

# Third-Party Libraries
import requests

# First-Party Libraries
from was_reports.commands import inventory_cli
from was_reports.qualys.qualys_client import (
    QUALYS_INVALID_CREDENTIALS_EXIT_CODE,
    create_qualys_client,
)
from was_reports.utils.qualys_config import QualysCredentials


class InventoryCliTests(unittest.TestCase):
    """Validate inventory collection and operator output."""

    @patch("requests.Session.post")
    @patch("was_reports.commands.inventory_cli.create_qualys_client")
    def test_rejection_reaches_operator_without_raw_server_detail(
        self, create_client, post
    ) -> None:
        """Exercise the actual connector and CLI with an offline HTTP rejection."""
        alert = self.enterContext(
            patch("was_reports.reporting.analyst_summaries.send_credential_alert")
        )
        response = requests.Response()
        response.status_code = 401
        response._content = (
            b"<ServiceResponse><responseCode>INVALID_CREDENTIALS</responseCode>"
            b"<errorMessage>private detail</errorMessage></ServiceResponse>"
        )
        post.return_value = response
        create_client.return_value = create_qualys_client(
            QualysCredentials("user", "secret", "qualys.example")
        )
        output = io.StringIO()
        with redirect_stderr(output), redirect_stdout(output):
            result = inventory_cli.main([])
        post.assert_called_once()
        alert.assert_called_once_with(
            batch_id=None, override_recipients=None, source_email=None, replay_id=None
        )
        self.assertEqual(result, QUALYS_INVALID_CREDENTIALS_EXIT_CODE)
        message = output.getvalue()
        self.assertIn("INVALID_CREDENTIALS", message)
        self.assertIn("Qualys API user credentials are invalid", message)
        self.assertIn("expired or incorrect", message)
        self.assertIn("before attempting any further Qualys API tasks", message)
        self.assertNotIn("private detail", message)
        self.assertNotIn("secret", message)

    @patch("was_reports.commands.inventory_cli.count_webapps")
    @patch("was_reports.commands.inventory_cli.list_customer_tags")
    def test_get_inventory_sorts_tags_and_counts_webapps(
        self,
        mock_list_tags,
        mock_count_webapps,
    ) -> None:
        """Return stable inventory rows with one count request per tag."""
        mock_list_tags.return_value = {
            "TAG_B": "Agency B",
            "TAG_A": "Agency A",
        }
        mock_count_webapps.side_effect = [3, 7]
        client = Mock()

        inventory = inventory_cli.get_inventory(client)

        self.assertEqual(
            inventory,
            [
                inventory_cli.InventoryItem("TAG_A", "Agency A", 3),
                inventory_cli.InventoryItem("TAG_B", "Agency B", 7),
            ],
        )
        self.assertEqual(
            mock_count_webapps.call_args_list,
            [call(client, "TAG_A"), call(client, "TAG_B")],
        )

    def test_print_inventory_uses_stable_tabular_output(self) -> None:
        """Print a header and one row per stakeholder tag."""
        output = io.StringIO()

        with redirect_stdout(output):
            inventory_cli.print_inventory(
                [inventory_cli.InventoryItem("TAG_A", "Agency A", 3)]
            )

        self.assertEqual(
            output.getvalue(),
            "TAG\tDESCRIPTION\tWEB_APPLICATION_COUNT\n" "TAG_A\tAgency A\t3\n",
        )

    @patch("was_reports.commands.inventory_cli.print_inventory")
    @patch("was_reports.commands.inventory_cli.get_inventory")
    @patch("was_reports.commands.inventory_cli.create_qualys_client")
    def test_main_creates_client_and_prints_inventory(
        self,
        mock_create_client,
        mock_get_inventory,
        mock_print_inventory,
    ) -> None:
        """Create the environment-backed client and print inventory."""
        mock_client = Mock()
        mock_create_client.return_value = mock_client
        mock_get_inventory.return_value = []

        result = inventory_cli.main([])

        self.assertEqual(result, 0)
        mock_create_client.assert_called_once_with()
        mock_get_inventory.assert_called_once_with(mock_client)
        mock_print_inventory.assert_called_once_with([])


if __name__ == "__main__":
    unittest.main()

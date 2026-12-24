"""Offline checks for Qualys rejection alerts and command isolation."""

# Standard Python Libraries
from contextlib import redirect_stderr
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from io import StringIO
import os
from pathlib import Path
import shlex
import unittest
from unittest.mock import Mock, patch

# Third-Party Libraries
from was_mailer.message import AnalystRecipientError
from was_reports.commands import (
    batch_runner,
    inventory_cli,
    on_demand_cli,
    standalone_cli,
    update_tracker_cli,
)
from was_reports.qualys.qualys_client import (
    QUALYS_INVALID_CREDENTIALS_EXIT_CODE,
    QualysInvalidCredentialsError,
)
from was_reports.reporting import analyst_summaries


class CredentialAlertTests(unittest.TestCase):
    """Exercise recipient validation and raw message creation without external calls."""

    def setUp(self) -> None:
        """Provide two enabled analysts and replace the database and SES boundaries."""
        self.enterContext(patch.dict(os.environ, {}, clear=False))
        os.environ.pop("WAS_ANALYST_BATCH_ID", None)
        self.errors = self.enterContext(redirect_stderr(StringIO()))
        self.execute = self.enterContext(patch.object(analyst_summaries, "_execute"))
        self.enabled = self.enterContext(
            patch.object(
                analyst_summaries,
                "list_functional_test_recipient_emails_from_db",
                return_value=[
                    "first@example.gov",
                    "second@example.gov",
                    "FIRST@example.gov",
                ],
            )
        )
        self.enterContext(
            patch(
                "was_mailer.message.list_functional_test_recipient_emails_from_db",
                return_value=["first@example.gov", "second@example.gov"],
            )
        )
        self.enterContext(
            patch.object(
                analyst_summaries, "require_env", return_value="source@example.gov"
            )
        )
        self.ses = self.enterContext(
            patch.object(analyst_summaries, "create_ses_client")
        )
        self.send = self.ses.return_value.send_raw_email
        self.send.return_value = {"MessageId": "accepted"}
        self.enterContext(patch.object(inventory_cli, "configure_logging"))
        self.enterContext(patch.object(inventory_cli, "create_qualys_client"))
        self.inventory = self.enterContext(
            patch.object(
                inventory_cli,
                "get_inventory",
                side_effect=QualysInvalidCredentialsError(),
            )
        )

    def test_rejection_sends_fixed_plain_text_to_enabled_analysts(self) -> None:
        """An alert has no report, server detail, command arguments or customer output."""
        self.inventory.side_effect = QualysInvalidCredentialsError(
            creation_uncertain=True
        )
        self.assertEqual(inventory_cli.main([]), QUALYS_INVALID_CREDENTIALS_EXIT_CODE)
        self.send.assert_called_once()
        self.execute.assert_not_called()
        raw = self.send.call_args.kwargs["RawMessage"]["Data"]
        message = BytesParser(policy=policy.default).parsebytes(raw)
        if not isinstance(message, EmailMessage):
            self.fail("Expected the parsed SES payload to be an EmailMessage.")
        self.assertEqual(message["To"], "first@example.gov, second@example.gov")
        self.assertEqual(message["From"], "source@example.gov")
        self.assertIn("INVALID_CREDENTIALS", message["Subject"])
        self.assertEqual(message.get_content_type(), "text/plain")
        self.assertIn("expired or incorrect", message.get_content())
        self.assertIn("before running any more Qualys API tasks", message.get_content())
        self.assertNotIn("creation outcome", message.get_content())
        self.assertIn("creation outcome", self.errors.getvalue())

    def test_no_enabled_or_unapproved_recipients_never_send(self) -> None:
        """A missing analyst list or invalid override cannot fall back to customers."""
        self.enabled.return_value = []
        self.assertFalse(analyst_summaries.send_credential_alert(batch_id="batch"))
        with self.assertRaises(AnalystRecipientError):
            analyst_summaries.send_credential_alert(
                batch_id="batch", override_recipients="customer@example.gov"
            )
        self.execute.assert_not_called()
        self.ses.assert_not_called()

    def test_failures_preserve_exit_and_hide_private_details(self) -> None:
        """Failures at either external boundary must not hide the original rejection."""
        for boundary in (self.enabled, self.send):
            with self.subTest(boundary=boundary), self.assertLogs(
                "was_reports.qualys.qualys_client", level="ERROR"
            ) as logs:
                boundary.side_effect = RuntimeError("private detail")
                self.assertEqual(
                    inventory_cli.main([]), QUALYS_INVALID_CREDENTIALS_EXIT_CODE
                )
                boundary.side_effect = None
            self.assertIn("INVALID_CREDENTIALS", self.errors.getvalue())
            self.assertNotIn(
                "private detail", self.errors.getvalue() + str(logs.output)
            )
        self.send.assert_called_once()

    def test_preflight_and_dry_run_suppress_email_without_leaking_to_next_command(
        self,
    ) -> None:
        """A later interactive operation gets a fresh delivery scope."""
        with patch.object(update_tracker_cli, "configure_logging"), patch.object(
            update_tracker_cli,
            "run_update_tracker",
            side_effect=QualysInvalidCredentialsError(),
        ), patch.object(batch_runner, "configure_logging"), patch.object(
            batch_runner, "recover_stale_report_operations_in_db"
        ), patch.object(
            batch_runner,
            "run_update_tracker",
            side_effect=QualysInvalidCredentialsError(),
        ):
            self.assertEqual(update_tracker_cli.main(["--preflight-only"]), 77)
            self.assertEqual(
                batch_runner.main(
                    ["--recent-scans", "--dry-run-email", "--send-email"]
                ),
                77,
            )
        self.send.assert_not_called()
        self.assertEqual(inventory_cli.main([]), 77)
        self.send.assert_called_once()

    def test_runbook_candidate_validation_suppresses_all_email(self) -> None:
        """Exercise the documented validation flags offline on credential rejection."""
        runbook = (
            Path(__file__).resolve().parents[1]
            / "docs"
            / "live_qualys_equivalence_runbook.md"
        ).read_text(encoding="utf-8")
        section = runbook.split("## Validate One Candidate Without Sending Email", 1)[1]
        example = section.split("```bash", 1)[1].split("```", 1)[0]
        command = shlex.split(example.replace("\\\n", " "))
        arguments = command[command.index("was-reporting") + 1 :]
        self.assertIn("--recent-scans", arguments)
        with patch.object(batch_runner, "configure_logging"), patch.object(
            batch_runner, "recover_stale_report_operations_in_db"
        ), patch.object(batch_runner, "run_update_tracker") as refresh, patch.object(
            batch_runner,
            "run_recent_scan_reports",
            side_effect=QualysInvalidCredentialsError(),
        ) as generate:
            self.assertEqual(
                batch_runner.main(arguments), QUALYS_INVALID_CREDENTIALS_EXIT_CODE
            )
        refresh.assert_not_called()
        self.assertFalse(generate.call_args.kwargs["send_email"])
        self.assertTrue(generate.call_args.kwargs["dry_run_email"])
        self.assertIn("INVALID_CREDENTIALS", self.errors.getvalue())
        self.ses.assert_not_called()

    def test_archive_only_modes_remain_email_free(self) -> None:
        """Honor the menu's explicit no-email choice for one-off reports."""
        for command, operation in (
            (standalone_cli, "run_standalone"),
            (on_demand_cli, "run_on_demand"),
        ):
            with self.subTest(operation=operation), patch.object(
                command, "configure_logging"
            ), patch.object(
                command, operation, side_effect=QualysInvalidCredentialsError()
            ):
                self.assertEqual(command.main(["--tag", "TAG"]), 77)
        self.ses.assert_not_called()

    def test_tracker_child_defers_to_coordinator(self) -> None:
        """A tracker child has no recipient override and must never send directly."""
        with patch.dict(
            os.environ, {"WAS_LOG_ROLE": "tracker", "WAS_ANALYST_BATCH_ID": "batch"}
        ), patch.object(update_tracker_cli, "configure_logging"), patch.object(
            update_tracker_cli,
            "run_update_tracker",
            side_effect=QualysInvalidCredentialsError(),
        ):
            self.assertEqual(update_tracker_cli.main([]), 77)
        self.execute.assert_not_called()
        self.enabled.assert_not_called()
        self.ses.assert_not_called()

    def test_direct_batch_uses_only_override_before_summary(self) -> None:
        """Honor the validated test scope and send one alert before finalization."""
        self.execute.return_value = [("batch",)]
        with patch.object(batch_runner, "configure_logging"), patch.object(
            batch_runner, "recover_stale_report_operations_in_db"
        ), patch.object(
            batch_runner,
            "run_update_tracker",
            side_effect=QualysInvalidCredentialsError(),
        ), patch.object(
            analyst_summaries, "finish_batch"
        ) as finish, patch.object(
            analyst_summaries, "send_batch_summary"
        ) as summary:
            sequence = Mock()
            sequence.attach_mock(self.send, "alert")
            sequence.attach_mock(finish, "finish")
            sequence.attach_mock(summary, "summary")
            self.assertEqual(
                batch_runner.main(
                    [
                        "--recent-scans",
                        "--send-email",
                        "--send-assignee-digests",
                        "--analyst-batch-id",
                        "batch",
                        "--source-email",
                        "source@example.gov",
                        "--test-recipients",
                        "second@example.gov",
                    ]
                ),
                77,
            )
        self.send.assert_called_once()
        self.enabled.assert_not_called()
        self.assertEqual(
            self.execute.call_args_list[0].args[1],
            ("sending", None, "batch", "pending"),
        )
        message = BytesParser(policy=policy.default).parsebytes(
            self.send.call_args.kwargs["RawMessage"]["Data"]
        )
        self.assertEqual(message["To"], "second@example.gov")
        self.assertEqual(
            [action[0] for action in sequence.method_calls],
            ["alert", "finish", "summary"],
        )

    def test_unrelated_error_does_not_alert(self) -> None:
        """A generic client failure cannot be treated as a credential rejection."""
        self.inventory.side_effect = RuntimeError("transport unavailable")
        with self.assertRaises(RuntimeError):
            inventory_cli.main([])
        self.ses.assert_not_called()

"""Verify resume ordering and totals without database or customer delivery."""

# Standard Python Libraries
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
import unittest
from unittest.mock import Mock, call, patch

# Third-Party Libraries
from was_reports.commands import batch_runner
from was_reports.commands import resume_reconciled_reports as resume
from was_reports.qualys.qualys_client import (
    QUALYS_INVALID_CREDENTIALS_EXIT_CODE,
    QualysInvalidCredentialsError,
)


class ResumeReconciledReportsTests(unittest.TestCase):
    """Require every claim before generation and restore unstarted retries."""

    def setUp(self) -> None:
        """Isolate two eligible reconciled runs from external services."""
        self.arguments = [
            "--run-ids",
            "41,42",
            "--apply",
            "--confirm",
            resume.CONFIRMATION,
            "--send-email",
        ]
        self.enterContext(patch.object(resume, "configure_logging"))
        self.connect = self.enterContext(patch.object(resume, "connect"))
        self.enterContext(
            patch.object(resume, "require_env", return_value="source@example.gov")
        )
        self.output = self.enterContext(redirect_stdout(StringIO()))
        self.errors = self.enterContext(redirect_stderr(StringIO()))
        self.checks = [
            resume.ReconciledRunCheck(run_id, run_id, "TAG", True, "eligible")
            for run_id in (41, 42)
        ]
        self.enterContext(
            patch.object(resume, "_check_run_state", side_effect=self.checks)
        )
        self.claim = self.enterContext(
            patch.object(resume, "claim_reconciled_run_reset")
        )
        self.originals = {
            identifier: Mock(tracker_id=identifier) for identifier in (41, 42)
        }
        self.enterContext(
            patch.object(resume, "lock_resume_selection", return_value=self.originals)
        )
        self.pairs = [
            (
                Mock(id=identifier, tag="TAG", template="Standard", qualys_error=None),
                Mock(id=identifier),
            )
            for identifier in (41, 42)
        ]
        self.claim.side_effect = self.pairs
        self.refresh = self.enterContext(
            patch.object(resume, "refresh_resume_claims", return_value=True)
        )
        self.restore = self.enterContext(
            patch.object(resume, "restore_unstarted_resume")
        )
        self.enterContext(patch.dict(os.environ, {"WAS_ANALYST_BATCH_ID": ""}))
        self.enterContext(
            patch.object(batch_runner, "touch_report_run_by_id", return_value=True)
        )
        self.enterContext(patch.object(batch_runner, "complete_report_run_by_id"))
        self.enterContext(patch.object(batch_runner, "fail_report_run_by_id"))
        self.generate = self.enterContext(
            patch.object(batch_runner, "generate_report_output")
        )
        self.send = self.enterContext(
            patch.object(batch_runner, "send_report_run_email")
        )
        self.process = self.enterContext(
            patch.object(
                resume,
                "run_recent_scan_reports",
                wraps=batch_runner.run_recent_scan_reports,
            )
        )

    def test_cancelled_before_first_attempt_restores_entire_selection(self) -> None:
        """An interruption at runner entry leaves both original failures retryable."""
        with patch.object(
            batch_runner,
            "raise_if_operation_cancelled",
            side_effect=resume.OperationCancelledError,
        ), self.assertRaises(resume.OperationCancelledError):
            resume.main(self.arguments)
        self.generate.assert_not_called()
        self.send.assert_not_called()
        self.assertEqual(
            self.restore.call_args_list,
            [
                call(self.connect.return_value, self.originals[run.id], run)
                for candidate, run in self.pairs
            ],
        )

    def test_second_preflight_failure_restores_only_unstarted_run(self) -> None:
        """Do not roll back a delivered report if the next runner fails during setup."""
        with patch.object(
            batch_runner,
            "log_preflight_summary",
            side_effect=[None, RuntimeError("setup")],
        ), self.assertRaises(RuntimeError):
            resume.main(self.arguments)
        self.generate.assert_called_once()
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.kwargs["report_run_id"], 41)
        self.restore.assert_called_once_with(
            self.connect.return_value, self.originals[42], self.pairs[1][1]
        )

    def test_blocked_selection_prevents_all_claims(self) -> None:
        """A blocked second run prevents delivery of the first run too."""
        self.checks[1] = resume.ReconciledRunCheck(42, None, None, False, "blocked")
        self.assertEqual(resume.main(self.arguments), 2)
        self.claim.assert_not_called()
        self.process.assert_not_called()

    def test_credential_rejection_stops_before_second_claim(self) -> None:
        """Stop before processing the second claim and restore its original failure."""
        alert = self.enterContext(
            patch("was_reports.reporting.analyst_summaries.send_credential_alert")
        )
        self.generate.side_effect = QualysInvalidCredentialsError()
        self.assertEqual(
            resume.main(self.arguments), QUALYS_INVALID_CREDENTIALS_EXIT_CODE
        )
        self.assertIn("INVALID_CREDENTIALS", self.errors.getvalue())
        alert.assert_called_once()
        self.assertEqual([item.args[1] for item in self.claim.call_args_list], [41, 42])
        self.process.assert_called_once()
        self.assertEqual(
            self.process.call_args.kwargs["pre_claimed_candidates"], self.pairs[:1]
        )
        self.restore.assert_called_once_with(
            self.connect.return_value, self.originals[42], self.pairs[1][1]
        )

    def test_claim_lost_after_preview_stops_resume(self) -> None:
        """A lost second claim must prevent even the first customer delivery."""
        self.claim.side_effect = [self.pairs[0], None]
        self.assertEqual(resume.main(self.arguments), 1)
        self.assertIn("Run 42: state changed", self.errors.getvalue())
        self.process.assert_not_called()
        self.connect.return_value.commit.assert_not_called()
        self.connect.return_value.rollback.assert_called_once()

    def test_claim_exception_prevents_all_delivery(self) -> None:
        """A database error during the second reset cannot start any report."""
        self.claim.side_effect = [self.pairs[0], resume.PostgresError("unavailable")]
        self.assertEqual(resume.main(self.arguments), 1)
        self.process.assert_not_called()
        self.connect.return_value.commit.assert_not_called()

    def test_changed_target_cancels_the_selection(self) -> None:
        """Prevent a delivery when a selected tag changes after the preview."""
        self.pairs[1][0].tag = "OTHER"
        self.assertEqual(resume.main(self.arguments), 1)
        self.process.assert_not_called()
        self.connect.return_value.rollback.assert_called_once()

    def test_cleanup_failure_preserves_credential_status(self) -> None:
        """Return 77 and warn about an unconfirmed restore without leaking details."""
        self.generate.side_effect = QualysInvalidCredentialsError()
        self.restore.side_effect = RuntimeError("private configuration detail")
        with patch(
            "was_reports.reporting.analyst_summaries.send_credential_alert"
        ) as alert, self.assertLogs(resume.LOGGER, level="WARNING") as logs:
            self.assertEqual(
                resume.main(self.arguments), QUALYS_INVALID_CREDENTIALS_EXIT_CODE
            )
        alert.assert_called_once()
        self.assertIn("Could not restore unstarted run 42", str(logs.output))
        self.assertNotIn("private configuration detail", str(logs.output))

    def test_lost_queued_lease_stops_before_generation(self) -> None:
        """An unconfirmed waiting lease blocks external side effects."""
        self.refresh.return_value = False
        with self.assertRaisesRegex(RuntimeError, "ownership"):
            resume.main(self.arguments)
        self.process.assert_not_called()
        self.assertEqual(self.restore.call_count, 2)

    def test_ordinary_failure_continues_and_combines_totals(self) -> None:
        """Count failed and successful reports across the single-run calls."""
        self.generate.side_effect = [RuntimeError("generation failed"), "second.pdf"]
        self.assertEqual(resume.main(self.arguments), 1)
        self.assertEqual(self.claim.call_count, 2)
        self.connect.return_value.commit.assert_called_once()
        self.restore.assert_not_called()
        self.assertIn(
            "selected=2; generated=1; sent=1; failed=1", self.output.getvalue()
        )

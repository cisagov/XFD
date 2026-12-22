"""Verify resume ordering and totals without database or customer delivery."""

# Standard Python Libraries
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import unittest
from unittest.mock import patch

# Third-Party Libraries
from was_reports.commands import resume_reconciled_reports as resume
from was_reports.commands.batch_runner import BatchExecutionSummary
from was_reports.qualys.qualys_client import (
    QUALYS_INVALID_CREDENTIALS_EXIT_CODE,
    QualysInvalidCredentialsError,
)


class ResumeReconciledReportsTests(unittest.TestCase):
    """Check the full selection before making a single claim at a time."""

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
        self.enterContext(patch.object(resume, "connect"))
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
        self.process = self.enterContext(
            patch.object(resume, "run_recent_scan_reports")
        )

    def test_blocked_selection_prevents_all_claims(self) -> None:
        """A blocked second run prevents delivery of the first run too."""
        self.checks[1] = resume.ReconciledRunCheck(42, None, None, False, "blocked")
        self.assertEqual(resume.main(self.arguments), 2)
        self.claim.assert_not_called()
        self.process.assert_not_called()

    def test_credential_rejection_stops_before_second_claim(self) -> None:
        """Leave later leases and original failure markers untouched on exit 77."""
        alert = self.enterContext(
            patch("was_reports.reporting.analyst_summaries.send_credential_alert")
        )
        self.process.side_effect = QualysInvalidCredentialsError()
        self.assertEqual(
            resume.main(self.arguments), QUALYS_INVALID_CREDENTIALS_EXIT_CODE
        )
        self.assertIn("INVALID_CREDENTIALS", self.errors.getvalue())
        alert.assert_called_once()
        self.claim.assert_called_once()
        self.assertEqual(self.claim.call_args.args[1], 41)
        self.process.assert_called_once()

    def test_claim_lost_after_preview_stops_resume(self) -> None:
        """Do not process a run that another operator claimed after preview."""
        self.claim.side_effect = [object(), None]
        self.process.return_value = BatchExecutionSummary(1, 1, 1, 0)
        self.assertEqual(resume.main(self.arguments), 1)
        self.assertIn("Run 42: state changed", self.errors.getvalue())
        self.process.assert_called_once()

    def test_ordinary_failure_continues_and_combines_totals(self) -> None:
        """Count failed and successful reports across the single-run calls."""
        self.process.side_effect = [
            BatchExecutionSummary(1, 0, 0, 1),
            BatchExecutionSummary(1, 1, 1, 0),
        ]
        self.assertEqual(resume.main(self.arguments), 1)
        self.assertEqual(self.claim.call_count, 2)
        self.assertIn(
            "selected=2; generated=1; sent=1; failed=1", self.output.getvalue()
        )

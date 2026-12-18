"""Tests for ad_hoc_mailer — message construction, org resolution, send logic, preflight."""

# Standard Python Libraries
import os
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("PE_DB_NAME", "pe")
os.environ.setdefault("PE_DB_USERNAME", "pe")
os.environ.setdefault("PE_DB_PASSWORD", "test")  # nosec B105
os.environ.setdefault("MAILER_ARN", "arn:aws:iam::123456789012:role/fake")
os.environ.setdefault("DATABASE_NAME", "test_cyhy")
os.environ.setdefault("DATABASE_USER", "test_user")
os.environ.setdefault("DATABASE_PASSWORD", "_".join(("test", "value")))

# Third-Party Libraries
from ad_hoc_mailer import email_reports
from ad_hoc_mailer.ad_hoc_message import AdHocMessage
from pe_mailer.email_reports import UnableToSendError


def _make_pdf(path: str) -> None:
    """Write a minimal valid PDF to path."""
    # Third-Party Libraries
    import fitz  # pylint: disable=import-outside-toplevel

    doc = fitz.open()
    doc.new_page()
    doc.save(path)
    doc.close()


def _always_succeeds(ses_client, message):
    return None


def _always_fails(ses_client, message):
    raise UnableToSendError({"ResponseMetadata": {"HTTPStatusCode": 500}})


# ---------------------------------------------------------------------------
# AdHocMessage
# ---------------------------------------------------------------------------


class AdHocMessageTests(unittest.TestCase):
    """AdHocMessage constructs correctly with and without attachments."""

    def test_no_attachments(self):
        """Message builds without error when no attachments are supplied."""
        msg = AdHocMessage(
            ["to@example.com"],
            "Test subject",
            "Plain body",
            "<p>HTML body</p>",
        )
        self.assertEqual(msg["Subject"], "Test subject")
        self.assertEqual(msg["To"], "to@example.com")
        content_types = [part.get_content_type() for part in msg.walk()]
        self.assertNotIn("application/pdf", content_types)

    def test_pdf_attachment_present(self):
        """A PDF attachment appears in the outgoing message."""
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = os.path.join(tmp, "report.pdf")
            _make_pdf(pdf_path)
            msg = AdHocMessage(
                ["to@example.com"],
                "Subject",
                "",
                "",
                attachment_paths=[pdf_path],
            )
        pdf_parts = [p for p in msg.walk() if p.get_content_maintype() == "application"]
        self.assertEqual(len(pdf_parts), 1)
        self.assertEqual(pdf_parts[0].get_filename(), "report.pdf")

    def test_multiple_attachments(self):
        """Multiple attachments all appear in the message."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for name in ("a.pdf", "b.pdf"):
                p = os.path.join(tmp, name)
                _make_pdf(p)
                paths.append(p)
            msg = AdHocMessage(
                ["to@example.com"], "Subject", "", "", attachment_paths=paths
            )
        filenames = [
            p.get_filename()
            for p in msg.walk()
            if p.get_content_maintype() == "application"
        ]
        self.assertCountEqual(filenames, ["a.pdf", "b.pdf"])


# ---------------------------------------------------------------------------
# _resolve_orgs
# ---------------------------------------------------------------------------


class ResolveOrgsTests(unittest.TestCase):
    """_resolve_orgs filters and warns correctly."""

    def setUp(self):
        """Set up sample org fixtures."""
        self.pe_orgs = [
            {"cyhy_db_name": "DHS", "report_on": True},
            {"cyhy_db_name": "DOC", "report_on": True},
            {"cyhy_db_name": "DEMO", "report_on": False},
        ]

    @patch.object(email_reports, "LOGGER")
    def test_warns_on_unmatched_name(self, mock_logger):
        """A typo'd org name is dropped with a warning."""
        with patch.object(email_reports, "get_orgs", return_value=self.pe_orgs):
            result = email_reports._resolve_orgs("DHS,TYPO")
        self.assertEqual([o["cyhy_db_name"] for o in result], ["DHS"])
        mock_logger.warning.assert_called_once()
        self.assertIn("TYPO", mock_logger.warning.call_args[0][1])

    @patch.object(email_reports, "LOGGER")
    def test_no_warning_when_all_match(self, mock_logger):
        """No warning when every requested name resolves."""
        with patch.object(email_reports, "get_orgs", return_value=self.pe_orgs):
            result = email_reports._resolve_orgs("DHS,DOC")
        self.assertCountEqual([o["cyhy_db_name"] for o in result], ["DHS", "DOC"])
        mock_logger.warning.assert_not_called()

    def test_all_returns_only_report_on_orgs(self):
        """'all' returns only report_on=True orgs."""
        with patch.object(email_reports, "get_orgs", return_value=self.pe_orgs):
            result = email_reports._resolve_orgs("all")
        self.assertCountEqual([o["cyhy_db_name"] for o in result], ["DHS", "DOC"])
        self.assertNotIn("DEMO", [o["cyhy_db_name"] for o in result])


# ---------------------------------------------------------------------------
# send_ad_hoc_emails
# ---------------------------------------------------------------------------


_UNSET = object()


class SendAdHocEmailsTests(unittest.TestCase):
    """send_ad_hoc_emails failure paths and success path."""

    def setUp(self):
        """Set up SES/S3 stubs, a sample org list, and a connect() mock."""
        self.ses = object()
        self.s3 = object()
        self.bucket = "test-bucket"
        self.job_id = "2026-12-17-test"
        self.orgs = [{"cyhy_db_name": "DHS"}]
        self.to = ["test@example.com"]

        self.connect_patch = patch.object(email_reports, "connect", return_value=None)
        self.connect_patch.start()
        self.addCleanup(self.connect_patch.stop)

    def _send(self, manifest, orgs=None, to=_UNSET, send_impl=_always_succeeds):
        # Use _UNSET sentinel so callers can pass to=None explicitly (contact
        # lookup path) without it being mistaken for "use the default test address".
        resolved_to = self.to if to is _UNSET else to
        with patch.object(
            email_reports, "_download_manifest", return_value=manifest
        ), patch.object(
            email_reports, "_download_attachments", return_value=[]
        ), patch.object(
            email_reports, "send_message", send_impl
        ):
            return email_reports.send_ad_hoc_emails(
                self.ses,
                self.s3,
                self.bucket,
                self.job_id,
                orgs if orgs is not None else self.orgs,
                resolved_to,
            )

    def test_missing_manifest_is_total_failure(self):
        """No manifest → (None, True)."""
        stats, had_failures = self._send(manifest=None)
        self.assertIsNone(stats)
        self.assertTrue(had_failures)

    def test_missing_subject_is_total_failure(self):
        """Manifest without 'subject' → (None, True)."""
        stats, had_failures = self._send(manifest={"html_body": "<p>body</p>"})
        self.assertIsNone(stats)
        self.assertTrue(had_failures)

    def test_blank_subject_is_total_failure(self):
        """Whitespace-only subject → (None, True)."""
        stats, had_failures = self._send(manifest={"subject": "   "})
        self.assertIsNone(stats)
        self.assertTrue(had_failures)

    def test_empty_org_list_is_total_failure(self):
        """Empty org list → (None, True)."""
        stats, had_failures = self._send(manifest={"subject": "Test"}, orgs=[])
        self.assertIsNone(stats)
        self.assertTrue(had_failures)

    def test_successful_send_has_no_failures(self):
        """Clean send reports had_failures=False and a '1/1' summary."""
        stats, had_failures = self._send(manifest={"subject": "Test"})
        self.assertFalse(had_failures)
        self.assertIn("1/1", stats)

    def test_ses_failure_sets_had_failures(self):
        """SES error sets had_failures=True and counts as 0/1."""
        stats, had_failures = self._send(
            manifest={"subject": "Test"}, send_impl=_always_fails
        )
        self.assertTrue(had_failures)
        self.assertIn("0/1", stats)

    def test_no_contacts_sets_had_failures(self):
        """When to=None and DB returns no contacts, the org is counted as a failure."""
        mock_conn = MagicMock()
        with patch.object(
            email_reports, "connect", return_value=mock_conn
        ), patch.object(
            email_reports,
            "get_org_contacts",
            return_value={"DISTRO": [], "TECHNICAL": []},
        ):
            stats, had_failures = self._send(manifest={"subject": "Test"}, to=None)
        self.assertTrue(had_failures)


# ---------------------------------------------------------------------------
# _preflight (run_adhoc_mailer)
# ---------------------------------------------------------------------------


class PreflightTests(unittest.TestCase):
    """run_adhoc_mailer._preflight catches invalid inputs before any AWS calls."""

    def setUp(self):
        """Import run_adhoc_mailer after env vars are set, extract _preflight."""
        # Import here so env vars set above are already in place when db.py loads
        # at module import time -- same reason test_email_reports.py does it this way.
        # Third-Party Libraries
        from tools import run_adhoc_mailer  # pylint: disable=import-outside-toplevel

        self.preflight = run_adhoc_mailer._preflight

    def _args(self, **kwargs):
        """Return a SimpleNamespace of preflight args, overriding defaults with kwargs."""
        defaults = {
            "subject": "Test subject",
            "orgs": "DHS",
            "body_html": None,
            "body_text": None,
            "test_emails": None,
        }
        defaults.update(kwargs)
        return types.SimpleNamespace(**defaults)

    def test_blank_subject_is_error(self):
        """Whitespace-only subject is an error."""
        errors = self.preflight(self._args(subject="  "), [])
        self.assertTrue(any("subject" in e for e in errors))

    def test_blank_orgs_is_error(self):
        """Whitespace-only orgs is an error."""
        errors = self.preflight(self._args(orgs="  "), [])
        self.assertTrue(any("orgs" in e for e in errors))

    def test_blank_test_emails_is_error(self):
        """Blank --test-emails (provided but empty) is an error."""
        errors = self.preflight(self._args(test_emails="  "), [])
        self.assertTrue(any("test-emails" in e for e in errors))

    def test_none_test_emails_is_not_error(self):
        """Omitting --test-emails (None) is not an error."""
        errors = self.preflight(self._args(test_emails=None), [])
        self.assertFalse(any("test-emails" in e for e in errors))

    def test_no_body_is_error(self):
        """Providing neither --body-html nor --body-text is an error."""
        errors = self.preflight(self._args(body_html=None, body_text=None), [])
        self.assertTrue(any("body" in e.lower() for e in errors))

    def test_missing_attachment_is_error(self):
        """A nonexistent attachment path is an error."""
        errors = self.preflight(
            self._args(body_html="x.html"), [Path("/nonexistent/file.pdf")]
        )
        self.assertTrue(any("not found" in e for e in errors))

    def test_valid_args_produce_no_errors(self):
        """Valid subject, orgs, and an existing body file produce no errors."""
        with tempfile.NamedTemporaryFile(suffix=".html") as f:
            errors = self.preflight(self._args(body_html=f.name), [])
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()

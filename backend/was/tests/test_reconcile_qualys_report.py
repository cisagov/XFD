"""Operator preview, attachment and failure boundaries for Qualys reconciliation."""

# Standard Python Libraries
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

# Third-Party Libraries
# First-Party Libraries
from was_reports.commands import reconcile_qualys_report as recovery
from was_reports.data.qualys_reconciliation import ReconciliationState
from was_reports.qualys.report_data import QualysReportCreationUncertainError


def search_response(records: str = "", count: int = 0) -> str:
    """Build the paginated Qualys envelope used by the operator's exact search."""
    return (
        "<ServiceResponse><responseCode>SUCCESS</responseCode>"
        f"<count>{count}</count><hasMoreRecords>false</hasMoreRecords>"
        f"<data><list>{records}</list></data></ServiceResponse>"
    )


MATCH = "<Report><id>73</id><name>WAS-PARENT_CHILD-RUN-42-DETAIL</name><format>PDF</format></Report>"


class QualysReconciliationTests(unittest.TestCase):
    """Exercise the operator decisions with real Qualys response parsing."""

    def setUp(self) -> None:
        """Prepare a failed child target run and observe each database mutation."""
        self.conn = MagicMock()
        self.client = MagicMock()
        self.state = ReconciliationState(
            report_run_id=42,
            artifact_label="detail",
            target_tag="PARENT_CHILD",
            target_id=700,
            completed_at=datetime.now(timezone.utc) - timedelta(days=1),
            replacement_requested=False,
            tracker_id=35,
            governing_tag="PARENT",
        )
        self.read = self.enterContext(
            patch.object(recovery, "get_reconciliation_state", return_value=self.state)
        )
        self.attach = self.enterContext(patch.object(recovery, "attach_report_id"))
        self.claim = self.enterContext(patch.object(recovery, "claim_replacement"))

    def run_reconcile(self, **options) -> str:
        """Execute the command's core with the selected flags."""
        return recovery.reconcile(self.conn, self.client, 42, "detail", **options)

    def test_preview_then_attach_exact_match(self) -> None:
        """Use the actual child tag, and repeat the search during apply."""
        self.client.request.return_value = search_response(MATCH, 1).replace(
            "<hasMoreRecords>false</hasMoreRecords>", "<isDone>true</isDone>"
        )
        self.assertIn("ID 73", self.run_reconcile())
        self.attach.assert_not_called()
        self.assertIn("ID 73", self.run_reconcile(apply=True, replace=True))
        self.attach.assert_called_once_with(self.conn, self.state, "73")
        self.claim.assert_not_called()
        for request in self.client.request.call_args_list:
            self.assertEqual(request.args[0].endpoint, "/search/was/report")
            self.assertIn("WAS-PARENT_CHILD-RUN-42-DETAIL", request.args[0].payload)
        self.assertEqual(self.client.request.call_count, 2)

    def test_empty_preview_and_attach_only_do_not_create(self) -> None:
        """Require replacement authorization even for an old, eligible failure."""
        self.client.request.return_value = search_response()
        self.assertIn("zero matches", self.run_reconcile())
        with self.assertRaisesRegex(ValueError, "--replace"):
            self.run_reconcile(apply=True)
        self.claim.assert_not_called()
        self.attach.assert_not_called()

    def test_recent_and_spent_claims_cannot_create(self) -> None:
        """Reject premature and repeated creates before looking up the target."""
        self.client.request.return_value = search_response()
        for state in (
            replace(self.state, completed_at=datetime.now(timezone.utc)),
            replace(self.state, replacement_requested=True),
        ):
            self.read.return_value = state
            with self.subTest(state=state), self.assertRaises(ValueError):
                self.run_reconcile(apply=True, replace=True)
        self.claim.assert_not_called()
        self.assertEqual(self.client.request.call_count, 2)

    def test_inconclusive_results_do_not_authorize_a_replacement(self) -> None:
        """Hold on duplicates, truncated pages, unexpected records or inconsistent counts."""
        for response in (
            search_response(MATCH + MATCH, 2),
            search_response(MATCH, 3),
            search_response().replace(">false<", ">true<"),
            search_response().replace("<data>", "<isDone>false</isDone><data>"),
            search_response("<Unexpected/>"),
            search_response(MATCH.replace("PARENT_CHILD", "PARENT"), 1),
            search_response(MATCH.replace("73</id>", "73</id><id>89</id>"), 1),
            "<ServiceResponse><responseCode>SUCCESS</responseCode></ServiceResponse>",
        ):
            self.client.request.return_value = response
            with self.subTest(response=response), self.assertRaises(
                (ValueError, QualysReportCreationUncertainError)
            ):
                self.run_reconcile(apply=True, replace=True)
        self.claim.assert_not_called()
        self.attach.assert_not_called()

    def test_wrong_target_id_does_not_consume_the_claim(self) -> None:
        """Catch a reassigned Qualys tag before preparing a replacement request."""
        self.client.request.side_effect = [
            search_response(),
            "<ServiceResponse><responseCode>SUCCESS</responseCode><count>1</count>"
            "<data><Tag><id>701</id><name>PARENT_CHILD</name></Tag></data></ServiceResponse>",
        ]
        with self.assertRaisesRegex(ValueError, "target ID"):
            self.run_reconcile(apply=True, replace=True)
        self.claim.assert_not_called()
        self.attach.assert_not_called()

    def test_xml_replacement_uses_the_original_target_and_artifact(self) -> None:
        """Create the XML sibling with the production template and persist its returned ID."""
        state = replace(self.state, artifact_label="xml")
        self.read.return_value = state
        claimed = replace(state, replacement_requested=True)
        self.claim.return_value = claimed
        self.client.request.side_effect = [
            search_response(),
            "<ServiceResponse><responseCode>SUCCESS</responseCode><count>1</count>"
            "<data><Tag><id>700</id><name>PARENT_CHILD</name></Tag></data></ServiceResponse>",
            "<ServiceResponse><responseCode>SUCCESS</responseCode><data><Report>"
            "<id>731</id></Report></data></ServiceResponse>",
        ]
        recovery.reconcile(
            self.conn,
            self.client,
            42,
            "xml",
            apply=True,
            replace=True,
            resource_root=Path(__file__).resolve().parents[1]
            / "src/was_reports/resources",
        )
        creation = self.client.request.call_args.args[0]
        self.assertEqual(creation.endpoint, "/create/was/report")
        self.assertFalse(creation.retry_safe)
        self.assertIn("WAS-PARENT_CHILD-RUN-42-XML", creation.payload)
        self.assertIn("<id>700</id>", creation.payload)
        self.assertIn("<format>XML</format>", creation.payload)
        self.assertIn(recovery.report_data.WEBAPP_REPORT_TEMPLATE_ID, creation.payload)
        self.attach.assert_called_once_with(self.conn, claimed, "731")

    def test_invalid_flags_fail_before_opening_connections(self) -> None:
        """Require explicit apply and a positive run ID at the CLI boundary."""
        with patch.object(recovery, "connect") as connect:
            for arguments in (
                ["--report-run-id", "0", "--artifact", "xml"],
                ["--report-run-id", "42", "--artifact", "xml", "--replace"],
            ):
                with self.subTest(arguments=arguments), self.assertRaises(SystemExit):
                    recovery.main(arguments)
        connect.assert_not_called()

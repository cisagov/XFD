"""Opt-in real PostgreSQL tests for tracker uniqueness and operation ownership."""

# Standard Python Libraries
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
import os
from pathlib import Path
import tempfile
from threading import Barrier, Event
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

# Third-Party Libraries
from openpyxl import Workbook
import psycopg2
from psycopg2 import sql
from requests.exceptions import ReadTimeout
from was_reports.commands import batch_runner, capacity_test, reconcile_qualys_report
from was_reports.commands import recover_interrupted_batch as recovery
from was_reports.commands import resume_reconciled_reports as resume
from was_reports.data import (
    manual_recovery,
    report_runs,
    standalone_targets,
    tracker_corrections,
)
from was_reports.data import daily_report_tracker as tracker
from was_reports.qualys.qualys_admin import WebAppIdentity
from was_reports.qualys.qualys_client import (
    QUALYS_INVALID_CREDENTIALS_EXIT_CODE,
    QualysInvalidCredentialsError,
)
from was_reports.reporting import analyst_summaries
from was_reports.tracker import tracker_import, update_service
from was_reports.tracker.models import TrackerItem
from was_reports.utils import database


@unittest.skipUnless(
    os.environ.get("WAS_TEST_DATABASE_DSN"), "Requires isolated PostgreSQL"
)
class PostgresIntegrationTests(unittest.TestCase):
    """Exercise actual SQL in a disposable schema, never application tables."""

    def setUp(self) -> None:
        """Create a unique test schema using an explicitly supplied test database."""
        self.schema = "was_test_{}".format(uuid4().hex)
        self.connection = psycopg2.connect(os.environ["WAS_TEST_DATABASE_DSN"])
        if not self.connection.info.dbname.startswith("was_test_"):
            self.connection.close()
            self.fail("Use a disposable database with a was_test_ name.")
        with self.connection.cursor() as cursor:
            cursor.execute(
                sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema))
            )
            cursor.execute(
                sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema))
            )
            schema_path = (
                Path(__file__).parents[1] / "schema/stakeholders_table_creation.sql"
            )
            cursor.execute(schema_path.read_text())
            cursor.execute(
                "INSERT INTO was_stakeholders "
                "(tag, ci_type, testing_sector, frequency, state) "
                "VALUES ('TEST', 'TEST', 'TEST', 'TEST', 'DC')"
            )
        self.connection.commit()

    def test_standalone_creation_reuses_target_and_password(self) -> None:
        """Exercise the real standalone insert/reuse SQL in this isolated schema."""
        with patch.object(
            standalone_targets, "connect", return_value=self.connection
        ), patch.object(standalone_targets, "close"), patch.object(
            standalone_targets, "normalized_recipient", side_effect=lambda value: value
        ):
            first = standalone_targets.create_standalone_request(
                "OTHER", 12345, "analyst@example.gov"
            )
            with self.assertRaises(report_runs.ActiveReportOperationError):
                standalone_targets.create_standalone_request("OTHER", 12345, None)
            report_runs.complete_report_run(
                first.run.id,
                self.connection,
                output_path="s3://test/standalone.pdf",
                artifact_type="pdf",
                generation_token=first.run.generation_token,
            )
            second = standalone_targets.create_standalone_request("OTHER", 12345, None)
        self.assertEqual(first.password, second.password)
        self.assertEqual(first.delivery_email, second.delivery_email)
        self.assertNotEqual(first.run.id, second.run.id)
        with self.connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM was_standalone_report_targets")
            self.assertEqual(cursor.fetchone()[0], 1)

    def test_authoritative_schema_seeds_active_special_cases(self) -> None:
        """Create all required deletion exemptions from the authoritative SQL."""
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT value, active FROM was_special_cases "
                "WHERE value = ANY(%s) ORDER BY value",
                (["CROSSFEED", "CBOE", "SCCCS"],),
            )
            rows = cursor.fetchall()

        self.assertEqual(
            rows,
            [("CBOE", True), ("CROSSFEED", True), ("SCCCS", True)],
        )

    def test_standalone_claim_does_not_require_stakeholder(self) -> None:
        """Standalone delivery resolves its target and cannot join the daily queue."""
        with self.connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO was_standalone_report_targets "
                "(qualys_tag_id, tag, report_password, delivery_email) "
                "VALUES (999, 'NOT_ENROLLED', 'ExactPassword!', 'analyst@example.gov') RETURNING id"
            )
            target_id = cursor.fetchone()[0]
            cursor.execute(
                "INSERT INTO was_report_runs (standalone_target_id, delivery_purpose, status, "
                "artifact_type, output_path) VALUES (%s, 'standalone', 'completed', 'pdf', "
                "'s3://test/report.pdf') RETURNING id",
                (target_id,),
            )
            run_id = cursor.fetchone()[0]
        self.connection.commit()
        self.assertEqual(
            report_runs.list_report_runs_ready_for_email(self.connection), []
        )
        self.assertIsNone(report_runs.claim_report_run_email(run_id, self.connection))
        claimed = report_runs.claim_report_run_email(
            run_id, self.connection, delivery_purpose="standalone"
        )
        self.assertEqual(claimed.stakeholder_tag, "NOT_ENROLLED")
        self.assertEqual(claimed.report_password, "ExactPassword!")
        self.assertEqual(claimed.distro_email, "analyst@example.gov")
        report_runs.mark_report_run_emailed(
            run_id,
            "message",
            self.connection,
            email_claim_token=claimed.email_claim_token,
        )
        with self.connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM was_daily_report_tracker")
            self.assertEqual(cursor.fetchone()[0], 0)
            cursor.execute(
                "SELECT COUNT(*) FROM was_stakeholders WHERE tag = 'NOT_ENROLLED'"
            )
            self.assertEqual(cursor.fetchone()[0], 0)

    def test_customer_history_includes_descendants_and_terminates_cycles(self) -> None:
        """All-history lookup follows parent links, not tag-name prefixes."""
        with self.connection.cursor() as cursor:
            for tag, parent in [
                ("PARENT", None),
                ("CHILD", "PARENT"),
                ("GRAND", "CHILD"),
                ("PARENT_OTHER", None),
            ]:
                cursor.execute(
                    "INSERT INTO was_stakeholders (tag, parent_tag, ci_type, testing_sector, frequency, state) "
                    "VALUES (%s, %s, 'TEST', 'TEST', 'TEST', 'DC')",
                    (tag, parent),
                )
                cursor.execute(
                    "INSERT INTO was_daily_report_tracker (tag, data_pull_date) VALUES (%s, '2000-01-01')",
                    (tag,),
                )
            cursor.execute(
                "UPDATE was_stakeholders SET parent_tag = 'GRAND' WHERE tag = 'PARENT'"
            )
        self.connection.commit()
        rows = tracker.list_tracker_table_rows(
            self.connection,
            None,
            limit=None,
            stakeholder_tag="PARENT",
            include_children=True,
        )
        self.assertEqual({row.tag for row in rows}, {"PARENT", "CHILD", "GRAND"})
        rows = tracker.list_tracker_table_rows(
            self.connection, None, limit=None, stakeholder_tag="PARENT"
        )
        self.assertEqual([row.tag for row in rows], ["PARENT"])

    def test_tracker_correction_updates_only_unclaimed_rows(self) -> None:
        """Real correction SQL preserves claim history and checks the inspected row."""
        with self.connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO was_daily_report_tracker (tag, status, report_scan_notes) "
                "VALUES ('TEST', 'Error', 'needs review') RETURNING id"
            )
            tracker_id = cursor.fetchone()[0]
        self.connection.commit()
        expected = tracker.get_tracker_record_by_id(tracker_id, self.connection)
        with patch.object(
            tracker_corrections, "connect", return_value=self.connection
        ), patch.object(tracker_corrections, "close"):
            tracker_corrections.correct_tracker_row(
                tracker_id,
                {"status": "Finished", "report_scan_notes": None},
                expected=expected,
            )
            changed = tracker.get_tracker_record_by_id(tracker_id, self.connection)
            self.assertEqual(changed["status"], "Finished")
            self.assertIsNone(changed["report_scan_notes"])
            report_runs.create_report_run(
                "TEST", None, self.connection, source_tracker_id=tracker_id
            )
            expected = tracker.get_tracker_record_by_id(tracker_id, self.connection)
            with self.assertRaisesRegex(ValueError, "report run already exists"):
                tracker_corrections.correct_tracker_row(
                    tracker_id, {"status": "Error"}, expected=expected
                )

    def tearDown(self) -> None:
        """Remove only this test's uniquely named schema."""
        self.connection.rollback()
        with self.connection.cursor() as cursor:
            cursor.execute(
                sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema))
            )
        self.connection.commit()
        self.connection.close()

    def connect(self):
        """Create an independent connection scoped to the private test schema."""
        connection = psycopg2.connect(os.environ["WAS_TEST_DATABASE_DSN"])
        with connection.cursor() as cursor:
            cursor.execute(
                sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema))
            )
        connection.commit()
        return connection

    def tracker_row(self, execution: str = "first", tag: str = "TEST") -> int:
        """Insert one stable execution fixture."""
        return tracker.insert_daily_report_tracker_row(
            conn=self.connection,
            row=tracker.DailyReportTrackerRow(
                tag=tag, data_pull_date=date.today(), scan_execution_key=execution
            ),
        )

    def test_concurrent_execution_insert_preserves_single_row(self) -> None:
        """Two refreshes cannot create two rows for the same scan execution."""
        barrier = Barrier(2)

        def insert() -> int:
            """Race independent database transactions on the execution constraint."""
            connection = self.connect()
            try:
                barrier.wait(timeout=5)
                return tracker.insert_daily_report_tracker_row(
                    conn=connection,
                    row=tracker.DailyReportTrackerRow(
                        tag="TEST", scan_execution_key="same"
                    ),
                )
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda unused: insert(), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertNotEqual(results[0], self.tracker_row("next"))

    def test_two_operators_can_only_submit_one_qualys_replacement(self) -> None:
        """Race two empty searches, lose the create response, then recover the same run."""
        tracker_id = self.tracker_row("stuck")
        self.tracker_row("later-scan")
        with self.connection, self.connection.cursor() as cursor:
            cursor.execute(
                """INSERT INTO was_report_runs
                   (source_tracker_id, stakeholder_tag, status, error_message, completed_at,
                    qualys_detail_report_status, qualys_xml_report_id)
                   VALUES (%s, 'TEST', 'failed', 'QualysReportCreationUncertainError',
                           NOW() - INTERVAL '1 day', 'CREATE_REQUESTED', '100')
                   RETURNING id""",
                (tracker_id,),
            )
            run_id = cursor.fetchone()[0]
        empty_search = (
            "<ServiceResponse><responseCode>SUCCESS</responseCode>"
            "<count>0</count><isDone>true</isDone></ServiceResponse>"
        )
        searches = Barrier(2)
        create = Mock(side_effect=ReadTimeout("Dropped response"))

        def respond(request):
            """Release both operators after they have read the same unclaimed state."""
            if request.endpoint == "/search/was/report":
                searches.wait(timeout=10)
                return empty_search
            if request.endpoint == "search/am/tag":
                return (
                    "<ServiceResponse><responseCode>SUCCESS</responseCode><count>1</count>"
                    "<data><Tag><name>TEST</name><id>17</id></Tag></data></ServiceResponse>"
                )
            self.assertEqual(request.endpoint, "/create/was/report")
            return create(request)

        client = Mock()
        client.request.side_effect = respond
        resources = Path(__file__).resolve().parents[1] / "src/was_reports/resources"

        def apply_replacement():
            """Use a separate PostgreSQL session for each simulated operator."""
            with closing(self.connect()) as operator_connection:
                try:
                    reconcile_qualys_report.reconcile(
                        operator_connection,
                        client,
                        run_id,
                        "detail",
                        apply=True,
                        replace=True,
                        resource_root=resources,
                    )
                except (ValueError, ReadTimeout) as error:
                    return type(error)
            self.fail("Neither operator should have received a replacement ID.")

        with ThreadPoolExecutor(max_workers=2) as executor:
            operators = [executor.submit(apply_replacement) for unused in range(2)]
            self.assertCountEqual(
                [operator.result(timeout=20) for operator in operators],
                [ReadTimeout, ValueError],
            )
        create.assert_called_once()
        self.assertIsNone(
            report_runs.retry_failed_report_run_for_tracker(tracker_id, self.connection)
        )
        client.request.side_effect = None
        client.request.return_value = empty_search
        with self.assertRaisesRegex(ValueError, "already requested"):
            reconcile_qualys_report.reconcile(
                self.connection, client, run_id, "detail", apply=True, replace=True
            )
        client.request.return_value = (
            "<ServiceResponse><responseCode>SUCCESS</responseCode><count>1</count>"
            f"<data><Report><id>219</id><name>WAS-TEST-RUN-{run_id}-DETAIL</name>"
            "<format>PDF</format></Report></data><isDone>true</isDone></ServiceResponse>"
        )
        reconcile_qualys_report.reconcile(
            self.connection, client, run_id, "detail", apply=True
        )
        resumed = report_runs.retry_failed_report_run_for_tracker(
            tracker_id, self.connection
        )
        self.assertIsNotNone(resumed)
        self.assertEqual(resumed.id, run_id)
        state = report_runs.get_qualys_report_polling_state(run_id, self.connection)
        self.assertEqual((state.detail_report_id, state.xml_report_id), ("219", "100"))

    def test_tracker_import_and_writer_use_one_lock_order(self) -> None:
        """A same-tag import and writer complete without a table/advisory deadlock."""
        with tempfile.TemporaryDirectory() as directory:
            input_path = Path(directory) / "tracker.xlsx"
            workbook = Workbook()
            worksheet = workbook.active
            worksheet.append(list(tracker_import.WORKBOOK_HEADERS))
            worksheet.append(
                [
                    date.today(),
                    "TEST",
                    "Legacy TEST Scan",
                    None,
                    "Finished",
                    "Successful",
                    None,
                    None,
                    date.today(),
                    None,
                    None,
                    None,
                    None,
                    "1",
                    "Results",
                    None,
                    None,
                    None,
                    501,
                    None,
                ]
            )
            workbook.save(input_path)

            import_connection = self.connect()
            writer_connection = self.connect()
            import_waiting = Event()
            original_lock = tracker.lock_tracker_tag
            original_lock(writer_connection, "TEST")

            def import_lock(connection, stakeholder_tag: str) -> None:
                """Signal immediately before the importer waits for the tag."""
                import_waiting.set()
                original_lock(connection, stakeholder_tag)

            try:
                with patch.object(
                    tracker_import, "connect", return_value=import_connection
                ), patch.object(tracker_import, "close"), patch.object(
                    tracker_import, "lock_tracker_tag", side_effect=import_lock
                ):
                    with ThreadPoolExecutor(max_workers=2) as executor:
                        imported = executor.submit(
                            tracker_import.import_tracker_workbook,
                            input_path,
                        )
                        self.assertTrue(import_waiting.wait(timeout=5))
                        written = executor.submit(
                            tracker.insert_daily_report_tracker_row,
                            tracker.DailyReportTrackerRow(
                                tag="TEST",
                                scan_execution_key="live-writer",
                            ),
                            writer_connection,
                        )
                        self.assertGreater(written.result(timeout=5), 0)
                        self.assertEqual(imported.result(timeout=5).inserted_rows, 1)
            finally:
                import_connection.close()
                writer_connection.close()

    def test_same_tag_report_creations_share_one_generation_slot(self) -> None:
        """Due and tracker paths cannot create overlapping same-tag generations."""
        tracker_id = self.tracker_row("generation-slot")
        barrier = Barrier(2)

        def create_run(scheduled: bool):
            """Race two supported creation identities on independent connections."""
            connection = self.connect()
            try:
                barrier.wait(timeout=5)
                return report_runs.create_report_run(
                    "TEST",
                    1720000001 if scheduled else None,
                    connection,
                    source_tracker_id=None if scheduled else tracker_id,
                )
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(create_run, (True, False)))

        self.assertEqual(sum(result is not None for result in results), 1)
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) FROM was_report_runs "
                "WHERE stakeholder_tag = 'TEST' AND status = 'running'"
            )
            self.assertEqual(cursor.fetchone()[0], 1)

    def test_newer_tracker_write_precedes_automated_claim_recheck(self) -> None:
        """A concurrent newer row makes an older automated claim ineligible."""
        older_id = tracker.insert_daily_report_tracker_row(
            conn=self.connection,
            row=tracker.DailyReportTrackerRow(
                tag="TEST",
                scan_name="older",
                status="Finished",
                result="Successful",
                data_pull_date=date.today(),
                scan_start_date=date.today(),
                schedule_id=101,
                scan_execution_key="older-automated",
            ),
        )
        writer_connection = self.connect()
        claim_connection = self.connect()
        claim_waiting = Event()
        original_lock = tracker.lock_tracker_tag
        original_lock(writer_connection, "TEST")

        def observed_lock(connection, stakeholder_tag: str) -> None:
            """Signal immediately before the claim blocks on the writer lock."""
            if connection is claim_connection:
                claim_waiting.set()
            original_lock(connection, stakeholder_tag)

        try:
            with patch.object(
                tracker, "lock_tracker_tag", side_effect=observed_lock
            ), patch(
                "was_reports.utils.database.connect", return_value=claim_connection
            ), patch(
                "was_reports.utils.database.close"
            ):
                with ThreadPoolExecutor(max_workers=1) as executor:
                    claim = executor.submit(
                        report_runs.create_report_run_for_tracker,
                        "TEST",
                        older_id,
                        True,
                        7,
                    )
                    self.assertTrue(claim_waiting.wait(timeout=5))
                    tracker.insert_daily_report_tracker_row(
                        conn=writer_connection,
                        row=tracker.DailyReportTrackerRow(
                            tag="TEST",
                            scan_name="newer",
                            status="Finished",
                            result="Successful",
                            data_pull_date=date.today(),
                            scan_start_date=date.today(),
                            schedule_id=102,
                            scan_execution_key="newer-automated",
                        ),
                    )
                    self.assertIsNone(claim.result(timeout=5))
            with self.connection.cursor() as cursor:
                cursor.execute(
                    "SELECT COUNT(*) FROM was_report_runs WHERE source_tracker_id = %s",
                    (older_id,),
                )
                self.assertEqual(cursor.fetchone()[0], 0)
        finally:
            writer_connection.close()
            claim_connection.close()

    def test_newer_tracker_write_precedes_manual_recovery_recheck(self) -> None:
        """Manual recovery cannot reclaim a run superseded during its claim."""
        note = next(
            iter(manual_recovery.FAILURE_NOTES[manual_recovery.QUALYS_READ_TIMEOUT])
        )
        older_id = tracker.insert_daily_report_tracker_row(
            conn=self.connection,
            row=tracker.DailyReportTrackerRow(
                tag="TEST",
                scan_name="older recovery",
                status="Finished",
                result="Successful",
                report_scan_notes=note,
                data_pull_date=date.today(),
                scan_start_date=date.today(),
                schedule_id=201,
                scan_execution_key="older-recovery",
            ),
        )
        with self.connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO was_report_runs "
                "(stakeholder_tag, source_tracker_id, status, email_status, "
                "error_message, delivery_purpose) "
                "VALUES ('TEST', %s, 'failed', 'failed', 'ReadTimeout', 'customer') "
                "RETURNING id",
                (older_id,),
            )
            report_run_id = cursor.fetchone()[0]
        self.connection.commit()
        writer_connection = self.connect()
        recovery_connection = self.connect()
        recovery_waiting = Event()
        original_lock = tracker.lock_tracker_tag
        original_lock(writer_connection, "TEST")

        def observed_lock(connection, stakeholder_tag: str) -> None:
            """Signal immediately before recovery blocks on the writer lock."""
            recovery_waiting.set()
            original_lock(connection, stakeholder_tag)

        try:
            with patch.object(
                manual_recovery, "lock_tracker_tag", side_effect=observed_lock
            ):
                with ThreadPoolExecutor(max_workers=1) as executor:
                    recovery = executor.submit(
                        manual_recovery.claim_manual_report_recovery,
                        recovery_connection,
                        older_id,
                        manual_recovery.QUALYS_READ_TIMEOUT,
                        7,
                    )
                    self.assertTrue(recovery_waiting.wait(timeout=5))
                    tracker.insert_daily_report_tracker_row(
                        conn=writer_connection,
                        row=tracker.DailyReportTrackerRow(
                            tag="TEST",
                            scan_name="newer recovery",
                            status="Finished",
                            result="Successful",
                            data_pull_date=date.today(),
                            scan_start_date=date.today(),
                            schedule_id=202,
                            scan_execution_key="newer-recovery",
                        ),
                    )
                    self.assertIsNone(recovery.result(timeout=5))
            with self.connection.cursor() as cursor:
                cursor.execute(
                    "SELECT status FROM was_report_runs WHERE id = %s",
                    (report_run_id,),
                )
                self.assertEqual(cursor.fetchone()[0], "failed")
                cursor.execute(
                    "SELECT report_scan_notes FROM was_daily_report_tracker WHERE id = %s",
                    (older_id,),
                )
                self.assertEqual(cursor.fetchone()[0], note)
        finally:
            writer_connection.close()
            recovery_connection.close()

    def credential_alert_sender(self) -> Mock:
        """Keep real batch claims in the test schema and replace analyst lookup and SES."""
        self.enterContext(
            patch.object(analyst_summaries, "connect", side_effect=self.connect)
        )
        self.enterContext(
            patch.object(
                analyst_summaries, "_recipients", return_value=["analyst@example.gov"]
            )
        )
        self.enterContext(patch.object(analyst_summaries, "create_ses_client"))
        return self.enterContext(patch("was_mailer.email_reports.send_message"))

    def credential_alert_state(self, batch_id: str) -> tuple:
        """Read the committed alert and summary claims from an independent session."""
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT credential_alert_status, credential_alert_message_id, "
                "tracker_summary_status, final_summary_status "
                "FROM was_batch_runs WHERE batch_id=%s",
                (batch_id,),
            )
            return cursor.fetchone()

    def test_concurrent_credential_alerts_claim_once_per_batch(self) -> None:
        """Allow one SES request per batch without consuming either summary claim."""
        send = self.credential_alert_sender()
        send.side_effect = ["first-message", "second-message"]
        first_batch = str(uuid4())
        second_batch = str(uuid4())
        for batch_id in (first_batch, second_batch):
            analyst_summaries.start_batch(
                batch_id, worker_count=2, run_mode="production"
            )
        barrier = Barrier(2)

        def alert() -> bool:
            """Race independent connections against the same pending batch alert."""
            barrier.wait(timeout=5)
            return analyst_summaries.send_credential_alert(
                batch_id=first_batch, source_email="source@example.gov"
            )

        with ThreadPoolExecutor(max_workers=2) as executor:
            attempts = [executor.submit(alert) for unused in range(2)]
            self.assertCountEqual(
                [attempt.result() for attempt in attempts], [True, False]
            )
        send.assert_called_once()
        self.assertEqual(
            self.credential_alert_state(first_batch),
            ("sent", "first-message", "pending", "pending"),
        )
        self.assertTrue(
            analyst_summaries.send_credential_alert(
                batch_id=second_batch, source_email="source@example.gov"
            )
        )
        self.assertEqual(send.call_count, 2)
        self.assertEqual(
            self.credential_alert_state(second_batch),
            ("sent", "second-message", "pending", "pending"),
        )

    def test_repeated_replay_uses_one_credential_alert(self) -> None:
        """A replay ID retains its alert claim across separate invocations."""
        send = self.credential_alert_sender()
        send.return_value = "replay-message"
        replay_id = str(uuid4())
        recipient = "analyst@example.gov"
        with self.connection, self.connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO was_test_replay_batches (replay_id, recipient) VALUES (%s, %s)",
                (replay_id, recipient),
            )
        for expected in (True, False):
            self.assertEqual(
                analyst_summaries.send_credential_alert(
                    replay_id=replay_id,
                    source_email="source@example.gov",
                    override_recipients=recipient,
                ),
                expected,
            )
        send.assert_called_once()
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT credential_alert_status, credential_alert_message_id "
                "FROM was_test_replay_batches WHERE replay_id=%s",
                (replay_id,),
            )
            self.assertEqual(cursor.fetchone(), ("sent", "replay-message"))

    def test_uncertain_credential_alert_is_held_without_retry(self) -> None:
        """Prevent a later invocation from resending after an ambiguous SES failure."""
        send = self.credential_alert_sender()
        send.side_effect = ReadTimeout("private transport detail")
        batch_id = str(uuid4())
        analyst_summaries.start_batch(batch_id, worker_count=1, run_mode="production")
        with self.assertRaises(RuntimeError) as caught:
            analyst_summaries.send_credential_alert(
                batch_id=batch_id, source_email="source@example.gov"
            )
        self.assertNotIn("private transport detail", str(caught.exception))
        self.assertFalse(
            analyst_summaries.send_credential_alert(
                batch_id=batch_id, source_email="source@example.gov"
            )
        )
        send.assert_called_once()
        self.assertEqual(
            self.credential_alert_state(batch_id),
            ("held", None, "pending", "pending"),
        )

    def resume_run_ids(self) -> list[int]:
        """Seed two direct retries and a reconciled report under one owner."""
        run_ids = []
        for tag in ("TEST_FIRST", "TEST_DIRECT", "TEST_RECONCILED"):
            tracker_id = self.tracker_row(tag, tag=tag)
            run = report_runs.create_report_run(
                "TEST",
                None,
                self.connection,
                source_tracker_id=tracker_id,
                report_target_tag=tag,
            )
            reconciled = tag == "TEST_RECONCILED"
            with self.connection, self.connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE was_report_runs SET qualys_detail_report_status=%s, "
                    "qualys_detail_report_id=%s WHERE id=%s",
                    (
                        "FINISHED" if reconciled else "CREATE_REQUESTED",
                        "12345" if reconciled else None,
                        run.id,
                    ),
                )
            report_runs.fail_report_run(
                run.id,
                "QualysReportCreationUncertainError" if reconciled else "HTTPError",
                self.connection,
                generation_token=run.generation_token,
            )
            run_ids.append(run.id)
        return run_ids

    def test_resume_late_claim_failure_rolls_back_every_reset(self) -> None:
        """An intervening tracker correction must prevent any generation or delivery."""
        run_ids = self.resume_run_ids()
        with self.connection.cursor() as cursor:
            cursor.execute("SELECT * FROM was_report_runs ORDER BY id")
            before = cursor.fetchall()
        original_lock = resume.lock_resume_selection

        def change_after_preview(conn, selection):
            """Simulate a second operator correcting the last note before the locks."""
            with self.connection, self.connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE was_daily_report_tracker SET report_scan_notes = %s "
                    "WHERE id = (SELECT source_tracker_id FROM was_report_runs WHERE id = %s)",
                    ("Operator correction", selection[-1]),
                )
            return original_lock(conn, selection)

        with patch.object(resume, "connect", side_effect=self.connect), patch.object(
            resume, "configure_logging"
        ), patch.object(
            resume, "require_env", return_value="source@example.gov"
        ), patch.object(
            resume, "lock_resume_selection", side_effect=change_after_preview
        ), patch.object(
            resume, "run_recent_scan_reports"
        ) as process:
            status = resume.main(
                [
                    "--run-ids",
                    ",".join(map(str, run_ids)),
                    "--apply",
                    "--confirm",
                    resume.CONFIRMATION,
                    "--send-email",
                ]
            )
        self.assertEqual(status, 1)
        process.assert_not_called()
        with self.connection.cursor() as cursor:
            cursor.execute("SELECT * FROM was_report_runs ORDER BY id")
            self.assertEqual(cursor.fetchall(), before)
            cursor.execute(
                "SELECT report_scan_notes FROM was_daily_report_tracker ORDER BY id"
            )
            notes = [row[0] for row in cursor.fetchall()]
            self.assertEqual(notes[-1], "Operator correction")
            self.assertTrue(all("HTTPError" in note for note in notes[:-1]))

    def test_resume_cleanup_respects_changed_owner_and_tracker(self) -> None:
        """An old lease must never overwrite a replacement claim or a later note."""
        run_ids = self.resume_run_ids()
        originals = resume.lock_resume_selection(self.connection, tuple(run_ids))
        claimed = []
        for run_id in run_ids[:2]:
            result = resume.claim_failed_creation_run_reset(
                self.connection, run_id, commit=False
            )
            self.assertIsNotNone(result)
            claimed.append(result[1])
        self.connection.commit()
        self.assertTrue(resume.refresh_resume_claims(self.connection, claimed))
        with self.connection, self.connection.cursor() as cursor:
            cursor.execute(
                "UPDATE was_report_runs SET generation_token = %s WHERE id = %s",
                ("replacement", run_ids[0]),
            )
            cursor.execute(
                "UPDATE was_daily_report_tracker SET report_scan_notes = %s WHERE id = %s",
                ("Operator correction", originals[run_ids[1]].tracker_id),
            )
        self.assertFalse(resume.refresh_resume_claims(self.connection, claimed))
        for run in claimed:
            self.assertFalse(
                resume.restore_unstarted_resume(self.connection, originals[run.id], run)
            )
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT runs.generation_token, tracker.report_scan_notes FROM was_report_runs runs "
                "JOIN was_daily_report_tracker tracker ON tracker.id = runs.source_tracker_id "
                "WHERE runs.id = ANY(%s) ORDER BY runs.id",
                (run_ids[:2],),
            )
            self.assertEqual(
                cursor.fetchall(),
                [
                    ("replacement", None),
                    (claimed[1].generation_token, "Operator correction"),
                ],
            )

    def test_resume_rejection_preserves_unstarted_runs(self) -> None:
        """Keep both direct and reconciled retries eligible after an earlier rejection."""
        self.enterContext(patch.object(analyst_summaries, "send_credential_alert"))
        run_ids = self.resume_run_ids()

        def unstarted_state():
            """Compare the original leases, failure evidence and tracker notes."""
            with self.connection.cursor() as cursor:
                cursor.execute(
                    "SELECT runs.*, tracker.report_scan_notes, tracker.digest_revision "
                    "FROM was_report_runs runs JOIN was_daily_report_tracker tracker "
                    "ON tracker.id = runs.source_tracker_id "
                    "WHERE runs.id = ANY(%s) ORDER BY runs.id",
                    (run_ids[1:],),
                )
                return cursor.fetchall()

        before = unstarted_state()
        with patch.object(resume, "connect", side_effect=self.connect), patch.object(
            database, "connect", side_effect=self.connect
        ), patch.object(resume, "configure_logging"), patch.object(
            resume, "require_env", return_value="source@example.gov"
        ), patch.object(
            batch_runner,
            "generate_report_output",
            side_effect=QualysInvalidCredentialsError(),
        ) as generate, patch.object(
            batch_runner, "send_report_run_email"
        ) as send:
            status = resume.main(
                [
                    "--run-ids",
                    ",".join(map(str, run_ids)),
                    "--apply",
                    "--confirm",
                    resume.CONFIRMATION,
                    "--send-email",
                ]
            )
            self.assertEqual(status, QUALYS_INVALID_CREDENTIALS_EXIT_CODE)
            generate.assert_called_once()
            self.assertEqual(generate.call_args.kwargs["report_run_id"], run_ids[0])
            send.assert_not_called()
            self.assertEqual(unstarted_state(), before)
            self.assertEqual(
                resume.main(["--run-ids", ",".join(map(str, run_ids[1:]))]), 0
            )

    def test_interrupted_recovery_rejection_finalizes_only_last_claim(self) -> None:
        """Keep recovery open for the next run and finalize once it also stops."""
        self.enterContext(patch.object(analyst_summaries, "send_credential_alert"))
        batch_id = str(uuid4())
        tracker_ids = [self.tracker_row(tag, tag=tag) for tag in ("TEST_A", "TEST_B")]
        with self.connection, self.connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO was_batch_runs (batch_id, root_batch_id, started_at) "
                "VALUES (%s, %s, NOW() - INTERVAL '2 hours')",
                (batch_id, batch_id),
            )
            for tracker_id in tracker_ids:
                cursor.execute(
                    "INSERT INTO was_report_runs (source_tracker_id, stakeholder_tag, "
                    "status, started_at, updated_at) VALUES (%s, 'TEST', 'running', "
                    "NOW() - INTERVAL '90 minutes', NOW() - INTERVAL '1 hour')",
                    (tracker_id,),
                )
        workload = recovery.RecoveryWorkload(
            tuple(tracker_ids), "customer", "stored-customer"
        )
        settings = {
            "WAS_DB_NAME": self.connection.info.dbname,
            "WAS_DB_USERNAME": self.connection.info.user,
            "WAS_EMAIL_SOURCE": "source@example.gov",
        }
        arguments = [
            "--batch-id",
            batch_id,
            "--apply",
            "--confirm",
            recovery.RECOVERY_CONFIRMATION,
            "--send-email",
            "--send-final-summary",
        ]
        with patch.object(recovery, "connect", side_effect=self.connect), patch.object(
            database, "connect", side_effect=self.connect
        ), patch.object(
            recovery.analyst_summaries, "connect", side_effect=self.connect
        ), patch.object(
            recovery, "configure_logging"
        ), patch.object(
            recovery, "require_env", side_effect=settings.__getitem__
        ), patch.object(
            recovery, "load_workload", return_value=workload
        ), patch.object(
            recovery, "load_qualys_credentials_from_environment"
        ), patch.object(
            recovery, "create_qualys_client"
        ), patch.object(
            recovery,
            "generate_report_output",
            side_effect=QualysInvalidCredentialsError(),
        ) as generate, patch.object(
            recovery, "send_report_run_email"
        ) as send, patch.object(
            recovery.analyst_summaries, "send_batch_summary"
        ) as summary:
            for remaining in (1, 0):
                self.assertEqual(
                    recovery.main(arguments), QUALYS_INVALID_CREDENTIALS_EXIT_CODE
                )
                self.assertEqual(
                    recovery.active_operation_count(self.connection), remaining
                )
                with self.connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT outcome, finished_at IS NOT NULL FROM was_batch_runs "
                        "WHERE batch_id=%s",
                        (batch_id,),
                    )
                    self.assertEqual(
                        cursor.fetchone(),
                        (None, False) if remaining else ("failed", True),
                    )
                self.assertEqual(summary.call_count, 0 if remaining else 1)
            self.assertEqual(generate.call_count, 2)
            self.assertEqual(summary.call_args.args, (batch_id,))
            send.assert_not_called()

    def test_credential_abort_preserves_interrupted_workload(self) -> None:
        """Defer finalization only for active claims within the saved workload."""
        tracker_id = self.tracker_row("interrupted")
        unrelated_id = self.tracker_row("unrelated")
        batch_id = str(uuid4())
        with self.connection, self.connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO was_batch_runs (batch_id, root_batch_id, started_at) "
                "VALUES (%s, %s, NOW() - INTERVAL '2 hours')",
                (batch_id, batch_id),
            )
        run = report_runs.create_report_run(
            "TEST", None, self.connection, source_tracker_id=tracker_id
        )
        self.assertIsNotNone(run)
        with self.connection, self.connection.cursor() as cursor:
            cursor.execute(
                "UPDATE was_report_runs SET started_at = NOW() - INTERVAL '90 minutes', "
                "updated_at = NOW() - INTERVAL '1 hour' WHERE id = %s "
                "RETURNING NOW() - INTERVAL '30 minutes'",
                (run.id,),
            )
            stale_before = cursor.fetchone()[0]

        can_finalize = capacity_test._can_finalize_after_credential_failure
        with patch.object(capacity_test, "connect", side_effect=self.connect):
            self.assertFalse(can_finalize([tracker_id]))
            self.assertTrue(can_finalize([unrelated_id]))
            with self.connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_try_advisory_xact_lock(hashtext(current_database()), "
                    "hashtext('was_batch_coordinator'))"
                )
                self.assertTrue(cursor.fetchone()[0])
            interrupted = report_runs.list_interrupted_report_runs(
                batch_id, [tracker_id], stale_before, self.connection
            )
            self.assertEqual([record.id for record in interrupted], [run.id])
            report_runs.complete_report_run(
                run.id,
                self.connection,
                output_path="s3://test/report.pdf",
                generation_token=run.generation_token,
            )
            self.assertTrue(can_finalize([tracker_id]))
            claim = report_runs.claim_report_run_email(run.id, self.connection)
            self.assertIsNotNone(claim)
            self.assertFalse(can_finalize([tracker_id]))
            self.assertTrue(can_finalize([unrelated_id]))

    def test_reclaimed_run_rejects_previous_generation_token(self) -> None:
        """A stale worker cannot complete or heartbeat a newly reclaimed run."""
        tracker_id = self.tracker_row()
        original = report_runs.create_report_run(
            "TEST", None, self.connection, source_tracker_id=tracker_id
        )
        report_runs.fail_report_run(
            original.id,
            "test failure",
            self.connection,
            generation_token=original.generation_token,
        )
        replacement = report_runs.retry_failed_report_run_for_tracker(
            tracker_id, self.connection
        )
        self.assertNotEqual(original.generation_token, replacement.generation_token)
        self.assertFalse(
            report_runs.touch_report_run(
                original.id, self.connection, generation_token=original.generation_token
            )
        )
        with self.assertRaises(report_runs.ActiveReportOperationError):
            report_runs.complete_report_run(
                original.id, self.connection, generation_token=original.generation_token
            )
        report_runs.complete_report_run(
            replacement.id,
            self.connection,
            output_path="s3://test/report.pdf",
            generation_token=replacement.generation_token,
        )

    def test_analyst_run_is_not_claimed_for_customer_delivery(self) -> None:
        """Persisted purpose is enforced by the SQL claim, not only the menu."""
        run = report_runs.create_report_run(
            "TEST", None, self.connection, delivery_purpose="analyst"
        )
        report_runs.complete_report_run(
            run.id,
            self.connection,
            output_path="s3://test/report.pdf",
            generation_token=run.generation_token,
        )
        self.assertIsNone(report_runs.claim_report_run_email(run.id, self.connection))
        claimed = report_runs.claim_report_run_email(
            run.id, self.connection, delivery_purpose="analyst"
        )
        self.assertEqual(claimed.delivery_purpose, "analyst")
        self.assertFalse(
            report_runs.touch_report_email_claim(
                run.id, self.connection, email_claim_token="wrong-token"
            )
        )

    def test_recovered_email_rejects_old_sender_and_blind_retry(self) -> None:
        """An expired uncertain send stays held until external reconciliation."""
        run = report_runs.create_report_run("TEST", None, self.connection)
        report_runs.complete_report_run(
            run.id,
            self.connection,
            output_path="s3://test/report.pdf",
            generation_token=run.generation_token,
        )
        original = report_runs.claim_report_run_email(run.id, self.connection)
        with self.connection.cursor() as cursor:
            cursor.execute(
                "UPDATE was_report_runs SET email_claimed_at = NOW() - INTERVAL '1 day' "
                "WHERE id = %s",
                (run.id,),
            )
        self.connection.commit()
        self.assertEqual(
            report_runs.recover_stale_report_operations(self.connection), (0, 1)
        )
        replacement = report_runs.claim_report_run_email(
            run.id, self.connection, allow_held=True
        )
        self.assertIsNone(replacement)
        with self.assertRaises(report_runs.ActiveReportOperationError):
            report_runs.mark_report_run_emailed(
                run.id,
                "old",
                self.connection,
                email_claim_token=original.email_claim_token,
            )

    def test_held_customer_retry_requires_fresh_scoped_authorization(self) -> None:
        """Consume each reconciliation token and block tracker-only races."""
        tracker_id = self.tracker_row("held-retry")
        run = report_runs.create_report_run(
            "TEST",
            None,
            self.connection,
            source_tracker_id=tracker_id,
        )
        report_runs.complete_report_run(
            run.id,
            self.connection,
            output_path="s3://test/report.pdf",
            generation_token=run.generation_token,
        )
        original_claim = report_runs.claim_report_run_email(
            run.id,
            self.connection,
        )
        report_runs.mark_report_run_email_failed(
            run.id,
            "uncertain response",
            self.connection,
            hold_for_manual_retry=True,
            email_claim_token=original_claim.email_claim_token,
        )

        authorization_token = report_runs.confirm_held_report_email_not_delivered(
            run.id,
            "external event confirms non-delivery",
            "stored-customer",
            self.connection,
        )
        retry_claim = report_runs.claim_report_run_email(
            run.id,
            self.connection,
            held_reconciliation_token=authorization_token,
            held_reconciliation_scope="stored-customer",
        )
        self.assertIsNotNone(retry_claim)
        self.assertNotEqual(
            authorization_token,
            retry_claim.email_claim_token,
        )
        report_runs.mark_report_run_email_failed(
            run.id,
            "second uncertain response",
            self.connection,
            hold_for_manual_retry=True,
            email_claim_token=retry_claim.email_claim_token,
        )
        self.assertIsNone(
            report_runs.claim_report_run_email(
                run.id,
                self.connection,
                held_reconciliation_token=authorization_token,
                held_reconciliation_scope="stored-customer",
            )
        )
        with self.assertRaises(KeyError):
            tracker.mark_manual_tracker_report_sent(
                tracker_id,
                date.today(),
                self.connection,
            )

        replacement_authorization = report_runs.confirm_held_report_email_not_delivered(
            run.id,
            "new external event confirms non-delivery",
            "stored-customer",
            self.connection,
        )
        self.assertNotEqual(authorization_token, replacement_authorization)
        self.assertIsNotNone(
            report_runs.claim_report_run_email(
                run.id,
                self.connection,
                held_reconciliation_token=replacement_authorization,
                held_reconciliation_scope="stored-customer",
            )
        )

    def test_digest_claim_race_and_exact_row_completion(self) -> None:
        """Only one sender claims a snapshot; later rows remain unsent."""
        row_ids = [self.tracker_row("one"), self.tracker_row("two")]
        barrier = Barrier(2)

        def claim(token: str) -> tuple[str, bool]:
            """Race digest claims on the same rows."""
            barrier.wait(timeout=5)
            return token, tracker.claim_assignee_digest_rows(row_ids, token)

        with patch("was_reports.utils.database.connect", side_effect=self.connect):
            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(claim, ["first", "second"]))
            winners = [token for token, claimed in results if claimed]
            self.assertEqual(len(winners), 1)
            later_id = self.tracker_row("later")
            with self.assertRaises(RuntimeError):
                tracker.finish_assignee_digest_rows(row_ids, "wrong", message_id="test")
            tracker.finish_assignee_digest_rows(row_ids, winners[0], message_id="test")
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT assignee_email_status FROM was_daily_report_tracker WHERE id = %s",
                (later_id,),
            )
            self.assertEqual(cursor.fetchone()[0], "pending")

    def test_canonical_schema_contains_integrated_update_fields(self) -> None:
        """Keep the comprehensive schema aligned with the local update history."""
        expected_columns = {
            "was_stakeholders": {"qualys_tag_id"},
            "was_report_runs": {
                "generation_token",
                "delivery_purpose",
                "email_claim_token",
                "source_tracker_id",
                "qualys_detail_report_id",
                "qualys_xml_report_id",
            },
            "was_daily_report_tracker": {
                "tag_id",
                "scan_execution_key",
                "assignee_email_status",
                "assignee_email_claim_token",
                "digest_revision",
                "digest_claimed_revision",
            },
        }
        with self.connection.cursor() as cursor:
            for table_name, required_columns in expected_columns.items():
                cursor.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = current_schema() AND table_name = %s",
                    (table_name,),
                )
                actual_columns = {row[0] for row in cursor.fetchall()}
                self.assertTrue(required_columns.issubset(actual_columns))

            cursor.execute(
                "SELECT column_name, is_nullable FROM information_schema.columns "
                "WHERE table_schema = current_schema() "
                "AND table_name = 'was_stakeholders' "
                "AND column_name IN "
                "('ci_type', 'testing_sector', 'subtype', 'frequency', 'state')"
            )
            nullability = dict(cursor.fetchall())
            self.assertEqual(
                nullability,
                {
                    "ci_type": "NO",
                    "testing_sector": "NO",
                    "subtype": "YES",
                    "frequency": "NO",
                    "state": "NO",
                },
            )

    def test_failure_during_digest_send_remains_pending(self) -> None:
        """Acknowledging an older snapshot must not swallow a new failure."""
        tracker_id = self.tracker_row()
        with patch("was_reports.utils.database.connect", side_effect=self.connect):
            self.assertTrue(
                tracker.claim_assignee_digest_rows(
                    [tracker_id], "owned", expected_revisions={tracker_id: 0}
                )
            )
            tracker.record_tracker_digest_failure(tracker_id, self.connection)
            self.connection.commit()
            tracker.finish_assignee_digest_rows(
                [tracker_id], "owned", message_id="test"
            )
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT assignee_email_status, digest_revision, assignee_emailed_at "
                "FROM was_daily_report_tracker WHERE id = %s",
                (tracker_id,),
            )
            self.assertEqual(cursor.fetchone(), ("pending", 1, None))

    def test_creation_intent_survives_generation_reclaim(self) -> None:
        """A retry must reconcile an uncertain create rather than authorizing another."""
        tracker_id = self.tracker_row()
        run = report_runs.create_report_run(
            "TEST", None, self.connection, source_tracker_id=tracker_id
        )
        self.assertTrue(
            report_runs.claim_qualys_report_creation(
                run.id, "xml", self.connection, generation_token=run.generation_token
            )
        )
        report_runs.fail_report_run(
            run.id, "timeout", self.connection, generation_token=run.generation_token
        )
        replacement = report_runs.retry_failed_report_run_for_tracker(
            tracker_id, self.connection
        )
        self.assertFalse(
            report_runs.claim_qualys_report_creation(
                run.id,
                "xml",
                self.connection,
                generation_token=replacement.generation_token,
            )
        )

    def test_deletion_is_recorded_before_external_call_and_not_repeated(self) -> None:
        """Persist an opt-in deletion claim before the external boundary executes."""
        item = TrackerItem(
            tag="TEST",
            scan_name="TEST Scan",
            status="Finished",
            result="Successful",
            launched_date="2026-09-01T12:00:00Z",
            next_scan_date="2026-10-01T12:00:00Z",
            nws=True,
            recent_nws="",
            removed_nws="<br>https://example.test",
            manual="",
            fceb=False,
            schedule_id=1,
            qualys_errors="",
            scan_execution_key="delete-test",
        )
        row = tracker.DailyReportTrackerRow(
            tag="TEST",
            status="Finished",
            result="Successful",
            report_scan_notes="DEACTIVATE",
            template="Deactivated",
            data_pull_date=date.today(),
        )

        def verify_pending(*arguments) -> None:
            """Read the committed claim through a separate connection before deleting."""
            connection = self.connect()
            try:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT report_scan_notes FROM was_daily_report_tracker WHERE scan_execution_key = 'delete-test'"
                    )
                    self.assertEqual(
                        cursor.fetchone()[0], "MANUAL QUALYS DELETION PENDING"
                    )
            finally:
                connection.close()

        with patch.object(
            update_service, "build_tracker_row", return_value=row
        ), patch.object(
            update_service, "delete_validated_webapp", side_effect=verify_pending
        ) as delete:
            self.assertEqual(
                update_service.update_execution(
                    None,
                    item,
                    True,
                    date.today(),
                    "Analyst",
                    self.connection,
                    "delete-test",
                ),
                1,
            )
            self.assertEqual(
                update_service.update_execution(
                    None,
                    item,
                    True,
                    date.today(),
                    "Analyst",
                    self.connection,
                    "delete-test",
                ),
                0,
            )
            delete.assert_called_once()

    def test_concurrent_retirement_blocks_external_deletion(self) -> None:
        """Re-read safety state after a coordinated retirement wins the tag lock."""
        item = TrackerItem(
            tag="TEST",
            scan_name="TEST Scan",
            status="Finished",
            result="No Web Service",
            launched_date="2026-09-01T12:00:00Z",
            next_scan_date="2026-10-01T12:00:00Z",
            nws=True,
            recent_nws="<br>https://example.test",
            removed_nws="<br>https://example.test",
            manual="",
            fceb=False,
            schedule_id=1,
            qualys_errors="",
            tag_id=9,
            scan_execution_key="concurrent-retirement",
        )
        identity = WebAppIdentity("42", "https://example.test", ("9",))
        mutation_connection = self.connect()
        deletion_connection = self.connect()
        deletion_waiting = Event()

        tracker.lock_tracker_tag(mutation_connection, "TEST")
        with mutation_connection.cursor() as cursor:
            cursor.execute(
                "UPDATE was_stakeholders SET retired = TRUE WHERE tag = 'TEST'"
            )

        def attempt_delete() -> None:
            """Wait for the shared tag lock, then revalidate before deletion."""
            deletion_waiting.set()
            tracker.lock_tracker_tag(deletion_connection, "test")
            update_service.delete_validated_webapp(
                object(),
                deletion_connection,
                17,
                item,
                "concurrent-retirement",
                "https://example.test",
            )

        try:
            with patch.object(
                update_service,
                "find_webapp_identity",
                side_effect=[identity, identity],
            ), patch.object(
                update_service,
                "validate_webapp_tags",
            ), patch.object(
                update_service,
                "validate_latest_deletion_execution",
            ), patch.object(
                update_service,
                "validate_deletion_claim",
            ), patch.object(
                update_service,
                "delete_webapp",
            ) as delete:
                with ThreadPoolExecutor(max_workers=1) as executor:
                    deletion = executor.submit(attempt_delete)
                    self.assertTrue(deletion_waiting.wait(timeout=5))
                    mutation_connection.commit()
                    with self.assertRaisesRegex(RuntimeError, "safety state changed"):
                        deletion.result(timeout=5)
                delete.assert_not_called()
        finally:
            mutation_connection.close()
            deletion_connection.close()

"""Isolation and orchestration regression tests without external services."""

# Standard Python Libraries
from contextlib import nullcontext
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

# Third-Party Libraries
from psycopg2 import OperationalError
from was_reports.commands import batch_coordinator, capacity_test
from was_reports.qualys.qualys_client import (
    QUALYS_INVALID_CREDENTIALS_EXIT_CODE,
    QualysInvalidCredentialsError,
)


class CapacityTestTests(unittest.TestCase):
    """Verify unsafe identities and previews cannot start report work."""

    def setUp(self):
        """Keep the new shared ready-delivery boundary isolated from PostgreSQL."""
        delivery_query = patch.object(
            capacity_test, "list_report_runs_ready_for_email_from_db", return_value=[]
        )
        self.ready_deliveries = delivery_query.start()
        self.addCleanup(delivery_query.stop)

    def test_start_defaults_to_new_identity_and_auto_count(self):
        """A normal start needs no hand-crafted run ID or workload count."""
        first = capacity_test.parse_args(["--test-recipients", "analyst@example.gov"])
        second = capacity_test.parse_args(
            [
                "--test-recipients",
                "analyst@example.gov",
                "--expected-candidates",
                "auto",
            ]
        )
        self.assertNotEqual(first.run_id, second.run_id)
        self.assertIsNone(first.expected_candidates)
        self.assertIsNone(second.expected_candidates)
        self.assertEqual(first.worker_backend, "process")

    def test_active_duration_monitor_checkpoints_phase_and_periodic_time(self):
        """Phase and timer checkpoints persist elapsed coordinator runtime."""
        persist = MagicMock()
        clock = MagicMock(side_effect=[101.0, 102.0])
        monitor = capacity_test.BatchActiveDurationMonitor(
            "batch",
            100.0,
            persist,
            interval_seconds=30,
            clock=clock,
        )
        self.assertTrue(monitor.checkpoint("tracker-refresh"))
        monitor.stop_event.wait = MagicMock(side_effect=[False, True])
        monitor._run()
        self.assertEqual(
            [call.args for call in persist.call_args_list],
            [("batch", 1.0), ("batch", 2.0)],
        )

    def test_active_duration_monitor_tolerates_checkpoint_and_start_failure(self):
        """Optional timing persistence cannot abort report processing."""
        persist = MagicMock(side_effect=RuntimeError("database unavailable"))
        with patch.object(capacity_test, "Thread") as thread_class:
            thread_class.return_value.start.side_effect = RuntimeError(
                "thread unavailable"
            )
            monitor = capacity_test.BatchActiveDurationMonitor(
                "batch", 100.0, persist, clock=lambda: 101.0
            )
            monitor.start()
            monitor.stop()
        self.assertFalse(monitor.thread_started)
        self.assertEqual(persist.call_count, 2)
        thread_class.return_value.join.assert_not_called()

    def test_active_duration_monitor_stops_and_joins_cleanly(self):
        """A started checkpoint worker is signaled and joined before exit."""
        with patch.object(capacity_test, "Thread") as thread_class:
            thread_class.return_value.is_alive.return_value = False
            monitor = capacity_test.BatchActiveDurationMonitor(
                "batch", 100.0, MagicMock(), clock=lambda: 101.0
            )
            monitor.start()
            monitor.stop()
        thread_class.return_value.start.assert_called_once_with()
        thread_class.return_value.join.assert_called_once_with(timeout=31)
        self.assertTrue(monitor.stop_event.is_set())

    def test_trial_checkpoints_major_phase_boundaries(self):
        """Coordinator recovery timing advances at each durable workflow phase."""
        with patch.object(capacity_test, "BatchActiveDurationMonitor") as monitor_class:
            result, status = self.execute_mock_trial(sent=1)
        self.assertEqual(status, 0)
        self.assertTrue(result["capacity_pass"])
        monitor = monitor_class.return_value
        monitor.start.assert_called_once_with()
        self.assertEqual(
            [call.args[0] for call in monitor.checkpoint.call_args_list],
            [
                "tracker-refresh",
                "workload-selected",
                "tracker-summary",
                "workers-complete",
                "delivery-complete",
            ],
        )
        monitor.stop.assert_called_once_with()

    def test_docker_options_use_explicit_host_paths(self):
        """Host launch selects Docker without changing the menu's process default."""
        arguments = capacity_test.parse_args(
            [
                "--test-recipients",
                "analyst@example.gov",
                "--worker-backend",
                "docker",
                "--worker-image",
                "was-reporting:test",
                "--output-root",
                "/tmp/capacity",
                "--env-file",
                "/tmp/capacity.env",
            ]
        )
        self.assertEqual(arguments.worker_backend, "docker")
        self.assertEqual(arguments.output_root, Path("/tmp/capacity"))
        self.assertEqual(arguments.env_file, Path("/tmp/capacity.env"))

    def test_docker_preflight_checks_daemon_and_local_image(self):
        """Preview checks do not pull images or start containers."""
        arguments = self.arguments()
        arguments.worker_backend = "docker"
        with patch.object(capacity_test.subprocess, "run") as run:
            capacity_test.verify_worker_backend(arguments)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(
            run.call_args_list[1].args[0],
            ["docker", "image", "inspect", "--", "was-reporting"],
        )

    def test_docker_preflight_failure_precedes_database_work(self):
        """An unavailable daemon is rejected before even opening the clone."""
        arguments = self.arguments()
        arguments.worker_backend = "docker"
        with patch.object(
            capacity_test.subprocess, "run", side_effect=OSError
        ), patch.object(
            capacity_test, "guard_database"
        ) as guard, self.assertRaisesRegex(
            RuntimeError, "preflight failed"
        ):
            capacity_test.run_capacity(arguments)
        guard.assert_not_called()

    def test_docker_workers_are_cleaned_after_cli_exit(self):
        """A finished Docker CLI does not imply its container needs no cleanup."""
        result, status = self.execute_mock_trial(sent=1, backend="docker")
        self.assertEqual(status, 0)
        self.assertEqual(result["worker_backend"], "docker")

    def test_production_uses_same_worker_phases_without_recipient_override(self):
        """Production executes the same join/delivery flow with customer recipients."""
        result, status = self.execute_mock_trial(
            sent=1, backend="docker", run_mode="production"
        )
        self.assertEqual(status, 0)
        self.assertFalse(result["capacity_pass"])

    def test_authorized_production_refresh_deletes_webapps(self):
        """Explicit production authorization enables guarded tracker deletion."""
        result, status = self.execute_mock_trial(
            sent=1,
            run_mode="production",
            delete_apps=True,
        )
        self.assertEqual(status, 0)
        self.assertFalse(result["capacity_pass"])

    def test_non_authorized_and_capacity_refreshes_do_not_delete_webapps(self):
        """Missing authorization and capacity mode keep tracker refresh safe."""
        for run_mode, delete_apps in (("production", False), ("capacity", True)):
            with self.subTest(run_mode=run_mode, delete_apps=delete_apps):
                result, status = self.execute_mock_trial(
                    sent=1,
                    run_mode=run_mode,
                    delete_apps=delete_apps,
                )
                self.assertEqual(status, 0)
                self.assertEqual(result["capacity_pass"], run_mode == "capacity")

    def test_fresh_snapshot_includes_existing_pending_delivery_in_both_modes(self):
        """Ready customer deliveries join the manifest, excluding standalone runs."""
        self.ready_deliveries.return_value = [
            SimpleNamespace(
                source_tracker_id=2,
                stakeholder_tag="pending",
                delivery_purpose="customer",
            ),
            SimpleNamespace(
                source_tracker_id=None,
                stakeholder_tag="standalone",
                delivery_purpose="customer",
            ),
            SimpleNamespace(
                source_tracker_id=3, stakeholder_tag="test", delivery_purpose="test"
            ),
        ]
        for run_mode in ("production", "capacity"):
            with self.subTest(run_mode=run_mode):
                result, status = self.execute_mock_trial(
                    sent=2,
                    backend="docker",
                    run_mode=run_mode,
                    tracker_ids=[1, 2],
                    expected_count=2,
                )
                self.assertEqual(status, 0)
                self.assertEqual(result["expected"], 2)
                self.assertIn("inherited_generated", result)

    def test_workload_snapshot_records_immutable_delivery_scope(self):
        """Distinguish customer runs from hashed test-recipient runs."""
        test_result, test_status = self.execute_mock_trial(sent=1)
        customer_result, customer_status = self.execute_mock_trial(
            sent=1,
            run_mode="production",
        )

        self.assertEqual((test_status, customer_status), (0, 0))
        self.assertEqual(test_result["_workload"]["delivery_mode"], "test")
        self.assertEqual(
            test_result["_workload"]["recipient_scope"],
            capacity_test.approved_recipient_scope("analyst@example.gov"),
        )
        self.assertEqual(customer_result["_workload"]["delivery_mode"], "customer")
        self.assertEqual(
            customer_result["_workload"]["recipient_scope"], "stored-customer"
        )

    def test_production_preserves_storage_configuration(self):
        """Shared setup must not redirect production storage into the capacity prefix."""
        arguments = self.arguments()
        arguments.run_mode = "production"
        with TemporaryDirectory() as directory, patch.dict(
            os.environ, {"WAS_REPORTS_PREFIX": "reports", "WAS_REPORT_STORAGE": "s3"}
        ):
            arguments.output_root = Path(directory)

            def inspect_execution(options, recipients, output_directory):
                """Inspect the shared environment before any external work."""
                self.assertEqual(os.environ["WAS_RUN_MODE"], "production")
                self.assertEqual(os.environ["WAS_REPORTS_PREFIX"], "reports")
                self.assertEqual(output_directory.parent.name, "batches")
                self.assertIsNone(recipients)
                return 0

            with patch.object(
                capacity_test, "execute_trial", side_effect=inspect_execution
            ):
                self.assertEqual(capacity_test.run_coordinated(arguments), 0)

    def test_multiple_docker_workers_finish_before_delivery(self):
        """Distinct container partitions complete before the shared delivery retry."""
        result, status = self.execute_mock_trial(
            sent=1, backend="docker", worker_count=2
        )
        self.assertEqual(status, 0)
        self.assertEqual(result["worker_exit_codes"], [0, 0])

    def test_invalid_credentials_stop_workers_before_delivery(self):
        """An idle first worker must not hide the second worker's rejection."""
        self.check_credential_shutdown(claims_clear=True)

    def test_credential_rejection_keeps_unresolved_batch_open(self):
        """Preserve recovery when claims remain or shutdown cannot be verified."""
        self.check_credential_shutdown(claims_clear=False)
        self.check_credential_shutdown(claims_clear=None)
        self.check_credential_shutdown(claims_clear=True, stop_failed=True)

    def test_process_shutdown_timeout_defers_finalization(self):
        """Keep the batch open even with clear claims if both process waits expire."""
        self.check_credential_shutdown(
            claims_clear=True, stop_failed=True, backend="process"
        )

    def test_coordinator_alerts_even_when_final_summary_is_deferred(self):
        """Two worker rejections yield one scoped alert without a final summary."""
        run_id = self.arguments().run_id
        recipient = "analyst@example.gov"
        first_worker = MagicMock()
        first_worker.poll.side_effect = [None, QUALYS_INVALID_CREDENTIALS_EXIT_CODE]
        second_worker = MagicMock()
        second_worker.poll.return_value = QUALYS_INVALID_CREDENTIALS_EXIT_CODE
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(batch_coordinator, "load_env_file"))
        self.enterContext(patch.object(batch_coordinator, "guard_database"))
        self.enterContext(
            patch.object(batch_coordinator, "require_env", return_value="configured")
        )
        self.enterContext(
            patch.object(
                batch_coordinator,
                "approved_analyst_recipients",
                return_value=[recipient],
            )
        )
        self.enterContext(patch.object(capacity_test, "verify_worker_backend"))
        self.enterContext(patch.object(capacity_test, "configure_logging"))
        self.enterContext(
            patch(
                "was_reports.utils.capacity_telemetry.resource_monitor",
                return_value=nullcontext(),
            )
        )
        self.enterContext(patch("was_reports.reporting.analyst_summaries.start_batch"))
        finish = self.enterContext(
            patch("was_reports.reporting.analyst_summaries.finish_batch")
        )
        alert = self.enterContext(
            patch("was_reports.reporting.analyst_summaries.send_credential_alert")
        )
        self.enterContext(
            patch.object(
                capacity_test,
                "list_ready_report_candidates_from_db",
                return_value=[SimpleNamespace(id=1, tag="test", template="Standard")],
            )
        )
        self.enterContext(
            patch.object(capacity_test, "trial_counts", return_value={"sent": 0})
        )
        self.enterContext(
            patch.object(
                capacity_test,
                "_can_finalize_after_credential_failure",
                return_value=False,
            )
        )
        phases = self.enterContext(patch.object(capacity_test, "run_phase"))
        self.enterContext(
            patch(
                "was_reports.utils.capacity_workers.launch_docker_worker",
                side_effect=[first_worker, second_worker],
            )
        )
        status = batch_coordinator.main(
            [
                "--run-id",
                run_id,
                "--workers",
                "2",
                "--apply",
                "--output-root",
                directory,
                "--test-recipients",
                recipient,
            ]
        )
        self.assertEqual(status, QUALYS_INVALID_CREDENTIALS_EXIT_CODE)
        first_worker.stop.assert_called_once()
        second_worker.stop.assert_called_once()
        alert.assert_called_once_with(
            batch_id=run_id,
            override_recipients=recipient,
            source_email=None,
            replay_id=None,
        )
        finish.assert_not_called()
        self.assertEqual(phases.call_count, 2)

    def check_credential_shutdown(
        self, *, claims_clear: bool | None, stop_failed=False, backend="docker"
    ):
        """Check cancellation, delivery suppression and the saved recovery state."""
        arguments = self.arguments(apply=True)
        arguments.workers = 2
        arguments.worker_backend = backend
        arguments.run_mode = "production"
        arguments.expected_candidates = 1
        pending = MagicMock()
        pending.poll.return_value = None
        rejected = MagicMock()
        rejected.poll.side_effect = [
            None,
            QUALYS_INVALID_CREDENTIALS_EXIT_CODE,
            QUALYS_INVALID_CREDENTIALS_EXIT_CODE,
        ]
        peer_stopped = Event()

        def await_peer_stop():
            """Prove a slow stop does not block cancellation of the next worker."""
            self.assertTrue(peer_stopped.wait(timeout=3))
            if stop_failed:
                raise RuntimeError("Worker did not stop")

        pending.stop.side_effect = await_peer_stop
        rejected.stop.side_effect = peer_stopped.set
        if backend == "process" and stop_failed:
            pending.wait.side_effect = capacity_test.subprocess.TimeoutExpired(
                "worker", 5
            )
        with TemporaryDirectory() as directory, patch(
            "was_reports.utils.capacity_telemetry.resource_monitor",
            return_value=nullcontext(),
        ), patch("was_reports.reporting.analyst_summaries.start_batch"), patch(
            "was_reports.reporting.analyst_summaries.finish_batch"
        ) as finish, patch.object(
            capacity_test, "connect"
        ) as database, patch.object(
            capacity_test,
            "list_ready_report_candidates_from_db",
            return_value=[SimpleNamespace(id=1, tag="test", template="Standard")],
        ), patch.object(
            capacity_test, "trial_counts", return_value={"sent": 0}
        ), patch.object(
            capacity_test, "run_phase"
        ) as phases, patch.object(
            capacity_test, "sleep"
        ) as sleep, patch(
            "was_reports.utils.capacity_workers.launch_docker_worker",
            side_effect=[pending, rejected],
        ), patch.object(
            capacity_test.subprocess, "Popen", side_effect=[pending, rejected]
        ), patch.object(
            capacity_test.os, "killpg"
        ), patch.object(
            capacity_test, "notify_credential_failure"
        ) as notify:
            if claims_clear is None:
                database.side_effect = OperationalError("Connection unavailable")
            else:
                cursor = (
                    database.return_value.cursor.return_value.__enter__.return_value
                )
                cursor.fetchone.return_value = (claims_clear,)
            with self.assertRaises(QualysInvalidCredentialsError):
                capacity_test.execute_trial(arguments, None, Path(directory))
            notify.assert_called_once_with()
            sleep.assert_called_once()
            if claims_clear and not stop_failed:
                finish.assert_called_once()
                self.assertEqual(finish.call_args.args[1], "failed")
            else:
                finish.assert_not_called()
                result = json.loads((Path(directory) / "result.json").read_text())
                self.assertTrue(result["finalization_deferred"])
                if backend == "process" and stop_failed:
                    self.assertEqual(pending.wait.call_count, 2)
                    self.assertEqual(
                        result["worker_cleanup_errors"], ["TimeoutExpired"]
                    )
                self.assertFalse(result["summary_succeeded"])
                self.assertFalse(
                    any("final" in phase.args[0] for phase in phases.call_args_list)
                )
            if backend == "docker":
                pending.stop.assert_called_once()
                rejected.stop.assert_called_once()
            self.assertFalse(
                any(
                    "was_mailer.email_reports" in phase.args[0]
                    for phase in phases.call_args_list
                )
            )

    @patch.object(capacity_test.subprocess, "Popen")
    def test_tracker_rejection_propagates_to_coordinator(self, popen):
        """A failed refresh reports the same safe error as a failed worker."""
        popen.return_value.wait.return_value = QUALYS_INVALID_CREDENTIALS_EXIT_CODE
        with self.assertRaises(QualysInvalidCredentialsError):
            capacity_test.run_phase(["tracker"], check=True, timeout=1)

    def test_docker_workers_are_cleaned_after_delivery_timeout(self):
        """A later phase timing out still cleans every launched worker container."""
        result, status = self.execute_mock_trial(
            sent=1, backend="docker", delivery_error=True
        )
        self.assertEqual(status, -1)
        self.assertEqual(result["execution_error"], "TimeoutError")

    def test_cleanup_failure_preserves_counts_and_summary(self):
        """Cleanup failures are recorded without losing final diagnostic evidence."""
        result, status = self.execute_mock_trial(
            sent=1, backend="docker", cleanup_error=True
        )
        self.assertEqual(status, 1)
        self.assertEqual(result["worker_cleanup_errors"], ["OSError"])
        self.assertEqual(result["sent"], 1)
        self.assertTrue(result["summary_succeeded"])

    def test_explicit_environment_file_loaded_before_test_mapping(self):
        """A host launcher may point at a nondefault environment file."""
        with TemporaryDirectory() as directory:
            environment_path = Path(directory) / "test.env"
            environment_path.write_text("# Environment fixture\n", encoding="utf-8")
            arguments = self.arguments()
            arguments.env_file = environment_path
            with patch.object(
                capacity_test, "parse_args", return_value=arguments
            ), patch.object(capacity_test, "load_env_file") as loader, patch.object(
                capacity_test,
                "capacity_database_environment",
                return_value=nullcontext(),
            ), patch.object(
                capacity_test, "run_capacity", return_value=0
            ):
                self.assertEqual(capacity_test.main([]), 0)
                loader.assert_called_once_with(environment_path)

    def test_continuation_selection_validates_database_and_manifest(self):
        """Latest selection uses the database and checks saved tracker identity."""
        arguments = self.arguments()
        arguments.continue_latest = True
        parent_id = "ccce3a43-cd47-4a26-99e9-cadcc1094266"
        cursor = MagicMock()
        cursor.fetchone.return_value = (parent_id,)
        cursor.fetchall.return_value = [(1, "test")]
        with TemporaryDirectory() as directory:
            manifest_directory = Path(directory) / parent_id
            manifest_directory.mkdir()
            manifest_directory.joinpath("workload.json").write_text(
                json.dumps(
                    {
                        "run_id": parent_id,
                        "candidate_count": 1,
                        "candidate_ids": [1],
                        "candidates": [
                            {"tracker_id": 1, "tag": "test", "template": "Standard"}
                        ],
                    }
                )
            )
            self.assertEqual(
                capacity_test.load_continuation(cursor, arguments, Path(directory)), [1]
            )
            self.assertIn(
                "ORDER BY started_at", cursor.execute.call_args_list[0].args[0]
            )
            self.assertEqual(
                arguments.continuation_manifest["parent_run_id"], parent_id
            )
            cursor.fetchall.return_value = [(1, "other")]
            with self.assertRaisesRegex(ValueError, "does not match"):
                capacity_test.load_continuation(cursor, arguments, Path(directory))

    def test_continuation_rejects_missing_manifest(self):
        """A trial interrupted before selection cannot be continued blindly."""
        arguments = self.arguments()
        arguments.continue_latest = True
        cursor = MagicMock()
        cursor.fetchone.return_value = ("ccce3a43-cd47-4a26-99e9-cadcc1094266",)
        with TemporaryDirectory() as directory, self.assertRaisesRegex(
            ValueError, "no workload manifest"
        ):
            capacity_test.load_continuation(cursor, arguments, Path(directory))

    def test_empty_auto_workload_is_successful_noop(self):
        """An empty refreshed workload is not an aborted run or a capacity proof."""
        arguments = self.arguments(apply=True)
        with TemporaryDirectory() as directory, patch(
            "was_reports.utils.capacity_telemetry.resource_monitor",
            return_value=nullcontext(),
        ), patch("was_reports.reporting.analyst_summaries.start_batch"), patch(
            "was_reports.reporting.analyst_summaries.finish_batch"
        ), patch(
            "was_reports.reporting.analyst_summaries.checkpoint_batch_active_duration"
        ), patch.object(
            capacity_test, "list_ready_report_candidates_from_db", return_value=[]
        ), patch.object(
            capacity_test, "run_phase", return_value=SimpleNamespace(returncode=0)
        ) as phases, patch.object(
            capacity_test.subprocess, "Popen"
        ) as workers:
            self.assertEqual(
                capacity_test.execute_trial(
                    arguments, "analyst@example.gov", Path(directory)
                ),
                0,
            )
            workers.assert_not_called()
            self.assertFalse(
                any(
                    "was_mailer.email_reports" in call.args[0]
                    for call in phases.call_args_list
                )
            )
            result = json.loads(Path(directory, "result.json").read_text())
            self.assertFalse(result["capacity_pass"])
            self.assertTrue(result["workflow_completed"])

    def test_continuation_completes_without_new_capacity_proof(self):
        """Cumulative inherited results can complete a continuation, never a benchmark."""
        result, status = self.execute_mock_trial(sent=1, continuing=True)
        self.assertEqual(status, 0)
        self.assertFalse(result["capacity_pass"])
        self.assertEqual(result["inherited_sent"], 1)

    def test_partial_failure_still_reports_persisted_delivery_counts(self):
        """An interrupted phase must retain successful sends already in the database."""
        result, status = self.execute_mock_trial(sent=1, delivery_error=True)
        self.assertEqual(status, -1)
        self.assertEqual(result["sent"], 1)
        self.assertEqual(result["remaining"], 0)
        self.assertTrue(result["counts_available"])
        self.assertEqual(result["execution_error"], "TimeoutError")

    def test_continuation_counts_held_and_uncertain_as_blocked(self):
        """Safe failed work is retryable, while uncertain sends/creates remain held."""
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchall.return_value = [
            (1, 11, "failed", "pending", None, None, "RenderFailure"),
            (2, 12, "failed", "pending", None, None, "creation outcome is uncertain"),
            (3, 13, "completed", "held", "pdf", None, None),
            (4, 14, "completed", "sent", "notification", "original-time", None),
        ]
        with patch.object(capacity_test, "connect", return_value=connection), patch(
            "was_reports.reporting.analyst_summaries.record_report_attempt"
        ) as record:
            counts = capacity_test.continuation_status([1, 2, 3, 4], "new-batch")
        self.assertEqual(counts["blocked"], 2)
        self.assertEqual(counts["remaining"], 3)
        self.assertEqual(counts["sent"], 1)
        self.assertEqual(record.call_args_list[0].kwargs["error"], None)
        self.assertIn(
            "sent_recorded_at=runs.emailed_at", cursor.execute.call_args.args[0]
        )

    @patch.dict(
        os.environ,
        {"WAS_DB_NAME": "was_capacity_trial", "WAS_DB_USERNAME": "was_capacity_runner"},
    )
    def test_continue_guard_allows_only_manifest_pending_reports(self):
        """Continuation's pending-report exception remains bounded to saved IDs."""
        arguments = self.arguments()
        arguments.continue_latest = True
        connection = self.connection()
        with patch.object(
            capacity_test, "connect", return_value=connection
        ), patch.object(capacity_test, "load_continuation", return_value=[1, 2]):
            self.assertIs(capacity_test.guard_database(arguments), connection)
        query = connection.cursor.return_value.__enter__.return_value.execute.call_args
        self.assertIn("source_tracker_id,0)=ANY", query.args[0])
        self.assertEqual(query.args[1], ([1, 2],))

    def test_test_settings_are_exclusive_and_restored(self):
        """Map all settings for child inheritance without changing normal settings."""
        suffixes = (
            "HOST",
            "NAME",
            "USERNAME",
            "PASSWORD",
            "PORT",
            "SSLMODE",
            "CONNECT_TIMEOUT_SECONDS",
        )
        environment = {"TEST_WAS_DB_" + suffix: "test-" + suffix for suffix in suffixes}
        environment["WAS_DB_NAME"] = "operational"
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaises(ValueError):
                with capacity_test.capacity_database_environment():
                    for suffix in suffixes:
                        self.assertEqual(
                            os.environ["WAS_DB_" + suffix], "test-" + suffix
                        )
                    raise ValueError("Simulated trial failure")
            self.assertEqual(dict(os.environ), environment)

    def test_missing_test_setting_never_falls_back(self):
        """Reject each absent test field even when operational fields exist."""
        suffixes = (
            "HOST",
            "NAME",
            "USERNAME",
            "PASSWORD",
            "PORT",
            "SSLMODE",
            "CONNECT_TIMEOUT_SECONDS",
        )
        for missing in suffixes:
            environment = {"WAS_DB_" + suffix: "operational" for suffix in suffixes}
            environment.update(
                {
                    "TEST_WAS_DB_" + suffix: "test"
                    for suffix in suffixes
                    if suffix != missing
                }
            )
            with self.subTest(missing=missing), patch.dict(
                os.environ, environment, clear=True
            ):
                with self.assertRaises(RuntimeError):
                    with capacity_test.capacity_database_environment():
                        self.fail("Incomplete test settings must not execute")
                self.assertEqual(dict(os.environ), environment)

    def test_main_selects_test_database_before_any_trial_work(self):
        """Select test settings before guards, recipient queries, or workers."""
        suffixes = (
            "HOST",
            "NAME",
            "USERNAME",
            "PASSWORD",
            "PORT",
            "SSLMODE",
            "CONNECT_TIMEOUT_SECONDS",
        )
        environment = {"TEST_WAS_DB_" + suffix: "test-" + suffix for suffix in suffixes}
        environment["WAS_DB_NAME"] = "operational"

        def inspect_environment(arguments):
            """Check the environment visible to the entire trial."""
            self.assertEqual(os.environ["WAS_DB_NAME"], "test-NAME")
            return 0

        with patch.dict(os.environ, environment, clear=True), patch.object(
            capacity_test, "load_env_file"
        ), patch.object(
            capacity_test, "parse_args", return_value=self.arguments()
        ), patch.object(
            capacity_test, "run_capacity", side_effect=inspect_environment
        ):
            self.assertEqual(capacity_test.main([]), 0)
            self.assertEqual(os.environ["WAS_DB_NAME"], "operational")

    def arguments(self, apply=False):
        """Return a deliberate trial with an explicit workload and recipient."""
        values = [
            "--run-id",
            "213459b4-6390-4f10-ae39-b9b183320e96",
            "--workload-label",
            "baseline-600",
            "--test-recipients",
            "analyst@example.gov",
        ]
        if apply:
            values.append("--apply")
        return capacity_test.parse_args(values)

    def connection(self, identity=None, existing=False, pending=False):
        """Build read-only cursor results for a valid isolated clone."""
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.side_effect = [
            identity
            or ("was_capacity_trial", "was_capacity_runner", False, False, False),
            (existing,),
            (pending,),
        ]
        return connection

    @patch.dict(
        os.environ, {"WAS_DB_NAME": "production", "WAS_DB_USERNAME": "production"}
    )
    @patch.object(capacity_test, "connect")
    def test_production_configuration_rejected_before_connection(self, connect):
        """Reject production configuration before any database access."""
        with self.assertRaises(ValueError):
            capacity_test.guard_database(self.arguments())
        connect.assert_not_called()

    @patch.dict(
        os.environ,
        {"WAS_DB_NAME": "was_capacity_trial", "WAS_DB_USERNAME": "was_capacity_runner"},
    )
    def test_live_identity_privileges_and_prior_work_rejected(self):
        """Check the actual endpoint, unsafe privileges, and leftover deliveries."""
        cases = [
            self.connection(
                identity=("production", "was_capacity_runner", False, False, False)
            ),
            self.connection(
                identity=(
                    "was_capacity_trial",
                    "was_capacity_runner",
                    True,
                    False,
                    False,
                )
            ),
            self.connection(existing=True),
            self.connection(pending=True),
        ]
        for connection in cases:
            with self.subTest(connection=connection), patch.object(
                capacity_test, "connect", return_value=connection
            ):
                with self.assertRaises(ValueError):
                    capacity_test.guard_database(self.arguments())
                connection.close.assert_called_once()

    @patch.object(capacity_test, "execute_trial")
    @patch.object(
        capacity_test,
        "approved_analyst_recipients",
        return_value=["analyst@example.gov"],
    )
    @patch.object(capacity_test, "guard_database")
    def test_default_preflight_never_executes_trial(self, guard, recipients, execute):
        """Read-only preflight validates recipients but never refreshes or sends."""
        arguments = self.arguments()
        with patch.object(
            capacity_test, "parse_args", return_value=arguments
        ), patch.object(
            capacity_test, "capacity_database_environment", return_value=nullcontext()
        ):
            self.assertEqual(capacity_test.main([]), 0)
        execute.assert_not_called()
        guard.return_value.close.assert_called_once()

    @patch.dict(
        os.environ,
        {"WAS_DB_NAME": "was_capacity_trial", "WAS_DB_USERNAME": "was_capacity_runner"},
    )
    def test_concurrent_apply_rejected(self):
        """A second applied trial cannot share the same workload clone."""
        connection = self.connection()
        with patch.object(capacity_test, "connect", return_value=connection):
            with self.assertRaisesRegex(ValueError, "Another capacity"):
                capacity_test.guard_database(self.arguments(apply=True))

    def test_worker_boundaries(self):
        """Disallow invalid worker counts without launching any subprocesses."""
        for worker_count in (0, 31):
            with self.assertRaises(SystemExit):
                capacity_test.parse_args(
                    [
                        "--run-id",
                        "213459b4-6390-4f10-ae39-b9b183320e96",
                        "--workload-label",
                        "baseline",
                        "--test-recipients",
                        "test@example.gov",
                        "--workers",
                        str(worker_count),
                    ]
                )

    def test_workload_mismatch_prevents_workers_and_marks_failed(self):
        """A refresh count mismatch must not generate or deliver customer reports."""
        arguments = self.arguments(apply=True)
        arguments.expected_candidates = 600
        with TemporaryDirectory() as directory, patch(
            "was_reports.utils.capacity_telemetry.resource_monitor",
            return_value=nullcontext(),
        ), patch("was_reports.reporting.analyst_summaries.start_batch"), patch(
            "was_reports.reporting.analyst_summaries.finish_batch"
        ) as finish, patch(
            "was_reports.reporting.analyst_summaries.checkpoint_batch_active_duration"
        ), patch.object(
            capacity_test,
            "list_ready_report_candidates_from_db",
            return_value=[],
        ), patch.object(
            capacity_test, "run_phase", return_value=SimpleNamespace(returncode=0)
        ), patch.object(
            capacity_test.subprocess, "Popen"
        ) as workers:
            with self.assertRaisesRegex(ValueError, "candidate count"):
                capacity_test.execute_trial(
                    arguments, "analyst@example.gov", Path(directory)
                )
            workers.assert_not_called()
            finish.assert_called_once()
            self.assertEqual(finish.call_args.args, (arguments.run_id, "failed"))
            self.assertGreaterEqual(
                finish.call_args.kwargs["active_duration_seconds"], 0
            )
            self.assertTrue((Path(directory) / "result.json").exists())

    def test_success_requires_complete_durable_deliveries(self):
        """Exit-zero workers alone cannot pass a capacity trial with missing sends."""
        result, status = self.execute_mock_trial(sent=0)
        self.assertEqual(status, 1)
        self.assertFalse(result["capacity_pass"])

    def test_recovered_worker_error_passes_capacity(self):
        """A retry that completes every delivery still satisfies capacity."""
        result, status = self.execute_mock_trial(sent=1, worker_status=1)
        self.assertEqual(status, 0)
        self.assertTrue(result["capacity_pass"])
        self.assertFalse(result["workflow_clean"])

    def test_summary_failure_does_not_change_capacity(self):
        """Administrative summary failure is separate from report completion."""
        result, status = self.execute_mock_trial(sent=1, summary_status=1)
        self.assertEqual(status, 1)
        self.assertTrue(result["capacity_pass"])
        self.assertFalse(result["summary_succeeded"])

    def test_wrong_workload_ids_cannot_pass(self):
        """Equal counts from different trackers cannot satisfy the snapshot."""
        result, status = self.execute_mock_trial(sent=1, tracker_ids=[2])
        self.assertEqual(status, 1)
        self.assertFalse(result["capacity_pass"])

    @patch.object(capacity_test.os, "killpg", side_effect=ProcessLookupError)
    def test_cleanup_tolerates_process_exit_race(self, killpg):
        """A child exiting before group termination must not mask trial results."""
        process = MagicMock()
        capacity_test.stop_process(process)
        process.wait.assert_called_once_with(timeout=30)

    @patch.object(capacity_test.os, "killpg")
    def test_process_shutdown_confirmed_after_escalation(self, killpg):
        """A confirmed exit after the second signal permits normal cleanup."""
        process = MagicMock()
        process.poll.return_value = None
        process.wait.side_effect = [
            capacity_test.subprocess.TimeoutExpired("worker", 30),
            -9,
        ]
        self.assertEqual(
            capacity_test._stop_workers([process], "process", concurrent=False), []
        )
        self.assertEqual(killpg.call_count, 2)

    @patch.object(capacity_test, "stop_process")
    @patch.object(capacity_test.subprocess, "Popen")
    def test_phase_cancellation_stops_descendants(self, popen, stop):
        """Cancelled refresh and delivery phases terminate their process groups."""
        popen.return_value.wait.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            capacity_test.run_phase(["example"], check=True, timeout=1)
        stop.assert_called_once_with(popen.return_value)

    def execute_mock_trial(
        self,
        sent,
        worker_status=0,
        summary_status=0,
        tracker_ids=None,
        continuing=False,
        delivery_error=False,
        backend="process",
        cleanup_error=False,
        worker_count=1,
        run_mode="capacity",
        expected_count=1,
        delete_apps=False,
    ):
        """Exercise real orchestration with bounded process and database mocks."""
        arguments = self.arguments(apply=True)
        arguments.run_mode = run_mode
        arguments.delete_apps = delete_apps
        arguments.workers = worker_count
        arguments.worker_backend = backend
        arguments.expected_candidates = expected_count
        if continuing:
            arguments.continuation_manifest = {
                "run_id": "ccce3a43-cd47-4a26-99e9-cadcc1094266",
                "candidate_count": 1,
                "candidate_ids": [1],
                "candidates": [{"tracker_id": 1, "tag": "test"}],
                "parent_run_id": "ccce3a43-cd47-4a26-99e9-cadcc1094266",
            }
        partitions = [MagicMock() for worker_index in range(worker_count)]
        for worker in partitions:
            worker.poll.return_value = worker_status
            if cleanup_error:
                worker.stop.side_effect = OSError("Simulated cleanup failure")
        candidate = SimpleNamespace(id=1, tag="test", template="Standard")
        counts = {
            "attempted": expected_count,
            "pdfs_generated": expected_count,
            "notifications_generated": 0,
            "sent": sent,
            "tracker_ids": [1] if tracker_ids is None else tracker_ids,
        }
        phase_results = [SimpleNamespace(returncode=0)] * (2 if continuing else 3)
        phase_results.append(SimpleNamespace(returncode=summary_status))
        if delivery_error:
            phase_results[-2] = TimeoutError("Simulated delivery interruption")

        def run_mock_phase(phase_command, **kwargs):
            """Assert generation joins every worker before the delivery phase."""
            if "was_mailer.email_reports" in phase_command:
                for worker in partitions:
                    worker.poll.assert_called()
            value = phase_results.pop(0)
            if isinstance(value, BaseException):
                raise value
            return value

        with TemporaryDirectory() as directory, patch(
            "was_reports.utils.capacity_telemetry.resource_monitor",
            return_value=nullcontext(),
        ), patch("was_reports.reporting.analyst_summaries.start_batch"), patch(
            "was_reports.reporting.analyst_summaries.finish_batch"
        ), patch(
            "was_reports.reporting.analyst_summaries.checkpoint_batch_active_duration"
        ), patch.object(
            capacity_test,
            "list_ready_report_candidates_from_db",
            return_value=[candidate],
        ), patch.object(
            capacity_test, "trial_counts", return_value=counts
        ), patch.object(
            capacity_test, "continuation_status", return_value=counts
        ), patch.object(
            capacity_test, "run_phase", side_effect=run_mock_phase
        ) as phases, patch.object(
            capacity_test.subprocess, "Popen", side_effect=partitions
        ) as workers, patch(
            "was_reports.utils.capacity_workers.launch_docker_worker",
            side_effect=partitions,
        ) as docker_workers:
            try:
                status = capacity_test.execute_trial(
                    arguments,
                    "analyst@example.gov" if run_mode == "capacity" else None,
                    Path(directory),
                )
            except TimeoutError:
                if not delivery_error:
                    raise
                status = -1
            launcher = docker_workers if backend == "docker" else workers
            self.assertEqual(
                "--test-recipients" in launcher.call_args.args[0],
                run_mode == "capacity",
            )
            for phase in phases.call_args_list:
                if "was_reports.commands.update_tracker_cli" not in phase.args[0]:
                    self.assertEqual(
                        "--test-recipients" in phase.args[0], run_mode == "capacity"
                    )
            tracker_refresh_commands = [
                phase.args[0]
                for phase in phases.call_args_list
                if "was_reports.commands.update_tracker_cli" in phase.args[0]
            ]
            if continuing:
                self.assertEqual(tracker_refresh_commands, [])
            else:
                self.assertEqual(len(tracker_refresh_commands), 1)
                self.assertEqual(
                    "--delete-apps" in tracker_refresh_commands[0],
                    run_mode == "production" and delete_apps,
                )
            if backend == "docker":
                workers.assert_not_called()
                for worker in partitions:
                    worker.stop.assert_called_once()
                self.assertEqual(
                    [
                        call.kwargs["worker_index"]
                        for call in docker_workers.call_args_list
                    ],
                    list(range(worker_count)),
                )
                self.assertEqual(
                    docker_workers.call_args.kwargs["output_directory"],
                    arguments.output_root.resolve(),
                )
            result = json.loads((Path(directory) / "result.json").read_text())
            workload_path = Path(directory) / "workload.json"
            if workload_path.exists():
                result["_workload"] = json.loads(workload_path.read_text())
            return result, status


if __name__ == "__main__":
    unittest.main()

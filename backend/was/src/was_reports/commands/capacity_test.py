"""Run an explicitly applied capacity trial against a dedicated database clone."""

# Standard Python Libraries
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import json
import logging
import os
from pathlib import Path
import signal
import subprocess  # nosec B404
import sys
from threading import Event, Thread
from time import monotonic, sleep
from uuid import UUID, uuid4

# Third-Party Libraries
from psycopg2 import Error as PostgresError
from was_mailer.email_reports import approved_recipient_scope
from was_mailer.message import approved_analyst_recipients
from was_reports.data.daily_report_tracker import list_ready_report_candidates_from_db
from was_reports.data.report_runs import list_report_runs_ready_for_email_from_db
from was_reports.qualys.qualys_client import (
    QUALYS_INVALID_CREDENTIALS_EXIT_CODE,
    QualysInvalidCredentialsError,
    configure_credential_alert,
    notify_credential_failure,
    preserve_credential_failure,
    qualys_command,
)
from was_reports.utils.database import connect
from was_reports.utils.env import load_env_file, require_env
from was_reports.utils.logging_config import configure_logging

LOGGER = logging.getLogger(__name__)
ACTIVE_DURATION_CHECKPOINT_SECONDS = 30


class BatchActiveDurationMonitor:
    """Persist recoverable coordinator runtime without affecting batch work."""

    def __init__(
        self,
        batch_id,
        started_at,
        persist,
        interval_seconds=ACTIVE_DURATION_CHECKPOINT_SECONDS,
        clock=None,
    ):
        """Configure one batch-local background checkpoint worker."""
        if interval_seconds <= 0:
            raise ValueError("Active-duration checkpoint interval must be positive.")
        self.batch_id = batch_id
        self.started_at = started_at
        self.persist = persist
        self.interval_seconds = interval_seconds
        self.clock = clock or monotonic
        self.stop_event = Event()
        self.thread = Thread(
            target=self._run,
            name="was-batch-active-duration",
            daemon=True,
        )
        self.thread_started = False

    def checkpoint(self, phase):
        """Persist one phase boundary, logging and tolerating database failure."""
        elapsed = max(0.0, self.clock() - self.started_at)
        try:
            self.persist(self.batch_id, elapsed)
        except Exception as error:
            LOGGER.warning(
                "Unable to checkpoint WAS batch active duration during %s: %s.",
                phase,
                type(error).__name__,
                extra={"event": "batch_duration_checkpoint_failed"},
            )
            return False
        return True

    def _run(self):
        """Checkpoint periodically until the coordinator requests shutdown."""
        while not self.stop_event.wait(self.interval_seconds):
            self.checkpoint("periodic")

    def start(self):
        """Record startup and begin periodic checkpoints."""
        self.checkpoint("start")
        try:
            self.thread.start()
            self.thread_started = True
        except Exception as error:
            LOGGER.warning(
                "Unable to start WAS batch active-duration checkpoint worker: %s.",
                type(error).__name__,
                extra={"event": "batch_duration_checkpoint_start_failed"},
            )

    def stop(self):
        """Stop, join, and record one final unfinished-batch checkpoint."""
        self.stop_event.set()
        if self.thread_started:
            self.thread.join(timeout=self.interval_seconds + 1)
            if self.thread.is_alive():
                LOGGER.warning(
                    "WAS batch active-duration checkpoint worker did not stop promptly.",
                    extra={"event": "batch_duration_checkpoint_stop_delayed"},
                )
        self.checkpoint("stop")


@contextmanager
def capacity_database_environment():
    """Route this trial and its children to explicit test settings only."""
    suffixes = (
        "HOST",
        "NAME",
        "USERNAME",
        "PASSWORD",
        "PORT",
        "SSLMODE",
        "CONNECT_TIMEOUT_SECONDS",
    )
    settings = {}
    for suffix in suffixes:
        source = "TEST_WAS_DB_" + suffix
        value = os.environ.get(source)
        if not value or not value.strip():
            raise RuntimeError(
                "Missing required environment variable: {}".format(source)
            )
        settings["WAS_DB_" + suffix] = value
    previous = {name: os.environ.get(name) for name in settings}
    os.environ.update(settings)
    try:
        yield
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def expected_candidates(value):
    """Parse automatic workload sizing or an optional strict positive count."""
    if value.strip().lower() == "auto":
        return None
    try:
        count = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "Use auto or a positive candidate count."
        ) from error
    if count <= 0:
        raise argparse.ArgumentTypeError("Candidate count must be positive.")
    return count


def parse_args(argv=None):
    """Require an explicit trial identity, workload, and approved recipients."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", type=UUID)
    parser.add_argument("--workload-label", default="capacity-current-workload")
    parser.add_argument("--test-recipients", required=True)
    parser.add_argument("--workers", type=int, default=30)
    parser.add_argument(
        "--worker-backend", choices=("process", "docker"), default="process"
    )
    parser.add_argument("--worker-image", default="was-reporting")
    parser.add_argument("--output-root", type=Path, default=Path("/output"))
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--expected-candidates", type=expected_candidates, default=None)
    continuation = parser.add_mutually_exclusive_group()
    continuation.add_argument("--continue-latest", action="store_true")
    continuation.add_argument("--continue-run", type=UUID)
    parser.add_argument("--days-back", type=int, default=7)
    parser.add_argument("--lookback-days", type=int, default=3)
    parser.add_argument("--max-seconds", type=int, default=28800)
    parser.add_argument("--apply", action="store_true")
    arguments = parser.parse_args(argv)
    if not 1 <= arguments.workers <= 30:
        parser.error("--workers must be from 1 through 30.")
    if min(arguments.days_back, arguments.lookback_days, arguments.max_seconds) <= 0:
        parser.error("Candidate count and lookback windows must be positive.")
    if arguments.max_seconds > 28800:
        parser.error("--max-seconds cannot exceed the eight-hour capacity target.")
    if not arguments.workload_label.strip():
        parser.error("--workload-label must identify the clone baseline.")
    if len(arguments.workload_label) > 200:
        parser.error("--workload-label cannot exceed 200 characters.")
    arguments.run_id = str(arguments.run_id or uuid4())
    arguments.continue_run = (
        str(arguments.continue_run) if arguments.continue_run else None
    )
    arguments.continuation_manifest = None
    return arguments


def load_continuation(cursor, arguments, root=Path("/output/capacity")):
    """Select a database-backed prior trial and validate its immutable workload."""
    if arguments.continue_latest:
        cursor.execute(
            "SELECT batch_id FROM was_batch_runs WHERE run_mode='capacity' "
            "ORDER BY started_at DESC, batch_id DESC LIMIT 1"
        )
    else:
        cursor.execute(
            "SELECT batch_id FROM was_batch_runs WHERE run_mode='capacity' "
            "AND batch_id=%s",
            (arguments.continue_run,),
        )
    row = cursor.fetchone()
    if not row:
        raise ValueError(
            "No matching capacity batch exists in this clone; start a new trial."
        )
    parent_run_id = str(UUID(str(row[0])))
    if parent_run_id == arguments.run_id:
        raise ValueError(
            "Continuation requires a new run ID, separate from its parent."
        )
    manifest_path = root / parent_run_id / "workload.json"
    if not manifest_path.is_file():
        raise ValueError(
            "Prior trial has no workload manifest, possibly stopped before refresh; "
            "start a new trial after reconciling the clone."
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    identifiers = manifest.get("candidate_ids")
    candidates = manifest.get("candidates")
    if (
        manifest.get("run_id") != parent_run_id
        or not isinstance(identifiers, list)
        or not isinstance(candidates, list)
        or any(
            type(identifier) is not int or identifier <= 0 for identifier in identifiers
        )
        or len(set(identifiers)) != len(identifiers)
        or any(not isinstance(candidate, dict) for candidate in candidates)
        or [candidate.get("tracker_id") for candidate in candidates] != identifiers
        or manifest.get("candidate_count") != len(identifiers)
    ):
        raise ValueError(
            "Prior workload manifest identity or candidate IDs are invalid."
        )
    cursor.execute(
        "SELECT id, tag FROM was_daily_report_tracker WHERE id=ANY(%s)", (identifiers,)
    )
    current = dict(cursor.fetchall())
    if current != {
        candidate["tracker_id"]: candidate.get("tag") for candidate in candidates
    }:
        raise ValueError(
            "Prior workload does not match this clone, possibly after a reset; "
            "start a new trial."
        )
    root_run_id = str(UUID(str(manifest.get("root_run_id", parent_run_id))))
    arguments.continue_run = parent_run_id
    arguments.continuation_manifest = dict(
        manifest, parent_run_id=parent_run_id, root_run_id=root_run_id
    )
    return identifiers


def guard_database(arguments):
    """Verify live isolation and retain a clone-wide lock for applied trials."""
    expected_database = require_env("WAS_DB_NAME")
    expected_user = require_env("WAS_DB_USERNAME")
    if not all(
        value.startswith("was_capacity_")
        for value in (expected_database, expected_user)
    ):
        raise ValueError("Dedicated database and role must start with was_capacity_.")
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT current_database(), current_user, rolsuper, "
                "rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname=current_user"
            )
            database, username, superuser, createdb, createrole = cursor.fetchone()
            if (database, username) != (expected_database, expected_user) or any(
                (superuser, createdb, createrole)
            ):
                raise ValueError(
                    "Live database identity or role privileges are unsafe."
                )
            if arguments.apply:
                cursor.execute(
                    "SELECT pg_try_advisory_lock(hashtext(current_database()), "
                    "hashtext('was_capacity_trial'))"
                )
                if not cursor.fetchone()[0]:
                    raise ValueError("Another capacity trial holds this clone.")
            cursor.execute(
                "SELECT EXISTS(SELECT 1 FROM was_batch_runs WHERE batch_id=%s)",
                (arguments.run_id,),
            )
            if cursor.fetchone()[0]:
                raise ValueError(
                    "Run ID already exists; restore the baseline for a new trial."
                )
            continuing = arguments.continue_latest or arguments.continue_run is not None
            allowed_ids = (
                load_continuation(cursor, arguments, arguments.output_root / "capacity")
                if continuing
                else []
            )
            cursor.execute(
                "SELECT EXISTS(SELECT 1 FROM was_report_runs WHERE status='running' "
                "OR email_status='sending' OR (status='completed' "
                "AND COALESCE(email_status,'pending') IN ('pending','failed') "
                "AND NOT (COALESCE(source_tracker_id,0)=ANY(%s))))",
                (allowed_ids,),
            )
            if cursor.fetchone()[0]:
                raise ValueError("Clone contains active or deliverable prior reports.")
        connection.rollback()
        return connection
    except BaseException:
        connection.close()
        raise


def command(module, *arguments):
    """Build a subprocess command without shell expansion."""
    return [sys.executable, "-m", module, *arguments]


def verify_worker_backend(arguments):
    """Check Docker availability and the local image without pulling or writing."""
    if arguments.worker_backend != "docker":
        return
    for check_command in (
        ["docker", "version", "--format", "{{.Server.Version}}"],
        ["docker", "image", "inspect", "--", arguments.worker_image],
    ):
        try:
            subprocess.run(  # nosec B603 B607
                check_command,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError(
                "Docker worker preflight failed; verify the Docker daemon and build the local worker image."
            ) from error


def trial_counts(run_id):
    """Count only current-trial generated artifacts and durable deliveries."""
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*), COUNT(*) FILTER (WHERE attempts.generated "
                "AND runs.artifact_type='pdf'), COUNT(*) FILTER (WHERE attempts.generated "
                "AND runs.artifact_type='notification'), COUNT(*) FILTER (WHERE "
                "runs.email_status='sent' AND runs.emailed_at >= batch.started_at), "
                "ARRAY_AGG(attempts.tracker_id), COUNT(*) FILTER "
                "(WHERE runs.status='failed' OR runs.email_status='failed'), "
                "COUNT(*) FILTER (WHERE runs.email_status='held' OR "
                "(runs.status='failed' AND (STRPOS(COALESCE(runs.error_message,''), "
                "'QualysReportCreationUncertainError') > 0 OR STRPOS(COALESCE(runs.error_message,''), "
                "'creation outcome is uncertain') > 0))) "
                "FROM was_batch_report_attempts attempts "
                "JOIN was_batch_runs batch ON batch.batch_id=attempts.batch_id "
                "LEFT JOIN was_report_runs runs ON runs.id=attempts.report_run_id "
                "WHERE attempts.batch_id=%s",
                (run_id,),
            )
            return dict(
                zip(
                    (
                        "attempted",
                        "pdfs_generated",
                        "notifications_generated",
                        "sent",
                        "tracker_ids",
                        "failed",
                        "blocked",
                    ),
                    cursor.fetchone(),
                )
            )
    finally:
        connection.close()


def continuation_status(identifiers, batch_id):
    """Measure the saved workload and seed this continuation's own summary rows."""
    # Third-Party Libraries
    from was_reports.reporting import analyst_summaries

    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT tracker.id, runs.id, runs.status, runs.email_status, "
                "runs.artifact_type, runs.emailed_at, runs.error_message FROM was_daily_report_tracker tracker "
                "LEFT JOIN LATERAL (SELECT id,status,email_status,artifact_type,emailed_at,error_message "
                "FROM was_report_runs WHERE source_tracker_id=tracker.id "
                "AND delivery_purpose='customer' ORDER BY id DESC LIMIT 1) runs ON TRUE "
                "WHERE tracker.id=ANY(%s)",
                (identifiers,),
            )
            rows = cursor.fetchall()
    finally:
        connection.close()
    if {row[0] for row in rows} != set(identifiers):
        raise ValueError("Continuation workload changed during execution.")
    result = {
        "attempted": len(rows),
        "pdfs_generated": 0,
        "notifications_generated": 0,
        "sent": 0,
        "blocked": 0,
        "failed": 0,
        "tracker_ids": identifiers,
    }
    for (
        tracker_id,
        report_run_id,
        status,
        email_status,
        artifact_type,
        emailed_at,
        error_message,
    ) in rows:
        generated = status == "completed" and artifact_type in {"pdf", "notification"}
        sent = email_status == "sent" and emailed_at is not None
        uncertain = any(
            marker in (error_message or "")
            for marker in (
                "QualysReportCreationUncertainError",
                "creation outcome is uncertain",
            )
        )
        retry_safe = (
            status == "failed"
            and not emailed_at
            and (email_status or "pending") in {"pending", "failed"}
            and not uncertain
        )
        blocked = (status == "failed" and not retry_safe) or email_status == "held"
        if generated:
            result[
                "pdfs_generated"
                if artifact_type == "pdf"
                else "notifications_generated"
            ] += 1
        result["sent"] += int(sent)
        result["blocked"] += int(blocked)
        result["failed"] += int(status == "failed" or email_status == "failed")
        analyst_summaries.record_report_attempt(
            batch_id,
            tracker_id,
            0,
            generated=generated,
            sent=sent,
            report_run_id=report_run_id,
            artifact_type=artifact_type,
            error="NeedsReconciliation" if blocked else None,
        )
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE was_batch_report_attempts attempts SET sent_recorded_at=runs.emailed_at "
                "FROM was_report_runs runs WHERE attempts.batch_id=%s "
                "AND attempts.report_run_id=runs.id AND attempts.sent "
                "AND runs.email_status='sent' AND runs.emailed_at IS NOT NULL",
                (batch_id,),
            )
        connection.commit()
    finally:
        connection.close()
    result["remaining"] = len(rows) - result["sent"]
    return result


def stop_process(process) -> bool:
    """Stop an isolated process group and report whether the child exited."""
    for signal_number, timeout in ((signal.SIGTERM, 30), (signal.SIGKILL, 5)):
        try:
            os.killpg(process.pid, signal_number)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=timeout)
            return True
        except subprocess.TimeoutExpired:
            continue
    return False


def phase_environment(role: str, phase: str) -> dict[str, str]:
    """Return a child environment with deterministic logging context."""
    environment = dict(os.environ)
    environment["WAS_LOG_ROLE"] = role
    environment["WAS_LOG_PHASE"] = phase
    environment.pop("WAS_LOG_WORKER_INDEX", None)
    return environment


def run_phase(arguments, *, check, timeout, environment=None):
    """Bound a phase and stop its descendants on cancellation or timeout."""
    process = subprocess.Popen(  # nosec B603
        arguments,
        env=environment,
        start_new_session=True,
    )
    try:
        returncode = process.wait(timeout=timeout)
    except BaseException:
        stop_process(process)
        raise
    if check and returncode == QUALYS_INVALID_CREDENTIALS_EXIT_CODE:
        raise QualysInvalidCredentialsError()
    if check and returncode:
        raise subprocess.CalledProcessError(returncode, arguments)
    return subprocess.CompletedProcess(arguments, returncode)


def _poll_worker_statuses(workers) -> list[int | None]:
    """Abort on any credential rejection, even while earlier workers are busy."""
    statuses = [worker.poll() for worker in workers]
    if QUALYS_INVALID_CREDENTIALS_EXIT_CODE in statuses:
        raise QualysInvalidCredentialsError()
    return statuses


def _stop_workers(workers, backend: str, *, concurrent: bool) -> list[str]:
    """Stop all owned workers, signaling peers together after credential rejection."""

    def stop_worker(worker) -> str | None:
        """Keep one cleanup failure from preventing another worker's shutdown."""
        try:
            if backend == "docker":
                worker.stop()
            elif worker.poll() is None and not stop_process(worker):
                return "TimeoutExpired"
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            return type(error).__name__
        return None

    if concurrent and len(workers) > 1:
        with ThreadPoolExecutor(max_workers=len(workers)) as executor:
            return [error for error in executor.map(stop_worker, workers) if error]
    return [error for error in map(stop_worker, workers) if error]


def _can_finalize_after_credential_failure(tracker_ids: list[int]) -> bool:
    """Check the saved workload for claims left by stopped production workers."""
    try:
        with closing(connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT NOT EXISTS (SELECT 1 FROM was_report_runs "
                "WHERE source_tracker_id = ANY(%s) "
                "AND (status = 'running' OR email_status = 'sending'))",
                (tracker_ids,),
            )
            return cursor.fetchone()[0]
    except (PostgresError, RuntimeError, ValueError, OSError) as error:
        LOGGER.error("Could not verify worker claims (%s).", type(error).__name__)
        return False


def execute_trial(arguments, recipients, output_directory):
    """Refresh, validate workload, execute partitions, then deliver and summarize."""
    # Third-Party Libraries
    from was_reports.reporting import analyst_summaries
    from was_reports.utils.capacity_telemetry import resource_monitor

    continuing = arguments.continuation_manifest is not None
    run_mode = getattr(arguments, "run_mode", "capacity")
    configure_credential_alert(
        batch_id=arguments.run_id, override_recipients=recipients
    )
    recipient_arguments = ["--test-recipients", recipients] if recipients else []
    days_back = (
        "all" if continuing or arguments.days_back is None else str(arguments.days_back)
    )
    summary_module = "was_reports.reporting.analyst_summaries"
    summary_arguments = [
        "--batch-id",
        arguments.run_id,
        "--days-back",
        days_back,
        *recipient_arguments,
    ]
    workers = []
    succeeded = False
    started = monotonic()
    result = {
        "run_id": arguments.run_id,
        "capacity_pass": False,
        "worker_backend": arguments.worker_backend,
    }
    expected_count = None
    existing_delivery_ids = []
    scope_environment = (
        "WAS_CAPACITY_TRACKER_IDS",
        "WAS_BATCH_TRACKER_IDS",
        "WAS_CAPACITY_CONTINUATION",
        "WAS_CAPACITY_PROGRESS",
        "WAS_BATCH_EXECUTION_ERROR",
    )
    previous_scope = {name: os.environ.get(name) for name in scope_environment}
    workflow_clean = False
    trial_elapsed = None

    def remaining():
        """Return remaining trial time, failing before launching overdue work."""
        seconds = arguments.max_seconds - (monotonic() - started)
        if seconds <= 0:
            raise TimeoutError("Coordinated batch exceeded its time budget.")
        return seconds

    with resource_monitor(output_directory):
        analyst_summaries.start_batch(
            arguments.run_id,
            parent_batch_id=(
                arguments.continuation_manifest.get("parent_run_id")
                if continuing
                else None
            ),
            root_batch_id=(
                arguments.continuation_manifest.get("root_run_id")
                if continuing
                else arguments.run_id
            ),
        )
        active_duration_monitor = None
        if run_mode == "capacity":
            active_duration_monitor = BatchActiveDurationMonitor(
                arguments.run_id,
                started,
                analyst_summaries.checkpoint_batch_active_duration,
            )
            active_duration_monitor.start()

        def checkpoint_active_duration(phase):
            """Record a capacity phase boundary when monitoring is enabled."""
            if active_duration_monitor is not None:
                active_duration_monitor.checkpoint(phase)

        try:
            if continuing:
                snapshot = dict(
                    arguments.continuation_manifest,
                    run_id=arguments.run_id,
                    workers=arguments.workers,
                    workload_label=arguments.workload_label,
                )
            else:
                tracker_refresh_command = command(
                    "was_reports.commands.update_tracker_cli",
                    "--lookback-days",
                    str(arguments.lookback_days),
                )
                delete_apps_authorized = (
                    run_mode == "production"
                    and getattr(arguments, "delete_apps", False)
                    and recipients is None
                )
                if delete_apps_authorized:
                    tracker_refresh_command.append("--delete-apps")
                run_phase(
                    tracker_refresh_command,
                    check=True,
                    timeout=remaining(),
                    environment=phase_environment("tracker", "tracker_refresh"),
                )
                checkpoint_active_duration("tracker-refresh")
                candidates = list_ready_report_candidates_from_db(
                    days_back=arguments.days_back
                )
                candidate_rows = [
                    {
                        "tracker_id": candidate.id,
                        "tag": candidate.tag,
                        "template": candidate.template,
                    }
                    for candidate in candidates
                ]
                selected_ids = {candidate.id for candidate in candidates}
                for report_run in list_report_runs_ready_for_email_from_db(
                    include_previous_failures=True, days_back=arguments.days_back
                ):
                    tracker_id = report_run.source_tracker_id
                    if (
                        tracker_id is not None
                        and tracker_id not in selected_ids
                        and getattr(report_run, "delivery_purpose", "customer")
                        == "customer"
                    ):
                        selected_ids.add(tracker_id)
                        existing_delivery_ids.append(tracker_id)
                        candidate_rows.append(
                            {
                                "tracker_id": tracker_id,
                                "tag": report_run.stakeholder_tag,
                                "template": getattr(report_run, "template", None),
                            }
                        )
                snapshot = {
                    "run_id": arguments.run_id,
                    "root_run_id": arguments.run_id,
                    "workload_label": arguments.workload_label,
                    "delivery_mode": "test" if recipients else "customer",
                    "recipient_scope": (
                        approved_recipient_scope(recipients)
                        if recipients
                        else "stored-customer"
                    ),
                    "workers": arguments.workers,
                    "candidate_count": len(candidate_rows),
                    "generation_count": len(candidates),
                    "existing_delivery_count": len(existing_delivery_ids),
                    "candidate_ids": [row["tracker_id"] for row in candidate_rows],
                    "candidates": candidate_rows,
                    "notification_count": sum(
                        candidate.template in {"All NWS", "FCEB All NWS"}
                        for candidate in candidates
                    ),
                }
            expected_count = snapshot["candidate_count"]
            snapshot["worker_backend"] = arguments.worker_backend
            result.update(
                {
                    "expected": expected_count,
                    "continuation": continuing,
                    "root_run_id": snapshot.get("root_run_id", arguments.run_id),
                    "parent_run_id": snapshot.get("parent_run_id"),
                }
            )
            scope_name = (
                "WAS_CAPACITY_TRACKER_IDS"
                if run_mode == "capacity"
                else "WAS_BATCH_TRACKER_IDS"
            )
            os.environ[scope_name] = json.dumps(snapshot["candidate_ids"])
            if run_mode == "capacity":
                os.environ["WAS_CAPACITY_CONTINUATION"] = "1" if continuing else "0"
            print(
                "{} run {} selected {} outcomes{}.".format(
                    run_mode.title(),
                    arguments.run_id,
                    expected_count,
                    " (continuation)" if continuing else "",
                )
            )
            LOGGER.info(
                "%s batch selected %s outcome(s)%s.",
                run_mode.title(),
                expected_count,
                " as a continuation" if continuing else "",
                extra={"event": "batch_workload_selected"},
            )
            (output_directory / "workload.json").write_text(
                json.dumps(snapshot, indent=2), encoding="utf-8"
            )
            checkpoint_active_duration("workload-selected")
            if (
                arguments.expected_candidates is not None
                and expected_count != arguments.expected_candidates
            ):
                raise ValueError(
                    "Refreshed candidate count differs from expected workload."
                )
            if continuing:
                result.update(
                    continuation_status(snapshot["candidate_ids"], arguments.run_id)
                )
                result["inherited_sent"] = result["sent"]
                result["inherited_generated"] = (
                    result["pdfs_generated"] + result["notifications_generated"]
                )
            elif existing_delivery_ids:
                inherited = continuation_status(existing_delivery_ids, arguments.run_id)
                result["inherited_generated"] = (
                    inherited["pdfs_generated"] + inherited["notifications_generated"]
                )
            run_phase(
                command(summary_module, "--phase", "tracker", *summary_arguments),
                check=True,
                timeout=remaining(),
                environment=phase_environment("tracker-summary", "tracker_summary"),
            )
            checkpoint_active_duration("tracker-summary")
            for worker_index in range(arguments.workers if expected_count else 0):
                _poll_worker_statuses(workers)
                worker_command = command(
                    "was_reports.commands.batch_runner",
                    "--recent-scans",
                    "--skip-tracker-refresh",
                    "--worker-count",
                    str(arguments.workers),
                    "--worker-index",
                    str(worker_index),
                    "--create-missing-password",
                    "--continue-on-error",
                    "--days-back",
                    days_back,
                    "--send-email",
                    *recipient_arguments,
                    "--skip-ready-email-retry",
                    "--output-directory",
                    str(output_directory)
                )
                if arguments.worker_backend == "docker":
                    # Third-Party Libraries
                    from was_reports.utils.capacity_workers import launch_docker_worker

                    workers.append(
                        launch_docker_worker(
                            worker_command,
                            run_id=arguments.run_id,
                            worker_index=worker_index,
                            image=arguments.worker_image,
                            output_directory=arguments.output_root.resolve(),
                        )
                    )
                else:
                    worker_environment = phase_environment(
                        "worker", "report_generation"
                    )
                    worker_environment["WAS_LOG_WORKER_INDEX"] = str(worker_index)
                    workers.append(
                        # The command is assembled internally as an argument vector.
                        subprocess.Popen(  # nosec B603
                            worker_command,
                            env=worker_environment,
                            start_new_session=True,
                        )
                    )
            statuses = _poll_worker_statuses(workers)
            while None in statuses:
                sleep(min(0.1, remaining()))
                statuses = _poll_worker_statuses(workers)
            checkpoint_active_duration("workers-complete")
            delivery = (
                run_phase(
                    command(
                        "was_mailer.email_reports",
                        "--all-ready",
                        "--include-previous-failures",
                        "--days-back",
                        days_back,
                        *recipient_arguments
                    ),
                    check=False,
                    timeout=remaining(),
                    environment=phase_environment("delivery", "email_delivery"),
                )
                if expected_count
                else subprocess.CompletedProcess([], 0)
            )
            checkpoint_active_duration("delivery-complete")
            trial_elapsed = monotonic() - started
            if continuing:
                result.update(
                    continuation_status(snapshot["candidate_ids"], arguments.run_id)
                )
            elif expected_count:
                result.update(trial_counts(arguments.run_id))
            else:
                result.update(
                    {
                        "attempted": 0,
                        "pdfs_generated": 0,
                        "notifications_generated": 0,
                        "sent": 0,
                        "tracker_ids": [],
                    }
                )
            result["remaining"] = expected_count - result["sent"]
            result.update(
                {
                    "worker_exit_codes": statuses,
                    "delivery_exit_code": delivery.returncode,
                }
            )
            workflow_clean = not any(statuses) and delivery.returncode == 0
            succeeded = (
                result["attempted"] == expected_count
                and set(result["tracker_ids"] or []) == set(snapshot["candidate_ids"])
                and result["pdfs_generated"] + result["notifications_generated"]
                == expected_count
                and result["sent"] == expected_count
                and trial_elapsed <= arguments.max_seconds
            )
        except BaseException as error:
            result["execution_error"] = type(error).__name__
            LOGGER.error(
                "Coordinated WAS batch failed: %s.",
                type(error).__name__,
                extra={"event": "batch_failed"},
            )
            raise
        finally:
            active_error = sys.exception()
            credentials_rejected = isinstance(
                active_error, QualysInvalidCredentialsError
            )
            cleanup_errors = _stop_workers(
                workers,
                arguments.worker_backend,
                concurrent=credentials_rejected,
            )
            if credentials_rejected:
                # Alert even when outstanding claims prevent the final summary.
                notify_credential_failure()
            if cleanup_errors:
                result["worker_cleanup_errors"] = cleanup_errors
                workflow_clean = False
                succeeded = False
            if active_duration_monitor is not None:
                active_duration_monitor.stop()
            trial_elapsed = monotonic() - started
            if trial_elapsed > arguments.max_seconds:
                succeeded = False
            if expected_count:
                try:
                    persisted = (
                        continuation_status(snapshot["candidate_ids"], arguments.run_id)
                        if continuing
                        else trial_counts(arguments.run_id)
                    )
                    result.update(persisted)
                    result["remaining"] = expected_count - result["sent"]
                    result["counts_available"] = True
                except Exception as error:
                    result["counts_available"] = False
                    result["counts_error"] = type(error).__name__
            summary_succeeded = False
            summary_started = monotonic()
            try:
                os.environ["WAS_CAPACITY_PROGRESS"] = json.dumps(
                    {
                        "total": expected_count or 0,
                        "completed": result.get("pdfs_generated", 0)
                        + result.get("notifications_generated", 0),
                        "failed": result.get("failed", 0),
                        "remaining": result.get("remaining", expected_count or 0),
                        "blocked": result.get("blocked", 0),
                    }
                )
                os.environ["WAS_BATCH_OUTCOME"] = "completed" if succeeded else "failed"
                if active_error is not None:
                    os.environ["WAS_BATCH_EXECUTION_ERROR"] = type(
                        active_error
                    ).__name__
                # Recovery requires an unfinished batch with a pending final summary.
                if (
                    credentials_rejected
                    and run_mode == "production"
                    and workers
                    and (
                        cleanup_errors
                        or not _can_finalize_after_credential_failure(
                            snapshot["candidate_ids"]
                        )
                    )
                ):
                    result["finalization_deferred"] = True
                    LOGGER.warning(
                        "Batch %s remains open because worker claims may still be active. "
                        "Verify worker shutdown and reconcile outstanding operations "
                        "after checking Qualys credentials.",
                        arguments.run_id,
                    )
                else:
                    with preserve_credential_failure(active_error):
                        analyst_summaries.finish_batch(
                            arguments.run_id,
                            os.environ["WAS_BATCH_OUTCOME"],
                            active_duration_seconds=trial_elapsed,
                        )
                        summary = run_phase(
                            command(
                                summary_module, "--phase", "final", *summary_arguments
                            ),
                            check=False,
                            timeout=60,
                            environment=phase_environment(
                                "final-summary", "final_summary"
                            ),
                        )
                        summary_succeeded = summary.returncode == 0
            finally:
                result.update(
                    {
                        "elapsed_seconds": trial_elapsed,
                        "summary_seconds": monotonic() - summary_started,
                        "summary_succeeded": summary_succeeded,
                        "workflow_clean": workflow_clean and summary_succeeded,
                        "workflow_completed": succeeded and summary_succeeded,
                        "capacity_pass": (
                            run_mode == "capacity"
                            and succeeded
                            and not continuing
                            and bool(expected_count)
                        ),
                    }
                )
                (output_directory / "result.json").write_text(
                    json.dumps(result, indent=2), encoding="utf-8"
                )
                for name, value in previous_scope.items():
                    if value is None:
                        os.environ.pop(name, None)
                    else:
                        os.environ[name] = value
                completion_label = (
                    "capacity pass" if run_mode == "capacity" else "workflow completed"
                )
                completion_value = (
                    result["capacity_pass"]
                    if run_mode == "capacity"
                    else result["workflow_completed"]
                )
                print(
                    "{} outcomes: sent {}; remaining {}; blocked {}; {} {}.".format(
                        run_mode.title(),
                        result.get("sent", 0),
                        result.get("remaining", "unknown"),
                        result.get("blocked", 0),
                        completion_label,
                        completion_value,
                    )
                )
                LOGGER.info(
                    "%s batch finished: sent=%s remaining=%s blocked=%s %s=%s.",
                    run_mode.title(),
                    result.get("sent", 0),
                    result.get("remaining", "unknown"),
                    result.get("blocked", 0),
                    completion_label.replace(" ", "_"),
                    completion_value,
                    extra={"event": "batch_finished"},
                )
    return 0 if result["workflow_completed"] else 1


@qualys_command
def main(argv=None):
    """Run read-only isolation checks by default without external side effects."""
    arguments = parse_args(argv)
    if arguments.env_file is not None and not arguments.env_file.is_file():
        raise ValueError("Specified environment file does not exist.")
    load_env_file(arguments.env_file)
    with capacity_database_environment():
        return run_capacity(arguments)


def run_capacity(arguments):
    """Run isolation checks and trial with the selected test environment."""
    verify_worker_backend(arguments)
    connection = guard_database(arguments)
    try:
        recipients = ",".join(approved_analyst_recipients(arguments.test_recipients))
        print("Capacity run ID: {}".format(arguments.run_id))
        if not arguments.apply:
            print(
                "Isolation and recipient checks passed. No refresh, writes, or sends."
            )
            return 0
        require_env("WAS_EMAIL_SOURCE")
        require_env("WAS_REPORTS_BUCKET_NAME")
        if arguments.continuation_manifest:
            arguments.workload_label = "continuation of {}".format(
                arguments.continue_run
            )
        return run_coordinated(arguments, recipients)
    finally:
        connection.close()


def run_coordinated(arguments, recipients=None):
    """Execute either mode through the same phase engine and worker topology."""
    run_mode = getattr(arguments, "run_mode", "capacity")
    if run_mode not in {"capacity", "production"}:
        raise ValueError("Unsupported coordinated batch mode.")
    output_directory = (
        arguments.output_root.resolve()
        / ("capacity" if run_mode == "capacity" else "batches")
        / arguments.run_id
    )
    output_directory.mkdir(parents=True, exist_ok=False, mode=0o700)
    settings = {
        "WAS_ANALYST_BATCH_ID": arguments.run_id,
        "WAS_RUN_MODE": run_mode,
        "WAS_REPORT_WORKERS": str(arguments.workers),
        "WAS_WORKLOAD_LABEL": arguments.workload_label,
        "WAS_OUTPUT_DIRECTORY": str(output_directory),
        "WAS_METRICS_DIRECTORY": str(output_directory / "metrics"),
        "WAS_LOG_DIRECTORY": str(
            arguments.output_root.resolve() / "logs" / "batches" / arguments.run_id
        ),
        "WAS_LOG_ROLE": "coordinator",
        "WAS_LOG_PHASE": "coordination",
    }
    if run_mode == "capacity":
        settings.update(
            {
                "WAS_CAPACITY_RUN_ID": arguments.run_id,
                "WAS_REPORTS_PREFIX": "capacity/" + arguments.run_id,
                "WAS_REPORT_STORAGE": "s3",
            }
        )
    previous = {name: os.environ.get(name) for name in settings}
    previous_handler = signal.getsignal(signal.SIGTERM)
    try:
        os.environ.update(settings)
        configure_logging()
        signal.signal(signal.SIGTERM, interrupt_trial)
        return execute_trial(arguments, recipients, output_directory)
    finally:
        signal.signal(signal.SIGTERM, previous_handler)
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def interrupt_trial(signum, frame):
    """Unwind the trial on container termination so workers are stopped."""
    raise KeyboardInterrupt("Capacity trial interrupted.")


if __name__ == "__main__":
    raise SystemExit(main())

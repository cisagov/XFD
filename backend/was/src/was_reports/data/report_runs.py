"""Report run data access for WAS batch execution tracking."""

# Future Python Libraries
from __future__ import annotations

# Standard Python Libraries
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import logging
from typing import TYPE_CHECKING, cast
from uuid import uuid4

# Third-Party Libraries
from psycopg2 import sql
from was_reports.data.daily_report_tracker import (
    lock_tracker_tag,
    record_tracker_digest_failure,
)

if TYPE_CHECKING:
    # Third-Party Libraries
    from psycopg2.extensions import connection

RUNNING = "running"
COMPLETED = "completed"
FAILED = "failed"
EMAIL_PENDING = "pending"
EMAIL_SENDING = "sending"
EMAIL_SENT = "sent"
EMAIL_FAILED = "failed"
EMAIL_HELD = "held"
EMAIL_RECONCILIATION_PREFIX = "Manual email reconciliation:"
EMAIL_RETRY_AUTHORIZATION_PREFIX = "{} retry authorized:".format(
    EMAIL_RECONCILIATION_PREFIX
)
MAX_EMAIL_RECONCILIATION_EVIDENCE_LENGTH = 500
MAX_EMAIL_RECONCILIATION_SCOPE_LENGTH = 100
DEFAULT_REPORT_RUN_STALE_SECONDS = 300
DEFAULT_EMAIL_CLAIM_STALE_SECONDS = 300
LOGGER = logging.getLogger(__name__)


class ActiveReportOperationError(RuntimeError):
    """Indicate that an active report operation already owns a stakeholder."""


@dataclass(frozen=True)
class ReportRun:
    """Database representation of one WAS report execution."""

    id: int
    stakeholder_tag: str
    status: str
    output_path: str | None = None
    artifact_type: str | None = None
    generation_token: str | None = None


@dataclass(frozen=True)
class ReportRunEmail:
    """Completed report run and stakeholder email fields."""

    id: int
    stakeholder_tag: str
    output_path: str | None
    report_password: str | None
    distro_email: str | None
    tech_poc_email: str | None
    was_report_poc: str | None
    source_tracker_id: int | None = None
    artifact_type: str | None = None
    template: str | None = None
    assignee_name: str | None = None
    recent_nws: str | None = None
    nws_summary: str | None = None
    remove_nws: str | None = None
    qualys_error: str | None = None
    last_scanned: int | None = None
    next_scheduled: int | None = None
    email_claim_token: str | None = None
    delivery_purpose: str = "customer"


@dataclass(frozen=True)
class ReportRunError:
    """Persisted report generation and email failure details."""

    id: int
    stakeholder_tag: str
    status: str
    email_status: str
    started_at: datetime | None
    completed_at: datetime | None
    error_message: str | None
    email_error: str | None


@dataclass(frozen=True)
class HeldEmailReconciliationPreview:
    """Current state and eligibility for one held-email reconciliation."""

    report_run_id: int
    stakeholder_tag: str
    report_status: str
    email_status: str
    delivery_purpose: str
    emailed_at: datetime | None
    email_claimed_at: datetime | None
    source_tracker_id: int | None
    tracker_report_sent_date: date | None
    eligible: bool
    ineligible_reason: str | None


@dataclass(frozen=True)
class QualysReportPollingState:
    """Qualys report identifiers retained for restart-safe polling."""

    detail_report_id: str | None = None
    xml_report_id: str | None = None


@dataclass(frozen=True)
class InterruptedReportRun:
    """Persisted customer report state eligible for guarded reboot recovery."""

    id: int
    stakeholder_tag: str
    source_tracker_id: int
    email_status: str
    updated_at: datetime
    detail_report_id: str | None
    detail_report_status: str | None
    xml_report_id: str | None
    xml_report_status: str | None
    tag_id: int | None
    organization_name: str | None
    template: str | None
    report_target_tag: str | None = None


QUALYS_REPORT_COLUMNS = {
    "detail": (
        "qualys_detail_report_id",
        "qualys_detail_report_status",
        "qualys_detail_last_polled_at",
    ),
    "xml": (
        "qualys_xml_report_id",
        "qualys_xml_report_status",
        "qualys_xml_last_polled_at",
    ),
}


def qualys_report_columns(artifact_label: str) -> tuple[str, str, str]:
    """Return approved report-state columns for one Qualys artifact label."""
    normalized_label = artifact_label.strip().lower()
    try:
        return QUALYS_REPORT_COLUMNS[normalized_label]
    except KeyError as error:
        raise ValueError("Qualys artifact label must be detail or xml.") from error


def get_qualys_report_polling_state(
    report_run_id: int,
    conn: connection,
) -> QualysReportPollingState:
    """Return persisted Qualys report identifiers for one report run."""
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT qualys_detail_report_id, qualys_xml_report_id
            FROM was_report_runs
            WHERE id = %s
            """,
            (report_run_id,),
        )
        row = cursor.fetchone()
    if row is None:
        raise LookupError("WAS report run {} was not found.".format(report_run_id))
    return QualysReportPollingState(
        detail_report_id=row[0],
        xml_report_id=row[1],
    )


def get_qualys_report_polling_state_by_id(
    report_run_id: int,
) -> QualysReportPollingState:
    """Return Qualys polling state using a managed database connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        return get_qualys_report_polling_state(report_run_id, conn)
    finally:
        close(conn)


def claim_qualys_report_creation(
    report_run_id: int,
    artifact_label: str,
    conn: connection,
    *,
    generation_token: str,
) -> bool:
    """Commit first creation intent, preserving uncertainty across retries.

    Legacy NULL status cannot prove whether a pre-upgrade create was attempted.
    Such runs require operator reconciliation before enabling retries.
    """
    id_column, status_column, _ = qualys_report_columns(artifact_label)
    query = sql.SQL(
        """
        UPDATE was_report_runs
        SET {status_column} = 'CREATE_REQUESTED', updated_at = NOW()
        WHERE id = %s AND status = %s AND generation_token = %s
          AND {status_column} IS NULL AND {id_column} IS NULL
        RETURNING id
        """
    ).format(
        status_column=sql.Identifier(status_column),
        id_column=sql.Identifier(id_column),
    )
    try:
        with conn.cursor() as cursor:
            cursor.execute(query, (report_run_id, RUNNING, generation_token))
            claimed = cursor.fetchone() is not None
            if not claimed:
                cursor.execute(
                    """
                    SELECT id FROM was_report_runs
                    WHERE id = %s AND status = %s AND generation_token = %s
                    """,
                    (report_run_id, RUNNING, generation_token),
                )
                if cursor.fetchone() is None:
                    raise ActiveReportOperationError(
                        "WAS generation ownership was lost."
                    )
            conn.commit()
            return claimed
    except Exception:
        conn.rollback()
        raise


def claim_qualys_report_creation_by_run_id(
    report_run_id: int,
    artifact_label: str,
    *,
    generation_token: str,
) -> bool:
    """Claim creation intent using a managed database connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        return claim_qualys_report_creation(
            report_run_id,
            artifact_label,
            conn,
            generation_token=generation_token,
        )
    finally:
        close(conn)


def record_qualys_report_id(
    report_run_id: int,
    artifact_label: str,
    report_id: str,
    conn: connection,
    *,
    generation_token: str,
) -> None:
    """Persist one Qualys report ID before status polling begins."""
    id_column, _, polled_column = qualys_report_columns(artifact_label)
    query = sql.SQL(
        """
        UPDATE was_report_runs
        SET {id_column} = %s,
            {polled_column} = NULL,
            updated_at = NOW()
        WHERE id = %s
          AND status = %s
          AND generation_token = %s
        RETURNING id
        """
    ).format(
        id_column=sql.Identifier(id_column),
        polled_column=sql.Identifier(polled_column),
    )
    try:
        with conn.cursor() as cursor:
            cursor.execute(query, (report_id, report_run_id, RUNNING, generation_token))
            if cursor.fetchone() is None:
                raise ActiveReportOperationError(
                    "Report run {} no longer owns the generation lease.".format(
                        report_run_id
                    )
                )
            conn.commit()
    except Exception:
        conn.rollback()
        raise


def record_qualys_report_id_by_run_id(
    report_run_id: int,
    artifact_label: str,
    report_id: str,
    *,
    generation_token: str,
) -> None:
    """Persist a Qualys report ID using a managed database connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        record_qualys_report_id(
            report_run_id,
            artifact_label,
            report_id,
            conn,
            generation_token=generation_token,
        )
    finally:
        close(conn)


def clear_qualys_report_id(
    report_run_id: int,
    artifact_label: str,
    report_id: str,
    conn: connection,
    *,
    generation_token: str,
) -> None:
    """Clear a Qualys report ID after its temporary report is deleted."""
    id_column, status_column, polled_column = qualys_report_columns(artifact_label)
    query = sql.SQL(
        """
        UPDATE was_report_runs
        SET {id_column} = NULL,
            {status_column} = NULL,
            {polled_column} = NULL,
            updated_at = NOW()
        WHERE id = %s
          AND status = %s
          AND generation_token = %s
          AND {id_column} = %s
        RETURNING id
        """
    ).format(
        id_column=sql.Identifier(id_column),
        status_column=sql.Identifier(status_column),
        polled_column=sql.Identifier(polled_column),
    )
    try:
        with conn.cursor() as cursor:
            cursor.execute(query, (report_run_id, RUNNING, generation_token, report_id))
            if cursor.fetchone() is None:
                raise ActiveReportOperationError(
                    "Report run {} no longer owns Qualys report {}.".format(
                        report_run_id,
                        report_id,
                    )
                )
            conn.commit()
    except Exception:
        conn.rollback()
        raise


def clear_qualys_report_id_by_run_id(
    report_run_id: int,
    artifact_label: str,
    report_id: str,
    *,
    generation_token: str,
) -> None:
    """Clear a Qualys report ID using a managed database connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        clear_qualys_report_id(
            report_run_id,
            artifact_label,
            report_id,
            conn,
            generation_token=generation_token,
        )
    finally:
        close(conn)


def record_qualys_report_status(
    report_run_id: int,
    artifact_label: str,
    status: str,
    conn: connection,
    *,
    generation_token: str,
) -> None:
    """Persist the latest status observed while polling a Qualys report."""
    _, status_column, polled_column = qualys_report_columns(artifact_label)
    query = sql.SQL(
        """
        UPDATE was_report_runs
        SET {status_column} = %s,
            {polled_column} = NOW(),
            updated_at = NOW()
        WHERE id = %s
          AND status = %s
          AND generation_token = %s
        RETURNING id
        """
    ).format(
        status_column=sql.Identifier(status_column),
        polled_column=sql.Identifier(polled_column),
    )
    try:
        with conn.cursor() as cursor:
            cursor.execute(query, (status, report_run_id, RUNNING, generation_token))
            if cursor.fetchone() is None:
                raise ActiveReportOperationError(
                    "Report run {} no longer owns the generation lease.".format(
                        report_run_id
                    )
                )
            conn.commit()
    except Exception:
        conn.rollback()
        raise


def record_qualys_report_status_by_run_id(
    report_run_id: int,
    artifact_label: str,
    status: str,
    *,
    generation_token: str,
) -> None:
    """Persist a Qualys polling status using a managed connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        record_qualys_report_status(
            report_run_id,
            artifact_label,
            status,
            conn,
            generation_token=generation_token,
        )
    finally:
        close(conn)


def _positive_seconds(name: str, default: int) -> int:
    """Return a positive timeout configured through the environment."""
    # First-Party Libraries
    # Third-Party Libraries
    from was_reports.utils.env import getenv

    raw_value = getenv(name, str(default))
    try:
        value = int(raw_value or default)
    except ValueError as error:
        raise ValueError("{} must be an integer.".format(name)) from error
    if value < 1:
        raise ValueError("{} must be at least 1.".format(name))
    return value


def recover_stale_report_operations(conn: connection) -> tuple[int, int]:
    """Fail expired generation claims and hold uncertain email claims."""
    generation_timeout = timedelta(
        seconds=_positive_seconds(
            "WAS_REPORT_RUN_STALE_SECONDS",
            DEFAULT_REPORT_RUN_STALE_SECONDS,
        )
    )
    email_timeout = timedelta(
        seconds=_positive_seconds(
            "WAS_EMAIL_CLAIM_STALE_SECONDS",
            DEFAULT_EMAIL_CLAIM_STALE_SECONDS,
        )
    )
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                WITH stale_runs AS (
                    UPDATE was_report_runs
                    SET status = %s,
                        generation_token = NULL,
                        completed_at = NOW(),
                        error_message = %s,
                        updated_at = NOW()
                    WHERE status = %s
                      AND updated_at < NOW() - %s
                    RETURNING id, source_tracker_id, delivery_purpose
                )
                SELECT COUNT(*), ARRAY_AGG(source_tracker_id) FILTER (
                    WHERE delivery_purpose = 'customer' AND source_tracker_id IS NOT NULL
                ) FROM stale_runs
                """,
                (
                    FAILED,
                    "Report generation claim expired before completion.",
                    RUNNING,
                    generation_timeout,
                ),
            )
            generation_count, generation_tracker_ids = cursor.fetchone()
            cursor.execute(
                """
                UPDATE was_report_runs
                SET email_status = %s,
                    email_error = %s,
                    email_claim_token = NULL,
                    email_claimed_at = NULL,
                    updated_at = NOW()
                WHERE email_status = %s
                  AND email_claimed_at IS NOT NULL
                  AND email_claimed_at < NOW() - %s
                RETURNING id, source_tracker_id, delivery_purpose
                """,
                (
                    EMAIL_HELD,
                    "Email delivery claim expired; verify SES delivery before retrying.",
                    EMAIL_SENDING,
                    email_timeout,
                ),
            )
            email_rows = cursor.fetchall()
            email_count = len(email_rows)
            for tracker_id in sorted(set(generation_tracker_ids or [])):
                record_tracker_digest_failure(
                    tracker_id,
                    conn,
                    "Report generation lease expired before completion.",
                )
            email_tracker_ids = {
                row[1]
                for row in email_rows
                if row[1] is not None and row[2] == "customer"
            }
            for tracker_id in sorted(email_tracker_ids):
                record_tracker_digest_failure(
                    tracker_id,
                    conn,
                    "Email delivery lease expired; verify SES delivery before retrying.",
                )
            conn.commit()
    except Exception:
        conn.rollback()
        raise

    if generation_count or email_count:
        LOGGER.warning(
            "Recovered stale WAS operations: generation=%s email=%s.",
            generation_count,
            email_count,
        )
    return generation_count, email_count


def recover_stale_report_operations_in_db() -> tuple[int, int]:
    """Recover stale report operations using a managed connection."""
    # First-Party Libraries
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        return recover_stale_report_operations(conn)
    finally:
        close(conn)


def list_interrupted_report_runs(
    batch_id: str,
    tracker_ids: list[int],
    stale_before: datetime,
    conn: connection,
) -> list[InterruptedReportRun]:
    """Return only stale active customer runs from one unfinished workload.

    The caller must retain the production coordinator advisory lock while using
    this result.  Any active operation outside the saved workload, any recent
    heartbeat, or any email claim blocks the entire recovery preview.
    """
    if not batch_id or not tracker_ids:
        raise ValueError("Batch ID and saved tracker IDs are required.")
    if stale_before.utcoffset() is None:
        raise ValueError("The stale-operation boundary must include a timezone.")
    unique_tracker_ids = sorted(set(tracker_ids))
    if len(unique_tracker_ids) != len(tracker_ids) or unique_tracker_ids[0] < 1:
        raise ValueError("Saved tracker IDs must be unique positive integers.")

    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT run_mode, started_at, finished_at, outcome, "
            "final_summary_status "
            "FROM was_batch_runs WHERE batch_id=%s",
            (batch_id,),
        )
        batch = cursor.fetchone()
        if batch is None:
            raise LookupError("Interrupted batch {} was not found.".format(batch_id))
        if batch[0] != "production":
            raise ValueError("Interrupted recovery supports production batches only.")
        if batch[2] is not None or batch[3] is not None:
            raise ValueError("The selected batch is already finalized.")
        if batch[4] != "pending":
            raise ValueError("The selected batch final summary is already claimed.")

        cursor.execute(
            """
            SELECT source_tracker_id, status, email_status
            FROM was_report_runs
            WHERE status = 'running' OR email_status = 'sending'
            """
        )
        active_rows = cursor.fetchall()
        if any(row[2] == "sending" for row in active_rows):
            raise ValueError(
                "An email delivery is active or uncertain and must be reconciled first."
            )
        if any(row[1] != "running" or row[2] != "pending" for row in active_rows):
            raise ValueError("Unsupported active report state blocks batch recovery.")
        active_tracker_ids = {row[0] for row in active_rows}
        if None in active_tracker_ids or not active_tracker_ids.issubset(
            set(unique_tracker_ids)
        ):
            raise ValueError(
                "Active report operations exist outside the saved workload."
            )

        cursor.execute(
            """
            SELECT
                runs.id,
                runs.stakeholder_tag,
                runs.source_tracker_id,
                runs.email_status,
                runs.updated_at,
                runs.qualys_detail_report_id,
                runs.qualys_detail_report_status,
                runs.qualys_xml_report_id,
                runs.qualys_xml_report_status,
                CASE
                    WHEN exact_stakeholder.tag IS NOT NULL
                        THEN COALESCE(
                            tracker.tag_id,
                            exact_stakeholder.qualys_tag_id
                        )
                    ELSE tracker.tag_id
                END,
                stakeholders.customer_name,
                tracker.template,
                tracker.tag
            FROM was_report_runs AS runs
            JOIN was_daily_report_tracker AS tracker
              ON tracker.id = runs.source_tracker_id
            JOIN was_stakeholders AS stakeholders
              ON stakeholders.tag = runs.stakeholder_tag
            LEFT JOIN was_stakeholders AS exact_stakeholder
              ON exact_stakeholder.tag = tracker.tag
            WHERE runs.source_tracker_id = ANY(%s)
              AND runs.started_at >= %s
              AND runs.status = 'running'
              AND runs.email_status = 'pending'
              AND runs.delivery_purpose = 'customer'
              AND runs.emailed_at IS NULL
            ORDER BY runs.id
            """,
            (unique_tracker_ids, batch[1]),
        )
        rows = cursor.fetchall()

    if not rows:
        raise ValueError("No interrupted report runs matched the saved workload.")
    selected_tracker_ids = {row[2] for row in rows}
    if selected_tracker_ids != active_tracker_ids or len(rows) != len(active_rows):
        raise ValueError(
            "One or more active report operations could not be matched safely."
        )
    if any(row[4] >= stale_before for row in rows):
        raise ValueError(
            "One or more report runs still have a recent generation heartbeat."
        )
    return [
        InterruptedReportRun(
            id=int(row[0]),
            stakeholder_tag=str(row[1]),
            source_tracker_id=int(row[2]),
            email_status=str(row[3]),
            updated_at=row[4],
            detail_report_id=row[5],
            detail_report_status=row[6],
            xml_report_id=row[7],
            xml_report_status=row[8],
            tag_id=row[9],
            organization_name=row[10],
            template=row[11],
            report_target_tag=row[12],
        )
        for row in rows
    ]


def claim_interrupted_report_run(
    interrupted_run: InterruptedReportRun,
    conn: connection,
) -> ReportRun | None:
    """Atomically replace one stale generation lease without losing report IDs."""
    generation_token = str(uuid4())
    try:
        target_tag = (
            interrupted_run.report_target_tag or interrupted_run.stakeholder_tag
        )
        for lock_tag in sorted({interrupted_run.stakeholder_tag, target_tag}):
            lock_tracker_tag(conn, lock_tag)
        with conn.cursor() as cursor:
            cursor.execute(
                """
                UPDATE was_report_runs
                SET generation_token = %s,
                    updated_at = NOW()
                WHERE id = %s
                  AND stakeholder_tag = %s
                  AND source_tracker_id = %s
                  AND status = 'running'
                  AND email_status = 'pending'
                  AND delivery_purpose = 'customer'
                  AND emailed_at IS NULL
                  AND updated_at = %s
                  AND qualys_detail_report_id IS NOT DISTINCT FROM %s
                  AND qualys_xml_report_id IS NOT DISTINCT FROM %s
                RETURNING id, stakeholder_tag, status
                """,
                (
                    generation_token,
                    interrupted_run.id,
                    interrupted_run.stakeholder_tag,
                    interrupted_run.source_tracker_id,
                    interrupted_run.updated_at,
                    interrupted_run.detail_report_id,
                    interrupted_run.xml_report_id,
                ),
            )
            row = cursor.fetchone()
        if row is None:
            conn.rollback()
            return None
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return ReportRun(
        id=int(row[0]),
        stakeholder_tag=str(row[1]),
        status=str(row[2]),
        generation_token=generation_token,
    )


def touch_report_run(
    report_run_id: int,
    conn: connection,
    *,
    generation_token: str,
) -> bool:
    """Refresh an active report-generation lease."""
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                UPDATE was_report_runs
                SET updated_at = NOW()
                WHERE id = %s
                  AND status = %s
          AND generation_token = %s
                RETURNING id
                """,
                (report_run_id, RUNNING, generation_token),
            )
            refreshed = cursor.fetchone() is not None
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return refreshed


def touch_report_run_by_id(
    report_run_id: int,
    *,
    generation_token: str,
) -> bool:
    """Refresh a report-generation lease using a managed connection."""
    # First-Party Libraries
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        return touch_report_run(
            report_run_id=report_run_id,
            conn=conn,
            generation_token=generation_token,
        )
    finally:
        close(conn)


def touch_report_email_claim(
    report_run_id: int,
    conn: connection,
    *,
    email_claim_token: str,
) -> bool:
    """Refresh an active report-email delivery lease."""
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                UPDATE was_report_runs
                SET email_claimed_at = NOW(),
                    updated_at = NOW()
                WHERE id = %s
                  AND email_status = %s
                  AND email_claim_token = %s
                RETURNING id
                """,
                (report_run_id, EMAIL_SENDING, email_claim_token),
            )
            refreshed = cursor.fetchone() is not None
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return refreshed


def touch_report_email_claim_by_id(
    report_run_id: int,
    *,
    email_claim_token: str,
) -> bool:
    """Refresh a report-email lease using a managed connection."""
    # First-Party Libraries
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        return touch_report_email_claim(
            report_run_id=report_run_id,
            conn=conn,
            email_claim_token=email_claim_token,
        )
    finally:
        close(conn)


def create_report_run(
    stakeholder_tag: str,
    scheduled_epoch: int | None,
    conn: connection,
    source_tracker_id: int | None = None,
    email_status: str = EMAIL_PENDING,
    delivery_purpose: str = "customer",
    report_target_tag: str | None = None,
) -> ReportRun | None:
    """Claim one target generation slot and return its running report record."""
    if delivery_purpose not in {"customer", "analyst"}:
        raise ValueError("Delivery purpose must be customer or analyst.")
    generation_token = str(uuid4())
    target_tag = report_target_tag or stakeholder_tag
    try:
        for lock_tag in sorted({stakeholder_tag, target_tag}):
            lock_tracker_tag(conn, lock_tag)
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO was_report_runs (
                    stakeholder_tag,
                    status,
                    scheduled_epoch,
                    source_tracker_id,
                    email_status,
                    generation_token,
                    delivery_purpose
                )
                SELECT %s, %s, %s, %s, %s, %s, %s
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM was_report_runs AS active_run
                    WHERE active_run.status = %s
                      AND (
                            (
                                %s IS NULL
                            AND active_run.stakeholder_tag = %s
                            )
                         OR (
                                %s IS NOT NULL
                            AND (
                                  (
                                      active_run.source_tracker_id IS NULL
                                  AND active_run.stakeholder_tag = %s
                                  )
                               OR EXISTS (
                                    SELECT 1
                                    FROM was_daily_report_tracker AS active_tracker
                                    WHERE active_tracker.id
                                        = active_run.source_tracker_id
                                      AND active_tracker.tag = %s
                               )
                            )
                         )
                      )
                )
                ON CONFLICT DO NOTHING
                RETURNING id, stakeholder_tag, status
                """,
                (
                    stakeholder_tag,
                    RUNNING,
                    scheduled_epoch,
                    source_tracker_id,
                    email_status,
                    generation_token,
                    delivery_purpose,
                    RUNNING,
                    source_tracker_id,
                    stakeholder_tag,
                    source_tracker_id,
                    stakeholder_tag,
                    target_tag,
                ),
            )
            row = cursor.fetchone()
            conn.commit()
    except Exception:
        conn.rollback()
        raise

    if row is None:
        return None
    return ReportRun(
        id=row[0],
        stakeholder_tag=row[1],
        status=row[2],
        generation_token=generation_token,
    )


def complete_report_run(
    report_run_id: int,
    conn: connection,
    output_path: str | None = None,
    artifact_type: str | None = None,
    *,
    generation_token: str,
) -> None:
    """Mark a report execution record as completed."""
    update_report_run_status(
        report_run_id=report_run_id,
        status=COMPLETED,
        error_message=None,
        output_path=output_path,
        artifact_type=artifact_type,
        conn=conn,
        generation_token=generation_token,
    )


def fail_report_run(
    report_run_id: int,
    error_message: str,
    conn: connection,
    *,
    generation_token: str,
) -> None:
    """Mark a report execution record as failed."""
    update_report_run_status(
        report_run_id=report_run_id,
        status=FAILED,
        error_message=error_message,
        output_path=None,
        artifact_type=None,
        conn=conn,
        generation_token=generation_token,
    )


def update_report_run_status(
    report_run_id: int,
    status: str,
    error_message: str | None,
    output_path: str | None,
    artifact_type: str | None,
    conn: connection,
    *,
    generation_token: str,
) -> None:
    """Update report execution status and completion metadata."""
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                WITH changed_run AS (
                    UPDATE was_report_runs
                    SET status = %s,
                        completed_at = NOW(),
                        error_message = %s,
                        output_path = COALESCE(%s, output_path),
                        artifact_type = COALESCE(%s, artifact_type),
                        updated_at = NOW()
                    WHERE id = %s
                      AND status = %s
                      AND generation_token = %s
                    RETURNING id, source_tracker_id, status, error_message,
                              delivery_purpose
                )
                SELECT id, source_tracker_id, delivery_purpose FROM changed_run
                """,
                (
                    status,
                    error_message,
                    output_path,
                    artifact_type,
                    report_run_id,
                    RUNNING,
                    generation_token,
                ),
            )
            updated_row = cursor.fetchone()
            if updated_row is None:
                raise ActiveReportOperationError(
                    "Report run {} no longer owns its generation lease.".format(
                        report_run_id
                    )
                )
            if (
                status == FAILED
                and updated_row[1] is not None
                and updated_row[2] == "customer"
            ):
                record_tracker_digest_failure(
                    updated_row[1],
                    conn,
                    "Report generation failed: {}".format(error_message),
                )
            conn.commit()
    except Exception:
        conn.rollback()
        raise


def create_report_run_for_tag(
    stakeholder_tag: str,
    scheduled_epoch: int | None,
) -> ReportRun | None:
    """Create a report execution record using a managed database connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        return create_report_run(
            stakeholder_tag=stakeholder_tag,
            scheduled_epoch=scheduled_epoch,
            conn=conn,
            source_tracker_id=None,
        )
    finally:
        close(conn)


def create_on_demand_report_run(
    stakeholder_tag: str,
    source_tracker_id: int | None = None,
) -> ReportRun:
    """Claim an explicit request without inventing a scan or schedule record."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        recover_stale_report_operations(conn)
        lock_tracker_tag(conn, stakeholder_tag)
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT retired FROM was_stakeholders
                WHERE tag = %s FOR UPDATE
                """,
                (stakeholder_tag,),
            )
            stakeholder = cursor.fetchone()
            if stakeholder is None or stakeholder[0] is True:
                raise ValueError("An active WAS stakeholder is required.")
            cursor.execute(
                """
                SELECT id FROM was_report_runs
                WHERE stakeholder_tag = %s
                  AND (
                        status = 'running'
                     OR (scheduled_epoch IS NULL AND email_status = 'sending')
                  )
                LIMIT 1
                """,
                (stakeholder_tag,),
            )
            active_run = cursor.fetchone()
            if active_run is not None:
                raise ActiveReportOperationError(
                    "Report run {} is already active for stakeholder {}.".format(
                        active_run[0], stakeholder_tag
                    )
                )
            if source_tracker_id is not None:
                cursor.execute(
                    """
                    SELECT tag, report_sent_date FROM was_daily_report_tracker
                    WHERE id = %s FOR UPDATE
                    """,
                    (source_tracker_id,),
                )
                tracker = cursor.fetchone()
                if (
                    tracker is None
                    or tracker[0] != stakeholder_tag
                    or tracker[1] is not None
                ):
                    raise ValueError("Tracker row must match the tag and be unsent.")
        report_run = create_report_run(
            stakeholder_tag,
            None,
            conn,
            source_tracker_id=source_tracker_id,
            email_status=EMAIL_HELD,
            delivery_purpose="analyst",
        )
        if report_run is None:
            raise RuntimeError(
                "Tracker row already has a report run; "
                "inspect that run before retrying."
            )
        return report_run
    except Exception:
        conn.rollback()
        raise
    finally:
        close(conn)


def create_report_run_for_tracker(
    stakeholder_tag: str,
    source_tracker_id: int,
    enforce_automated_eligibility: bool = False,
    days_back: int | None = None,
    report_target_tag: str | None = None,
) -> ReportRun | None:
    """Claim a tracker row, optionally rechecking automated eligibility under lock.

    Automated claims serialize with same-tag tracker refreshes and imports.
    """
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    target_tag = report_target_tag or stakeholder_tag
    try:
        if enforce_automated_eligibility:
            conn.set_session(isolation_level="READ COMMITTED", autocommit=False)
            if not _lock_eligible_automated_tracker(
                conn,
                stakeholder_tag,
                target_tag,
                source_tracker_id,
                days_back,
            ):
                conn.rollback()
                return None
        else:
            for lock_tag in sorted({stakeholder_tag, target_tag}):
                lock_tracker_tag(conn, lock_tag)
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT tag FROM was_daily_report_tracker "
                    "WHERE id = %s FOR UPDATE",
                    (source_tracker_id,),
                )
                tracker_row = cursor.fetchone()
            if tracker_row is None or tracker_row[0] != target_tag:
                conn.rollback()
                return None
        return create_report_run(
            stakeholder_tag=stakeholder_tag,
            scheduled_epoch=None,
            source_tracker_id=source_tracker_id,
            conn=conn,
            report_target_tag=target_tag,
        )
    except Exception:
        conn.rollback()
        raise
    finally:
        close(conn)


def _lock_eligible_automated_tracker(
    conn: connection,
    stakeholder_tag: str,
    report_target_tag: str,
    source_tracker_id: int,
    days_back: int | None,
) -> bool:
    """Hold execution and row locks while checking the current candidate query."""
    # First-Party Libraries
    # Third-Party Libraries
    from was_reports.data.daily_report_tracker import (
        list_ready_report_candidates,
        lock_tracker_tag,
    )

    for lock_tag in sorted({stakeholder_tag, report_target_tag}):
        lock_tracker_tag(conn, lock_tag)
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT tag, schedule_id, scan_start_date FROM was_daily_report_tracker "
            "WHERE id = %s FOR UPDATE",
            (source_tracker_id,),
        )
        locked_row = cursor.fetchone()
        if (
            locked_row is None
            or locked_row[0] != report_target_tag
            or locked_row[1] is None
            or locked_row[2] is None
        ):
            return False
    candidates = list_ready_report_candidates(
        conn,
        stakeholder_tag=report_target_tag,
        days_back=days_back,
    )
    return any(
        candidate.id == source_tracker_id
        and (candidate.governing_stakeholder_tag or candidate.tag) == stakeholder_tag
        for candidate in candidates
    )


def retry_failed_report_run_for_tracker(
    source_tracker_id: int,
    conn: connection,
    safe_only: bool = False,
    governing_stakeholder_tag: str | None = None,
) -> ReportRun | None:
    """Atomically reclaim one failed run within its target generation slot."""
    generation_token = str(uuid4())
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT runs.stakeholder_tag, tracker.tag
                FROM was_report_runs AS runs
                JOIN was_daily_report_tracker AS tracker
                  ON tracker.id = runs.source_tracker_id
                WHERE runs.source_tracker_id = %s
                  AND runs.status = %s
                  AND runs.delivery_purpose = 'customer'
                  AND (
                      NOT %s OR (
                          runs.emailed_at IS NULL
                          AND COALESCE(runs.email_status, 'pending')
                              IN ('pending', 'failed')
                          AND POSITION('QualysReportCreationUncertainError'
                              IN COALESCE(runs.error_message, '')) = 0
                          AND POSITION('creation outcome is uncertain'
                              IN COALESCE(runs.error_message, '')) = 0
                      )
                  )
                """,
                (source_tracker_id, FAILED, safe_only),
            )
            retry_identity = cursor.fetchone()
            if retry_identity is None:
                conn.rollback()
                return None
            governing_tag = str(retry_identity[0])
            target_tag = str(retry_identity[1])
            for lock_tag in sorted(
                {
                    governing_tag,
                    target_tag,
                    governing_stakeholder_tag or governing_tag,
                }
            ):
                lock_tracker_tag(conn, lock_tag)
            if governing_stakeholder_tag is not None:
                # First-Party Libraries
                # Third-Party Libraries
                from was_reports.data.stakeholders import (
                    get_governing_stakeholder_details,
                )

                current_stakeholder = get_governing_stakeholder_details(
                    target_tag,
                    conn,
                )
                if (
                    current_stakeholder is None
                    or current_stakeholder.tag != governing_stakeholder_tag
                ):
                    conn.rollback()
                    return None
            retry_governing_tag = governing_stakeholder_tag or governing_tag
            cursor.execute(
                """
                UPDATE was_report_runs AS claimed_run
                SET status = %s,
                    stakeholder_tag = %s,
                    generation_token = %s,
                    email_claim_token = NULL,
                    output_path = NULL,
                    artifact_type = NULL,
                    completed_at = NULL,
                    error_message = NULL,
                    email_error = NULL,
                    email_status = %s,
                    email_claimed_at = NULL,
                    updated_at = NOW()
                WHERE source_tracker_id = %s
                  AND status = %s
                  AND delivery_purpose = 'customer'
                  AND (qualys_detail_report_id IS NOT NULL OR
                       qualys_detail_report_status IS DISTINCT FROM 'REPLACEMENT_REQUESTED')
                  AND (qualys_xml_report_id IS NOT NULL OR
                       qualys_xml_report_status IS DISTINCT FROM 'REPLACEMENT_REQUESTED')
                  AND NOT EXISTS (
                      SELECT 1
                      FROM was_report_runs AS active_run
                      WHERE active_run.status = %s
                        AND (
                              (
                                  active_run.source_tracker_id IS NULL
                              AND active_run.stakeholder_tag = %s
                              )
                           OR EXISTS (
                                SELECT 1
                                FROM was_daily_report_tracker AS active_tracker
                                WHERE active_tracker.id
                                    = active_run.source_tracker_id
                                  AND active_tracker.tag = %s
                           )
                        )
                  )
                  AND (
                      NOT %s OR (
                          emailed_at IS NULL
                          AND COALESCE(email_status, 'pending') IN ('pending', 'failed')
                          AND POSITION('QualysReportCreationUncertainError'
                              IN COALESCE(error_message, '')) = 0
                          AND POSITION('creation outcome is uncertain'
                              IN COALESCE(error_message, '')) = 0
                      )
                  )
                RETURNING id, stakeholder_tag, status
                """,
                (
                    RUNNING,
                    retry_governing_tag,
                    generation_token,
                    EMAIL_PENDING,
                    source_tracker_id,
                    FAILED,
                    RUNNING,
                    retry_governing_tag,
                    target_tag,
                    safe_only,
                ),
            )
            row = cursor.fetchone()
            conn.commit()
    except Exception:
        conn.rollback()
        raise

    if row is None:
        return None
    return ReportRun(
        id=row[0],
        stakeholder_tag=row[1],
        status=row[2],
        generation_token=generation_token,
    )


def retry_failed_report_run_for_tracker_by_id(
    source_tracker_id: int,
    safe_only: bool = False,
    governing_stakeholder_tag: str | None = None,
) -> ReportRun | None:
    """Reclaim one failed tracker report run using a managed connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        return retry_failed_report_run_for_tracker(
            source_tracker_id=source_tracker_id,
            conn=conn,
            safe_only=safe_only,
            governing_stakeholder_tag=governing_stakeholder_tag,
        )
    finally:
        close(conn)


def complete_report_run_by_id(
    report_run_id: int,
    output_path: str | None = None,
    artifact_type: str | None = None,
    *,
    generation_token: str,
) -> None:
    """Complete a report execution record using a managed database connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        complete_report_run(
            report_run_id=report_run_id,
            output_path=output_path,
            artifact_type=artifact_type,
            conn=conn,
            generation_token=generation_token,
        )
    finally:
        close(conn)


def fail_report_run_by_id(
    report_run_id: int,
    error_message: str,
    *,
    generation_token: str,
) -> None:
    """Fail a report execution record using a managed database connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        fail_report_run(
            report_run_id=report_run_id,
            error_message=error_message,
            conn=conn,
            generation_token=generation_token,
        )
    finally:
        close(conn)


def list_report_run_errors(
    conn: connection,
    days_back: int = 7,
    stakeholder_tag: str | None = None,
    limit: int = 100,
) -> list[ReportRunError]:
    """Return recent persisted report generation and delivery errors."""
    if days_back < 0:
        raise ValueError("Days back must be zero or greater.")
    if limit < 1:
        raise ValueError("Limit must be greater than zero.")
    normalized_tag = None
    if stakeholder_tag is not None:
        normalized_tag = stakeholder_tag.strip()
        if not normalized_tag:
            raise ValueError("Stakeholder tag must not be empty.")

    query = """
        SELECT
            runs.id,
            COALESCE(tracker.tag, runs.stakeholder_tag, standalone.tag),
            runs.status,
            runs.email_status,
            runs.started_at,
            runs.completed_at,
            runs.error_message,
            runs.email_error
        FROM was_report_runs AS runs
        LEFT JOIN was_daily_report_tracker AS tracker
          ON tracker.id = runs.source_tracker_id
        LEFT JOIN was_standalone_report_targets AS standalone
          ON standalone.id = runs.standalone_target_id
        WHERE runs.created_at >= NOW() - (%s * INTERVAL '1 day')
          AND (
                NULLIF(BTRIM(runs.error_message), '') IS NOT NULL
             OR NULLIF(BTRIM(runs.email_error), '') IS NOT NULL
          )
    """
    parameters: list[object] = [days_back]
    if normalized_tag is not None:
        query += " AND COALESCE(tracker.tag, runs.stakeholder_tag, standalone.tag) = %s"
        parameters.append(normalized_tag)
    query += " ORDER BY runs.created_at DESC, runs.id DESC LIMIT %s"
    parameters.append(limit)

    with conn.cursor() as cursor:
        cursor.execute(query, tuple(parameters))
        rows = cursor.fetchall()

    return [
        ReportRunError(
            id=row[0],
            stakeholder_tag=row[1],
            status=row[2],
            email_status=row[3],
            started_at=row[4],
            completed_at=row[5],
            error_message=row[6],
            email_error=row[7],
        )
        for row in rows
    ]


def list_report_run_errors_from_db(
    days_back: int = 7,
    stakeholder_tag: str | None = None,
    limit: int = 100,
) -> list[ReportRunError]:
    """Return recent report errors using a managed connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        return list_report_run_errors(
            conn=conn,
            days_back=days_back,
            stakeholder_tag=stakeholder_tag,
            limit=limit,
        )
    finally:
        close(conn)


def get_report_run_email(report_run_id: int, conn: connection) -> ReportRunEmail:
    """Return completed report run details needed for email delivery."""
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                runs.id,
                COALESCE(tracker.tag, runs.stakeholder_tag, standalone.tag),
                runs.output_path,
                COALESCE(stakeholders.report_password, standalone.report_password),
                COALESCE(stakeholders.distro_email, standalone.delivery_email),
                stakeholders.tech_poc_email,
                stakeholders.was_report_poc,
                runs.source_tracker_id,
                runs.artifact_type,
                COALESCE(replay.template_override, tracker.template),
                CASE WHEN assignees.active IS TRUE THEN assignees.name ELSE NULL END,
                tracker.recent_nws,
                tracker.nws,
                tracker.remove_nws,
                tracker.qualys_error,
                EXTRACT(EPOCH FROM tracker.scan_started_at)::bigint,
                stakeholders.next_scheduled,
                runs.email_claim_token,
                runs.delivery_purpose
            FROM was_report_runs AS runs
            LEFT JOIN was_standalone_report_targets AS standalone
              ON standalone.id = runs.standalone_target_id
            LEFT JOIN was_stakeholders AS stakeholders
              ON stakeholders.tag = runs.stakeholder_tag
            LEFT JOIN was_test_replay_items AS replay
              ON replay.report_run_id = runs.id
            LEFT JOIN was_daily_report_tracker AS tracker
              ON tracker.id = COALESCE(runs.source_tracker_id, replay.tracker_id)
            LEFT JOIN was_assignees AS assignees
              ON assignees.id = tracker.assignee_id
            WHERE runs.id = %s
              AND runs.status = %s
              AND (
                    runs.output_path IS NOT NULL
                 OR runs.artifact_type = 'notification'
              )
              AND runs.emailed_at IS NULL
            """,
            (report_run_id, COMPLETED),
        )
        row = cursor.fetchone()

    if row is None:
        raise KeyError(
            "Completed report run {} with a deliverable was not found.".format(
                report_run_id
            )
        )

    return ReportRunEmail(
        id=row[0],
        stakeholder_tag=row[1],
        output_path=row[2],
        report_password=row[3],
        distro_email=row[4],
        tech_poc_email=row[5],
        was_report_poc=row[6],
        source_tracker_id=row[7],
        artifact_type=row[8],
        template=row[9],
        assignee_name=row[10],
        recent_nws=row[11],
        nws_summary=row[12],
        remove_nws=row[13],
        qualys_error=row[14],
        last_scanned=row[15],
        next_scheduled=row[16],
        email_claim_token=row[17],
        delivery_purpose=row[18],
    )


def list_report_runs_ready_for_email(
    conn: connection,
    limit: int | None = None,
    include_previous_failures: bool = False,
    stakeholder_tag: str | None = None,
    days_back: int | None = None,
) -> list[ReportRunEmail]:
    """Return completed report runs that have not been emailed."""
    query = """
        SELECT
            runs.id,
            COALESCE(tracker.tag, runs.stakeholder_tag),
            runs.output_path,
            stakeholders.report_password,
            stakeholders.distro_email,
            stakeholders.tech_poc_email,
            stakeholders.was_report_poc,
            runs.source_tracker_id,
            runs.artifact_type,
            tracker.template,
            CASE WHEN assignees.active IS TRUE THEN assignees.name ELSE NULL END,
            tracker.recent_nws,
            tracker.nws,
            tracker.remove_nws,
            tracker.qualys_error,
            EXTRACT(EPOCH FROM tracker.scan_started_at)::bigint,
            stakeholders.next_scheduled,
                runs.email_claim_token,
                runs.delivery_purpose
        FROM was_report_runs AS runs
        JOIN was_stakeholders AS stakeholders
          ON stakeholders.tag = runs.stakeholder_tag
        LEFT JOIN was_daily_report_tracker AS tracker
          ON tracker.id = runs.source_tracker_id
        LEFT JOIN was_assignees AS assignees
          ON assignees.id = tracker.assignee_id
        WHERE runs.status = %s
          AND (
                runs.output_path IS NOT NULL
             OR runs.artifact_type = 'notification'
          )
          AND runs.emailed_at IS NULL
          AND COALESCE(runs.email_status, %s) = ANY(%s)
          AND runs.delivery_purpose = 'customer'
    """
    allowed_email_statuses = [EMAIL_PENDING]
    if include_previous_failures:
        allowed_email_statuses.append(EMAIL_FAILED)
    parameters: list[object] = [
        COMPLETED,
        EMAIL_PENDING,
        allowed_email_statuses,
    ]

    if stakeholder_tag is not None:
        query += " AND COALESCE(tracker.tag, runs.stakeholder_tag) = %s"
        parameters.append(stakeholder_tag)

    if days_back is not None:
        query += " AND tracker.data_pull_date >= CURRENT_DATE - (%s - 1)"
        parameters.append(days_back)

    query += " ORDER BY runs.completed_at ASC NULLS LAST, runs.id ASC"

    if limit is not None:
        query += " LIMIT %s"
        parameters.append(limit)

    with conn.cursor() as cursor:
        cursor.execute(query, tuple(parameters))
        rows = cursor.fetchall()

    report_runs = []
    for row in rows:
        report_runs.append(
            ReportRunEmail(
                id=row[0],
                stakeholder_tag=row[1],
                output_path=row[2],
                report_password=row[3],
                distro_email=row[4],
                tech_poc_email=row[5],
                was_report_poc=row[6],
                source_tracker_id=row[7],
                artifact_type=row[8],
                template=row[9],
                assignee_name=row[10],
                recent_nws=row[11],
                nws_summary=row[12],
                remove_nws=row[13],
                qualys_error=row[14],
                last_scanned=row[15],
                next_scheduled=row[16],
                email_claim_token=row[17],
                delivery_purpose=row[18],
            )
        )

    return report_runs


def claim_report_run_email(
    report_run_id: int,
    conn: connection,
    include_previous_failure: bool = False,
    allow_held: bool = False,
    held_reconciliation_token: str | None = None,
    held_reconciliation_scope: str | None = None,
    delivery_purpose: str = "customer",
) -> ReportRunEmail | None:
    """Atomically claim one completed report run for email delivery."""
    if delivery_purpose not in {"customer", "analyst", "standalone"}:
        raise ValueError("Unknown delivery purpose.")
    if (held_reconciliation_token is None) != (held_reconciliation_scope is None):
        raise ValueError(
            "Held reconciliation token and recipient scope are both required."
        )
    if held_reconciliation_token is not None:
        if delivery_purpose != "customer" or allow_held or include_previous_failure:
            raise ValueError(
                "Held reconciliation authority is limited to one customer retry."
            )
        held_reconciliation_scope = _validated_email_reconciliation_scope(
            held_reconciliation_scope
        )
    email_claim_token = str(uuid4())
    allowed_email_statuses = [EMAIL_PENDING]
    if allow_held:
        allowed_email_statuses.append(EMAIL_HELD)
    if include_previous_failure:
        allowed_email_statuses.append(EMAIL_FAILED)
    if held_reconciliation_token is not None:
        authorization_note = _email_retry_authorization_note(
            held_reconciliation_token,
            cast(str, held_reconciliation_scope),
        )
        query = """
        WITH eligible_run AS (
            SELECT runs.id
            FROM was_report_runs AS runs
            JOIN was_daily_report_tracker AS tracker
              ON tracker.id = runs.source_tracker_id
            WHERE runs.id = %s
              AND runs.status = %s
              AND runs.delivery_purpose = 'customer'
              AND (
                    runs.output_path IS NOT NULL
                 OR runs.artifact_type = 'notification'
              )
              AND runs.emailed_at IS NULL
              AND runs.email_message_id IS NULL
              AND runs.email_status = %s
              AND runs.email_claimed_at IS NULL
              AND runs.email_claim_token = %s
              AND position(%s in COALESCE(runs.email_error, '')) > 0
              AND tracker.report_sent_date IS NULL
            FOR UPDATE OF runs, tracker
        ),
        claimed AS (
            UPDATE was_report_runs AS runs
            SET email_status = %s,
                email_claim_token = %s,
                email_claimed_at = NOW(),
                updated_at = NOW()
            FROM eligible_run
            WHERE runs.id = eligible_run.id
            RETURNING runs.id, runs.stakeholder_tag, runs.output_path,
                      runs.source_tracker_id, runs.artifact_type,
                      runs.email_claim_token, runs.delivery_purpose,
                      runs.standalone_target_id
        )
        """
        parameters: list[object] = [
            report_run_id,
            COMPLETED,
            EMAIL_HELD,
            held_reconciliation_token,
            authorization_note,
            EMAIL_SENDING,
            email_claim_token,
        ]
    else:
        query = """
        WITH claimed AS (
            UPDATE was_report_runs
            SET email_status = %s,
                email_claim_token = %s,
                email_claimed_at = NOW(),
                email_error = NULL,
                updated_at = NOW()
            WHERE id = %s
              AND status = %s
              AND (
                    output_path IS NOT NULL
                 OR artifact_type = 'notification'
              )
              AND emailed_at IS NULL
              AND COALESCE(email_status, %s) = ANY(%s)
              AND (
                    COALESCE(email_status, %s) <> %s
                 OR (
                        %s
                    AND delivery_purpose = 'analyst'
                    AND NULLIF(BTRIM(email_error), '') IS NULL
                 )
              )
              AND delivery_purpose = %s
            RETURNING id, stakeholder_tag, output_path, source_tracker_id,
                      artifact_type, email_claim_token, delivery_purpose, standalone_target_id
        )
        """
        parameters = [
            EMAIL_SENDING,
            email_claim_token,
            report_run_id,
            COMPLETED,
            EMAIL_PENDING,
            allowed_email_statuses,
            EMAIL_PENDING,
            EMAIL_HELD,
            allow_held,
            delivery_purpose,
        ]
    query += """
        SELECT
            claimed.id,
            COALESCE(tracker.tag, claimed.stakeholder_tag, standalone.tag),
            claimed.output_path,
            claimed.source_tracker_id,
            claimed.artifact_type,
            COALESCE(stakeholders.report_password, standalone.report_password),
            COALESCE(stakeholders.distro_email, standalone.delivery_email),
            stakeholders.tech_poc_email,
            stakeholders.was_report_poc,
            COALESCE(replay.template_override, tracker.template),
            CASE WHEN assignees.active IS TRUE THEN assignees.name ELSE NULL END,
            tracker.recent_nws,
            tracker.nws,
            tracker.remove_nws,
            tracker.qualys_error,
            EXTRACT(EPOCH FROM tracker.scan_started_at)::bigint,
            stakeholders.next_scheduled,
            claimed.email_claim_token,
            claimed.delivery_purpose
        FROM claimed
        LEFT JOIN was_standalone_report_targets AS standalone
          ON standalone.id = claimed.standalone_target_id
        LEFT JOIN was_stakeholders AS stakeholders
          ON stakeholders.tag = claimed.stakeholder_tag
        LEFT JOIN was_test_replay_items AS replay
          ON replay.report_run_id = claimed.id
        LEFT JOIN was_daily_report_tracker AS tracker
          ON tracker.id = COALESCE(claimed.source_tracker_id, replay.tracker_id)
        LEFT JOIN was_assignees AS assignees
          ON assignees.id = tracker.assignee_id
    """
    try:
        with conn.cursor() as cursor:
            cursor.execute(query, tuple(parameters))
            row = cursor.fetchone()
            conn.commit()
    except Exception:
        conn.rollback()
        raise

    if row is None:
        return None
    return ReportRunEmail(
        id=row[0],
        stakeholder_tag=row[1],
        output_path=row[2],
        source_tracker_id=row[3],
        artifact_type=row[4],
        report_password=row[5],
        distro_email=row[6],
        tech_poc_email=row[7],
        was_report_poc=row[8],
        template=row[9],
        assignee_name=row[10],
        recent_nws=row[11],
        nws_summary=row[12],
        remove_nws=row[13],
        qualys_error=row[14],
        last_scanned=row[15],
        next_scheduled=row[16],
        email_claim_token=row[17],
        delivery_purpose=row[18],
    )


def get_report_run_email_by_id(report_run_id: int) -> ReportRunEmail:
    """Return completed report run email details using a managed connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        return get_report_run_email(report_run_id=report_run_id, conn=conn)
    finally:
        close(conn)


def claim_report_run_email_by_id(
    report_run_id: int,
    include_previous_failure: bool = False,
    allow_held: bool = False,
    held_reconciliation_token: str | None = None,
    held_reconciliation_scope: str | None = None,
    delivery_purpose: str = "customer",
) -> ReportRunEmail | None:
    """Atomically claim one report email using a managed connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        return claim_report_run_email(
            report_run_id=report_run_id,
            conn=conn,
            include_previous_failure=include_previous_failure,
            allow_held=allow_held,
            held_reconciliation_token=held_reconciliation_token,
            held_reconciliation_scope=held_reconciliation_scope,
            delivery_purpose=delivery_purpose,
        )
    finally:
        close(conn)


def list_report_runs_ready_for_email_from_db(
    limit: int | None = None,
    include_previous_failures: bool = False,
    stakeholder_tag: str | None = None,
    days_back: int | None = None,
) -> list[ReportRunEmail]:
    """Return ready-to-email report runs using a managed connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        return list_report_runs_ready_for_email(
            conn=conn,
            limit=limit,
            include_previous_failures=include_previous_failures,
            stakeholder_tag=stakeholder_tag,
            days_back=days_back,
        )
    finally:
        close(conn)


def mark_report_run_emailed(
    report_run_id: int,
    message_id: str,
    conn: connection,
    *,
    email_claim_token: str,
) -> None:
    """Mark a report run as successfully emailed."""
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                WITH emailed_run AS (
                    UPDATE was_report_runs
                    SET emailed_at = NOW(),
                        email_message_id = %s,
                        email_error = CASE
                            WHEN position(
                                %s in COALESCE(email_error, '')
                            ) > 0 THEN email_error
                            ELSE NULL
                        END,
                        email_status = %s,
                        email_claimed_at = NULL,
                        updated_at = NOW()
                    WHERE id = %s
                      AND email_status = %s
                      AND email_claim_token = %s
                    RETURNING id, source_tracker_id, delivery_purpose
                ),
                updated_tracker AS (
                    UPDATE was_daily_report_tracker AS tracker
                    SET report_sent_date = CURRENT_DATE,
                        updated_at = NOW()
                    FROM emailed_run
                    WHERE tracker.id = emailed_run.source_tracker_id
                      AND emailed_run.delivery_purpose = 'customer'
                    RETURNING tracker.id
                ),
                updated_attempts AS (
                    UPDATE was_batch_report_attempts AS attempts
                    SET sent = TRUE,
                        error = NULL,
                        sent_recorded_at = NOW()
                    FROM emailed_run
                    WHERE attempts.report_run_id = emailed_run.id
                    RETURNING attempts.report_run_id
                )
                SELECT id FROM emailed_run
                """,
                (
                    message_id,
                    EMAIL_RECONCILIATION_PREFIX,
                    EMAIL_SENT,
                    report_run_id,
                    EMAIL_SENDING,
                    email_claim_token,
                ),
            )
            row = cursor.fetchone()
            if row is None:
                raise ActiveReportOperationError(
                    "WAS report email claim was not active."
                )
            conn.commit()
    except Exception:
        conn.rollback()
        raise


def mark_report_run_email_failed(
    report_run_id: int,
    error_message: str,
    conn: connection,
    hold_for_manual_retry: bool = False,
    *,
    email_claim_token: str,
) -> None:
    """Record a report email delivery failure."""
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                UPDATE was_report_runs
                SET email_error = CASE
                        WHEN position(%s in COALESCE(email_error, '')) > 0
                            THEN concat_ws(E'\\n', email_error, %s)
                        ELSE %s
                    END,
                    email_status = %s,
                    email_claimed_at = NULL,
                    updated_at = NOW()
                WHERE id = %s
                  AND email_status = %s
                  AND email_claim_token = %s
                RETURNING id, source_tracker_id, delivery_purpose
                """,
                (
                    EMAIL_RECONCILIATION_PREFIX,
                    error_message,
                    error_message,
                    EMAIL_HELD if hold_for_manual_retry else EMAIL_FAILED,
                    report_run_id,
                    EMAIL_SENDING,
                    email_claim_token,
                ),
            )
            row = cursor.fetchone()
            if row is None:
                raise ActiveReportOperationError(
                    "WAS report email claim was not active."
                )
            if row[1] is not None and row[2] == "customer":
                record_tracker_digest_failure(
                    row[1],
                    conn,
                    "Email delivery failed: {}".format(error_message),
                )
            conn.commit()
    except Exception:
        conn.rollback()
        raise


def _email_reconciliation_note(outcome: str, explanation: str) -> str:
    """Return one normalized operator reconciliation audit note."""
    normalized_explanation = " ".join(explanation.split())
    if not normalized_explanation:
        raise ValueError("Email reconciliation evidence is required.")
    if len(normalized_explanation) > MAX_EMAIL_RECONCILIATION_EVIDENCE_LENGTH:
        raise ValueError(
            "Email reconciliation evidence must be {} characters or fewer.".format(
                MAX_EMAIL_RECONCILIATION_EVIDENCE_LENGTH
            )
        )
    return "{} {}: {}".format(
        EMAIL_RECONCILIATION_PREFIX,
        outcome,
        normalized_explanation,
    )


def _validated_email_reconciliation_scope(scope: str | None) -> str:
    """Validate a recipient scope without retaining recipient addresses."""
    if scope is None or len(scope) > MAX_EMAIL_RECONCILIATION_SCOPE_LENGTH:
        raise ValueError("A valid email reconciliation recipient scope is required.")
    if scope == "stored-customer":
        return scope
    prefix = "test-sha256:"
    if not scope.startswith(prefix):
        raise ValueError("Unknown email reconciliation recipient scope.")
    digest = scope[len(prefix) :]
    if len(digest) != 64 or any(
        character not in "0123456789abcdef" for character in digest
    ):
        raise ValueError("Invalid test-recipient scope fingerprint.")
    return scope


def _email_retry_authorization_note(token: str, recipient_scope: str) -> str:
    """Return the exact one-time retry authorization audit marker."""
    return "{} token={}; scope={}".format(
        EMAIL_RETRY_AUTHORIZATION_PREFIX,
        token,
        recipient_scope,
    )


def inspect_held_report_email_reconciliation(
    report_run_id: int,
    conn: connection,
) -> HeldEmailReconciliationPreview:
    """Read the current guarded reconciliation state for one report run."""
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                runs.id,
                COALESCE(tracker.tag, runs.stakeholder_tag),
                runs.status,
                runs.email_status,
                runs.delivery_purpose,
                runs.emailed_at,
                runs.email_claimed_at,
                runs.source_tracker_id,
                tracker.id,
                tracker.report_sent_date,
                runs.email_message_id IS NOT NULL
            FROM was_report_runs AS runs
            LEFT JOIN was_daily_report_tracker AS tracker
              ON tracker.id = runs.source_tracker_id
            WHERE runs.id = %s
            """,
            (report_run_id,),
        )
        row = cursor.fetchone()
    if row is None:
        raise LookupError("WAS report run {} was not found.".format(report_run_id))

    ineligible_reason = None
    if row[4] != "customer":
        ineligible_reason = "Report run is not a customer delivery."
    elif row[2] != COMPLETED:
        ineligible_reason = "Report generation is not completed."
    elif row[3] != EMAIL_HELD:
        ineligible_reason = "Email delivery is not held for reconciliation."
    elif row[5] is not None:
        ineligible_reason = "Email delivery is already recorded."
    elif row[10]:
        ineligible_reason = "An email message identifier is already recorded."
    elif row[6] is not None:
        ineligible_reason = "An email delivery claim is active."
    elif row[7] is None or row[8] is None:
        ineligible_reason = "The customer report run has no linked tracker row."
    elif row[9] is not None:
        ineligible_reason = "The linked tracker is already marked sent."

    return HeldEmailReconciliationPreview(
        report_run_id=row[0],
        stakeholder_tag=row[1],
        report_status=row[2],
        email_status=row[3],
        delivery_purpose=row[4],
        emailed_at=row[5],
        email_claimed_at=row[6],
        source_tracker_id=row[7],
        tracker_report_sent_date=row[9],
        eligible=ineligible_reason is None,
        ineligible_reason=ineligible_reason,
    )


def list_held_report_email_reconciliations(
    conn: connection,
    days_back: int = 7,
    stakeholder_tag: str | None = None,
    limit: int = 100,
) -> list[HeldEmailReconciliationPreview]:
    """Return eligible held customer deliveries for operator selection."""
    if days_back < 0:
        raise ValueError("Days back must be zero or greater.")
    if limit < 1:
        raise ValueError("Limit must be greater than zero.")
    normalized_tag = None
    if stakeholder_tag is not None:
        normalized_tag = stakeholder_tag.strip()
        if not normalized_tag:
            raise ValueError("Stakeholder tag must not be empty.")

    query = """
        SELECT
            runs.id,
            tracker.tag,
            runs.status,
            runs.email_status,
            runs.delivery_purpose,
            runs.emailed_at,
            runs.email_claimed_at,
            runs.source_tracker_id,
            tracker.report_sent_date
        FROM was_report_runs AS runs
        JOIN was_daily_report_tracker AS tracker
          ON tracker.id = runs.source_tracker_id
        WHERE runs.created_at >= NOW() - (%s * INTERVAL '1 day')
          AND runs.status = %s
          AND runs.delivery_purpose = 'customer'
          AND runs.email_status = %s
          AND runs.emailed_at IS NULL
          AND runs.email_message_id IS NULL
          AND runs.email_claimed_at IS NULL
          AND tracker.report_sent_date IS NULL
    """
    parameters: list[object] = [days_back, COMPLETED, EMAIL_HELD]
    if normalized_tag is not None:
        query += " AND tracker.tag = %s"
        parameters.append(normalized_tag)
    query += " ORDER BY runs.created_at DESC, runs.id DESC LIMIT %s"
    parameters.append(limit)

    with conn.cursor() as cursor:
        cursor.execute(query, tuple(parameters))
        rows = cursor.fetchall()

    return [
        HeldEmailReconciliationPreview(
            report_run_id=row[0],
            stakeholder_tag=row[1],
            report_status=row[2],
            email_status=row[3],
            delivery_purpose=row[4],
            emailed_at=row[5],
            email_claimed_at=row[6],
            source_tracker_id=row[7],
            tracker_report_sent_date=row[8],
            eligible=True,
            ineligible_reason=None,
        )
        for row in rows
    ]


def list_held_report_email_reconciliations_from_db(
    days_back: int = 7,
    stakeholder_tag: str | None = None,
    limit: int = 100,
) -> list[HeldEmailReconciliationPreview]:
    """Return eligible held deliveries using a managed database connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        return list_held_report_email_reconciliations(
            conn=conn,
            days_back=days_back,
            stakeholder_tag=stakeholder_tag,
            limit=limit,
        )
    finally:
        close(conn)


def confirm_held_report_email_delivered(
    report_run_id: int,
    reconciliation_reference: str,
    conn: connection,
) -> None:
    """Reconcile confirmed delivery without issuing another email request.

    The report run and its linked customer tracker are changed by one guarded
    statement.  A held run cannot be reconciled while another sender owns it,
    after a delivery was recorded, or after either row changed state.
    """
    reconciliation_note = _email_reconciliation_note(
        "delivery confirmed",
        reconciliation_reference,
    )
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                WITH eligible_run AS (
                    SELECT runs.id, runs.source_tracker_id
                    FROM was_report_runs AS runs
                    JOIN was_daily_report_tracker AS tracker
                      ON tracker.id = runs.source_tracker_id
                    WHERE runs.id = %s
                      AND runs.status = %s
                      AND runs.delivery_purpose = 'customer'
                      AND runs.email_status = %s
                      AND runs.emailed_at IS NULL
                      AND runs.email_message_id IS NULL
                      AND runs.email_claimed_at IS NULL
                      AND tracker.report_sent_date IS NULL
                    FOR UPDATE OF runs, tracker
                ),
                updated_tracker AS (
                    UPDATE was_daily_report_tracker AS tracker
                    SET report_sent_date = CURRENT_DATE,
                        updated_at = NOW()
                    FROM eligible_run
                    WHERE tracker.id = eligible_run.source_tracker_id
                    RETURNING tracker.id
                ),
                reconciled_run AS (
                    UPDATE was_report_runs AS runs
                    SET emailed_at = NOW(),
                        email_status = %s,
                        email_error = concat_ws(
                            E'\\n', NULLIF(runs.email_error, ''), %s
                        ),
                        email_claim_token = NULL,
                        email_claimed_at = NULL,
                        updated_at = NOW()
                    FROM eligible_run, updated_tracker
                    WHERE runs.id = eligible_run.id
                    RETURNING runs.id
                ),
                updated_attempts AS (
                    UPDATE was_batch_report_attempts AS attempts
                    SET sent = TRUE,
                        error = NULL,
                        sent_recorded_at = NOW()
                    FROM reconciled_run
                    WHERE attempts.report_run_id = reconciled_run.id
                    RETURNING attempts.report_run_id
                )
                SELECT id FROM reconciled_run
                """,
                (
                    report_run_id,
                    COMPLETED,
                    EMAIL_HELD,
                    EMAIL_SENT,
                    reconciliation_note,
                ),
            )
            if cursor.fetchone() is None:
                raise ActiveReportOperationError(
                    "Held WAS report email was not eligible for delivered "
                    "reconciliation."
                )
            conn.commit()
    except Exception:
        conn.rollback()
        raise


def confirm_held_report_email_not_delivered(
    report_run_id: int,
    reason: str,
    recipient_scope: str,
    conn: connection,
) -> str:
    """Authorize one explicit retry while retaining the held safety state."""
    normalized_scope = _validated_email_reconciliation_scope(recipient_scope)
    authorization_token = str(uuid4())
    reconciliation_note = _email_reconciliation_note(
        "non-delivery confirmed",
        reason,
    )
    authorization_note = _email_retry_authorization_note(
        authorization_token,
        normalized_scope,
    )
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                WITH eligible_run AS (
                    SELECT runs.id
                    FROM was_report_runs AS runs
                    JOIN was_daily_report_tracker AS tracker
                      ON tracker.id = runs.source_tracker_id
                    WHERE runs.id = %s
                      AND runs.status = %s
                      AND runs.delivery_purpose = 'customer'
                      AND runs.email_status = %s
                      AND runs.emailed_at IS NULL
                      AND runs.email_message_id IS NULL
                      AND runs.email_claimed_at IS NULL
                      AND tracker.report_sent_date IS NULL
                    FOR UPDATE OF runs, tracker
                )
                UPDATE was_report_runs AS runs
                SET email_error = concat_ws(
                        E'\\n', NULLIF(runs.email_error, ''), %s, %s
                    ),
                    email_claim_token = %s,
                    email_claimed_at = NULL,
                    updated_at = NOW()
                FROM eligible_run
                WHERE runs.id = eligible_run.id
                RETURNING runs.email_claim_token
                """,
                (
                    report_run_id,
                    COMPLETED,
                    EMAIL_HELD,
                    reconciliation_note,
                    authorization_note,
                    authorization_token,
                ),
            )
            row = cursor.fetchone()
            if row is None:
                raise ActiveReportOperationError(
                    "Held WAS report email was not eligible for non-delivery "
                    "reconciliation."
                )
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return row[0]


def confirm_held_report_email_delivered_by_id(
    report_run_id: int,
    reconciliation_reference: str,
) -> None:
    """Reconcile confirmed delivery using a managed database connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        confirm_held_report_email_delivered(
            report_run_id=report_run_id,
            reconciliation_reference=reconciliation_reference,
            conn=conn,
        )
    finally:
        close(conn)


def inspect_held_report_email_reconciliation_by_id(
    report_run_id: int,
) -> HeldEmailReconciliationPreview:
    """Inspect held-email reconciliation using a managed connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        conn.set_session(readonly=True)
        return inspect_held_report_email_reconciliation(report_run_id, conn)
    finally:
        close(conn)


def confirm_held_report_email_not_delivered_by_id(
    report_run_id: int,
    reason: str,
    recipient_scope: str,
) -> str:
    """Reconcile confirmed non-delivery using a managed connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        return confirm_held_report_email_not_delivered(
            report_run_id=report_run_id,
            reason=reason,
            recipient_scope=recipient_scope,
            conn=conn,
        )
    finally:
        close(conn)


def mark_report_run_emailed_by_id(
    report_run_id: int,
    message_id: str,
    *,
    email_claim_token: str,
) -> None:
    """Mark a report run emailed using a managed database connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        mark_report_run_emailed(
            report_run_id=report_run_id,
            message_id=message_id,
            conn=conn,
            email_claim_token=email_claim_token,
        )
    finally:
        close(conn)


def mark_report_run_email_failed_by_id(
    report_run_id: int,
    error_message: str,
    hold_for_manual_retry: bool = False,
    *,
    email_claim_token: str,
) -> None:
    """Record report email failure using a managed database connection."""
    # Third-Party Libraries
    from was_reports.utils.database import close, connect

    conn = connect()
    try:
        mark_report_run_email_failed(
            report_run_id=report_run_id,
            error_message=error_message,
            conn=conn,
            email_claim_token=email_claim_token,
            hold_for_manual_retry=hold_for_manual_retry,
        )
    finally:
        close(conn)

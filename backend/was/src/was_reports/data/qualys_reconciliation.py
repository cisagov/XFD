"""Reconcile one uncertain Qualys artifact on its original failed tracker run."""

# Standard Python Libraries
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any, cast
from uuid import uuid4

# Third-Party Libraries
from psycopg2 import sql
from psycopg2.extensions import connection

# First-Party Libraries
from was_reports.data.daily_report_tracker import (
    TrackerReportCandidate,
    is_legacy_sent_note,
    lock_tracker_tag,
)
from was_reports.data.report_runs import (
    EMAIL_PENDING,
    RUNNING,
    ReportRun,
    qualys_report_columns,
)

REPLACEMENT_REQUESTED = "REPLACEMENT_REQUESTED"


@dataclass(frozen=True)
class ReconciliationState:
    """Identity and durable intent observed before searching Qualys."""

    report_run_id: int
    artifact_label: str
    target_tag: str
    target_id: int | None
    completed_at: datetime
    replacement_requested: bool
    tracker_id: int
    governing_tag: str


def _read_state(
    conn: connection, report_run_id: int, artifact_label: str, *, lock: bool
) -> ReconciliationState:
    """Read an eligible failure, optionally locking the original tracker and run."""
    id_column, status_column, _ = qualys_report_columns(artifact_label)
    query = sql.SQL(
        """
        SELECT tracker.id, tracker.tag,
               COALESCE(tracker.tag_id, exact_target.qualys_tag_id),
               runs.stakeholder_tag, runs.completed_at, runs.{status_column},
               tracker.report_scan_notes
        FROM was_report_runs AS runs
        JOIN was_daily_report_tracker AS tracker ON tracker.id = runs.source_tracker_id
        JOIN was_stakeholders AS owner ON owner.tag = runs.stakeholder_tag
        LEFT JOIN was_stakeholders AS exact_target ON exact_target.tag = tracker.tag
        WHERE runs.id = %s AND runs.delivery_purpose = 'customer'
          AND runs.status = 'failed' AND runs.completed_at IS NOT NULL
          AND runs.{id_column} IS NULL
          AND runs.{status_column} IN ('CREATE_REQUESTED', 'REPLACEMENT_REQUESTED')
          AND (POSITION('QualysReportCreationUncertainError' IN runs.error_message) > 0
               OR POSITION('creation outcome is uncertain' IN runs.error_message) > 0)
          AND runs.emailed_at IS NULL AND runs.email_claim_token IS NULL
          AND runs.email_status IN ('pending', 'failed')
          AND tracker.report_sent_date IS NULL AND BTRIM(tracker.tag) <> ''
          AND COALESCE(tracker.template, '') <> 'Deactivated'
          AND COALESCE(tracker.scan_execution_key, '') NOT LIKE 'legacy-import:%%'
          AND owner.retired IS NOT TRUE AND exact_target.retired IS NOT TRUE
          AND owner.tag = (
              SELECT candidate.tag FROM was_stakeholders AS candidate
              WHERE candidate.tag = tracker.tag
                 OR LEFT(tracker.tag, CHAR_LENGTH(candidate.tag) + 1) = candidate.tag || '_'
              ORDER BY CHAR_LENGTH(candidate.tag) DESC LIMIT 1
          )
          AND NOT EXISTS (
              SELECT 1 FROM was_report_runs AS active
              LEFT JOIN was_daily_report_tracker AS active_tracker
                ON active_tracker.id = active.source_tracker_id
              WHERE (active.status = 'running' OR active.email_status = 'sending')
                AND (active_tracker.tag = tracker.tag
                     OR (active.source_tracker_id IS NULL AND active.stakeholder_tag = owner.tag))
          )
        {lock_clause}
        """
    ).format(
        id_column=sql.Identifier(id_column),
        status_column=sql.Identifier(status_column),
        lock_clause=sql.SQL("FOR UPDATE OF tracker, runs, owner" if lock else ""),
    )
    with conn.cursor() as cursor:
        cursor.execute(query, (report_run_id,))
        row = cursor.fetchone()
    if row is None:
        raise ValueError(
            "No eligible failed customer run with uncertain creation and a missing "
            "ID for this artifact. Check the tracker, delivery and generation state."
        )
    tracker_id, target_tag, target_id, governing_tag, completed_at, status, note = row
    if is_legacy_sent_note(note):
        raise ValueError("The tracker records a historical delivery for this report.")
    return ReconciliationState(
        report_run_id=report_run_id,
        artifact_label=artifact_label,
        tracker_id=tracker_id,
        target_tag=target_tag,
        target_id=target_id,
        governing_tag=governing_tag,
        completed_at=completed_at,
        replacement_requested=status == REPLACEMENT_REQUESTED,
    )


def get_reconciliation_state(
    conn: connection, report_run_id: int, artifact_label: str
) -> ReconciliationState:
    """Read the target and artifact for preview without acquiring a write lock."""
    with conn:
        return _read_state(conn, report_run_id, artifact_label, lock=False)


def _lock_observed_state(conn: connection, state: ReconciliationState) -> None:
    """Serialize with tracker claims and reject any change since the Qualys search."""
    for tag in sorted({state.target_tag, state.governing_tag}):
        lock_tracker_tag(conn, tag)
    current = _read_state(conn, state.report_run_id, state.artifact_label, lock=True)
    if current != state:
        raise ValueError("Report state changed during reconciliation. Preview again.")


def claim_replacement(
    conn: connection, state: ReconciliationState, minimum_age: timedelta
) -> ReconciliationState:
    """Commit the one replacement intent before POST, or raise if already consumed."""
    if minimum_age <= timedelta(0):
        raise ValueError("The reconciliation window must be positive.")
    _, status_column, _ = qualys_report_columns(state.artifact_label)
    with conn:
        _lock_observed_state(conn, state)
        with conn.cursor() as cursor:
            cursor.execute(
                sql.SQL(
                    """
                    UPDATE was_report_runs SET {status_column} = %s, updated_at = NOW()
                    WHERE id = %s AND {status_column} = 'CREATE_REQUESTED'
                      AND completed_at <= CURRENT_TIMESTAMP - %s
                    RETURNING id
                    """
                ).format(status_column=sql.Identifier(status_column)),
                (REPLACEMENT_REQUESTED, state.report_run_id, minimum_age),
            )
            if cursor.fetchone() is None:
                raise ValueError(
                    "The replacement was already requested or the waiting window "
                    "has not elapsed since this run failed."
                )
    return replace(state, replacement_requested=True)


def attach_report_id(
    conn: connection, state: ReconciliationState, report_id: str
) -> None:
    """Attach a verified ID while preserving the other artifact and retry history."""
    if not report_id.strip() or len(report_id) > 64:
        raise ValueError("Qualys returned an invalid report ID.")
    id_column, status_column, polled_column = qualys_report_columns(
        state.artifact_label
    )
    with conn:
        _lock_observed_state(conn, state)
        with conn.cursor() as cursor:
            cursor.execute(
                sql.SQL(
                    """
                    UPDATE was_report_runs SET {id_column} = %s,
                        {status_column} = NULL, {polled_column} = NULL, updated_at = NOW()
                    WHERE id = %s
                    """
                ).format(
                    id_column=sql.Identifier(id_column),
                    status_column=sql.Identifier(status_column),
                    polled_column=sql.Identifier(polled_column),
                ),
                (report_id, state.report_run_id),
            )


@dataclass(frozen=True)
class ReconciledRunCheck:
    """Eligibility result for one reconciled run awaiting re-generation."""

    run_id: int
    tracker_id: int | None
    tag: str | None
    eligible: bool
    reason: str


@dataclass(frozen=True)
class FailedCreationRunCheck:
    """Eligibility result for a run whose Qualys creation definitively failed."""

    run_id: int
    tracker_id: int | None
    tag: str | None
    eligible: bool
    reason: str


@dataclass(frozen=True)
class ResumeState:
    """Original fields cleared by a resume claim, for unstarted reports only."""

    run_id: int
    tracker_id: int
    generation_token: str | None
    output_path: str | None
    artifact_type: str | None
    completed_at: datetime
    error_message: str | None
    email_error: str | None
    email_status: str
    email_claimed_at: datetime | None
    detail_status: str | None
    updated_at: datetime | None
    report_scan_notes: str | None
    tracker_updated_at: datetime | None
    claimed_at: datetime


def lock_resume_selection(
    conn: connection, run_ids: tuple[int, ...]
) -> dict[int, ResumeState]:
    """Lock all tags in stable order before the reset helpers lock individual rows."""
    with conn.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '5s'")
        cursor.execute(
            """
            SELECT tracker.tag, runs.stakeholder_tag
            FROM was_report_runs runs
            JOIN was_daily_report_tracker tracker ON tracker.id = runs.source_tracker_id
            WHERE runs.id = ANY(%s)
            """,
            (list(run_ids),),
        )
        tags = {tag.strip().upper() for row in cursor.fetchall() for tag in row if tag}
        for tag in sorted(tags):
            lock_tracker_tag(conn, tag)
        cursor.execute(
            """
            SELECT runs.id, tracker.id, runs.generation_token, runs.output_path,
                   runs.artifact_type, runs.completed_at, runs.error_message,
                   runs.email_error, runs.email_status, runs.email_claimed_at,
                   runs.qualys_detail_report_status, runs.updated_at,
                   tracker.report_scan_notes, tracker.updated_at, NOW()
            FROM was_report_runs runs
            JOIN was_daily_report_tracker tracker ON tracker.id = runs.source_tracker_id
            WHERE runs.id = ANY(%s) AND runs.status = 'failed'
            ORDER BY runs.id FOR UPDATE OF runs, tracker
            """,
            (list(run_ids),),
        )
        return {row[0]: ResumeState(*row) for row in cursor.fetchall()}


def refresh_resume_claims(conn: connection, waiting: list[ReportRun]) -> bool:
    """Keep queued leases alive while an earlier report is generated and sent."""
    with conn, conn.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '5s'")
        cursor.execute(
            """
            UPDATE was_report_runs AS runs SET updated_at = NOW()
            FROM unnest(%s::bigint[], %s::text[]) AS waiting(id, token)
            WHERE runs.id = waiting.id AND runs.generation_token = waiting.token
              AND runs.status = 'running' AND runs.delivery_purpose = 'customer'
            """,
            ([run.id for run in waiting], [run.generation_token for run in waiting]),
        )
        return cursor.rowcount == len(waiting)


def restore_unstarted_resume(
    conn: connection, original: ResumeState, run: ReportRun
) -> bool:
    """Restore a queued failure and its tracker note only under the same lease."""
    with conn.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '5s'")
        cursor.execute(
            """
            UPDATE was_report_runs
            SET status = 'failed', generation_token = %s, output_path = %s,
                artifact_type = %s, completed_at = %s, error_message = %s,
                email_error = %s, email_status = %s, email_claimed_at = %s,
                qualys_detail_report_status = %s, updated_at = %s
            WHERE id = %s AND source_tracker_id = %s AND generation_token = %s
              AND status = 'running' AND delivery_purpose = 'customer'
              AND email_status = 'pending' AND email_claim_token IS NULL
              AND emailed_at IS NULL AND completed_at IS NULL
            """,
            (
                original.generation_token,
                original.output_path,
                original.artifact_type,
                original.completed_at,
                original.error_message,
                original.email_error,
                original.email_status,
                original.email_claimed_at,
                original.detail_status,
                original.updated_at,
                original.run_id,
                original.tracker_id,
                run.generation_token,
            ),
        )
        if cursor.rowcount != 1:
            conn.rollback()
            return False
        cursor.execute(
            """
            UPDATE was_daily_report_tracker
            SET report_scan_notes = %s, updated_at = %s
            WHERE id = %s AND report_scan_notes IS NULL AND report_sent_date IS NULL
              AND updated_at = %s
            """,
            (
                original.report_scan_notes,
                original.tracker_updated_at,
                original.tracker_id,
                original.claimed_at,
            ),
        )
        if cursor.rowcount != 1:
            conn.rollback()
            return False
    conn.commit()
    return True


def _read_reconciled_state(
    conn: connection, run_id: int, *, lock: bool
) -> tuple[object, ...] | None:
    """Read an eligible reconciled run, optionally locking for atomic reset.

    Returns a row containing tracker_id, tag, governing_tag, data_pull_date,
    schedule_id, assignee_id, template, tag_id, organization_name, and
    report_scan_notes, or None if no eligible run matches the reconciled
    preconditions.

    A run is eligible when the uncertain-creation error marker is present and
    every artifact that was attempted has been reconciled (ID attached). An
    artifact whose status is NULL was never initiated and does not need
    reconciliation — the generator will create it from scratch on re-run.
    """
    lock_clause = " FOR UPDATE OF tracker, runs, owner" if lock else ""
    select_base = """
        SELECT
            tracker.id,
            tracker.tag,
            runs.stakeholder_tag,
            COALESCE(tracker.data_pull_date, tracker.scan_start_date, CURRENT_DATE),
            tracker.schedule_id,
            tracker.assignee_id,
            tracker.template,
            COALESCE(tracker.tag_id, exact_target.qualys_tag_id),
            owner.customer_name,
            tracker.report_scan_notes
        FROM was_report_runs AS runs
        JOIN was_daily_report_tracker AS tracker ON tracker.id = runs.source_tracker_id
        JOIN was_stakeholders AS owner ON owner.tag = runs.stakeholder_tag
        LEFT JOIN was_stakeholders AS exact_target ON exact_target.tag = tracker.tag
        WHERE runs.id = %s
          AND runs.delivery_purpose = 'customer'
          AND runs.status = 'failed'
          AND runs.completed_at IS NOT NULL
          AND runs.emailed_at IS NULL
          AND runs.email_claim_token IS NULL
          AND COALESCE(runs.email_status, 'pending') IN ('pending', 'failed')
          AND (POSITION('QualysReportCreationUncertainError'
                   IN COALESCE(runs.error_message, '')) > 0
               OR POSITION('creation outcome is uncertain'
                   IN COALESCE(runs.error_message, '')) > 0)
          AND (runs.qualys_detail_report_id IS NOT NULL
               OR runs.qualys_detail_report_status IS NULL)
          AND (runs.qualys_xml_report_id IS NOT NULL
               OR runs.qualys_xml_report_status IS NULL)
          AND runs.source_tracker_id IS NOT NULL
          AND tracker.report_sent_date IS NULL
          AND BTRIM(COALESCE(tracker.tag, '')) <> ''
          AND COALESCE(tracker.template, '') <> 'Deactivated'
          AND COALESCE(tracker.scan_execution_key, '') NOT LIKE 'legacy-import:%%'
          AND owner.retired IS NOT TRUE
          AND exact_target.retired IS NOT TRUE
          AND NOT EXISTS (
              SELECT 1 FROM was_report_runs AS active
              LEFT JOIN was_daily_report_tracker AS active_tracker
                ON active_tracker.id = active.source_tracker_id
              WHERE (active.status = 'running' OR active.email_status = 'sending')
                AND (active_tracker.tag = tracker.tag
                     OR (active.source_tracker_id IS NULL
                         AND active.stakeholder_tag = owner.tag))
          )
        """
    query = select_base + lock_clause  # nosec B608
    with conn.cursor() as cursor:
        cursor.execute(query, (run_id,))
        return cursor.fetchone()


def check_reconciled_run_state(conn: connection, run_id: int) -> ReconciledRunCheck:
    """Preview whether a reconciled run is eligible for re-generation.

    Returns an eligibility check without acquiring any write locks. A run is
    eligible when the uncertain-creation marker is present and every artifact
    that was attempted has been reconciled (ID attached). Artifacts whose
    status is NULL were never initiated and do not block eligibility. Use this
    before applying to verify each run ID from a reconcile preview.
    """
    with conn:
        row = _read_reconciled_state(conn, run_id, lock=False)
    if row is None:
        return ReconciledRunCheck(
            run_id=run_id,
            tracker_id=None,
            tag=None,
            eligible=False,
            reason=(
                "No eligible run found. Confirm that every artifact attempted "
                "during the failed run was reconciled with attach-only apply, "
                "the run remains failed and unemailed, and the linked tracker "
                "row is active and unsent."
            ),
        )
    return ReconciledRunCheck(
        run_id=run_id,
        tracker_id=int(cast(Any, row[0])),
        tag=str(row[1]),
        eligible=True,
        reason="eligible",
    )


def claim_reconciled_run_reset(
    conn: connection, run_id: int, *, commit: bool = True
) -> tuple[TrackerReportCandidate, ReportRun] | None:
    """Atomically reset one reconciled run to running and clear its failure state.

    Acquires tag locks, re-validates eligibility under the lock, resets the
    run row to running with a new generation token, and clears the
    uncertain-creation failure note from the linked tracker row. Returns the
    candidate info and claimed run on success, or None if state changed since
    the preview and the run was not reclaimed. Pass commit=False to include
    this claim in an atomic selection. A failed claim rolls back the selection.

    Every artifact that was attempted during the failed run must have its ID
    attached before this function is called. Artifacts whose status is NULL
    were never initiated and do not need reconciliation — the generator creates
    them from scratch. The uncertain-creation marker confirms this run went
    through the reconciliation workflow. After a successful claim, generation
    finds any existing Qualys IDs and proceeds to polling and download,
    creating only the artifacts that were never initiated.
    """
    generation_token = str(uuid4())
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT tracker.tag, runs.stakeholder_tag
                FROM was_report_runs AS runs
                JOIN was_daily_report_tracker AS tracker
                  ON tracker.id = runs.source_tracker_id
                WHERE runs.id = %s
                """,
                (run_id,),
            )
            identity = cursor.fetchone()
        if identity is None or identity[0] is None or identity[1] is None:
            conn.rollback()
            return None
        target_tag = str(identity[0])
        governing_tag = str(identity[1])
        for lock_tag in sorted({target_tag, governing_tag}):
            lock_tracker_tag(conn, lock_tag)
        row = _read_reconciled_state(conn, run_id, lock=True)
        if row is None:
            conn.rollback()
            return None
        tracker_id = int(cast(Any, row[0]))
        with conn.cursor() as cursor:
            cursor.execute(
                """
                UPDATE was_report_runs
                SET status = %s,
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
                WHERE id = %s
                  AND status = 'failed'
                  AND delivery_purpose = 'customer'
                  AND (POSITION('QualysReportCreationUncertainError'
                           IN COALESCE(error_message, '')) > 0
                       OR POSITION('creation outcome is uncertain'
                           IN COALESCE(error_message, '')) > 0)
                  AND (qualys_detail_report_id IS NOT NULL
                       OR qualys_detail_report_status IS NULL)
                  AND (qualys_xml_report_id IS NOT NULL
                       OR qualys_xml_report_status IS NULL)
                RETURNING id, stakeholder_tag, status
                """,
                (RUNNING, generation_token, EMAIL_PENDING, run_id),
            )
            if cursor.fetchone() is None:
                conn.rollback()
                return None
        with conn.cursor() as cursor:
            cursor.execute(
                """
                UPDATE was_daily_report_tracker
                SET report_scan_notes = NULL,
                    updated_at = NOW()
                WHERE id = %s
                  AND (POSITION('QualysReportCreationUncertainError'
                           IN COALESCE(report_scan_notes, '')) > 0
                       OR POSITION('creation outcome is uncertain'
                           IN COALESCE(report_scan_notes, '')) > 0)
                RETURNING id
                """,
                (tracker_id,),
            )
            if cursor.fetchone() is None:
                conn.rollback()
                return None
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    candidate = TrackerReportCandidate(
        id=tracker_id,
        tag=str(row[1]),
        data_pull_date=cast(date, row[3]),
        schedule_id=int(cast(Any, row[4])) if row[4] is not None else None,
        assignee_id=int(cast(Any, row[5])) if row[5] is not None else None,
        template=str(row[6]) if row[6] is not None else None,
        tag_id=int(cast(Any, row[7])) if row[7] is not None else None,
        organization_name=str(row[8]) if row[8] is not None else "",
        report_run_id=run_id,
        report_run_status=RUNNING,
        governing_stakeholder_tag=governing_tag,
    )
    report_run = ReportRun(
        id=run_id,
        stakeholder_tag=governing_tag,
        status=RUNNING,
        generation_token=generation_token,
    )
    return candidate, report_run


def _read_failed_creation_state(
    conn: connection, run_id: int, *, lock: bool
) -> tuple[object, ...] | None:
    """Read an eligible run where Qualys creation definitively failed with no ID attached.

    Returns a row containing tracker_id, tag, governing_tag, data_pull_date,
    schedule_id, assignee_id, template, tag_id, organization_name, and
    report_scan_notes, or None if no eligible run matches.

    A run qualifies when its detail artifact status is CREATE_REQUESTED (Qualys
    was contacted) with no ID attached, and the XML artifact was never attempted
    (xml_status IS NULL). The error must not contain the uncertain-creation marker —
    those runs must go through reconcile-qualys-report first. HTTP 400, HTTP 401,
    and OperationCancelledError failures belong here when the operator has confirmed
    no matching Qualys report exists.
    """
    lock_clause = " FOR UPDATE OF tracker, runs, owner" if lock else ""
    failed_creation_base = """
        SELECT
            tracker.id,
            tracker.tag,
            runs.stakeholder_tag,
            COALESCE(tracker.data_pull_date, tracker.scan_start_date, CURRENT_DATE),
            tracker.schedule_id,
            tracker.assignee_id,
            tracker.template,
            COALESCE(tracker.tag_id, exact_target.qualys_tag_id),
            owner.customer_name,
            tracker.report_scan_notes
        FROM was_report_runs AS runs
        JOIN was_daily_report_tracker AS tracker ON tracker.id = runs.source_tracker_id
        JOIN was_stakeholders AS owner ON owner.tag = runs.stakeholder_tag
        LEFT JOIN was_stakeholders AS exact_target ON exact_target.tag = tracker.tag
        WHERE runs.id = %s
          AND runs.delivery_purpose = 'customer'
          AND runs.status = 'failed'
          AND runs.completed_at IS NOT NULL
          AND runs.emailed_at IS NULL
          AND runs.email_claim_token IS NULL
          AND COALESCE(runs.email_status, 'pending') IN ('pending', 'failed')
          AND runs.qualys_detail_report_status = 'CREATE_REQUESTED'
          AND runs.qualys_detail_report_id IS NULL
          AND runs.qualys_xml_report_status IS NULL
          AND runs.qualys_xml_report_id IS NULL
          AND POSITION('QualysReportCreationUncertainError'
                   IN COALESCE(runs.error_message, '')) = 0
          AND POSITION('creation outcome is uncertain'
                   IN COALESCE(runs.error_message, '')) = 0
          AND runs.source_tracker_id IS NOT NULL
          AND tracker.report_sent_date IS NULL
          AND BTRIM(COALESCE(tracker.tag, '')) <> ''
          AND COALESCE(tracker.template, '') <> 'Deactivated'
          AND COALESCE(tracker.scan_execution_key, '') NOT LIKE 'legacy-import:%%'
          AND owner.retired IS NOT TRUE
          AND exact_target.retired IS NOT TRUE
          AND NOT EXISTS (
              SELECT 1 FROM was_report_runs AS active
              LEFT JOIN was_daily_report_tracker AS active_tracker
                ON active_tracker.id = active.source_tracker_id
              WHERE (active.status = 'running' OR active.email_status = 'sending')
                AND (active_tracker.tag = tracker.tag
                     OR (active.source_tracker_id IS NULL
                         AND active.stakeholder_tag = owner.tag))
          )
        """
    query = failed_creation_base + lock_clause  # nosec B608
    with conn.cursor() as cursor:
        cursor.execute(query, (run_id,))
        return cursor.fetchone()


def check_failed_creation_run_state(
    conn: connection, run_id: int
) -> FailedCreationRunCheck:
    """Preview whether a definitively-failed creation run is eligible for a fresh retry.

    Returns an eligibility check without acquiring any write locks. A run is
    eligible when its detail status is CREATE_REQUESTED with no ID attached, the
    XML was never attempted, and the error is not the uncertain-creation type. The
    operator must confirm in Qualys that no matching report exists before applying.
    """
    with conn:
        row = _read_failed_creation_state(conn, run_id, lock=False)
    if row is None:
        return FailedCreationRunCheck(
            run_id=run_id,
            tracker_id=None,
            tag=None,
            eligible=False,
            reason=(
                "No eligible run found for direct retry. If the error was an "
                "uncertain creation, use reconcile-qualys-report first."
            ),
        )
    return FailedCreationRunCheck(
        run_id=run_id,
        tracker_id=int(cast(Any, row[0])),
        tag=str(row[1]),
        eligible=True,
        reason="eligible (direct retry)",
    )


def claim_failed_creation_run_reset(
    conn: connection, run_id: int, *, commit: bool = True
) -> tuple[TrackerReportCandidate, ReportRun] | None:
    """Atomically reset a definitively-failed creation run for a fresh Qualys attempt.

    Clears qualys_detail_report_status and qualys_xml_report_status back to NULL
    so the report generator can claim new Qualys report creation from scratch.
    The operator must have confirmed in Qualys that no existing report matches this
    run before calling this function.

    Acquires tag locks, re-validates eligibility under the lock, resets the run row
    to running with a new generation token, clears MANUAL failure notes from the
    linked tracker row, and clears both Qualys status columns. Returns the candidate
    info and claimed run on success, or None if state changed since preview.
    Pass commit=False to defer committing until every selected claim succeeds.
    """
    generation_token = str(uuid4())
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT tracker.tag, runs.stakeholder_tag
                FROM was_report_runs AS runs
                JOIN was_daily_report_tracker AS tracker
                  ON tracker.id = runs.source_tracker_id
                WHERE runs.id = %s
                """,
                (run_id,),
            )
            identity = cursor.fetchone()
        if identity is None or identity[0] is None or identity[1] is None:
            conn.rollback()
            return None
        target_tag = str(identity[0])
        governing_tag = str(identity[1])
        for lock_tag in sorted({target_tag, governing_tag}):
            lock_tracker_tag(conn, lock_tag)
        row = _read_failed_creation_state(conn, run_id, lock=True)
        if row is None:
            conn.rollback()
            return None
        tracker_id = int(cast(Any, row[0]))
        with conn.cursor() as cursor:
            cursor.execute(
                """
                UPDATE was_report_runs
                SET status = %s,
                    generation_token = %s,
                    email_claim_token = NULL,
                    output_path = NULL,
                    artifact_type = NULL,
                    completed_at = NULL,
                    error_message = NULL,
                    email_error = NULL,
                    email_status = %s,
                    email_claimed_at = NULL,
                    qualys_detail_report_status = NULL,
                    qualys_xml_report_status = NULL,
                    updated_at = NOW()
                WHERE id = %s
                  AND status = 'failed'
                  AND delivery_purpose = 'customer'
                  AND qualys_detail_report_status = 'CREATE_REQUESTED'
                  AND qualys_detail_report_id IS NULL
                  AND qualys_xml_report_status IS NULL
                  AND qualys_xml_report_id IS NULL
                RETURNING id
                """,
                (RUNNING, generation_token, EMAIL_PENDING, run_id),
            )
            if cursor.fetchone() is None:
                conn.rollback()
                return None
        with conn.cursor() as cursor:
            cursor.execute(
                """
                UPDATE was_daily_report_tracker
                SET report_scan_notes = NULL,
                    updated_at = NOW()
                WHERE id = %s
                  AND POSITION('MANUAL: Report generation failed:'
                           IN COALESCE(report_scan_notes, '')) > 0
                RETURNING id
                """,
                (tracker_id,),
            )
            if cursor.fetchone() is None:
                conn.rollback()
                return None
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    candidate = TrackerReportCandidate(
        id=tracker_id,
        tag=str(row[1]),
        data_pull_date=cast(date, row[3]),
        schedule_id=int(cast(Any, row[4])) if row[4] is not None else None,
        assignee_id=int(cast(Any, row[5])) if row[5] is not None else None,
        template=str(row[6]) if row[6] is not None else None,
        tag_id=int(cast(Any, row[7])) if row[7] is not None else None,
        organization_name=str(row[8]) if row[8] is not None else "",
        report_run_id=run_id,
        report_run_status=RUNNING,
        governing_stakeholder_tag=governing_tag,
    )
    report_run = ReportRun(
        id=run_id,
        stakeholder_tag=governing_tag,
        status=RUNNING,
        generation_token=generation_token,
    )
    return candidate, report_run

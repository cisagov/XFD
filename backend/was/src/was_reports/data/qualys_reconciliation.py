"""Reconcile one uncertain Qualys artifact on its original failed tracker run."""

# Standard Python Libraries
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

# Third-Party Libraries
from psycopg2 import sql
from psycopg2.extensions import connection

# First-Party Libraries
from was_reports.data.daily_report_tracker import is_legacy_sent_note, lock_tracker_tag
from was_reports.data.report_runs import qualys_report_columns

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

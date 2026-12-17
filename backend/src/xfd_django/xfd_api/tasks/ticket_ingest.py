"""Persist a batch of tickets queued by ticket_pull.

Writes are idempotent, so SQS redelivery is safe.
"""

# Standard Python Libraries
from datetime import datetime, timezone
import logging
from time import monotonic
import uuid

# Third-Party Libraries
from xfd_api.tasks.utils.cloudwatch_metrics import cloudwatch_metric
from xfd_api.tasks.utils.vs_tickets import process_tickets_multi_org
from xfd_mini_dl.models import NMIServiceGroup, RiskyServiceGroup

LOGGER = logging.getLogger(__name__)

# Cached per process
_service_groups = None


def _get_service_groups():
    """Return (risky_service_groups, nmi_service_groups)."""
    global _service_groups  # pylint: disable=global-statement
    if _service_groups is None:
        started_at = monotonic()
        risky = {rsg.service_name: rsg.group for rsg in RiskyServiceGroup.objects.all()}
        nmi = {nsg.service_name: nsg.group for nsg in NMIServiceGroup.objects.all()}
        _service_groups = (risky, nmi)
        LOGGER.info(
            "Ticket ingest loaded service groups | risky_count=%d | nmi_count=%d "
            "| elapsed_seconds=%.2f",
            len(risky),
            len(nmi),
            monotonic() - started_at,
        )
    return _service_groups


@cloudwatch_metric("ticket_ingest")
def main(event):
    """Persist the rows carried by one ticket ingest message."""
    started_at = monotonic()
    run_id = event.get("run_id")
    org_map = event.get("org_map")  # {acronym: org_id_str}
    part = event.get("part")
    rows = event.get("rows")
    expected_rows = event.get("row_count")
    start_dt_str = event.get("start_datetime")
    end_dt_str = event.get("end_datetime")

    if not org_map or not isinstance(org_map, dict) or not isinstance(rows, list):
        raise ValueError(
            f"Malformed ticket ingest message (run_id={run_id}, part={part}): "
            f"org_map={org_map!r} rows_type={type(rows).__name__}"
        )

    if not start_dt_str or not end_dt_str:
        raise ValueError(
            f"Missing datetime window in ticket ingest message (run_id={run_id}, part={part})"
        )

    ps_start_dt = datetime.fromisoformat(start_dt_str).astimezone(timezone.utc)
    ps_end_dt = datetime.fromisoformat(end_dt_str).astimezone(timezone.utc)

    LOGGER.info(
        "Ticket ingest started | run_id=%s | orgs=%d | part=%s | "
        "expected_rows=%s | row_count=%d",
        run_id,
        len(org_map),
        part,
        expected_rows,
        len(rows),
    )

    if expected_rows is not None and len(rows) != expected_rows:
        raise ValueError(
            f"Row count mismatch (run_id={run_id}, part={part}): "
            f"expected {expected_rows}, got {len(rows)}"
        )

    # process_tickets_multi_org keys on UUID organization_id, not a string
    org_uuid_map = {
        acronym: uuid.UUID(str(org_id)) for acronym, org_id in org_map.items()
    }

    risky_service_groups, nmi_service_groups = _get_service_groups()

    persist_started_at = monotonic()
    try:
        process_tickets_multi_org(
            rows,
            org_uuid_map,
            risky_service_groups,
            nmi_service_groups,
            ps_start_dt,
            ps_end_dt,
        )
    except Exception:
        LOGGER.exception(
            "Ticket ingest failed to persist | run_id=%s | orgs=%d | part=%s | "
            "row_count=%d",
            run_id,
            len(org_map),
            part,
            len(rows),
        )
        raise

    LOGGER.info(
        "Ticket ingest completed | run_id=%s | orgs=%d | part=%s | row_count=%d | "
        "persist_seconds=%.2f | total_elapsed_seconds=%.2f",
        run_id,
        len(org_map),
        part,
        len(rows),
        monotonic() - persist_started_at,
        monotonic() - started_at,
    )


def handler(event):
    """Worker entry point: one ticket ingest message per invocation."""
    main(dict(event or {}))
    return {"statusCode": 200, "body": "Success"}

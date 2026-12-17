"""Persist a batch of port scans queued by port_scan_pull.

Writes are idempotent, so SQS redelivery is safe.
"""

# Standard Python Libraries
import logging
from time import monotonic
import uuid

# Third-Party Libraries
from xfd_api.tasks.utils.cloudwatch_metrics import cloudwatch_metric
from xfd_api.tasks.utils.vs_port_scans import (
    bulk_insert_ips_and_link_to_port_scans,
    mark_stale_latest_port_scans,
)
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
            "Port scan ingest loaded service groups | risky_count=%d | nmi_count=%d "
            "| elapsed_seconds=%.2f",
            len(risky),
            len(nmi),
            monotonic() - started_at,
        )
    return _service_groups


@cloudwatch_metric("port_scan_ingest")
def main(event):
    """Persist the rows carried by one ingest message."""
    started_at = monotonic()
    run_id = event.get("run_id")
    org_map = event.get("org_map")  # {acronym: org_id_str}
    part = event.get("part")
    rows = event.get("rows")
    expected_rows = event.get("row_count")

    if not org_map or not isinstance(org_map, dict) or not isinstance(rows, list):
        raise ValueError(
            f"Malformed port scan ingest message (run_id={run_id}, part={part}): "
            f"org_map={org_map!r} rows_type={type(rows).__name__}"
        )

    LOGGER.info(
        "Port scan ingest started | run_id=%s | orgs=%d | part=%s | "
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

    # Ip lookups key on a UUID organization_id, not a string
    org_uuid_map = {
        acronym: uuid.UUID(str(org_id)) for acronym, org_id in org_map.items()
    }

    risky_service_groups, nmi_service_groups = _get_service_groups()

    persist_started_at = monotonic()
    try:
        bulk_insert_ips_and_link_to_port_scans(
            rows,
            org_uuid_map,
            risky_service_groups,
            nmi_service_groups,
        )
        # Time-based and per org, so run once rather than per message
        if part == 1:
            mark_stale_latest_port_scans(org_ids=list(org_uuid_map.values()))
        else:
            LOGGER.debug(
                "Port scan ingest skipping stale marking | run_id=%s | orgs=%d | part=%s",
                run_id,
                len(org_map),
                part,
            )
    except Exception:
        LOGGER.exception(
            "Port scan ingest failed to persist | run_id=%s | orgs=%d | part=%s | "
            "row_count=%d",
            run_id,
            len(org_map),
            part,
            len(rows),
        )
        raise

    LOGGER.info(
        "Port scan ingest completed | run_id=%s | orgs=%d | part=%s | row_count=%d | "
        "persist_seconds=%.2f | total_elapsed_seconds=%.2f",
        run_id,
        len(org_map),
        part,
        len(rows),
        monotonic() - persist_started_at,
        monotonic() - started_at,
    )


def handler(event):
    """Worker entry point: one ingest message per invocation."""
    main(dict(event or {}))
    return {"statusCode": 200, "body": "Success"}

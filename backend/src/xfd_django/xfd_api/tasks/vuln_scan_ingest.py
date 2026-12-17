"""Persist a batch of vulnerability scans queued by vuln_scan_pull.

Writes are idempotent, so SQS redelivery is safe.
"""

# Standard Python Libraries
import logging
from time import monotonic
import uuid

# Third-Party Libraries
from xfd_api.tasks.utils.cloudwatch_metrics import cloudwatch_metric
from xfd_api.tasks.utils.vs_vuln_scans import process_vulnerability_scans_bulk

LOGGER = logging.getLogger(__name__)


@cloudwatch_metric("vuln_scan_ingest")
def main(event):
    """Persist the rows carried by one vuln scan ingest message."""
    started_at = monotonic()
    run_id = event.get("run_id")
    org_map = event.get("org_map")  # {acronym: org_id_str}
    part = event.get("part")
    rows = event.get("rows")
    expected_rows = event.get("row_count")

    if not org_map or not isinstance(org_map, dict) or not isinstance(rows, list):
        raise ValueError(
            f"Malformed vuln scan ingest message (run_id={run_id}, part={part}): "
            f"org_map={org_map!r} rows_type={type(rows).__name__}"
        )

    LOGGER.info(
        "Vuln scan ingest started | run_id=%s | orgs=%d | part=%s | "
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

    # process_vulnerability_scans_bulk keys on UUID organization_id, not a string
    org_uuid_map = {
        acronym: uuid.UUID(str(org_id)) for acronym, org_id in org_map.items()
    }

    persist_started_at = monotonic()
    try:
        process_vulnerability_scans_bulk(rows, org_uuid_map)
    except Exception:
        LOGGER.exception(
            "Vuln scan ingest failed to persist | run_id=%s | orgs=%d | part=%s | "
            "row_count=%d",
            run_id,
            len(org_map),
            part,
            len(rows),
        )
        raise

    LOGGER.info(
        "Vuln scan ingest completed | run_id=%s | orgs=%d | part=%s | row_count=%d | "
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

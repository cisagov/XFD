"""Persist a batch of CVE rows queued by cve_pull.

Writes are idempotent via get_or_create / update_or_create, so SQS redelivery is safe.
"""

# Standard Python Libraries
import logging
from time import monotonic

# Third-Party Libraries
from xfd_api.tasks.databricks_cve_scan import upsert_cve_from_databricks_row
from xfd_api.tasks.utils.cloudwatch_metrics import cloudwatch_metric

LOGGER = logging.getLogger(__name__)


@cloudwatch_metric("cve_ingest")
def main(event):
    """Persist the CVE rows carried by one ingest message."""
    started_at = monotonic()
    run_id = event.get("run_id")
    part = event.get("part")
    rows = event.get("rows")
    expected_rows = event.get("row_count")

    if not isinstance(rows, list):
        raise ValueError(
            f"Malformed CVE ingest message (run_id={run_id}, part={part}): "
            f"rows_type={type(rows).__name__}"
        )

    LOGGER.info(
        "CVE ingest started | run_id=%s | part=%s | expected_rows=%s | row_count=%d",
        run_id,
        part,
        expected_rows,
        len(rows),
    )

    if expected_rows is not None and len(rows) != expected_rows:
        raise ValueError(
            f"Row count mismatch (run_id={run_id}, part={part}): "
            f"expected {expected_rows}, got {len(rows)}"
        )

    success = 0
    failed = 0
    persist_started_at = monotonic()

    for row in rows:
        cve_id = row.get("cve_id")
        try:
            upsert_cve_from_databricks_row(row)
            success += 1
        except Exception:
            failed += 1
            LOGGER.exception(
                "CVE ingest failed to upsert row | run_id=%s | part=%s | cve_id=%s",
                run_id,
                part,
                cve_id,
            )

    LOGGER.info(
        "CVE ingest completed | run_id=%s | part=%s | row_count=%d | "
        "success=%d | failed=%d | persist_seconds=%.2f | total_elapsed_seconds=%.2f",
        run_id,
        part,
        len(rows),
        success,
        failed,
        monotonic() - persist_started_at,
        monotonic() - started_at,
    )

    if failed:
        raise RuntimeError(
            f"CVE ingest had {failed} failures (run_id={run_id}, part={part})"
        )


def handler(event):
    """Worker entry point: one CVE ingest message per invocation."""
    main(dict(event or {}))
    return {"statusCode": 200, "body": "Success"}

"""Pull CVE data from Databricks (global) and queue rows for ingest."""

# Standard Python Libraries
import json
import logging
import os
from time import monotonic
from typing import Any, Dict, List, Tuple
import uuid

# Third-Party Libraries
from xfd_api.tasks.utils.cloudwatch_metrics import cloudwatch_metric
from xfd_api.tasks.utils.databricks_pull import (
    SQS_MAX_BYTES,
    chunk_rows_by_size,
    get_or_create_queue,
    get_run_id,
    ingest_queue_name,
    json_default,
    send_rows_message,
)
from xfd_api.tasks.utils.query_databricks import fetch_from_databricks_with_params

LOGGER = logging.getLogger(__name__)

SCAN_TYPE = "cve"
PULL_SCAN_NAME = "cve_pull"
INGEST_SCAN_NAME = "cve_ingest"

MAX_BATCHES = int(os.getenv("CVE_PULL_MAX_BATCHES", "10000"))

_ingest_queue = None


def _get_ingest_queue(service_queue_url=None):
    global _ingest_queue  # pylint: disable=global-statement
    if _ingest_queue is not None:
        return _ingest_queue
    name = ingest_queue_name(PULL_SCAN_NAME, INGEST_SCAN_NAME, service_queue_url)
    _ingest_queue = get_or_create_queue(name)
    return _ingest_queue


def _cve_sql() -> str:
    return """
           SELECT
               cve_id,
               affected_item,
               cna,
               cna_provider_metadata_org_id,
               cna_provider_metadata_short_name,
               cna_provider_metadata_date_updated,
               exploitation,
               automatable,
               technical_impact,
               weaknesses,
               adp_title,
               adp_provider,
               ssvc_version,
               ssvc_timestamp,
               date_updated
           FROM cyber_insights_prd.cve_gold.cyhy_cve_data
           WHERE cna IS NOT NULL
             AND date_updated >= CURRENT_DATE - INTERVAL '1' YEAR
             AND (:p0 = '' OR cve_id > :p1)
           ORDER BY cve_id
           """  # nosec B608


@cloudwatch_metric("cve_pull")
def main(event):
    """Pull all CVE rows from Databricks and queue them for ingest."""
    run_id = event.get("run_id") or get_run_id(event)
    started_at = monotonic()

    LOGGER.info("CVE pull started | run_id=%s | max_batches=%d", run_id, MAX_BATCHES)

    sqs, ingest_queue_url = _get_ingest_queue(event.get("SERVICE_QUEUE_URL"))

    sql = _cve_sql()
    last_key = ""
    total_rows = 0
    total_messages = 0
    total_bytes = 0
    batch_num = 0
    part = 0

    while True:
        params: Tuple[Any, Any] = (last_key, last_key)
        fetch_started_at = monotonic()
        rows: List[Dict[str, Any]] = fetch_from_databricks_with_params(sql, params)
        fetch_elapsed = monotonic() - fetch_started_at

        if not rows:
            LOGGER.info(
                "CVE pull: no more rows | run_id=%s | total_batches=%d | total_rows=%d",
                run_id,
                batch_num,
                total_rows,
            )
            break

        batch_num += 1
        LOGGER.info(
            "CVE pull batch fetched | run_id=%s | batch=%d | row_count=%d | "
            "fetch_seconds=%.2f | last_key=%r",
            run_id,
            batch_num,
            len(rows),
            fetch_elapsed,
            last_key,
        )

        for message_rows in chunk_rows_by_size(rows):
            # TODO (CRASM-XXXX): Some CVE rows (e.g. log4shell) have an affected_item
            # field large enough to exceed the 1MB SQS limit as a single row. These
            # are currently skipped and logged. Proper fix options:
            #   1. Exclude affected_item from the SELECT if it's unused downstream
            #   2. Truncate the field in the query (LEFT(CAST(affected_item AS STRING), N))
            #   3. Route oversized rows through S3 instead of SQS
            # Until resolved, affected CVE IDs will appear as ERROR logs in CloudWatch.
            if len(message_rows) == 1:
                row_size = len(json.dumps(message_rows, default=json_default).encode())
                if row_size > SQS_MAX_BYTES:
                    LOGGER.error(
                        "CVE pull skipping oversized row | run_id=%s | cve_id=%s | "
                        "row_bytes=%d",
                        run_id,
                        message_rows[0].get("cve_id"),
                        row_size,
                    )
                    continue

            part += 1
            body_bytes = send_rows_message(
                sqs,
                ingest_queue_url,
                {
                    "run_id": run_id,
                    "scan_type": SCAN_TYPE,
                    "part": part,
                    "row_count": len(message_rows),
                    "rows": message_rows,
                },
            )
            total_bytes += body_bytes
            total_messages += 1
            LOGGER.info(
                "CVE pull message sent | run_id=%s | part=%d | rows=%d | bytes=%d",
                run_id,
                part,
                len(message_rows),
                body_bytes,
            )

        last_key = str(rows[-1].get("cve_id") or last_key)
        total_rows += len(rows)

        if batch_num >= MAX_BATCHES:
            LOGGER.warning(
                "CVE pull stopping at max_batches=%d | run_id=%s | total_rows=%d",
                MAX_BATCHES,
                run_id,
                total_rows,
            )
            break

    LOGGER.info(
        "CVE pull completed | run_id=%s | batches=%d | messages=%d | "
        "total_rows=%d | total_bytes=%d | total_elapsed_seconds=%.2f",
        run_id,
        batch_num,
        total_messages,
        total_rows,
        total_bytes,
        monotonic() - started_at,
    )


def handler(event):
    """Worker entry point for CVE pull (global scan)."""
    event = dict(event or {})
    event.setdefault("run_id", str(uuid.uuid4()))
    main(event)
    return {"statusCode": 200, "body": "Success"}

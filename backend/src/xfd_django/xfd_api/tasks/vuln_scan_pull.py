"""Pull vulnerability scans for a batch of organizations from Databricks and queue them for ingest."""

# Standard Python Libraries
import logging
import os
from time import monotonic

# Third-Party Libraries
from xfd_api.tasks.utils.cloudwatch_metrics import cloudwatch_metric
from xfd_api.tasks.utils.databricks_pull import (
    chunk_rows_by_size,
    get_or_create_queue,
    get_run_id,
    ingest_queue_name,
    normalize_dt,
    send_rows_message,
)
from xfd_api.tasks.utils.datetime_utils import freeze_window
from xfd_api.tasks.utils.query_databricks import fetch_in_chunks_keyset_frozen_bulk
from xfd_mini_dl.models import Organization

LOGGER = logging.getLogger(__name__)

SCAN_TYPE = "vuln_scan"
PULL_SCAN_NAME = "vuln_scan_pull"
INGEST_SCAN_NAME = "vuln_scan_ingest"

CHUNK_SIZE = 100_000
PULL_DATE_RANGE_DAYS = int(os.getenv("VS_PULL_DATE_RANGE", "2"))

_ingest_queue = None


def _get_ingest_queue(service_queue_url=None):
    global _ingest_queue  # pylint: disable=global-statement
    if _ingest_queue is not None:
        return _ingest_queue
    name = ingest_queue_name(PULL_SCAN_NAME, INGEST_SCAN_NAME, service_queue_url)
    _ingest_queue = get_or_create_queue(name)
    return _ingest_queue


@cloudwatch_metric("vuln_scan_pull")
def main(event):
    """Pull a batch of organizations' vulnerability scans from Databricks into the ingest queue."""
    run_id = event.get("run_id") or get_run_id(event)
    started_at = monotonic()

    orgs_raw = event.get("orgs") or []
    if not orgs_raw:
        raise ValueError(f"No orgs in event (run_id={run_id})")

    LOGGER.info(
        "Vuln scan pull event parsed | run_id=%s | org_count=%d | event_keys=%s",
        run_id,
        len(orgs_raw),
        sorted(event.keys()),
    )

    org_id_map = {}
    for org_entry in orgs_raw:
        org = Organization.objects.filter(id=org_entry.get("id")).first()
        if not org or not org.acronym:
            LOGGER.warning(
                "Vuln scan pull skipping org: not found or no acronym | run_id=%s | "
                "org_id=%s | org_name=%s",
                run_id,
                org_entry.get("id"),
                org_entry.get("name"),
            )
            continue
        org_id_map[org.acronym] = org.id

    if not org_id_map:
        LOGGER.warning(
            "Vuln scan pull: all orgs skipped | run_id=%s | org_count=%d",
            run_id,
            len(orgs_raw),
        )
        return

    org_acronyms = list(org_id_map.keys())
    LOGGER.info(
        "Vuln scan pull orgs resolved | run_id=%s | resolved=%d | skipped=%d",
        run_id,
        len(org_id_map),
        len(orgs_raw) - len(org_id_map),
    )

    ps_start_dt = normalize_dt(event.get("start_datetime"), "start_datetime", run_id)
    ps_end_dt = normalize_dt(event.get("end_datetime"), "end_datetime", run_id)

    if not (ps_start_dt and ps_end_dt):
        ps_start_dt, ps_end_dt = freeze_window(PULL_DATE_RANGE_DAYS)

    LOGGER.info(
        "Vuln scan pull window | run_id=%s | start=%s | end=%s",
        run_id,
        ps_start_dt,
        ps_end_dt,
    )

    sqs, ingest_queue_url = _get_ingest_queue(event.get("SERVICE_QUEUE_URL"))

    org_map_serialized = {
        acronym: str(org_uuid) for acronym, org_uuid in org_id_map.items()
    }

    total_rows = 0
    total_messages = 0
    total_bytes = 0
    page = 0
    part = 0

    try:
        wait_started_at = monotonic()
        for chunk in fetch_in_chunks_keyset_frozen_bulk(
            table="cyber_insights_prd.cyhy_silver.vuln_scans",
            time_col="time",
            start_dt=ps_start_dt,
            end_dt=ps_end_dt,
            chunk_size=CHUNK_SIZE,
            org_acronyms=org_acronyms,
        ):
            page += 1
            page_started_at = monotonic()
            page_messages = 0
            LOGGER.info(
                "Vuln scan page fetched | run_id=%s | orgs=%d | page=%d | "
                "row_count=%d | fetch_seconds=%.2f",
                run_id,
                len(org_acronyms),
                page,
                len(chunk),
                page_started_at - wait_started_at,
            )

            for message_rows in chunk_rows_by_size(chunk):
                part += 1
                page_messages += 1
                send_started_at = monotonic()
                body_bytes = send_rows_message(
                    sqs,
                    ingest_queue_url,
                    {
                        "run_id": run_id,
                        "scan_type": SCAN_TYPE,
                        "org_map": org_map_serialized,
                        "part": part,
                        "row_count": len(message_rows),
                        "rows": message_rows,
                    },
                )
                total_bytes += body_bytes
                LOGGER.info(
                    "Vuln scan message sent | run_id=%s | orgs=%d | part=%d | "
                    "rows=%d | bytes=%d | send_seconds=%.2f",
                    run_id,
                    len(org_acronyms),
                    part,
                    len(message_rows),
                    body_bytes,
                    monotonic() - send_started_at,
                )

            total_rows += len(chunk)
            total_messages += page_messages
            LOGGER.info(
                "Vuln scan page sent | run_id=%s | orgs=%d | page=%d | "
                "row_count=%d | message_count=%d | elapsed_seconds=%.2f",
                run_id,
                len(org_acronyms),
                page,
                len(chunk),
                page_messages,
                monotonic() - page_started_at,
            )
            wait_started_at = monotonic()
    except Exception:
        LOGGER.exception(
            "Vuln scan pull failed | run_id=%s | orgs=%d | page=%d | part=%d | "
            "rows_sent=%d",
            run_id,
            len(org_acronyms),
            page,
            part,
            total_rows,
        )
        raise

    if total_rows == 0:
        LOGGER.warning(
            "Vuln scan pull orgs returned no rows | run_id=%s | orgs=%d",
            run_id,
            len(org_acronyms),
        )

    LOGGER.info(
        "Vuln scan pull completed | run_id=%s | orgs=%d | pages=%d | messages=%d | "
        "total_rows=%d | total_bytes=%d | total_elapsed_seconds=%.2f",
        run_id,
        len(org_acronyms),
        page,
        total_messages,
        total_rows,
        total_bytes,
        monotonic() - started_at,
    )


def handler(event):
    """Worker entry point: one batch of organizations per invocation."""
    event = dict(event or {})
    event["run_id"] = get_run_id(event)
    main(event)
    return {"statusCode": 200, "body": "Success"}

"""Shared utilities for Databricks pull scan tasks."""

# Standard Python Libraries
from datetime import datetime, timezone
import json
import logging
import os
from typing import Any, Dict, List, Optional
import uuid

# Third-Party Libraries
import boto3
from botocore.session import Session as BotoCoreSession
from xfd_api.helpers.email import ensure_zscaler_cert_downloaded

LOGGER = logging.getLogger(__name__)

IS_DMZ = os.getenv("IS_DMZ", "0") == "1"
SQS_MAX_BYTES = 1_048_576
MAX_MESSAGE_BYTES = 750_000


def json_default(value):
    """Serialize types json can't handle natively."""
    return str(value)


def get_run_id(event: dict) -> str:
    """Return an event-provided run ID, or generate one."""
    return str(
        event.get("run_id")
        or event.get("message_id")
        or event.get("request_id")
        or uuid.uuid4()
    )


def normalize_dt(value, name: str, run_id: str):
    """Normalize a timestamp or ISO string to an aware UTC datetime, or None."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    if isinstance(value, str):
        return datetime.fromisoformat(value).astimezone(timezone.utc)
    return value


def chunk_rows_by_size(rows, max_bytes: int = MAX_MESSAGE_BYTES):
    """Yield batches of rows whose JSON size stays under max_bytes."""
    batch: List[Any] = []
    batch_bytes = 2  # enclosing "[" and "]"

    for row in rows:
        row_bytes = len(json.dumps(row, default=json_default).encode("utf-8")) + 1

        if batch and batch_bytes + row_bytes > max_bytes:
            yield batch
            batch = []
            batch_bytes = 2

        if not batch and row_bytes + 2 > max_bytes:
            LOGGER.warning(
                "Single row exceeds max message size | row_bytes=%d | max_bytes=%d",
                row_bytes,
                max_bytes,
            )

        batch.append(row)
        batch_bytes += row_bytes

    if batch:
        yield batch


def ingest_queue_name(
    pull_scan_name: str, ingest_scan_name: str, service_queue_url: str
) -> str:
    """Derive the ingest queue name from the pull queue URL, falling back to STAGE env var."""
    name = (service_queue_url or "").rstrip("/").rsplit("/", 1)[-1]
    suffix = f"{pull_scan_name}-queue"
    if name.endswith(suffix):
        return name[: -len(suffix)] + f"{ingest_scan_name}-queue"
    return f"{os.getenv('STAGE')}-{ingest_scan_name}-queue"


def get_or_create_queue(
    queue_name: str,
    max_message_size: int = SQS_MAX_BYTES,
    visibility_timeout: int = 1800,
):
    """Return (sqs_client, queue_url), creating the queue if it doesn't exist."""
    base_queue_url = (os.getenv("QUEUE_URL") or "").rstrip("/")
    is_local = os.getenv("IS_LOCAL")

    if not IS_DMZ:
        session = BotoCoreSession()
        session.set_config_variable("ca_bundle", ensure_zscaler_cert_downloaded())

    sqs = boto3.client(
        "sqs",
        region_name=os.getenv("AWS_REGION", "us-east-1"),
        endpoint_url=base_queue_url if is_local else None,
    )
    response = sqs.create_queue(
        QueueName=queue_name,
        Attributes={
            "VisibilityTimeout": str(visibility_timeout),
            "MaximumMessageSize": str(max_message_size),
            "MessageRetentionPeriod": "604800",
        },
    )
    queue_url = response["QueueUrl"]
    LOGGER.info("Ingest queue ready | name=%s | url=%s", queue_name, queue_url)
    return sqs, queue_url


def resolve_org_id_map(
    orgs_raw: List[Dict[str, Any]], run_id: str, scan_label: str
) -> Optional[Dict[str, Any]]:
    """Look up each org by ID and return {acronym: uuid}, or None if all were skipped."""
    # Import here to avoid circular imports at module load time
    # Third-Party Libraries
    from xfd_mini_dl.models import (  # pylint: disable=import-outside-toplevel
        Organization,
    )

    org_id_map: Dict[str, Any] = {}
    for org_entry in orgs_raw:
        org = Organization.objects.filter(id=org_entry.get("id")).first()
        if not org or not org.acronym:
            LOGGER.warning(
                "%s skipping org: not found or no acronym | run_id=%s | "
                "org_id=%s | org_name=%s",
                scan_label,
                run_id,
                org_entry.get("id"),
                org_entry.get("name"),
            )
            continue
        org_id_map[org.acronym] = org.id

    if not org_id_map:
        LOGGER.warning(
            "%s: all orgs skipped | run_id=%s | org_count=%d",
            scan_label,
            run_id,
            len(orgs_raw),
        )
        return None

    LOGGER.info(
        "%s orgs resolved | run_id=%s | resolved=%d | skipped=%d",
        scan_label,
        run_id,
        len(org_id_map),
        len(orgs_raw) - len(org_id_map),
    )
    return org_id_map


def send_rows_message(sqs, queue_url: str, message: dict) -> int:
    """Send one ingest message; return body size in bytes."""
    body = json.dumps(message, default=json_default)
    body_bytes = len(body.encode("utf-8"))
    if body_bytes > SQS_MAX_BYTES:
        raise ValueError(
            f"Message body {body_bytes} bytes exceeds SQS limit "
            f"(run_id={message.get('run_id')}, part={message.get('part')})"
        )
    sqs.send_message(QueueUrl=queue_url, MessageBody=body)
    return body_bytes

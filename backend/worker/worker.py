"""Worker controller."""
# Standard Python Libraries
import importlib
import json
import logging
import os
import sys
import time

# Third-Party Libraries
import boto3
import django

# Initialize Django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "xfd_django.settings")
os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = "true"
django.setup()

# Third-Party Libraries
# Django-Dependant Imports
from django.db import close_old_connections
from xfd_api.helpers.email import ensure_zscaler_cert_downloaded
from xfd_api.schema_models.scan import SCAN_SCHEMA
from xfd_api.tasks.helpers.log_scan_result import log_scan_result
from xfd_api.tasks.shodan import FatalScanError
from xfd_django.helpers.log_helpers import install_log_context

# Setup logging
LOGGER = logging.getLogger(__name__)

# ElasticMQ/SQS Configuration
QUEUE_URL = os.getenv("SERVICE_QUEUE_URL")
if not QUEUE_URL:
    LOGGER.error("QUEUE_URL environment variable is not set. Exiting.")
    sys.exit(1)

# Detect if using ElasticMQ (local) or AWS SQS (prod)
USE_ELASTICMQ = "elasticmq" in QUEUE_URL or "localhost" in QUEUE_URL

# Set correct SQS client configuration
sqs = boto3.client(
    "sqs",
    region_name=os.getenv("AWS_REGION", "us-east-1"),
    endpoint_url=QUEUE_URL if USE_ELASTICMQ else None,
)


def get_message(queue_url):
    """Retrieve a message from the queue (ElasticMQ or AWS SQS)."""
    try:
        response = sqs.receive_message(
            QueueUrl=queue_url,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=5,
            AttributeNames=["ApproximateReceiveCount"],
        )
        messages = response.get("Messages", [])
        return messages[0] if messages else None
    except Exception as e:
        LOGGER.error("Error retrieving message: %s", e)
        return None


def delete_message(queue_url, receipt_handle):
    """Delete a processed message from the queue."""
    try:
        sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=receipt_handle)
    except Exception as e:
        LOGGER.error("Error deleting message: %s", e)


def process_message(message_data):
    """Extract and process the message data."""
    try:
        return json.loads(message_data.get("Body", "{}"))
    except Exception:
        LOGGER.error("Error processing message data.")
        return {"org": message_data.get("Body")}


def run_queue_consumer(scan_fn, command_options, queue_url, log_context):
    """Pass each queue message to the handler; exit after the idle timeout."""
    idle_timeout = int(os.getenv("QUEUE_CONSUMER_IDLE_TIMEOUT_SECONDS", "3600"))
    last_message_at = time.monotonic()
    processed = 0
    failed = 0

    LOGGER.info(
        "Queue consumer started | queue=%s | idle_timeout_seconds=%d",
        queue_url,
        idle_timeout,
    )

    while True:
        log_context.update(organization_name=None, organization_id=None)

        poll_started_at = time.monotonic()
        message_data = get_message(queue_url)
        if not message_data:
            # Instant return means the receive failed (e.g. no queue yet)
            if time.monotonic() - poll_started_at < 1:
                time.sleep(5)
            idle_seconds = time.monotonic() - last_message_at
            if idle_seconds >= idle_timeout:
                LOGGER.info(
                    "Queue consumer idle timeout reached | idle_seconds=%.0f | "
                    "processed=%d | failed=%d",
                    idle_seconds,
                    processed,
                    failed,
                )
                return
            continue

        last_message_at = time.monotonic()
        message = process_message(message_data)
        org_id = message.get("org_id")
        log_context.update(
            organization_name=message.get("org_acronym"), organization_id=org_id
        )

        task_options = dict(command_options)
        task_options.update(message)

        try:
            # Drop connections closed while idle
            close_old_connections()

            # No log_scan_result: one row per message is too noisy
            scan_fn(task_options)

            receipt_handle = message_data.get("ReceiptHandle")
            if receipt_handle:
                delete_message(queue_url, receipt_handle)
            else:
                LOGGER.warning("No ReceiptHandle found; cannot delete message.")
            processed += 1
            LOGGER.info(
                "Queue message processed and deleted | message_id=%s | "
                "receive_count=%s | processed_total=%d",
                message_data.get("MessageId"),
                (message_data.get("Attributes") or {}).get("ApproximateReceiveCount"),
                processed,
            )

        except FatalScanError as e:
            LOGGER.critical("Fatal scan error: %s", e)
            LOGGER.critical("Stopping worker; leaving messages in queue")
            sys.exit(1)

        except Exception:
            failed += 1
            LOGGER.exception(
                "Error processing queue message; leaving it for redelivery | "
                "message_id=%s | receive_count=%s",
                message_data.get("MessageId"),
                (message_data.get("Attributes") or {}).get("ApproximateReceiveCount"),
            )


def main():
    """Worker loop."""
    is_dmz = os.getenv("IS_DMZ")
    if str(is_dmz).lower() not in {"true", "1"}:
        zscaler_cert = ensure_zscaler_cert_downloaded()

        combined_bundle_path = "/tmp/combined-ca-bundle.pem"  # nosec B108
        try:
            # Third-Party Libraries
            import certifi

            with open(combined_bundle_path, "w", encoding="utf-8") as out:
                with open(certifi.where(), encoding="utf-8") as f:
                    out.write(f.read())
                with open(zscaler_cert, encoding="utf-8") as f:
                    out.write(f.read())
        except Exception:
            LOGGER.exception(
                "Failed to build combined CA bundle; falling back to zscaler_cert alone."
            )
            combined_bundle_path = zscaler_cert

        os.environ["AWS_CA_BUNDLE"] = "/etc/ssl/certs/ca-certificates.crt"
        os.environ["REQUESTS_CA_BUNDLE"] = combined_bundle_path
        os.environ["SSL_CERT_FILE"] = combined_bundle_path
        LOGGER.info("Set Zscaler cert environment variables for outbound TLS.")
    else:
        # If not set, ensure these are not set so traffic is direct
        os.environ["AWS_CA_BUNDLE"] = "/etc/ssl/certs/ca-certificates.crt"
        os.environ.pop("REQUESTS_CA_BUNDLE", None)
        os.environ.pop("SSL_CERT_FILE", None)
        LOGGER.info("DMZ mode enabled. Skipping Zscaler cert injection.")

    try:
        command_options = json.loads(os.getenv("CROSSFEED_COMMAND_OPTIONS", "{}"))
    except Exception:
        LOGGER.error("Error loading command options.")
        command_options = {}

    LOGGER.info("Base command options: %s", command_options)
    scan_name = command_options.get("scanName", "test")
    scan_schema = SCAN_SCHEMA.get(scan_name)
    if not scan_schema:
        LOGGER.error("No schema found for scan name: %s", scan_name)
        raise ValueError

    # Stamp scan context onto every log record from the worker and its tasks.
    # Attached to handlers (not a LoggerAdapter) so task-module loggers get it too.
    scan_id = command_options.get("scanId")
    log_context = install_log_context(
        scan_name=scan_name,
        scan_id=scan_id,
        is_global=scan_schema.global_scan,
    )
    LOGGER.info("Executing scan %s with ID %s", scan_name, scan_id)

    try:
        task_module = importlib.import_module("xfd_api.tasks.{}".format(scan_name))
        scan_fn = getattr(task_module, "handler", None)
        if not callable(scan_fn):
            raise ValueError(
                "No handler function found for scan name: {}".format(scan_name)
            )
    except ModuleNotFoundError:
        LOGGER.exception("No task handler found for scan name: %s", scan_name)
        raise ValueError

    # Checked before global_scan, which consumers also set
    if getattr(scan_schema, "queue_consumer", False):
        consumer_queue_url = command_options.get("SERVICE_QUEUE_URL")
        if not consumer_queue_url:
            LOGGER.error("SERVICE_QUEUE_URL not set in command options. Exiting.")
            sys.exit(1)
        if os.getenv("IS_LOCAL"):
            consumer_queue_url = (
                "http://localhost:9324/000000000000/{}-{}-queue".format(
                    "dev", scan_name
                )
            )
        run_queue_consumer(scan_fn, command_options, consumer_queue_url, log_context)
        sys.exit(0)

    # If global_scan, run the scan one time and exit without queue polling.
    if getattr(scan_schema, "global_scan", False):
        LOGGER.info("Global scan detected. Running scan once without queue polling.")
        scan_fn(command_options)
        sys.exit(0)

    SERVICE_QUEUE_URL = command_options.get("SERVICE_QUEUE_URL")
    if not SERVICE_QUEUE_URL:
        LOGGER.error("SERVICE_QUEUE_URL not set in command options. Exiting.")
        sys.exit(1)

    is_local = os.getenv("IS_LOCAL")
    full_queue_path_name = (
        "http://localhost:9324/000000000000/{}-{}-queue".format("dev", scan_name)
        if is_local
        else SERVICE_QUEUE_URL
    )
    LOGGER.info("Polling queue: %s", full_queue_path_name)

    # ------------------------------------------
    # Special batching logic for vulnScanningSync
    # ------------------------------------------
    if scan_name == "vulnScanningSync":
        batch_size = int(os.getenv("VULN_BATCH_SIZE", "200"))
        LOGGER.info(
            "Bulk mode enabled for vulnScanningSync (batch size=%d)", batch_size
        )

        while True:
            org_batch = []
            receipt_handles = []

            # Pull up to batch_size orgs
            while len(org_batch) < batch_size:
                try:
                    response = sqs.receive_message(
                        QueueUrl=full_queue_path_name,
                        MaxNumberOfMessages=10,  # SQS hard API cap
                        WaitTimeSeconds=3,
                    )
                    messages = response.get("Messages", [])
                    if not messages:
                        break  # queue temporarily empty

                    for msg in messages:
                        data = process_message(msg)
                        org = data.get("org")
                        org_id = data.get("id")
                        if org and org_id:
                            org_batch.append({"org": org, "id": org_id})
                            receipt_handles.append(msg["ReceiptHandle"])
                        if len(org_batch) >= batch_size:
                            break
                except Exception as e:
                    LOGGER.error("Error pulling batch from queue: %s", e)
                    break

            # Stop loop if no messages left at all
            if not org_batch:
                # Wait and double-check before exiting, in case of delayed visibility
                LOGGER.info("Queue appears empty. Double-checking before exit...")
                time.sleep(5)

                response = sqs.receive_message(
                    QueueUrl=full_queue_path_name,
                    MaxNumberOfMessages=1,
                    WaitTimeSeconds=5,
                )
                if not response.get("Messages"):
                    LOGGER.info(
                        "Confirmed queue is empty. Exiting vulnScanningSync worker."
                    )
                    break
                else:
                    LOGGER.info("Queue had more messages, continuing drain loop.")
                    continue

            LOGGER.info(
                "Fetched %d orgs from queue for vulnScanningSync.", len(org_batch)
            )

            # Combine orgs into one task payload
            task_options = dict(command_options)
            task_options.update({"org_list": org_batch})

            try:
                result = scan_fn(task_options)
                http_status = (
                    result.get("status_code") if isinstance(result, dict) else None
                )
                message_body = (
                    result.get("body") if isinstance(result, dict) else str(result)
                )

                for org in org_batch:
                    log_scan_result(
                        scan_id=task_options.get("scanId"),
                        organization_id=org["id"],
                        http_status=http_status,
                        message=message_body,
                    )

                # Delete all processed messages
                for rh in receipt_handles:
                    delete_message(full_queue_path_name, rh)

            except Exception as e:
                LOGGER.exception("Error running vulnScanningSync batch: %s", e)

            # Optional: short cool down between batches to reduce Databricks contention
            time.sleep(2)

        LOGGER.info("Completed vulnScanningSync worker loop.")
        return

    while True:
        # Clear the previous organization so queue-level logs (SQS errors,
        # malformed messages, "no more messages") aren't tagged with it.
        log_context.update(organization_name=None, organization_id=None)

        message_data = get_message(full_queue_path_name)
        if not message_data:
            LOGGER.info("No more messages in the queue.")
            break

        message = process_message(message_data)

        # Support batch format {"orgs": [{name, id}, ...]} and legacy {"org": name, "id": id}
        orgs = message.get("orgs")
        if orgs:
            log_context.update(
                organization_name=f"[{len(orgs)} orgs]", organization_id=None
            )
            LOGGER.info("Processing org batch | count=%d", len(orgs))
            task_options = dict(command_options)
            task_options.update(message)
            org_id_for_log = None
        else:
            org = message.get("org")
            org_id = message.get("id")
            if not org:
                LOGGER.error("Invalid message format. Skipping.")
                continue
            log_context.update(organization_name=org, organization_id=org_id)
            LOGGER.info("Processing organization: %s", org)
            task_options = dict(command_options)
            task_options.update(
                {
                    "organizationName": org,
                    "organizationId": org_id,
                    "organizations": [],
                }
            )
            org_id_for_log = org_id

        try:
            result = scan_fn(task_options)

            # Log returned http status and message body
            if isinstance(result, dict):
                http_status = result.get("status_code") or result.get("statusCode")
                message_body = result.get("body")
            else:
                http_status = None
                message_body = str(result)

            if org_id_for_log is not None:
                log_scan_result(
                    scan_id=task_options.get("scanId"),
                    organization_id=org_id_for_log,
                    http_status=http_status,
                    message=message_body,
                )
            # Delete message after processing
            receipt_handle = message_data.get("ReceiptHandle")
            if receipt_handle:
                delete_message(full_queue_path_name, receipt_handle)
            else:
                LOGGER.warning("No ReceiptHandle found; cannot delete message.")

        except FatalScanError as e:
            # Fatal Scan error such as invalid API key. Stop Fargate instead of continuing
            LOGGER.critical("Fatal scan error: %s", e)
            LOGGER.critical("Stopping worker; leaving messages in queue")
            sys.exit(1)

        except Exception as e:
            LOGGER.error("Error processing org batch: %s", e)
        time.sleep(1)


if __name__ == "__main__":
    main()

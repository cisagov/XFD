"""Scheduler method containing AWS Lambda handler."""

# Standard Python Libraries
import json
import logging
import os

# Third-Party Libraries
import boto3
from botocore.session import Session as BotoCoreSession
import django
from django.utils import timezone

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "xfd_django.settings")
os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = "true"
django.setup()

# Third-Party Libraries
from xfd_api.helpers.email import ensure_zscaler_cert_downloaded
from xfd_api.helpers.getScanOrganizations import get_scan_organizations
from xfd_api.schema_models.scan import DATABRICKS_SCANS, SCAN_SCHEMA
from xfd_api.tasks.scanExecution import handler as scan_execution_handler

# Import Django models and helper functions
from xfd_mini_dl.models import Organization, Scan, ScanTask

IS_DMZ = os.getenv("IS_DMZ", "0") == "1"
LOGGER = logging.getLogger("xfd_api.tasks.scheduler")
LARGE_MESSAGE_SCANS = ["port_scan_pull", "ticket_pull", "vuln_scan_pull", "cve_pull"]
# Number of orgs per pull message; each message triggers one Databricks query
PULL_ORG_BATCH_SIZE = int(os.getenv("PULL_ORG_BATCH_SIZE", "10"))


def safe_parse_arguments(arg_str):
    """
    Safely parse scan arguments from a string to a Python dict.

    Handles incorrectly formatted single-quote JSON strings.
    """
    if isinstance(arg_str, dict):
        return arg_str

    if not arg_str:
        return {}

    try:
        return json.loads(arg_str)
    except json.JSONDecodeError as e:
        # Detect the specific single-quote format issue
        if "Expecting property name enclosed in double quotes" in str(e):
            try:
                fixed = arg_str.replace("'", '"')
                return json.loads(fixed)
            except Exception as inner_e:
                LOGGER.error(f"Failed to recover JSON after quote fix: {inner_e}")
                return {}
        else:
            LOGGER.error(f"Failed to parse scan arguments: {e}")
            return {}


class Scheduler:
    """Scheduler for executing scans by managing ScanTask records and invoking execution."""

    def __init__(self):
        """Initialize."""
        self.scans = []
        self.organizations = []

    def initialize(self, scans, organizations):
        """Initialize the scheduler with scans and organizations."""
        self.scans = scans
        self.organizations = organizations

    def launch_scan_execution(self, scan):  # pylint: disable=R0915
        """Prepare and send scan execution request."""
        LOGGER.info("Checking scan: %s", scan.name)
        # If global scan, ignore queue and start 1 concurrent task
        scan_schema = SCAN_SCHEMA.get(scan.name, {})
        global_scan = getattr(scan_schema, "global_scan", False)
        if global_scan:
            if not self.should_run_scan(scan):
                LOGGER.info(
                    "Skipping global scan execution due to recent activity or constraints."
                )
                return
            # Now pass organizations to scanExecution
            event_payload = {
                "scanId": str(scan.id),
                "scanType": scan.name,
                "desiredCount": 1,
                "organizations": [],
            }
            try:
                response = scan_execution_handler(event_payload, None)
                LOGGER.info("scanExecution handler response: %s", response)

                # Set manual_run_pending to False since scan is now launched
                scan.manual_run_pending = False
                scan.last_run = timezone.now()
                scan.save()
                LOGGER.info("Updated scan: manual_run_pending set to False")

                if scan.name in DATABRICKS_SCANS:
                    self.launch_ingest_scan(scan)

            except Exception as e:
                LOGGER.error("Error invoking scanExecution: %s", e)

            return

        # Get organizations to run on
        orgs = get_scan_organizations(scan) if scan.is_granular else self.organizations
        filtered_orgs = [org for org in orgs if self.should_run_scan(scan, org)]

        if not filtered_orgs:
            LOGGER.info(
                "Skipping scan execution for %s - No organizations to run on.",
                scan.name,
            )
            return

        # Prepare scan specific queue
        queue_name = "{}-{}-queue".format(os.getenv("STAGE"), scan.name)
        base_queue_url = os.getenv("QUEUE_URL").rstrip("/")
        is_local = os.getenv("IS_LOCAL")

        if not IS_DMZ:
            session = BotoCoreSession()
            session.set_config_variable("ca_bundle", ensure_zscaler_cert_downloaded())
        sqs = boto3.client(
            "sqs",
            region_name=os.getenv("AWS_REGION", "us-east-1"),
            endpoint_url=base_queue_url if is_local else None,
        )
        # Create or get queue
        response = sqs.create_queue(
            QueueName=queue_name,
            Attributes={
                "VisibilityTimeout": "18000",
                "MaximumMessageSize": "262144"
                if scan.name not in LARGE_MESSAGE_SCANS
                else "1048576",  # Maximum message size in bytes
                "MessageRetentionPeriod": "604800",
            },
        )
        queue_url = response["QueueUrl"]

        # Check queue URL
        LOGGER.info("Queue URL: %s", queue_url)

        # Each SQS message carries PULL_ORG_BATCH_SIZE orgs (one Databricks query per message)
        _sqs_send_limit = 10  # SQS send_message_batch API cap
        org_msg_batches = [
            filtered_orgs[i : i + PULL_ORG_BATCH_SIZE]
            for i in range(0, len(filtered_orgs), PULL_ORG_BATCH_SIZE)
        ]

        for i in range(0, len(org_msg_batches), _sqs_send_limit):
            entries = [
                {
                    "Id": str(j),
                    "MessageBody": json.dumps(
                        {
                            "orgs": [
                                {"name": org.name, "id": str(org.id)} for org in batch
                            ]
                        }
                    ),
                }
                for j, batch in enumerate(org_msg_batches[i : i + _sqs_send_limit])
            ]

            try:
                resp = sqs.send_message_batch(QueueUrl=queue_url, Entries=entries)

                # Handle any failed messages
                for failure in resp.get("Failed", []):
                    LOGGER.warning(
                        "Failed to send message %s: %s",
                        failure["Id"],
                        failure["Message"],
                    )
            except Exception as e:
                LOGGER.error("Error sending message batch: %s", e)

        LOGGER.info(
            "Org queue populated | scan=%s | queue=%s | org_count=%d",
            scan.name,
            queue_url,
            len(filtered_orgs),
        )

        # Parse arguments from JSON string to dict
        args = {}
        if scan.arguments:
            try:
                args = safe_parse_arguments(
                    scan.arguments
                )  # convert JSON string -> dict
            except Exception as e:
                LOGGER.error("Failed to parse scan arguments: %s", e)
                args = {}

        LOGGER.info("Scheduler parsed arguments for scan %s: %s", scan.name, args)
        # Now pass organizations to scanExecution
        event_payload = {
            "scanId": str(scan.id),
            "scanType": scan.name,
            "desiredCount": scan.concurrent_tasks,
            "organizations": list(filtered_orgs),
            "arguments": args,
        }
        try:
            response = scan_execution_handler(event_payload, None)
            LOGGER.info("scanExecution handler response: %s", response)

            # Set manual_run_pending to False since scan is now launched
            scan.manual_run_pending = False
            scan.last_run = timezone.now()
            scan.total_orgs = len(filtered_orgs)
            scan.save()
            LOGGER.info("Updated scan: manual_run_pending set to False")

            if scan.name in DATABRICKS_SCANS:
                self.launch_ingest_scan(scan)

        except Exception as e:
            LOGGER.error("Error invoking scanExecution: %s", e)

    def launch_ingest_scan(self, pull_scan):
        """Start the ingest scan paired with a Databricks pull scan."""
        ingest_name = DATABRICKS_SCANS[pull_scan.name]
        ingest_scan = Scan.objects.filter(name=ingest_name).first()
        if not ingest_scan:
            LOGGER.warning(
                "No Scan row named %s; ingest not started for %s. "
                "Create it to process the queued rows.",
                ingest_name,
                pull_scan.name,
            )
            return
        if not ingest_scan.concurrent_tasks:
            LOGGER.warning(
                "Scan %s has concurrent_tasks=0; ingest not started for %s.",
                ingest_name,
                pull_scan.name,
            )
            return

        event_payload = {
            "scanId": str(ingest_scan.id),
            "scanType": ingest_name,
            "desiredCount": ingest_scan.concurrent_tasks,
            "organizations": [],
            "arguments": {},
        }
        try:
            response = scan_execution_handler(event_payload, None)
            LOGGER.info(
                "Ingest scan %s started for %s: %s",
                ingest_name,
                pull_scan.name,
                response,
            )
            ingest_scan.last_run = timezone.now()
            ingest_scan.save()
        except Exception as e:
            LOGGER.error("Error starting ingest scan %s: %s", ingest_name, e)

    def should_run_scan(self, scan, organization=None):
        """
        Determine whether the scan should run for a given organization.

        This method uses several criteria:
         1. If manual_run_pending is set, always run.
         2. Check if enough time has passed since the scan last ran (using scan.last_run and frequency).
         3. Check for currently running or recently finished scan tasks.
        """
        scan_schema = SCAN_SCHEMA.get(scan.name, {})
        is_passive = getattr(scan_schema, "is_passive", False)
        global_scan = getattr(scan_schema, "global_scan", False)

        # Don't run non-passive scans on passive organizations.
        if organization and organization.is_passive and not is_passive:
            return False

        # Always run scans that have manual_run_pending set to True.
        if scan.manual_run_pending:
            return True

        # Check if the scan has run recently based on its last_run timestamp.
        if scan.last_run:
            if timezone.is_naive(scan.last_run):
                scan.last_run = timezone.make_aware(
                    scan.last_run, timezone.get_current_timezone()
                )
            if (timezone.now() - scan.last_run).total_seconds() < scan.frequency:
                return False

        def filter_scan_tasks(tasks):
            if global_scan:
                return tasks.filter(scan=scan)
            return tasks.filter(scan=scan).filter(
                organizations=organization
            ) | tasks.filter(organizations__id=organization.id)

        last_running_scan_task = filter_scan_tasks(
            ScanTask.objects.filter(
                status__in=["created", "queued", "requested", "started"]
            ).order_by("-created_at")
        ).first()
        if last_running_scan_task:
            return False

        if scan.is_single_scan:
            return False

        return True

    def run(self):
        """Execute scans based on their configurations."""
        ingest_scan_names = set(DATABRICKS_SCANS.values())
        for scan in self.scans:
            # Launched by their pull scan
            if scan.name in ingest_scan_names:
                continue
            if getattr(scan, "concurrent_tasks", 0):
                self.launch_scan_execution(scan)


# -----------------------------------------------------------------------------
# Lambda Handler
# -----------------------------------------------------------------------------
def handler(event, context):
    """Handle invoking the scheduler to run scans."""
    LOGGER.info("Running scheduler...")

    scan_ids = event.get("scanIds", [])
    if "scanId" in event:
        scan_ids.append(event["scanId"])

    org_ids = event.get("organizationIds", [])

    # Fetch scans based on scan_ids if provided. Else, get all scans.
    if scan_ids:
        scans = Scan.objects.filter(id__in=scan_ids).prefetch_related(
            "organizations", "tags"
        )
    else:
        scans = Scan.objects.all().prefetch_related("organizations", "tags")

    # Fetch organizations based on org_ids if provided; otherwise, all organizations.
    if org_ids:
        organizations = Organization.objects.filter(id__in=org_ids)
    else:
        organizations = Organization.objects.all()

    scheduler = Scheduler()
    scheduler.initialize(scans, organizations)
    scheduler.run()

    LOGGER.info("Finished running scheduler.")

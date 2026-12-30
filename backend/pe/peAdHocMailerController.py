"""Ad-hoc mailer controller Lambda.

Starts a Fargate task (or local Docker container) running pe-adhoc-mailer,
which downloads email content from S3 and sends it to org POCs via SES.

Unlike peMailerController, there is no reportDate -- jobs are identified by
a jobId that corresponds to an S3 prefix the operator prepopulated:

    ad-hoc-mailer/{jobId}/manifest.json        (subject + body)
    ad-hoc-mailer/{jobId}/attachments/*.pdf    (zero or more attachments)

Event payload:
    {
        "jobId":      "2026-12-15-security-advisory",
        "orgs":       "ORG1,ORG2"  (or "all"),
        "summaryTo":  "person@example.com",   (optional)
        "testEmails": "test@example.com",      (optional)
        "local":      false
    }
"""

# Standard Python Libraries
import hashlib
import json
import logging
import os
from typing import Any, Dict, List, Union

# Third-Party Libraries
import boto3
from pe.peScanController import (  # pylint: disable=import-error
    is_local_mode,
    local_worker_dev_mount,
)

LOGGER = logging.getLogger()
LOGGER.setLevel(logging.INFO)


def _resolve_orgs_arg(orgs: Union[str, List[str]]) -> str:
    if isinstance(orgs, str):
        value = orgs.strip()
        if not value:
            raise ValueError("orgs is required")
        return value
    if isinstance(orgs, list):
        if not all(isinstance(item, str) for item in orgs):
            raise ValueError("orgs list items must be strings")
        items = [item.strip() for item in orgs if item.strip()]
        if not items:
            raise ValueError("orgs is required")
        return ",".join(items)
    raise ValueError("orgs must be a non-empty string or list of strings")


def start_fargate_ad_hoc_task(
    job_id: str,
    orgs_arg: str,
    *,
    summary_to: str = "",
    test_emails: str = "",
) -> int:
    """Start an ECS Fargate task running pe-adhoc-mailer."""
    ecs_client = boto3.client("ecs")
    cluster = os.environ["PE_FARGATE_CLUSTER_NAME"]
    task_definition = os.environ["PE_FARGATE_TASK_DEFINITION_NAME"]
    security_group = os.environ["FARGATE_SG_ID"]
    subnet = os.environ["FARGATE_SUBNET_ID"]

    environment = [
        {"name": "AD_HOC_JOB_ID", "value": job_id},
        {"name": "AD_HOC_ORGS", "value": orgs_arg},
        {"name": "PE_LOG_TO_STDERR", "value": "true"},
    ]
    if summary_to:
        environment.append({"name": "AD_HOC_SUMMARY_TO", "value": summary_to})
    if test_emails:
        environment.append({"name": "AD_HOC_TEST_EMAILS", "value": test_emails})

    # Prevents duplicate task launches within 10 minutes for the same job.
    # Distinct test_emails produce a distinct token, so test runs with
    # different target addresses never block each other. Dry-run invocations
    # never reach this function.
    dedup_token = hashlib.md5(  # nosec B324 — not used for security
        f"{job_id}:{orgs_arg}:{test_emails}".encode(), usedforsecurity=False
    ).hexdigest()

    LOGGER.info("Starting Fargate ad-hoc mailer task job=%s orgs=%s", job_id, orgs_arg)
    response = ecs_client.run_task(
        cluster=cluster,
        taskDefinition=task_definition,
        networkConfiguration={
            "awsvpcConfiguration": {
                "assignPublicIp": "ENABLED",
                "securityGroups": [security_group],
                "subnets": [subnet],
            }
        },
        platformVersion="1.4.0",
        launchType="FARGATE",
        count=1,
        clientToken=dedup_token,
        overrides={
            "containerOverrides": [
                {
                    "name": "main",
                    "command": ["./worker/pe-adhoc-mailer-start.sh"],
                    "environment": environment,
                }
            ]
        },
    )
    failures = response.get("failures", [])
    if failures:
        raise RuntimeError("Failed to start ad-hoc mailer task: {}".format(failures))
    return len(response.get("tasks", []))


def start_local_docker_ad_hoc_task(
    job_id: str,
    orgs_arg: str,
    *,
    summary_to: str = "",
    test_emails: str = "",
) -> str:
    """Start a detached pe-worker container running pe-adhoc-mailer-start.sh locally."""
    # Third-Party Libraries
    import docker  # pylint: disable=import-outside-toplevel

    client = docker.from_env()
    container_name = "pe_adhoc_mailer_{:x}".format(int.from_bytes(os.urandom(4), "big"))

    environment = {
        "IS_LOCAL": "true",
        "DJANGO_SETTINGS_MODULE": "pe_reports_django.settings",
        "DJANGO_ALLOW_ASYNC_UNSAFE": "true",
        "AD_HOC_JOB_ID": job_id,
        "AD_HOC_ORGS": orgs_arg,
        "REPORTS_BUCKET_NAME": os.getenv("REPORTS_BUCKET_NAME", ""),
        "MAILER_ARN": os.getenv("MAILER_ARN", ""),
        "PE_LOG_TO_STDERR": "true",
        "PE_DB_PASSWORD_KEY": os.getenv("PE_DB_PASSWORD_KEY", ""),
        "DB_HOST": os.getenv("PE_DB_HOST", os.getenv("DB_HOST", "db")),
        "PE_DB_NAME": os.getenv("PE_DB_NAME", "pe"),
        "PE_DB_USERNAME": os.getenv("PE_DB_USERNAME", "pe"),
        "PE_DB_PASSWORD": os.getenv("PE_DB_PASSWORD", ""),
        # Always the in-container loopback -- deliberately not sourced from
        # the host's PE_API_URL, which commonly points elsewhere and would
        # silently break the in-container health check in pe-adhoc-mailer-start.sh.
        "PE_API_URL": "http://127.0.0.1:8000",
        "PE_API_KEY": os.getenv("PE_API_KEY", ""),
        "DATABASE_HOST": os.getenv("DATABASE_HOST", "db"),
        "DATABASE_NAME": os.getenv("DATABASE_NAME", ""),
        "DATABASE_USER": os.getenv("DATABASE_USER", ""),
        "DATABASE_PASSWORD": os.getenv("DATABASE_PASSWORD", ""),
    }
    if summary_to:
        environment["AD_HOC_SUMMARY_TO"] = summary_to
    if test_emails:
        environment["AD_HOC_TEST_EMAILS"] = test_emails

    for aws_var in (
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_DEFAULT_REGION",
        "AWS_REGION",
        "AWS_PROFILE",
    ):
        value = os.getenv(aws_var)
        if value:
            environment[aws_var] = value

    volumes: Dict[str, Dict[str, str]] = {}
    dev_mount = local_worker_dev_mount()
    if dev_mount:
        volumes.update(dev_mount)

    run_kwargs: Dict[str, Any] = {
        "image": "pe-worker",
        "name": container_name,
        "network": "backend",
        "environment": environment,
        "command": ["./worker/pe-adhoc-mailer-start.sh"],
        "detach": True,
        "mem_limit": os.getenv("PE_MAILER_MEM_LIMIT", "2g"),
    }
    if volumes:
        run_kwargs["volumes"] = volumes

    client.containers.run(**run_kwargs)
    LOGGER.info("Started local ad-hoc mailer container %s", container_name)
    return container_name


def run(event: Dict[str, Any]) -> Dict[str, Any]:
    """Start pe-adhoc-mailer on Fargate or local Docker."""
    job_id = event.get("jobId", "").strip()
    orgs = event.get("orgs")
    summary_to = event.get("summaryTo") or ""
    test_emails_raw = event.get("testEmails")
    local = is_local_mode(event)

    if not job_id:
        return {
            "statusCode": 400,
            "body": json.dumps({"error": "jobId is required"}),
        }
    if not isinstance(orgs, (str, list)):
        return {
            "statusCode": 400,
            "body": json.dumps(
                {"error": "orgs must be a non-empty string or list of strings"}
            ),
        }
    if not orgs:
        return {
            "statusCode": 400,
            "body": json.dumps({"error": "orgs is required"}),
        }
    # Distinguish "omitted" (real contacts) from "provided but blank" (mistake).
    if test_emails_raw is not None and not str(test_emails_raw).strip():
        return {
            "statusCode": 400,
            "body": json.dumps(
                {
                    "error": "testEmails must not be blank when provided; omit it to send to real org contacts"
                }
            ),
        }
    test_emails = test_emails_raw or ""

    try:
        orgs_arg = _resolve_orgs_arg(orgs)
    except ValueError as exc:
        return {"statusCode": 400, "body": json.dumps({"error": str(exc)})}

    if local:
        container_name = start_local_docker_ad_hoc_task(
            job_id, orgs_arg, summary_to=summary_to, test_emails=test_emails
        )
        body = {
            "message": "Ad-hoc mailer started",
            "jobId": job_id,
            "orgs": orgs_arg,
            "tasksStarted": 1,
            "local": True,
            "containerName": container_name,
        }
    else:
        started = start_fargate_ad_hoc_task(
            job_id, orgs_arg, summary_to=summary_to, test_emails=test_emails
        )
        body = {
            "message": "Ad-hoc mailer started",
            "jobId": job_id,
            "orgs": orgs_arg,
            "tasksStarted": started,
            "local": False,
        }

    return {"statusCode": 200, "body": json.dumps(body)}


def handler(event, context):
    """AWS Lambda entrypoint."""
    try:
        return run(event)
    except ValueError as exc:
        LOGGER.error("Validation error: %s", exc)
        return {"statusCode": 400, "body": json.dumps({"error": str(exc)})}
    except Exception as exc:
        LOGGER.exception("Unhandled error in ad-hoc mailer controller")
        return {"statusCode": 500, "body": json.dumps({"error": str(exc)})}

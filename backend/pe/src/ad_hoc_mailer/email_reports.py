"""Send ad-hoc emails to org POCs via SES.

Email content (subject, body, attachments) is read from S3 at a path
determined by the job ID, so operators can prepare and upload a mail job
without touching code.  Recipient lookup reuses the existing pe_mailer
contact-query logic against the cyhy_contacts / vw_orgs_contact_info view.

S3 layout (all keys under REPORTS_BUCKET_NAME):

    ad-hoc-mailer/{job_id}/manifest.json
        {
          "subject":   "...",
          "text_body": "...",   (optional)
          "html_body": "..."    (optional)
        }

    ad-hoc-mailer/{job_id}/attachments/<filename>
        Zero or more files; any type, any filename.

Usage:
    pe-adhoc-mailer JOB_ID [--orgs=ORG_LIST] [--summary-to=EMAILS]
                           [--test-emails=EMAILS] [--log-level=LEVEL]

Options:
  -h --help                Show this message.
  -v --version             Show version information.
  JOB_ID                   Identifier for this mail job. Must match a
                           manifest uploaded to S3 under
                           ad-hoc-mailer/{JOB_ID}/manifest.json.
  -o --orgs=ORG_LIST       Comma-separated cyhy_db_name values or "all".
                           [default: all]
  -s --summary-to=EMAILS   Comma-separated addresses for end-of-run summary.
  -t --test-emails=EMAILS  Comma-separated override addresses (skips contact
                           lookup; every org sends to these instead).
  -l --log-level=LEVEL     Log level. [default: info]
"""

# Standard Python Libraries
import datetime
import json
import logging
import os
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional

# Third-Party Libraries
from ad_hoc_mailer._version import __version__
from ad_hoc_mailer.ad_hoc_message import AdHocMessage
import boto3
from botocore.exceptions import ClientError
import docopt
from pe_mailer.db_query_mailer import get_org_contacts
from pe_mailer.email_reports import UnableToSendError, send_message
from pe_mailer.stats_message import StatsMessage
import pe_reports
from pe_source.data.db_query_source import connect, get_orgs
from schema import And, Schema, SchemaError, Use

LOGGER = logging.getLogger(__name__)
MAILER_ARN = os.environ.get("MAILER_ARN")
_S3_PREFIX = "ad-hoc-mailer"


def _resolve_orgs(orgs_arg: str) -> List[Dict[str, Any]]:
    """Return orgs matching orgs_arg, sorted by cyhy_db_name.

    "all" returns every report_on org; a comma-separated list returns exact
    matches (typos are warned about but do not abort the run).
    """
    pe_orgs = get_orgs() or []
    if orgs_arg == "all":
        selected = [o for o in pe_orgs if o.get("report_on")]
    else:
        requested = {p.strip() for p in orgs_arg.split(",") if p.strip()}
        selected = [o for o in pe_orgs if o.get("cyhy_db_name") in requested]
        matched = {o.get("cyhy_db_name") for o in selected}
        unmatched = requested - matched
        if unmatched:
            LOGGER.warning(
                "Requested org(s) not found (typo, or not in PE orgs?): %s",
                ", ".join(sorted(unmatched)),
            )
    return sorted(selected, key=lambda o: o.get("cyhy_db_name") or "")


def _download_manifest(
    s3_client, s3_bucket: str, job_id: str
) -> Optional[Dict[str, str]]:
    key = f"{_S3_PREFIX}/{job_id}/manifest.json"
    try:
        resp = s3_client.get_object(Bucket=s3_bucket, Key=key)
        return json.loads(resp["Body"].read())
    except (ClientError, ValueError):
        LOGGER.error(
            "Cannot download or parse manifest s3://%s/%s",
            s3_bucket,
            key,
            exc_info=True,
        )
        return None


def _download_attachments(
    s3_client, s3_bucket: str, job_id: str, tmp_dir: str
) -> List[str]:
    """Download all attachments for the job; raises ClientError on failure."""
    prefix = f"{_S3_PREFIX}/{job_id}/attachments/"
    local_paths: List[str] = []
    paginator = s3_client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=s3_bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            filename = os.path.basename(key)
            if not filename:
                continue
            local_path = os.path.join(tmp_dir, filename)
            s3_client.download_file(s3_bucket, key, local_path)
            LOGGER.info("Downloaded attachment: %s", filename)
            local_paths.append(local_path)
    return local_paths


def send_ad_hoc_emails(
    ses_client,
    s3_client,
    s3_bucket: str,
    job_id: str,
    orgs: List[Dict[str, Any]],
    to: Optional[List[str]],
) -> tuple:
    """Send the ad-hoc email to every org in orgs.

    Returns (stats_string_or_None, had_failures).
    """
    conn = connect()
    emails_sent = 0
    emails_failed = 0
    had_failures = False

    with tempfile.TemporaryDirectory(prefix="pe-adhoc-mailer-") as tmp_dir:
        manifest = _download_manifest(s3_client, s3_bucket, job_id)
        if not manifest:
            LOGGER.critical("No manifest found for job '%s'; aborting", job_id)
            if conn is not None:
                conn.close()
            return None, True

        subject = manifest.get("subject", "").strip()
        text_body = manifest.get("text_body", "")
        html_body = manifest.get("html_body", "")

        if not subject:
            LOGGER.critical(
                "Manifest for job '%s' is missing 'subject'; aborting", job_id
            )
            if conn is not None:
                conn.close()
            return None, True

        try:
            attachment_paths = _download_attachments(
                s3_client, s3_bucket, job_id, tmp_dir
            )
        except ClientError:
            LOGGER.error("Failed to retrieve attachments; aborting", exc_info=True)
            if conn is not None:
                conn.close()
            return None, True

        for org in orgs:
            cyhy_id = org.get("cyhy_db_name")
            if not cyhy_id:
                continue

            if to is not None:
                to_emails = to
            elif conn is not None:
                contact_dict = get_org_contacts(cyhy_id)
                to_emails = contact_dict["DISTRO"] or contact_dict["TECHNICAL"]
            else:
                to_emails = []

            if not to_emails:
                LOGGER.warning("No contacts found for %s; skipping", cyhy_id)
                emails_failed += 1
                had_failures = True
                continue

            message = AdHocMessage(
                to_emails,
                subject,
                text_body,
                html_body,
                attachment_paths=attachment_paths,
            )

            LOGGER.info("Sending to %s (%s)", cyhy_id, to_emails)
            try:
                send_message(ses_client, message)
                emails_sent += 1
            except (UnableToSendError, ClientError):
                LOGGER.error("Failed to send to %s", cyhy_id, exc_info=True)
                emails_failed += 1
                had_failures = True

    if conn is not None:
        conn.close()

    total = len(orgs)
    if total == 0:
        LOGGER.critical("No organizations found for the requested --orgs value")
        return None, True

    stats = (
        f"Ad-hoc job '{job_id}': {emails_sent}/{total} orgs emailed, "
        f"{emails_failed}/{total} failed."
    )
    LOGGER.info(stats)
    return stats, had_failures


def send_reports(
    job_id: str,
    orgs_arg: str,
    summary_to: Optional[str],
    test_emails: Optional[str],
) -> None:
    """Top-level orchestrator: assume MAILER_ARN role, create clients, send."""
    s3_bucket = os.environ.get("REPORTS_BUCKET_NAME")
    if not s3_bucket:
        LOGGER.critical("REPORTS_BUCKET_NAME is not set. Exiting.")
        sys.exit(1)

    if not MAILER_ARN:
        LOGGER.critical("MAILER_ARN is not set. Exiting.")
        sys.exit(1)

    sts_client = boto3.client("sts")
    assumed = sts_client.assume_role(
        RoleArn=MAILER_ARN, RoleSessionName="AdHocMailerSession"
    )
    creds = assumed["Credentials"]
    ses_client = boto3.client(
        "ses",
        aws_access_key_id=creds["AccessKeyId"],
        aws_secret_access_key=creds["SecretAccessKey"],
        aws_session_token=creds["SessionToken"],
    )
    s3_client = boto3.client("s3")

    orgs = _resolve_orgs(orgs_arg)
    to = (
        [e.strip() for e in test_emails.split(",") if e.strip()]
        if test_emails
        else None
    )

    stats, had_failures = send_ad_hoc_emails(
        ses_client, s3_client, s3_bucket, job_id, orgs, to
    )

    if summary_to and stats:
        try:
            send_message(
                ses_client,
                StatsMessage([e.strip() for e in summary_to.split(",")], stats),
            )
        except (UnableToSendError, ClientError):
            LOGGER.error("Unable to send summary email", exc_info=True)
    elif stats is None:
        LOGGER.warning("Nothing was emailed.")

    if had_failures:
        LOGGER.critical(
            "One or more orgs were not mailed this run; exiting with non-zero status"
        )
        sys.exit(1)


def main() -> None:
    """CLI entry point."""
    LOGGER.info("--- Ad-Hoc Mailer Starting ---")
    start_time = time.time()

    args: Dict[str, str] = docopt.docopt(__doc__, version=__version__)

    schema: Schema = Schema(
        {
            "--log-level": And(
                str,
                Use(str.lower),
                lambda n: n in ("debug", "info", "warning", "error", "critical"),
                error="Possible values for --log-level are debug, info, warning, error, and critical.",
            ),
            str: object,
        }
    )
    try:
        validated_args = schema.validate(args)
    except SchemaError as err:
        sys.stderr.write("{}\n".format(err))
        sys.exit(1)

    log_level: str = validated_args["--log-level"]
    logging.basicConfig(
        filename=pe_reports.CENTRAL_LOGGING_FILE,
        filemode="a",
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        datefmt="%m/%d/%Y %I:%M:%S",
        level=log_level.upper(),
    )
    if os.getenv("PE_LOG_TO_STDERR", "").lower() in {"1", "true", "yes"}:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
                datefmt="%m/%d/%Y %I:%M:%S",
            )
        )
        logging.getLogger().addHandler(handler)

    send_reports(
        validated_args["JOB_ID"],
        validated_args["--orgs"],
        validated_args["--summary-to"],
        validated_args["--test-emails"],
    )

    elapsed = str(datetime.timedelta(seconds=(time.time() - start_time)))
    LOGGER.info("Execution time: %s (H:M:S)", elapsed)
    LOGGER.info("--- Ad-Hoc Mailer Complete ---")
    logging.shutdown()


if __name__ == "__main__":
    main()

"""CLI for emailing WAS Bounced Email reports through AWS SES."""

# Standard Python Libraries
import argparse
import csv
from datetime import datetime, timedelta
from email.message import EmailMessage
import io
import json
import logging
import os
import sys
from typing import List, Optional
import uuid

# Third-Party Libraries
import psycopg2
from was_mailer.email_reports import send_message
from was_mailer.message import approved_analyst_recipients
from was_mailer.ses_client import create_ses_client

# First-Party Libraries
from was_reports.data.assignees import list_active_assignee_emails_from_db
from was_reports.utils.logging_config import configure_logging

# ----------------------------------------------------------------------
# Config & helpers
# ----------------------------------------------------------------------
DB_DSN = os.getenv("POSTGRES_DSN")
TABLE_NAME = "was_bounce_records"

LOGGER = logging.getLogger(__name__)


def _connect():
    """Return a new psycopg2 connection."""
    return psycopg2.connect(DB_DSN)


# ----------------------------------------------------------------------
# Bounce collector
# ----------------------------------------------------------------------
def _handle_bounce(event):
    """
    Parse the SNS bounce notification and persist each bounced recipient.

    Returns: {"status": "ok"} or {"status":"ignored"}
    """
    # 1. Parse SNS message (legacy + current format)

    if "Records" in event:  # legacy format
        msg = json.loads(event["Records"][0]["Sns"]["Message"])
    else:  # current format
        msg = event["Records"][0]["Sns"]["Message"]

    if msg.get("notificationType") != "Bounce":
        return {"status": "ignored"}

    bounce = msg.get("bounce", {})
    recipients = bounce.get("bouncedRecipients", [])
    if not recipients:
        return {"status": "ignored"}

    conn = _connect()
    try:
        with conn, conn.cursor() as cur:
            for r in recipients:
                INSERT_QUERY = (
                    "INSERT INTO {} "
                    "(bounce_id, bounce_date, email_address, timestamp, bounce_type, smtp_error) "
                    "VALUES (%s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (email_address, timestamp) DO NOTHING"
                ).format(TABLE_NAME)

                cur.execute(
                    INSERT_QUERY,
                    (
                        str(uuid.uuid4()),
                        datetime.utcnow().strftime("%Y-%m-%d"),
                        r["emailAddress"],
                        datetime.utcnow(),
                        bounce.get("bounceType", "Unknown"),
                        r.get("diagnosticCode"),
                    ),
                )
    finally:
        conn.close()
    return {"status": "ok"}


# ----------------------------------------------------------------------
# Build Bounced Email Message
# ----------------------------------------------------------------------
def build_bounced_email_message(
    target_date: str, csv_data: str, source_email: str, recipients: list[str]
) -> EmailMessage:
    """
    Build a bounce report email message following the same patterns as other reports.

    Args:
        target_date: Date string for the report (e.g., "2023-11-15")
        csv_data: CSV content of the bounce report
        source_email: Verified SES sender email address
        recipients: List of validated recipient emails

    Returns:
        bounce_message object ready for sending via send_message()
    """
    bounce_message = EmailMessage()
    bounce_message["From"] = source_email
    bounce_message["To"] = ", ".join(recipients)
    bounce_message["Subject"] = "Daily Bounce Report - {}".format(target_date)
    bounce_message.set_content(
        "Daily Bounce Report for {}\n\n{}".format(target_date, csv_data)
    )
    bounce_message.add_attachment(
        csv_data.encode("utf-8"),
        maintype="text",
        subtype="csv",
        filename="bounce_report_{}.csv".format(target_date),
    )

    return bounce_message


# ----------------------------------------------------------------------
# Bounce aggregator
# ----------------------------------------------------------------------
def _handle_aggregator(
    source_email: str,
    override_recipients: Optional[List[str]] = None,
    dry_run: bool = False,
    ses_client=None,
    target_date: Optional[str] = None,
) -> Optional[str]:
    """
    Triggered by a scheduled event.

    Pull bounces for ``target_date`` (YYYY-MM-DD).  If ``None``, defaults to yesterday.
    Then build CSV and email it via SES.
    """
    # 1. Resolve the date string
    if target_date is None:
        target_date = (datetime.utcnow() - timedelta(days=1)).strftime("%Y-%m-%d")
    else:
        try:
            datetime.strptime(target_date, "%Y-%m-%d")
        except ValueError:
            LOGGER.error("Invalid date format: %s", target_date)
            raise ValueError("Date must be YYYY-MM-DD")

    # 1. Get bounce data from database.
    conn = _connect()
    try:
        SELECT_QUERY = (
            "SELECT email_address, timestamp, bounce_type, smtp_error "
            "FROM {} WHERE bounce_date = %s"
        ).format(TABLE_NAME)

        with conn, conn.cursor() as cur:
            cur.execute(
                SELECT_QUERY,
                (target_date,),
            )
            rows = cur.fetchall()
    finally:
        conn.close()

    if not rows:
        LOGGER.info("No bounces for %s", target_date)
        return None

    # 2. Build CSV in memory
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["email", "timestamp", "bounce_type", "smtp_error"])
    for row in rows:
        writer.writerow(row)

    csv_data = buf.getvalue()

    # 3. Get the list of active assignee emails from database
    try:
        analyst_emails = list_active_assignee_emails_from_db()
    except Exception as e:
        LOGGER.error("Error fetching assignees: %s", str(e))
        return None

    if not analyst_emails:
        LOGGER.warning("No active assignee email addresses found")
        return None

    # 4. Validate and normalize the recipient list
    recipients = approved_analyst_recipients(
        analyst_emails if override_recipients is None else override_recipients
    )

    # 5. Set message
    message = build_bounced_email_message(
        target_date=target_date,
        csv_data=csv_data,
        source_email=source_email,
        recipients=recipients,
    )
    if dry_run:
        LOGGER.info(
            "Dry run enabled; Bounced Email Report was not sent.",
        )
        return None

    # 6. Send via SES
    client = ses_client if ses_client is not None else create_ses_client()
    message_id = send_message(client, message)
    return message_id


# ----------------------------------------------------------------------
# Lambda entry point
# ----------------------------------------------------------------------
def lambda_handler(event, context):
    """
    Dispatches to the appropriate sub handler based on event shape.

    - SNS → SES Bounce notification -> _handle_bounce
    - Scheduled Event (e.g., CloudWatch rule) -> _handle_aggregator
    """
    # Detect Scheduled Event (no Records key)

    if "Records" not in event:
        return _handle_aggregator(source_email=os.getenv("WAS_EMAIL_SOURCE"))

    # Otherwise treat as SNS bounce notification
    return _handle_bounce(event)


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse bounce handler CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Handle WAS email bounces - collect and report"
    )
    parser.add_argument(
        "--source-email",
        default=os.getenv("WAS_EMAIL_SOURCE"),
        help="Verified SES sender email address (default: WAS_EMAIL_SOURCE env var)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Build the bounce report but don't send it",
    )
    parser.add_argument(
        "--test-recipients",
        help="Override recipient list with comma-separated emails",
    )
    parser.add_argument(
        "--date",
        type=str,
        help="Specific date to process (YYYY-MM-DD format)",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entry point for bounce handler."""
    configure_logging()
    args = parse_args(argv)

    # Validate source email
    if not args.source_email:
        LOGGER.error("Source email is required (--source-email or WAS_EMAIL_SOURCE)")
        return 1

    try:
        # Process bounces
        result = _handle_aggregator(
            source_email=args.source_email,
            override_recipients=args.test_recipients,
            dry_run=args.dry_run,
            target_date=args.date,
        )
        LOGGER.info("Bounce processing completed: %s", result)
        return 0
    except Exception as e:
        LOGGER.error("Bounce processing failed: %s", str(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())

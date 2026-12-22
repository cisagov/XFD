"""CLI for processing WAS bounced emails – count & CSV only."""
# ----------------------------------------------------------------------
# Imports
# ----------------------------------------------------------------------
# Standard Python Libraries
import argparse
import csv
from datetime import datetime, timedelta
import io
import json
import logging
import os
import sys
from typing import List, Optional, Tuple

# Third-Party Libraries
import psycopg2

# First-Party Libraries
from was_reports.utils.logging_config import configure_logging

# ----------------------------------------------------------------------
# Config & helpers
# ----------------------------------------------------------------------
DB_DSN = os.getenv("POSTGRES_DSN")
LOGGER = logging.getLogger(__name__)


def _connect():
    """Return a new psycopg2 connection."""
    return psycopg2.connect(DB_DSN)


# ----------------------------------------------------------------------
# Bounce collector
# ----------------------------------------------------------------------
def handle_bounce(event):
    """
    Parse the SNS bounce notification and persist each bounced recipient.

    Returns: {"status": "ok"} or {"status":"ignored"}
    """
    # 1. Parse SNS message (legacy + current format)

    if "Records" in event:  # legacy format
        msg = json.loads(event["Records"][0]["Sns"]["Message"])
    else:  # current format
        msg = event["Records"][0]["Sns"]["Message"]

    # 1a. Ignores non-Bounce notifications
    if msg.get("notificationType") != "Bounce":
        return {"status": "ignored"}

    # 1b. Ignores Bounce notifications without Recipients
    bounce = msg.get("bounce", {})
    recipients = bounce.get("bouncedRecipients", [])
    if not recipients:
        return {"status": "ignored"}
    conn = _connect()
    try:
        with conn, conn.cursor() as cur:
            # ① Store the whole bounce event
            cur.execute(
                """
                INSERT INTO was_sns_bounce_payloads
                  (message_id, feedback_id, notification_type,
                   bounced_recipients, bounce_type, bounce_subtype, occurred_at, sent_at)
                VALUES (%s,%s,%s,%s,%s,%s) RETURNING id
                """,
                (
                    msg.get("mail", {}).get("messageId"),
                    bounce.get("feedbackId"),
                    msg.get("notificationType"),
                    [r["emailAddress"] for r in recipients],
                    bounce.get("bounceType"),
                    bounce.get("bounceSubType"),
                    datetime.strptime(bounce.get("timestamp"), "%Y-%m-%dT%H:%M:%S.%fZ"),
                    datetime.strptime(
                        msg.get("mail", {}).get("timestamp"), "%Y-%m-%dT%H:%M:%S.%fZ"
                    ),
                ),
            )
            payload_id = cur.fetchone()[0]

            # ② Store each recipient
            for r in recipients:
                cur.execute(
                    """
                    INSERT INTO was_sns_bounce_recipient
                      (payload_id, email_address, action, status, diagnostic_code)
                    VALUES (%s,%s,%s,%s,%s)
                    """,
                    (
                        payload_id,
                        r["emailAddress"],
                        r.get("action", "failed"),
                        r.get("status"),
                        r.get("diagnosticCode"),
                    ),
                )
    finally:
        conn.close()
    return {"status": "ok"}


# ----------------------------------------------------------------------
# Data extraction helpers
# ----------------------------------------------------------------------
def _fetch_bounce_counts(conn, target_date: str) -> int:
    """Return the number of bounce payloads for `target_date` (YYYY‑MM‑DD)."""
    cur = conn.cursor()
    cur.execute(
        """
        SELECT COUNT(*) FROM was_sns_bounce_payloads
        WHERE to_char(occurred_at, 'YYYY-MM-DD') = %s
        """,
        (target_date,),
    )
    (count,) = cur.fetchone()
    cur.close()
    return count


def _fetch_recipient_rows(conn, target_date: str) -> List[tuple]:
    """
    Return all rows from was_sns_bounce_recipient that belong to payloads on `target_date`.

    The result is a list of tuples:
    (feedback_id, email_address, status, diagnostic_code)
    """
    cur = conn.cursor()
    cur.execute(
        """
        SELECT p.feedback_id,
               r.email_address,
               r.status,
               r.diagnostic_code
        FROM was_sns_bounce_recipient r
        JOIN was_sns_bounce_payloads p ON r.payload_id = p.id
        WHERE to_char(p.occurred_at, 'YYYY-MM-DD') = %s
        """,
        (target_date,),
    )
    rows = cur.fetchall()
    cur.close()
    return rows


def fetch_bounce_rows_for_batch(conn, batch_id: str) -> List[Tuple]:
    """
    Return all rows from was_sns_bounce_recipient that belong to a specific report batch id.

    The result is a list of tuples:
    (feedback_id, email_address, status, diagnostic_code)
    """
    cur = conn.cursor()
    try:
        cur.execute(
            """
            WITH report_ids AS (
                SELECT message_id
                FROM was_report_runs
                WHERE batch_id = %s AND finished_at IS NOT NULL
            )
            SELECT p.id, r.email_address, r.status, r.diagnostic_code
            FROM report_ids r0
            JOIN was_sns_bounce_payloads p ON p.ses_message_id = r0.message_id
            JOIN was_sns_bounce_recipient r ON r.payload_id = p.id
            ORDER BY p.occurred_at, r.email_address;
            """,
            (batch_id,),
        )
        rows = cur.fetchall()
    finally:
        conn.close()
    return rows


def build_csv_for_recipients(rows: List[tuple]) -> str:
    """Generate a CSV string from the recipient rows."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    # header
    writer.writerow(["feedback_id", "email_address", "status", "diagnostic_code"])
    for row in rows:
        writer.writerow(row)
    return buf.getvalue()


# ----------------------------------------------------------------------
# Aggregator – now returns count & CSV
# ----------------------------------------------------------------------
def handle_aggregator(
    target_date: Optional[str] = None,
    batch_id: Optional[str] = None,  # NEW – when you want to use the runId
) -> Tuple[int, str]:
    """
    Pull bounce counts and recipient CSV for `target_date` (YYYY‑MM‑DD).

    If `target_date` is None, defaults to yesterday.
    Returns: (bounce_count, csv_string)
    """
    # --------------------------------------------------------------
    # 1️⃣ Decide which source to use
    # --------------------------------------------------------------
    if batch_id is not None:
        # We are asked to aggregate based on the *exact* reports that were just sent in this batch.
        rows = fetch_bounce_rows_for_batch(_connect(), batch_id)
    else:
        # Fall back to the original date‑based behaviour
        if target_date is None:
            target_date = (datetime.utcnow() - timedelta(days=1)).strftime("%Y-%m-%d")
        else:
            try:
                datetime.strptime(target_date, "%Y-%m-%d")
            except ValueError:
                LOGGER.error("Invalid date format: %s", target_date)
                raise ValueError("Date must be YYYY-MM-DD")

        rows = _fetch_recipient_rows(_connect(), target_date)

    # Count is simply the number of distinct recipients in the rows set
    count = len({row[1] for row in rows})

    csv_string = build_csv_for_recipients(rows)

    return count, csv_string


# ----------------------------------------------------------------------
# Lambda entry point (no email)
# ----------------------------------------------------------------------
def lambda_handler(event, context):
    """Dispatch to the appropriate sub handler based on event shape."""
    if "Records" not in event:
        # Scheduled event – run the aggregator
        count, csv_str = handle_aggregator(
            target_date=os.getenv("WAS_BOUNCE_REPORT_DATE")  # optional env var
        )
        return {
            "bounce_count": count,
            "csv_payload": csv_str,  # caller can attach this to an email
        }

    # SNS bounce notification
    return handle_bounce(event)


# ----------------------------------------------------------------------
# CLI Config
# ----------------------------------------------------------------------
def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse args for bounced email commands in CLI."""
    parser = argparse.ArgumentParser(
        description="Process WAS email bounces – count & CSV only"
    )
    parser.add_argument(
        "--date",
        type=str,
        help="Specific date to process (YYYY-MM-DD format)",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entry point."""
    configure_logging()
    args = parse_args(argv)

    try:
        count, csv_str = handle_aggregator(target_date=args.date)
        LOGGER.info("Bounce processing completed: %s records", count)
        # In a real CLI you would probably write the CSV to disk or upload it.
        return 0
    except Exception as e:
        LOGGER.error("Bounce processing failed: %s", str(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())

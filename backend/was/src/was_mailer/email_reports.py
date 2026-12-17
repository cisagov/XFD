"""CLI for emailing WAS reports through AWS SES."""

# Standard Python Libraries
import argparse
from contextlib import nullcontext
from datetime import date
from functools import partial
import hashlib
import logging
from pathlib import Path
import sys
from time import monotonic, sleep
from typing import Callable, List, Optional
from uuid import uuid4

# Third-Party Libraries
from botocore.exceptions import ClientError

# First-Party Libraries
from was_mailer.message import (
    approved_analyst_recipients,
    build_assignee_digest_email,
    build_report_email,
    parse_email_addresses,
    recipient_addresses,
    unique_addresses,
)
from was_mailer.ses_client import create_ses_client
from was_reports.data.daily_report_tracker import (
    claim_assignee_digest_rows,
    finish_assignee_digest_rows,
)
from was_reports.data.report_runs import (
    claim_report_run_email_by_id,
    get_report_run_email_by_id,
    list_report_runs_ready_for_email_from_db,
    mark_report_run_email_failed_by_id,
    mark_report_run_emailed_by_id,
    recover_stale_report_operations_in_db,
    touch_report_email_claim_by_id,
)
from was_reports.storage.s3_reports import materialize_report
from was_reports.utils.capacity_scope import capacity_tracker_ids
from was_reports.utils.env import getenv, require_env
from was_reports.utils.logging_config import (
    configure_logging,
    exception_details,
    logging_context,
)
from was_reports.utils.operation_cancellation import cancellable_sleep
from was_reports.utils.operation_lease import (
    check_operation_ownership,
    operation_heartbeat,
)

LOGGER = logging.getLogger(__name__)
ALL_DAYS_BACK = "all"
SES_CONFIRMED_NONDELIVERY_RETRY_CODES = frozenset(
    {
        "RequestTimeout",
        "RequestTimeoutException",
        "ServiceUnavailable",
        "ServiceUnavailableException",
        "Throttling",
        "ThrottlingException",
    }
)
SES_CONFIRMED_NONDELIVERY_RETRY_DELAY_SECONDS = 10.0


def parse_days_back(value: str) -> int | str:
    """Return a positive calendar-date count or the unlimited marker."""
    normalized_value = value.strip().lower()
    if normalized_value == ALL_DAYS_BACK:
        return ALL_DAYS_BACK
    try:
        return int(normalized_value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "Days back must be a positive integer or 'all'."
        ) from error


def require_environment_variable(name: str) -> str:
    """Return a required environment variable value."""
    return require_env(name)


def ses_error_code(error: Exception) -> str | None:
    """Return the non-sensitive AWS error code from an SES client failure."""
    if not isinstance(error, ClientError):
        return None
    error_details = error.response.get("Error", {})
    error_code = error_details.get("Code")
    if isinstance(error_code, str) and error_code:
        return error_code
    return None


def ses_confirmed_nondelivery_retry_code(error: Exception) -> str | None:
    """Return an allow-listed SES code that confirms transient non-delivery."""
    error_code = ses_error_code(error)
    if error_code in SES_CONFIRMED_NONDELIVERY_RETRY_CODES:
        return error_code
    return None


def send_message(
    ses_client,
    message,
    *,
    retry_confirmed_nondelivery: bool = False,
    sleep_function: Callable[[float], None] = sleep,
) -> str:
    """Send through SES with an optional single retry for safe rejections."""
    attempt_limit = 2 if retry_confirmed_nondelivery else 1
    for attempt_number in range(1, attempt_limit + 1):
        try:
            response = ses_client.send_raw_email(
                RawMessage={"Data": message.as_bytes()}
            )
            return response["MessageId"]
        except ClientError as error:
            error_code = ses_confirmed_nondelivery_retry_code(error)
            if error_code is None or attempt_number == attempt_limit:
                raise
            LOGGER.warning(
                "SES rejected the email with retry-safe code %s; retrying once "
                "after %.1f seconds.",
                error_code,
                SES_CONFIRMED_NONDELIVERY_RETRY_DELAY_SECONDS,
                extra={
                    "event": "ses_confirmed_nondelivery_retry",
                    "error_code": error_code,
                    "attempt": attempt_number,
                },
            )
            cancellable_sleep(
                SES_CONFIRMED_NONDELIVERY_RETRY_DELAY_SECONDS,
                sleep_function=sleep_function,
            )
    raise RuntimeError("SES retry loop exited unexpectedly.")


def approved_recipient_scope(approved_recipients: str) -> str:
    """Hash a previously validated functional-test recipient set."""
    normalized_recipients = unique_addresses(parse_email_addresses(approved_recipients))
    if not normalized_recipients:
        raise ValueError("An approved recipient scope cannot be empty.")
    canonical_recipients = ",".join(
        sorted(recipient.strip().lower() for recipient in normalized_recipients)
    )
    digest = hashlib.sha256(canonical_recipients.encode("utf-8")).hexdigest()
    return "test-sha256:{}".format(digest)


def reconciliation_recipient_scope(override_recipients: Optional[str]) -> str:
    """Return a non-sensitive scope for the recipients of one held retry."""
    if override_recipients is None:
        return "stored-customer"
    normalized_recipients = approved_analyst_recipients(override_recipients)
    return approved_recipient_scope(",".join(normalized_recipients))


def send_report_run_email(
    report_run_id: int,
    source_email: str,
    override_recipients: Optional[str] = None,
    dry_run: bool = False,
    ses_client=None,
    s3_client=None,
    include_previous_failure: bool = False,
    storage_mode: Optional[str] = None,
    local_output_directory: Optional[str] = None,
    allow_held: bool = False,
    held_reconciliation_token: Optional[str] = None,
    held_reconciliation_scope: Optional[str] = None,
    delivery_purpose: str = "customer",
    preserve_customer_template: bool = False,
) -> Optional[str]:
    """Send a completed WAS report run email."""
    if preserve_customer_template:
        if delivery_purpose != "analyst":
            raise ValueError("Template replay requires analyst delivery purpose.")
        override_recipients = ",".join(approved_analyst_recipients(override_recipients))
    if (held_reconciliation_token is None) != (held_reconciliation_scope is None):
        raise ValueError(
            "Held reconciliation token and recipient scope are both required."
        )
    if held_reconciliation_token is not None:
        if dry_run or delivery_purpose != "customer":
            raise ValueError(
                "Held reconciliation authority is limited to one customer retry."
            )
        expected_scope = reconciliation_recipient_scope(override_recipients)
        if held_reconciliation_scope != expected_scope:
            raise ValueError(
                "Held reconciliation recipient scope does not match the retry."
            )
    if dry_run:
        report_run_email = get_report_run_email_by_id(report_run_id)
        delivery_claimed = False
    else:
        report_run_email = claim_report_run_email_by_id(
            report_run_id=report_run_id,
            include_previous_failure=include_previous_failure,
            allow_held=allow_held,
            held_reconciliation_token=held_reconciliation_token,
            held_reconciliation_scope=held_reconciliation_scope,
            delivery_purpose=delivery_purpose,
        )
        delivery_claimed = report_run_email is not None
        if report_run_email is None:
            raise RuntimeError(
                "WAS report run {} is not available for email delivery.".format(
                    report_run_id
                )
            )
    delivery_attempted = False
    try:
        recipients = recipient_addresses(
            report_run_email=report_run_email,
            override_recipients=override_recipients,
        )
        analyst_delivery = (
            report_run_email.delivery_purpose in {"analyst", "standalone"}
            and not preserve_customer_template
        )
        test_original_recipients = None
        if override_recipients and not analyst_delivery:
            test_original_recipients = unique_addresses(
                parse_email_addresses(report_run_email.tech_poc_email)
                + parse_email_addresses(report_run_email.distro_email)
            )
        heartbeat_context = nullcontext()
        if delivery_claimed:
            heartbeat_context = operation_heartbeat(
                heartbeat=partial(
                    touch_report_email_claim_by_id,
                    report_run_id,
                    email_claim_token=report_run_email.email_claim_token,
                ),
                operation_name="report run {} email".format(report_run_id),
            )
        with heartbeat_context:
            report_context = nullcontext(None)
            if report_run_email.output_path is not None:
                report_context = materialize_report(
                    report_reference=report_run_email.output_path,
                    s3_client=s3_client,
                    storage_mode=storage_mode,
                    expected_local_root=(
                        None
                        if local_output_directory is None
                        else Path(local_output_directory)
                    ),
                )
            with report_context as report_path:
                message = build_report_email(
                    source_email=source_email,
                    recipients=recipients,
                    stakeholder_tag=report_run_email.stakeholder_tag,
                    report_path=report_path,
                    poc_name=report_run_email.was_report_poc,
                    template=(
                        "Results" if analyst_delivery else report_run_email.template
                    ),
                    assignee_name=report_run_email.assignee_name,
                    recent_nws=(
                        None if analyst_delivery else report_run_email.recent_nws
                    ),
                    nws_summary=(
                        None if analyst_delivery else report_run_email.nws_summary
                    ),
                    remove_nws=(
                        None if analyst_delivery else report_run_email.remove_nws
                    ),
                    qualys_error=(
                        None if analyst_delivery else report_run_email.qualys_error
                    ),
                    last_scanned=report_run_email.last_scanned,
                    next_scheduled=report_run_email.next_scheduled,
                    analyst_delivery=analyst_delivery,
                    test_original_recipients=test_original_recipients,
                )

            if dry_run:
                LOGGER.info(
                    "Dry run enabled; WAS report email for run id %s was not sent.",
                    report_run_id,
                )
                return None

            if ses_client is not None:
                client = ses_client
            else:
                client = create_ses_client()
            check_operation_ownership()
            delivery_attempted = True
            message_id = send_message(
                client,
                message,
                retry_confirmed_nondelivery=(
                    report_run_email.delivery_purpose == "customer"
                ),
            )
        mark_report_run_emailed_by_id(
            report_run_id,
            message_id,
            email_claim_token=report_run_email.email_claim_token,
        )
        return message_id
    except Exception as error:
        if delivery_claimed:
            try:
                mark_report_run_email_failed_by_id(
                    report_run_id=report_run_id,
                    error_message="WAS report email delivery failed.",
                    email_claim_token=report_run_email.email_claim_token,
                    hold_for_manual_retry=(
                        delivery_attempted
                        or report_run_email.delivery_purpose == "analyst"
                        or allow_held
                        or held_reconciliation_token is not None
                    ),
                )
            except Exception as persistence_error:
                LOGGER.error(
                    "Unable to persist WAS report email failure for run id %s: %s",
                    report_run_id,
                    exception_details(persistence_error),
                    extra={"event": "delivery_failure_persistence_failed"},
                )
        if delivery_attempted:
            error_category = type(error).__name__
            error_code = ses_error_code(error)
            log_context = {
                "event": "ses_delivery_uncertain",
                "error_category": error_category,
            }
            if error_code is None:
                LOGGER.error(
                    "SES delivery outcome is uncertain for WAS report run id %s "
                    "after exception category %s; manual reconciliation is "
                    "required.",
                    report_run_id,
                    error_category,
                    extra=log_context,
                )
            else:
                log_context["error_code"] = error_code
                LOGGER.error(
                    "SES delivery outcome is uncertain for WAS report run id %s "
                    "after exception category %s and AWS error code %s; manual "
                    "reconciliation is required.",
                    report_run_id,
                    error_category,
                    error_code,
                    extra=log_context,
                )
        else:
            LOGGER.error(
                "WAS report email delivery failed for report run id %s: %s",
                report_run_id,
                exception_details(error),
                extra={"event": "ses_delivery_failed"},
            )
        raise


def send_assignee_digest_email(
    assignee_digest,
    source_email: str,
    override_recipients: Optional[str] = None,
    dry_run: bool = False,
    ses_client=None,
) -> Optional[str]:
    """Claim and finish exactly the rows included in one digest."""
    row_ids = [row.id for row in assignee_digest.rows]
    if not row_ids or any(row_id is None for row_id in row_ids):
        raise ValueError("Digest rows require persisted IDs.")
    token = str(uuid4())
    claimed = False
    attempted = False
    try:
        if not dry_run:
            claimed = claim_assignee_digest_rows(
                row_ids,
                token,
                expected_revisions={
                    row.id: row.digest_revision for row in assignee_digest.rows
                },
            )
            if not claimed:
                return None
        recipients = approved_analyst_recipients(
            assignee_digest.email
            if override_recipients is None
            else override_recipients
        )
        message = build_assignee_digest_email(
            source_email=source_email,
            recipients=recipients,
            assignee_digest=assignee_digest,
        )
        if dry_run:
            LOGGER.info(
                "Dry run enabled; assignee digest %s was not sent.",
                assignee_digest.assignee_id,
            )
            return None
        client = ses_client if ses_client is not None else create_ses_client()
        attempted = True
        message_id = send_message(client, message)
        finish_assignee_digest_rows(row_ids, token, message_id=message_id)
        return message_id
    except Exception as error:
        if claimed:
            try:
                finish_assignee_digest_rows(
                    row_ids,
                    token,
                    error_message="WAS assignee digest email delivery failed.",
                    uncertain=attempted,
                )
            except Exception as persistence_error:
                LOGGER.error(
                    "Unable to persist digest failure for assignee id %s; "
                    "manual reconciliation is required: %s",
                    assignee_digest.assignee_id,
                    exception_details(persistence_error),
                )
        LOGGER.error(
            "WAS assignee digest email delivery failed for assignee id %s: %s",
            assignee_digest.assignee_id,
            exception_details(error),
        )
        raise


def send_ready_report_emails(
    source_email: str,
    override_recipients: Optional[str] = None,
    dry_run: bool = False,
    limit: Optional[int] = None,
    include_previous_failures: bool = False,
    stakeholder_tag: Optional[str] = None,
    days_back: Optional[int] = None,
    analyst_batch_id: Optional[str] = None,
) -> int:
    """Send all completed WAS report runs that are ready for email delivery."""
    tracker_scope = capacity_tracker_ids()
    report_runs = list_report_runs_ready_for_email_from_db(
        limit=limit,
        include_previous_failures=include_previous_failures,
        stakeholder_tag=stakeholder_tag,
        days_back=days_back,
    )
    if tracker_scope is not None:
        report_runs = [
            report_run
            for report_run in report_runs
            if report_run.source_tracker_id in tracker_scope
            and getattr(report_run, "delivery_purpose", "customer") == "customer"
        ]
    sent_count = 0

    for report_run in report_runs:
        with logging_context(
            phase="email_delivery",
            tag=getattr(report_run, "stakeholder_tag", None),
            tracker_id=getattr(report_run, "source_tracker_id", None),
            report_run_id=report_run.id,
        ):
            message_id = None
            delivery_error = None
            delivery_started = monotonic()
            try:
                message_id = send_report_run_email(
                    report_run_id=report_run.id,
                    source_email=source_email,
                    override_recipients=override_recipients,
                    dry_run=dry_run,
                    include_previous_failure=include_previous_failures,
                )
            except Exception as error:
                delivery_error = type(error).__name__
                LOGGER.error(
                    "Report email failed for run id %s; continuing: %s",
                    report_run.id,
                    exception_details(error),
                    extra={"event": "ses_delivery_failed"},
                )
                continue
            finally:
                batch_id = analyst_batch_id or getenv("WAS_ANALYST_BATCH_ID")
                tracker_id = getattr(report_run, "source_tracker_id", None)
                if batch_id and tracker_id is not None and not dry_run:
                    # Third-Party Libraries
                    from was_reports.reporting.analyst_summaries import (
                        record_report_attempt,
                    )

                    record_report_attempt(
                        batch_id,
                        tracker_id,
                        duration_seconds=0.0,
                        generated=False,
                        sent=bool(message_id),
                        error=delivery_error,
                        report_run_id=report_run.id,
                        delivery_duration_seconds=monotonic() - delivery_started,
                        artifact_type=getattr(report_run, "artifact_type", None),
                    )
            if message_id or dry_run:
                sent_count += 1

    return sent_count


# def get_bounced_messages(
#     client,
#     message_ids: Iterable[str],
# ) -> Set[str]:
#     """
#     Query AWS SES for delivery notifications and return the message‑IDs
#     that ended up as bounces.
#     """
#     bounced = set()
#     # SES allows 100 message‑IDs per `get_send_quota` request – we
#     # chunk to stay within limits.
#     for batch in chunked(message_ids, 100):
#         resp = client.get_send_quota()  # placeholder – actual call is `client.list_notifications`
#         for notification in resp.get("Notifications", []):
#             if notification["Status"] == "BOUNCE":
#                 bounced.add(notification["MessageId"])
#     return bounced

# def send_bounced_report_email(
#     source_email: str,
#     analyst_emails: List[str],
#     dry_run: bool = False,
#     ses_client=None,
# ) -> Optional[str]:
#     """
#     Build and send an SES email that lists all bounced messages.

#     Parameters
#     ----------
#     source_email: str
#         Verified SES sender email address.
#     analyst_emails: List[str]
#         Recipients that will receive the bounce report.
#     dry_run: bool
#         If True, build the message but do not send it via SES.
#     ses_client: boto3.client or None
#         Optional pre‑created SES client.

#     Returns
#     -------
#     message_id: str | None
#         The AWS Message‑ID if the email was sent, otherwise ``None``.
#     """
#     # --- Gather bounced messages ------------------------------------------
#     bounced = get_bounced_messages()  # <-- replace with your actual call
#     if not bounced:
#         LOGGER.info("No bounced messages to report.")
#         return None

#     # --- Build email body -----------------------------------------------
#     lines = ["Bounced Emails Report\n", "Message‑ID | Org‑ID\n", "-" * 30 + "\n"]
#     for bm in bounced:
#         lines.append(f"{bm.message_id} | {bm.org_id}\n")
#     body = "".join(lines)

#     # --- Construct the email ---------------------------------------------
#     msg = MIMEText(body, _charset="utf-8")
#     msg["Subject"] = "🚨 Bounced Emails Report"
#     msg["From"] = source_email
#     msg["To"] = ", ".join(analyst_emails)

#     # --- Send via SES ----------------------------------------------------
#     if dry_run:
#         LOGGER.info("Dry run: Bounced report email built but not sent.")
#         return None

#     client = ses_client or create_ses_client()
#     try:
#         response = client.send_raw_email(
#             Source=source_email,
#             Destinations=analyst_emails,
#             RawMessage={"Data": msg.as_bytes()},
#         )
#     except Exception as exc:
#         LOGGER.error("Failed to send bounced report email: %s", exc)
#         raise

#     message_id = response.get("MessageId")
#     LOGGER.info("Sent bounced report email: %s", message_id)
#     return message_id


def send_ready_assignee_digests(
    source_email: str,
    override_recipients: Optional[str] = None,
    dry_run: bool = False,
    data_pull_date: Optional[date] = None,
    limit: Optional[int] = None,
    include_previous_failures: bool = False,
    days_back: Optional[int] = None,
    batch_id: Optional[str] = None,
) -> int:
    """Send one shared batch summary instead of individual assignment emails."""
    # Third-Party Libraries
    from was_reports.reporting.analyst_summaries import send_batch_summary

    resolved_batch_id = batch_id or getenv("WAS_ANALYST_BATCH_ID")
    if not resolved_batch_id:
        raise ValueError(
            "Shared analyst summaries require --batch-id from the reporting batch."
        )
    if data_pull_date is not None or limit is not None or days_back is not None:
        raise ValueError(
            "Shared summaries use batch membership, not date or limit filters."
        )
    message_id = send_batch_summary(
        resolved_batch_id,
        source_email,
        override_recipients=override_recipients,
        dry_run=dry_run,
    )
    return int(bool(message_id) or dry_run)


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse WAS mailer command line arguments."""
    parser = argparse.ArgumentParser(
        description="Email completed WAS report runs through AWS SES."
    )
    run_selection = parser.add_mutually_exclusive_group(required=True)
    run_selection.add_argument(
        "--report-run-id",
        type=int,
        help="Completed was_report_runs id to email.",
    )
    run_selection.add_argument(
        "--all-ready",
        action="store_true",
        help="Email all completed report runs that have not been emailed.",
    )
    run_selection.add_argument(
        "--assignee-digests",
        action="store_true",
        help="Send one shared analyst summary for --batch-id.",
    )
    parser.add_argument(
        "--batch-id",
        default=getenv("WAS_ANALYST_BATCH_ID"),
        help="Batch identifier for the shared analyst summary.",
    )
    parser.add_argument(
        "--delivery-purpose",
        choices=("customer", "analyst", "standalone"),
        default="customer",
        help="Persisted purpose required when claiming an individual report.",
    )
    parser.add_argument(
        "--source-email",
        default=getenv("WAS_EMAIL_SOURCE"),
        help="Verified SES sender email address.",
    )
    parser.add_argument(
        "--test-recipients",
        help="Override report recipients with test addresses.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Build the email but do not send through SES.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Maximum number of ready report emails to send.",
    )
    parser.add_argument(
        "--include-previous-failures",
        action="store_true",
        help="Retry report runs with a previous email error.",
    )
    parser.add_argument(
        "--data-pull-date",
        type=date.fromisoformat,
        help="Tracker pull date for assignee digests, formatted YYYY-MM-DD.",
    )
    parser.add_argument(
        "--days-back",
        type=parse_days_back,
        help=(
            "Deliver tracker work from this many calendar dates, including "
            "today, or use 'all'."
        ),
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    """Run the WAS mailer CLI."""
    configure_logging()
    args = parse_args(argv)
    if args.delivery_purpose == "standalone" and args.report_run_id is None:
        raise ValueError("Standalone delivery requires an explicit report run ID.")
    if isinstance(args.days_back, int) and args.days_back < 1:
        raise ValueError("Days back must be at least 1.")
    if args.report_run_id is not None and args.days_back is not None:
        raise ValueError("Days back can only be used with batch delivery modes.")
    resolved_days_back = None if args.days_back == ALL_DAYS_BACK else args.days_back
    if capacity_tracker_ids() is None:
        recover_stale_report_operations_in_db()
    source_email = args.source_email
    if not source_email:
        source_email = require_environment_variable("WAS_EMAIL_SOURCE")

    if args.all_ready:
        send_ready_report_emails(
            source_email=source_email,
            override_recipients=args.test_recipients,
            dry_run=args.dry_run,
            limit=args.limit,
            include_previous_failures=args.include_previous_failures,
            days_back=resolved_days_back,
        )
    elif args.assignee_digests:
        send_ready_assignee_digests(
            source_email=source_email,
            override_recipients=args.test_recipients,
            dry_run=args.dry_run,
            data_pull_date=args.data_pull_date,
            limit=args.limit,
            include_previous_failures=args.include_previous_failures,
            days_back=resolved_days_back,
            batch_id=args.batch_id,
        )
    else:
        send_report_run_email(
            report_run_id=args.report_run_id,
            source_email=source_email,
            override_recipients=args.test_recipients,
            dry_run=args.dry_run,
            include_previous_failure=args.include_previous_failures,
            # Initial analyst/on-demand runs are intentionally archived as held.
            # The data claim admits only held rows without a previous error.
            # Uncertain customer deliveries require the reconciliation command.
            allow_held=args.delivery_purpose == "analyst",
            delivery_purpose=args.delivery_purpose,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())

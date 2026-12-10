"""Re-generate and deliver customer reports after both Qualys artifacts are reconciled."""

# Standard Python Libraries
import argparse
import logging
import sys
from contextlib import closing
from typing import Sequence

# First-Party Libraries
from was_reports.commands.batch_runner import run_recent_scan_reports
from was_reports.data.qualys_reconciliation import (
    ReconciledRunCheck,
    check_reconciled_run_state,
    claim_reconciled_run_reset,
)
from was_reports.storage.s3_reports import S3_STORAGE
from was_reports.utils.database import connect
from was_reports.utils.env import getenv, require_env
from was_reports.utils.logging_config import configure_logging, exception_details

LOGGER = logging.getLogger(__name__)

CONFIRMATION = "RESUME"


def run_ids(value: str) -> tuple[int, ...]:
    """Parse a unique, nonempty comma-separated run ID list."""
    parsed: list[int] = []
    for raw_value in value.split(","):
        normalized_value = raw_value.strip()
        if not normalized_value:
            raise argparse.ArgumentTypeError("Run IDs must not contain blanks.")
        try:
            run_id = int(normalized_value)
        except ValueError as error:
            raise argparse.ArgumentTypeError(
                "Run IDs must be positive integers."
            ) from error
        if run_id < 1:
            raise argparse.ArgumentTypeError("Run IDs must be positive integers.")
        if run_id in parsed:
            raise argparse.ArgumentTypeError("Run IDs must be unique.")
        parsed.append(run_id)
    return tuple(parsed)


def _format_check(check: ReconciledRunCheck) -> str:
    """Format one eligibility check result for operator review."""
    if check.eligible:
        return "Run {}: eligible; tracker={}; tag={}.".format(
            check.run_id,
            check.tracker_id,
            check.tag,
        )
    return "Run {}: blocked: {}; tracker={}; tag={}.".format(
        check.run_id,
        check.reason,
        check.tracker_id or "not available",
        check.tag or "not available",
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Preview or re-generate reports for run IDs whose both artifacts are reconciled.

    Preview checks eligibility without changing any state. Apply atomically resets
    each run, then drives end-to-end generation and customer email delivery. Both
    the detail and XML Qualys artifacts must be reconciled before a run is eligible.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run-ids",
        required=True,
        type=run_ids,
        help="Comma-separated report run IDs from reconcile preview output.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Atomically reset each run and drive generation and delivery.",
    )
    parser.add_argument(
        "--confirm",
        help="Applying requires the exact value {}.".format(CONFIRMATION),
    )
    parser.add_argument(
        "--send-email",
        action="store_true",
        help="Deliver successfully regenerated reports to configured customer recipients.",
    )
    parser.add_argument(
        "--resource-root",
        default=getenv("WAS_RESOURCE_ROOT", "/WAS_REPORT_RESOURCES"),
    )
    parser.add_argument(
        "--output-directory",
        default=getenv("WAS_OUTPUT_DIRECTORY", "/output"),
    )
    arguments = parser.parse_args(argv)

    if arguments.apply and arguments.confirm != CONFIRMATION:
        parser.error("--apply requires --confirm {}.".format(CONFIRMATION))
    if arguments.apply and not arguments.send_email:
        parser.error("--apply requires --send-email for complete re-generation.")
    if not arguments.apply and (arguments.confirm or arguments.send_email):
        parser.error("--confirm and --send-email require --apply.")

    configure_logging()

    with closing(connect()) as conn:
        checks = [
            check_reconciled_run_state(conn, run_id)
            for run_id in arguments.run_ids
        ]

    for check in checks:
        message = _format_check(check)
        print(message)
        LOGGER.info("%s", message)

    blocked = [check for check in checks if not check.eligible]
    if blocked:
        message = "Resume blocked. No runs were changed."
        print(message, file=sys.stderr)
        LOGGER.warning("%s", message)
        return 2

    if not arguments.apply:
        message = "Preview only. Re-run with --apply --confirm {} --send-email.".format(
            CONFIRMATION
        )
        print(message)
        LOGGER.info("%s", message)
        return 0

    source_email = require_env("WAS_EMAIL_SOURCE")
    claimed_pairs = []
    claim_failures: list[tuple[int, str]] = []
    for run_id in arguments.run_ids:
        with closing(connect()) as conn:
            try:
                result = claim_reconciled_run_reset(conn, run_id)
            except Exception as error:
                claim_failures.append((run_id, exception_details(error)))
                continue
        if result is None:
            claim_failures.append(
                (run_id, "state changed after preview; preview again before applying")
            )
            continue
        claimed_pairs.append(result)
        message = "Run {}: claimed.".format(run_id)
        print(message)
        LOGGER.info("%s", message)
    if claim_failures:
        for failed_run_id, reason in claim_failures:
            message = "Run {}: claim failed — {}.".format(failed_run_id, reason)
            print(message, file=sys.stderr)
            LOGGER.error("%s", message)
        if claimed_pairs:
            claimed_ids = ", ".join(
                str(candidate.report_run_id)
                for candidate, _ in claimed_pairs
            )
            message = (
                "Runs {} were already reset to running and will time out if not "
                "re-processed. Preview again after the stale-run cleanup window "
                "to retry them.".format(claimed_ids)
            )
            print(message, file=sys.stderr)
            LOGGER.warning("%s", message)
        return 1

    summary = run_recent_scan_reports(
        resource_root=arguments.resource_root,
        python_executable=sys.executable,
        output_directory=arguments.output_directory,
        storage_mode=S3_STORAGE,
        send_email=True,
        source_email=source_email,
        test_recipients=None,
        include_manual=True,
        continue_on_error=True,
        retry_ready_emails=False,
        pre_claimed_candidates=claimed_pairs,
    )
    message = "Resume completed: selected={}; generated={}; sent={}; failed={}.".format(
        summary.candidates, summary.generated, summary.sent, summary.failed
    )
    print(message)
    LOGGER.info("%s", message)
    return 1 if summary.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["CONFIRMATION", "main", "run_ids"]

#!/usr/bin/env python3
r"""Send a one-off email to org POCs via the ad-hoc mailer pipeline.

Wraps the three-step manual process (upload manifest, upload attachments,
invoke Lambda) into a single command.  A job ID is auto-generated from the
current date and a random hex suffix unless --job-id is supplied.

Usage examples
--------------
# Dry-run: see what would be uploaded and invoked
run_adhoc_mailer.py \\
    --subject "Security Advisory - December 2026" \\
    --body-html advisory_email.html \\
    --attach advisory.pdf \\
    --orgs ORG1,ORG2 \\
    --dry-run

# Real run against test addresses first
run_adhoc_mailer.py \\
    --subject "Security Advisory - December 2026" \\
    --body-html advisory_email.html \\
    --attach advisory.pdf \\
    --orgs ORG1,ORG2 \\
    --test-emails you@example.com \\
    --stage staging

# Full send
run_adhoc_mailer.py \\
    --subject "Security Advisory - December 2026" \\
    --body-html advisory_email.html \\
    --body-text advisory_email.txt \\
    --attach advisory.pdf \\
    --attach supplemental_data.csv \\
    --orgs ORG1,ORG2 \\
    --summary-to you@example.com \\
    --stage staging
"""

# Standard Python Libraries
import argparse
from datetime import date
import json
import os
from pathlib import Path
import sys


def _generate_job_id() -> str:
    suffix = os.urandom(3).hex()
    return f"{date.today().isoformat()}-{suffix}"


def _build_manifest(subject: str, body_html: str, body_text: str) -> dict:
    manifest = {"subject": subject}
    if body_html:
        manifest["html_body"] = body_html
    if body_text:
        manifest["text_body"] = body_text
    return manifest


def _upload_manifest(s3, bucket: str, job_id: str, manifest: dict) -> str:
    key = f"ad-hoc-mailer/{job_id}/manifest.json"
    s3.put_object(
        Bucket=bucket,
        Key=key,
        Body=json.dumps(manifest, indent=2).encode(),
        ContentType="application/json",
    )
    return key


def _upload_attachment(s3, bucket: str, job_id: str, file_path: Path) -> str:
    key = f"ad-hoc-mailer/{job_id}/attachments/{file_path.name}"
    with file_path.open("rb") as fh:
        s3.put_object(Bucket=bucket, Key=key, Body=fh.read())
    return key


def _invoke_lambda(lambda_client, function_name: str, payload: dict) -> dict:
    response = lambda_client.invoke(
        FunctionName=function_name,
        InvocationType="RequestResponse",
        Payload=json.dumps(payload).encode(),
    )
    body = response["Payload"].read()
    return json.loads(body)


def _preflight(args, attach_paths: list[Path]) -> list[str]:
    errors = []
    if not args.subject.strip():
        errors.append("--subject cannot be empty")
    if not args.body_html and not args.body_text:
        errors.append("At least one of --body-html or --body-text is required")
    for path in attach_paths:
        if not path.exists():
            errors.append(f"Attachment not found: {path}")
        elif not path.is_file():
            errors.append(f"Attachment is not a file: {path}")
    if args.body_html and not Path(args.body_html).exists():
        errors.append(f"--body-html file not found: {args.body_html}")
    if args.body_text and not Path(args.body_text).exists():
        errors.append(f"--body-text file not found: {args.body_text}")
    return errors


def main() -> int:
    """Parse args, validate, upload, and invoke."""
    parser = argparse.ArgumentParser(
        description="Upload ad-hoc mailer content to S3 and invoke the Lambda.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    parser.add_argument("--subject", required=True, help="Email subject line.")
    parser.add_argument(
        "--orgs",
        required=True,
        help="Comma-separated cyhy_db_name values, or 'all'.",
    )
    parser.add_argument(
        "--body-html",
        metavar="FILE",
        help="Path to an HTML file for the email body.",
    )
    parser.add_argument(
        "--body-text",
        metavar="FILE",
        help="Path to a plain-text file for the email body (fallback for "
        "clients that don't render HTML).",
    )
    parser.add_argument(
        "--attach",
        metavar="FILE",
        action="append",
        default=[],
        help="File to attach. Repeatable (--attach a.pdf --attach b.csv).",
    )
    parser.add_argument(
        "--summary-to",
        metavar="EMAILS",
        default="",
        help="Comma-separated addresses for the end-of-run summary email.",
    )
    parser.add_argument(
        "--test-emails",
        metavar="EMAILS",
        default="",
        help="Redirect all sends to these addresses instead of real org contacts.",
    )
    parser.add_argument(
        "--job-id",
        default="",
        help="Job ID to use as the S3 prefix. Auto-generated if omitted "
        "(YYYY-MM-DD-<hex>).",
    )
    parser.add_argument(
        "--stage",
        default=os.environ.get("CROSSFEED_STAGE") or os.environ.get("STAGE") or "",
        help="Crossfeed stage (e.g. staging, production). "
        "Defaults to $CROSSFEED_STAGE or $STAGE.",
    )
    parser.add_argument(
        "--bucket",
        default=os.environ.get("REPORTS_BUCKET_NAME") or "",
        help="S3 bucket name. Defaults to $REPORTS_BUCKET_NAME.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would be uploaded and invoked without doing anything.",
    )

    args = parser.parse_args()

    attach_paths = [Path(p) for p in args.attach]
    errors = _preflight(args, attach_paths)
    if not args.stage:
        errors.append("--stage is required (or set $CROSSFEED_STAGE / $STAGE)")
    if not args.bucket:
        errors.append("--bucket is required (or set $REPORTS_BUCKET_NAME)")
    if errors:
        for e in errors:
            sys.stderr.write(f"ERROR: {e}\n")
        return 1

    job_id = args.job_id.strip() or _generate_job_id()
    function_name = f"crossfeed-{args.stage}-peAdHocMailerController"

    body_html = (
        Path(args.body_html).read_text(encoding="utf-8") if args.body_html else ""
    )
    body_text = (
        Path(args.body_text).read_text(encoding="utf-8") if args.body_text else ""
    )
    manifest = _build_manifest(args.subject, body_html, body_text)

    lambda_payload = {
        "jobId": job_id,
        "orgs": args.orgs,
    }
    if args.summary_to:
        lambda_payload["summaryTo"] = args.summary_to
    if args.test_emails:
        lambda_payload["testEmails"] = args.test_emails

    # Dry-run: print plan and exit
    if args.dry_run:
        sys.stdout.write("=== DRY RUN ===\n")
        sys.stdout.write(f"\nJob ID:   {job_id}\n")
        sys.stdout.write(f"Bucket:   {args.bucket}\n")
        sys.stdout.write(f"Function: {function_name}\n")
        sys.stdout.write("\nWould upload:\n")
        sys.stdout.write(f"  s3://{args.bucket}/ad-hoc-mailer/{job_id}/manifest.json\n")
        for p in attach_paths:
            sys.stdout.write(
                f"  s3://{args.bucket}/ad-hoc-mailer/{job_id}/attachments/{p.name}\n"
            )
        sys.stdout.write("\nManifest contents:\n")
        sys.stdout.write(json.dumps({"subject": manifest["subject"]}, indent=2) + "\n")
        if body_html:
            sys.stdout.write(f"  html_body: ({len(body_html)} chars)\n")
        if body_text:
            sys.stdout.write(f"  text_body: ({len(body_text)} chars)\n")
        sys.stdout.write("\nLambda payload:\n")
        sys.stdout.write(json.dumps(lambda_payload, indent=2) + "\n")
        return 0

    # Third-Party Libraries
    import boto3  # pylint: disable=import-outside-toplevel

    s3 = boto3.client("s3")
    lambda_client = boto3.client("lambda")

    sys.stdout.write(f"Job ID: {job_id}\n")
    sys.stdout.write(
        f"Uploading manifest → s3://{args.bucket}/ad-hoc-mailer/{job_id}/manifest.json\n"
    )
    _upload_manifest(s3, args.bucket, job_id, manifest)

    for path in attach_paths:
        key = f"ad-hoc-mailer/{job_id}/attachments/{path.name}"
        sys.stdout.write(f"Uploading attachment → s3://{args.bucket}/{key}\n")
        _upload_attachment(s3, args.bucket, job_id, path)

    sys.stdout.write(f"\nInvoking {function_name}...\n")
    result = _invoke_lambda(lambda_client, function_name, lambda_payload)

    status = result.get("statusCode")
    if status != 200:
        sys.stderr.write(f"Lambda returned {status}:\n")
        sys.stderr.write(json.dumps(result, indent=2) + "\n")
        return 1

    body = json.loads(result.get("body", "{}"))
    sys.stdout.write(f"Started: {body.get('tasksStarted', '?')} task(s)\n")
    sys.stdout.write(
        "\nTo monitor: check CloudWatch log group for the pe-worker ECS cluster\n"
    )
    sys.stdout.write(f"Job ID for reference: {job_id}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

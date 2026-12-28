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


def _check_duplicate_attachments(
    s3, bucket: str, job_id: str, attach_paths: list[Path]
) -> list[str]:
    """Return filenames that already exist under the job's attachments prefix in S3."""
    prefix = f"ad-hoc-mailer/{job_id}/attachments/"
    local_names = {p.name for p in attach_paths}
    duplicates = []
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            name = os.path.basename(obj["Key"])
            if name in local_names:
                duplicates.append(name)
    return duplicates


def _list_job_s3_contents(s3, bucket: str, job_id: str) -> list[str]:
    """Return all attachment filenames currently in S3 for this job."""
    prefix = f"ad-hoc-mailer/{job_id}/attachments/"
    names = []
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            name = os.path.basename(obj["Key"])
            if name:
                names.append(name)
    return sorted(names)


def _confirm(prompt: str) -> bool:
    """Prompt the user and return True only if they answer 'y' or 'Y'."""
    sys.stdout.write(prompt)
    sys.stdout.flush()
    return sys.stdin.readline().strip().lower() == "y"


def _preflight(args, attach_paths: list[Path]) -> list[str]:
    errors = []
    if not args.subject.strip():
        errors.append("--subject cannot be empty")
    if not args.orgs.strip():
        errors.append("--orgs cannot be empty")
    if args.test_emails is not None and not args.test_emails.strip():
        errors.append(
            "--test-emails cannot be blank; omit it or provide at least one address"
        )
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
        default=None,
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
        "--dry-run",
        action="store_true",
        help="Print what would be uploaded and invoked without doing anything.",
    )
    parser.add_argument(
        "--yes",
        "-y",
        action="store_true",
        help="Skip the confirmation prompt (for non-interactive/scripted use).",
    )

    args = parser.parse_args()

    bucket = os.environ.get("REPORTS_BUCKET_NAME") or ""
    attach_paths = [Path(p) for p in args.attach]
    errors = _preflight(args, attach_paths)
    if not args.stage:
        errors.append("--stage is required (or set $CROSSFEED_STAGE / $STAGE)")
    if not bucket:
        errors.append("REPORTS_BUCKET_NAME environment variable is not set")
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
        sys.stdout.write(f"Bucket:   {bucket}\n")
        sys.stdout.write(f"Function: {function_name}\n")
        sys.stdout.write("\nWould upload:\n")
        sys.stdout.write(f"  s3://{bucket}/ad-hoc-mailer/{job_id}/manifest.json\n")
        for p in attach_paths:
            sys.stdout.write(
                f"  s3://{bucket}/ad-hoc-mailer/{job_id}/attachments/{p.name}\n"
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
    from botocore.exceptions import (  # pylint: disable=import-outside-toplevel
        ClientError,
    )

    s3 = boto3.client("s3")
    lambda_client = boto3.client("lambda")

    # Refuse to reuse a job ID that already has a manifest in S3 — the manifest
    # is always uploaded, so its presence means this job ID was used before.
    manifest_key = f"ad-hoc-mailer/{job_id}/manifest.json"
    try:
        s3.head_object(Bucket=bucket, Key=manifest_key)
        sys.stderr.write(
            f"ERROR: Job ID '{job_id}' already exists in S3 "
            f"(s3://{bucket}/{manifest_key}).\n"
            "Use a different --job-id or remove the existing job from S3 first.\n"
        )
        return 1
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "404":
            raise

    # Refuse to overwrite attachments already uploaded for this job.
    if attach_paths:
        duplicates = _check_duplicate_attachments(s3, bucket, job_id, attach_paths)
        if duplicates:
            sys.stderr.write(
                "ERROR: The following attachments already exist in S3 for "
                f"job '{job_id}' and would be overwritten:\n"
            )
            for name in duplicates:
                sys.stderr.write(f"  {name}\n")
            sys.stderr.write(
                "Use a different --job-id or remove the existing files from S3 first.\n"
            )
            return 1

    sys.stdout.write(f"\nJob ID:   {job_id}\n")
    sys.stdout.write(f"Subject:  {args.subject}\n")
    sys.stdout.write(f"Orgs:     {args.orgs}\n")
    if args.test_emails:
        sys.stdout.write(f"Sending TO (test override): {args.test_emails}\n")
    else:
        sys.stdout.write("Sending TO: real org contacts from cyhy_contacts\n")
    if attach_paths:
        sys.stdout.write("Attachments:\n")
        for p in attach_paths:
            sys.stdout.write(f"  {p.name}\n")
    else:
        sys.stdout.write("Attachments: none\n")
    sys.stdout.write("\n")

    if not args.yes and not _confirm("Proceed? [y/N]: "):
        sys.stdout.write("Aborted.\n")
        return 0

    sys.stdout.write(
        f"Uploading manifest → s3://{bucket}/ad-hoc-mailer/{job_id}/manifest.json\n"
    )
    _upload_manifest(s3, bucket, job_id, manifest)

    for path in attach_paths:
        key = f"ad-hoc-mailer/{job_id}/attachments/{path.name}"
        sys.stdout.write(f"Uploading attachment → s3://{bucket}/{key}\n")
        _upload_attachment(s3, bucket, job_id, path)

    # Verify S3 state before invoking — show what the Lambda will actually find,
    # including any files that were already in S3 before this run.
    s3_attachments = _list_job_s3_contents(s3, bucket, job_id)
    sys.stdout.write(f"\nS3 contents for job '{job_id}':\n")
    sys.stdout.write(f"  Subject:  {args.subject}\n")
    if s3_attachments:
        sys.stdout.write("  Attachments the Lambda will send:\n")
        for name in s3_attachments:
            sys.stdout.write(f"    {name}\n")
    else:
        sys.stdout.write("  Attachments: none\n")
    sys.stdout.write("\n")

    if not args.yes and not _confirm(
        "Confirm: send these attachments to the listed orgs? [y/N]: "
    ):
        sys.stdout.write(
            "Aborted. Uploaded files remain in S3 — reuse the same --job-id "
            "to retry or delete them manually.\n"
        )
        return 0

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

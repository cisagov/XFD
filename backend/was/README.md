# WAS Reporting

Start with the [operator setup and command runbook](docs/operator-setup-and-commands.md)
for checkout, environment setup, build verification, menu use, production and
test Make commands, troubleshooting, updates, and rollback guidance.

## Documentation map

- [Operator setup and command runbook](docs/operator-setup-and-commands.md):
  clone, configure, build, validate, operate, troubleshoot, update, and recover.
- [Biweekly host rebuild cycle](docs/host-rebuild-cycle.md): capture, review,
  rebuild, verify, cut over, and retain rollback evidence for Ubuntu 24.04.
- [Operator menu workflows](docs/operator-menu.md): current interactive menu
  choices and their safeguards.
- [Capacity testing](docs/capacity-testing.md): isolated database reset,
  parallel test execution, continuation, evidence, and interpretation.
- [Manual report recovery](docs/manual-report-recovery.md): guarded recovery for
  supported password-validation and Qualys read-timeout failures.
- [Standalone reports](docs/standalone-reports.md): reports for Qualys tags that
  are intentionally outside stakeholder enrollment and automatic batches.
- [Daily report tracker schema](docs/daily_report_tracker_schema.md): canonical
  schema ownership, tracker fields, related tables, and read-only verification.
- [Live Qualys equivalence runbook](docs/live_qualys_equivalence_runbook.md):
  controlled evidence for approved-baseline comparison and end-to-end validation.
- [Qualys API inventory](docs/qualys_api_inventory.md): active and deliberately
  disabled API calls, request handling, and operational risk.
- [Legacy workflow migration](docs/legacy_workflow_migration.md): historical
  source mapping and the current replacement entry points.
- [Authoritative email implementation](wasDailyWasReportMailer_20260910160638/README.md):
  approved template composition, subjects, conditional sections, the September
  30 sender notice, addresses, attachments, and customer examples.

Update the relevant runbooks in the same review as any behavior, command,
schema, configuration, safeguard, or side-effect change.

## Django Development Setup

The Django project is located at `src/was_django_project`. First create the
ignored local environment file from the tracked placeholder inventory:

```bash
cd backend/was
./scripts/create-local-env.sh
```

Replace every placeholder in `.env` with an approved local-development value,
use a unique `DJANGO_KEY`, retain `IS_LOCAL=true`, and never commit `.env` or
populated credentials. Then create and activate a local uv-managed virtual
environment, install the WAS requirements and package, load `.env`, and start
the development server:

```bash
cd backend/was
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -r requirements.txt
uv pip install --editable .
uv run --env-file .env python src/was_django_project/manage.py check
uv run --env-file .env python src/was_django_project/manage.py runserver \
  127.0.0.1:8000
```

The Django settings require access to an approved development PostgreSQL
database through the `WAS_DB_*` values in `.env`. Do not use production database
credentials for local development. Network access to the configured database
must be established before running migrations, database-backed tests, or pages
that query application data.

Run the Django smoke tests from `backend/was` with the virtual environment
active:

```bash
uv run --env-file .env python src/was_django_project/manage.py test \
  accounts audit core operations qualys_admin reports stakeholders tracker
```

The initial smoke tests do not access PostgreSQL. Future model and integration
tests may create and remove the configured test database, so confirm that the
test credentials and database name are isolated before running them.

For isolated load testing and production timing metrics, see
[Capacity testing](docs/capacity-testing.md). The target is 600 report outcomes
within eight hours through persisted SES acceptance, with no operational tracker
updates during the isolated test. Keep capacity database settings as
`TEST_WAS_DB_*` alongside normal `WAS_DB_*` settings only in the private,
Git-ignored `.env` on EC2. The tracked `dev.env` is a placeholder-only key
inventory and must never contain populated credentials. The capacity launcher
selects the test database;
normal commands retain their ordinary database settings. See the guide for all
seven required test settings and isolation prerequisites.
Use `make capacity-start`, `make capacity-continue`, or the explicitly destructive
`make capacity-start-over`, with `TEST_RECIPIENTS` and `APPLY=1` to execute.
Counts and new run IDs are automatic by default; omitting `APPLY=1` previews only.
Capacity `BATCH_DAYS_BACK` must be a positive integer. `1` means today only and
`7` means today plus the previous six calendar days. Capacity trials do not
accept `all` because their workload must remain bounded. `BATCH_WORKERS` must be
between `1` and `30`.

For non-enrolled Qualys tags, see [Standalone reports](docs/standalone-reports.md)
for the separate menu path, saved delivery address, and comprehensive schema
reference. Verify each target database against that schema before enabling the
workflow; a confirmation for another environment is not migration evidence.

WAS Reporting generates Web Application Scanning PDF reports from Qualys data.
The production implementation runs from `src/was_reports` and
`src/was_mailer`. Historical runtime source is no longer tracked. A fresh
checkout does not contain the former runtime directories or files. Any local,
ignored copies are operator-owned reference material only, are unsupported, and
must not be invoked by an operational command.

## Quick Start: Docker On EC2

Operators need Git, Make, a running Docker engine, and approved repository
access. Host production and applied capacity batches also require `tmux`.
Python and a uv environment are not required on the host for container-only
commands. The EC2 instance also needs database and Qualys connectivity, S3
permissions, and permission to assume the configured SES sending role.
The multi-container batch Make commands are an exception: `recent-scan-batch`
and the capacity commands share a host-side coordinator workflow that requires
the project's Python environment and installed requirements (`make install`).

### First Checkout And Build

From your EC2 home directory, clone the branch under review using your approved
GitHub SSH access. The example below is for branch validation only. A feature
branch is not production deployment authorization. For production, use the
approved deployment ref or commit recorded in the change record. Do not repeat
the clone if this checkout already exists; use the update cycle below instead.

```bash
mkdir -p ~/code
cd ~/code
git clone --branch cd_WAS_update --single-branch \
  git@github.com:cisagov/XFD.git was_report
cd was_report
"$HOME/.local/bin/uv" venv \
  --python 3.12.14 \
  --seed \
  was_report
cd backend/was
../../was_report/bin/python --version
../../was_report/bin/python -m pip --version
make install
make host-shell-preview
make host-shell-install APPLY=1
make host-operator-scripts-preview
make host-operator-scripts-install APPLY=1
./scripts/create-local-env.sh
```

Populate `.env` using the **Local Environment File** instructions below before
running any commands against live services. The setup script will not overwrite
an existing `.env`. Never commit credentials or paste them into logs.

```bash
make build
make menu
```

For an approved standalone functional test, select **Report generation**, then
**4, Generate an on-demand report to S3 (optional email)**. Enter the approved stakeholder tag and,
if emailing, an address configured as an email-enabled functional-test
recipient. Leave the tracker ID blank unless intentionally linking an existing
test tracker row. This generates a PDF, archives it to S3, and optionally emails
it to analysts. It does not require recent-scan eligibility and does not deliver
directly to customers.

### Update And Rebuild Cycle

Finish or reconcile active report jobs before updating. Inspect the checkout
first. Confirm that its ref and commit match the approved change record and
resolve any local source changes before pulling. Do not discard local work or
force-reset it. The pull example below applies only while validating the branch
under review; use the approved deployment ref for production.

```bash
cd ~/code/was_report
git branch --show-current
git status --short
git pull --ff-only origin cd_WAS_update
cd backend/was
make build
make menu
```

Only continue if the pull and build succeed. Pulling source does not update the
container image. Rebuild after Python, dependency, template/resource, Dockerfile,
or worker-script changes. Menu and Make commands do not rebuild automatically.
Already-running containers retain their original image; new runs use the newly
built image.

The current operational database is expected to have the schema required by the
checked-out code. `schema/stakeholders_table_creation.sql` is the comprehensive
definition for a new database. Do not run that full creation script against an
existing database. The application does not apply migrations automatically;
have a database administrator compare an existing environment with the
comprehensive schema and apply an approved, environment-specific additive change
before deploying incompatible code.

Changes only to `.env` do not require a build; start a new container to load
them. Compare updated `dev.env` with your local configuration after pulls and
add required keys without replacing secrets. Documentation-only changes do not
require rebuilding. After an approved live test, verify the S3 object, database
run status, inbox delivery, and PDF content, not just the exit code.

## Workstation Access To The WAS EC2

Cross-platform Python access scripts are located in
`scripts/awsAccessScripts`. They replace the local Bash, GNU Screen, `lsof`,
and `nc` workflow for Windows users while also supporting macOS and Linux.
Workstations still require Python 3.10 or newer, AWS CLI v2, the AWS Session
Manager plugin, OpenSSH, an approved AWS CLI profile, and the approved SSH key
pair. Detailed setup is in `scripts/awsAccessScripts/README.md`.

From Windows PowerShell, set the WAS instance ID for the current window and run:

```powershell
cd scripts\awsAccessScripts
$env:INSTANCE_ID_WAS = "i-replace-with-approved-instance-id"
py .\checkAccessorWAS.py
py .\sshConnectWAS.py
```

The tunnel listens on local port `7777`. Diagnostics are retained at
`%USERPROFILE%\.was-access\tunnel.log`. Use `WAS_AWS_PROFILE` when the approved
AWS profile is not named `default`; do not add access keys or instance IDs to
the repository.

## Current Architecture

- `was-report-batch` is the default container command for scheduled reports.
- `was-reports` generates or manages one stakeholder report.
- `src/was_reports/commands` contains container command implementations. The
  report generator validates CLI input and calls only the production pipeline.
- `src/was_reports/qualys` provides the WAS-owned Qualys API boundary and
  migrated report-data helpers
  for tag lookup, app counts, report creation, XML download, status checks, and
  temporary report cleanup.
- `src/was_reports/reporting` contains report retrieval, transformation,
  metrics, artifacts, charts, LaTeX rendering, PDF security, and comparison.
- `src/was_reports/storage` uploads scheduled encrypted reports to S3 and
  materializes them in private temporary directories for email delivery.
- `src/was_reports/resources` contains the production report template, Qualys
  XML templates, images, fonts, PDF backgrounds, watermark, and redaction
  helpers.
- `src/was_reports/tracker` contains Qualys schedule and scan discovery,
  scan-slice consolidation, assignee allocation, Postgres tracker updates, and
  CSV export logic.
- `src/was_reports/data/stakeholders.py` reads stakeholder report metadata and
  updates scan status fields in Postgres.
- `src/was_reports/data/report_runs.py` records scheduled report execution
  status in Postgres.
- `src/was_reports/data/daily_report_tracker.py` records daily tracker rows and
  assignee digest email status in Postgres.
- `src/was_reports/data/assignees.py` reads and maintains report assignees in
  Postgres.
- `src/was_reports/data/special_cases.py` reads active special-case tag values
  from Postgres for upstream tracker logic.
- `src/was_reports/tracker/tracker_csv.py` exports tracker rows as CSV for email
  attachments or operator review.
- `src/was_reports/tracker/assignments.py` assigns tracker rows to active assignees
  using round-robin distribution.
- `src/was_reports/utils/database.py` creates Postgres connections from
  environment variables.
- `src/was_reports/utils/passwords.py` generates and validates WAS report
  passwords.
- `worker/was-report-start.sh` runs the scheduled report batch command.

## Local Environment File

Create a local `.env` file from the checked-in template:

```bash
cd backend/was
./scripts/create-local-env.sh
```

The script copies `dev.env` to `.env`, sets local file permissions to `600`, and
refuses to overwrite an existing `.env`. Replace all placeholder values before
running WAS.

The tracked `dev.env` file is the authoritative environment-key inventory and
must remain placeholder-only. Never put populated credentials or other
environment-specific secrets in it. The grouped example below is a reading aid,
not a replacement for comparing `dev.env` with the ignored `.env` after every
update. Preserve existing `.env` secrets and values when adding newly required
keys.

```bash
WAS_DB_HOST=replace-me-rds-endpoint
WAS_DB_NAME=was
WAS_DB_USERNAME=was_app
WAS_DB_PASSWORD=replace-me
WAS_DB_PORT=5432
WAS_DB_SSLMODE=require
WAS_DB_CONNECT_TIMEOUT_SECONDS=10
TEST_WAS_DB_HOST=replace-me-rds-endpoint
TEST_WAS_DB_NAME=was_capacity_test
TEST_WAS_DB_USERNAME=was_capacity_test_user
TEST_WAS_DB_PASSWORD=replace-me
TEST_WAS_DB_PORT=5432
TEST_WAS_DB_SSLMODE=require
TEST_WAS_DB_CONNECT_TIMEOUT_SECONDS=10
WAS_QUALYS_USERNAME=replace-me
WAS_QUALYS_PASSWORD=replace-me
WAS_QUALYS_HOSTNAME=replace-me-qualys-hostname
WAS_QUALYS_MAX_ATTEMPTS=4
WAS_QUALYS_REQUEST_TIMEOUT_SECONDS=120
WAS_QUALYS_AUTH_RETRY_DELAY_SECONDS=5
WAS_QUALYS_RETRY_BASE_DELAY_SECONDS=1
WAS_QUALYS_RETRY_MAX_DELAY_SECONDS=30
WAS_QUALYS_RETRY_JITTER_RATIO=0.25
WAS_QUALYS_CREATE_RECONCILE_TIMEOUT_SECONDS=1800
WAS_QUALYS_CREATE_RECONCILE_POLL_SECONDS=30
WAS_QUALYS_REPORT_XML_MAX_BYTES=10737418240
WAS_QUALYS_REPORT_XML_MIN_FREE_BYTES=5368709120
WAS_QUALYS_DETAIL_PDF_MAX_BYTES=10737418240
WAS_QUALYS_DETAIL_PDF_MIN_FREE_BYTES=5368709120
WAS_QUALYS_REPORT_POLL_SECONDS=60
WAS_QUALYS_REPORT_PROGRESS_SECONDS=300
WAS_QUALYS_REPORT_POLL_TIMEOUT_SECONDS=0
WAS_OPERATION_HEARTBEAT_SECONDS=30
WAS_REPORT_RUN_STALE_SECONDS=300
WAS_EMAIL_CLAIM_STALE_SECONDS=300
BATCH_DAYS_BACK=7
WAS_LOG_DIRECTORY=/output/logs
WAS_LOG_RETENTION_DAYS=14
WAS_LOG_MAX_BYTES=10485760
WAS_LOG_BACKUP_COUNT=5
WAS_RESOURCE_ROOT=/WAS_REPORT_RESOURCES
WAS_OUTPUT_DIRECTORY=/output
WAS_WORKSPACE_ROOT=/tmp/was-report-workspaces
WAS_REPORT_STAGING_DIRECTORY=/tmp/was-report-storage
WAS_REPORT_STORAGE=s3
WAS_REPORTS_BUCKET_NAME=replace-me-approved-environment-bucket
WAS_REPORTS_PREFIX=was_reports
WAS_REPORTS_S3_ENCRYPTION=bucket-default
WAS_REPORTS_KMS_KEY_ID=
WAS_PASSWORD_LENGTH=24
AWS_DEFAULT_REGION=us-east-1
WAS_EMAIL_SOURCE=verified-sender@example.gov
WAS_SES_ROLE_ARN=arn:aws:iam::246048611598:role/SesSendEmail-cyber.dhs.gov
```

The current database default, `WAS_DB_SSLMODE=require`, encrypts the PostgreSQL
connection but does not verify the database server certificate or hostname.
Use an approved CA and `verify-full` when the deployed database supports that
configuration. Do not describe the default as server-identity-verified TLS.

Long-running report generation and report-email delivery refresh database lease
timestamps every `WAS_OPERATION_HEARTBEAT_SECONDS`. A generation claim with no
heartbeat for `WAS_REPORT_RUN_STALE_SECONDS` is marked failed before new work is
claimed. A stale SES claim is placed on hold because delivery may have succeeded,
so the software never blindly resends an uncertain email. Tracker-linked report
failures are marked for manual handling with a safe failure summary, which is
included in the complete batch's assignee digest.

Generation and email claims carry unique ownership tokens. An expired worker
cannot update a replacement worker's state. Heartbeat failures stop subsequent
side effects rather than silently continuing. S3 keys include a generation token
so an old worker cannot overwrite the replacement artifact. If upload succeeds
but database completion is uncertain, retain the object and preserve the run
evidence; do not delete the object or resend email blindly. There is no general
operator command for this state, so escalate for a reviewed recovery decision.
SES SDK-level retries are disabled for delivery requests, so an uncertain send
is not repeated internally before the application can place it on hold.

All WAS commands log to container stdout for `docker logs`. When `/output` is
mounted, the same messages are retained on the host under `local-output/logs/`.
Standalone commands write timestamped `was-reporting-*.log` files. Coordinated
production and capacity batches instead write one deterministic set under
`local-output/logs/batches/<batch-id>/`, including coordinator, tracker,
delivery, summary, and numbered worker logs. Each process also writes a private
JSON-lines file with the same records for read-only diagnostics. Logs rotate at
10 MiB and retain five segments. Command startup removes standalone WAS log
files older than 14 days. Change the log settings only when operational
retention requirements differ. Every entry includes the batch, process role,
worker, phase, tag, tracker ID, report-run ID, stable event category, Python
filename, and line number when those values are available. Handled exception
summaries also include `origin=<path>:<line>` for the deepest traceback frame
where the failure originated.

Log files are owner-readable only, including rotated files. Standalone random
suffixes and coordinated role and worker filenames prevent concurrent
containers from sharing a file. Qualys requests log endpoint, elapsed time, and
safe HTTP error metadata.
A final Qualys request failure records the HTTP method, path without query
values, request and response byte counts, SHA-256 digests, status, and approved
response headers. Request bodies, response bodies, query values, authorization,
cookies, tokens, credentials, customer tags, URLs, comments, and vulnerability
findings are not logged. Operators must reproduce a failure from approved
private source data rather than copying a payload from logs. A network failure
that produced no response is identified explicitly. Database failures include
SQLSTATE and available table/column names without SQL values. Connection
establishment is bounded by `WAS_DB_CONNECT_TIMEOUT_SECONDS` (default `10`).
Inventory queries also show which stakeholder count is being retrieved and
progress through the list.

Make targets that mount `local-output` run the container with the invoking
operator's UID and GID. This keeps private host log and export files readable by
that operator without requiring `sudo`. Files created by older root-running
containers retain their existing ownership.

Use the read-only Make targets to inspect a coordinated batch without opening
or combining individual worker files manually:

```bash
make logs-latest
make logs-summary LOG_BATCH_ID="<batch-uuid>"
make logs-errors LOG_BATCH_ID="<batch-uuid>"
make logs-tag LOG_BATCH_ID="<batch-uuid>" LOG_TAG="GLTNMT"
```

Set `LOG_LIMIT` to change the default maximum of 200 displayed records. The
summary groups levels, process roles, and stable events, then prints the newest
error and critical records with their report identities. These commands only
read local log files. They do not query Qualys, alter database state, generate
reports, or send email. Older batches created before structured batch logging
do not contain JSON-lines records and remain available as their original plain
log files.

After all WAS containers have finished, repair an existing root-owned output
tree once from `backend/was`:

```bash
sudo chown -R "$(id -u):$(id -g)" local-output
```

Do not change ownership while a report or mailer container is writing there.

Do not commit `.env`, database passwords, Qualys credentials, or generated
reports.

SES report and tracker-digest delivery assume `WAS_SES_ROLE_ARN` using the
default AWS credential chain, which uses the EC2 instance role when no higher
priority credentials are configured. Temporary SES credentials refresh
automatically in memory. S3 continues using its own default credentials.
No `was-ses` profile, credentials-file mount, or static access keys are required.
The EC2 role must allow `sts:AssumeRole` on the sending role, that role must
trust the EC2 role, and the sending role must permit `ses:SendRawEmail` for the
approved sender identity. Role-assumption failures fail delivery without
falling back to the EC2 role for SES.

`infrastructure/was-reporting.tf` grants the instance permission to assume
`was_reporting_ses_role_arn`. The current external role owner manages its trust.
The optional `infrastructure/was-ses.tf` creates a separate sending role,
trust policy and event destination. It is disabled by default.
After approved provisioning, the deployment owner can retrieve the new ARN
with `terraform output -raw was_ses_sender_role_arn` from the matching state.
Keep the current role until the [WAS SES cutover](docs/ses-sending-and-events.md)
updates the instance policy and runtime together.

On EC2, replace the unused `WAS_SES_PROFILE` entry in `.env` with
`WAS_SES_ROLE_ARN` set to the active role ARN, retain `AWS_DEFAULT_REGION=us-east-1`, and set
`WAS_EMAIL_SOURCE` to your approved sender. Leave the role ARN blank only
when intentionally using default credentials for direct SES delivery.
After pulling code updates, run `make build` before running the mailer or menu.
Verify the actual report mailer with an approved test recipient; an SES
message ID indicates acceptance, not confirmed delivery.

The modern WAS code reads constants from `backend/was/.env` during local
execution. In a container, pass the same file with `docker run --env-file .env`.
Production Qualys clients use the three `WAS_QUALYS_*` values directly and do
not create or read `was_config.txt`. Daily tracker, customer data, and
special-case XLSX paths are no longer required by the active tracker workflow.

If Qualys returns `INVALID_CREDENTIALS`, WAS stops the task immediately
without retrying, even on HTTP `200` or `401`. The command exits with code
`77` and explains that the password is likely expired or incorrect. Verify
`WAS_QUALYS_USERNAME` and `WAS_QUALYS_PASSWORD` before attempting any more
Qualys API tasks. WAS also attempts a dedicated
[analyst alert](docs/operator-setup-and-commands.md#qualys-credential-alerts)
when it receives this code. WAS cannot predict when a password will expire.

Qualys read operations retry transient connection failures, timeouts,
HTTP `429`, and selected HTTP `5xx` responses unless Qualys rejects the
credentials. Retries use capped exponential
backoff with jitter and honor `Retry-After` up to the configured maximum delay.
Read-safe operations retry an HTTP `401` without `INVALID_CREDENTIALS` once
after `WAS_QUALYS_AUTH_RETRY_DELAY_SECONDS`. A second HTTP `401` fails
immediately. Mutating operations never receive this retry.
Create, update, ignore, and delete operations are never blindly retried because
repeating them could duplicate or alter Qualys state. Every generated report
uses a unique name containing its database run ID. If a create response times
out, WAS searches Qualys for that exact name and format for up to
`WAS_QUALYS_CREATE_RECONCILE_TIMEOUT_SECONDS`, recovers the assigned Qualys
report ID, and continues polling. The 30-minute reconciliation window and
30-second search interval accommodate large reports without repeating the
create request or producing excessive report-search traffic. Report-status
polling runs every
`WAS_QUALYS_REPORT_POLL_SECONDS` until Qualys returns `COMPLETE` or a terminal
failure status. Progress is written to the terminal and retained log every
`WAS_QUALYS_REPORT_PROGRESS_SECONDS`. The default value of `0` for
`WAS_QUALYS_REPORT_POLL_TIMEOUT_SECONDS` allows multi-hour reports to continue
without an elapsed-time cutoff. Set a positive number of seconds only when an
environment requires a bounded polling window.

Qualys report XML is streamed to a private file and processed in two bounded-
memory passes. `WAS_QUALYS_REPORT_XML_MAX_BYTES` defaults to 10 GiB and stops a
download that exceeds the configured disk safety limit.
`WAS_QUALYS_REPORT_XML_MIN_FREE_BYTES` defaults to 5 GiB and stops a download
before it consumes the host's reserved free space. Either condition records a
specific failure category in the private batch log. The temporary source file
is removed after success or downstream failure, while its Qualys report ID is
retained when reconciliation may safely resume the work. Size the report
workspace for the configured worker concurrency before a production load test.
The streaming parser disables entity resolution, DTD loading, network access,
DTD validation, and attribute defaults. It rejects an actual document DTD while
allowing inert declaration-like text inside comments or CDATA.

Qualys detail PDFs use the same bounded streaming model.
`WAS_QUALYS_DETAIL_PDF_MAX_BYTES` defaults to 10 GiB and
`WAS_QUALYS_DETAIL_PDF_MIN_FREE_BYTES` defaults to 5 GiB. Each response streams
to a unique mode `0600` partial file, must begin with a PDF signature and contain
an end-of-file marker, and atomically replaces the final path only after
validation. Size, disk-reserve, cancellation, network, and content failures
remove the partial file and preserve any existing final PDF.

Active Qualys detail and XML report IDs, current statuses, and last-poll
timestamps are stored on `was_report_runs`. If a tracker-linked failed run is
reclaimed after a container interruption, report generation reuses those IDs
and resumes polling instead of creating duplicate Qualys reports. The temporary
XML report ID is cleared after Qualys cleanup so a later retry cannot reference
a deleted report. Existing databases require a DBA-reviewed additive change
before deploying code that depends on these columns. Incremental SQL history is
kept locally and is intentionally not distributed in the repository. The
canonical final schema is `schema/stakeholders_table_creation.sql`; do not run
that complete creation file against an existing database.

### Qualys API Rate Limit

The operator-reported Qualys API rate limit for this WAS environment is
**2,000 requests per hour**. Confirm the applicable subscription limit and
its scope with the Qualys administrator before increasing workload concurrency;
this value should not be assumed to apply to every Qualys subscription or API.

Plan concurrent report generation, tracker refreshes, and inventory queries
within that limit, accounting for other clients sharing the same quota. The
retry behavior described above handles throttling responses; it is not a
guarantee that combined workloads stay below 2,000 requests per hour.
Each report generation resolves the stakeholder tag ID and organization
description from one exact Qualys tag lookup. It does not repeat the tag search
for those two values.
Daily tracker refreshes likewise resolve each unique stakeholder tag once and
reuse one immutable, deduplicated tag-ID filter for every scan-search page.
Matched scan executions cannot expand later Qualys pagination requests.

### S3 Report Storage

Scheduled reports use S3 by default. Each encrypted PDF is uploaded to a
run-specific key and the resulting S3 URI is stored in
`was_report_runs.output_path`:

```text
s3://<WAS_REPORTS_BUCKET_NAME>/<WAS_REPORTS_PREFIX>/<YYYY-MM-DD>/<TAG>/<REPORT_RUN_ID>/<FILENAME>
```

The report generator needs `s3:PutObject` for the configured object prefix, and
the mailer needs `s3:GetObject` for that prefix. The active report and mailer
paths do not require `s3:DeleteObject` or `s3:ListBucket`. Grant each process
only the object action it uses through the task or instance role, not an
execution role or static AWS credentials. The configured bucket must block
public access and encrypt data at rest. `WAS_REPORTS_S3_ENCRYPTION=bucket-default`
avoids overriding the bucket policy. Use `AES256` only when the approved policy
explicitly requires SSE-S3. Use `aws:kms` only with an exact approved key ARN in
`WAS_REPORTS_KMS_KEY_ID` and the matching
`was_reporting_reports_kms_key_arn` Terraform input. Bucket versioning,
lifecycle, and retention remain separate, approved governance decisions.

If an S3 upload succeeds but the database completion update is uncertain, the
current workflow retains the object. Do not delete it or retry report generation
or email blindly. Preserve the exact S3 URI, run ID, batch ID, and logs, then
escalate for a reviewed recovery decision after checking database and external
delivery evidence. The customer-email reconciliation command does not reconcile
an uncertain S3 completion.

No bucket name is hardcoded by the runtime. `WAS_REPORTS_BUCKET_NAME` is the
authoritative deployed-environment value, and `WAS_REPORTS_PREFIX` controls the
object prefix. Do not reuse another environment's bucket. Supply the approved
bucket name and prefix-scoped permissions before deployment.

The Terraform-managed role permits only `s3:GetObject` and `s3:PutObject` under
`was_reports/*` and `capacity/*`; it does not grant `s3:DeleteObject`. When a KMS
key is configured, the same role receives only the required decrypt, describe,
and data-key permissions for that exact key. Confirm the bucket policy accepts
the selected runtime encryption mode before production or capacity use.

Existing databases require a DBA-reviewed additive change for the report-run
claim columns and indexes before deploying this code. Use
`schema/stakeholders_table_creation.sql` as the canonical final-state reference,
but do not execute the complete creation file against an existing database.

The unique active-schedule index prevents separate report containers from
generating the same stakeholder schedule concurrently. A transaction-level
stakeholder-tag advisory lock serializes tracker writes, automated claims,
imports, and manual recovery while newest-row eligibility is rechecked. Email
delivery uses an atomic database claim before calling SES. Any exception after the SES request
starts is treated as an uncertain delivery, including a response-parsing error
that occurs before an SES message ID is available. The report run is held for
manual reconciliation rather than being retried automatically. Failures before
the SES request starts remain safely retryable for an ordinary, unheld customer
delivery. A generic direct customer-mailer invocation cannot claim a held run.
Use the guarded delivery-reconciliation command after checking external SES or
mailbox evidence.

For local batch development without AWS access, explicitly select local storage
and mount an output directory:

```bash
docker run --rm \
  --env-file .env \
  -v "$(pwd)/local-output:/output" \
  was-reporting \
  --storage-mode local \
  --limit 1
```

## Install Locally

From the repository root:

```bash
cd backend/was
../../was_report/bin/python -m pip install -r requirements.txt
../../was_report/bin/python -m pip install --no-deps -e .
```

If the virtual environment path differs, replace `../../was_report/bin/python`
with the Python executable for your active `uv` environment.

## Operator Usage

The WAS software runs inside Docker containers, locally or on the WAS EC2
instance. ECS/serverless deployment is future work and is not part of the
current operator workflow.

Use `docker run` when starting a new one-off WAS report container. Use
`docker exec -it` only when a WAS container is already running.

### Generate Due Reports

Generate all due stakeholder reports from `was_stakeholders.next_scheduled`:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  --create-missing-password
```

Limit a test run to one due stakeholder:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  --create-missing-password \
  --limit 1
```

Each scheduled batch report creates a `was_report_runs` record. Successful
reports are marked `completed` with the uploaded S3 URI and artifact type after
S3 upload succeeds. Failed generation or upload attempts are marked `failed`.

### Generate One Report

Run one stakeholder through the same tracked workflow used by the recent-scan
batch:

```bash
make single-report TAG="CUSTOMER_TAG"
```

The command refreshes recent Qualys activity for only that tag. When an
eligible tracker row has not already been emailed, it generates the encrypted
report, uploads it under the current S3 date prefix, sends it through SES, and
sets `report_sent_date` after SES accepts the message. Existing completed but
unsent report runs are also recovered only for the requested tag. If no unsent
tracker gap exists, the command does not create or email a duplicate report.

Equivalent Docker command:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  --recent-scans \
  --tag "CUSTOMER_TAG" \
  --create-missing-password \
  --send-email
```

For development or report comparison, `was-reports` generates a local PDF
without uploading it to S3, emailing the report, or updating the tracker.
On `INVALID_CREDENTIALS`, it still attempts a separate
[analyst alert](docs/operator-setup-and-commands.md#qualys-credential-alerts) through SES.

```bash
docker run --rm \
  --env-file .env \
  -v /local/output:/output \
  was-reporting \
  was-reports \
  --tag "CUSTOMER_TAG"
```

Do not place a production password directly in interactive shell history.
Normal operation resolves the stakeholder password from Postgres by omitting
`--encrypt`. The production route always requires encryption and deletes its
isolated temporary workspace after completion.

Before Qualys credentials are available, run the offline container smoke test.
It uses representative XML with the real Mustache template, static report
assets, chart generators, XeLaTeX compiler, and PikePDF encryption:

```bash
mkdir -p local-output/offline-smoke
docker run --rm \
  -v "$(pwd):/workspace:ro" \
  -v "$(pwd)/local-output/offline-smoke:/offline-output" \
  --entrypoint python \
  was-reporting \
  /workspace/scripts/offline_pipeline_smoke.py \
  --resource-root /WAS_REPORT_RESOURCES \
  --fixture /workspace/tests/fixtures/was_report_sample.xml \
  --output-directory /offline-output
```

This test does not call Qualys or Postgres. A successful result proves local
artifact generation, template compilation, encryption, and publication, but it
does not prove live API compatibility or production data equivalence.

When both live reports are available, compare them without placing the report
password on the command line:

```bash
read -s WAS_REPORT_COMPARISON_PASSWORD
export WAS_REPORT_COMPARISON_PASSWORD
was-compare-reports /path/to/approved-baseline.pdf /path/to/generated.pdf
unset WAS_REPORT_COMPARISON_PASSWORD
```

The command compares encryption state, page count, page dimensions, normalized
page text hashes, selected metadata, and embedded attachment names and hashes.
It recognizes both document names-tree attachments and page-level attachment
annotations produced by XeLaTeX `attachfile2`. It never writes a decrypted
report to disk or prints the password.

Follow `docs/live_qualys_equivalence_runbook.md` for the complete approved
nonproduction production-validation sequence and cleanup checks.

Generate a report and create a stakeholder password if one does not exist:

```bash
docker run --rm \
  --env-file .env \
  -v /local/output:/output \
  was-reporting \
  was-reports \
  --tag "CUSTOMER_TAG" \
  --create-missing-password
```

### Manage Report Passwords

`CUSTOMER_TAG` is a placeholder. Replace it with the exact stakeholder tag
stored in `was_stakeholders.tag`. Quotes are recommended because they are safe
for tags that contain spaces or shell-sensitive characters.

Create a missing password for a stakeholder during report generation:

```bash
docker run --rm \
  --env-file .env \
  -v /local/output:/output \
  was-reporting \
  was-reports \
  --tag "CUSTOMER_TAG" --create-missing-password
```

Change an existing stakeholder password by generating a new password:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  was-reports \
  --tag "CUSTOMER_TAG" --change-password
```

If a WAS container is already running, execute the command inside that
container:

```bash
docker exec -it WAS_CONTAINER_NAME \
  was-reports --tag "CUSTOMER_TAG" --change-password
```

The password remains the stakeholder password until a change request updates it.
Automated report encryption accepts existing passwords containing commas,
hyphens, and literal spaces, including leading and trailing spaces, without
trimming or replacing them. New password creation rules remain unchanged.
Missing passwords and unsupported control characters remain separate errors.
This compatibility does not clear historical MANUAL notes: older generic
`ValueError` failures require cause verification before retrying, and sent or
held deliveries must not be reset merely because a password now validates.
The production pipeline uses the password in-process. The report comparator
reads its password from `WAS_REPORT_COMPARISON_PASSWORD`, so the value does not
need to appear in process arguments.

In the interactive menu, Stakeholder Management option 8 rotates the password
and displays `Operation completed successfully. The new password is
<new_password>`. Option 7 retrieves the currently stored password by exact
stakeholder tag after confirmation. Option 9 securely adds or replaces a
customer-provided report password using hidden double-entry and explicit
confirmation. Customer-provided passwords must contain at least 16 characters,
including an uppercase letter, lowercase letter, number, and special character.
Spaces, commas, and hyphens are not allowed. The menu displays these rules and
explains a validation failure without printing or logging the submitted value.
Generated or retrieved password
values are written only to the interactive terminal output, not to the WAS
application log. Treat the terminal output as sensitive and clear it after
recording the password through the approved process.

### Manage Stakeholder Contacts

Update one or more stakeholder POC fields with explicit confirmation:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  was-stakeholders update-contacts \
  --tag "CUSTOMER_TAG" \
  --was-report-poc "POC NAME" \
  --tech-poc-email "technical.poc@example.gov" \
  --distro-email "distribution@example.gov" \
  --confirm
```

Omit unchanged options. Clear a value with `--clear-was-report-poc`,
`--clear-tech-poc-email`, or `--clear-distro-email`. The command never prints
the contact values and does not modify report passwords or scheduling fields.

### View And Update Stakeholder Rows

Display the current database values for one exact stakeholder tag. The report
password is shown only as configured or missing:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  was-stakeholders show \
  --tag "CUSTOMER_TAG"
```

Update only selected business fields and use `--clear` to store SQL `NULL`:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  was-stakeholders update \
  --tag "CUSTOMER_TAG" \
  --set "customer_name=Updated Customer Name" \
  --set "retired=false" \
  --clear comments \
  --confirm
```

The Stakeholder Management menu provides separate read-only View and
write-enabled Update workflows. View displays the matching row and allows any
displayed field name to be entered to print its complete untruncated value for
copying. Update displays the matching row first, then cycles through every
editable column in database order.
Each interactive edit prompt is prefilled with the current stored value.
Press Enter to retain it, edit the value before pressing Enter to replace it,
enter `CLEAR` to store SQL `NULL`, or enter `CANCEL` to stop without saving.
The workflow validates integer, Boolean, and email values and displays the
updated row afterward.
Stakeholder state values must use an exact uppercase two-letter USPS state or
territory code, such as `WY`. Values such as `wy` or `Wz` are rejected during
single-stakeholder creation, stakeholder updates, and CSV imports. State is
required; use `INTERNATIONAL` for an international stakeholder.
The primary `tag`, `report_password`, `created_at`, and `updated_at` fields are
protected. Use the dedicated password-rotation command for password changes.

The Qualys-integrated stakeholder date fields remain Unix epoch `BIGINT` values
in PostgreSQL. Stakeholder table and full-field displays convert them to
`YYYY-MM-DD HH:MM:SS UTC` and include the original epoch value in parentheses.
This keeps the Qualys and scheduling interfaces stable while making dates
readable to operators.

### Export Stakeholders

Export all non-secret stakeholder columns to an owner-readable CSV:

```bash
make stakeholder-export
```

This writes `local-output/was-stakeholders.csv` with file mode `0600` and
neutralizes spreadsheet formulas in non-password text fields. Report passwords
are excluded by default. Non-secret exports can also be saved directly to the
configured S3 bucket or emailed only to addresses registered as active,
email-enabled WAS assignees. Choose the export destination from the Stakeholder
Management menu, or use one of these commands:

Epoch values in `web_apps_last_updated`, `last_scanned`, `next_scheduled`, and
`onboarding_date` are exported as `YYYY-MM-DD HH:MM:SS UTC` timestamps.

```bash
docker run --rm --env-file .env was-reporting \
  was-stakeholders export-csv --s3

docker run --rm --env-file .env was-reporting \
  was-stakeholders export-csv \
  --email-assignee "analyst@example.gov"
```

S3 exports are encrypted with S3-managed encryption and stored below
`<WAS_REPORTS_PREFIX>/stakeholder_exports/<YYYY-MM-DD>/`. Email export recipients
must exist as active, email-enabled entries in `was_assignees`. The existing
typed confirmation remains required before any destination can include report
passwords. Password-containing exports cannot be emailed.

A complete sensitive export requires two explicit flags and should be moved to
approved encrypted storage immediately after use:

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  --env-file .env \
  -v "$(pwd)/local-output:/output" \
  was-reporting \
  was-stakeholders export-csv \
  --output /output/was-stakeholders-sensitive.csv \
  --include-report-passwords \
  --confirm-sensitive-export
```

Do not email, commit, or place the sensitive CSV in shared storage.

### Import Stakeholders

Stakeholder Management can prepare and atomically import new stakeholder rows
from a DynamoDB CSV export. Existing tags are skipped. Blank values, Boolean
values, state codes, hierarchy order, and database column order are normalized
before insertion. The importer removes one legacy outer quote wrapper and
converts doubled quote sequences (`""`) back to the intended single quote
character (`"`) for wrapped or legacy-length report passwords. All other
password characters, including intentional leading or trailing whitespace, are
preserved exactly. Edge whitespace produces a warning containing the
stakeholder tag but never the password.

### Interactive Operator Menu

Launch the numbered WAS operator menu from `backend/was`:

```bash
make menu
```

The menu groups existing commands into Report Generation, Report Tracker,
and Stakeholder Management. API tracker refresh is in Report Tracker; the slow
inventory operation is no longer a menu option. It supports guided prompts,
confirmation before write or delivery operations, `CLEAR` for removing contact
values, typed confirmation before exporting report passwords, and confirmed
display of a stakeholder report password. Files are written under the mounted
`local-output` directory.

Capacity testing is not available in the menu. Use `make capacity-start`
on the host for separate worker containers, using `TEST_WAS_DB_*` and explicit
test recipients. This does not reset the test database or use customer POC
addresses. Continue and start-over remain separate Make commands.
The capacity commands require the project Python environment
(`make install`, or set `PYTHON` to an already configured interpreter), Docker,
and the rebuilt image. It runs the coordinator on the host and each worker in
its own container, without mounting the Docker socket into a container.
`make recent-scan-batch` uses that same phase engine and worker launcher with
the production database and normal customer delivery. Its tracker refresh uses
the guarded Qualys deletion flow for eligible non-FCEB web applications that
were inaccessible in two consecutive scans. The assignee-test target uses the
production database with an explicit recipient override, but its tracker refresh
is non-destructive and does not delete Qualys web applications. It is not an
isolated capacity test. Capacity workflows are also non-destructive. Both host
workflows save their selected workload
and include completed tracker reports still awaiting delivery. Existing
running or sending operations must be resolved through the supported
customer-delivery reconciliation path or escalated before a new run.

The menu's production delivery choice and a direct `docker run --recent-scans`
command are single-process, non-destructive paths. They do not opt into Qualys
web-application deletion. A row that requires deletion remains `MANUAL` on
those paths. Only the host `make recent-scan-batch` command without test
recipients enables the guarded deletion flow. Use that command only during an
approved production operation, and review the tracker and Qualys deletion
evidence before retrying a failed run.

Quit and Back to main menu are always option `0`, displayed first. Enter `b`
at a submenu selection as an alternate way to return to the main menu.
See [operator menu workflows](docs/operator-menu.md) for the updated options.

Pressing `Ctrl+C` while answering an operation prompt, such as a stakeholder
tag, recipient, password, date, or confirmation, cancels that input workflow
and redraws the same submenu. Pressing `Ctrl+C` at a submenu selection or the
main menu exits `was-menu`.

While a long-running report, batch, or tracker refresh
operation is active, enter `b` and press Enter or press `Ctrl+C` to request
cancellation. The operation stops at its next safe API, polling, lease, upload,
or delivery boundary and then returns to the immediately previous menu. An
active external request is allowed to finish or reach its configured timeout
rather than being terminated during an uncertain side effect. Any created
report run is recorded as failed when cancellation occurs before completion; a
report already archived before the cancellation boundary remains completed.
Review the displayed status and the timestamped application log before
retrying.

Report Generation option 1 asks the operator to choose a delivery mode. Test
mode requires one or more email-enabled functional-test recipient addresses and
delivers all customer report messages and assignee digests only to those
override addresses. One-off email recipients and batch test overrides must
exactly match an email-enabled `was_assignees` row. The row does not need to be
active, allowing development testers to remain excluded from daily assignment
and digest processing. Unknown or email-disabled addresses are rejected before
report processing, and the operator receives a specific correction message.
A successful test delivery still marks its report run and linked tracker row as
sent, so operators must use it only for approved test data. Production mode uses
the customer technical and distribution addresses and requires the operator to
type `SEND CUSTOMER REPORTS` before the batch starts. In the menu, production
describes customer delivery, not Qualys deletion behavior. The operator can also
enter a positive maximum report count, such as `25`, or accept `all` to process
every eligible report. The limit applies after eligibility and duplicate checks.

The menu is a thin interface over the same Python command and data-service
functions used by direct CLI commands. Operators can therefore use either the
menu or commands such as `was-tracker`, `was-stakeholders`, and
`was-report-batch` without changing application behavior. Future customer
onboarding prompts should be added under Stakeholder Management and reuse the
same validation and database service layer.

## Container Usage

Build the image from `backend/was`:

```bash
make build
```

Run `make build` after pulling application changes or modifying Python code,
dependencies, the `Dockerfile`, packaged resources, or worker scripts. Commands
such as `make menu` use the existing `was-reporting` image and do not rebuild it
automatically. A rebuild is not required when only `.env` values change because
Docker loads that file when each container starts.

The image pins the Python base image by version and digest, and runtime Python
requirements use exact versions. Dependency updates must be reviewed, scanned,
tested, and committed explicitly; a rebuild must not silently resolve a newer
runtime dependency set.

The image normalizes packaged source and resource permissions during the build
so operators can run commands with the host user's UID instead of container
root, even when the checkout was created with a restrictive host `umask`.
The `Dockerfile` declares the unprivileged `was-reporting` runtime user.
Supported Make targets that write host-mounted output continue to override that
identity with the invoking operator's UID and GID so private artifacts remain
readable without `sudo`. Direct image execution remains non-root by default.

Smoke test the container command routing without database or Qualys access:

```bash
docker run --rm was-reporting --help
docker run --rm was-reporting was-reports --help
```

Run the scheduled report batch container:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  --create-missing-password
```

The batch uses private temporary storage while generating each PDF, uploads the
encrypted report to S3, and removes the temporary local copy.

### Run The Recent-Scan Batch

The operational batch first updates `was_daily_report_tracker` from recently
completed Qualys scan schedules. It then selects automated rows with a
`Finished` or `Error` consolidated result where `report_sent_date` is empty and
no `was_report_runs` record is already linked. An `Error` result is not itself a
manual trigger: available reports are generated and the approved Qualys-error
section lists affected web applications. Each tracker row is claimed once,
generated, uploaded, emailed, and stamped with the report sent date. Explicit
manual configuration, missing stakeholder or inventory data, consolidation
failures, and exhausted report-generation failures remain `MANUAL` for the
assigned analyst.

Dependent child tags retain their own Qualys target, tracker identity, report
filename, and customer-facing tag. An exact stakeholder row always supplies its
own report password, POC and delivery addresses, customer name, reporting
policy, and scan metadata, even when its `parent_tag` hierarchy field is set.
Only when no exact stakeholder row exists does the batch recursively remove the
last underscore-delimited component and use the longest enrolled parent tag.
That governing parent supplies the dependent child's customer information and
receives its scan metadata when the child scan is newer than the stored value.
A missing child Qualys tag ID never falls back to the parent's tag ID.
Generation or delivery failures remain attached to the child tracker row and
are available to the guarded manual workflow.

Qualys schedules without an actual launch timestamp are skipped. If an ad hoc
schedule has no next launch date and its primary schedule also has no next
launch date, that schedule is logged with its ID, name, and tag and skipped so
the remaining batch can continue.

Existing databases require a DBA-reviewed additive change for the tracker link
before using this mode. The canonical final-state definition is in
`schema/stakeholders_table_creation.sql`.

Run the complete recent-scan batch and send reports plus analyst digests:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  --recent-scans \
  --create-missing-password \
  --continue-on-error \
  --send-email \
  --send-assignee-digests
```

The direct `docker run` command above uses one report-generation process. For
the production EC2 batch, use the Make target to refresh the tracker once and
run disjoint report partitions in multiple containers:

```bash
make recent-scan-batch
```

The host Make target submits a detached `tmux` session. Its successful return
confirms submission, not batch success. Do not wrap it in `nohup`; `tmux`
provides detachment, and a redirected launcher file captures only launcher
output, not the retained coordinator console. Use the status, console, and log
commands below to confirm that the coordinator started and reached each phase.

Some invalid inputs fail before the coordinator can create batch state. An
invalid production `BATCH_DAYS_BACK` value fails before a `tmux` session is
created. Invalid worker counts, test recipients, database configuration, or
other startup validation can fail inside the detached session before tracker
refresh or preflight. In either case, no tracker-completion email or final
summary is produced because no batch ran. Inspect the launcher output and then
the session status, console, and batch logs. Correct the input or environment
only after confirming that no external work began. Do not treat a missing
summary by itself as authorization to retry.

`BATCH_WORKERS` defaults to `30` and must be between `1` and `30`. Each worker
container receives a non-overlapping stakeholder partition so two reports for
the same stakeholder cannot run concurrently. A shared stakeholder-tag advisory
lock serializes tracker writes and report claims, and the claim rechecks that it
still represents the newest eligible execution. Existing unique database claims
prevent duplicate tracker-row report runs. A worker emails each report after successful
S3 archival. After a normal worker shutdown, one mailer container retries
remaining completed deliveries and another sends the shared final analyst
summary. A separate shared summary is sent after tracker refresh and preflight.
Reduce the worker count if Qualys throttling or account-level capacity becomes
visible. The documented 2,000-request-per-hour Qualys limit still applies to the
combined worker pool.

If a worker exits with code `77`, the coordinator stops the other workers
and skips the shared delivery retry. If worker shutdown or the release of
generation and email claims cannot be confirmed, the production batch stays
open and its final summary remains pending. Preserve the batch directory and
follow the [interrupted batch recovery instructions](docs/operator-setup-and-commands.md#recover-a-reboot-interrupted-production-batch)
after correcting the credentials.

The production Make target searches Qualys from three days before the latest
tracker update and limits automated report work to exactly seven calendar dates,
including today. Override these independent windows when necessary:

Daily discovery selects only the latest execution per schedule, combining its
scan slices across all response pages before deciding whether it is complete.
Before requesting scan slices, discovery checks tracker evidence for each
schedule's latest execution and excludes already-handled matches. This follows
the legacy ordering without treating a recurring schedule ID as permanently
processed. Unresolved or ambiguous matches remain available for further checks.
The read-only preview reports the number excluded before the scan search.
The schedule's latest numbered run name identifies its slices. Schedule-level
and slice-level launch timestamps need not match, so timestamp ordering does not
override an exact latest-run-name match.
It does not fall back to older executions when the latest is incomplete or
already handled. Missing evidence for the schedule's latest execution is held
instead of substituting an older run. Manual report generation is unchanged.
Increasing the discovery lookback does not enable older-run recovery.

Tracker execution identity must come from the schedule's latest launch, not
from individual slice launch timestamps. Earlier discovery code used each
slice timestamp in its execution key, so slices of one numbered run could
produce different keys and pass the unique-key constraint. Grouping slices by
numbered run reduced that problem, but choosing the earliest returned slice
still made identity depend on which slices were visible. The current guard
anchors the key to the schedule launch and holds conflicting existing numbered
run identities for manual reconciliation. It does not delete or merge existing
rows. Apply this behavior to every running worker before resuming refreshes;
an older process does not acquire the new safeguards merely because files have
been updated.

Explicit MULTI parents are excluded from per-target aggregation. A visible
parent or schedule parent with a known status other than Finished holds the
run for review or a later refresh; a parent-only response cannot create a
successful tracker result. This does not independently prove that Qualys
returned every expected child. Parent-child grouping still uses the normalized
numbered scan name, not a newly verified API parent-ID relationship. Missing or
renamed numbered-run identities also limit historical overlap detection.
Validate representative live MULTI and SINGLE responses before treating these
unit-tested safeguards as full API parity.

Slice result aggregation uses the operator-approved priority: Scan Results
Invalid, Scan Internal Error, No Web Service, No Host Alive, Service Error,
Time Limit Reached, Successful. No Host Alive remains an inaccessible-target
result. Empty, unknown, or incomplete inputs cannot become Successful. This
priority is an explicit correction to the archived legacy behavior, which
placed Service Error ahead of No Web Service.

The tracker requires a slice web-application URL only when that URL is needed
for an inaccessible-target or Qualys-error customer list. Successful, Service
Error, and Time Limit Reached slices remain valid when Qualys omits that unused
URL. A missing required URL holds the execution for a later refresh rather than
persisting a misleading MANUAL row.

If the sensitive-finding API explicitly returns `OTHER_ERROR`, Attachment 7
contains its CSV headings with no data rows. Partial findings from earlier
pages or the other sensitive-finding query are discarded, and the rest of the
report continues. A warning identifies the unavailable attachment without
logging finding contents. Authentication failures, network failures, malformed
responses, and unrelated API errors are not suppressed. A blank attachment in
this case does not mean that the scan found no sensitive data.

Historical recovery is separate from daily discovery. The guarded
`recover-manual-reports` command accepts explicit tracker IDs only for
log-confirmed historical password-validation or safe Qualys read-timeout
failures. It previews by default and rechecks sent, held, overlap, stakeholder,
execution, and uncertain-creation safeguards before application. An applied
`TEST_RECIPIENTS` run additionally requires a stable `REPLAY_ID` and creates an
isolated analyst-purpose replay. It does not reclaim the customer run, clear its
failure, stamp the tracker sent date, or represent customer delivery. See
[`docs/manual-report-recovery.md`](docs/manual-report-recovery.md).

### Customer email sender notice, dates, and attachment names

Every customer template, including All NWS and FCEB variants, begins with this
approved notice in plain text and HTML:

> *Notice: WAS reports now come from this email address:
> reports@cyber.dhs.gov. Please reference the email, "Cyber Hygiene (CyHy) WAS
> Report Email Address Change", sent from vulnerability@cisa.dhs.gov on
> 9/30/26. Inquiries should still be sent to vulnerability@cisa.dhs.gov.*

The notice is the first section of the customer template. In a redirected
customer test delivery, the separate `TEST DELIVERY ONLY` safety banner is
prepended outside that template and therefore appears above the notice.
Analyst-only messages do not use the customer template and do not include this
notice.

Customer email corrections retain the source questions address
`vulnerability@cisa.dhs.gov`; the signature remains `reports@cyber.dhs.gov`.
Customer PDF attachments use
`<TAG>_WAS_report_<YYYY-MM-DD>.pdf`. The date remains the existing report artifact
date. Unique internal artifact paths and S3 keys are retained to avoid overwrites.

Email scan-start text uses the execution's separate `scan_started_at` timestamp,
recorded from the actual MULTI parent or SINGLE scan launch, falling back to
complete target launch data when necessary. It does not use the shared
stakeholder timestamp or reinterpret the duplicate-prevention execution key.
Both `scan_started_at` and `scan_ended_at` preserve timezone-aware timestamps.
When Qualys omits an explicit end, completed scan details provide the duration
used to calculate the end from the launch timestamp. This requires at most one
details lookup per selected customer execution, not one per target slice.
Missing timing data remains unknown. Customer emails display the start in
Eastern Time, including daylight-saving adjustment; the approved template does
not gain a new end-time sentence.
The tracker requires nullable `scan_started_at TIMESTAMPTZ` and
`scan_ended_at TIMESTAMPTZ` columns before deploying this code; existing rows
remain unknown rather than being backfilled from completion dates or date-only
imports. The comprehensive creation schema includes both columns. The current
operational database is expected to have these columns. For another existing
environment, have a database administrator compare it with the comprehensive
schema and apply an approved additive change before deploying the code.

For DBA comparison, the required additive column shape is shown below. The
current operational database is expected to already match it; do not execute
schema changes solely because this example appears in the README:

```sql
ALTER TABLE was_daily_report_tracker
    ADD COLUMN IF NOT EXISTS scan_started_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS scan_ended_at TIMESTAMPTZ;
```

Verify column types and remaining missing timestamps after migration/backfill:

```sql
SELECT column_name, data_type
FROM information_schema.columns
WHERE table_schema = current_schema()
  AND table_name = 'was_daily_report_tracker'
  AND column_name IN ('scan_started_at', 'scan_ended_at');

SELECT COUNT(*) AS total_rows,
       COUNT(*) FILTER (WHERE scan_started_at IS NULL) AS missing_starts,
       COUNT(*) FILTER (WHERE scan_ended_at IS NULL) AS missing_ends
FROM was_daily_report_tracker;
```

Normal tracker refresh persists these values for newly processed executions.
Date-only CSV/XLSX imports do not invent timestamps, and existing completed rows
are not automatically revisited for historical timestamp enrichment. Missing
Qualys timing information remains NULL. The columns must remain in place while
timestamp-aware code is deployed; rolling back the code does not require dropping
these additive columns.

For historical rows, use the bounded timestamp backfill from the repository root
with the existing WAS database and Qualys environment configuration. The database
tunnel must be available when the configured host is a forwarded local port.
Start with a small read-only preview (the dates and tag below are an example):

```bash
PYTHONPATH=backend/was/src ./was_report/bin/python \
  backend/was/scripts/backfill_tracker_timestamps.py \
  --since 2026-09-01 --until 2026-09-23 --tag RSDOR --limit 100
```

Review the proposed timestamps and Qualys scan IDs, then repeat with
`--apply --confirm-name-date-matches` to write them. Omit
`--tag RSDOR` for all tags within the chosen window. `--after-id` allows paging
past reviewed tracker IDs. Dates use the tracker's Eastern calendar convention.
The backfill requires an unambiguous exact normalized numbered scan name, tag,
and calendar-date match to a Qualys customer scan. It does not infer a launch
time from an execution key. Unmatched or ambiguous rows remain unchanged.
This match does not independently prove that the returned scan belongs to the
stored schedule ID. A recreated schedule could reuse a name and numbered run.
The confirmation flag explicitly acknowledges operator review of that mapping;
do not apply when the displayed scan identity cannot be confirmed.

The apply operation only fills missing timestamp fields. It guards the row's
identity and previously observed timestamps against concurrent changes, and
rolls the batch transaction back on failure. It does not generate reports, send
emails, modify report status, or delete rows. Take a database backup before
applying historical changes and retain the command output for the affected IDs
and timestamps. A committed correction should be reversed only for those exact
IDs after checking that no subsequent update has changed the values.

```bash
make recent-scan-batch TRACKER_LOOKBACK_DAYS=5 BATCH_DAYS_BACK=14
make recent-scan-batch BATCH_DAYS_BACK=all
```

Numeric `BATCH_DAYS_BACK` values must be integers of at least `1`. A value of
`1` means today only, `2` means today and yesterday, and `7` means today plus
the previous six calendar days. `0` is invalid.

`BATCH_DAYS_BACK=all` removes the report-generation and delivery date guardrail
for existing tracker data; it does not discover every historical execution or
override newest-row selection. Use it only for an intentional historical
reconciliation. After refreshing
the tracker and before starting any report worker, the Make target runs a
read-only candidate-selection preflight. The preceding tracker refresh can
write tracker rows and, in true host production, can perform guarded Qualys
deletions. The preflight prints the eligible candidate total, counts by template,
and the number of Qualys-error overlays. The five phase messages identify tracker
refresh, preflight, generation, report delivery, and assignee digest delivery.
Each worker also reports its candidate fraction, such as `3/8`.

Run a read-only preflight directly without claiming reports or sending email:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  --recent-scans \
  --skip-tracker-refresh \
  --preflight-only \
  --days-back 7
```

Run a real parallel end-to-end batch while redirecting every report, retry, and
assignee digest to one or more email-enabled functional-test recipients:

Customer report emails redirected with `--test-recipients` include a
`TEST DELIVERY ONLY` block showing the original technical POC and distribution
addresses in both plain text and HTML. These addresses are informational only;
they are not added to To, CC, or BCC. Normal customer deliveries keep the approved
template unchanged. Manual analyst-only report copies do not receive this block.

```bash
make recent-scan-batch-assignee-test \
  TEST_RECIPIENTS="analyst@example.gov"
```

This command uses the same 30-container default as the production batch. It
does not use customer email addresses. Recipient validation requires every
submitted address to belong to an email-enabled `was_assignees` row. The row may
be inactive so development testers remain outside daily operations. This is a
live test that generates reports, archives them to S3, sends SES email, and
updates successful tracker rows as sent. Its recipient override also selects a
non-destructive tracker refresh: it never deletes Qualys web applications, and
eligible removals remain manual for reconciliation. As a safety guardrail, report
generation and completed-report retries are limited to
tracker rows within `BATCH_DAYS_BACK`, defaulting to the same seven calendar dates
as the production batch and counts-only preview. Set `BATCH_DAYS_BACK=30` for an
explicit longer test, or `BATCH_DAYS_BACK=all` to remove the date limit.
The shared analyst summary includes this batch's attempts plus all open manuals,
including older manual work outside the generation window. Both summary emails
use the test-recipient override during functional tests.
Automated report generation
selects only the newest non-legacy tracker row for each stakeholder tag, so an
older unsent row cannot trigger another current tag-level report.

For a controlled end-to-end batch test, redirect every report and digest to one
or more email-enabled functional-test recipients. Customer addresses are not
used, but successful tracker rows are recorded as sent:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  --recent-scans \
  --create-missing-password \
  --continue-on-error \
  --send-email \
  --send-assignee-digests \
  --test-recipients "approved.analyst@example.gov"
```

Test one candidate without sending SES email. This still performs Qualys report
generation and S3 upload:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  --recent-scans \
  --create-missing-password \
  --continue-on-error \
  --send-email \
  --send-assignee-digests \
  --test-recipients "approved.analyst@example.gov" \
  --dry-run-email \
  --limit 1
```

Use `--skip-tracker-refresh` to process existing tracker gaps without querying
Qualys schedule and scan metadata again. Use `--tag "CUSTOMER_TAG"` to scope
both tracker refresh and report generation to one stakeholder.

### Run One Manual Report

Generate, upload, email, and track one manual report for an existing unsent
tracker row:

```bash
make manual-report TAG="CUSTOMER_TAG"
```

This command does not refresh Qualys tracker schedules. It processes the oldest
eligible manual tracker row for the exact target tag, retries a previous failed
generation claim when present, uploads the encrypted PDF to S3, sends it through
SES, and sets `report_sent_date` only after SES accepts the message. Dependent
children use the governing parent's password and contacts while retaining the
child report target. Previously failed email delivery is retried without
regenerating an already completed PDF. The tag requirement prevents an
accidental manual run across all stakeholders.

Run the WAS mailer for all completed report runs that have not been emailed:

```bash
docker run --rm \
  --env-file .env \
  --entrypoint ./worker/was-mailer-start.sh \
  was-reporting \
  --all-ready
```

Smoke test the mailer without sending an email:

```bash
docker run --rm \
  --env-file .env \
  --entrypoint ./worker/was-mailer-start.sh \
  was-reporting \
  --all-ready \
  --test-recipients "approved.analyst@example.gov" \
  --dry-run \
  --limit 1
```

`--test-recipients` overrides stakeholder recipients and should be used for
non-production validation. The mailer does not include the report password in
the email body.

For operational tracker-driven delivery, the mailer always combines
`tech_poc_email` and `distro_email`, removes duplicate addresses, and signs the
customer message with one assigned analyst followed by the WAS team identity
and `reports@cyber.dhs.gov`. Password delivery is an onboarding or
analyst-managed process and is not performed by report automation.

Tracker templates control delivery behavior:

- `Results`, `Action Required`, `FCEB Action Required`, and `Targets Removed`
  include the generated PDF.
- `All NWS` and `FCEB All NWS` send a notification without generating or
  attaching a PDF.
- FCEB web applications are never automatically removed for NWS results.
- A true customer production `make recent-scan-batch` run explicitly enables
  guarded deletion for eligible non-FCEB applications that were inaccessible
  in two consecutive scans. Assignee-test and capacity/test workflows keep
  deletion disabled; those rows are marked for analyst action and no email
  claims that a target was removed.
- A `Targets Removed` row is stored only after the Qualys deletion calls return
  successfully. A separate destructive-action audit record remains deferred to
  its approved future sprint.
- Opt-in deletion first commits a `MANUAL QUALYS DELETION PENDING` tracker
  claim, reacquires the stakeholder-tag lock, and revalidates the exact Qualys
  web-application identity, expected stakeholder tag, latest finished execution,
  and unchanged tracker claim immediately before each deletion. Duplicate URL
  identities, changed tag associations, a newer execution, or unverifiable
  state stop deletion and record manual failure. Interrupted or failed
  deletions are not automatically replayed, and the repository has no supported
  deletion-reconciliation command. Preserve the evidence and escalate for
  per-URL Qualys verification. A non-destructive
  `QUALYS DELETION REQUIRED` row from an assignee-test
  or capacity/test run can be processed by a subsequent true production or
  explicit deletion refresh before reporting has started.
- Historical date-only rows with the same schedule and Eastern scan date
  require reconciliation instead of guessing an execution timestamp and
  generating a duplicate report. Already-finished keyed rows are not reinserted.
- Qualys error application URLs are listed in the customer message to identify
  applications without updated results. Report-generation and delivery failures
  remain in the assignee digest instead of producing immediate customer mail.

Customer messages display the available next-scan date in Eastern Time, include
the approved Cyber Hygiene and scanner allowlist links, and retain the temporary
sensitive-data attachment notice until Qualys restores that capability. Removal
eligibility uses two consecutive inaccessible scans.

The controlled September 21 template archive supersedes the earlier Outlook
`.msg` examples as the approved source for customer-facing wording. Its reusable
sections and recorded source hashes are maintained in
`src/was_mailer/authoritative_email_sections.py`; the September 30 sender notice
is maintained in `src/was_mailer/customer_email_templates.py`. The sections are
composed by
`src/was_mailer/message.py` according to the tracker outcome. Report-only
sections are omitted for notification runs without a PDF, and NWS, FCEB,
removed-target, and Qualys-error sections are included only when applicable.
The production workflow does not send Microsoft Teams notifications.

Run the WAS mailer for one completed report run:

```bash
docker run --rm \
  --env-file .env \
  --entrypoint ./worker/was-mailer-start.sh \
  was-reporting \
  --report-run-id 123
```

Use `--include-previous-failures` with `--all-ready` when retrying report runs
that already have `email_error` populated.
The mailer downloads each S3 report into a private temporary directory, builds
the SES message, and removes the local copy before sending. Existing local paths
are accepted only when `WAS_REPORT_STORAGE=local`, must reference a PDF, and must
resolve beneath `WAS_OUTPUT_DIRECTORY`.

### Shared Analyst Batch Summaries

The reporting batch sends two shared SES summaries. Both include all
analysts with `was_assignees.email_enabled IS TRUE`,
including inactive analysts. This does not change eligibility for assignments.
Test-recipient overrides apply to both emails and must resolve to email-enabled
analysts. Customer reports retain their existing delivery behavior.

A separate `INVALID_CREDENTIALS` alert uses the same analyst recipient rules.
It can be sent even if the final summary is deferred. Before deploying,
apply the [credential alert schema update](docs/daily_report_tracker_schema.md#qualys-credential-alert-deployment)
to existing WAS databases.

The tracker-completion email summarizes the planned workload before generation:
report counts, NWS/error report and affected-webapp counts, tracker duration, and
refresh errors. NWS and error categories can overlap. Unavailable counts are not
presented as zero. The tracker and final notifications provide semantic HTML
tables with matching plain-text table fallbacks. Both include a table containing
only analysts who have pending manual reports, plus an `Unassigned` row when
applicable. Analysts with zero pending manual reports are omitted.

The final email reports generation counts, timing, and errors. Duration values
use two decimal places. Elapsed real time is displayed as `h:mm:ss.ss`, and the
average, median, and p95 PDF generation times appear together. Its body
summarizes open manual work as current-batch failures versus existing backlog,
then reports mutually exclusive totals for password validation, Qualys read
timeouts, Qualys scan errors, stakeholder-configured manual reporting, legacy
imported markers, and other or unclassified reasons. Delivery reconciliation is
a separate total.
Tags, tracker IDs, assignees, scan names, and complete notes remain in the
attached CSV rather than expanding the email body. The CSV includes attempted
tracker rows, including failures and unsent reports, plus open manuals,
deduplicated by tracker ID. Password fields are excluded.

Batch IDs and per-report attempt records preserve scope across parallel workers.
Capacity continuations persist explicit parent and root batch IDs. Their final
summaries show the current continuation runtime separately from cumulative active
coordinator runtime across the recovery chain. The cumulative value excludes the
operator downtime between attempts and is recovery evidence, not a new capacity
benchmark. Continuation tracker tables reuse the root batch's recorded tracker
duration, updated-row count, and tracker error rather than displaying the
continuation as an unavailable tracker refresh.
While a capacity coordinator is unfinished, it checkpoints active runtime every
30 seconds and at major workflow phase boundaries. Checkpoints are monotonic,
cannot overwrite finished-batch timing, and fail open with a warning so an
optional timing write cannot stop report generation or delivery.
Each email phase is claimed once; an uncertain send is held for review, not
automatically resent. Check SES before resetting any sending/held phase. The
current operational database is expected to contain `was_batch_runs`, including
its `parent_batch_id`, `root_batch_id`, and `active_duration_seconds` columns, and
`was_batch_report_attempts`, as defined by the comprehensive schema. The
application does not create them automatically.

To send the final summary for an existing batch, replace `BATCH_ID` with the
identifier printed by that batch:

```bash
docker run --rm \
  --env-file .env \
  --entrypoint ./worker/was-mailer-start.sh \
  was-reporting \
  --assignee-digests --batch-id BATCH_ID
```

Preview a batch summary without sending:

```bash
docker run --rm \
  --env-file .env \
  --entrypoint ./worker/was-mailer-start.sh \
  was-reporting \
  --assignee-digests \
  --batch-id BATCH_ID \
  --test-recipients "approved.analyst@example.gov" \
  --dry-run
```

### Temporary Sensitive-Findings Suspension

SSN and credit-card findings requests are temporarily commented out in
`write_sensitive_data_attachment`. Attachment 7 remains header-only, and logs
explicitly identify the data as unavailable, not an absence of findings.
The TODO records the operator-reported Qualys fix date of October 9, 2026.
Re-enabling requires validation and explicit approval; there is no automatic
date-based switch. Critical/urgent vulnerability-age queries remain active.

### Manage Special Cases

`was_special_cases` stores active tag values that should bypass automatic NWS
deletion logic. The initial seeded values are `CROSSFEED`, `CBOE`, and `SCCCS`.

Existing databases require a DBA-reviewed additive change for the special-case
table before using this command. The canonical final-state definition is in
`schema/stakeholders_table_creation.sql`.

List active special cases:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  was-special-cases list
```

Add or reactivate a special case:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  was-special-cases add "CUSTOMER_TAG"
```

Deactivate a special case without deleting history:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  was-special-cases remove "CUSTOMER_TAG"
```

### Export Tracker CSV

Export tracker rows from Postgres to CSV:

```bash
docker run --rm \
  --env-file .env \
  -v "$(pwd)/local-output:/output" \
  was-reporting \
  was-tracker export-csv \
  --output /output/was-daily-tracker.csv
```

Export one pull date:

```bash
docker run --rm \
  --env-file .env \
  -v "$(pwd)/local-output:/output" \
  was-reporting \
  was-tracker export-csv \
  --data-pull-date "2026-08-26" \
  --output /output/was-daily-tracker-2026-08-26.csv
```

Export the recent tracker rows for one assignee:

```bash
make tracker-csv ASSIGNEE="Mina Salehi" DAYS_BACK=7
```

This writes the filtered CSV to
`local-output/was-daily-tracker.csv`. When `ASSIGNEE` is omitted,
`make tracker-csv` preserves the existing behavior and exports all tracker
rows. The equivalent Docker filters are `--assignee "ASSIGNEE NAME"` and
`--days-back 7`.

In the operator menu, the tracker export Days back prompt accepts a
nonnegative number or `all`. Selecting `all` omits the date filter and exports
the entire tracker table, while any assignee filter still applies.

### View The Live Tracker Table

Display current tracker rows directly from Postgres without waiting for a CSV
export or assignee digest email:

```bash
make tracker-table ASSIGNEE="ASSIGNEE NAME" DAYS_BACK=7
```

`DAYS_BACK=7` includes today and the previous seven calendar days. The
assignee match is case-insensitive and must otherwise match the stored name.
Enter the assignee's stored name, not an email address, stakeholder tag, or user
ID. Leave the assignee prompt blank to include all assignees. The CLI reports
whether a supplied name is absent from `was_assignees`, inactive, or valid but
has no tracker rows matching the selected date and status filters.
The terminal output excludes report passwords, POC email addresses, and
customer notes. In the operator menu, `View tracker table` prompts for the
number of rows to display. Press Enter to use the 200-row default, enter a
positive whole number for a custom limit, or enter `all` to display every row
matching the selected filters.

Use `Report Tracker`, then `View one tracker row`, to inspect every safe field
for a tracker ID shown in the table. The compact field table truncates long
values for readability and then repeatedly prompts for a field name whose
complete value should be printed for copying. Report passwords and active
email claim tokens are excluded from this view. The equivalent direct command
is:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  was-tracker show-row \
  --tracker-id 123
```

Add `--field customer_notes` to print one complete field value without table
truncation.

Display only manual tracker rows across all assignees:

```bash
make tracker-table REPORT_STATUS=manual DAYS_BACK=7
```

Combine `ASSIGNEE` and `REPORT_STATUS=manual` to restrict the manual queue to
one analyst. Valid report status filters are `manual`, `pending`, and `sent`.
The first table column is the tracker row ID used for manual reconciliation.

Equivalent Docker command with a custom row limit:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  was-tracker show \
  --assignee "ASSIGNEE NAME" \
  --days-back 7 \
  --limit 100
```

Use `--limit all` to remove the row limit. Large result sets may take longer to
display and can produce substantial terminal output.

### Import A Legacy Daily Tracker Workbook

Convert and import rows from an existing WAS daily tracker workbook:

```bash
make tracker-import INPUT_XLSX="/path/to/WAS_TRACKER_DailyReports_UpdatedDaily.xlsx"
```

The importer validates the expected 20 workbook columns, converts Excel and
`MM/DD/YYYY` dates to PostgreSQL dates, and preserves non-date values from the
legacy `Report Sent Date` column in `report_scan_notes`. It resolves known
assignee names to `was_assignees`, preserves unknown assignee names as text,
and reports them to the operator.

Each converted row receives a deterministic `legacy-import` execution key.
When the schedule ID and scan start date are present, that pair identifies the
legacy scan execution. A later row for the same execution overwrites the
XLSX-owned fields on the existing legacy row without changing its database ID,
delivery state, digest state, report-run linkage, or creation metadata. A blank
imported report-sent date does not clear a stored sent date. Rows on different
scan dates remain separate history even when they share a recurring schedule ID.
Rows missing either key component retain fingerprint-based insert behavior.

Within one workbook, the last row for a repeated legacy execution is
authoritative. The importer stops before making changes when the database still
contains multiple legacy rows for one schedule ID and scan date; reconcile those
rows first so the overwrite target is unambiguous. Imported historical rows are
held from assignee digest delivery and excluded from report-generation
eligibility. The complete import is committed atomically, and any conversion or
database failure rolls it back.

The same operation is available under `Report Tracker`, then `Import tracker
rows from XLSX`. Before starting `make menu`, copy the workbook into
the EC2 checkout's `backend/was` directory. From a workstation using the WAS
SSH tunnel, run:

```bash
scp -P 7777 -i ~/.ssh/accessor_rsa \
  "/local/path/WAS_TRACKER_DailyReports_UpdatedDaily.xlsx" \
  ubuntu@127.0.0.1:~/code/was_report/backend/was/
```

The menu mounts that EC2 directory read-only at `/backend/was` inside the
container. Press Enter to use the default
`/backend/was/WAS_TRACKER_DailyReports_UpdatedDaily.xlsx`, or enter
`/backend/was/FILE_NAME.xlsx` when the uploaded filename differs. Spaces in a
filename do not require escaping when entered at the menu prompt. Do not enter
`~` or the EC2 host's `/home/ubuntu/...` path because those paths do not exist
inside the container.

During import, the operator sees status messages for workbook validation,
database connection, duplicate-check loading, assignee loading, conversion,
5,000-row progress intervals, database staging, and the final commit. The final
summary distinguishes inserted rows, overwritten rows, duplicate workbook rows,
database conflict rows, blank rows, and unknown assignee names. A successful
zero-row import explicitly states that no data was added or overwritten.

Invalid headers, unsupported dates, and invalid schedule IDs identify the
workbook row that failed. A conversion or database failure rolls back the full
transaction and tells the operator that no rows were committed. Detailed
exception origin and database diagnostics remain in the timestamped WAS
application log under `local-output/logs`.

Record the sent date when a manual report was delivered outside the automated
SES workflow:

```bash
make tracker-mark-sent TRACKER_ID=123 SENT_DATE=2026-09-02
```

The command only updates an unsent row already classified for manual handling.
It requires explicit confirmation internally and will not overwrite an existing
sent date. In the interactive menu, this operation displays manual tracker rows
first, with optional assignee, date-window, and row-limit filters, so the
operator can select the correct tracker row ID without leaving the workflow.
Do not use this tracker-only command for a linked held customer-purpose
`was_report_runs` email. Use `make reconcile-email-delivery` so run, tracker,
and batch-attempt state are changed together. Held analyst-purpose and standalone
delivery are not supported by that command and must be preserved and escalated.

### View Persisted Report Errors

Display report generation and SES delivery failures recorded in Postgres:

```bash
make report-errors DAYS_BACK=7
```

Restrict the error history to one stakeholder:

```bash
make report-errors TAG="CUSTOMER_TAG" DAYS_BACK=30
```

The error table excludes report passwords and recipient addresses. Container
stdout and platform logs remain useful for detailed diagnostics, while this
command provides durable operator-visible failure summaries from
`was_report_runs`.

### Update Daily Tracker

Run the Qualys daily tracker update and write tracker rows to Postgres. This
default command is non-destructive and does not delete Qualys web applications:

Completed executions with missing required Qualys fields are saved as manual
tracker rows. `report_scan_notes` identifies the missing field, and `qualys_error`
retains the same diagnosis. Missing `summary` and missing `summary/resultsStatus`
are distinguished; unavailable scan results are recorded as `Unknown`. Known
scan names, execution identities, and actual timestamps are preserved. These
rows are excluded from automated report generation and remain visible as manual
work. A later refresh can replace the manual row with complete data under the
same execution key, provided no report run is linked and no report has been sent.
Running scans, processing results, and temporary request failures remain held
for a later refresh.

Missing `nextLaunchDate` also produces a manual row, with a null next scan date.
If the actual execution cannot be recovered from the schedule or its referenced
scan, the refresh records a schedule review with unknown execution dates and
the specific missing fields. A stable schedule review key prevents repeated
refreshes from creating duplicate exceptions. Records without a usable schedule
ID use a key derived from identifying metadata. These exceptions remain visible
in tracker exports, including schedules for retired stakeholders.

When schedule metadata is restored, an unclaimed, unsent schedule review can
become the actual execution row. If that execution is already tracked, the
review is marked resolved and retained for audit. Running scans remain held;
an API failure that prevents listing schedules still fails the refresh because
the affected schedules cannot be identified.

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  was-update-tracker
```

Scope a non-destructive validation run to one exact stakeholder tag:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  was-update-tracker --tag "CUSTOMER_TAG"
```

Run the same workflow and allow Qualys web application deletions identified by
the NWS removal workflow:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  was-update-tracker --delete-apps
```

## Developer Usage

Developers can run `was-reports` directly after installing the package locally.
This is for development and testing only. Operator documentation should use
container commands.

```bash
was-reports --tag "CUSTOMER_TAG" --change-password
```

## Export Sanitized XML

Export a sanitized XML-only report for one stakeholder from the container. The
command removes Qualys company and user metadata before writing the file.

```bash
mkdir -p local-output
docker run --rm \
  --env-file .env \
  -v "$(pwd)/local-output:/output" \
  was-reporting \
  was-export-xml \
  --tag "REPLACE_WITH_CUSTOMER_TAG" \
  --filename "customer-report.xml" \
  --output-directory /output
```

The tag value should be quoted. Replace `REPLACE_WITH_CUSTOMER_TAG` with the
stakeholder tag stored in Qualys.

## List WAS Stakeholders

List the child tags under `WAS_CUSTOMERS` with each tag's Qualys web
application count:

```bash
docker run --rm \
  --env-file .env \
  was-reporting \
  was-inventory
```

The command prints tab-separated tag, description, and web application count
columns without changing Qualys or the database. On `INVALID_CREDENTIALS`,
it attempts an [analyst alert](docs/operator-setup-and-commands.md#qualys-credential-alerts)
through SES.

The full inventory can take a long time. Use the Qualys web UI or invoke
`was-inventory` directly. The interactive menu no longer offers this command.

## Qualys Administration

The original tag, false-positive, reactivation, and deletion workflows are
available through the guarded `was-admin` command. These commands modify
Qualys state, are not part of scheduled report generation, and require an
explicit confirmation argument. They accept validated values directly instead
of reading operator-managed CSV files.

Add or remove a stakeholder tag from one exact web application URL:

```bash
docker run --rm --env-file .env was-reporting was-admin \
  add-tag \
  --url "https://REPLACE_WITH_WEB_APPLICATION_URL" \
  --tag "REPLACE_WITH_QUALYS_TAG" \
  --confirm

docker run --rm --env-file .env was-reporting was-admin \
  remove-tag \
  --url "https://REPLACE_WITH_WEB_APPLICATION_URL" \
  --tag "REPLACE_WITH_QUALYS_TAG" \
  --confirm
```

Mark one finding as a false positive. Do not place sensitive data in the
comment because the comment is stored by Qualys:

```bash
docker run --rm --env-file .env was-reporting was-admin \
  false-positive \
  --finding-id "REPLACE_WITH_FINDING_ID" \
  --comment "REPLACE_WITH_APPROVED_JUSTIFICATION" \
  --confirm
```

Reactivate one web application and set one or more tags. Repeat `--tag` for
each tag that must be present:

```bash
docker run --rm --env-file .env was-reporting was-admin \
  reactivate \
  --url "https://REPLACE_WITH_WEB_APPLICATION_URL" \
  --tag "REPLACE_WITH_QUALYS_TAG" \
  --tag "REPLACE_WITH_ADDITIONAL_QUALYS_TAG" \
  --confirm
```

Deleting a web application also removes it from the Qualys subscription. The
operator must repeat the exact URL in `--confirm-url`:

```bash
docker run --rm --env-file .env was-reporting was-admin \
  delete-webapp \
  --url "https://REPLACE_WITH_WEB_APPLICATION_URL" \
  --confirm-url "https://REPLACE_WITH_WEB_APPLICATION_URL"
```

For a controlled deletion test, use the validated command with an approved
disposable web application. It requests verbose Qualys tag details twice,
requires a stable web application ID and exact URL, requires the expected tag
to be the application's only assigned tag, and deletes by both ID and URL:

```bash
docker run --rm --env-file .env was-reporting was-admin \
  delete-webapp-validated \
  --url "https://fakedomain.faketld" \
  --expected-tag-id "13396052" \
  --confirm-url "https://fakedomain.faketld" \
  --confirm-tag-id "13396052"
```

This command deletes the application from the configured Qualys account. The
database configuration does not isolate or simulate that external deletion.

Use only approved nonproduction targets until the commands have completed live
Qualys validation. Container output records whether the requested operation
completed. On EC2, configure approved persistent log collection and retention;
transient container output alone is not a durable centralized audit log.

## Makefile Shortcuts

Run these from `backend/was`. Replace every example value with an approved real
value. Placeholder recipient addresses are intentionally rejected by guarded
targets.

### Build, help, and inspection targets

| Target | Required input and effect |
| --- | --- |
| `make install` | Installs the host Python requirements and editable package. |
| `make test` | Runs the WAS and Django unit-test suites. |
| `make lint` | Runs the repository's WAS flake8 command. |
| `make build` | Rebuilds the local `was-reporting` image. |
| `make menu` | Opens the interactive menu with live environment access. Menu choices can write data or send email after confirmation. |
| `make help`, `make report-help`, `make xml-help`, `make admin-help`, `make mailer-help`, `make stakeholders-help` | Displays the corresponding command help. |
| `make inventory` | Queries live inventory and writes output under `local-output`. On `INVALID_CREDENTIALS`, it attempts an SES analyst alert. |
| `make special-cases` | Lists active database special cases. |
| `make stakeholder-export` | Reads stakeholder data and writes `local-output/was-stakeholders.csv`. |
| `make tracker-csv` | Exports all tracker rows. `ASSIGNEE="ASSIGNEE NAME" DAYS_BACK=7` applies both filters. |
| `make tracker-table DAYS_BACK=7` | Displays tracker rows. Optional `ASSIGNEE` and `REPORT_STATUS` narrow the query. |
| `make report-errors DAYS_BACK=7` | Displays report errors. Optional `TAG` narrows the query. |
| `make recent-scan-batch-preflight BATCH_DAYS_BACK=7` | Runs read-only candidate selection in the image. Optional `TAG` scopes it. It does not refresh the tracker. |
| `make recent-scan-batch-preflight-local BATCH_DAYS_BACK=7` | Host-Python equivalent of the preceding read-only preflight. It requires the installed project environment. |
| `make logs-latest` | Summarizes the latest retained batch logs. |
| `make logs-summary LOG_BATCH_ID="<batch-uuid>"` | Summarizes one required batch ID. |
| `make logs-errors LOG_BATCH_ID="<batch-uuid>"` | Shows errors for one required batch ID. |
| `make logs-tag LOG_BATCH_ID="<batch-uuid>" LOG_TAG="CUSTOMER_TAG"` | Shows one required tag in one required batch. |

### Data-changing and delivery targets

| Target | Required input and effect |
| --- | --- |
| `make stakeholder-import INPUT_CSV="/approved/file.csv"` | Validates, prepares, and imports stakeholder rows after the command's confirmation checks. |
| `make tracker-import INPUT_XLSX="/approved/file.xlsx"` | Imports tracker data after confirmation. |
| `make tracker-mark-sent TRACKER_ID=123 SENT_DATE=2026-09-02` | Writes the supplied sent date to the exact tracker row after confirmation. |
| `make update-tracker` | Refreshes tracker data from Qualys without deleting web applications. On `INVALID_CREDENTIALS`, it attempts an SES analyst alert. |
| `make update-tracker-delete-apps` | **Destructive.** Refreshes the tracker and opts into guarded deletion of eligible Qualys web applications. Use only in an approved production operation. |
| `make assignee-digests BATCH_ID="<batch-uuid>"` | Requires `BATCH_ID` and renders the final combined summary in dry-run mode. It does not call SES. |
| `make single-report TAG="CUSTOMER_TAG"` | Refreshes the exact tag, generates and uploads its eligible report, sends customer email, and updates database state. |
| `make manual-report TAG="CUSTOMER_TAG"` | Processes one eligible manual tracker row without refreshing the tracker, then uploads, emails, and updates state. |
| `make reconcile-qualys-report REPORT_RUN_ID=123 ARTIFACT=detail` | Preview a failed run's missing Qualys detail PDF or use `ARTIFACT=xml`. See the [Qualys reconciliation procedure](docs/manual-report-recovery.md#reconcile-an-uncertain-qualys-report-creation) for attachment, replacement, and resuming generation. |
| `make on-demand-report TAG="CUSTOMER_TAG"` | Creates a new analyst-purpose report and uploads it to S3. `SEND_EMAIL=1` additionally requires approved `TEST_RECIPIENTS`. |
| `make recover-manual-reports MANUAL_TRACKER_IDS="123" RECOVERY_CAUSE="password-validation"` | Preview only by default. Only the documented password-validation and Qualys read-timeout recovery causes are supported. Apply requires the documented confirmation variables. |
| `make recover-interrupted-batch BATCH_ID="<batch-uuid>"` | Preview stale production generation runs from the selected batch's saved workload and query their stored Qualys IDs. Applied recovery requires the documented delivery, summary, and per-run missing-report confirmations. Recovery of an assignee-test batch also requires its original `TEST_RECIPIENTS`; the saved hash must match before any report or summary is sent. Legacy snapshots without recipient-scope metadata are preview-only. |
| `make reconcile-email-delivery REPORT_RUN_ID=3703` | Inspects one held run by default. State-changing actions require the documented evidence, confirmation, and apply variables. |
| `make test-report-replay DAYS_BACK=7 TEST_RECIPIENTS="approved.analyst@example.gov"` | Previews a replay selection by default. Applied execution requires a stable `REPLAY_ID` and explicit source IDs. |
| `make test-targets-removed TARGETS_REMOVED_TRACKER_IDS="123,456" TEST_RECIPIENTS="approved.analyst@example.gov"` | Previews a non-destructive Targets Removed replay by default. It never deletes Qualys applications. |

### Production batch targets

| Target | Required input and effect |
| --- | --- |
| `make recent-scan-batch` | Applies guarded orphan-worker cleanup before creating the detached production coordinator. Cleanup failure blocks startup. The batch then uses `30` workers and a seven-date report window by default, refreshes the tracker, enables guarded Qualys deletion, generates and uploads reports, sends customer email and both summaries, and writes tracker and run state. |
| `make recent-scan-batch BATCH_WORKERS=30 BATCH_DAYS_BACK=7` | Same production workflow with explicit validated worker and report windows. Production also accepts the intentionally unbounded `BATCH_DAYS_BACK=all`. |
| `make recent-scan-batch-assignee-test TEST_RECIPIENTS="approved.analyst@example.gov"` | Uses the production database and live Qualys/S3/SES paths, sends only to email-enabled assignees, updates successful tracker rows as sent, and disables Qualys web-application deletion. |
| `make recent-scan-batch-test TEST_RECIPIENTS="approved.analyst@example.gov"` | Runs a one-candidate, single-container dry-run-email test. It still refreshes the production tracker, calls Qualys, can create a missing password, generates and uploads a report, and writes report-run state. It does not send SES email and does not prove the detached production coordinator. |
| `make recent-scan-batch-status` | Reports the retained production session state. |
| `make recent-scan-batch-console` | Prints the retained production coordinator console. Optional `TMUX_LINES` controls the line count. |
| `make recent-scan-batch-attach` | Attaches interactively to the retained production session. Detach without terminating it. |
| `make recent-scan-batch-stop` | Requests a guarded stop of the active production session. Confirm external state before any restart. |
| `make recent-scan-batch-cleanup` | Previews eligible completed production sessions older than the configured retention window. `TMUX_CLEANUP_APPLY=1` performs the cleanup. Failed sessions require explicit acknowledgement and an exact `TMUX_SESSION`. |

### Capacity targets

| Target | Required input and effect |
| --- | --- |
| `make capacity-start TEST_RECIPIENTS="approved.analyst@example.gov"` | Previews a new isolated capacity trial by default. `APPLY=1` launches it in detached `tmux`, uses `TEST_WAS_DB_*`, and sends only to approved test recipients. |
| `make capacity-continue TEST_RECIPIENTS="approved.analyst@example.gov"` | Previews continuation of the latest unfinished trial. `APPLY=1` resumes it; `CAPACITY_CONTINUE_RUN_ID` selects a specific unfinished trial. |
| `make capacity-start-over TEST_RECIPIENTS="approved.analyst@example.gov"` | **Destructive when `APPLY=1`.** Resets isolated capacity data and history, then starts a new applied trial. |
| `make capacity-database-reset` | Previews an isolated capacity-database reset. `APPLY=1` performs the destructive reset. |
| `make capacity-status`, `make capacity-console`, `make capacity-attach`, `make capacity-stop` | Status, retained console, interactive attach, and guarded stop for the capacity session. |
| `make capacity-cleanup` | Previews eligible completed capacity sessions. `TMUX_CLEANUP_APPLY=1` performs cleanup; failed sessions require explicit acknowledgement and exact session selection. |
| `make orphan-worker-cleanup` | Previews running `was.capacity.owner` containers older than 12 hours whose exact coordinator is absent. `ORPHAN_CLEANUP_APPLY=1` repeats the checks, then stops and removes only the confirmed container IDs. The supported recent-scan batch applies this cleanup before starting. |
| `make tmux-cleanup` | Previews both production and capacity tmux cleanup. `TMUX_CLEANUP_APPLY=1` applies both tmux cleanup workflows. |

`capacity-test` is the shared implementation target behind `capacity-start` and
`capacity-continue`; operators should use the named start and continuation
commands. Targets beginning with an underscore are Makefile internals and are
not supported operator entry points.

The checked-in systemd cleanup unit remains limited to retained tmux sessions.
Orphan-worker cleanup runs before each supported recent-scan batch and is also
available manually. Discovery is restricted to the `was.capacity.owner` label;
eligibility also requires valid WAS identity, at least 12 hours of runtime, and
a missing or dead exact coordinator. It never uses Docker system-wide prune or
directly signals `containerd-shim`.

The tmux cleanup unit is hardcoded for user and group `ubuntu`
and working directory `/home/ubuntu/code/was_report/backend/was`. It is valid
only for that exact host layout. If the deployment account or path differs, do
not install the unit verbatim. Have the system administrator review and adapt
the unit under the approved change process, then verify its preview and applied
tmux cleanup behavior with the operator setup runbook.

## Reconcile Held Email Delivery

An SES response error after the send request starts has an uncertain outcome.
The report run remains `held`, and its unsent daily tracker row appears as
`MANUAL`. Inspect the exact report run first:

The interactive menu lists eligible held customer deliveries under **Report
tracker > Reconcile a held customer email delivery** and lets the operator
select one by number. The menu performs the same guarded actions below without
requiring the operator to find or type a report-run ID.

Before creating a hold, customer report delivery retries once only for an
allow-listed AWS error code that confirms transient non-delivery, including
throttling, request timeout, or service unavailability. Response parsing
failures, transport uncertainty, and failures after SES acceptance are never
retried automatically.

```bash
make reconcile-email-delivery REPORT_RUN_ID=3703
```

If SES or mailbox evidence confirms that the original email was delivered,
preview and then record delivery without sending another email:

```bash
make reconcile-email-delivery REPORT_RUN_ID=3703 \
  RECONCILIATION_ACTION=confirm-delivered \
  RECONCILIATION_REFERENCE="approved non-sensitive evidence reference"

make reconcile-email-delivery REPORT_RUN_ID=3703 \
  RECONCILIATION_ACTION=confirm-delivered \
  RECONCILIATION_REFERENCE="approved non-sensitive evidence reference" \
  APPLY=1 RECONCILIATION_CONFIRM=DELIVERY_CONFIRMED
```

This changes the held run to sent, stamps its linked tracker and batch attempt,
and does not call SES.

If evidence confirms that the original request was not delivered, preview and
then make one controlled retry to approved functional-test recipients:

```bash
make reconcile-email-delivery REPORT_RUN_ID=3703 \
  RECONCILIATION_ACTION=retry-confirmed-undelivered \
  RECONCILIATION_REFERENCE="approved non-sensitive evidence reference" \
  TEST_RECIPIENTS="analyst@example.gov"

make reconcile-email-delivery REPORT_RUN_ID=3703 \
  RECONCILIATION_ACTION=retry-confirmed-undelivered \
  RECONCILIATION_REFERENCE="approved non-sensitive evidence reference" \
  TEST_RECIPIENTS="analyst@example.gov" APPLY=1 \
  RECONCILIATION_CONFIRM=NONDELIVERY_CONFIRMED_RETRY
```

Sending to stored customer recipients requires the additional explicit setting
`USE_STORED_CUSTOMER_RECIPIENTS=1` and confirmation value
`NONDELIVERY_CONFIRMED_RETRY_CUSTOMERS`. The command records the evidence while
the run remains held, creates a one-time authorization bound to the selected
recipient scope, then consumes that authorization in an atomic claim that also
locks and rechecks the linked unsent tracker row. Concurrent commands cannot
both claim it. If the retry outcome is uncertain again, the run returns to held
and the consumed authorization cannot be reused. New external evidence and a
new explicit confirmation are required. An SES response parser failure cannot
prove whether SES accepted the original request.

## Test-Only Report Resends And Manual Retries

Use `make test-report-replay` to test existing PDFs and explicitly approved
manual retries without resetting tracker status, sent dates, or original report
runs. Run the test while normal batches are idle to avoid overlapping work for
different tracker rows belonging to the same tag. The current operational
database is expected to contain `was_test_replay_batches` and
`was_test_replay_items`, as defined by the comprehensive schema. Do not run the
full creation script against an existing database. The application does not
create these tables automatically.

From `backend/was`, preview the last seven calendar dates, including today:

```bash
make test-report-replay DAYS_BACK=7 \
  TEST_RECIPIENTS="zachary.cogswell@associates.cisa.dhs.gov"
```

Preview does not update the database, call Qualys, or send email. The window uses
the tracker scan date, falling back to pull date, against the Eastern calendar.
Review the listed IDs. All recipients must be email-enabled assignees; inactive
assignees are allowed. There is no fallback to customer POCs.

For example, resend the existing PDF from report run `3081` to the test recipient:

```bash
make test-report-replay DAYS_BACK=7 REPORT_RUN_IDS=3081 \
  TEST_RECIPIENTS="zachary.cogswell@associates.cisa.dhs.gov" \
  REPLAY_ID="$(uuidgen)" APPLY=1
```

Save the replay ID printed by the command. If interrupted, reuse that exact ID;
do not generate another UUID blindly. Already reserved items are skipped even if
failed or interrupted, so inspect the child report-run status before considering
another replay. This deliberately favors avoiding duplicate sends over automatic
retry of uncertain delivery outcomes. The replay ID is bound to its recipient.

To generate a report for an incorrectly marked manual, explicitly select its
tracker ID with `MANUAL_TRACKER_IDS=123` (replace `123` with a reviewed eligible
ID). Omit `APPLY=1` first to preview that selection. Multiple IDs use commas.
`REPORT_RUN_IDS` selects archived PDFs; `MANUAL_TRACKER_IDS` selects generation.
No command automatically retries every manual row.

Resends reuse the archived PDF; manual generation queries current Qualys data,
not a guaranteed historical scan snapshot. Email bodies are rendered using the
current template code and tracker/customer context, with the original POC
addresses shown as test information, not recipients. This is not a byte-identical
replay of an archived email. New test runs have analyst delivery purpose and do
not alter the original tracker or delivery history, including its manual notes.
No shared analyst digest is sent by this command.

To exercise the production `Targets Removed` email using reviewed tracker data
without deleting customer web applications, use the dedicated test-only alias.
It accepts only explicit rows whose current state is `Finished`, whose template
is `Action Required`, whose note is exactly `QUALYS DELETION REQUIRED`, and
whose removed-target list is nonempty. Preview first:

```bash
make test-targets-removed \
  TARGETS_REMOVED_TRACKER_IDS="260169,260087,260191,260050" \
  TEST_RECIPIENTS="craig.duhn@associates.cisa.dhs.gov"
```

After reviewing the complete selection, generate and send the isolated test:

```bash
make test-targets-removed \
  TARGETS_REMOVED_TRACKER_IDS="260169,260087,260191,260050" \
  TEST_RECIPIENTS="craig.duhn@associates.cisa.dhs.gov" \
  REPLAY_ID="$(uuidgen)" APPLY=1
```

Save and reuse the replay ID for that test. The command creates an analyst-only
child run with a persisted `Targets Removed` template override. It does not
change the source tracker row, customer report runs, sent dates, or customer
recipients, and it never calls the Qualys web-application deletion operation.
The real PDF-generation path does create and clean up temporary Qualys report
objects, and the report reflects current Qualys data rather than a guaranteed
historical snapshot. The delivered email includes the test-only notice and goes
only to the approved email-enabled assignee override.

Existing databases require the additive `was_test_replay_items` action and
`template_override` change before deploying this command. The comprehensive
definition is in `schema/stakeholders_table_creation.sql`; the application does
not apply the database change automatically.

## On-Demand Generation, S3 Archive, And Email

Use this workflow when you need a new report regardless of recent-scan tracker
eligibility. It uses the existing production PDF generator, S3 storage, and SES
mailer. It does not rerun Qualys scans or overwrite an earlier report run.

After pulling these changes on EC2, run `make build`. Generate and archive a
new report without emailing:

```bash
make on-demand-report TAG="CROSSFEED"
```

Generate, archive, and send one approved functional-test report:

```bash
make on-demand-report TAG="CROSSFEED" SEND_EMAIL=1 \
  TEST_RECIPIENTS="craig.duhn@associates.cisa.dhs.gov"
```

The command prints the new run ID, S3 reference, and SES message ID. It uses
the stakeholder's stored encryption password, generating and storing one only
if missing. It sends no assignee digest. Successful SES acceptance is not
proof of inbox delivery. Every supplied recipient must match an email-enabled
address in `was_assignees`; the assignee row may be inactive.
Customer contacts are rejected for on-demand delivery.

In `make menu`, select **Report generation**, then **4, Generate an on-demand
report to S3 (optional email)**. Enter the enrolled stakeholder tag, choose whether
to email the report to an assignee, enter email-enabled analyst addresses if sending,
and confirm the operation.
Leave the tracker ID blank for an unlinked report run. Options 2 and 3 remain eligibility
driven and are not force-generation commands.

For a real, unsent tracker row belonging to this tag, add `TRACKER_ID=123` to
the Make command or supply it at the menu prompt. Replace `123` with the actual
tracker ID, not a report-run ID. The row must not already have a linked run.
Analyst delivery does not mark that tracker row as sent to the customer, even
when an explicit tracker link and override recipient are supplied. The link is
provenance only and does not satisfy customer delivery.
Without an explicit tracker ID, only `was_report_runs` is updated; no scan
records or scan dates are fabricated. A linked analyst run prevents ordinary
tracker generation from creating another run for that row while the customer
sent date remains empty. Use only a designated test or reconciliation row.
There is no supported automatic unlink or conversion command. Preserve the run
and tracker IDs and escalate for reviewed reconciliation instead of editing
database state or regenerating blindly.

On-demand reports start with `email_status=held`. Scheduled/bulk mailers do
not pick them up, including when an explicit email attempt fails. This prevents
test reports from being sent accidentally to the customer's stored recipients.
Use the explicit mailer command for the initial send of an already archived
on-demand report:

```bash
docker run --rm --env-file .env --entrypoint was-mailer was-reporting \
  --report-run-id NEW_RUN_ID \
  --test-recipients "craig.duhn@associates.cisa.dhs.gov" \
  --delivery-purpose analyst \
  --include-previous-failures
```

Replace `NEW_RUN_ID` with the printed numeric run ID. Already-sent or actively
claimed email runs cannot be sent again by this command. Re-running generation
after completion intentionally creates a different run and can send another
email; it is not an email-retry operation. Concurrent on-demand claims for the
same tag serialize through a stakeholder-row lock and reject an existing active
run. Existing scheduled batch eligibility is unchanged. A previous email error
prevents the direct mailer from reclaiming the held run. A crashed run left in
`running` or an uncertain analyst email left in `sending` or `held` must be
preserved and escalated, not blindly regenerated or reset in the database. The
guarded reconciliation command supports customer-purpose delivery only.

The lower-level `was-report-on-demand` CLI defaults to archive-only and requires
`--send-email` plus `--test-recipients` containing only email-enabled
functional-test addresses to send. `was-reports` remains local-PDF-only. The on-demand command explicitly uses
S3 even if `WAS_REPORT_STORAGE=local`; the bucket and IAM permissions must be
configured. The updated container enables unbuffered output and a writable
Matplotlib cache. Persisted `delivery_purpose=analyst` enforces analyst-only
recipients in the direct mailer as well as the menu. An initial held analyst run
must have no previous email error. Reconciled held customer runs use a separate
claim path that requires a one-time token bound to the selected recipient
scope. Neither claim path changes the stored delivery purpose or customer
template. Deploy only after the target database has been verified against the
comprehensive schema documented above. The repository has no startup
schema-version check or complete migration chain, so an earlier confirmation
for another environment is not sufficient.

Follow `docs/live_qualys_equivalence_runbook.md` for S3, database, inbox, and
failure verification. Do not declare the live test passed solely because a
container exits successfully.

## Validate

Run focused tests from the repository root:

```bash
PYTHONPATH=backend/was/src ./was_report/bin/python -m unittest \
  backend/was/tests/test_report_generator.py \
  backend/was/tests/test_passwords.py
```

Run syntax checks:

```bash
./was_report/bin/python -m py_compile \
  backend/was/src/was_reports/commands/report_generator.py \
  backend/was/src/was_reports/data/stakeholders.py \
  backend/was/src/was_reports/utils/passwords.py \
  backend/was/src/was_reports/utils/database.py \
  backend/was/setup.py \
  backend/was/schema/stakeholders.py

bash -n backend/was/worker/was-report-start.sh
```

## Migration Notes

- DynamoDB stakeholder lookups in the active report and daily tracker paths are
  replaced by Postgres `was_stakeholders`.
- The daily tracker XLSX output path is replaced by Postgres
  `was_daily_report_tracker`.
- The legacy `No NWS Deletions` special-cases workbook is replaced by Postgres
  `was_special_cases`.
- The current password model is stakeholder-level, not per-report.
- The production PDF generator preserves the approved Mustache and XeLaTeX
  report format. A future ReportLab rewrite remains a separate project phase.
- Qualys retrieval, report transformation, PDF generation, encryption,
  storage, and delivery are separated into WAS-owned modules under `src`.

# Manual report recovery

The daily batch does not automatically retry rows marked `MANUAL`. Use the
guarded recovery command only for explicit tracker IDs whose logs confirm one
of these resolved causes:

- `password-validation`: the historical password rule rejected a stored
  password that the current existing-password validator now accepts.
- `qualys-read-timeout`: report generation stopped on a safe Qualys read
  timeout, with no uncertain report-creation outcome.

Preview is the default and does not change data, generate reports, or send
email:

```bash
make recover-manual-reports \
  MANUAL_TRACKER_IDS="123,456" \
  RECOVERY_CAUSE="password-validation" \
  DAYS_BACK=7
```

Review every result. Applying requires the exact confirmation value and sends
successful reports to the normal customer recipients:

```bash
make recover-manual-reports \
  MANUAL_TRACKER_IDS="123,456" \
  RECOVERY_CAUSE="password-validation" \
  DAYS_BACK=7 \
  APPLY=1 \
  RECOVERY_CONFIRM=RECOVER
```

For a controlled test, override all report recipients:

```bash
make recover-manual-reports \
  MANUAL_TRACKER_IDS="123,456" \
  RECOVERY_CAUSE="password-validation" \
  DAYS_BACK=7 \
  TEST_RECIPIENTS="approved.analyst@example.gov" \
  REPLAY_ID="$(uuidgen)" \
  APPLY=1 \
  RECOVERY_CONFIRM=RECOVER
```

Save the replay ID. Reuse that exact UUID if the command is interrupted. A
test-recipient recovery creates and sends an isolated analyst-purpose replay.
It does not reclaim the failed customer report run, clear the customer failure,
stamp `report_sent_date`, or otherwise record customer delivery. The source
tracker and customer delivery history remain unchanged. Without
`TEST_RECIPIENTS`, the applied command retains the ordinary customer recovery
behavior described below.

The command acquires the same stakeholder-tag transaction lock used by tracker
writes and automated claims, then rechecks each row immediately before
reclaiming it. It requires a current non-legacy execution within the requested
window, an active automated stakeholder, the exact matching historical failure
note, and the existing failed customer report run. Sent, held, active,
unrelated-manual, overlapping, superseded, and uncertain-creation records are
blocked. Password recovery also requires the current stored password to pass
the existing-password validator.

Recovery preserves the original report-run row and its identity. It rotates
the generation lease, clears only the exact matching failure note, regenerates
the report, archives it, sends it, and records the structured sent state. A new
failure receives the current specific failure category.

An informational note such as `Sent 09/22/2026` is not a recovery cause. First
confirm the historical delivery outside this command, then reconcile its
structured sent date with the existing command:

```bash
make tracker-mark-sent TRACKER_ID=123 SENT_DATE=2026-09-22
```

This tracker-only command is for historical delivery performed outside the
structured report-run workflow. For a linked report run whose email status is
`held`, use `make reconcile-email-delivery REPORT_RUN_ID=<id>` so the report
run, tracker, and batch attempt are reconciled together. That command supports
held **customer** delivery only. It does not reconcile standalone delivery or
analyst summary and digest delivery.

## Reconcile an uncertain Qualys report creation

Use `reconcile-qualys-report` for a failed customer report run linked to a
tracker row when Qualys creation was requested and the artifact has no saved
Qualys ID. Run `make report-errors DAYS_BACK=7` to find the WAS report run ID.
Use the run ID and failed artifact from the incident. `detail` selects the
detail PDF and `xml` selects the XML report. The tracker ID and the remote
Qualys report ID identify different records.

The Make target runs the command inside the WAS reporting image. Deploy the
approved revision containing the target and its matching image before running
it on the operator host. For a locally built image, use `make build` from
`backend/was` at that revision.

From `backend/was`, preview one run and artifact at a time. Replace `123`
with the affected WAS report run ID.

```bash
make reconcile-qualys-report REPORT_RUN_ID=123 ARTIFACT=detail
```

Preview reads the run and searches Qualys for its exact report name and
format. If the search returns one match, verify the target and attach its ID
to the existing run.

```bash
make reconcile-qualys-report REPORT_RUN_ID=123 ARTIFACT=detail APPLY=1
```

**If preview returns zero matches**, check the Qualys report inventory before
authorizing a replacement. WAS submits a template ID for both artifacts.
Qualys documents that templated reports take the template's name and can
therefore be absent from a search for the run-specific name. A recently
created report can also take time to appear in search.
[Qualys Web Application Report](https://docs.qualys.com/en/was/api/report_creation/webapp_report.htm)

Review reports created around the original attempt under the detail PDF or
XML template name. Compare the format, creation time, owner, and target tag
against the failed run. If any report could belong to it, stop and record
the WAS run ID, candidate Qualys IDs, and supporting details for escalation.
Leave the replacement unapproved. The command attaches only a unique
run-specific name and format match.

Once the reconciliation window has elapsed since the run failed and the
inventory review found no plausible original, an operator can authorize one
replacement for that artifact.

```bash
make reconcile-qualys-report REPORT_RUN_ID=123 ARTIFACT=detail APPLY=1 REPLACEMENT_CONFIRM=REPLACE
```

The window uses `WAS_QUALYS_CREATE_RECONCILE_TIMEOUT_SECONDS` (default 30
minutes). Multiple matches, an incomplete search, or a search error require
investigation. If a replacement request is interrupted or its outcome is
unknown, preview the same run and artifact again. When one exact match becomes
visible, use `APPLY=1` to attach it. If the search is empty, repeat the
template-name inventory review around the replacement attempt. The command
consumes replacement authorization before the request, so another invocation
cannot submit a second replacement.
If a match never appears, preserve the run ID and Qualys evidence for escalation.

Successful reconciliation ends with the Qualys ID attached. Generation, upload, and
email are separate operator actions. For an intended customer delivery, check
that the linked tracker row is the oldest eligible manual row for its exact
target tag before running `make manual-report TAG="CUSTOMER_TAG"`. That target
selects by tag, processes one row, and sends to the configured customer
recipients. For a run originally intended for test recipients, preserve the
approved recipient override when resuming generation. The `manual-report`
Make target does not pass `TEST_RECIPIENTS` to the worker.

## Unsupported recovery paths

The repository does not provide a safe automated recovery command for these
states:

- A held standalone delivery. The ordinary standalone mail command blocks the
  run even when previous failures are included.
- A held analyst-purpose report delivery, batch summary, or assignee digest
  delivery.
- An uncertain Qualys create for a run outside the tracker-backed customer
  workflow described above.
- A partially completed Qualys web-application deletion.
- Target-removal or deletion reconciliation after the production tracker has
  recorded manual follow-up.

For held standalone or analyst email, preserve the report-run and delivery
evidence, determine the SES outcome through the approved AWS investigation
process, and escalate for a reviewed recovery decision. Do not reset delivery
rows, regenerate a report, or send a replacement message merely because the
outcome is unknown. The customer-only reconciliation command must not be used
for these delivery purposes.

Production web-application deletion can partially succeed before a later
Qualys request fails. The tracker records manual follow-up instead of blindly
replaying the deletion set. Verify the current Qualys state against the
tracker evidence and escalate the remaining work. The guarded manual-report
recovery command is not a deletion-retry command.

Do not use recovery to bypass `manual_report`, explicit operator notes,
unresolved Qualys operation failures, held delivery, or uncertain Qualys
report creation. A completed scan containing Qualys error webapps is part of
the automated reporting flow and does not use this manual-recovery command.

# WAS SES sending and delivery events (CRASM-4818)

WAS can provision a dedicated sending role, SES configuration set, event
destination and encrypted Standard SNS topic through the XFD Terraform root.
The default is **disabled**, including for an existing WAS reporting host.
Enabling SES connects the workload policy directly to the XFD sending role.
Terraform does not update the running mailer's environment.
The approved SES identity, DNS verification, subscriptions, application
integration and live validation are separate operational steps.

SES publishes Delivery, Bounce, Complaint and Reject events for backend
tracking. This deployment creates no email subscription. An unfiltered
mailbox would receive successful deliveries as well as failures, and event
payloads can include recipient addresses, message headers and diagnostics.
Keep these records in the approved notification path.

## Offline review

Use a disposable copy of `infrastructure/` without credentials, backend
metadata or state. The mock tests cover the full root and require a Terraform
CLI with plan-time mock overrides (tested with 1.17.1). The deployment
configuration retains Terraform 1.0.7 compatibility and the existing AWS
provider 4.x constraint. Use an approved filesystem provider mirror for
AWS and random, with a trusted lock file and no direct registry fallback.

```sh
export CHECKPOINT_DISABLE=1 AWS_EC2_METADATA_DISABLED=true
terraform fmt -check -recursive
terraform init -backend=false -input=false -plugin-dir="$PROVIDER_MIRROR"
terraform validate
terraform test -filter=tests/was-ses.tftest.hcl
```

The test file uses mock providers and synthetic settings. A real plan can
contact AWS even with the feature disabled. Only the authorized deployment
owner should run real plans and applies.

## Approval and ownership

The approved infrastructure target is the XFD commercial account
`957221700844` in `us-east-1`. Record the stage, verified identity, operators
and approval in the deployment record. The example sender is fictional.
Keep the feature disabled until the actual sender and cutover are approved.

```hcl
was_ses = {
  enabled             = true
  account_id          = "957221700844"
  use_domain_identity = true
}
was_reporting_ses_email_source = "reports@example.org"
```

- **Infrastructure owner** verifies the workload account, `aws_partition = "aws"`,
  `aws_region = "us-east-1"`, `is_dmz = true` and `create_was_reporting_instance = true`.
  The sender and workload grant share these conditions. The `aws.was_ses`
  provider also restricts the deployment credentials to the XFD account.
  Stop if the outputs are absent or the plan targets a different environment.
  Verify permissions boundaries, organization policies and resource ownership.
- **Identity owner** checks SES v2 `GetEmailIdentity` for
  `VerifiedForSendingStatus` and `GetAccount` for `SendingEnabled`,
  `ProductionAccessEnabled` and sufficient quota in that Region. Verify the
  exact sender and authentication requirements. Use `use_domain_identity = false`
  for a verified email address or `true` for its exact verified domain.
  Both restrict the From address. A repository default is not proof of approval.
- **Notification owner** approves the dedicated topic and key. The stack
  manages the entire topic policy. Stop if a pre-existing topic is required.
  Arrange an encrypted test subscription with access and retention controls
  before sending. Preserve the SNS envelope by disabling raw delivery.
- **Workload owner** confirms the exact reporting instance role. Creating the
  new role grants direct trust to that role. In the same account that trust
  can permit assumption immediately, even before the caller policy changes.
  Approve that access before provisioning. Review the actual runtime settings
  and retain the last approved XFD configuration for rollback.

## Deployment by the authorized owner

This deployment is intentionally split into two phases. Phase 1 (this PR)
provisions the new XFD-owned infrastructure without touching the running mailer.
Phase 2 (the bounce project) performs the cutover once mailer integration is
validated.

### Phase 1 — Provision new infrastructure (this PR)

1. Review the existing XFD state and select the matching backend and variable
   file. The infrastructure workflow uses `stage-cd.tfvars` for staging and
   applies on `develop`. The Makefile default points at a different environment.
   Enable SES by setting `was_ses = { enabled = true, account_id = "957221700844",
   use_domain_identity = true }` in the target variable file. Verify the
   identity and region match the verified sender.
2. Review the enabled plan. Expect seven new messaging resources. The existing
   workload caller policy (`was_reporting_ses_assume_role`) must show an
   in-place update only if it already exists; it continues to target
   `was_reporting_ses_role_arn` (the current external role). Stop on
   replacements, deletions of the caller policy, or unrelated changes. Email
   delivery is unaffected by this apply — the mailer still uses the external role.
3. Apply and record the Terraform outputs `was_ses_region`,
   `was_ses_email_identity_arn`, `was_ses_sender_email`,
   `was_ses_configuration_set_name`, `was_ses_events_topic_arn` and
   `was_ses_sender_role_arn`. Give these values to the bounce project owner.
4. Verify the topic policy restricts publishing to the approved SES account
   and configuration set, denies insecure transport and uses the dedicated
   rotating key. Confirm the event destination is enabled.

### Phase 2 — Cutover (bounce project)

5. Update `was_reporting_ses_role_arn` in the target variable file to the
   `was_ses_sender_role_arn` output from Phase 1. Update `WAS_SES_ROLE_ARN`
   in the runtime environment to the same value. Add `ConfigurationSetName`
   to the `send_raw_email` call in the mailer. Test using the approved workload
   and a synthetic message before resuming customer traffic.

## Validation record

Use synthetic content and the actual approved workload identity. Never use
customer reports or mark production runs sent. For each test record UTC time,
operator, account, Region, configuration set, SES message ID, SNS message ID,
expected and observed result, and a restricted evidence reference. Match the
send response to the event's `mail.messageId`. SES acceptance alone does
not establish recipient delivery.

| Check | Required evidence | Live result |
| --- | --- | --- |
| Approved workload and identity | Role assumed and test send accepted with the set | Pending |
| `success@simulator.amazonses.com` | Delivery at the approved subscriber | Pending |
| `bounce@simulator.amazonses.com` | Bounce at the approved subscriber | Pending |
| `complaint@simulator.amazonses.com` | Complaint at the approved subscriber | Pending |
| Reject | Enabled destination includes Reject and the exact topic ARN | Pending |
| Security | TLS enforcement, SNS key ARN, successful encrypted publish, wrong caller and sender denied | Pending |

If events are missing, check the configuration set, topic and subscription
policies, and KMS request context against the approved ARNs. Do not widen
access or resend customer mail to diagnose a missing event.

## Rollback

Pause sending and reconcile accepted message IDs before any retry. Preserve
the subscriber, evidence, topic and key for in-flight events and retention.
Restore the last approved XFD infrastructure and matching runtime settings
through a reviewed plan. If this is the first deployment, keep mail paused
until the infrastructure owner repairs the XFD path. Verify with synthetic
content before resuming. Disabling SES or the reporting host requests
destruction of the caller grant, topic and key. Their destruction guards
require a separate decommissioning review.

## References

- [STS role trust and same-account access](https://docs.aws.amazon.com/STS/latest/APIReference/API_AssumeRole.html)
- [SES permissions and resources](https://docs.aws.amazon.com/service-authorization/latest/reference/list_ses.html)
- [SES publishing to SNS](https://docs.aws.amazon.com/ses/latest/dg/event-publishing-add-event-destination-sns.html)
- [SNS encryption and service permissions](https://docs.aws.amazon.com/sns/latest/dg/sns-key-management.html)
- [SES mailbox simulator](https://docs.aws.amazon.com/ses/latest/dg/send-an-email-from-console.html)

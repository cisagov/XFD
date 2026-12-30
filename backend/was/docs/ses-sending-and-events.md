# WAS SES sending and delivery events (CRASM-4818)

WAS can provision a dedicated sending role, SES configuration set, event
destination and encrypted Standard SNS topic through the XFD Terraform root.
XFD provisioning is **disabled by default**. Keep the existing external
role in use until the bounce project is complete and cutover is approved.

| Setting | Phase 1 — Provision XFD | Phase 2 — Switch WAS |
| --- | --- | --- |
| `was_ses.enabled` | Set to true after provisioning approval | Keep true |
| `was_reporting_ses_role_arn` (instance policy) | Keep the current external ARN | Set to the XFD `was_ses_sender_role_arn` output |
| `WAS_SES_ROLE_ARN` (mailer) | Keep the same external ARN | Set to the same XFD ARN |
| Report configuration set | Leave live sends unchanged | Pass `was_ses_configuration_set_name` on sends and retries |

The instance policy follows the reporting host. Enabling XFD provisioning
leaves that policy's target unchanged. Terraform does not update the running
mailer's environment.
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
Keep provisioning disabled until the sender and Phase 1 access are approved.
Approve the live cutover separately.

```hcl
was_ses = {
  enabled             = true
  account_id          = "957221700844"
  use_domain_identity = false
}
was_reporting_ses_email_source = "reports@example.org"
```

- **Infrastructure owner** verifies the workload account, `aws_partition = "aws"`,
  `aws_region = "us-east-1"`, `is_dmz = true` and `create_was_reporting_instance = true`.
  The `aws.was_ses` provider restricts deployment credentials to the XFD
  account when enabled. The existing instance policy depends only on the
  reporting host and retains its configured target.
  Stop if the outputs are absent or the plan targets a different environment.
  Verify permissions boundaries, organization policies and resource ownership.
- **Identity owner** checks SES v2 `GetEmailIdentity` for the exact sender in
  XFD `us-east-1`. Confirm the email address is explicitly verified and
  `VerifiedForSendingStatus` is true. [SES identity requirements](https://docs.aws.amazon.com/ses/latest/dg/creating-identities.html)
  classify configuration sets as advanced sending. Inherited domain
  verification alone is insufficient. Use `use_domain_identity = false` to
  scope the grant to the verified address. Check `GetAccount` for
  `SendingEnabled`, `ProductionAccessEnabled` and sufficient quota before
  switching customer traffic.
- **Notification owner** approves the dedicated topic and key. The stack
  manages the entire topic policy. Stop if a pre-existing topic is required.
  Arrange an encrypted test subscription with access and retention controls
  before sending. Preserve the SNS envelope by disabling raw delivery.
- **Workload owner** confirms the exact reporting instance role. Creating the
  new role adds a trust entry for the reporting role. IAM role assumption always
  requires both the trust policy on the target role and an `sts:AssumeRole`
  permission in the caller's identity policy. In Phase 1 the caller policy still
  targets the external role, so assumption of the new XFD sender is not possible
  until Phase 2. Confirm that scope before provisioning. Record the active
  external role ARN, sender, Region and mailer version in the restricted
  deployment record for rollback. Keep the external sending path available
  through cutover validation.

## Deployment by the authorized owner

### Phase 1 — Provision XFD alongside the existing sender

1. Review the existing XFD state and select the matching backend and variable
   file. The infrastructure workflow uses `stage-cd.tfvars` for staging and
   applies on `develop`. The Makefile default points at a different environment.
   Confirm the existing `was_reporting_ses_assume_role` policy and the running
   mailer's `WAS_SES_ROLE_ARN` both target the approved external role.
2. Use the example above with the verified sender and identity type. For the
   existing host, expect seven new resources and **no changes** to the caller
   policy. Stop if the plan changes the instance, caller policy or unrelated
   resources. Leave `was_reporting_ses_role_arn` and the runtime settings alone.
3. Apply and record the Terraform outputs `was_ses_region`,
   `was_ses_email_identity_arn`, `was_ses_sender_email`,
   `was_ses_configuration_set_name`, `was_ses_events_topic_arn` and
   `was_ses_sender_role_arn`. Give these values to the bounce project owner.
4. Verify the topic policy restricts publishing to the approved SES account
   and configuration set, denies insecure transport and uses the dedicated
   rotating key. Confirm the event destination is enabled.

### Phase 2 — Switch WAS after the bounce project is complete

1. Confirm the mailer passes `was_ses_configuration_set_name` as
   `ConfigurationSetName` on report sends and retries. Verify internal mail
   behavior, recipient authorization, the approved subscriber and backend
   readiness. Obtain cutover approval.
2. Pause sending. Review and apply the change to `was_reporting_ses_role_arn`
   using the exact `was_ses_sender_role_arn` output from Phase 1. Expect an
   in-place change to the existing caller policy. Keep XFD provisioning enabled.
3. Set `WAS_SES_ROLE_ARN` to the same ARN and `WAS_EMAIL_SOURCE` to
   `was_ses_sender_email`. Verify the client Region matches `was_ses_region`.
   Start the updated mailer with these settings and complete the synthetic
   checks below before resuming customer traffic.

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

**Phase 1.** Stop the rollout and verify the existing policy and mailer still
use the external role. Resolve provisioning issues before scheduling cutover.

**Phase 2.** Pause sending and reconcile accepted message IDs before any
retry. Confirm the previous external role is still approved and available.
Restore its ARN in `was_reporting_ses_role_arn` through a reviewed plan and
in `WAS_SES_ROLE_ARN` at runtime. Restore the previous sender, Region and
mailer configuration, including the previous configuration set behavior.
Keep sending paused until a synthetic message succeeds through the restored path.

Preserve the subscriber, evidence, topic and key for in-flight events.
Turning off `was_ses.enabled` requests removal of the XFD resources and leaves
the caller policy targeting its configured ARN. The topic and key have
`prevent_destroy` guards. Disabling the reporting host also requests removal
of its caller policy. Review decommissioning separately.

## References

- [STS role trust and same-account access](https://docs.aws.amazon.com/STS/latest/APIReference/API_AssumeRole.html)
- [SES permissions and resources](https://docs.aws.amazon.com/service-authorization/latest/reference/list_ses.html)
- [SES publishing to SNS](https://docs.aws.amazon.com/ses/latest/dg/event-publishing-add-event-destination-sns.html)
- [SNS encryption and service permissions](https://docs.aws.amazon.com/sns/latest/dg/sns-key-management.html)
- [SES mailbox simulator](https://docs.aws.amazon.com/ses/latest/dg/send-an-email-from-console.html)

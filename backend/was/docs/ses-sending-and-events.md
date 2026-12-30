# WAS SES sending and delivery events (CRASM-4818)

WAS can provision a dedicated sending role, SES configuration set, event
destination and encrypted Standard SNS topic through the XFD Terraform root.
The default is **disabled**, including for an existing WAS reporting host.
Provisioning does not change the caller policy or the running mailer.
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

Record the approved account ID, partition, Region, stage, identity, operators
and change approval in the deployment record. The following values are
fictional. Keep the feature disabled pending approval.

```hcl
was_ses = {
  enabled             = true
  account_id          = "111111111111"
  use_domain_identity = true
}
was_reporting_ses_email_source = "reports@example.org"
```

- **Infrastructure owner** confirms that `is_dmz` and
  `create_was_reporting_instance` are both true for the approved workload.
  Otherwise the SES resources and outputs are absent. Do not enable EC2 just to
  create messaging resources. The `aws.was_ses` provider uses the deployment
  credentials, restricts the account ID and uses `aws_region`. It does not
  assume a deployment role in another account. Verify `aws_partition`,
  permissions boundaries, organization policies and resource ownership.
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
  and preserve their previous values for rollback.

## Deployment by the authorized owner

1. Review the existing XFD state and select the matching backend and variable
   file. The infrastructure workflow uses `stage-cd.tfvars` for staging and
   applies on `develop`. The Makefile default points at a different environment.
   Verify that enabling SES is the only intended change. Review a saved plan
   for seven new managed resources and no changes to the host or active
   assume-role policy. Stop on collisions, replacements or unrelated changes.
2. Apply the reviewed plan through the approved process. Record the Terraform
   outputs `was_ses_region`, `was_ses_email_identity_arn`, `was_ses_sender_email`,
   `was_ses_configuration_set_name`, `was_ses_events_topic_arn` and
   `was_ses_sender_role_arn`. Give these values to the backend owner.
3. Verify the topic policy restricts publishing to the approved SES account
   and configuration set, denies insecure transport and uses the dedicated
   rotating key. Confirm the live subscription and event destination.
4. Test using the approved workload and a synthetic message with the candidate
   role and explicit `ConfigurationSetName`. IAM scoping alone does not require
   the caller to include the configuration set. The current WAS mailer does
   not supply it. Do not switch customer traffic until the mailer owner has
   validated report sends, retries and internal mail behavior.
5. For an approved cutover, pause sending and coordinate a separate change
   to `was_reporting_ses_role_arn` and the runtime `WAS_SES_ROLE_ARN` using
   the same output ARN. Verify `WAS_EMAIL_SOURCE` and the SES Region. Do not
   overwrite unrelated service Regions. Repeat the validation before resuming.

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

Pause new sends on the affected path. If cutover occurred, restore the
previous caller policy, role ARN, sender, Region and mailer configuration
together. Verify the previous path with synthetic content. Reconcile accepted
message IDs before any retry. Preserve the subscriber, evidence, topic and
key for in-flight events and retention. Revert to the last approved Terraform
revision through a reviewed plan. For an initial failed deployment, isolate
the new sender and coordinate cleanup with the owner. Disabling WAS SES or its reporting host
after provisioning requests destruction. The topic and key have destruction
guards. Decommissioning requires a separate review.

## References

- [STS role trust and same-account access](https://docs.aws.amazon.com/STS/latest/APIReference/API_AssumeRole.html)
- [SES permissions and resources](https://docs.aws.amazon.com/service-authorization/latest/reference/list_ses.html)
- [SES publishing to SNS](https://docs.aws.amazon.com/ses/latest/dg/event-publishing-add-event-destination-sns.html)
- [SNS encryption and service permissions](https://docs.aws.amazon.com/sns/latest/dg/sns-key-management.html)
- [SES mailbox simulator](https://docs.aws.amazon.com/ses/latest/dg/send-an-email-from-console.html)

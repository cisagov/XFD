output "worker_ecs_repository_url" {
  value = aws_ecr_repository.worker.repository_url
}

output "open_cti_backfill_script" {
  description = <<-EOT
    The exact boot-time payload aws_instance.open_cti's user_data runs at a
    genuine first boot (see open_cti.tf's local.open_cti_user_data and its
    header comment). Because user_data_replace_on_change = false never fires
    it against an instance that's already running, the already-running
    stage-cd instance needs this replayed against it by hand, once, to pick
    up the .env-automation systemd units:

      terraform output -raw open_cti_backfill_script > /tmp/open-cti-backfill.sh
      aws ssm send-command \
        --instance-ids <stage-cd instance id> \
        --document-name AWS-RunShellScript \
        --parameters commands="$(cat /tmp/open-cti-backfill.sh)"

    open-cti/env.static's 11 STABLE IDENTIFIERS (XTM_COMPOSER_ID + the 10
    CONNECTOR_*_ID values) already match stage-cd's real, registered values as
    of 2026-08-17 -- confirmed against that box's actual .env, not left as
    placeholders. bootstrap.sh still refuses to render .env if any of them
    are ever reset to the literal REPLACE_ME_STABLE_UUID placeholder, but a
    value that's simply wrong (e.g. a freshly-generated UUID swapped in by
    mistake) would pass that check silently and cause OpenCTI to register
    duplicate connectors on next boot -- don't regenerate these for stage-cd.

    docker-compose.yml, rabbitmq.conf, bootstrap.sh, env.static, and both
    systemd units are NOT part of this payload either -- this script only
    installs open-cti/refresh-repo.sh, which git-clones/pulls
    var.open_cti_repo_url at var.open_cti_repo_branch into
    /opt/open-cti-repo and runs everything straight out of that checkout.
    That means the instance needs real outbound internet access to reach
    that URL (git-over-HTTPS) -- confirm that before backfilling, or
    refresh-repo.sh's `git clone` step will simply hang or fail.
  EOT
  value       = local.open_cti_user_data
  sensitive   = true
}

# output "db_accessor_instance_id" {
#   value = try(aws_instance.db_accessor[0].id, null)
# }

output "was_reporting_instance_id" {
  description = "ID of the WAS reporting EC2 instance when enabled."
  value       = try(aws_instance.was_reporting[0].id, null)
}

output "was_reporting_private_ip" {
  description = "Private IP address of the WAS reporting EC2 instance when enabled."
  value       = try(aws_instance.was_reporting[0].private_ip, null)
}

output "was_ses_sender_role_arn" {
  description = "XFD sending role ARN. Use it for was_reporting_ses_role_arn and WAS_SES_ROLE_ARN only at the approved bounce project cutover."
  value       = local.create_was_ses ? aws_iam_role.was_ses_sender[0].arn : null
}

output "was_ses_configuration_set_name" {
  description = "ConfigurationSetName for WAS report sends after mailer integration."
  value       = local.create_was_ses ? aws_ses_configuration_set.was_reporting[0].name : null
}

output "was_ses_events_topic_arn" {
  description = "Encrypted SNS topic for WAS Delivery, Bounce, Complaint and Reject events."
  value       = local.create_was_ses ? aws_sns_topic.was_ses_events[0].arn : null
}

output "was_ses_email_identity_arn" {
  description = "Existing verified SES address or domain identity selected for WAS."
  value       = local.create_was_ses ? local.was_ses_identity_arn : null
}

output "was_ses_region" {
  description = "AWS Region for WAS SES and SNS."
  value       = local.create_was_ses ? var.aws_region : null
}

output "was_ses_sender_email" {
  description = "Exact From address authorized by the new sending role."
  value       = local.create_was_ses ? var.was_reporting_ses_email_source : null
}

output "techops_reports_producer_iam_policy_json" {
  description = "Identity policy for the external producer-role owners to review and attach."
  value = var.techops_reports.enabled ? jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "UploadCyHyReports"
        Effect   = "Allow"
        Action   = local.techops_reports_producer_actions
        Resource = local.techops_reports_object_arns
      },
      {
        Sid      = "LocateReportsBucket"
        Effect   = "Allow"
        Action   = "s3:GetBucketLocation"
        Resource = local.techops_reports_bucket_arn
        Condition = {
          Bool = { "aws:SecureTransport" = "true" }
        }
      },
      {
        Sid       = "UseReportKeyThroughS3"
        Effect    = "Allow"
        Action    = ["kms:GenerateDataKey", "kms:Decrypt"]
        Resource  = var.techops_reports.kms_key_arn
        Condition = local.techops_reports_kms_conditions
      },
    ]
  }) : null
}

output "techops_reports_reader_iam_policy_json" {
  description = "Identity policy for the approved analyst-role owners to review and attach."
  value = var.techops_reports.enabled && length(var.techops_reports.reader_role_arns) > 0 ? jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "DownloadCyHyReports"
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = local.techops_reports_object_arns
      },
      {
        Sid      = "ListCyHyReportPrefixes"
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = local.techops_reports_bucket_arn
        Condition = {
          StringLike = { "s3:prefix" = [for prefix in local.techops_reports_prefixes : "${prefix}*"] }
          Bool       = { "aws:SecureTransport" = "true" }
        }
      },
      {
        Sid      = "LocateReportsBucket"
        Effect   = "Allow"
        Action   = "s3:GetBucketLocation"
        Resource = local.techops_reports_bucket_arn
        Condition = {
          Bool = { "aws:SecureTransport" = "true" }
        }
      },
      {
        Sid       = "DecryptReportsThroughS3"
        Effect    = "Allow"
        Action    = "kms:Decrypt"
        Resource  = var.techops_reports.kms_key_arn
        Condition = local.techops_reports_kms_conditions
      },
    ]
  }) : null
}

output "techops_reports_reader_kms_key_policy_statement_json" {
  description = "Statement for the key owner to append to the existing CMK policy, preserving administration and producer access."
  value = var.techops_reports.enabled && length(var.techops_reports.reader_role_arns) > 0 ? jsonencode({
    Sid       = "AllowCyHyReportReadersThroughS3"
    Effect    = "Allow"
    Principal = { AWS = sort(tolist(var.techops_reports.reader_role_arns)) }
    Action    = "kms:Decrypt"
    Resource  = "*"
    Condition = local.techops_reports_kms_conditions
  }) : null
}

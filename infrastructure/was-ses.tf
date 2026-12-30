# Use the XFD deployment credentials for both the workload and the sender.
provider "aws" {
  alias               = "was_ses"
  region              = var.aws_region
  allowed_account_ids = var.was_ses.enabled ? [var.was_ses.account_id] : null
}

locals {
  create_was_ses = (
    var.was_ses.enabled && local.create_was_reporting_instance &&
    var.aws_partition == "aws" && var.aws_region == "us-east-1" &&
    data.aws_caller_identity.current.account_id == var.was_ses.account_id
  )
  was_ses_tags = {
    Project = var.project
    Stage   = var.stage
    Owner   = "Crossfeed managed resource"
  }
  was_ses_identity     = var.was_ses.use_domain_identity ? split("@", var.was_reporting_ses_email_source)[1] : var.was_reporting_ses_email_source
  was_ses_identity_arn = "arn:${var.aws_partition}:ses:${var.aws_region}:${var.was_ses.account_id}:identity/${local.was_ses_identity}"

  # The KMS policy needs the topic ARN before the encrypted topic exists.
  was_ses_topic_name = "was-ses-events-${var.stage}"
  was_ses_topic_arn  = "arn:${var.aws_partition}:sns:${var.aws_region}:${var.was_ses.account_id}:${local.was_ses_topic_name}"
}

resource "aws_iam_role" "was_ses_sender" {
  provider = aws.was_ses
  count    = local.create_was_ses ? 1 : 0
  name     = "crossfeed-was-ses-sender-${var.stage}"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "AllowWasReportingEC2"
        Effect = "Allow"
        Principal = {
          AWS = aws_iam_role.was_reporting[0].arn
        }
        Action = "sts:AssumeRole"
      }
    ]
  })

  tags = local.was_ses_tags
}

resource "aws_iam_role_policy" "was_ses_sender_send" {
  provider = aws.was_ses
  count    = local.create_was_ses ? 1 : 0
  name     = "crossfeed-was-ses-sender-${var.stage}-send"
  role     = aws_iam_role.was_ses_sender[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid    = "SendRawEmailViaIdentity"
      Effect = "Allow"
      Action = "ses:SendRawEmail"
      Resource = [
        local.was_ses_identity_arn,
        aws_ses_configuration_set.was_reporting[0].arn,
      ]
      Condition = { StringEquals = { "ses:FromAddress" = var.was_reporting_ses_email_source } }
    }]
  })
}

resource "aws_ses_configuration_set" "was_reporting" {
  provider        = aws.was_ses
  count           = local.create_was_ses ? 1 : 0
  name            = "was-reporting-${var.stage}"
  sending_enabled = true
}

resource "aws_kms_key" "was_ses_events" {
  provider                = aws.was_ses
  count                   = local.create_was_ses ? 1 : 0
  description             = "WAS SES delivery events for ${var.stage}"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  tags                    = local.was_ses_tags

  # In a KMS key policy "*" identifies this key. Delegate management via
  # account IAM without granting the workload access to message data.
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "DelegateKeyAdministration"
        Effect    = "Allow"
        Principal = { AWS = "arn:${var.aws_partition}:iam::${var.was_ses.account_id}:root" }
        Action = [
          "kms:CancelKeyDeletion",
          "kms:DescribeKey",
          "kms:DisableKey",
          "kms:DisableKeyRotation",
          "kms:EnableKey",
          "kms:EnableKeyRotation",
          "kms:GetKeyPolicy",
          "kms:GetKeyRotationStatus",
          "kms:ListResourceTags",
          "kms:PutKeyPolicy",
          "kms:ScheduleKeyDeletion",
          "kms:TagResource",
          "kms:UntagResource",
        ]
        Resource = "*"
      },
      {
        Sid       = "AllowSesForWasTopic"
        Effect    = "Allow"
        Principal = { Service = "ses.amazonaws.com" }
        Action    = ["kms:Decrypt", "kms:GenerateDataKey*"]
        Resource  = "*"
        Condition = {
          StringEquals = {
            "aws:SourceAccount"                      = var.was_ses.account_id
            "kms:EncryptionContext:aws:sns:topicArn" = local.was_ses_topic_arn
          }
          ArnEquals = { "aws:SourceArn" = aws_ses_configuration_set.was_reporting[0].arn }
        }
      },
      {
        Sid       = "AllowSnsForWasTopic"
        Effect    = "Allow"
        Principal = { Service = "sns.amazonaws.com" }
        Action    = ["kms:Decrypt", "kms:GenerateDataKey"]
        Resource  = "*"
        Condition = {
          StringEquals = { "kms:EncryptionContext:aws:sns:topicArn" = local.was_ses_topic_arn }
          ArnEquals    = { "aws:SourceArn" = local.was_ses_topic_arn }
        }
      }
    ]
  })

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_sns_topic" "was_ses_events" {
  provider          = aws.was_ses
  count             = local.create_was_ses ? 1 : 0
  name              = local.was_ses_topic_name
  fifo_topic        = false
  kms_master_key_id = aws_kms_key.was_ses_events[0].arn
  tags              = local.was_ses_tags

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_sns_topic_policy" "was_ses_events" {
  provider = aws.was_ses
  count    = local.create_was_ses ? 1 : 0
  arn      = aws_sns_topic.was_ses_events[0].arn

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AllowSesPublish"
        Effect    = "Allow"
        Principal = { Service = "ses.amazonaws.com" }
        Action    = "sns:Publish"
        Resource  = aws_sns_topic.was_ses_events[0].arn
        Condition = {
          StringEquals = { "aws:SourceAccount" = var.was_ses.account_id }
          ArnEquals    = { "aws:SourceArn" = aws_ses_configuration_set.was_reporting[0].arn }
        }
      },
      {
        # Block direct publishes even from same-account identities with SNS grants.
        # ArnNotEqualsIfExists fires when aws:SourceArn is absent (direct IAM calls)
        # as well as when it is present but does not match the configuration set.
        Sid       = "DenyOtherSources"
        Effect    = "Deny"
        Principal = "*"
        Action    = "sns:Publish"
        Resource  = aws_sns_topic.was_ses_events[0].arn
        Condition = {
          ArnNotEqualsIfExists = { "aws:SourceArn" = aws_ses_configuration_set.was_reporting[0].arn }
        }
      },
      {
        Sid       = "DenyInsecureTransport"
        Effect    = "Deny"
        Principal = "*"
        Action    = "sns:*"
        Resource  = aws_sns_topic.was_ses_events[0].arn
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      }
    ]
  })
}

resource "aws_ses_event_destination" "was_reporting_sns" {
  provider               = aws.was_ses
  count                  = local.create_was_ses ? 1 : 0
  name                   = "was-reporting-${var.stage}-sns"
  configuration_set_name = aws_ses_configuration_set.was_reporting[0].name
  enabled                = true

  matching_types = ["bounce", "complaint", "delivery", "reject"]

  sns_destination {
    topic_arn = aws_sns_topic.was_ses_events[0].arn
  }

  depends_on = [aws_sns_topic_policy.was_ses_events]
}

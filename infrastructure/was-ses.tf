# WAS SES infrastructure: sending role, configuration set, dedicated SNS topic
# for delivery events, and event destination wiring. All resources are gated on
# local.create_was_reporting_instance so they coexist with the EC2 instance and
# its IAM role in was-reporting.tf.

locals {
  create_was_ses = local.create_was_reporting_instance
}

# ---------------------------------------------------------------------------
# SES sending role
# WAS assumes this role to call ses:SendRawEmail through the approved sender
# identity. The trust policy is scoped to the EC2 instance role only.
# ---------------------------------------------------------------------------
resource "aws_iam_role" "was_ses_sender" {
  count = local.create_was_ses ? 1 : 0
  name  = "crossfeed-was-ses-sender-${var.stage}"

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

  tags = {
    Project = var.project
    Stage   = var.stage
    Owner   = "Crossfeed managed resource"
  }
}

resource "aws_iam_role_policy" "was_ses_sender_send" {
  count = local.create_was_ses ? 1 : 0
  name  = "crossfeed-was-ses-sender-${var.stage}-send"
  role  = aws_iam_role.was_ses_sender[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "SendRawEmailViaIdentity"
        Effect = "Allow"
        Action = "ses:SendRawEmail"
        Resource = "arn:${var.aws_partition}:ses:${var.aws_region}:${data.aws_caller_identity.current.account_id}:identity/${var.was_reporting_ses_email_source}"
      }
    ]
  })
}

# ---------------------------------------------------------------------------
# SES configuration set
# A dedicated configuration set for WAS report delivery. The mailer must pass
# this name in every SendRawEmail call via WAS_SES_CONFIGURATION_SET_NAME.
# ---------------------------------------------------------------------------
resource "aws_ses_configuration_set" "was_reporting" {
  count = local.create_was_ses ? 1 : 0
  name  = "was-reporting-${var.stage}"
}

# ---------------------------------------------------------------------------
# SNS topic for WAS SES delivery events
# Encrypted with the AWS-managed SNS key (alias/aws/sns) so SES can publish
# natively without additional KMS key policy statements.
# ---------------------------------------------------------------------------
resource "aws_sns_topic" "was_ses_events" {
  count             = local.create_was_ses ? 1 : 0
  name              = "was-ses-events-${var.stage}"
  kms_master_key_id = "alias/aws/sns"

  tags = {
    Project = var.project
    Stage   = var.stage
    Owner   = "Crossfeed managed resource"
  }
}

data "aws_iam_policy_document" "was_ses_events_topic_policy" {
  count = local.create_was_ses ? 1 : 0

  statement {
    sid     = "AllowSesPublish"
    effect  = "Allow"
    actions = ["sns:Publish"]

    principals {
      type        = "Service"
      identifiers = ["ses.amazonaws.com"]
    }

    resources = [aws_sns_topic.was_ses_events[0].arn]

    # Scope to this account to prevent confused-deputy attacks.
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }

    # Scope to the WAS configuration set so only WAS delivery events publish here.
    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values = [
        "arn:${var.aws_partition}:ses:${var.aws_region}:${data.aws_caller_identity.current.account_id}:configuration-set/${aws_ses_configuration_set.was_reporting[0].name}",
      ]
    }
  }
}

resource "aws_sns_topic_policy" "was_ses_events" {
  count  = local.create_was_ses ? 1 : 0
  arn    = aws_sns_topic.was_ses_events[0].arn
  policy = data.aws_iam_policy_document.was_ses_events_topic_policy[0].json
}

# ---------------------------------------------------------------------------
# SES event destination: configuration set → SNS topic
# Publishes Send, Delivery, Bounce, Complaint, and Reject events. Send is
# included alongside the ticket-required four to provide full lifecycle
# visibility from initial dispatch through final delivery outcome.
# ---------------------------------------------------------------------------
resource "aws_ses_event_destination" "was_reporting_sns" {
  count                  = local.create_was_ses ? 1 : 0
  name                   = "was-reporting-${var.stage}-sns"
  configuration_set_name = aws_ses_configuration_set.was_reporting[0].name
  enabled                = true

  matching_types = ["send", "delivery", "bounce", "complaint", "reject"]

  sns_destination {
    topic_arn = aws_sns_topic.was_ses_events[0].arn
  }
}

# ---------------------------------------------------------------------------
# Optional email subscription for WAS SES delivery events
# Set was_ses_events_subscription_email to receive bounce and complaint
# notifications at a monitored address. No subscription is created when the
# variable is left at its default empty string.
# ---------------------------------------------------------------------------
resource "aws_sns_topic_subscription" "was_ses_events_email" {
  count     = local.create_was_ses && var.was_ses_events_subscription_email != "" ? 1 : 0
  topic_arn = aws_sns_topic.was_ses_events[0].arn
  protocol  = "email"
  endpoint  = var.was_ses_events_subscription_email
}

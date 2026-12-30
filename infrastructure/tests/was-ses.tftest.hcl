# The provider is mocked even for enabled cases. No credentials or AWS calls.
mock_provider "random" {}
mock_provider "aws" { alias = "main" }
mock_provider "aws" { alias = "other" }
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "957221700844" }
  }
  mock_data "aws_region" {
    defaults = { name = "us-east-1" }
  }
  mock_data "aws_availability_zones" {
    defaults = { names = ["us-east-1a", "us-east-1b"] }
  }
  # The shared root reads these values when planning the DMZ network and worker.
  mock_data "aws_ssm_parameter" {
    defaults = { value = "[]" }
  }
  mock_resource "aws_vpc" {
    override_during = plan
    defaults        = { id = "vpc-0123456789abcdef0" }
  }
  mock_resource "aws_iam_role" {
    override_during = plan
    defaults        = { arn = "arn:aws:iam::957221700844:role/crossfeed-was-reporting-test" }
  }
}
mock_provider "aws" {
  alias           = "was_ses"
  override_during = plan

  mock_resource "aws_ses_configuration_set" {
    defaults = { arn = "arn:aws:ses:us-east-1:957221700844:configuration-set/was-reporting-test" }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::957221700844:role/crossfeed-was-ses-sender-test" }
  }
  mock_resource "aws_sns_topic" {
    defaults = { arn = "arn:aws:sns:us-east-1:957221700844:was-ses-events-test" }
  }
  mock_resource "aws_kms_key" {
    defaults = { arn = "arn:aws:kms:us-east-1:957221700844:key/11111111-2222-3333-4444-555555555555" }
  }
}

run "disabled_by_default" {
  command = plan
  assert {
    condition = alltrue([
      length(aws_iam_role.was_ses_sender) == 0,
      length(aws_iam_role_policy.was_ses_sender_send) == 0,
      length(aws_ses_configuration_set.was_reporting) == 0,
      length(aws_ses_event_destination.was_reporting_sns) == 0,
      length(aws_sns_topic.was_ses_events) == 0,
      length(aws_sns_topic_policy.was_ses_events) == 0,
      length(aws_kms_key.was_ses_events) == 0,
      output.was_ses_sender_role_arn == null,
      output.was_ses_configuration_set_name == null,
      output.was_ses_events_topic_arn == null,
      output.was_ses_email_identity_arn == null,
      output.was_ses_region == null,
      output.was_ses_sender_email == null,
    ])
    error_message = "An enabled WAS host alone must create no new SES resources."
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.was_reporting_ses_assume_role[0].policy).Statement == var.external_grant
    error_message = "The reporting host must retain its exact external sender grant when XFD provisioning is disabled."
  }
}

variables {
  stage                              = "test"
  is_dmz                             = true
  create_was_reporting_instance      = true
  was_reporting_ses_email_source     = "reports@example.org"
  crossfeed_playwright               = "test"
  automated_test_reports_bucket_name = "test"
  external_grant = [{
    Sid      = "AssumeExactSesRole"
    Effect   = "Allow"
    Action   = "sts:AssumeRole"
    Resource = "arn:aws:iam::246048611598:role/SesSendEmail-cyber.dhs.gov"
  }]
  fixture = {
    enabled             = true
    account_id          = "957221700844"
    use_domain_identity = true
  }
}

run "report_sender" {
  command = plan
  variables {
    was_ses = var.fixture
  }

  assert {
    condition = jsondecode(aws_iam_role.was_ses_sender[0].assume_role_policy).Statement == [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Sid       = "AllowWasReportingEC2"
      Principal = { AWS = "arn:aws:iam::957221700844:role/crossfeed-was-reporting-test" }
    }]
    error_message = "Trust must be limited to the approved workload role."
  }
  assert {
    condition = (
      jsondecode(aws_iam_role_policy.was_reporting_ses_assume_role[0].policy).Statement == var.external_grant &&
      output.was_ses_sender_role_arn == "arn:aws:iam::957221700844:role/crossfeed-was-ses-sender-test"
    )
    error_message = "Caller policy must still target the existing role; new XFD sender ARN must appear in outputs for the bounce project."
  }
  assert {
    condition = jsondecode(aws_iam_role_policy.was_ses_sender_send[0].policy).Statement == [{
      Effect = "Allow"
      Sid    = "SendRawEmailViaIdentity"
      Action = "ses:SendRawEmail"
      Resource = [
        "arn:aws:ses:us-east-1:957221700844:identity/example.org",
        aws_ses_configuration_set.was_reporting[0].arn,
      ]
      Condition = { StringEquals = { "ses:FromAddress" = "reports@example.org" } }
    }]
    error_message = "Only the approved identity, From address and report configuration set may be authorized."
  }
  assert {
    condition = (
      aws_ses_configuration_set.was_reporting[0].sending_enabled &&
      aws_ses_event_destination.was_reporting_sns[0].enabled &&
      aws_ses_event_destination.was_reporting_sns[0].matching_types == toset(["delivery", "bounce", "complaint", "reject"]) &&
      aws_ses_event_destination.was_reporting_sns[0].configuration_set_name == "was-reporting-test" &&
      aws_ses_event_destination.was_reporting_sns[0].sns_destination[0].topic_arn == aws_sns_topic.was_ses_events[0].arn &&
      output.was_ses_region == "us-east-1" &&
      output.was_ses_sender_email == "reports@example.org" &&
      output.was_ses_events_topic_arn == aws_sns_topic.was_ses_events[0].arn &&
      output.was_ses_sender_role_arn == aws_iam_role.was_ses_sender[0].arn
    )
    error_message = "The four required event types must reach the dedicated topic in the handoff."
  }
}

run "explicit_sender_cutover" {
  command = plan
  variables {
    was_ses                    = merge(var.fixture, { use_domain_identity = false })
    was_reporting_ses_role_arn = run.report_sender.was_ses_sender_role_arn
  }
  assert {
    condition = jsondecode(aws_iam_role_policy.was_reporting_ses_assume_role[0].policy).Statement == [{
      Sid      = "AssumeExactSesRole"
      Effect   = "Allow"
      Action   = "sts:AssumeRole"
      Resource = aws_iam_role.was_ses_sender[0].arn
    }]
    error_message = "An explicit cutover must replace the external grant with only the XFD sender grant."
  }
  assert {
    condition = jsondecode(aws_iam_role_policy.was_ses_sender_send[0].policy).Statement == [{
      Sid    = "SendRawEmailViaIdentity"
      Effect = "Allow"
      Action = "ses:SendRawEmail"
      Resource = [
        "arn:aws:ses:us-east-1:957221700844:identity/reports@example.org",
        aws_ses_configuration_set.was_reporting[0].arn,
      ]
      Condition = { StringEquals = { "ses:FromAddress" = "reports@example.org" } }
    }]
    error_message = "The address-scoped sender must authorize only the exact mailbox and WAS configuration set."
  }
}

run "encrypted_events" {
  command = plan
  variables {
    was_ses = merge(var.fixture, { use_domain_identity = false })
  }
  assert {
    condition = (
      output.was_ses_email_identity_arn == "arn:aws:ses:us-east-1:957221700844:identity/reports@example.org" &&
      !aws_sns_topic.was_ses_events[0].fifo_topic &&
      aws_sns_topic.was_ses_events[0].kms_master_key_id == aws_kms_key.was_ses_events[0].arn &&
      aws_kms_key.was_ses_events[0].enable_key_rotation
    )
    error_message = "Standard SNS and its rotating key must scope service access to this topic."
  }
  assert {
    condition = { for statement in jsondecode(aws_kms_key.was_ses_events[0].policy).Statement :
      statement.Principal.Service => {
        effect     = statement.Effect
        actions    = toset(statement.Action)
        conditions = statement.Condition
      } if can(statement.Principal.Service)
      } == {
      "ses.amazonaws.com" = {
        effect  = "Allow"
        actions = toset(["kms:Decrypt", "kms:GenerateDataKey*"])
        conditions = {
          StringEquals = {
            "aws:SourceAccount"                      = var.fixture.account_id
            "kms:EncryptionContext:aws:sns:topicArn" = aws_sns_topic.was_ses_events[0].arn
          }
          ArnEquals = { "aws:SourceArn" = aws_ses_configuration_set.was_reporting[0].arn }
        }
      }
      "sns.amazonaws.com" = {
        effect  = "Allow"
        actions = toset(["kms:Decrypt", "kms:GenerateDataKey"])
        conditions = {
          StringEquals = { "kms:EncryptionContext:aws:sns:topicArn" = aws_sns_topic.was_ses_events[0].arn }
          ArnEquals    = { "aws:SourceArn" = aws_sns_topic.was_ses_events[0].arn }
        }
      }
    }
    error_message = "Both service grants need their precise actions, source and topic restrictions."
  }
  assert {
    condition = jsondecode(aws_sns_topic_policy.was_ses_events[0].policy).Statement == [
      {
        Sid       = "AllowSesPublish"
        Effect    = "Allow"
        Principal = { Service = "ses.amazonaws.com" }
        Action    = "sns:Publish"
        Resource  = aws_sns_topic.was_ses_events[0].arn
        Condition = {
          StringEquals = { "aws:SourceAccount" = var.fixture.account_id }
          ArnEquals    = { "aws:SourceArn" = aws_ses_configuration_set.was_reporting[0].arn }
        }
      },
      {
        Sid       = "DenyOtherSources"
        Effect    = "Deny"
        Principal = "*"
        Action    = "sns:Publish"
        Resource  = aws_sns_topic.was_ses_events[0].arn
        Condition = { ArnNotEqualsIfExists = { "aws:SourceArn" = aws_ses_configuration_set.was_reporting[0].arn } }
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
    error_message = "Publish must be restricted to SES, with source and TLS protections."
  }
}

run "skip_without_workload" {
  command = plan
  variables {
    create_was_reporting_instance = false
    was_ses                       = var.fixture
  }
  assert {
    condition     = length(aws_iam_role.was_ses_sender) == 0 && length(aws_sns_topic.was_ses_events) == 0 && length(aws_iam_role_policy.was_reporting_ses_assume_role) == 0
    error_message = "No WAS reporting instance means no new SES resources and no caller policy."
  }
}

run "skip_wrong_workload_account" {
  command = plan
  variables {
    was_ses = var.fixture
  }
  override_data {
    target = data.aws_caller_identity.current
    values = { account_id = "222222222222" }
  }
  assert {
    condition     = length(aws_iam_role.was_ses_sender) == 0
    error_message = "A workload outside the XFD account must not get an XFD SES sender role."
  }
}

run "skip_wrong_region" {
  command = plan
  variables {
    was_ses    = var.fixture
    aws_region = "us-west-2"
  }
  assert {
    condition     = length(aws_iam_role.was_ses_sender) == 0
    error_message = "The XFD sender must be limited to us-east-1."
  }
}

run "reject_other_account" {
  command = plan
  variables {
    was_ses = merge(var.fixture, { account_id = "222222222222" })
  }
  expect_failures = [var.was_ses]
}

run "reject_invalid_account" {
  command = plan
  variables {
    was_ses = merge(var.fixture, { account_id = "11111111111*" })
  }
  expect_failures = [var.was_ses]
}

run "reject_wildcard_sending_role" {
  command = plan
  variables {
    was_reporting_ses_role_arn = "arn:aws:iam::957221700844:role/crossfeed-was-*"
  }
  expect_failures = [var.was_reporting_ses_role_arn]
}

run "reject_malformed_sending_role" {
  command = plan
  variables {
    was_reporting_ses_role_arn = "arn:aws:iam::957221700844:user/test"
  }
  expect_failures = [var.was_reporting_ses_role_arn]
}

run "reject_wildcard_sender" {
  command = plan
  variables {
    was_reporting_ses_email_source = "*@example.org"
  }
  expect_failures = [var.was_reporting_ses_email_source]
}

run "reject_sender_list" {
  command = plan
  variables {
    was_reporting_ses_email_source = "first@example.org,second@example.org"
  }
  expect_failures = [var.was_reporting_ses_email_source]
}

# WAS reporting EC2. This mirrors the P&E/OpenCTI EC2 pattern while retaining
# independent WAS variables and an intentionally smaller 50 GiB gp3 volume.
# TODO: When the approved WAS serverless resources are added, configure Lambda
# and Fargate log delivery, KMS encryption, retention, metric filters, alarms,
# dashboards, and least-privilege logging permissions. The application emits
# logs only to the process console.

locals {
  create_was_reporting_instance = var.is_dmz && var.create_was_reporting_instance
}

resource "aws_iam_role" "was_reporting" {
  count              = local.create_was_reporting_instance ? 1 : 0
  name               = "crossfeed-was-reporting-${var.stage}"
  assume_role_policy = <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Action": "sts:AssumeRole",
      "Principal": {
        "Service": "ec2.amazonaws.com"
      },
      "Effect": "Allow",
      "Sid": ""
    }
  ]
}
EOF

  tags = {
    Project = var.project
    Stage   = var.stage
    Owner   = "Crossfeed managed resource"
  }
}

resource "aws_iam_instance_profile" "was_reporting" {
  count = local.create_was_reporting_instance ? 1 : 0
  name  = "crossfeed-was-reporting-${var.stage}"
  role  = aws_iam_role.was_reporting[0].id
}

resource "aws_iam_role_policy_attachment" "was_reporting_ssm_core" {
  count      = local.create_was_reporting_instance ? 1 : 0
  role       = aws_iam_role.was_reporting[0].name
  policy_arn = "arn:${var.aws_partition}:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

data "aws_s3_bucket" "was_reporting_reports" {
  count  = local.create_was_reporting_instance ? 1 : 0
  bucket = var.was_reporting_reports_bucket_name
}

resource "aws_iam_role_policy" "was_reporting_s3_reports" {
  count = local.create_was_reporting_instance ? 1 : 0
  name  = "crossfeed-was-reporting-${var.stage}-s3-reports"
  role  = aws_iam_role.was_reporting[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(
      [
        {
          Sid    = "ProductionReportsPrefix"
          Effect = "Allow"
          Action = [
            "s3:GetObject",
            "s3:PutObject",
          ]
          Resource = "${data.aws_s3_bucket.was_reporting_reports[0].arn}/was_reports/*"
        },
        {
          Sid    = "CapacityReportsPrefix"
          Effect = "Allow"
          Action = [
            "s3:GetObject",
            "s3:PutObject",
          ]
          Resource = "${data.aws_s3_bucket.was_reporting_reports[0].arn}/capacity/*"
        }
      ],
      var.was_reporting_reports_kms_key_arn == null ? [] : [
        {
          Sid    = "ReportsKmsKey"
          Effect = "Allow"
          Action = [
            "kms:Decrypt",
            "kms:DescribeKey",
            "kms:GenerateDataKey",
          ]
          Resource = var.was_reporting_reports_kms_key_arn
        }
      ]
    )
  })
}

resource "aws_iam_role_policy" "was_reporting_ses_assume_role" {
  count = local.create_was_ses ? 1 : 0
  name  = "crossfeed-was-reporting-${var.stage}-ses-assume-role"
  role  = aws_iam_role.was_reporting[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "AssumeExactSesRole"
        Effect   = "Allow"
        Action   = "sts:AssumeRole"
        Resource = aws_iam_role.was_ses_sender[0].arn
      }
    ]
  })

  # Update the existing policy in place only after the new send path is ready.
  depends_on = [
    aws_iam_role_policy.was_ses_sender_send,
    aws_ses_event_destination.was_reporting_sns,
  ]

  # A disabled plan must not silently revoke a policy already in state.
  lifecycle {
    prevent_destroy = true
  }
}

# DMZ deployments adopt the same current subnet and security group values as
# P&E, through independent WAS variables so they can diverge later.
data "aws_security_group" "was_reporting" {
  count = local.create_was_reporting_instance ? 1 : 0
  id    = var.was_reporting_security_group_id
}

data "aws_subnet" "was_reporting" {
  count = local.create_was_reporting_instance ? 1 : 0
  id    = var.was_reporting_subnet_id
}

locals {
  # Install only enough software to retrieve and run the reviewed WAS host
  # manifest. The operator applies the full manifest from the approved commit.
  was_reporting_user_data = local.create_was_reporting_instance ? join("\n", [
    "#!/bin/bash",
    "set -euo pipefail",
    "",
    "install -d -m 0755 /opt/was-reporting",
    "cat > /opt/was-reporting/bootstrap.sh <<'WAS_BOOTSTRAP_EOF'",
    file("${path.module}/was-reporting-bootstrap.sh"),
    "WAS_BOOTSTRAP_EOF",
    "chmod 755 /opt/was-reporting/bootstrap.sh",
    "/opt/was-reporting/bootstrap.sh",
  ]) : null
}

resource "aws_instance" "was_reporting" {
  count                       = local.create_was_reporting_instance ? 1 : 0
  ami                         = var.was_reporting_ami_id
  instance_type               = var.was_reporting_instance_type
  associate_public_ip_address = false

  subnet_id              = data.aws_subnet.was_reporting[0].id
  vpc_security_group_ids = [data.aws_security_group.was_reporting[0].id]

  iam_instance_profile = aws_iam_instance_profile.was_reporting[0].id

  user_data                   = local.was_reporting_user_data
  user_data_replace_on_change = false

  root_block_device {
    volume_size = var.was_reporting_root_volume_size
    volume_type = var.was_reporting_root_volume_type
  }

  tags = {
    Project = var.project
    Stage   = var.stage
    Name    = "was_reporting"
    Owner   = "Crossfeed managed resource"
  }

  lifecycle {
    ignore_changes  = [ami]
    prevent_destroy = true
  }

  depends_on = [
    aws_iam_role.was_reporting,
    aws_iam_instance_profile.was_reporting,
    aws_iam_role_policy_attachment.was_reporting_ssm_core,
    aws_iam_role_policy.was_reporting_s3_reports,
    aws_iam_role_policy.was_reporting_ses_assume_role,
  ]
}

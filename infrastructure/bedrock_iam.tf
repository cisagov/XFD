/**
 * Bedrock IAM Policy and Group (CRASM-4797)
 *
 * DMZ-only configuration for Claude model inference access via AWS Bedrock.
 * Resources are conditionally created based on is_dmz variable.
 *
 * All members must be managed via Terraform (.tfvars bedrock_group_members variable).
 * Any users added outside Terraform will be removed on apply.
 */

# ============================================================================
# IAM Inference Policy — Least privilege for Bedrock Claude invocation
# ============================================================================

resource "aws_iam_policy" "bedrock_inference" {
  count       = var.is_dmz ? 1 : 0
  name        = "crossfeed-${var.stage}-bedrock-inference"
  description = "Allow Bedrock API access to invoke Anthropic Claude models from DMZ environment"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "BedrockInvokeClaudeModels"
        Effect = "Allow"
        Action = [
          "bedrock:InvokeModel",
          "bedrock:InvokeModelWithResponseStream"
        ]
        Resource = "arn:${var.aws_partition}:bedrock:${var.aws_region}::foundation-model/anthropic.claude-*"
      }
    ]
  })

  tags = {
    Project = "crossfeed"
    Service = "bedrock"
    DMZ     = "true"
  }
}

# ============================================================================
# IAM Group for Bedrock access
# ============================================================================

resource "aws_iam_group" "bedrock_solutions_developers" {
  count = var.is_dmz ? 1 : 0
  name  = "crossfeed-${var.stage}-bedrock-solutions-developers"

  tags = {
    Project = "crossfeed"
    Service = "bedrock"
    DMZ     = "true"
  }
}

# ============================================================================
# Attach inference policy to group
# ============================================================================

resource "aws_iam_group_policy_attachment" "bedrock_inference" {
  count              = var.is_dmz ? 1 : 0
  group              = aws_iam_group.bedrock_solutions_developers[0].name
  policy_arn         = aws_iam_policy.bedrock_inference[0].arn
  depends_on = [
    aws_iam_policy.bedrock_inference,
    aws_iam_group.bedrock_solutions_developers
  ]
}

# ============================================================================
# Group membership — AUTHORITATIVE
#
# WARNING: This resource removes any users not listed in bedrock_group_members.
# All group members must be managed via Terraform in .tfvars.
# Users added via console or CLI will be removed on next apply.
# ============================================================================

resource "aws_iam_group_membership" "bedrock_solutions_developers" {
  count            = var.is_dmz ? 1 : 0
  name             = "bedrock-group-membership"
  group            = aws_iam_group.bedrock_solutions_developers[0].name
  users            = var.bedrock_group_members
  depends_on = [
    aws_iam_group.bedrock_solutions_developers
  ]
}

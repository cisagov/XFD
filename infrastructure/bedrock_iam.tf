/**
 * Bedrock IAM Group Membership (CRASM-4797)
 *
 * DMZ-only configuration for Claude model inference access via AWS Bedrock.
 * References the existing BedrockUsers group and manages membership via Terraform.
 *
 * The BedrockUsers group and its IAM policies are pre-configured in AWS.
 * This resource only manages which users are members of that group.
 *
 * All members must be managed via Terraform (.tfvars bedrock_group_members variable).
 * Any users added outside Terraform will be removed on apply.
 */

# ============================================================================
# Reference existing BedrockUsers group
# ============================================================================

data "aws_iam_group" "bedrock_users" {
  group_name = "BedrockUsers"
}

# ============================================================================
# Manage BedrockUsers group membership — AUTHORITATIVE
#
# WARNING: This resource removes any users not listed in bedrock_group_members.
# All group members must be managed via Terraform in .tfvars.
# Users added via console or CLI will be removed on next apply.
# ============================================================================

resource "aws_iam_group_membership" "bedrock_users" {
  count = var.is_dmz ? 1 : 0
  name  = "bedrock-users-membership"
  group = data.aws_iam_group.bedrock_users.group_name
  users = var.bedrock_group_members
}

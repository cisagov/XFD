aws_region                           = "us-east-1"
aws_other_region                     = "us-east-1"
aws_partition                        = "aws"
is_dmz                               = true
project                              = "Crossfeed"
stage                                = "staging-cd"
frontend_domain                      = "staging-cd.crossfeed.cyber.dhs.gov"
frontend_lambda_function             = "crossfeed-security-headers-staging"
frontend_bucket                      = "staging.crossfeed.cyber.dhs.gov"
api_domain                           = "api.staging-cd.crossfeed.cyber.dhs.gov"
db_name                              = "crossfeed-stage-db"
db_port                              = 5432
db_table_name                        = "cfstagingdb"
db_instance_class                    = "db.t3.2xlarge"
django_env_bucket_name               = "cyhy-staging-cd-django-env"
log_metric_namespace                 = "LogMetrics"
log_metric_root_user                 = "crossfeed-staging-RootUserAccess"
log_metric_api_error_rate            = "crossfeed-staging-APIErrorRate"
log_metric_unauthorized_api_call     = "crossfeed-staging-UnauthorizedApiCall"
log_metric_login_without_mfa         = "crossfeed-staging-ConsoleSignInWithoutMFA"
log_metric_iam_policy                = "crossfeed-staging-IAMPolicyChange"
log_metric_cloudtrail                = "crossfeed-staging-CloudTrailConfigurationChanges"
log_metric_login_failure             = "crossfeed-staging-ConsoleLoginFailure"
log_metric_cmk_delete_disable        = "crossfeed-staging-DisablingOrScheduledDeletionOfCMK"
log_metric_s3_bucket_policy          = "crossfeed-staging-S3BucketPolicyChanges"
log_metric_aws_config                = "crossfeed-staging-AWSConfigConfigurationChange"
log_metric_security_group            = "crossfeed-staging-SecurityGroupChange"
log_metric_nacl                      = "crossfeed-staging-NACLChange"
log_metric_network_gateway           = "crossfeed-staging-NetworkGatewayChange"
log_metric_route_table               = "crossfeed-staging-RouteTableChange"
log_metric_vpc                       = "crossfeed-staging-VPCChange"
log_metric_ec2_shutdown              = "crossfeed-staging-EC2Shutdown"
log_metric_db_shutdown               = "crossfeed-staging-DBShutdown"
log_metric_db_deletion               = "crossfeed-staging-DBDeletion"
matomo_force_index_url               = "staging-cd.crossfeed.cyber.dhs.gov/matomo"
sns_topic_alarms                     = "crossfeed-staging-cis-alarms"
ssm_django_env_kms_arn               = "/crossfeed/staging/DJANGO_ENV_KMS_ARN"
ssm_lambda_subnet                    = "/crossfeed/staging/SUBNET_ID"
ssm_lambda_sg                        = "/crossfeed/staging/SG_ID"
ssm_worker_subnet                    = "/crossfeed/staging/WORKER_SUBNET_ID"
ssm_worker_sg                        = "/crossfeed/staging/WORKER_SG_ID"
ssm_worker_arn                       = "/crossfeed/staging/WORKER_CLUSTER_ARN"
ssm_db_name                          = "/crossfeed/staging/DATABASE_NAME"
ssm_db_host                          = "/crossfeed/staging/DATABASE_HOST"
ssm_db_username                      = "/crossfeed/staging/DATABASE_USER"
ssm_db_password                      = "/crossfeed/staging/DATABASE_PASSWORD"
ssm_pe_db_name                       = "/crossfeed/staging/PE_DB_NAME"
ssm_pe_db_username                   = "/crossfeed/staging/PE_DB_USERNAME"
ssm_pe_db_password                   = "/crossfeed/staging/PE_DB_PASSWORD"
ssm_matomo_db_password               = "/crossfeed/staging/MATOMO_DATABASE_PASSWORD"
ssm_worker_signature_public_key      = "/crossfeed/staging/WORKER_SIGNATURE_PUBLIC_KEY"
ssm_worker_signature_private_key     = "/crossfeed/staging/WORKER_SIGNATURE_PRIVATE_KEY"
ssm_censys_api_id                    = "/crossfeed/staging/CENSYS_API_ID"
ssm_censys_api_secret                = "/crossfeed/staging/CENSYS_API_SECRET"
ssm_shodan_api_key                   = "/crossfeed/staging/SHODAN_API_KEY"
ssm_shodan_ip_chunk_size             = "/crossfeed/staging/SHODAN_IP_CHUNK_SIZE"
ssm_shodan_query_days_back           = "/crossfeed/staging/SHODAN_QUERY_DAYS_BACK"
ssm_pe_shodan_api_keys               = "/crossfeed/staging/PE_SHODAN_API_KEYS"
ssm_sixgill_client_id                = "/crossfeed/staging/SIXGILL_CLIENT_ID"
ssm_sixgill_client_secret            = "/crossfeed/staging/SIXGILL_CLIENT_SECRET"
ssm_intelx_api_key                   = "/crossfeed/staging/INTELX_API_KEY"
ssm_xpanse_api_key                   = "/crossfeed/staging/XPANSE_API_KEY"
ssm_xpanse_auth_id                   = "/crossfeed/staging/XPANSE_AUTH_ID"
ssm_lg_api_key                       = "/crossfeed/staging/LG_API_KEY"
ssm_lg_workspace_name                = "/crossfeed/staging/LG_WORKSPACE_NAME"
ssm_pe_api_key                       = "/crossfeed/staging/PE_API_KEY"
ssm_pe_api_url                       = "/crossfeed/staging/PE_API_URL"
ssm_mailer_arn                       = "/crossfeed/staging/MAILER_ARN"
ssm_cf_api_key                       = "/crossfeed/staging/CF_API_KEY"
db_group_name                        = "crossfeed-staging-db-group"
worker_ecs_repository_name           = "crossfeed-staging-worker"
worker_ecs_cluster_name              = "crossfeed-staging-worker"
worker_ecs_task_definition_family    = "crossfeed-staging-worker"
worker_ecs_log_group_name            = "crossfeed-staging-worker"
worker_ecs_role_name                 = "crossfeed-staging-worker"
pe_worker_ecs_repository_name        = "pe-staging-worker"
pe_worker_ecs_cluster_name           = "pe-staging-worker"
pe_worker_ecs_task_definition_family = "pe-staging-worker"
pe_worker_ecs_log_group_name         = "pe-staging-worker"
pe_worker_ecs_role_name              = "pe-staging-worker"
logging_bucket_name                  = "cisa-crossfeed-staging-logging"
cloudtrail_name                      = "crossfeed-staging-all-events"
cloudtrail_bucket_name               = "cisa-crossfeed-staging-cloudtrail"
cloudtrail_role_name                 = "cisa-crossfeed-staging-cloudtrail"
cloudtrail_log_group_name            = "cisa-crossfeed-staging-cloudtrail"
cloudwatch_bucket_name               = "cisa-crossfeed-staging-cloudwatch"
cloudwatch_log_group_name            = "crossfeed-staging-cloudwatch-bucket"
export_bucket_name                   = "cisa-crossfeed-staging-exports"
reports_bucket_name                  = "cisa-crossfeed-staging-reports"
pe_db_backups_bucket_name            = "cisa-crossfeed-staging-pe-db-backups"
user_pool_name                       = "crossfeed-staging"
user_pool_domain                     = "crossfeed-staging"
ssm_user_pool_id                     = "/crossfeed/staging/USER_POOL_ID"
ssm_user_pool_client_id              = "/crossfeed/staging/USER_POOL_CLIENT_ID"
ses_support_email_sender             = "noreply@staging.crossfeed.cyber.dhs.gov"
ses_support_email_replyto            = "vulnerability@cisa.dhs.gov"
matomo_availability_zone             = "us-east-1b"
matomo_ecs_cluster_name              = "crossfeed-matomo-staging"
matomo_ecs_task_definition_family    = "crossfeed-matomo-staging"
matomo_ecs_log_group_name            = "crossfeed-matomo-staging"
matomo_db_name                       = "crossfeed-matomo-staging"
matomo_db_instance_class             = "db.t3.small"
matomo_ecs_role_name                 = "crossfeed-matomo-staging"
es_instance_type                     = "t3.small.elasticsearch"
es_instance_count                    = 1
es_instance_volume_size              = 100
create_db_accessor_instance          = true
create_pe_instance                   = true
db_accessor_instance_class           = "m5.4xlarge"
create_elk_instance                  = true
elk_instance_class                   = "t3.2xlarge"
es_instance_master_count             = 3
ssm_mdl_name                         = "/crossfeed/staging/MDL_NAME"
ssm_mdl_username                     = "/crossfeed/staging/MDL_USERNAME"
ssm_mdl_password                     = "/crossfeed/staging/MDL_PASSWORD"
ssm_redshift_host                    = "/crossfeed/staging/REDSHIFT_HOST"
ssm_redshift_database                = "/crossfeed/staging/REDSHIFT_DATABASE"
ssm_redshift_user                    = "/crossfeed/staging/REDSHIFT_USER"
ssm_redshift_password                = "/crossfeed/staging/REDSHIFT_PASSWORD"
create_elasticache_cluster           = true
create_email_sender_instance         = true
email_sender_instance_type           = "t3.small"
create_open_cti_instance             = false
open_cti_instance_type               = "m5.4xlarge"
create_was_reporting_instance        = true
was_reporting_reports_bucket_name    = "cisa-was-reports"

# Provision XFD messaging alongside the active external sender until the bounce project cutover.
was_ses = {
  enabled             = true
  account_id          = "957221700844"
  use_domain_identity = false
}

# Enable ME uploads and 14-day retention in this change. The existing bucket
# policy is preserved below, and no existing lifecycle rules were reported.
# Bucket ownership is unchanged; analyst roles can be added later.
techops_reports = {
  enabled     = true
  kms_key_arn = "arn:aws:kms:us-east-1:957221700844:key/b87523e3-0cf1-45c2-87a4-2ca800dadc67"
  producer_role_arns = [
    "arn:aws:iam::344440683180:role/cyhy_reporter_instance_profile_production",
    "arn:aws:iam::344440683180:role/bod_docker_instance_role_production",
  ]
  reader_role_arns                                = []
  existing_bucket_policy_json                     = <<-POLICY
    {
      "Version": "2012-10-17",
      "Statement": [
        {
          "Sid": "RequireSSLRequests",
          "Effect": "Deny",
          "Principal": "*",
          "Action": "s3:*",
          "Resource": [
            "arn:aws:s3:::cisa-was-reports",
            "arn:aws:s3:::cisa-was-reports/*"
          ],
          "Condition": {
            "Bool": {
              "aws:SecureTransport": "false"
            }
          }
        }
      ]
    }
  POLICY
  manage_retention                                = true
  existing_lifecycle_configuration_reviewed_empty = true
}

# Confirmed against stage-cd's real, running .env on 2026-08-17.
open_cti_host                = "localhost"
open_cti_admin_email         = "admin@opencti.io"
open_cti_smtp_hostname       = "localhost"
open_cti_censys_org_id       = "c32ad594-953c-40a6-b12d-f2617f1b7085"
open_cti_qualys_api_username = "dhscs3st"
# Confirmed 2026-08-17: XTM One isn't actually active on stage-cd (no
# XTM_ONE_* keys in its real .env). Left empty deliberately -- bootstrap.sh
# treats these two as optional (unlike the five above), so this is the
# expected value, not a placeholder waiting to be filled in. Set for real if
# XTM One is ever turned on here.
open_cti_xtm_one_host                        = ""
open_cti_xtm_one_admin_email                 = ""
ssm_whoisxml_thread_count                    = "/crossfeed/staging/WHOIS_XML_THREAD_COUNT"
ssm_whoisxml_api_key                         = "/crossfeed/staging/WHOIS_XML_API_KEY"
crossfeed_playwright                         = "crossfeed-playwright-staging-cd"
automated_test_reports_bucket_name           = "cisa-crossfeed-staging-cd-automated-test-reports"
playwright_worker_ecs_task_definition_family = "crossfeed-staging-cd-playwright-worker"
xpanse_org_sync_bucket_name                  = "crossfeed-xpanse-org-sync-staging-cd"
playwright_worker_repository_name            = "crossfeed-playwright-staging-worker"
backend_api_log_group_name                   = "cyhy-staging-cd-backend-api"
backend_api_requests_log_group_name          = "cyhy-staging-cd-backend-api-requests"
ssm_dnsmonitor_client_id                     = "/crossfeed/staging/DNSMONITOR_CLIENT_ID"
ssm_dnsmonitor_client_secret                 = "/crossfeed/staging/DNSMONITOR_CLIENT_SECRET"
ssm_flare_tenant_id                          = "/crossfeed/staging/FLARE_TENANT_ID"
ssm_flare_api_keys                           = "/crossfeed/staging/FLARE_API_KEYS"
ssm_shodan_org_exception                     = "/crossfeed/staging/SHODAN_ORG_EXCEPTION"
ssm_pe_s3_bucket                             = "/crossfeed/staging/PE_S3_BUCKET"

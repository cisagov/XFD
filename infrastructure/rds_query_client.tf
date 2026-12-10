###############################################################################
# ECR repository
###############################################################################

resource "aws_ecr_repository" "rds_query_client" {
  name                 = var.rds_query_client_ecs_repository_name
  image_tag_mutability = "MUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "KMS"
    kms_key         = aws_kms_key.key.arn
  }

  tags = {
    Project = var.project
    Stage   = var.stage
    Owner   = "Crossfeed managed resource"
    Purpose = "Manual RDS query client"
  }
}


###############################################################################
# CloudWatch Logs
###############################################################################

resource "aws_cloudwatch_log_group" "rds_query_client" {
  name              = var.rds_query_client_log_group_name
  retention_in_days = 3653
  kms_key_id        = aws_kms_key.key.arn

  tags = {
    Project = var.project
    Stage   = var.stage
    Owner   = "Crossfeed managed resource"
    Purpose = "Manual RDS query client"
  }
}

###############################################################################
# ECS cluster
###############################################################################

resource "aws_ecs_cluster" "rds_query_client" {
  name = var.rds_query_client_ecs_cluster_name

  setting {
    name  = "containerInsights"
    value = "enhanced"
  }

  configuration {
    execute_command_configuration {
      logging = "DEFAULT"
    }
  }

  tags = {
    Project = var.project
    Stage   = var.stage
    Owner   = "Crossfeed managed resource"
    Purpose = "Manual RDS query client"
  }
}

resource "aws_ecs_cluster_capacity_providers" "rds_query_client" {
  cluster_name       = aws_ecs_cluster.rds_query_client.name
  capacity_providers = ["FARGATE"]
}

###############################################################################
# IAM roles
###############################################################################

resource "aws_iam_role" "rds_query_client_execution" {
  name = var.rds_query_client_execution_role_name

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = "ecs-tasks.amazonaws.com"
        }
        Action = "sts:AssumeRole"
      }
    ]
  })

  tags = {
    Project = var.project
    Stage   = var.stage
    Owner   = "Crossfeed managed resource"
    Purpose = "Manual RDS query client execution role"
  }
}

resource "aws_iam_role_policy" "rds_query_client_execution" {
  name = "${var.rds_query_client_execution_role_name}-policy"
  role = aws_iam_role.rds_query_client_execution.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "PullQueryClientImageAndWriteLogs"
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:BatchGetImage",
          "ecr:GetAuthorizationToken",
          "ecr:GetDownloadUrlForLayer",
          "logs:CreateLogStream",
          "logs:PutLogEvents"
        ]
        Resource = "*"
      },
      {
        Sid    = "DecryptQueryClientEcrRepositoryKey"
        Effect = "Allow"
        Action = [
          "kms:Decrypt",
          "kms:DescribeKey"
        ]
        Resource = aws_kms_key.key.arn
      }
    ]
  })
}

resource "aws_iam_role" "rds_query_client_task" {
  name = var.rds_query_client_task_role_name

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = "ecs-tasks.amazonaws.com"
        }
        Action = "sts:AssumeRole"
      }
    ]
  })

  tags = {
    Project = var.project
    Stage   = var.stage
    Owner   = "Crossfeed managed resource"
    Purpose = "Manual RDS query client task role"
  }
}

# Required for ECS Exec to establish Session Manager message channels from
# the Fargate task. This does not provide broad Systems Manager access.
resource "aws_iam_role_policy" "rds_query_client_task_ecs_exec" {
  name = "${var.rds_query_client_task_role_name}-ecs-exec"
  role = aws_iam_role.rds_query_client_task.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "AllowEcsExecSessionChannels"
        Effect = "Allow"
        Action = [
          "ssmmessages:CreateControlChannel",
          "ssmmessages:CreateDataChannel",
          "ssmmessages:OpenControlChannel",
          "ssmmessages:OpenDataChannel"
        ]
        Resource = "*"
      },
      {
        Sid    = "WriteEcsExecTranscriptToQueryClientLogGroup"
        Effect = "Allow"
        Action = [
          "logs:CreateLogStream",
          "logs:PutLogEvents"
        ]
        Resource = "${aws_cloudwatch_log_group.rds_query_client.arn}:*"
      },
      {
        # This action cannot be limited to the specific log group.
        Sid      = "DescribeCloudWatchLogStreamsForEcsExec"
        Effect   = "Allow"
        Action   = ["logs:DescribeLogStreams"]
        Resource = "*"
      },
      {
        Sid    = "AllowEcsExecToUseQueryClientLogsKmsKey"
        Effect = "Allow"
        Action = [
          "kms:Decrypt",
          "kms:DescribeKey"
        ]
        Resource = aws_kms_key.key.arn
      }
    ]
  })
}

###############################################################################
# ECS task definition
###############################################################################

resource "aws_ecs_task_definition" "rds_query_client" {
  family                   = var.rds_query_client_task_definition_family
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.rds_query_client_cpu
  memory                   = var.rds_query_client_memory
  execution_role_arn       = aws_iam_role.rds_query_client_execution.arn
  task_role_arn            = aws_iam_role.rds_query_client_task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([
    {
      name      = "query-client"
      image     = "${aws_ecr_repository.rds_query_client.repository_url}:${var.rds_query_client_image_tag}"
      essential = true

      # Overrides the normal postgres-server container entry point.
      # The task remains available for ECS Exec until manually stopped.
      entryPoint = [
        "sh",
        "-c"
      ]

      command = [
        "echo Query client ready; while true; do sleep 3600; done"
      ]

      environment = [
        {
          name  = "PGPORT"
          value = tostring(var.db_port)
        },
        {
          name  = "PGSSLMODE"
          value = "require"
        }
      ]

      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.rds_query_client.name
          awslogs-region        = var.aws_region
          awslogs-stream-prefix = "ecs"
        }
      }
    }
  ])

  tags = {
    Project = var.project
    Stage   = var.stage
    Owner   = "Crossfeed managed resource"
    Purpose = "Manual RDS query client"
  }

  depends_on = [
    aws_cloudwatch_log_group.rds_query_client,
    aws_iam_role_policy.rds_query_client_execution,
    aws_iam_role_policy.rds_query_client_task_ecs_exec
  ]
}

###############################################################################
# Useful outputs
###############################################################################

output "rds_query_client_cluster_name" {
  description = "Cluster to select when manually launching the query-client task."
  value       = aws_ecs_cluster.rds_query_client.name
}

output "rds_query_client_task_definition_arn" {
  description = "Task definition ARN for the manual RDS query client."
  value       = aws_ecs_task_definition.rds_query_client.arn
}

output "rds_query_client_image_uri" {
  description = "Private ECR image URI configured for the query client."
  value       = "${aws_ecr_repository.rds_query_client.repository_url}:${var.rds_query_client_image_tag}"
}

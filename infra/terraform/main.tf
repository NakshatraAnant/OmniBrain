# IaC foundation (17.2.8, 17.4.1): one AWS account, India region (ap-south-1), managed Postgres with PITR, ECS Fargate
# for api/worker/web/sandbox/bridge-gateway, S3 object storage with per-tenant prefixes, Secrets Manager, CloudWatch logs.
# NOT APPLIED: requires an AWS account and owner approval (billable). `terraform validate` not run locally (no terraform).
terraform {
  required_version = ">= 1.6"
  required_providers { aws = { source = "hashicorp/aws", version = "~> 5.70" } }
}

provider "aws" { region = var.region }

variable "region" { default = "ap-south-1" }
variable "env" { default = "staging" }
variable "db_password" { sensitive = true }
variable "image_tag" { default = "latest" }

locals { name = "omnibrain-${var.env}" }

module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 5.13"
  name    = local.name
  cidr    = "10.40.0.0/16"
  azs     = ["${var.region}a", "${var.region}b"]
  private_subnets = ["10.40.1.0/24", "10.40.2.0/24"]
  public_subnets  = ["10.40.101.0/24", "10.40.102.0/24"]
  enable_nat_gateway = true
  single_nat_gateway = true
}

resource "aws_db_instance" "pg" {
  identifier              = local.name
  engine                  = "postgres"
  engine_version          = "16.4"
  instance_class          = "db.t4g.small"
  allocated_storage       = 50
  storage_encrypted       = true
  username                = "omnibrain_owner"
  password                = var.db_password
  backup_retention_period = 14     # PITR window; RPO ≤ 5 min with continuous WAL archiving
  deletion_protection     = true
  skip_final_snapshot     = false
  db_subnet_group_name    = aws_db_subnet_group.pg.name
  vpc_security_group_ids  = [aws_security_group.db.id]
}

resource "aws_db_subnet_group" "pg" {
  name       = local.name
  subnet_ids = module.vpc.private_subnets
}

resource "aws_security_group" "db" {
  name   = "${local.name}-db"
  vpc_id = module.vpc.vpc_id
  ingress {
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
  }
}

resource "aws_security_group" "app" {
  name   = "${local.name}-app"
  vpc_id = module.vpc.vpc_id
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]   # narrowed by egress allow-list proxy in production
  }
}

resource "aws_security_group" "sandbox" {
  name   = "${local.name}-sandbox"
  vpc_id = module.vpc.vpc_id
  # no egress rules: the sandbox has no network access
}

resource "aws_s3_bucket" "objects" { bucket = "${local.name}-objects" }

resource "aws_s3_bucket_server_side_encryption_configuration" "objects" {
  bucket = aws_s3_bucket.objects.id
  rule { apply_server_side_encryption_by_default { sse_algorithm = "AES256" } }
}

resource "aws_s3_bucket_public_access_block" "objects" {
  bucket                  = aws_s3_bucket.objects.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_secretsmanager_secret" "app" { name = "${local.name}/app" }

resource "aws_ecs_cluster" "main" { name = local.name }

resource "aws_cloudwatch_log_group" "app" {
  name              = "/omnibrain/${var.env}"
  retention_in_days = 365
}

output "db_endpoint" { value = aws_db_instance.pg.address }
output "bucket" { value = aws_s3_bucket.objects.bucket }

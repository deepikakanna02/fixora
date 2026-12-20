# One EC2 instance running the fixora API container, in the default VPC.
#
# Small on purpose: no load balancer, NAT gateway or RDS, which are the parts
# of an AWS bill that surprise people. See README.md for cost and teardown.
#
#   terraform init && terraform plan        # free: shows what would be created
#   terraform apply                         # creates billable resources

terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project   = "fixora"
      ManagedBy = "terraform"
    }
  }
}

data "aws_vpc" "default" {
  default = true
}

data "aws_caller_identity" "current" {}

# Latest Amazon Linux 2023, looked up at plan time instead of a hard-coded AMI id.
data "aws_ssm_parameter" "al2023" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

locals {
  ssm_arn_prefix = "arn:aws:ssm:${var.region}:${data.aws_caller_identity.current.account_id}:parameter"
  secret_params  = compact([var.anthropic_key_parameter, var.registry_token_parameter])
}

# --- network: HTTP in from the allowed ranges, nothing else. No SSH: shell
# access goes through SSM Session Manager, so there is no port 22 or key pair.
resource "aws_security_group" "api" {
  name_prefix = "fixora-api-"
  description = "fixora API: HTTP in, all out"
  vpc_id      = data.aws_vpc.default.id

  ingress {
    description = "HTTP"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = var.allowed_cidrs
  }

  egress {
    description = "Anthropic API, container registry, OS updates"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  lifecycle {
    create_before_destroy = true
  }
}

# --- identity: read the two secrets from Parameter Store and allow Session
# Manager. The secrets themselves are created outside Terraform (README), so
# they never appear in Terraform state.
data "aws_iam_policy_document" "assume_ec2" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "api" {
  name_prefix        = "fixora-api-"
  assume_role_policy = data.aws_iam_policy_document.assume_ec2.json
}

resource "aws_iam_role_policy_attachment" "ssm_core" {
  role       = aws_iam_role.api.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

data "aws_iam_policy_document" "read_secrets" {
  statement {
    actions   = ["ssm:GetParameter"]
    resources = [for p in local.secret_params : "${local.ssm_arn_prefix}${p}"]
  }
}

resource "aws_iam_role_policy" "read_secrets" {
  name   = "read-fixora-secrets"
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.read_secrets.json
}

resource "aws_iam_instance_profile" "api" {
  name_prefix = "fixora-api-"
  role        = aws_iam_role.api.name
}

# --- the instance
resource "aws_instance" "api" {
  ami                    = data.aws_ssm_parameter.al2023.value
  instance_type          = var.instance_type
  iam_instance_profile   = aws_iam_instance_profile.api.name
  vpc_security_group_ids = [aws_security_group.api.id]

  user_data = templatefile("${path.module}/user_data.sh.tftpl", {
    region                   = var.region
    image                    = var.container_image
    anthropic_key_parameter  = var.anthropic_key_parameter
    registry_token_parameter = var.registry_token_parameter
    registry_user            = var.registry_user
    cors_origins             = var.cors_origins
  })
  user_data_replace_on_change = true

  # IMDSv2 only, one hop: a container (or an SSRF bug) cannot read the
  # instance's credentials from the metadata service with a plain GET.
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
    http_endpoint               = "enabled"
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = var.root_volume_gb
    encrypted   = true
  }

  tags = {
    Name = "fixora-api"
  }
}

/*
  opus-aws-cloud-hybrid-migration-poc — Terraform
  AWS Infrastructure for Hybrid Cloud Migration

  Provisions:
  - VPC with public/private subnets across 2 AZs
  - Windows Server 2025 EC2 instance
  - EBS volumes (OS gp3 + Data gp3)
  - IAM role with SSM + CloudWatch + S3 migration bucket
  - Security Groups (RDP, WinRM, LDAP, Kerberos)
  - S3 bucket for migration artefacts
  - Elastic IP for stable connectivity
*/

terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.5"
    }
  }

  # Uncomment for remote state in production
  # backend "s3" {
  #   bucket = "opus-migration-tfstate"
  #   key    = "hybrid-migration/terraform.tfstate"
  #   region = "eu-west-2"
  # }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project     = "opus-aws-cloud-hybrid-migration"
      Environment = var.environment
      ManagedBy   = "Terraform"
      Owner       = "saikiran-variganti"
      CostCentre  = "cloud-migration"
    }
  }
}

# ─── Data Sources ─────────────────────────────────────────────────────────────

data "aws_availability_zones" "available" {
  state = "available"
}

data "aws_ami" "windows_server_2025" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["Windows_Server-2025-English-Full-Base-*"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }

  filter {
    name   = "architecture"
    values = ["x86_64"]
  }
}

data "aws_caller_identity" "current" {}

# ─── Networking ───────────────────────────────────────────────────────────────

resource "aws_vpc" "hybrid_migration" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = "${var.project_name}-vpc" }
}

resource "aws_internet_gateway" "igw" {
  vpc_id = aws_vpc.hybrid_migration.id
  tags   = { Name = "${var.project_name}-igw" }
}

resource "aws_subnet" "public" {
  count             = 2
  vpc_id            = aws_vpc.hybrid_migration.id
  cidr_block        = cidrsubnet(var.vpc_cidr, 8, count.index)
  availability_zone = data.aws_availability_zones.available.names[count.index]
  map_public_ip_on_launch = true

  tags = { Name = "${var.project_name}-public-${count.index + 1}" }
}

resource "aws_subnet" "private" {
  count             = 2
  vpc_id            = aws_vpc.hybrid_migration.id
  cidr_block        = cidrsubnet(var.vpc_cidr, 8, count.index + 10)
  availability_zone = data.aws_availability_zones.available.names[count.index]

  tags = { Name = "${var.project_name}-private-${count.index + 1}" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.hybrid_migration.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.igw.id
  }

  tags = { Name = "${var.project_name}-public-rt" }
}

resource "aws_route_table_association" "public" {
  count          = 2
  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public.id
}

# ─── Security Groups ──────────────────────────────────────────────────────────

resource "aws_security_group" "windows_migration" {
  name        = "${var.project_name}-sg"
  description = "Security group for Windows Server hybrid migration"
  vpc_id      = aws_vpc.hybrid_migration.id

  ingress {
    description = "RDP from on-premises"
    from_port   = 3389
    to_port     = 3389
    protocol    = "tcp"
    cidr_blocks = var.on_prem_cidrs
  }

  ingress {
    description = "WinRM HTTP"
    from_port   = 5985
    to_port     = 5985
    protocol    = "tcp"
    cidr_blocks = var.on_prem_cidrs
  }

  ingress {
    description = "WinRM HTTPS"
    from_port   = 5986
    to_port     = 5986
    protocol    = "tcp"
    cidr_blocks = var.on_prem_cidrs
  }

  ingress {
    description = "LDAP (AD)"
    from_port   = 389
    to_port     = 389
    protocol    = "tcp"
    cidr_blocks = [var.vpc_cidr]
  }

  ingress {
    description = "LDAPS (AD Secure)"
    from_port   = 636
    to_port     = 636
    protocol    = "tcp"
    cidr_blocks = [var.vpc_cidr]
  }

  ingress {
    description = "Kerberos"
    from_port   = 88
    to_port     = 88
    protocol    = "tcp"
    cidr_blocks = [var.vpc_cidr]
  }

  ingress {
    description = "DNS TCP"
    from_port   = 53
    to_port     = 53
    protocol    = "tcp"
    cidr_blocks = [var.vpc_cidr]
  }

  ingress {
    description = "DNS UDP"
    from_port   = 53
    to_port     = 53
    protocol    = "udp"
    cidr_blocks = [var.vpc_cidr]
  }

  ingress {
    description = "SMB (file shares)"
    from_port   = 445
    to_port     = 445
    protocol    = "tcp"
    cidr_blocks = [var.vpc_cidr]
  }

  egress {
    description = "All outbound"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "${var.project_name}-sg" }
}

# ─── IAM ─────────────────────────────────────────────────────────────────────

resource "aws_iam_role" "ec2_migration" {
  name = "${var.project_name}-ec2-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "ec2.amazonaws.com" }
    }]
  })

  tags = { Name = "${var.project_name}-ec2-role" }
}

resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.ec2_migration.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy_attachment" "cloudwatch" {
  role       = aws_iam_role.ec2_migration.name
  policy_arn = "arn:aws:iam::aws:policy/CloudWatchAgentServerPolicy"
}

resource "aws_iam_role_policy" "s3_migration" {
  name = "${var.project_name}-s3-policy"
  role = aws_iam_role.ec2_migration.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "s3:GetObject",
        "s3:PutObject",
        "s3:ListBucket",
        "s3:DeleteObject"
      ]
      Resource = [
        aws_s3_bucket.migration_artefacts.arn,
        "${aws_s3_bucket.migration_artefacts.arn}/*"
      ]
    }]
  })
}

resource "aws_iam_instance_profile" "ec2_migration" {
  name = "${var.project_name}-instance-profile"
  role = aws_iam_role.ec2_migration.name
}

# ─── S3 — Migration Artefacts ─────────────────────────────────────────────────

resource "random_id" "bucket_suffix" {
  byte_length = 4
}

resource "aws_s3_bucket" "migration_artefacts" {
  bucket        = "${var.project_name}-artefacts-${random_id.bucket_suffix.hex}"
  force_destroy = true

  tags = { Name = "${var.project_name}-artefacts" }
}

resource "aws_s3_bucket_versioning" "migration_artefacts" {
  bucket = aws_s3_bucket.migration_artefacts.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "migration_artefacts" {
  bucket = aws_s3_bucket.migration_artefacts.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "aws:kms"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "migration_artefacts" {
  bucket                  = aws_s3_bucket.migration_artefacts.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# ─── Key Pair ─────────────────────────────────────────────────────────────────

resource "aws_key_pair" "migration" {
  key_name   = "${var.project_name}-key"
  public_key = var.ssh_public_key
  tags       = { Name = "${var.project_name}-key" }
}

# ─── EC2 — Windows Server 2025 ────────────────────────────────────────────────

resource "aws_instance" "windows_migration" {
  ami                    = data.aws_ami.windows_server_2025.id
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.public[0].id
  key_name               = aws_key_pair.migration.key_name
  vpc_security_group_ids = [aws_security_group.windows_migration.id]
  iam_instance_profile   = aws_iam_instance_profile.ec2_migration.name
  monitoring             = true

  root_block_device {
    volume_type           = "gp3"
    volume_size           = var.os_disk_gb
    encrypted             = true
    delete_on_termination = true
    iops                  = 3000
    throughput            = 125

    tags = { Name = "${var.project_name}-os-disk" }
  }

  user_data = base64encode(<<-POWERSHELL
    <powershell>
    # Bootstrap Windows Server for hybrid migration
    Set-TimeZone -Id "GMT Standard Time"

    # Enable WinRM for SSM and remote management
    Enable-PSRemoting -Force
    Set-Item WSMan:\localhost\Client\TrustedHosts -Value "*" -Force

    # Enable RDP
    Set-ItemProperty -Path 'HKLM:\System\CurrentControlSet\Control\Terminal Server' `
      -Name "fDenyTSConnections" -Value 0
    Enable-NetFirewallRule -DisplayGroup "Remote Desktop"
    Enable-NetFirewallRule -DisplayGroup "Windows Remote Management"

    # Install RSAT tools for AD management
    Add-WindowsFeature -Name "RSAT-AD-PowerShell","RSAT-AD-AdminCenter","RSAT-DNS-Server" `
      -IncludeManagementTools

    # Configure Windows Firewall for hybrid connectivity
    New-NetFirewallRule -DisplayName "Allow LDAP" -Direction Inbound -Protocol TCP `
      -LocalPort 389 -Action Allow -Profile Any
    New-NetFirewallRule -DisplayName "Allow Kerberos" -Direction Inbound -Protocol TCP `
      -LocalPort 88 -Action Allow -Profile Any

    # Signal migration bootstrap complete
    Write-EventLog -LogName Application -Source "MigrationBootstrap" `
      -EventId 1001 -EntryType Information `
      -Message "Hybrid migration bootstrap complete. Instance ready for domain join."
    </powershell>
  POWERSHELL
  )

  tags = {
    Name            = "${var.project_name}-windows-2025"
    MigrationPhase  = "post-provision"
  }

  lifecycle {
    ignore_changes = [ami, user_data]
  }
}

# ─── EBS Data Volume ──────────────────────────────────────────────────────────

resource "aws_ebs_volume" "data" {
  availability_zone = aws_instance.windows_migration.availability_zone
  size              = var.data_disk_gb
  type              = "gp3"
  encrypted         = true
  iops              = 3000
  throughput        = 125

  tags = { Name = "${var.project_name}-data-disk" }
}

resource "aws_volume_attachment" "data" {
  device_name  = "/dev/xvdf"
  volume_id    = aws_ebs_volume.data.id
  instance_id  = aws_instance.windows_migration.id
  force_detach = true
}

# ─── Elastic IP ───────────────────────────────────────────────────────────────

resource "aws_eip" "windows_migration" {
  instance = aws_instance.windows_migration.id
  domain   = "vpc"

  tags = { Name = "${var.project_name}-eip" }

  depends_on = [aws_internet_gateway.igw]
}

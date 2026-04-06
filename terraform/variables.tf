variable "region" {
  description = "AWS region for deployment"
  type        = string
  default     = "eu-west-2"
}

variable "environment" {
  description = "Deployment environment"
  type        = string
  default     = "hybrid-migration"

  validation {
    condition     = contains(["dev", "staging", "production", "hybrid-migration"], var.environment)
    error_message = "Must be dev, staging, production, or hybrid-migration."
  }
}

variable "project_name" {
  description = "Project name prefix"
  type        = string
  default     = "opus-hybrid-migration"
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.20.0.0/16"
}

variable "on_prem_cidrs" {
  description = "On-premises network CIDRs allowed RDP/WinRM access"
  type        = list(string)
  default     = ["10.0.0.0/8", "192.168.0.0/16"]
}

variable "instance_type" {
  description = "EC2 instance type"
  type        = string
  default     = "t3.medium"

  validation {
    condition     = can(regex("^(t3|m6i|c6i|r6i)\\.(medium|large|xlarge|2xlarge)$", var.instance_type))
    error_message = "Must be a t3, m6i, c6i, or r6i instance type."
  }
}

variable "os_disk_gb" {
  description = "OS disk size in GB"
  type        = number
  default     = 60

  validation {
    condition     = var.os_disk_gb >= 30 && var.os_disk_gb <= 500
    error_message = "OS disk must be 30-500 GB."
  }
}

variable "data_disk_gb" {
  description = "Data EBS volume size in GB"
  type        = number
  default     = 100

  validation {
    condition     = var.data_disk_gb >= 10 && var.data_disk_gb <= 16000
    error_message = "Data disk must be 10-16000 GB."
  }
}

variable "ssh_public_key" {
  description = "SSH public key for EC2 key pair"
  type        = string
  default     = "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQC0placeholder"
}

variable "tags" {
  description = "Additional resource tags"
  type        = map(string)
  default     = {}
}

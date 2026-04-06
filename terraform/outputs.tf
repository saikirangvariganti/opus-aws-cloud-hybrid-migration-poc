output "windows_server_public_ip" {
  description = "Public IP (Elastic IP) of the Windows Server"
  value       = aws_eip.windows_migration.public_ip
}

output "windows_server_private_ip" {
  description = "Private IP of the Windows Server"
  value       = aws_instance.windows_migration.private_ip
}

output "windows_server_instance_id" {
  description = "EC2 Instance ID"
  value       = aws_instance.windows_migration.id
}

output "windows_server_ami_id" {
  description = "AMI used for the Windows Server"
  value       = data.aws_ami.windows_server_2025.id
}

output "vpc_id" {
  description = "VPC ID"
  value       = aws_vpc.hybrid_migration.id
}

output "public_subnet_ids" {
  description = "Public subnet IDs"
  value       = aws_subnet.public[*].id
}

output "private_subnet_ids" {
  description = "Private subnet IDs"
  value       = aws_subnet.private[*].id
}

output "security_group_id" {
  description = "Windows migration security group ID"
  value       = aws_security_group.windows_migration.id
}

output "iam_role_arn" {
  description = "IAM Role ARN for EC2"
  value       = aws_iam_role.ec2_migration.arn
}

output "migration_s3_bucket" {
  description = "S3 bucket name for migration artefacts"
  value       = aws_s3_bucket.migration_artefacts.bucket
}

output "data_volume_id" {
  description = "EBS data volume ID"
  value       = aws_ebs_volume.data.id
}

output "rdp_connection" {
  description = "RDP connection string"
  value       = "mstsc /v:${aws_eip.windows_migration.public_ip}"
}

output "ssm_session" {
  description = "AWS CLI SSM session command"
  value       = "aws ssm start-session --target ${aws_instance.windows_migration.id} --region ${var.region}"
}

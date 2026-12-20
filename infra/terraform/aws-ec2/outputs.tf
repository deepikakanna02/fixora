output "api_url" {
  description = "Base URL of the API (give it a minute or two after apply to pull and start)."
  value       = "http://${aws_instance.api.public_dns}"
}

output "health_url" {
  value = "http://${aws_instance.api.public_dns}/health"
}

output "instance_id" {
  description = "For a shell: aws ssm start-session --target <id>"
  value       = aws_instance.api.id
}

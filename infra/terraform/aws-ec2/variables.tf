variable "region" {
  description = "AWS region to deploy into."
  type        = string
  default     = "us-east-1"
}

variable "instance_type" {
  description = "EC2 size. t3.micro is Free Tier eligible on eligible accounts; the API with ChromaDB off fits in 1 GB."
  type        = string
  default     = "t3.micro"
}

variable "root_volume_gb" {
  description = "Root disk size (gp3). The image is about 1 GB; logs and SQLite stay small."
  type        = number
  default     = 20
}

variable "container_image" {
  description = "API image to run. CI pushes ghcr.io/<owner>/fixora/api:latest on every merge to main."
  type        = string
  default     = "ghcr.io/deepikakanna02/fixora/api:latest"
}

variable "anthropic_key_parameter" {
  description = "Name of the SecureString parameter holding ANTHROPIC_API_KEY (created outside Terraform, see README)."
  type        = string
  default     = "/fixora/anthropic_api_key"
}

variable "registry_user" {
  description = "Registry user for a private image (your GitHub username for ghcr.io). Empty for a public image."
  type        = string
  default     = ""
}

variable "registry_token_parameter" {
  description = "SecureString parameter with a registry token (a GitHub PAT with read:packages). Empty for a public image."
  type        = string
  default     = ""
}

variable "cors_origins" {
  description = "Comma-separated origins allowed to call the API, e.g. the dashboard's URL."
  type        = string
  default     = "*"
}

variable "allowed_cidrs" {
  description = "Who may reach port 80. Narrow it to your own IP (x.x.x.x/32) for a private test."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

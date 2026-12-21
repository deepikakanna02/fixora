variable "location" {
  description = "Azure region. Some subscriptions (student ones included) only allow certain regions; pick one yours lists."
  type        = string
  default     = "eastus"
}

variable "container_image" {
  description = "API image to run; it must be publicly pullable (README). Use a :<commit sha> tag to roll out a specific build."
  type        = string
  default     = "ghcr.io/deepikakanna02/fixora/api:latest"
}

variable "cors_origins" {
  description = "Comma-separated origins allowed to call the API from a browser: the dashboard's URL."
  type        = string
  default     = "https://fixora-topaz-five.vercel.app"
}

variable "key_vault" {
  description = "Existing Key Vault (RBAC mode) holding ANTHROPIC_API_KEY. Null deploys without a key: everything works except new analyses."
  type = object({
    name                = string
    resource_group_name = string
    secret_name         = optional(string, "anthropic-api-key")
  })
  default = null
}

variable "min_replicas" {
  description = "0 sleeps when idle (free grant covers a demo). 1 stays awake, which costs money every month."
  type        = number
  default     = 0

  validation {
    condition     = contains([0, 1], var.min_replicas)
    error_message = "min_replicas must be 0 or 1: the app keeps its state in one process."
  }
}

variable "allowed_cidrs" {
  description = "Who may reach the API, e.g. [\"203.0.113.7/32\"] for a private test. Empty means everyone."
  type        = list(string)
  default     = []
}

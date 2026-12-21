# The fixora API on Azure Container Apps (Consumption plan).
#
# The app sleeps when nobody uses it and never runs more than one copy, so
# demo traffic stays inside the monthly free grant and a busy month has a
# ceiling. See README.md for cost and teardown.
#
#   terraform init && terraform plan        # free: shows what would be created
#   terraform apply                         # creates resources in your subscription

terraform {
  required_version = ">= 1.7"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.0"
    }
  }
}

# The subscription comes from ARM_SUBSCRIPTION_ID or `az account set`.
provider "azurerm" {
  features {}

  # Since 5.0 nothing is registered by default; a new subscription needs these.
  resource_providers_to_register = ["Microsoft.App", "Microsoft.OperationalInsights"]
}

locals {
  tags = {
    Project   = "fixora"
    ManagedBy = "terraform"
  }

  # Same shape as the Render deployment: one container, no broker, no vector
  # store. The ingress appends the caller's address to X-Forwarded-For, so the
  # rightmost entry (one hop) is the one the rate limiter may trust.
  settings = {
    SQLITE_FALLBACK               = "true"
    CELERY_ENABLED                = "false"
    CHROMA_ENABLED                = "false"
    LOG_FORMAT                    = "json"
    TRUST_PROXY_HEADERS           = "true"
    TRUSTED_PROXY_HOPS            = "1"
    RATE_LIMIT_ANALYZE_PER_MINUTE = "5"
    CORS_ORIGINS                  = var.cors_origins
  }

  secret_name = "anthropic-api-key"
}

resource "azurerm_resource_group" "fixora" {
  name     = "fixora-rg"
  location = var.location
  tags     = local.tags
}

# No Log Analytics workspace: it bills per GB. Logs can still be streamed live
# with `az containerapp logs show --follow`.
resource "azurerm_container_app_environment" "fixora" {
  name                = "fixora-env"
  resource_group_name = azurerm_resource_group.fixora.name
  location            = azurerm_resource_group.fixora.location
  tags                = local.tags
}

# --- identity: only when a Key Vault is given. The app reads the API key from
# the vault as this identity. The vault and the key are created outside
# Terraform (README), so the key never appears in Terraform state.
data "azurerm_key_vault" "secrets" {
  count = var.key_vault == null ? 0 : 1

  name                = var.key_vault.name
  resource_group_name = var.key_vault.resource_group_name
}

resource "azurerm_user_assigned_identity" "api" {
  count = var.key_vault == null ? 0 : 1

  name                = "fixora-api-id"
  resource_group_name = azurerm_resource_group.fixora.name
  location            = azurerm_resource_group.fixora.location
  tags                = local.tags
}

resource "azurerm_role_assignment" "read_secrets" {
  count = var.key_vault == null ? 0 : 1

  scope                = data.azurerm_key_vault.secrets[0].id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.api[0].principal_id
}

# --- the app
resource "azurerm_container_app" "api" {
  name                         = "fixora-api"
  resource_group_name          = azurerm_resource_group.fixora.name
  container_app_environment_id = azurerm_container_app_environment.fixora.id
  revision_mode                = "Single"
  tags                         = local.tags

  # The identity must be able to read the vault before the app first starts.
  depends_on = [azurerm_role_assignment.read_secrets]

  dynamic "identity" {
    for_each = azurerm_user_assigned_identity.api[*].id
    content {
      type         = "UserAssigned"
      identity_ids = [identity.value]
    }
  }

  dynamic "secret" {
    for_each = data.azurerm_key_vault.secrets[*].vault_uri
    content {
      name                = local.secret_name
      identity            = azurerm_user_assigned_identity.api[0].id
      key_vault_secret_id = "${secret.value}secrets/${var.key_vault.secret_name}"
    }
  }

  # HTTPS with a managed certificate; plain HTTP is redirected.
  ingress {
    external_enabled           = true
    target_port                = 8000
    transport                  = "auto"
    allow_insecure_connections = false

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }

    dynamic "ip_security_restriction" {
      for_each = var.allowed_cidrs
      content {
        name             = "allow-${ip_security_restriction.key}"
        action           = "Allow"
        ip_address_range = ip_security_restriction.value
      }
    }
  }

  template {
    # At most one replica: SQLite, the rate limiter and the "analyse once" lock
    # all live in the process. It is also what caps the bill.
    min_replicas = var.min_replicas
    max_replicas = 1

    # Idle time before the last replica stops. An analysis runs in the
    # background after its request returns and may take 150 s
    # (LLM_DEADLINE_SECONDS), so do not go below that.
    cooldown_period_in_seconds = 300

    container {
      name   = "api"
      image  = var.container_image
      cpu    = 0.5
      memory = "1Gi"

      dynamic "env" {
        for_each = local.settings
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = var.key_vault == null ? [] : ["ANTHROPIC_API_KEY"]
        content {
          name        = env.value
          secret_name = local.secret_name
        }
      }

      # Up to 150 s to start before the liveness probe takes over.
      startup_probe {
        transport               = "HTTP"
        port                    = 8000
        path                    = "/health/live"
        interval_seconds        = 5
        timeout                 = 3
        failure_count_threshold = 30
      }

      liveness_probe {
        transport               = "HTTP"
        port                    = 8000
        path                    = "/health/live"
        interval_seconds        = 30
        timeout                 = 3
        failure_count_threshold = 3
      }

      # /health is 503 when the database is down. One success is enough: the
      # default of three would add 20 s to every wake-up.
      readiness_probe {
        transport               = "HTTP"
        port                    = 8000
        path                    = "/health"
        interval_seconds        = 10
        timeout                 = 5
        success_count_threshold = 1
        failure_count_threshold = 3
      }
    }
  }
}

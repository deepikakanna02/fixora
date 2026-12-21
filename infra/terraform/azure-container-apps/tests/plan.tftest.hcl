# Plans against a mocked provider: no Azure account, credentials or cost.
#   terraform init -backend=false && terraform test

mock_provider "azurerm" {}

run "sleeps_when_idle_and_needs_no_key" {
  command = plan

  assert {
    condition     = azurerm_container_app.api.template[0].min_replicas == 0
    error_message = "The default must scale to zero, or it costs money while idle."
  }

  assert {
    condition     = azurerm_container_app.api.template[0].max_replicas == 1
    error_message = "More than one replica breaks SQLite and the rate limits, and lifts the cost ceiling."
  }

  assert {
    condition     = azurerm_container_app.api.template[0].cooldown_period_in_seconds >= 150
    error_message = "The app could stop in the middle of an analysis (150 s deadline)."
  }

  assert {
    condition     = azurerm_container_app.api.ingress[0].allow_insecure_connections == false
    error_message = "Plain HTTP must not be served."
  }

  assert {
    condition     = !contains(azurerm_container_app.api.template[0].container[0].env[*].name, "ANTHROPIC_API_KEY")
    error_message = "Without a Key Vault there is no secret for ANTHROPIC_API_KEY to point at."
  }

  assert {
    condition     = length(azurerm_user_assigned_identity.api) == 0 && length(azurerm_role_assignment.read_secrets) == 0
    error_message = "Without a Key Vault no identity or role should be created."
  }

  assert {
    condition     = length(azurerm_container_app.api.ingress[0].ip_security_restriction) == 0
    error_message = "The API is open to everyone by default."
  }
}

run "reads_the_key_from_key_vault" {
  command = plan

  variables {
    key_vault = {
      name                = "fixora-kv"
      resource_group_name = "fixora-secrets"
    }
  }

  override_data {
    target = data.azurerm_key_vault.secrets[0]
    values = {
      id        = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/fixora-secrets/providers/Microsoft.KeyVault/vaults/fixora-kv"
      vault_uri = "https://fixora-kv.vault.azure.net/"
    }
  }

  assert {
    condition = one([
      for e in azurerm_container_app.api.template[0].container[0].env : e.secret_name if e.name == "ANTHROPIC_API_KEY"
    ]) == "anthropic-api-key"
    error_message = "ANTHROPIC_API_KEY must come from the secret, not from a plain value."
  }

  assert {
    condition     = azurerm_role_assignment.read_secrets[0].role_definition_name == "Key Vault Secrets User"
    error_message = "The app only needs to read secrets."
  }

  assert {
    condition     = endswith(azurerm_role_assignment.read_secrets[0].scope, "/vaults/fixora-kv")
    error_message = "The role must be limited to the one vault."
  }
}

run "can_be_limited_to_some_addresses" {
  command = plan

  variables {
    allowed_cidrs = ["203.0.113.7/32"]
  }

  assert {
    condition     = azurerm_container_app.api.ingress[0].ip_security_restriction[0].ip_address_range == "203.0.113.7/32"
    error_message = "allowed_cidrs must become ingress rules."
  }
}

run "refuses_a_second_replica" {
  command = plan

  variables {
    min_replicas = 2
  }

  expect_failures = [var.min_replicas]
}

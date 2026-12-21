output "api_url" {
  description = "Base URL of the API; use it as VITE_API_URL for the dashboard."
  value       = "https://${azurerm_container_app.api.ingress[0].fqdn}"
}

output "health_url" {
  description = "Readiness check. The first request after a sleep waits for the container to start."
  value       = "https://${azurerm_container_app.api.ingress[0].fqdn}/health"
}

output "resource_group" {
  description = "Everything this creates lives here."
  value       = azurerm_resource_group.fixora.name
}

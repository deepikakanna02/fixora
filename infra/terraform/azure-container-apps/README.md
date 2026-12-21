# Azure: Container Apps (Terraform)

This runs the API container on Azure Container Apps, Consumption plan, in its own resource group:

- HTTPS with a managed certificate; plain HTTP is redirected
- sleeps when idle, and never runs more than one copy
- the Anthropic key is optional; when used, it is read from Key Vault by a managed identity

```
        HTTPS                       0 or 1 replica (0.5 vCPU, 1 GiB)
you ──────────────▶  ingress  ──▶  fixora-api container ──▶ api.anthropic.com
                                     SQLite inside the container
                                          │
                                          └─ managed identity: read secrets from one Key Vault
```

**Status:** CI checks this configuration with `terraform fmt`, `validate` and `test` (plans against a mocked provider). It has **not been applied** to a real subscription.

## Cost

List prices for `eastus`, December 2026:

| Resource | Price | Free every month |
|---|---|---|
| Container Apps, awake | about $0.054/hour at this size | 180,000 vCPU-seconds and 360,000 GiB-seconds, which is **100 hours awake** at this size |
| Container Apps, asleep | $0 | |
| Requests | $0.40 per million | first 2 million |
| Key Vault (optional) | $0.03 per 10,000 operations | |

- **A demo costs about $0.** Each visit keeps the app awake for at least 5 minutes, so the free 100 hours cover roughly 1,200 separate visits a month.
- **The ceiling is about $34/month**, if the app were busy every second of the month. It can't go higher on compute because it never runs a second copy.
- **`min_replicas = 1`** removes the cold start and costs about $10/month when mostly idle.
- An uptime monitor, or a dashboard tab left open on the live API, can keep the app awake and use up the free hours.

Set a budget alert in the portal (Cost Management > Budgets) before the first apply.

## Deploy

You need [Terraform](https://developer.hashicorp.com/terraform/install) 1.7 or newer and the [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli). The commands work in both PowerShell and bash.

**1. Make the image public (once).** Azure pulls `ghcr.io/deepikakanna02/fixora/api` without logging in, and a GitHub package stays private even when its repository is public. On GitHub, open Packages > `fixora/api` > Package settings > Change visibility. This can't be undone. The image holds the same code as the public repository and no secrets.

**2. Sign in and choose the subscription.**

```bash
az login
az account set --subscription "<subscription name or id>"
```

**3. Plan (free), then apply (creates resources).**

```bash
cd infra/terraform/azure-container-apps
terraform init
terraform plan
terraform apply
```

**4. Check it.** The first request waits for the container to start.

```bash
curl "$(terraform output -raw health_url)"
az containerapp logs show --name fixora-api --resource-group fixora-rg --follow
```

In the logs, `client` on each request should be your own public IP. If it isn't, the rate limiter is counting the wrong address, and `TRUSTED_PROXY_HOPS` in `main.tf` needs changing.

**5. Remove everything.**

```bash
terraform destroy
```

If Azure refuses the region, your subscription only allows some of them (common with student subscriptions). Set `location` to one it lists.

## Add the Anthropic key (optional)

Without a key everything works except new analyses, which fail with a clear message. With one, each analysis is billed by Anthropic; the app allows 5 a minute per visitor.

The key goes into a Key Vault that Terraform doesn't manage, so it never reaches the Terraform state. Creating the role assignments needs the Owner role on the subscription.

```bash
az group create --name fixora-secrets --location eastus
az keyvault create --name <unique-name> --resource-group fixora-secrets --location eastus --enable-rbac-authorization true
az role assignment create --role "Key Vault Secrets Officer" --assignee "<your sign-in email>" --scope "$(az keyvault show --name <unique-name> --query id --output tsv)"
```

Then add the key in the portal, so it doesn't end up in your shell history: your vault > Secrets > Generate/Import, with the name `anthropic-api-key`.

Create `terraform.tfvars` next to `main.tf` (it is gitignored) and run `terraform apply` again:

```hcl
key_vault = {
  name                = "<unique-name>"
  resource_group_name = "fixora-secrets"
}
```

New permissions take a few minutes to spread. If the first apply says the secret can't be read, run it again.

`terraform destroy` leaves the vault alone. Remove it with `az group delete --name fixora-secrets`.

## Update to a new version

Terraform sees no change when only `:latest` has moved, so name the commit you want:

```bash
terraform apply -var "container_image=ghcr.io/deepikakanna02/fixora/api:<commit sha>"
```

## Point the dashboard at it

In the Vercel project, set `VITE_API_URL` to `terraform output -raw api_url` and `VITE_WS_URL` to the same address with `wss://`, then redeploy. If the dashboard has another URL, set `cors_origins` here to match.

## Not included, and what it would take

- **History that survives:** SQLite lives in the container, so the history is lost every time the app sleeps. Use Azure Database for PostgreSQL, with `DATABASE_URL` as a second Key Vault secret and `SQLITE_FALLBACK=false`.
- **More than one replica:** needs that database, Redis for the rate limiter and the "analyse once" lock, and a second container app running the Celery worker.
- **Stored logs:** add a Log Analytics workspace to the environment. It bills per GB, so logs are only streamed live here.

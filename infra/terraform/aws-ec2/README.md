# AWS: one EC2 instance (Terraform)

This creates one `t3.micro` running the API container from GHCR, in your account's default VPC:

- a security group that allows port 80 only (no SSH)
- an IAM role that can read two Parameter Store secrets and use Session Manager
- IMDSv2 enforced, and an encrypted gp3 disk

It deliberately leaves out the expensive pieces: no load balancer, no NAT gateway, no RDS.

```
        HTTP :80                       docker run (restart: unless-stopped)
you ──────────────▶  EC2 t3.micro ──▶  fixora-api container ──▶ api.anthropic.com
                     (default VPC)       SQLite on a Docker volume
                          │
                          └─ IAM role: ssm:GetParameter /fixora/* , Session Manager
```

**Status:** CI checks this configuration with `terraform fmt` and `validate`. It has **not been applied**, because applying creates billable resources.

## Cost

| Resource | Price (us-east-1, on demand) | Free Tier |
|---|---|---|
| t3.micro instance | ~$0.0104/h, about $7.60/month | Covered on eligible accounts |
| Public IPv4 address | $0.005/h, about $3.65/month | Covered on eligible accounts |
| 20 GB gp3 disk | ~$1.60/month | 30 GB covered on eligible accounts |
| Parameter Store (standard) | free | |
| Traffic out | first 100 GB/month free | |

That comes to roughly **$13/month** outside the Free Tier, and $0 within it on an eligible account. Check your account's Free Tier status first. `terraform destroy` removes everything this creates.

## Deploy

```bash
# 1. Secrets go into Parameter Store, never into Terraform (so not into its state either)
aws ssm put-parameter --name /fixora/anthropic_api_key --type SecureString --value "sk-ant-..."

# 2. Plan (free), then apply (billable)
cd infra/terraform/aws-ec2
terraform init
terraform plan -var 'cors_origins=https://your-dashboard.vercel.app'
terraform apply -var 'cors_origins=https://your-dashboard.vercel.app'

# 3. Check (allow 1-2 minutes for Docker to install and pull)
curl "$(terraform output -raw health_url)"

# Shell on the box, without SSH
aws ssm start-session --target "$(terraform output -raw instance_id)"

# 4. Remove everything
terraform destroy
```

The GHCR image of a private repository is private, so the instance must log in to pull it:

1. Create a GitHub token with `read:packages`.
2. Store it as `/fixora/ghcr_token`.
3. Add `-var registry_user=<github-user> -var registry_token_parameter=/fixora/ghcr_token` to the commands above.

## Not included, and what it would take

- **HTTPS:**
  - Put an ALB with an ACM certificate in front (about $16/month), or
  - Run Caddy on the instance with a domain name.
- **Durable database:** RDS Postgres. Set `DATABASE_URL` and `SQLITE_FALLBACK=false`.
- **More than one instance:**
  - Put the API behind an ALB and an Auto Scaling group.
  - Run Celery workers with ElastiCache Redis.
  - Move the rate limiter to Redis: today it counts per process.
- **ECS Fargate:** the same image runs unchanged as a Fargate task. A 0.25 vCPU / 0.5 GB task costs about $9/month, with no Free Tier.

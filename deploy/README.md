# TwelfthMan on AWS (two EC2 instances)

**Live URL:** https://13-239-128-62.sslip.io

Everything is in **ap-southeast-2 (Sydney)**, the only region this free-plan account can use, and is tagged `Project=twelfthman`.
Every command below passes `--region` explicitly and runs from your own terminal with the AWS CLI signed in (`aws login`).

## How it fits together

```
browser ──HTTPS──▶ frontend t3.micro (Elastic IP <ELASTIC_IP>)
                   Caddy :443 (Let's Encrypt cert) ─▶ nginx container (SPA, frontend/nginx.conf)
                        │  /api, /health, /webhooks → http://backend:8000
                        ▼  ("backend" = backend private IP, via docker --add-host)
                   backend t3.small (private <BACKEND_PRIVATE_IP>)
                   FastAPI container :8000, reachable only from the frontend security group
```

- No SSH, no key pairs: shell access is through Session Manager (instance roles have `AmazonSSMManagedInstanceCore`).
- Secrets live in SSM Parameter Store as SecureStrings under `/twelfthman/prod/`. The backend reads them at each start into `/run/twelfthman/env` (root-only, in memory). The frontend role is explicitly denied.
- systemd runs each container (`twelfthman-backend`, `twelfthman-frontend`, `twelfthman-caddy`), so they come back after a reboot.
- `twelfthman-reset.timer` restarts the backend every hour, which resets the shared in-memory demo data. The API is down for about 20 seconds; logins survive because JWT_SECRET is fixed.
- Both instances use "standard" CPU credits, so they slow down instead of creating burst charges.
- First-boot setup is `deploy/backend-setup.sh` and `deploy/frontend-setup.sh` (EC2 user data, no secrets). Log: `/var/log/cloud-init-output.log`.

## Resources

The real IDs are in `deploy/RESOURCES.local.md`, which is git-ignored. Replace each `<PLACEHOLDER>` below with its value.

| What | ID |
|---|---|
| Backend instance (t3.small, 20 GB gp3 encrypted) | `<BACKEND_INSTANCE_ID>` |
| Frontend instance (t3.micro, 20 GB gp3 encrypted) | `<FRONTEND_INSTANCE_ID>` |
| Elastic IP | `<ELASTIC_IP>` (`<EIP_ALLOCATION_ID>`) |
| Security groups | frontend `<FRONTEND_SG_ID>` (80, 443 public), backend `<BACKEND_SG_ID>` (8000 from frontend SG only) |
| IAM roles + instance profiles | `twelfthman-backend`, `twelfthman-frontend` |
| SSM parameters | `/twelfthman/prod/JWT_SECRET`, `GOOGLE_API_KEY`, `GROQ_API_KEY`, `NVIDIA_API_KEY`, `LANGSMITH_API_KEY` (optional; tracing is off without it) |
| Budget | `twelfthman-monthly`: $45/month before credits, emails at 50/80/100% |
| VPC / subnet / AMI | default `<VPC_ID>` / `<SUBNET_ID>` / AL2023 `<AMI_ID>` |

Cost while running: about $40/month (instances $28.91, disks $3.84, two public IPv4 $7.30). Stopped: about $7.50/month (disks + Elastic IP).

## Everyday commands

Set these once per terminal:

```bash
export AWS_REGION=ap-southeast-2 BE=<BACKEND_INSTANCE_ID> FE=<FRONTEND_INSTANCE_ID>
```

**Stop both** (stops compute charges; disks and the Elastic IP still cost about $7.50/month):

```bash
aws ec2 stop-instances --region ap-southeast-2 --instance-ids $BE $FE
```

**Start both** (the site is back in about 2 minutes; the backend's private IP stays the same):

```bash
aws ec2 start-instances --region ap-southeast-2 --instance-ids $BE $FE
```

**Run a command on an instance** (helper used below; prints the output):

```bash
run() { # run <instance-id> "<shell command>"
  local id; id=$(aws ssm send-command --region ap-southeast-2 --instance-ids "$1" \
    --document-name AWS-RunShellScript --parameters commands="$2" \
    --timeout-seconds 1800 --query Command.CommandId --output text)
  aws ssm wait command-executed --region ap-southeast-2 --command-id "$id" --instance-id "$1" 2>/dev/null
  aws ssm get-command-invocation --region ap-southeast-2 --command-id "$id" --instance-id "$1" \
    --query '[Status,StandardOutputContent,StandardErrorContent]' --output text
}
```

**View logs:**

```bash
run $BE "journalctl -u twelfthman-backend -n 100 --no-pager"
run $FE "journalctl -u twelfthman-frontend -u twelfthman-caddy -n 100 --no-pager"
```

**Update to the latest `main`** (pulls, rebuilds, restarts; a failed build keeps the old version running). The frontend build takes several minutes on a t3.micro in standard mode:

```bash
run $BE "/usr/local/bin/twelfthman-update"
run $FE "/usr/local/bin/twelfthman-update"
```

**Change an API key:** run `bash deploy/put-secrets.sh` (hidden input, Enter skips a key), then restart the backend:

```bash
run $BE "systemctl restart twelfthman-backend"
```

**Interactive shell** (needs the Session Manager plugin for the AWS CLI):

```bash
aws ssm start-session --region ap-southeast-2 --target $BE
```

## Delete everything

The order matters. Terminating an instance deletes its disk, because the disks were created with DeleteOnTermination.

```bash
export AWS_REGION=ap-southeast-2
# 1. Instances (and their disks)
aws ec2 terminate-instances --region ap-southeast-2 --instance-ids <BACKEND_INSTANCE_ID> <FRONTEND_INSTANCE_ID>
aws ec2 wait instance-terminated --region ap-southeast-2 --instance-ids <BACKEND_INSTANCE_ID> <FRONTEND_INSTANCE_ID>
# 2. Elastic IP (keeps billing until released)
aws ec2 release-address --region ap-southeast-2 --allocation-id <EIP_ALLOCATION_ID>
# 3. Security groups (backend first: it references the frontend group)
aws ec2 delete-security-group --region ap-southeast-2 --group-id <BACKEND_SG_ID>
aws ec2 delete-security-group --region ap-southeast-2 --group-id <FRONTEND_SG_ID>
# 4. IAM roles and instance profiles
for n in twelfthman-backend twelfthman-frontend; do
  aws iam remove-role-from-instance-profile --region ap-southeast-2 --instance-profile-name $n --role-name $n
  aws iam delete-instance-profile --region ap-southeast-2 --instance-profile-name $n
  aws iam delete-role-policy --region ap-southeast-2 --role-name $n --policy-name twelfthman-secrets
  aws iam detach-role-policy --region ap-southeast-2 --role-name $n --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
  aws iam delete-role --region ap-southeast-2 --role-name $n
done
# 5. Secrets
aws ssm delete-parameters --region ap-southeast-2 --names /twelfthman/prod/JWT_SECRET \
  /twelfthman/prod/GOOGLE_API_KEY /twelfthman/prod/GROQ_API_KEY /twelfthman/prod/NVIDIA_API_KEY \
  /twelfthman/prod/LANGSMITH_API_KEY
# 6. Budget (last, so alerts cover the whole teardown)
aws budgets delete-budget --region us-east-1 --account-id "$(aws sts get-caller-identity --query Account --output text)" --budget-name twelfthman-monthly
```

**Check that nothing billable is left.** Every line should print an empty list or `None`:

```bash
aws ec2 describe-instances --region ap-southeast-2 --filters Name=tag:Project,Values=twelfthman \
  Name=instance-state-name,Values=pending,running,stopping,stopped --query 'Reservations[].Instances[].InstanceId'
aws ec2 describe-volumes   --region ap-southeast-2 --query 'Volumes[].VolumeId'
aws ec2 describe-snapshots --region ap-southeast-2 --owner-ids self --query 'Snapshots[].SnapshotId'
aws ec2 describe-addresses --region ap-southeast-2 --query 'Addresses[].PublicIp'
aws ssm describe-parameters --region ap-southeast-2 --parameter-filters Key=Path,Option=Recursive,Values=/twelfthman --query 'Parameters[].Name'
```

## Notes

- Free-plan credits ($119.93 on 18 Dec 2026, plan ends 24 Apr 2027) last until about mid-March 2027 if both instances run 24/7. When credits run out, AWS closes a free-plan account instead of charging; stop the instances when they are not needed.
- At this cost, the 50% and 80% budget emails are expected each month. The 100% email is not.
- The HTTPS certificate is from Let's Encrypt (Caddy renews it automatically; it is stored in the `caddy_data` Docker volume on the frontend).
- The backend's public IP is only for outbound internet access (model APIs, image pulls) and changes on every stop and start. Port 8000 is not reachable from the internet.
- The live demo uses free AI models (Gemini 3.5 Flash-Lite first, then Groq and NVIDIA NIM), so some replies can be slow, especially when a free quota is rate-limited. The backend sets `GEMINI_PRIMARY_MODEL` and `GEMINI_SECONDARY_MODEL` to `gemini-3.5-flash-lite`, `LLM_TIMEOUT_SECONDS=10`, `LLM_MAX_RETRIES=0` and `LLM_RETRY_ATTEMPTS=1` in `twelfthman-backend.service`.
- LangSmith tracing runs in the `twelfthman-prod` project with 25% sampling (`LANGSMITH_*` variables in `twelfthman-backend.service`). The daily demo chat budget (150 a day, 25 per IP) is stored in `/var/lib/twelfthman/demo-usage.json`, so it survives the hourly restart.

#!/bin/bash
# First-boot setup for the backend instance (Amazon Linux 2023). Passed as EC2 user data
# after __PUBLIC_HOST__ is replaced. Contains no secrets. Log: /var/log/cloud-init-output.log
set -euxo pipefail

REGION="ap-southeast-2"
PUBLIC_HOST="__PUBLIC_HOST__"
REPO="https://github.com/vaibhav-barman/twelfthman.git"

if [ ! -f /swapfile ]; then
  dd if=/dev/zero of=/swapfile bs=1M count=2048
  chmod 600 /swapfile
  mkswap /swapfile
  echo "/swapfile none swap sw 0 0" >> /etc/fstab
fi
swapon -a

dnf install -y docker git
systemctl enable --now docker
[ -d /opt/twelfthman ] || git clone "$REPO" /opt/twelfthman

# Reads the secrets with the instance role into a root-only file in memory (/run is tmpfs).
# LANGSMITH_API_KEY is optional: without it the backend runs with tracing off.
cat > /usr/local/bin/twelfthman-secrets <<EOF
#!/bin/bash
set -euo pipefail
umask 077
mkdir -p /run/twelfthman
P=/twelfthman/prod
aws ssm get-parameters --region $REGION --with-decryption \\
  --names \$P/JWT_SECRET \$P/GOOGLE_API_KEY \$P/GROQ_API_KEY \$P/NVIDIA_API_KEY \$P/LANGSMITH_API_KEY \\
  --query 'Parameters[].[Name,Value]' --output text |
  while IFS=\$'\\t' read -r name value; do printf '%s=%s\\n' "\${name##*/}" "\$value"; done \\
  > /run/twelfthman/env.new
grep -q '^JWT_SECRET=.' /run/twelfthman/env.new || { echo "JWT_SECRET is not in Parameter Store yet" >&2; exit 1; }
mv /run/twelfthman/env.new /run/twelfthman/env
EOF

cat > /usr/local/bin/twelfthman-update <<'EOF'
#!/bin/bash
# Pull the latest main, rebuild and restart. A failed build leaves the old version running.
set -euo pipefail
cd /opt/twelfthman
git pull --ff-only
docker build -f backend/Dockerfile -t twelfthman-backend .
systemctl restart twelfthman-backend
docker image prune -f
EOF
chmod 755 /usr/local/bin/twelfthman-secrets /usr/local/bin/twelfthman-update

# Daily demo chat budget survives the hourly restart in this file (container user 10001).
install -d -o 10001 -g 10001 -m 700 /var/lib/twelfthman

cat > /etc/systemd/system/twelfthman-backend.service <<EOF
[Unit]
Description=TwelfthMan backend container
Requires=docker.service
After=docker.service network-online.target
Wants=network-online.target
StartLimitIntervalSec=0

[Service]
ExecStartPre=/usr/local/bin/twelfthman-secrets
ExecStartPre=-/usr/bin/docker rm -f backend
ExecStart=/usr/bin/docker run --rm --name backend -p 8000:8000 --log-driver none \\
  --env-file /run/twelfthman/env \\
  -v /var/lib/twelfthman:/data -e DEMO_USAGE_FILE=/data/demo-usage.json \\
  -e DEMO_DAILY_CHAT_LIMIT=150 -e DEMO_DAILY_CHAT_LIMIT_PER_IP=25 \\
  -e APP_ENV=prod -e VECTOR_STORE=memory -e FORWARDED_ALLOW_IPS=* \\
  -e CORS_ORIGINS=https://$PUBLIC_HOST \\
  -e GEMINI_PRIMARY_MODEL=gemini-3.5-flash-lite -e GEMINI_SECONDARY_MODEL=gemini-3.5-flash-lite \\
  -e LLM_TIMEOUT_SECONDS=10 -e LLM_MAX_RETRIES=0 -e LLM_RETRY_ATTEMPTS=1 \\
  -e LANGSMITH_TRACING=true -e LANGSMITH_PROJECT=twelfthman-prod \\
  -e LANGSMITH_ENDPOINT=https://api.smith.langchain.com -e LANGSMITH_TRACING_SAMPLING_RATE=0.25 \\
  twelfthman-backend
ExecStop=/usr/bin/docker stop backend
Restart=always
RestartSec=15

[Install]
WantedBy=multi-user.target
EOF

# Hourly restart: the demo data is in memory, so a restart resets it.
cat > /etc/systemd/system/twelfthman-reset.service <<'EOF'
[Unit]
Description=Reset TwelfthMan demo data by restarting the backend

[Service]
Type=oneshot
ExecStart=/usr/bin/systemctl try-restart twelfthman-backend.service
EOF
cat > /etc/systemd/system/twelfthman-reset.timer <<'EOF'
[Unit]
Description=Hourly TwelfthMan demo data reset

[Timer]
OnCalendar=hourly

[Install]
WantedBy=timers.target
EOF

cd /opt/twelfthman
docker build -f backend/Dockerfile -t twelfthman-backend .
systemctl daemon-reload
systemctl enable --now twelfthman-reset.timer
systemctl enable twelfthman-backend.service
systemctl start --no-block twelfthman-backend.service
echo "TWELFTHMAN SETUP DONE"

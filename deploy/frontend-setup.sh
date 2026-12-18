#!/bin/bash
# First-boot setup for the frontend instance (Amazon Linux 2023). Passed as EC2 user data
# after __PUBLIC_HOST__ and __BACKEND_PRIVATE_IP__ are replaced. Contains no secrets.
# Log: /var/log/cloud-init-output.log
set -euxo pipefail

PUBLIC_HOST="__PUBLIC_HOST__"
BACKEND_PRIVATE_IP="__BACKEND_PRIVATE_IP__"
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
docker network inspect web >/dev/null 2>&1 || docker network create web

cat > /usr/local/bin/twelfthman-update <<'EOF'
#!/bin/bash
# Pull the latest main, rebuild and restart. A failed build leaves the old version running.
set -euo pipefail
cd /opt/twelfthman
git pull --ff-only
docker build -f frontend/Dockerfile -t twelfthman-frontend .
systemctl restart twelfthman-frontend
docker image prune -f
EOF
chmod 755 /usr/local/bin/twelfthman-update

# nginx.conf proxies to http://backend:8000; --add-host points that name at the backend instance.
cat > /etc/systemd/system/twelfthman-frontend.service <<EOF
[Unit]
Description=TwelfthMan frontend container (nginx)
Requires=docker.service
After=docker.service
StartLimitIntervalSec=0

[Service]
ExecStartPre=-/usr/bin/docker rm -f frontend
ExecStart=/usr/bin/docker run --rm --name frontend --network web --log-driver none \\
  --add-host backend:$BACKEND_PRIVATE_IP twelfthman-frontend
ExecStop=/usr/bin/docker stop frontend
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF

# Caddy gets and renews the HTTPS certificate (Let's Encrypt only) and forwards to nginx.
mkdir -p /etc/caddy
cat > /etc/caddy/Caddyfile <<EOF
$PUBLIC_HOST {
	tls {
		issuer acme
	}
	header {
		Strict-Transport-Security "max-age=31536000; includeSubDomains"
		-Server
	}
	reverse_proxy frontend:80
}
EOF
cat > /etc/systemd/system/twelfthman-caddy.service <<'EOF'
[Unit]
Description=Caddy HTTPS proxy
Requires=docker.service
After=docker.service twelfthman-frontend.service
StartLimitIntervalSec=0

[Service]
ExecStartPre=-/usr/bin/docker rm -f caddy
ExecStart=/usr/bin/docker run --rm --name caddy --network web --log-driver none \
  -p 80:80 -p 443:443 \
  -v /etc/caddy:/etc/caddy:ro -v caddy_data:/data caddy:2-alpine
ExecStop=/usr/bin/docker stop caddy
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF

docker pull caddy:2-alpine
docker run --rm -v /etc/caddy:/etc/caddy:ro caddy:2-alpine caddy validate --config /etc/caddy/Caddyfile

cd /opt/twelfthman
docker build -f frontend/Dockerfile -t twelfthman-frontend .
systemctl daemon-reload
systemctl enable --now twelfthman-frontend.service
# Enabled for reboots, but first started by hand so the first certificate request is watched.
systemctl enable twelfthman-caddy.service
echo "TWELFTHMAN SETUP DONE"

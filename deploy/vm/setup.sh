#!/usr/bin/env bash
# One-time preparation of a fresh Ubuntu 22.04/24.04 VM (Oracle Cloud Always Free or similar).
# Usage: sudo bash deploy/vm/setup.sh
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then echo "Run with sudo." >&2; exit 1; fi

# 1 GB machines (VM.Standard.E2.1.Micro) need swap to build the image.
mem_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
if [ "$mem_mb" -lt 3000 ] && ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  echo "Added 2 GB swap."
fi

# Docker and Compose from Ubuntu's own repositories.
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y docker.io git iptables-persistent
DEBIAN_FRONTEND=noninteractive apt-get install -y docker-compose-v2 || DEBIAN_FRONTEND=noninteractive apt-get install -y docker-compose-plugin
systemctl enable --now docker
if [ -n "${SUDO_USER:-}" ]; then usermod -aG docker "$SUDO_USER"; fi

# Oracle's Ubuntu images reject everything except SSH in iptables. Open HTTP and HTTPS.
for port in 80 443; do
  iptables -C INPUT -p tcp --dport "$port" -j ACCEPT 2>/dev/null || iptables -I INPUT -p tcp --dport "$port" -j ACCEPT
done
iptables -C INPUT -p udp --dport 443 -j ACCEPT 2>/dev/null || iptables -I INPUT -p udp --dport 443 -j ACCEPT
netfilter-persistent save

echo
echo "Done. Log out and back in (for the docker group), then from the repository root:"
echo "  cp .env.example .env && nano .env      # set AVANT_DOMAIN and, optionally, DEMO_LLM_API_KEY"
echo "  docker compose --env-file .env -f deploy/vm/docker-compose.yml up -d --build"

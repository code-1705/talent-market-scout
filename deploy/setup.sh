#!/bin/sh
# First-boot script for a fresh Ubuntu 24.04 server (Lightsail "launch script"): swap, Docker, the code.
# The .env with API keys is copied over afterwards with scp, then: sudo deploy/up.sh <domain>
set -eu
if [ ! -f /swapfile ]; then  # 1 GB of memory is tight for the image build: add 2 GB of swap
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
if ! command -v docker >/dev/null; then
  apt-get update -y
  apt-get install -y ca-certificates curl git
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" > /etc/apt/sources.list.d/docker.list
  apt-get update -y
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  usermod -aG docker ubuntu || true
fi
[ -d /opt/scout/.git ] || git clone https://github.com/code-1705/talent-market-scout /opt/scout
chown -R ubuntu:ubuntu /opt/scout
touch /opt/scout/.setup-done

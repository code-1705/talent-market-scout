#!/bin/sh
# Pull the latest code and (re)start the app:  sudo /opt/scout/deploy/up.sh scout.example.com
set -eu
cd /opt/scout
[ -f .env ] || { echo "Missing /opt/scout/.env (copy it with scp first)"; exit 1; }
git pull --ff-only
DOMAIN="${1:?usage: up.sh <domain>}" docker compose -f deploy/docker-compose.yml up -d --build
docker image prune -f >/dev/null

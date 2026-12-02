#!/usr/bin/env bash
# Pull the latest Pulih, rebuild, restart. Data, secrets and backups are kept.
set -euo pipefail
/usr/local/bin/pulih-backup
cd /opt/pulih && BR=$(git rev-parse --abbrev-ref HEAD)
git fetch -q origin "$BR" && git show "origin/$BR:deploy/server/install.sh" > /tmp/pulih-install.sh
CLINIC_ID=$(grep '^FACILITY_ID=' /etc/pulih/pulih.env | cut -d= -f2-) \
CLINIC_NAME=$(grep '^CLINIC_NAME=' /etc/pulih/pulih.env | cut -d= -f2-) \
PORT=$(grep '^MEDILINK_PORT=' /etc/pulih/pulih.env | cut -d= -f2-) \
BRANCH=$BR bash /tmp/pulih-install.sh

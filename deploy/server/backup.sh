#!/usr/bin/env bash
# Consistent copy of the clinic database plus the secrets needed to read it.
set -euo pipefail
D=/var/lib/pulih; B=$D/backups/$(date +%Y-%m-%d)
mkdir -p "$B"
sqlite3 "$D/medilink.db" ".backup '$B/medilink.db'"
cp /etc/pulih/pulih.env "$B/pulih.env"
[ -f "$D/cloud.json" ] && cp "$D/cloud.json" "$B/cloud.json"
[ -d "$D/uploads" ] && tar -C "$D" -czf "$B/uploads.tgz" uploads
chmod -R go-rwx "$B"; chown -R root:root "$B"
find "$D/backups" -mindepth 1 -maxdepth 1 -type d -mtime +14 -exec rm -rf {} +
echo "backup written to $B"

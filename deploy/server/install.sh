#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════════════════
#  Pulih: always-on clinic server
#
#  Turns a fresh Ubuntu 22.04 or 24.04 server (arm64 or x86_64) into a
#  production Pulih clinic node that keeps running when your laptop is shut:
#
#    • Pulih clinic node under systemd, restarted automatically if it stops
#    • Patients reach it from anywhere through a Cloudflare Tunnel (HTTPS,
#      no open ports)
#    • Staff and the kiosk reach it privately through Tailscale; staff
#      sign-in is refused on the public address, by design
#    • Its own secrets, generated here and never committed
#    • Nightly backups of the database and keys, kept for 14 days
#    • Firewall: nothing open to the internet except SSH
#
#  Run as root on the server:
#    curl -fsSL https://raw.githubusercontent.com/yashhgill/Medilink/main/deploy/server/install.sh -o install.sh
#    sudo CLINIC_ID=harnova CLINIC_NAME="Klinik HarNova" PUBLIC_HOST=clinic.harnova.my bash install.sh
#
#  Optional, same line:
#    CF_TUNNEL_TOKEN=...   Cloudflare Tunnel token (else add it later: see README)
#    CLOUD_DATABASE_URL=... MediLink FYP edition: Supabase session-pooler URL for
#                          the medilink_app role (Pulih uses an in-app key instead)
#    BRANCH=main           git branch to deploy (medilink-fyp for the FYP edition)
#    PORT=8001
#
#  Safe to run again: it keeps existing secrets, data and backups.
# ═══════════════════════════════════════════════════════════════════════════
set -euo pipefail

CLINIC_ID="${CLINIC_ID:?set CLINIC_ID, e.g. CLINIC_ID=harnova (lower case, no spaces)}"
CLINIC_NAME="${CLINIC_NAME:?set CLINIC_NAME, e.g. CLINIC_NAME=\"Klinik HarNova\"}"
PUBLIC_HOST="${PUBLIC_HOST:-}"
BRANCH="${BRANCH:-main}"
PORT="${PORT:-8001}"
REPO="${REPO:-https://github.com/yashhgill/Medilink.git}"

APP=/opt/pulih
DATA=/var/lib/pulih
ETC=/etc/pulih
ENVF=$ETC/pulih.env

say(){ printf "\n\033[1;36m%s\033[0m\n" "$*"; }
ok(){  printf "  \033[0;32mOK\033[0m   %s\n" "$*"; }

[ "$(id -u)" = 0 ] || { echo "Run as root (sudo)."; exit 1; }

# Secrets can be passed in the environment, or typed (hidden) when asked.
# ASK_SECRETS=1 asks for any that are missing. Nothing typed is echoed or logged.
if [ "${ASK_SECRETS:-0}" = 1 ] && [ -t 0 ]; then
  if [ -z "${CF_TUNNEL_TOKEN:-}" ]; then
    read -rsp "Paste the Cloudflare tunnel token (hidden), then Enter: " CF_TUNNEL_TOKEN; echo
  fi
  if [ -z "${CLOUD_DATABASE_URL:-}" ] && [ "${BRANCH:-main}" = medilink-fyp ]; then
    read -rsp "Paste the Supabase session-pooler URL for medilink_app (hidden), then Enter: " CLOUD_DATABASE_URL; echo
  fi
fi
[[ "$CLINIC_ID" =~ ^[a-z0-9][a-z0-9-]{1,40}$ ]] || { echo "CLINIC_ID: lower-case letters, digits and - only."; exit 1; }

say "1. System packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq git curl ca-certificates gnupg sqlite3 ufw unattended-upgrades \
  python3 python3-venv python3-dev build-essential libpq-dev >/dev/null
if [ -z "${PREBUILT_STATIC:-}" ] && { ! command -v node >/dev/null || [ "$(node -v | cut -c2- | cut -d. -f1)" -lt 20 ]; }; then
  curl -fsSL https://deb.nodesource.com/setup_20.x | bash - >/dev/null
  apt-get install -y -qq nodejs >/dev/null
fi
dpkg-reconfigure -f noninteractive unattended-upgrades >/dev/null 2>&1 || true
ok "python $(python3 --version | cut -d' ' -f2)"

# Small servers run out of memory building the interface; add swap once.
if [ "$(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo)" -lt 3500 ] && ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q /swapfile /etc/fstab || echo "/swapfile none swap sw 0 0" >> /etc/fstab
  ok "2 GB swap added"
fi

say "2. Pulih service account and code"
id pulih >/dev/null 2>&1 || useradd --system --home "$DATA" --shell /usr/sbin/nologin pulih
mkdir -p "$DATA/uploads" "$DATA/backups" "$ETC"
if [ -d "$APP/.git" ]; then
  git -C "$APP" fetch -q origin "$BRANCH" && git -C "$APP" checkout -q "$BRANCH" && git -C "$APP" reset -q --hard "origin/$BRANCH"
else
  git clone -q --depth 50 -b "$BRANCH" "$REPO" "$APP"
fi
ok "code at $(git -C "$APP" log -1 --format='%h %s' | cut -c1-70)"

say "3. Secrets (generated once, kept in $ENVF)"
python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade pip
"$APP/.venv/bin/pip" install -q -r "$APP/backend/requirements.txt"
if [ ! -f "$ENVF" ]; then
  gen(){ "$APP/.venv/bin/python" -c "import secrets;print(secrets.token_urlsafe(48))"; }
  FERNET=$("$APP/.venv/bin/python" -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())")
  umask 077
  cat > "$ENVF" <<EOF
# Pulih clinic node: $CLINIC_NAME. Generated $(date -Is). Back this file up:
# without IC_ENCRYPTION_KEY the stored identity card numbers cannot be read.
DEPLOYMENT_MODE=${CLOUD_DATABASE_URL:+networked}
CLOUD_DATABASE_URL=${CLOUD_DATABASE_URL:-}
IS_CLOUD_NODE=false
FACILITY_ID=$CLINIC_ID
CLINIC_NAME=$CLINIC_NAME
JWT_SECRET=$(gen)
IC_ENCRYPTION_KEY=$FERNET
IC_INDEX_KEY=$(gen)
KIOSK_TOKEN=${KIOSK_TOKEN:-$(gen)}
MEDILINK_DATA_DIR=$DATA
HARNOVA_DATA_DIR=$DATA
UPLOAD_DIR=$DATA/uploads
DATABASE_URL=sqlite:///$DATA/medilink.db
FRONTEND_DIST=$APP/backend/static
MEDILINK_PORT=$PORT
PUBLIC_APP_URL=${PUBLIC_HOST:+https://$PUBLIC_HOST/login?as=patient}
EOF
  ok "new secrets written"
else
  ok "existing secrets kept"
fi
chmod 600 "$ENVF"; chown root:pulih "$ENVF"; chmod 640 "$ENVF"
# The clinic database's own cloud key (cloud.json) lives in $DATA, owner-only.

if [ -n "${PREBUILT_STATIC:-}" ] && [ -f "$PREBUILT_STATIC" ]; then
  say "4. Interface (built elsewhere, copied in)"
  rm -rf "$APP/backend/static" && mkdir -p "$APP/backend/static"
  tar -xzf "$PREBUILT_STATIC" -C "$APP/backend/static"
else
say "4. Building the interface (a few minutes the first time)"
  KIOSK=$(grep '^KIOSK_TOKEN=' "$ENVF" | cut -d= -f2-)
  ( cd "$APP/frontend"
    npm install --legacy-peer-deps --no-audit --no-fund --loglevel=error >/dev/null
    REACT_APP_BACKEND_URL="" REACT_APP_KIOSK_TOKEN="$KIOSK" GENERATE_SOURCEMAP=false \
      NODE_OPTIONS=--max-old-space-size=2048 npx craco build >/dev/null )
  rm -rf "$APP/backend/static" && cp -R "$APP/frontend/build" "$APP/backend/static"
fi
chown -R pulih:pulih "$DATA"
ok "interface built"

say "5. Service"
install -m 644 "$APP/deploy/server/pulih.service" /etc/systemd/system/pulih.service
sed -i "s/@PORT@/$PORT/g" /etc/systemd/system/pulih.service
install -m 644 "$APP/deploy/server/pulih-backup.service" /etc/systemd/system/
install -m 644 "$APP/deploy/server/pulih-backup.timer"   /etc/systemd/system/
install -m 755 "$APP/deploy/server/backup.sh"            /usr/local/bin/pulih-backup
install -m 755 "$APP/deploy/server/update.sh"            /usr/local/bin/pulih-update
systemctl daemon-reload
systemctl enable -q --now pulih.service pulih-backup.timer
systemctl restart pulih.service
for _ in $(seq 1 60); do curl -fsS "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1 && break; sleep 1; done
curl -fsS "http://127.0.0.1:$PORT/api/health" >/dev/null || { journalctl -u pulih -n 40 --no-pager; exit 1; }
ok "Pulih is running on port $PORT"

say "6. Firewall (only SSH open; patients come in through the tunnel)"
ufw --force reset >/dev/null
ufw default deny incoming >/dev/null; ufw default allow outgoing >/dev/null
ufw allow OpenSSH >/dev/null
ufw allow in on tailscale0 >/dev/null 2>&1 || true
ufw --force enable >/dev/null
ok "firewall on"

say "7. Cloudflare Tunnel (public HTTPS for patients)"
if ! command -v cloudflared >/dev/null; then
  mkdir -p --mode=0755 /usr/share/keyrings
  curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg -o /usr/share/keyrings/cloudflare-main.gpg
  echo "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main" \
    > /etc/apt/sources.list.d/cloudflared.list
  apt-get update -qq && apt-get install -y -qq cloudflared >/dev/null
fi
if [ -n "${CF_TUNNEL_TOKEN:-}" ]; then
  cloudflared service uninstall >/dev/null 2>&1 || true
  cloudflared service install "$CF_TUNNEL_TOKEN" >/dev/null 2>&1
  ok "tunnel installed (point its public hostname at http://localhost:$PORT)"
else
  ok "cloudflared installed; add the tunnel later with: sudo cloudflared service install <token>"
fi

say "8. Tailscale (private access for staff and the kiosk)"
command -v tailscale >/dev/null || curl -fsSL https://tailscale.com/install.sh | sh >/dev/null 2>&1
ufw allow in on tailscale0 >/dev/null 2>&1 || true
# Oracle's Ubuntu images ship their own iptables REJECT rules; let tailnet traffic in.
if ! iptables -C INPUT -i tailscale0 -j ACCEPT 2>/dev/null; then
  iptables -I INPUT 1 -i tailscale0 -j ACCEPT
  command -v netfilter-persistent >/dev/null && netfilter-persistent save >/dev/null 2>&1 || true
fi
ok "Tailscale installed; sign the server in with: sudo tailscale up"

cat <<EOF

  ──────────────────────────────────────────────────────────────────────
  Pulih is installed for $CLINIC_NAME.

  Next:
   1. sudo tailscale up            sign this server in to your tailnet
   2. On your laptop (Tailscale on) open  http://$(hostname):$PORT
      and complete the first-run set-up: clinic details and admin account.
   3. Patients: https://${PUBLIC_HOST:-<your tunnel hostname>}
   4. Cloud mirror: MediLink FYP edition uses CLOUD_DATABASE_URL in $ENVF;
      Pulih: Clinic settings → Cloud backup, paste the mlk1. key for "$CLINIC_ID".

  Secrets: $ENVF   Data: $DATA   Backups: $DATA/backups (nightly)
  Update later with:  sudo pulih-update
  ──────────────────────────────────────────────────────────────────────
EOF

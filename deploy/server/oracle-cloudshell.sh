#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════════════════
#  Create the always-on server on Oracle Cloud and install MediLink on it,
#  all from Oracle Cloud Shell (the >_ terminal in the Oracle console).
#
#    curl -fsSLO https://raw.githubusercontent.com/yashhgill/Medilink/medilink-fyp/deploy/server/oracle-cloudshell.sh
#    bash oracle-cloudshell.sh
#
#  Creates (once): an SSH key, a network with internet access, and an
#  Always Free Ampere VM (2 OCPU, 12 GB, Ubuntu 24.04) called medilink-server.
#  Then installs MediLink on it. The installer asks for the Cloudflare tunnel
#  token and the Supabase URL with hidden input; nothing secret is written here.
#  Safe to run again: it reuses what already exists.
# ═══════════════════════════════════════════════════════════════════════════
set -euo pipefail
C="${COMPARTMENT:-${OCI_TENANCY:?Run this in Oracle Cloud Shell}}"
NAME=medilink-server
# SHAPE=VM.Standard.E2.1.Micro uses the small always-free AMD server (1 GB);
# the interface is then built here in Cloud Shell and copied across.
SHAPE="${SHAPE:-VM.Standard.A1.Flex VM.Standard.E2.1.Micro}"
BRANCH="${BRANCH:-medilink-fyp}"
CLINIC_ID="${CLINIC_ID:-melaka}"
CLINIC_NAME="${CLINIC_NAME:-Klinik Melaka}"
PUBLIC_HOST="${PUBLIC_HOST:-clinic.harnova.my}"
say(){ printf "\n\033[1;36m%s\033[0m\n" "$*"; }
q(){ oci "$@" --raw-output 2>/dev/null || true; }

say "1. SSH key"
[ -f ~/.ssh/medilink ] || ssh-keygen -t rsa -b 4096 -f ~/.ssh/medilink -N "" -q
echo "   ~/.ssh/medilink"

say "2. Network"
VCN=$(q network vcn list -c "$C" --display-name medilink-vcn --query 'data[0].id')
if [ -z "$VCN" ] || [ "$VCN" = null ]; then
  VCN=$(oci network vcn create -c "$C" --cidr-blocks '["10.0.0.0/16"]' --display-name medilink-vcn \
        --dns-label medilink --wait-for-state AVAILABLE --query data.id --raw-output)
fi
IGW=$(q network internet-gateway list -c "$C" --vcn-id "$VCN" --query 'data[0].id')
if [ -z "$IGW" ] || [ "$IGW" = null ]; then
  IGW=$(oci network internet-gateway create -c "$C" --vcn-id "$VCN" --is-enabled true \
        --display-name medilink-igw --wait-for-state AVAILABLE --query data.id --raw-output)
fi
RT=$(oci network vcn get --vcn-id "$VCN" --query 'data."default-route-table-id"' --raw-output)
oci network route-table update --rt-id "$RT" --force \
  --route-rules "[{\"destination\":\"0.0.0.0/0\",\"destinationType\":\"CIDR_BLOCK\",\"networkEntityId\":\"$IGW\"}]" >/dev/null
SUB=$(q network subnet list -c "$C" --vcn-id "$VCN" --query 'data[0].id')
if [ -z "$SUB" ] || [ "$SUB" = null ]; then
  SUB=$(oci network subnet create -c "$C" --vcn-id "$VCN" --cidr-block 10.0.0.0/24 \
        --display-name medilink-subnet --dns-label pub --wait-for-state AVAILABLE --query data.id --raw-output)
fi
echo "   network ready (only SSH is open; the server's own firewall closes the rest)"

say "3. Server (Ubuntu 24.04; trying: $SHAPE)"
ID=$(q compute instance list -c "$C" --display-name "$NAME" --lifecycle-state RUNNING --query 'data[0].id')
if [ -z "$ID" ] || [ "$ID" = null ]; then
  ADS=$(oci iam availability-domain list -c "$C" --query 'data[*].name' --raw-output | tr -d '[]", ' | grep .)
  # Try each requested shape in turn every round; take whichever has room first.
  for try in $(seq 1 90); do
    for SH in $SHAPE; do
      IMG=$(oci compute image list -c "$C" --operating-system "Canonical Ubuntu" --operating-system-version "24.04" \
            --shape "$SH" --sort-by TIMECREATED --sort-order DESC --query 'data[0].id' --raw-output)
      CFG=(); [ "$SH" = VM.Standard.A1.Flex ] && CFG=(--shape-config '{"ocpus":2,"memoryInGBs":12}')
      for AD in $ADS; do
        echo "   $(date +%H:%M) trying $SH in $AD (round $try)"
        if ID=$(oci compute instance launch -c "$C" --availability-domain "$AD" --display-name "$NAME" \
              --shape "$SH" "${CFG[@]}" \
              --image-id "$IMG" --subnet-id "$SUB" --assign-public-ip true --boot-volume-size-in-gbs 50 \
              --ssh-authorized-keys-file ~/.ssh/medilink.pub --wait-for-state RUNNING \
              --query data.id --raw-output 2>/tmp/launch.err); then SHAPE=$SH; break 3; fi
        if grep -qi "capacity" /tmp/launch.err; then echo "      no room yet"
        elif grep -qi "TooManyRequests\|\"status\": 429" /tmp/launch.err; then echo "      Oracle asked us to slow down"
        else cat /tmp/launch.err; exit 1; fi
      done
    done
    sleep 120
  done
  [ -n "${ID:-}" ] && [ "$ID" != null ] || { echo "No capacity after many tries. Run this script again later."; exit 1; }
else
  SHAPE=$(oci compute instance get --instance-id "$ID" --query 'data.shape' --raw-output)
fi
IP=$(oci compute instance list-vnics --instance-id "$ID" --query 'data[0]."public-ip"' --raw-output)
echo "   $NAME is running at $IP"

say "4. Waiting for SSH"
for _ in $(seq 1 60); do
  ssh -i ~/.ssh/medilink -o StrictHostKeyChecking=accept-new -o ConnectTimeout=5 ubuntu@"$IP" true 2>/dev/null && break
  sleep 5
done

EXTRA=""
if [ "$SHAPE" != VM.Standard.A1.Flex ]; then
  say "4b. Building the interface here (the small server has too little memory)"
  KT=$(ssh -i ~/.ssh/medilink ubuntu@"$IP" "sudo grep -s '^KIOSK_TOKEN=' /etc/pulih/pulih.env | cut -d= -f2-" || true)
  [ -n "$KT" ] || KT=$(head -c 36 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 48)
  rm -rf ~/medilink-build && git clone -q --depth 1 -b "$BRANCH" https://github.com/yashhgill/Medilink.git ~/medilink-build
  ( cd ~/medilink-build/frontend && npm install --legacy-peer-deps --no-audit --no-fund --loglevel=error >/dev/null \
    && REACT_APP_BACKEND_URL="" REACT_APP_KIOSK_TOKEN="$KT" GENERATE_SOURCEMAP=false npx craco build >/dev/null )
  tar -czf ~/medilink-static.tgz -C ~/medilink-build/frontend/build .
  scp -q -i ~/.ssh/medilink ~/medilink-static.tgz ubuntu@"$IP":/tmp/medilink-static.tgz
  EXTRA="PREBUILT_STATIC=/tmp/medilink-static.tgz KIOSK_TOKEN=$KT"
  echo "   built and copied"
fi

say "5. Installing MediLink on the server (about 10 minutes)"
echo "   It will ask for two things. Paste each one and press Enter (nothing shows as you paste):"
echo "   - the Cloudflare tunnel token"
echo "   - the Supabase session-pooler URL for medilink_app"
ssh -tt -i ~/.ssh/medilink ubuntu@"$IP" \
  "curl -fsSL https://raw.githubusercontent.com/yashhgill/Medilink/$BRANCH/deploy/server/install.sh -o install.sh && \
   sudo $EXTRA ASK_SECRETS=1 BRANCH=$BRANCH CLINIC_ID=$CLINIC_ID CLINIC_NAME='$CLINIC_NAME' PUBLIC_HOST=$PUBLIC_HOST bash install.sh" </dev/tty

say "Done. Connect later with:  ssh -i ~/.ssh/medilink ubuntu@$IP"

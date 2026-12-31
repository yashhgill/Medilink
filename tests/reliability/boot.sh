#!/usr/bin/env bash
# Starts one fresh clinic node (melaka) on :8001 for the measurement suite.
#   MODE=networked|standalone  CLOUD=<cloud DSN>  PRIMARY_DB=<postgres DSN for the cloud-only baseline>
#   NOSEED=1 to skip demo data   KEEP=1 to keep the existing local database (restart, not reset)
cd "$(dirname "$0")"
ROOT=$(cd ../.. && pwd)
pkill -f "uvicorn server:app.*--port 8001" 2>/dev/null; sleep 1
D=$PWD/data/melaka
[ -n "${KEEP:-}" ] || { rm -rf "$D"; }
mkdir -p "$D/uploads"
DB="sqlite:///$D/medilink.db"; [ -n "${PRIMARY_DB:-}" ] && DB="$PRIMARY_DB"
env DEPLOYMENT_MODE=${MODE:-networked} JWT_SECRET=measure-secret-not-for-production-32chars \
    IC_ENCRYPTION_KEY="Ux3n2rW8kQ5vZ1pL7yT4bN6mJ9cH0sD2fG8aK4eR1oI=" IC_INDEX_KEY=measure-index-key \
    KIOSK_TOKEN=demo-kiosk-token ALLOW_SEED=true IS_CLOUD_NODE=false \
    MEDILINK_DATA_DIR=$D HARNOVA_DATA_DIR=$D DATABASE_URL="$DB" UPLOAD_DIR=$D/uploads \
    FACILITY_ID=melaka CLINIC_NAME="Klinik Melaka" CLOUD_DATABASE_URL="${CLOUD:-}" \
    nohup python -m uvicorn server:app --app-dir "$ROOT/backend" --host 127.0.0.1 --port 8001 --log-level warning > /tmp/measure-node.log 2>&1 &
for i in $(seq 1 80); do curl -fsS http://127.0.0.1:8001/api/health >/dev/null 2>&1 && break; sleep 0.25; done
if [ -z "${KEEP:-}" ]; then
  curl -s -X POST -H 'Content-Type: application/json' -d '{"clinic_name":"Klinik Melaka","admin_name":"Admin","admin_email":"admin@melaka.medilink","admin_password":"Admin@123"}' http://127.0.0.1:8001/api/setup >/dev/null
  T=$(curl -s -X POST -H 'Content-Type: application/json' -d '{"email":"admin@melaka.medilink","password":"Admin@123"}' http://127.0.0.1:8001/api/auth/login | python -c "import json,sys;print(json.load(sys.stdin).get('token',''))")
  curl -s -X POST -H "Authorization: Bearer $T" http://127.0.0.1:8001/api/seed >/dev/null
fi

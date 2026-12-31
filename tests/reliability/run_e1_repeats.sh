#!/usr/bin/env bash
# E1 repeated three times per scenario (guide: three runs minimum for anything that varies).
cd "$(dirname "$0")"
. "${VENV:-/home/claude/venv}/bin/activate"
export OUT_DIR=$PWD/results/v2; mkdir -p "$OUT_DIR"
CLOUD_URL="postgresql://postgres@127.0.0.1:7543/cloud"
for r in 1 2 3; do
  for mode in down blackhole; do
    echo "[$(date +%H:%M:%S)] E1 local-first $mode run $r"
    curl -s localhost:6600/up >/dev/null
    MODE=networked CLOUD=$CLOUD_URL ./boot.sh >/dev/null 2>&1; sleep 4
    python measure.py e1 --label local-first-r$r --outage $mode --before 30 --outage-s 60 --after 30 --rate 1 >/dev/null
  done
  for mode in down blackhole; do
    echo "[$(date +%H:%M:%S)] E1 cloud-only $mode run $r"
    curl -s localhost:6600/up >/dev/null
    psql -h 127.0.0.1 -p 5433 -U postgres -qc "drop database if exists cloudonly" -c "create database cloudonly" >/dev/null 2>&1
    PRIMARY_DB="postgresql://postgres@127.0.0.1:7543/cloudonly" MODE=standalone ./boot.sh >/dev/null 2>&1; sleep 4
    python measure.py e1 --label cloud-only-r$r --outage $mode --before 30 --outage-s 60 --after 30 --rate 1 >/dev/null
  done
done
curl -s localhost:6600/up >/dev/null
echo "[$(date +%H:%M:%S)] done"

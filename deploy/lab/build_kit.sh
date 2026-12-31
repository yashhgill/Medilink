#!/usr/bin/env bash
# Builds the MediLink lab kit: a folder that runs MediLink clinic nodes on
# Windows and macOS computers with nothing installed on them.
#
#   deploy/lab/build_kit.sh OUT_DIR KEYS_FILE CLOUD_URL_OR_EMPTY
#
# Needs: Node (to build the interface), Python 3 with pip, internet access to
# GitHub (portable Python runtimes) and PyPI (wheels for each platform).
# KEYS_FILE holds JWT_SECRET, IC_INDEX_KEY and IC_ENCRYPTION_KEY lines
# (make them with: python deploy/lab/medilink_lab.py newkeys). It is never
# committed: the kit shares these keys across its clinics, the repo does not.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
OUT=${1:?output folder}; KEYS=${2:?keys file}; CLOUD=${3:-}
PBS=20241016; PYV=3.12.7
WORK=${WORK:-/tmp/medilink-kit-work}; mkdir -p "$WORK"

rm -rf "$OUT"; mkdir -p "$OUT/app" "$OUT/runtime"

# 1. Application: backend source and the built interface.
mkdir -p "$OUT/app/backend"
( cd "$ROOT/backend" && tar -cf - --exclude=__pycache__ --exclude='*.pyc' --exclude=.env --exclude='test_*' . ) | tar -xf - -C "$OUT/app/backend"
if [ ! -f "$ROOT/frontend/build/index.html" ]; then
  ( cd "$ROOT/frontend" && npm install --legacy-peer-deps --no-audit --no-fund --loglevel=error \
    && REACT_APP_BACKEND_URL="" REACT_APP_KIOSK_TOKEN="demo-kiosk-token" GENERATE_SOURCEMAP=false CI=false npm run build )
fi
cp -r "$ROOT/frontend/build" "$OUT/app/static"
cp "$ROOT/deploy/lab/medilink_lab.py" "$OUT/"

# 2. Portable Python for each platform, with MediLink's packages inside it.
grep -v -e '^pytest' -e '^#' -e '^$' "$ROOT/backend/requirements.txt" > "$WORK/req.txt"
sed 's/uvicorn\[standard\]==\(.*\)/uvicorn==\1\nhttptools\nwebsockets\ncolorama/' "$WORK/req.txt" > "$WORK/req-win.txt"
for spec in "windows x86_64-pc-windows-msvc win_amd64 Lib/site-packages req-win.txt" \
            "mac-arm64 aarch64-apple-darwin macosx_11_0_arm64 lib/python3.12/site-packages req.txt" \
            "mac-intel x86_64-apple-darwin macosx_10_13_x86_64 lib/python3.12/site-packages req.txt"; do
  set -- $spec; NAME=$1; TRIPLE=$2; PLAT=$3; SITE=$4; REQ=$5
  TGZ="$WORK/py-$TRIPLE.tgz"
  [ -f "$TGZ" ] || curl -sSfL -o "$TGZ" \
    "https://github.com/astral-sh/python-build-standalone/releases/download/$PBS/cpython-$PYV%2B$PBS-$TRIPLE-install_only.tar.gz"
  mkdir -p "$OUT/runtime/$NAME"; tar -xzf "$TGZ" -C "$OUT/runtime/$NAME" --strip-components=1
  python3 -m pip install -q --target "$OUT/runtime/$NAME/$SITE" --platform "$PLAT" \
    --python-version 3.12 --implementation cp --only-binary=:all: --upgrade -r "$WORK/$REQ"
done

# Trim what a clinic never uses: debug symbols, the test suite, Tk and IDLE.
find "$OUT/runtime" \( -name '*.pdb' -o -name '__pycache__' \) -prune -exec rm -rf {} + 2>/dev/null || true
for d in Lib/test lib/python3.12/test Lib/idlelib lib/python3.12/idlelib Lib/tkinter lib/python3.12/tkinter tcl lib/tcl8.6 lib/tk8.6 include; do
  for r in "$OUT"/runtime/*; do rm -rf "$r/$d"; done
done

# 3. Settings, launchers and the guide.
{
  sed "s|^CLOUD_DATABASE_URL=.*|CLOUD_DATABASE_URL=$CLOUD|" "$ROOT/deploy/lab/settings-template.txt"
  echo; echo "# ---- keys shared by every clinic in this kit (keep this file private)"
  cat "$KEYS"
} > "$OUT/MediLink Lab Settings.txt"

for n in 1 2 3; do
  printf '@echo off\r\ntitle MediLink - Clinic %s\r\ncd /d "%%~dp0"\r\n"%%~dp0runtime\\windows\\python.exe" "%%~dp0medilink_lab.py" clinic %s\r\npause\r\n' $n $n \
    > "$OUT/Start Clinic $n (Windows).bat"
  printf '#!/bin/bash\ncd "$(dirname "$0")"\nif [ "$(uname -m)" = arm64 ]; then PY=runtime/mac-arm64/bin/python3; else PY=runtime/mac-intel/bin/python3; fi\nxattr -dr com.apple.quarantine runtime 2>/dev/null\nexec "$PY" medilink_lab.py clinic %s\n' $n \
    > "$OUT/Start Clinic $n (Mac).command"
done
for cmd in "portal:Patient Portal" "check:Check Cloud"; do
  c=${cmd%%:*}; label=${cmd#*:}
  printf '@echo off\r\ntitle MediLink - %s\r\ncd /d "%%~dp0"\r\n"%%~dp0runtime\\windows\\python.exe" "%%~dp0medilink_lab.py" %s\r\npause\r\n' "$label" $c \
    > "$OUT/$label (Windows).bat"
  printf '#!/bin/bash\ncd "$(dirname "$0")"\nif [ "$(uname -m)" = arm64 ]; then PY=runtime/mac-arm64/bin/python3; else PY=runtime/mac-intel/bin/python3; fi\nxattr -dr com.apple.quarantine runtime 2>/dev/null\n"$PY" medilink_lab.py %s\nread -r -p "Press Return to close" _\n' $c \
    > "$OUT/$label (Mac).command"
done
chmod +x "$OUT"/*.command
cp "$ROOT/deploy/lab/README.txt" "$OUT/READ ME FIRST.txt"
echo "Kit built in $OUT ($(du -sh "$OUT" | cut -f1))"

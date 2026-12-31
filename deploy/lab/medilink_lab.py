"""MediLink lab launcher.

Starts one MediLink clinic node (or the patient portal) on this computer, using
the settings in "MediLink Lab Settings.txt" next to this file. Runs the same
way on Windows and macOS with the Python runtime bundled in runtime/.

    python medilink_lab.py clinic 1      start clinic 1 (2 and 3 the same way)
    python medilink_lab.py portal        start the patient portal (optional)
    python medilink_lab.py check         test the link to the cloud node
    python medilink_lab.py reset 1       delete clinic 1's local data

Each clinic keeps its own database in this computer's user folder, so the kit
itself can stay read-only on the drive.
"""
from __future__ import annotations

import json
import os
import pathlib
import platform
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

KIT = pathlib.Path(__file__).resolve().parent
SETTINGS = KIT / "MediLink Lab Settings.txt"
APP = KIT / "app"
BACKEND = APP / "backend"
STATIC = APP / "static"

STAFF = [
    ("Doctor", "dr.tan@medilink.io", "Doctor@123"),
    ("Reception", "reception@medilink.io", "Recep@123"),
    ("Pharmacy", "pharmacy@medilink.io", "Pharm@123"),
]


def read_settings() -> dict:
    if not SETTINGS.exists():
        sys.exit(f"Settings file not found: {SETTINGS}")
    out = {}
    for line in SETTINGS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def data_root() -> pathlib.Path:
    if platform.system() == "Windows":
        base = pathlib.Path(os.environ.get("LOCALAPPDATA") or pathlib.Path.home())
    else:
        base = pathlib.Path.home() / "Library" / "Application Support" if platform.system() == "Darwin" else pathlib.Path.home()
    p = base / "MediLink-Lab"
    p.mkdir(parents=True, exist_ok=True)
    return p


def lan_addresses() -> list[str]:
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127."))


def clinic(cfg: dict, n: str) -> dict:
    key = f"CLINIC{n}"
    if f"{key}_ID" not in cfg:
        sys.exit(f"Clinic {n} is not defined in the settings file.")
    return {
        "id": cfg[f"{key}_ID"],
        "name": cfg.get(f"{key}_NAME", f"Clinic {n}"),
        "port": int(cfg.get(f"{key}_PORT", str(8000 + int(n)))),
        "address": cfg.get(f"{key}_ADDRESS", ""),
    }


def http_json(method: str, url: str, body: dict | None = None, token: str | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read() or b"{}")


def first_run_setup(c: dict, cfg: dict) -> None:
    base = f"http://127.0.0.1:{c['port']}/api"
    for _ in range(120):
        try:
            http_json("GET", f"{base}/health")
            break
        except Exception:
            time.sleep(0.5)
    else:
        print("  The clinic did not answer. Look at the messages above for the error.")
        return
    admin_email = f"admin@{c['id']}.medilink"
    admin_pw = cfg.get("ADMIN_PASSWORD", "Admin@123")
    try:
        status = http_json("GET", f"{base}/setup/status")
    except Exception:
        status = {}
    if status.get("needs_setup"):
        try:
            http_json("POST", f"{base}/setup", {
                "clinic_name": c["name"], "admin_name": f"Admin {c['name']}",
                "admin_email": admin_email, "admin_password": admin_pw,
                "clinic_address": cfg.get(f"CLINIC_ADDRESS_LINE_{c['id']}", "Melaka, Malaysia"),
                "clinic_phone": "06-000 0000",
            })
            tok = http_json("POST", f"{base}/auth/login", {"email": admin_email, "password": admin_pw})["token"]
            http_json("POST", f"{base}/seed", {}, tok)
            print("  First run: accounts and medicines created.")
        except urllib.error.HTTPError as e:
            print(f"  First-run setup failed ({e.code}): {e.read()[:200]!r}")
            return
    banner(c, admin_email, admin_pw)


def banner(c: dict, admin_email: str, admin_pw: str) -> None:
    ips = lan_addresses()
    line = "=" * 64
    print(f"\n{line}\n  MediLink  |  {c['name']}  is running\n{line}")
    print(f"  On this computer:   http://localhost:{c['port']}")
    for ip in ips:
        print(f"  From other devices: http://{ip}:{c['port']}")
    print(f"  Kiosk:              http://localhost:{c['port']}/kiosk")
    print("\n  Sign in")
    print(f"    Admin       {admin_email:<26} {admin_pw}")
    for role, email, pw in STAFF:
        print(f"    {role:<11} {email:<26} {pw}")
    print(f"\n  Keep this window open. Closing it stops {c['name']}.\n{line}\n")


def base_env(cfg: dict) -> dict:
    env = {
        "DEPLOYMENT_MODE": "networked",
        "JWT_SECRET": cfg["JWT_SECRET"],  # replaced per clinic in run_clinic
        "IC_ENCRYPTION_KEY": cfg["IC_ENCRYPTION_KEY"],
        "IC_INDEX_KEY": cfg["IC_INDEX_KEY"],
        "KIOSK_TOKEN": cfg.get("KIOSK_TOKEN", "demo-kiosk-token"),
        "ALLOW_SEED": "true",
        "IS_CLOUD_NODE": "false",
        "FRONTEND_DIST": str(STATIC),
        "GROQ_API_KEY": cfg.get("GROQ_API_KEY", ""),
        # The cloud tables are built by migrations 002-003; a clinic login has no DDL rights.
        "CLOUD_MANAGED_SCHEMA": "true",
    }
    url = cfg.get("CLOUD_DATABASE_URL", "")
    if url:
        env["CLOUD_DATABASE_URL"] = url
        env["CLOUD_SCHEMA"] = cfg.get("CLOUD_SCHEMA", "medilink")
    return env


def run_clinic(n: str) -> None:
    cfg = read_settings()
    c = clinic(cfg, n)
    d = data_root() / c["id"]
    (d / "uploads").mkdir(parents=True, exist_ok=True)
    env = base_env(cfg)
    # Each clinic signs its own sessions: a token from one clinic is useless at another.
    import hashlib
    env["JWT_SECRET"] = hashlib.sha256((cfg["JWT_SECRET"] + ":" + c["id"]).encode()).hexdigest()
    env.update({
        "FACILITY_ID": c["id"], "CLINIC_NAME": c["name"],
        "MEDILINK_DATA_DIR": str(d), "HARNOVA_DATA_DIR": str(d),
        "DATABASE_URL": "sqlite:///" + (d / "medilink.db").as_posix(),
        "UPLOAD_DIR": str(d / "uploads"),
        "MEDILINK_PORT": str(c["port"]), "HARNOVA_PORT": str(c["port"]),
    })
    os.environ.update(env)
    print(f"\nStarting {c['name']} on port {c['port']}  (data: {d})")
    print("Cloud node: " + ("configured" if env.get("CLOUD_DATABASE_URL") else
                            "NOT configured - this clinic runs on its own, without cross-clinic sharing"))
    threading.Thread(target=first_run_setup, args=(c, cfg), daemon=True).start()
    if cfg.get("OPEN_BROWSER", "yes").lower() != "no":
        threading.Timer(4.0, lambda: webbrowser.open(f"http://localhost:{c['port']}")).start()
    sys.path.insert(0, str(BACKEND))
    import uvicorn
    uvicorn.run("server:app", app_dir=str(BACKEND), host="0.0.0.0", port=c["port"], log_level="warning")


def run_portal() -> None:
    cfg = read_settings()
    urls = []
    for n in ("1", "2", "3"):
        if f"CLINIC{n}_ID" in cfg:
            c = clinic(cfg, n)
            host = c["address"] or "127.0.0.1"
            urls.append(f"http://{host}:{c['port']}")
    os.environ["FRONTEND_DIST"] = str(STATIC)
    for letter, u in zip("ABCD", urls):
        os.environ[f"CLINIC_{letter}_URL"] = u
    port = int(cfg.get("PORTAL_PORT", "8000"))
    print(f"\nPatient portal on port {port}, joining: {', '.join(urls)}")
    for ip in lan_addresses():
        print(f"  Patients open: http://{ip}:{port}")
    sys.path.insert(0, str(BACKEND))
    import uvicorn
    uvicorn.run("gateway:app", app_dir=str(BACKEND), host="0.0.0.0", port=port, log_level="warning")


def check() -> None:
    cfg = read_settings()
    url = cfg.get("CLOUD_DATABASE_URL", "")
    print("\nMediLink cloud check")
    if not url:
        print("  CLOUD_DATABASE_URL is empty in the settings file. Clinics will run on their own.")
        return
    from urllib.parse import urlparse
    u = urlparse(url)
    host, port = u.hostname, u.port or 5432
    print(f"  Cloud host: {host}:{port}")
    try:
        socket.getaddrinfo(host, port)
        print("  1. Name lookup ........ OK")
    except OSError as e:
        print(f"  1. Name lookup ........ FAILED ({e}). Is this computer online?")
        return
    try:
        socket.create_connection((host, port), timeout=8).close()
        print("  2. Network path ....... OK")
    except OSError as e:
        print(f"  2. Network path ....... FAILED ({e}).")
        print("     This network probably blocks port 5432. Try a phone hotspot.")
        return
    sys.path.insert(0, str(BACKEND))
    try:
        import asyncio
        import asyncpg

        async def probe():
            t0 = time.perf_counter()
            conn = await asyncpg.connect(url.split("?")[0], timeout=15, ssl="require")
            await conn.execute(f"SET search_path TO {cfg.get('CLOUD_SCHEMA', 'medilink')}")
            n = await conn.fetchval("select count(*) from facilities")
            await conn.close()
            return n, (time.perf_counter() - t0) * 1000
        n, ms = asyncio.run(probe())
        print(f"  3. Sign-in ............ OK ({ms:.0f} ms)")
        print(f"  4. MediLink schema .... OK ({n} clinic(s) registered in the cloud)")
        print("\n  The cloud node is reachable. Cross-clinic sharing will work.")
    except Exception as e:
        print(f"  3. Sign-in ............ FAILED: {e}")
        print("     Check the password in CLOUD_DATABASE_URL, and that the Supabase project is not paused.")


def reset(n: str) -> None:
    cfg = read_settings()
    c = clinic(cfg, n)
    d = data_root() / c["id"]
    import shutil
    if d.exists():
        shutil.rmtree(d)
        print(f"Deleted the local data of {c['name']} ({d}).")
    else:
        print(f"{c['name']} has no local data on this computer.")


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    cmd = args[0].lower()
    try:
        if cmd == "clinic" and len(args) > 1:
            run_clinic(args[1])
        elif cmd == "portal":
            run_portal()
        elif cmd == "check":
            check()
        elif cmd == "reset" and len(args) > 1:
            reset(args[1])
        elif cmd == "newkeys":
            print("JWT_SECRET=" + secrets.token_urlsafe(48))
            print("IC_INDEX_KEY=" + secrets.token_urlsafe(32))
            from cryptography.fernet import Fernet
            print("IC_ENCRYPTION_KEY=" + Fernet.generate_key().decode())
        else:
            sys.exit(__doc__)
    except KeyboardInterrupt:
        print("\nStopped.")

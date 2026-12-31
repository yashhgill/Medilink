"""Further Reliability and Security tests for PSM 2 Chapter 6 (guide Part 2, F.2 and F.3).

Each test starts its own clinic node on :8011 (so it can run beside measure.py)
against a cloud node database on :5433, and writes one JSON file per test.

  crash     EV6  Induced clinic node failure. With a visit every second, the
                 node process is killed (SIGKILL) and restarted. Measures the
                 recovery time (first failed request to first successful one)
                 and checks that every visit acknowledged before the kill is
                 still in the local database and reaches the cloud. 5 runs.
  restore   EV7  Backup and restore. Takes the nightly backup (sqlite3 online
                 backup API, as backup.sh does), destroys the clinic's data
                 folder, restores it into a fresh folder and starts the node.
                 Measures the recovery time objective and checks the restored
                 row counts. 3 runs.
  security  EV8  Authentication and authorisation. No token, a malformed token,
                 a token signed with the wrong key, an expired token, another
                 clinic's token, and lower roles calling higher-role routes.

    python pillar_tests.py crash|restore|security
"""
import asyncio, json, os, shutil, signal, sqlite3, subprocess, sys, time
from pathlib import Path
import asyncpg, httpx, jwt

HERE = Path(__file__).parent
ROOT = HERE.parent.parent
PORT = 8011
BASE = f"http://127.0.0.1:{PORT}"
SECRET = "pillar-secret-not-for-production-32chars!"
SUPER = "postgresql://postgres@127.0.0.1:5433"
OUT = Path(os.environ.get("OUT_DIR", HERE / "results" / "v2")); OUT.mkdir(parents=True, exist_ok=True)
K = {"X-Kiosk-Token": "demo-kiosk-token"}
DATA = Path("/tmp/pillar-node")


def env(data: Path, cloud_db: str | None, facility="melaka", secret=SECRET):
    e = dict(os.environ)
    e.update(DEPLOYMENT_MODE="networked", JWT_SECRET=secret,
             IC_ENCRYPTION_KEY="Ux3n2rW8kQ5vZ1pL7yT4bN6mJ9cH0sD2fG8aK4eR1oI=", IC_INDEX_KEY="pillar-index-key",
             KIOSK_TOKEN="demo-kiosk-token", ALLOW_SEED="true", IS_CLOUD_NODE="false",
             MEDILINK_DATA_DIR=str(data), HARNOVA_DATA_DIR=str(data), DATABASE_URL=f"sqlite:///{data}/medilink.db",
             UPLOAD_DIR=str(data / "uploads"), FACILITY_ID=facility, CLINIC_NAME="Klinik Melaka",
             CLOUD_DATABASE_URL=f"{SUPER}/{cloud_db}" if cloud_db else "")
    return e


def start(data: Path, cloud_db: str | None, port=PORT, **kw) -> subprocess.Popen:
    (data / "uploads").mkdir(parents=True, exist_ok=True)
    return subprocess.Popen([sys.executable, "-m", "uvicorn", "server:app", "--app-dir", str(ROOT / "backend"),
                             "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
                            env=env(data, cloud_db, **kw), stdout=subprocess.DEVNULL, stderr=open(f"/tmp/pillar-{port}.log", "a"))


def wait_up(base=BASE, timeout=60):
    t = time.time()
    while time.time() - t < timeout:
        try:
            if httpx.get(f"{base}/api/health", timeout=1).status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.05)
    return False


def first_setup(base=BASE):
    httpx.post(f"{base}/api/setup", json={"clinic_name": "Klinik Melaka", "admin_name": "Admin",
               "admin_email": "admin@melaka.medilink", "admin_password": "Admin@123"}, timeout=30)
    t = httpx.post(f"{base}/api/auth/login", json={"email": "admin@melaka.medilink", "password": "Admin@123"}).json()["token"]
    httpx.post(f"{base}/api/seed", headers={"Authorization": f"Bearer {t}"}, timeout=30)


async def fresh_cloud(name):
    con = await asyncpg.connect(f"{SUPER}/postgres")
    await con.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
    await con.execute(f"CREATE DATABASE {name}")
    await con.close()


def ic(i, run):
    return f"9{run % 10}0{(i % 9) + 1}{10 + (i % 18)}-14-{(run * 1000 + i) % 10000:04d}"


# ── EV6: induced node failure ────────────────────────────────────────────────
async def crash_run(run: int) -> dict:
    shutil.rmtree(DATA, ignore_errors=True)
    await fresh_cloud("pillarcloud")
    p = start(DATA, "pillarcloud"); assert wait_up(); first_setup()
    acked, log = [], []
    async with httpx.AsyncClient(base_url=BASE, timeout=15) as c:
        doc = {"Authorization": f"Bearer {(await c.post('/api/auth/login', json={'email': 'dr.tan@medilink.io', 'password': 'Doctor@123'})).json()['token']}"}
        # Two visits a second for 40 s; the node is killed 15 s in, in the middle of the traffic.
        t_end = time.time() + 40
        kill_at = time.time() + 15
        killed_at = None; back_at = None
        i = 0

        async def one(k):
            t0 = time.time()
            try:
                r = await c.post("/api/kiosk/register", headers=K, json={"name": f"Crash {run}-{k}", "ic_number": ic(k, run), "phone": "0120000000"})
                ok = r.status_code in (200, 201)
                st = r.status_code
                if ok:
                    acked.append(r.json()["patient"]["id"])
            except Exception as e:
                ok = False; st = type(e).__name__
            log.append({"t": t0, "ok": ok, "st": st, "ms": round((time.time() - t0) * 1000)})

        tasks = []
        while time.time() < t_end:
            i += 1
            tasks.append(asyncio.create_task(one(i)))
            if killed_at is None and time.time() >= kill_at:
                p.send_signal(signal.SIGKILL); p.wait(); killed_at = time.time()
                p = start(DATA, "pillarcloud")            # restarted at once, as a service manager would
                async def probe():
                    nonlocal back_at
                    while back_at is None:
                        try:
                            if (await c.get("/api/health", timeout=1)).status_code == 200:
                                back_at = time.time(); return
                        except Exception:
                            pass
                        await asyncio.sleep(0.02)
                tasks.append(asyncio.create_task(probe()))
            await asyncio.sleep(0.5)
        await asyncio.gather(*tasks, return_exceptions=True)
    # Recovery time: first failed request after the kill to the first successful one after it.
    recovery = (back_at - killed_at) if back_at else None
    con = sqlite3.connect(DATA / "medilink.db")
    local = {r[0] for r in con.execute("SELECT id FROM users WHERE role='patient'")}
    con.close()
    lost_local = len([a for a in acked if a not in local])
    cloud = await asyncpg.connect(f"{SUPER}/pillarcloud")
    t = time.time()
    while time.time() - t < 60:
        n = await cloud.fetchval("SELECT count(*) FROM users WHERE id = ANY($1::varchar[])", acked)
        if n == len(acked):
            break
        await asyncio.sleep(0.5)
    await cloud.close()
    p.terminate(); p.wait()
    return {"run": run, "visits_acknowledged": len(acked), "requests": len(log),
            "failed_requests": sum(not x["ok"] for x in log),
            "failed_pct": round(100 * sum(not x["ok"] for x in log) / max(1, len(log)), 1),
            "recovery_s": round(recovery, 2) if recovery is not None else None,
            "acknowledged_lost_locally": lost_local, "acknowledged_missing_in_cloud": len(acked) - n,
            "failed_before_kill": sum(1 for x in log if not x["ok"] and x["t"] < killed_at),
            "failed_after_recovery": sum(1 for x in log if not x["ok"] and back_at and x["t"] > back_at + 1),
            "failure_kinds": sorted({str(x["st"]) for x in log if not x["ok"]})}


# ── EV7: backup and restore ──────────────────────────────────────────────────
async def restore_run(run: int) -> dict:
    shutil.rmtree(DATA, ignore_errors=True)
    p = start(DATA, None); assert wait_up(); first_setup()
    async with httpx.AsyncClient(base_url=BASE, timeout=10) as c:
        for i in range(100):
            await c.post("/api/kiosk/register", headers=K, json={"name": f"Restore {run}-{i}", "ic_number": ic(i, run + 50), "phone": "0120000000"})
    src = sqlite3.connect(DATA / "medilink.db")
    counts = {t: src.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("users", "appointments", "pharmacy_inventory")}
    bdir = Path("/tmp/pillar-backups"); shutil.rmtree(bdir, ignore_errors=True); bdir.mkdir()
    dst = sqlite3.connect(bdir / "medilink-backup.db"); src.backup(dst); dst.close(); src.close()
    backup_at = time.time()
    # Disaster: the node stops and its data folder is lost.
    p.terminate(); p.wait()
    t0 = time.time()
    shutil.rmtree(DATA)
    # Restore into a fresh folder and start the node.
    (DATA / "uploads").mkdir(parents=True)
    shutil.copy(bdir / "medilink-backup.db", DATA / "medilink.db")
    p = start(DATA, None); up = wait_up()
    tok = httpx.post(f"{BASE}/api/auth/login", json={"email": "dr.tan@medilink.io", "password": "Doctor@123"}).json().get("token")
    rto = time.time() - t0
    chk = sqlite3.connect(DATA / "medilink.db")
    restored = {t: chk.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in counts}
    chk.close()
    p.terminate(); p.wait()
    return {"run": run, "rows_before": counts, "rows_restored": restored, "identical": counts == restored,
            "staff_can_sign_in": bool(tok and up), "rto_s": round(rto, 2),
            "rpo_note": "Data age equals the time since the last backup; the nightly timer runs at 02:30."}


# ── EV8: authentication and authorisation ────────────────────────────────────
async def security() -> dict:
    shutil.rmtree(DATA, ignore_errors=True)
    other = Path("/tmp/pillar-node-jasin"); shutil.rmtree(other, ignore_errors=True)
    p = start(DATA, None); assert wait_up(); first_setup()
    q = start(other, None, port=8012, facility="jasin", secret="a-different-clinic-secret-32-characters!!")
    assert wait_up("http://127.0.0.1:8012"); first_setup("http://127.0.0.1:8012")
    rows = []

    def row(case, expected, got, ok):
        rows.append({"case": case, "expected": expected, "got": got, "result": "Pass" if ok else "FAIL"})
        print(("PASS " if ok else "FAIL ") + case, got)

    async with httpx.AsyncClient(base_url=BASE, timeout=10) as c:
        tok = {}
        for role, email, pw in (("doctor", "dr.tan@medilink.io", "Doctor@123"), ("reception", "reception@medilink.io", "Recep@123"),
                                ("pharmacy", "pharmacy@medilink.io", "Pharm@123"), ("admin", "admin@melaka.medilink", "Admin@123")):
            tok[role] = (await c.post("/api/auth/login", json={"email": email, "password": pw})).json()["token"]
        other_tok = httpx.post("http://127.0.0.1:8012/api/auth/login", json={"email": "admin@melaka.medilink", "password": "Admin@123"}).json()["token"]
        payload = jwt.decode(tok["admin"], options={"verify_signature": False})
        forged = jwt.encode({**payload}, "wrong-key-wrong-key-wrong-key-wrong-key", algorithm="HS256")
        expired = jwt.encode({**payload, "exp": int(time.time()) - 3600}, SECRET, algorithm="HS256")
        target = "/api/admin/staff"
        cases = [("No credentials", None), ("Malformed token", "not-a-token"), ("Token signed with the wrong key", forged),
                 ("Expired token", expired), ("Valid token from another clinic", other_tok)]
        for name, t in cases:
            h = {"Authorization": f"Bearer {t}"} if t else {}
            r = await c.get(target, headers=h)
            row(f"Authentication: {name} -> {target}", "401 or 403", r.status_code, r.status_code in (401, 403))
        r = await c.post("/api/auth/login", json={"email": "admin@melaka.medilink", "password": "wrong"})
        row("Authentication: wrong password", "401", r.status_code, r.status_code == 401)
        r = await c.post("/api/kiosk/register", json={"name": "x", "ic_number": "900101-14-0001", "phone": "0"})
        row("Kiosk route without the kiosk device token", "401 or 403", r.status_code, r.status_code in (401, 403))
        # Authorisation: lower roles calling higher-role routes.
        authz = [("reception", "POST", "/api/records", {"patient_id": "x", "diagnosis": "x"}),
                 ("pharmacy", "POST", "/api/records", {"patient_id": "x", "diagnosis": "x"}),
                 ("reception", "GET", "/api/admin/staff", None), ("doctor", "GET", "/api/admin/staff", None),
                 ("pharmacy", "GET", "/api/admin/staff", None), ("doctor", "POST", "/api/admin/wipe", {"confirm": "WIPE"}),
                 ("reception", "POST", "/api/admin/wipe", {"confirm": "WIPE"})]
        for role, m, path, body in authz:
            r = await c.request(m, path, headers={"Authorization": f"Bearer {tok[role]}"}, json=body)
            row(f"Authorisation: {role} -> {m} {path}", "403", r.status_code, r.status_code == 403)
        r = await c.get(target, headers={"Authorization": f"Bearer {tok['admin']}"})
        row("Control: admin -> GET /api/admin/staff", "200", r.status_code, r.status_code == 200)
    p.terminate(); q.terminate(); p.wait(); q.wait()
    return {"rows": rows, "passed": sum(r["result"] == "Pass" for r in rows), "total": len(rows),
            "unauthorised_succeeded": sum(r["result"] == "FAIL" and not r["case"].startswith("Control") for r in rows)}


async def main():
    what = sys.argv[1]
    if what == "crash":
        runs = [await crash_run(r) for r in range(1, 6)]
        for r in runs: print(json.dumps(r))
        (OUT / "ev6-node-failure.json").write_text(json.dumps({"experiment": "EV6 induced clinic node failure", "runs": runs}, indent=2))
    elif what == "restore":
        runs = [await restore_run(r) for r in range(1, 4)]
        for r in runs: print(json.dumps(r))
        (OUT / "ev7-backup-restore.json").write_text(json.dumps({"experiment": "EV7 backup and restore", "runs": runs}, indent=2))
    elif what == "security":
        res = await security()
        (OUT / "ev8-auth.json").write_text(json.dumps(res, indent=2))
        print(f"{res['passed']}/{res['total']} passed")

asyncio.run(main())

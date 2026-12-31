"""Three-clinic deployment test (EV5), run against the lab kit.

Three clinic nodes, started by the lab kit's own launcher, share one cloud node
built from migrations 002-003 and connect to it as the least-privilege role
medilink_app. For each trial a new patient is seen at clinic 1, and then
arrives at clinic 3. The test measures and checks:

  - replication: time from clinic 1's local commit to the record existing on
    the cloud node;
  - discovery: clinic 3 learns that records exist at clinic 1, with no
    clinical detail, before consent;
  - consent: after the patient approves clinic 3's request in the patient
    portal, clinic 3 reads the record, and clinic 2, which was never granted
    consent, still cannot;
  - time from the patient's approval to clinic 3 reading the record.

    python three_clinic_test.py [trials]       (default 5)
Writes results/three_clinic.json.
"""
import asyncio, json, os, random, statistics, sys, time
from pathlib import Path
import asyncpg, httpx

C = [os.environ.get(f"CLINIC{n}", f"http://127.0.0.1:800{n}") for n in (1, 2, 3)]
SUPER = os.environ.get("CLOUD_SUPER", "postgresql://postgres@127.0.0.1:5433/labcloud")
K = {"X-Kiosk-Token": "demo-kiosk-token"}
OUT = Path(__file__).parent / "results"; OUT.mkdir(exist_ok=True)
TRIALS = int(sys.argv[1]) if len(sys.argv) > 1 else 5


async def login(c, email, pw):
    r = await c.post("/api/auth/login", json={"email": email, "password": pw})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['token']}"}


async def until(fn, timeout=60, step=0.05):
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        if await fn():
            return time.perf_counter() - t0
        await asyncio.sleep(step)
    return None


def new_ic():
    return f"{random.randint(70,99)}0{random.randint(1,9)}{random.randint(10,28)}-04-{random.randint(1000,9999)}"


async def trial(n, c1, c2, c3, sup):
    ic = new_ic(); name = f"Lab Trial {n}"
    d1 = await login(c1, "dr.tan@medilink.io", "Doctor@123")
    reg = (await c1.post("/api/kiosk/register", headers=K, json={"name": name, "ic_number": ic, "phone": "0123456789"})).json()
    chk = (await c1.post("/api/kiosk/checkin", headers=K, json={"ic_number": ic, "symptoms": "sakit dada"})).json()
    rec = (await c1.post("/api/records", headers=d1, json={
        "patient_id": reg["patient"]["id"], "appointment_id": (chk.get("appointment") or {}).get("id"),
        "diagnosis": "Stable angina", "allergies": "Penicillin"})).json()

    async def in_cloud():
        return await sup.fetchval("SELECT count(*) FROM medilink.medical_records WHERE id=$1", rec["id"]) == 1
    rep = await until(in_cloud)

    # Clinic 3: the same patient arrives.
    reg3 = (await c3.post("/api/kiosk/register", headers=K, json={"name": name, "ic_number": ic, "phone": "0123456789"})).json()
    pid3, code3 = reg3["patient"]["id"], reg3.get("activation_code")
    d3 = await login(c3, "dr.tan@medilink.io", "Doctor@123")
    hist = (await c3.get(f"/api/records/patient/{pid3}", headers=d3)).json()
    ext = [r for r in hist if r.get("external")]
    leaked = any("angina" in str(r.get("diagnosis")).lower() or "Penicillin" in str(r.get("allergies")) for r in ext)
    discovered = len(ext) >= 1 and not leaked

    # Clinic 3 asks; the patient approves in the portal.
    req = (await c3.post("/api/records/request-access", headers=d3, json={"patient_id": pid3})).json()
    act = await c3.post("/api/auth/activate", json={"ic_number": ic, "code": code3, "password": "Patient@12345"})
    ph = {"Authorization": f"Bearer {act.json()['token']}"}
    t_ok = time.perf_counter()
    ok = await c3.post("/api/consent/approve", headers=ph, json={"code": req["code"]})

    async def readable():
        h = (await c3.get(f"/api/records/patient/{pid3}", headers=d3)).json()
        return any(r.get("external") and "angina" in str(r.get("diagnosis")).lower() for r in h)
    to_read = await until(readable, timeout=60, step=0.1)

    # Clinic 2 never got consent.
    reg2 = (await c2.post("/api/kiosk/register", headers=K, json={"name": name, "ic_number": ic, "phone": "0123456789"})).json()
    d2 = await login(c2, "dr.tan@medilink.io", "Doctor@123")
    h2 = (await c2.get(f"/api/records/patient/{reg2['patient']['id']}", headers=d2)).json()
    c2_leak = any(r.get("external") and "angina" in str(r.get("diagnosis")).lower() for r in h2)

    return {
        "trial": n,
        "replication_ms": None if rep is None else round(rep * 1000, 1),
        "discovered_without_detail": discovered,
        "consent_approved": ok.status_code == 200,
        "approval_to_read_ms": None if to_read is None else round(to_read * 1000, 1),
        "clinic3_reads_after_consent": to_read is not None,
        "clinic2_without_consent_reads": c2_leak,
    }


async def main():
    sup = await asyncpg.connect(SUPER)
    async with httpx.AsyncClient(base_url=C[0], timeout=30) as c1, \
               httpx.AsyncClient(base_url=C[1], timeout=30) as c2, \
               httpx.AsyncClient(base_url=C[2], timeout=30) as c3:
        health = [(await c.get("/api/health")).json() for c in (c1, c2, c3)]
        results = []
        for n in range(1, TRIALS + 1):
            r = await trial(n, c1, c2, c3, sup)
            results.append(r)
            print(json.dumps(r))
    await sup.close()

    def stats(key):
        v = [r[key] for r in results if r[key] is not None]
        return {"n": len(v), "mean": round(statistics.mean(v), 1), "min": min(v), "max": max(v),
                "median": round(statistics.median(v), 1)} if v else None
    res = {
        "scenario": "EV5 three-clinic deployment",
        "clinics": [h.get("facility") for h in health],
        "trials": results,
        "replication_ms": stats("replication_ms"),
        "approval_to_read_ms": stats("approval_to_read_ms"),
        "all_checks_passed": all(r["discovered_without_detail"] and r["consent_approved"] and r["clinic3_reads_after_consent"]
                                 and not r["clinic2_without_consent_reads"] for r in results),
    }
    (OUT / "three_clinic.json").write_text(json.dumps(res, indent=2))
    print(json.dumps({k: res[k] for k in ("replication_ms", "approval_to_read_ms", "all_checks_passed")}, indent=1))

asyncio.run(main())

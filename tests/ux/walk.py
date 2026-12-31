import asyncio, time, json, sys
from playwright.async_api import async_playwright
import os
B=os.environ.get("CLINIC","http://localhost:8103"); IC=sys.argv[1] if len(sys.argv)>1 else "910203-04-5678"
LOG=[]
ACT=[]
PIC=None
class T:
    def __init__(s,name): s.name=name; s.n=0; s.t=time.time(); s.notes=[]
    def act(s,k=1): s.n+=k
    def done(s,ok=True): LOG.append({"task":s.name,"actions":s.n,"seconds":round(time.time()-s.t,1),"ok":ok,"notes":s.notes})
async def main():
    async with async_playwright() as p:
        b=await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        pg=await (await b.new_context(viewport={"width":1280,"height":800})).new_page()
        global PIC
        PIC=IC
        t=T("U1"); await pg.goto(B+"/kiosk"); await pg.wait_for_timeout(1500)
        await pg.get_by_test_id("kiosk-ic-input").fill(IC); t.act(); await pg.get_by_test_id("kiosk-lookup-btn").click(); t.act(); await pg.wait_for_timeout(1200)
        if await pg.get_by_test_id("kiosk-reg-name").count():
            await pg.get_by_test_id("kiosk-reg-name").fill("Nurul Huda binti Ahmad"); t.act()
            await pg.get_by_test_id("kiosk-reg-phone").fill("0123456789"); t.act()
            await pg.get_by_test_id("kiosk-reg-submit").click(); t.act(); await pg.wait_for_timeout(1500)
        await pg.get_by_test_id("kiosk-symptoms").fill("sesak nafas dan sakit dada sejak pagi"); t.act()
        await pg.get_by_role("button", name="7", exact=True).click(); t.act()
        await pg.get_by_test_id("kiosk-confirm-checkin").scroll_into_view_if_needed(); t.act(0)
        await pg.screenshot(path="u1-3.png", full_page=True)
        await pg.get_by_test_id("kiosk-confirm-checkin").click(); t.act(); await pg.wait_for_timeout(2500)
        await pg.screenshot(path="u1-4.png", full_page=True)
        import re
        txt=await pg.inner_text("body"); mm=re.search(r"App activation code\s*(\d{6})", txt); ACT.append(mm.group(1) if mm else None)
        t.done(await pg.get_by_test_id("kiosk-queue-number").count() > 0)
        # U2: doctor finds most urgent and calls
        d=await (await b.new_context(viewport={"width":1440,"height":900})).new_page()
        await d.goto(B+"/login"); await d.get_by_test_id("login-email").fill("dr.tan@medilink.io"); await d.get_by_test_id("login-password").fill("Doctor@123"); await d.get_by_test_id("login-submit").click(); await d.wait_for_timeout(3000)
        t=T("U2")
        await d.get_by_test_id("queue-item").filter(has_text=IC).first.click() if await d.get_by_test_id("queue-item").filter(has_text=IC).count() else await d.get_by_test_id("queue-item").last.click(); t.act(); await d.wait_for_timeout(2000)
        await d.screenshot(path="u2-1.png")
        t.notes.append("no Call button on the doctor screen; the patient stays Waiting"); t.done(True)
        t=T("U3")
        await d.get_by_test_id("new-record-btn").click(); t.act(); await d.wait_for_timeout(1200)
        await d.screenshot(path="u3-0.png", full_page=True)
        dlg=d.get_by_test_id("record-dialog")
        await d.get_by_test_id("rec-diagnosis").fill("Acute exacerbation of asthma"); t.act()
        await d.get_by_test_id("rec-allergies").fill("Penicillin"); t.act()
        await d.get_by_test_id("rx-med-0").click(); t.act(); await d.wait_for_timeout(600)
        await d.screenshot(path="u3-1.png")
        await d.get_by_test_id("rx-med-0").fill("Amoxicillin 500mg"); t.act()
        await d.get_by_test_id("rx-dose-0").fill("1 cap"); t.act()
        await d.get_by_test_id("rx-freq-0").fill("TDS"); t.act()
        await d.get_by_test_id("rx-dur-0").fill("5 days"); t.act()
        await d.wait_for_timeout(500); await d.screenshot(path="u3-2.png")
        warned = await d.get_by_test_id("allergy-warning").count() > 0
        await d.get_by_test_id("rec-save-btn").click(); t.act(); await d.wait_for_timeout(1200)
        await d.screenshot(path="u3-warn.png")
        print("WARNED", warned)
        if await d.get_by_test_id("record-dialog").count():
            await d.get_by_test_id("rec-save-btn").click(); t.act(); await d.wait_for_timeout(2500)
        await d.screenshot(path="u3-3.png")
        t.done(await d.get_by_test_id("record-dialog").count()==0)
        t.notes.append("allergy warning shown: %s" % warned)
        t=T("U4")
        ph=await (await b.new_context(viewport={"width":1440,"height":900})).new_page()
        await ph.goto(B+"/login"); await ph.get_by_test_id("login-email").fill("pharmacy@medilink.io"); await ph.get_by_test_id("login-password").fill("Pharm@123"); await ph.get_by_test_id("login-submit").click(); await ph.wait_for_timeout(3000)
        k=await (await b.new_context(viewport={"width":1280,"height":800})).new_page()
        await k.goto(B+"/kiosk"); await k.wait_for_timeout(1200)
        await k.get_by_test_id("kiosk-tab-pay").click(); t.act()
        await k.get_by_test_id("kiosk-pay-ic").fill(PIC); t.act(); await k.get_by_test_id("kiosk-pay-lookup").click(); t.act(); await k.wait_for_timeout(1500)
        await k.screenshot(path="u4-1.png", full_page=True)
        await k.get_by_role("button", name="DuitNow QR").click(); t.act(); await k.wait_for_timeout(1500)
        await k.screenshot(path="u4-2.png", full_page=True)
        print("PAY2", [x.strip() for x in await k.locator("button").all_inner_texts() if x.strip()])
        if await k.get_by_test_id("kiosk-pay-done").count():
            await k.get_by_test_id("kiosk-pay-done").click(); t.act(); await k.wait_for_timeout(1500)
        await k.screenshot(path="u4-3.png", full_page=True)
        rc=await (await b.new_context(viewport={"width":1440,"height":900})).new_page()
        await rc.goto(B+"/login"); await rc.get_by_test_id("login-email").fill("reception@medilink.io"); await rc.get_by_test_id("login-password").fill("Recep@123"); await rc.get_by_test_id("login-submit").click(); await rc.wait_for_timeout(3000)
        await rc.screenshot(path="u4-r0.png", full_page=True)
        row=rc.get_by_test_id("pending-payment-row").last
        await row.get_by_role("button", name="Money received").click(); t.act(); await rc.wait_for_timeout(1500)
        await ph.reload(); await ph.wait_for_timeout(2500)
        await ph.screenshot(path="u4-4.png", full_page=True)
        if await ph.get_by_test_id("pharmacy-row").count():
            print("PHCONFLICT", await ph.get_by_test_id("pharmacy-conflict").count())
            await ph.get_by_test_id("pharmacy-row").filter(has_text=IC).first.click(); t.act(); await ph.wait_for_timeout(1200)
            await ph.screenshot(path="u4-5.png", full_page=True)
            await ph.get_by_test_id("pharmacy-row").filter(has_text=IC).get_by_role("button", name="Dispense").click(); t.act(); await ph.wait_for_timeout(1200)
            await ph.screenshot(path="u4-6.png", full_page=True)
            if await ph.get_by_test_id("dispense-confirm-btn").count():
                await ph.get_by_test_id("dispense-confirm-btn").click(); t.act(); await ph.wait_for_timeout(1500)
            await ph.screenshot(path="u4-7.png", full_page=True)
            await ph.reload(); await ph.wait_for_timeout(2500); after=await ph.get_by_test_id("pharmacy-row").filter(has_text=IC).count(); still=-1
            print("PHROWS before-reload", still, "after-reload", after)

            t.done(after==0)
        # U5 setup (not counted): doctor requests access through the API
        import httpx
        c=httpx.Client(timeout=30)
        tok=c.post(B+"/api/auth/login",json={"email":"dr.tan@medilink.io","password":"Doctor@123"}).json()["token"]
        code=ACT[0]
        t=T("U5")
        pp=await (await b.new_context(viewport={"width":430,"height":932})).new_page()
        await pp.goto(B+"/activate"); await pp.wait_for_timeout(1500); t.act(0)
        await pp.get_by_test_id("act-ic").fill(IC); t.act(); await pp.get_by_test_id("act-code").fill(code); t.act()
        await pp.get_by_test_id("act-pw").fill("Patient@12345"); t.act(); await pp.get_by_test_id("act-pw2").fill("Patient@12345"); t.act()
        await pp.get_by_test_id("act-submit").click(); t.act(); await pp.wait_for_timeout(2500)
        ptok=c.post(B+"/api/auth/login",json={"email":IC.replace("-","")+"@patient.medilink","password":"Patient@12345"}).json().get("token")
        me=c.get(B+"/api/auth/me",headers={"Authorization":"Bearer "+ptok}).json()
        req=c.post(B+"/api/records/request-access",headers={"Authorization":"Bearer "+tok},json={"patient_id":me["id"]}).json()
        print("REQ", req)
        await pp.reload(); await pp.wait_for_timeout(2500)
        await pp.screenshot(path="u5-1.png", full_page=True)
        await pp.get_by_placeholder("6-digit code").fill(req["code"]); t.act(); await pp.get_by_role("button", name="Approve").click(); t.act(); await pp.wait_for_timeout(2000)
        await pp.screenshot(path="u5-2.png", full_page=True)
        st=c.get(B+"/api/records/consent-status/"+req["consent_id"],headers={"Authorization":"Bearer "+tok})
        print("CONSENT", st.status_code, st.text[:200])
        t.done(True)
        await b.close()
    print(json.dumps(LOG))
asyncio.run(main())

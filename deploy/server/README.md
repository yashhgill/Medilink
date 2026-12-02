# Always-on server (MediLink FYP edition or Pulih)

This runs a full Pulih clinic node on a small cloud server, so it keeps
working when your laptop is closed. Patients reach it over the internet.
Staff and the kiosk reach it over a private network.

```
 Patients' phones ──HTTPS──▶ Cloudflare ──tunnel (outbound only)──┐
                                                                   ▼
 Staff laptop, kiosk tablet ──Tailscale (private, encrypted)──▶  Server: Pulih clinic node
                                                                   │  SQLite (system of record)
                                                                   │  nightly backups
                                                                   └──write-behind sync──▶ Supabase cloud mirror
```

No port is open on the server except SSH. Pulih refuses staff sign-in and
the kiosk on the public address, so those only work over Tailscale.

## 1. Get a server (free)

Use **Oracle Cloud Always Free**, home region **Singapore**:

1. Sign up at cloud.oracle.com/free. It asks for a card, but Always Free resources aren't charged.
2. Go to **Compute → Instances → Create**.
   - Image: **Canonical Ubuntu 24.04**.
   - Shape: **Ampere VM.Standard.A1.Flex**, 2 OCPU and 12 GB. That's the whole Always Free allowance.
   - Boot volume: 50 GB.
   - Add your SSH public key.
3. If you get "Out of host capacity", try another availability domain or try again later.
4. **Upgrade the account to Pay As You Go.** Always Free resources stay free. A free-only account can have an "idle" instance reclaimed. A quiet clinic server looks idle, because it uses under 20% CPU, network and memory over 7 days.

Any Ubuntu 22.04 or 24.04 server works the same way. AWS has a Malaysia region (ap-southeast-5), which is better for PDPA, and new accounts get free credits.

## 2. Make a Cloudflare Tunnel

In the Cloudflare dashboard:

1. Go to **Zero Trust → Networks → Tunnels → Create a tunnel**.
2. Choose type **Cloudflared** and name it `pulih-server`.
3. Copy the token from the install command it shows you (the long string after `--token`).
4. Under **Public hostname**, add:
   - Subdomain `clinic`
   - Domain `harnova.my`
   - Service `HTTP` → `localhost:8001`

## 3. Install

SSH into the server.

**MediLink, for the final presentation** (branch `medilink-fyp`): the cloud mirror is set with the `medilink_app` connection string from Supabase. Go to **Connect → Session pooler** and put in the role's password.

```bash
curl -fsSL https://raw.githubusercontent.com/yashhgill/Medilink/medilink-fyp/deploy/server/install.sh -o install.sh
sudo BRANCH=medilink-fyp CLINIC_ID=melaka CLINIC_NAME="Klinik Melaka" PUBLIC_HOST=clinic.harnova.my \
     CF_TUNNEL_TOKEN='<tunnel token>' \
     CLOUD_DATABASE_URL='postgresql://medilink_app.<project-ref>:<password>@aws-0-ap-northeast-2.pooler.supabase.com:5432/postgres' \
     bash install.sh
sudo tailscale up        # open the link it prints and sign in
```

**Pulih** (branch `main`): leave out `BRANCH` and `CLOUD_DATABASE_URL`. The cloud key is pasted in the app instead (step 5).

The first install takes about 10 minutes, most of it building the interface.

## 4. First-run set-up

1. Install Tailscale on your laptop and sign in to the same account.
2. Open `http://<server name>:8001` and complete the set-up: clinic details and the administrator account.
3. Add staff accounts in Clinic settings.
4. On the kiosk tablet:
   - Install Tailscale.
   - Open `http://<server name>:8001/kiosk`.
   - Add it to the home screen.

## 5. Connect the cloud mirror (Pulih only)

1. In Supabase SQL editor, run:

   ```sql
   select medilink.issue_clinic_key('harnova', 'Klinik HarNova');
   ```

2. In Pulih, go to **Clinic settings → Cloud backup**, paste the `mlk1.` key and press **Connect**.

## Everyday

| Task | Command |
|---|---|
| Status | `systemctl status pulih` |
| Logs | `journalctl -u pulih -f` |
| Update to the latest code | `sudo pulih-update` (backs up first) |
| Back up now | `sudo pulih-backup` |
| Where things are | secrets `/etc/pulih/pulih.env`, data `/var/lib/pulih`, backups `/var/lib/pulih/backups` (14 days) |

Copy `/etc/pulih/pulih.env` somewhere safe, such as a password manager. Without
`IC_ENCRYPTION_KEY`, identity card numbers in the database can't be read.

## Before real patients

- **Privacy:** patient data is personal data under the PDPA. Get each patient's consent through the privacy notice in `04 IP and Legal`.
- **Location of data:** the Supabase mirror is in Seoul. Move it to Singapore, or keep the server and its data in Malaysia (AWS ap-southeast-5), and say where data is stored in the privacy notice.
- **Passwords:** use strong administrator and staff passwords. Staff sign-in only works over Tailscale.

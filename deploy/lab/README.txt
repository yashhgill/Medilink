MEDILINK LAB KIT
================

Runs MediLink on several computers at once, with nothing to install:
each computer is one clinic, and the clinics share records through the
cloud node, with the patient's consent.

    Computer 1 (lab PC)    ->  Clinic 1, Klinik Melaka      port 8001
    Computer 2 (lab PC)    ->  Clinic 2, Klinik Jasin       port 8002
    Your laptop            ->  Clinic 3, Klinik Alor Gajah  port 8003


BEFORE THE DAY (do this once, at home)
--------------------------------------
1. Open "MediLink Lab Settings.txt" and check CLOUD_DATABASE_URL holds the
   medilink_app connection string with its password.
2. Make sure the Supabase project is awake (open it in the Supabase
   dashboard; free projects pause after a week without use).
3. Double-click "Check Cloud" (Mac or Windows). All four lines must say OK.
4. Rehearse once: start Clinic 3 on your laptop and run the demo script.


ON EACH LAB PC
--------------
1. Copy this whole folder to the PC's Desktop (faster than running it from
   the drive, and the drive letter can't change underneath it).
2. Double-click  "Check Cloud (Windows).bat". If step 2 fails, the lab
   network is blocking the cloud: connect the PC to your phone's hotspot.
3. Double-click  "Start Clinic 1 (Windows).bat"  on the first PC,
                 "Start Clinic 2 (Windows).bat"  on the second.
   If Windows SmartScreen appears, choose "More info" then "Run anyway".
   If Windows Firewall asks, "Cancel" is fine: each clinic is used from its
   own PC, and clinics talk to each other only through the cloud.
4. The browser opens by itself. The window shows the sign-in accounts.
   Keep the black window open; closing it stops that clinic.

On your Mac: double-click "Start Clinic 3 (Mac).command".


SIGN-IN (same at every clinic)
------------------------------
    Admin        admin@<clinic id>.medilink   Admin@123
                 e.g. admin@melaka.medilink, admin@jasin.medilink,
                      admin@alorgajah.medilink
    Doctor       dr.tan@medilink.io           Doctor@123
    Reception    reception@medilink.io        Recep@123
    Pharmacy     pharmacy@medilink.io         Pharm@123
    Kiosk        http://localhost:<port>/kiosk  (no sign-in)


IF SOMETHING GOES WRONG
-----------------------
- "Address already in use": that clinic is already running on this PC.
- Start again from empty: run  runtime\windows\python.exe medilink_lab.py reset 1
  (or reset 2 / reset 3) from this folder.
- No internet at all: every clinic still works on its own. Only the
  cross-clinic lookup waits until the cloud is back, then catches up by
  itself. That is the point of the architecture.

Each clinic stores its data in the user folder of the PC it runs on
(%LOCALAPPDATA%\MediLink-Lab on Windows, ~/Library/Application Support/
MediLink-Lab on a Mac), never in this folder.

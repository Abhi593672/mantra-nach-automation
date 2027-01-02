# Mantra Capital – Collection Portal

> **Installing on a server?** Start with **SETUP.md** (packages, `.env`, database script, first sign-in).
> In the portal a NACH "run" is now shown as a **result**; the code and this README still say *run* in places.

> Before changing the code, read **CONVENTIONS.md** (layers, validation, security, how to add a screen, permission or notice, and the review checklist).

## First start (live version)
1. Start the app (see "Install and run" or "Deploy").
2. Before the first start, IT sets **FIRST_ADMIN_EMAIL** and **FIRST_ADMIN_PASSWORD** in the hosting secrets
   (see `.streamlit/secrets.toml.example`). On an empty database the portal creates that one Admin; nothing about it is in the code.
   Sign in with that email ID and starting password; you must set your own strong password straight away.
3. *Users, settings & log* → **Add a member**: name, email ID, a starting password and the role
   (**Accounts**, **Operations**, **Checker** or **Admin**). Share the starting password with the person yourself;
   they sign in with their email ID and must choose their own password at first sign-in.
   Older accounts made with a username keep working; give them an email ID under **Change a member**.
4. **Email notices (optional):** set **BREVO_API_KEY** and **MAIL_FROM** in the hosting secrets (Streamlit Cloud: App settings → Secrets;
   AWS: Secrets Manager / environment variables; the app reads the same names either way). In *Users, settings & log* → Settings → **Email notices**,
   put the portal link and click **Send a test email**. Checkers get "waiting for approval"; the maker gets "approved" / "sent back"; a new owner gets
   "handed to you". Admin can switch emails off; every email is in the log; a missing key or a Brevo error never stops the portal.
   For good delivery, the sender's domain (e.g. mantracapital.in) is authenticated in Brevo → Senders, Domains → Domains (DNS records added by IT).
5. Security built in: 5 wrong passwords lock an account (Admin resets it), 20 minutes idle signs out, every action is in the activity log.

**NACH flow:** *LAN master* → *New run*: upload the ICICI file(s) (SBL, SGL or both) → check → **Send for approval** →
*Approvals*: a Checker sees the full File 1 and **Approves**, **Sends back** (to fix) or **Rejects** (closed for good; the maker cannot decide) →
*Run details*: the maker downloads File 1, uploads it into AllCloud and **Marks it as uploaded** (only the maker can; Admin can hand a run over).
*All runs* lists every run (click a row to open it, with every file to download). A file already done shows a notice with **Open that run**.
Runs are named by product and collection date, e.g. **SBL · Collection 10-11-2026 · 217 rows**; output files are named
`NACH-SBL_10-11-2026_AllCloud-Upload_19-12-2026_2041.xlsx` (product, collection date, file, made on), with the run ID inside the file.

**File 1 empty** (e.g. every paid row has *LAN not found*): the run shows a box with where the rows went (LAN not found,
not paid, already in AllCloud) and why. The maker can **Send for review (no File 1)**; the Checker approves to confirm and
the run closes as *Checked, nothing for AllCloud* (no File 1, no upload step).

**Forgot password:** on the sign-in page, a 6-digit code is emailed (needs email set up); it works once for 5 minutes and also unlocks the account.
**UPI reconciliation** is hidden until Admin switches it on (Settings).

**Adding a member:** Admin enters name, email ID and role and clicks **Send invite**. The person gets an email link
(works once, for 24 hours), sets their own password and is signed in; that also confirms the email ID. Members show as
*Invited* / *Invite expired* until then, with **Resend invite** and **Cancel invite**; the Admin who invited is emailed when they
join. Without email, Admin can still set a starting password instead. The portal link must be set in Settings → Email notices.

**Email notices** (Admin → Settings → Email notices → *Which notices to send*, each can be switched off; invites and
password codes are always sent): run sent for approval → approvers · daily reminder for runs waiting over 24 h → approvers ·
already decided → the other approvers · approved / changes needed / rejected → the maker · run completed (uploaded to AllCloud)
→ the Checker who approved it and Admins · sent-back run discarded → that Checker · handed over → the new owner · member joined
→ the Admin who invited · role changed, password changed, 3 wrong passwords, account locked, access removed → the member
(locked and disabled also → Admins). The list is `NOTICES` in `engine/mail.py`; NACH emails are in `engine/nach/notify.py`,
account emails in `engine/members.py`. The starting-password option is offered only when email is off.

**Roles & permissions (Admin → Members, roles & settings):** Admin creates roles (e.g. Operations, Checker, Team Lead) and ticks
which screens and actions each role has; members get one role each. **Admin** is a fixed full-access role and one active Admin
always remains. The list of screens and actions is `engine/access.py` (CATALOG): a new screen or feature is one line there and
appears on the Roles page, off for every role until ticked. Whatever is ticked, the sender of a run cannot approve it and only its
maker marks it uploaded. Every role and member change is in the activity log.

One web app with two systems (pick in the sidebar):

- **NACH Collection Upload** – PRD **Section C** (see Part A below)
- **UPI Reconciliation** – PRD **Section B** (see Part B below)

---

# Part A – ICICI NACH Collection Upload

## A1. What it does

| PRD requirement | In the app |
|---|---|
| LAN – UMRN master (columns **LAN ID**, **UMRN Number** / Unique regi number, or the monthly EMI DUE file); rows appended in Excel order; **repeated rows kept**; nothing deleted | **LAN master** |
| For each LAN only the number in its **last** row is used; older numbers are not accepted | automatic |
| ICICI file: all 9 columns checked (upload stops and names a missing column); all rows kept | **New run** (one or more files; the product comes from the file name or is chosen) |
| Unique_Registration_Number (UMRN) → LAN exact match against the latest UMRN of each LAN. File 3 Matching Status: **LAN Not Found** (not in master / only an older UMRN), **UMRN Missing**, **More Than One LAN Found** | automatic |
| A row is **paid** only when **Reason Code = 00** and **Status = "Bill Payment Successful"**; if the two disagree the row is shown as "Check manually" and is not uploaded. Extra columns (e.g. a manual "Lan") are ignored | automatic |
| Paid row with invalid amount or date → flagged, not in File 1 | automatic |
| Transaction already in File 1 of an earlier run → left out automatically (shown as one line). Same Transaction ID twice in the file → Operations chooses **Include / Exclude** | **New run** |
| The same file uploaded again while its run is still open, or with nothing new for AllCloud → stopped with the run it was done in | **New run** |
| An empty File 1 cannot be sent for approval; a draft can be discarded with a reason | **New run** |
| The Checker sees the full File 1 (searchable) and can download a copy marked NOT APPROVED (it fails if uploaded into AllCloud) | **Approvals** |
| Processing summary (all 8 totals from the PRD) | shown on screen and saved |
| File 1 AllCloud upload (exact 17 columns, Ledger `ICICI Bank`, voucher `TPSL-DD-MM-YYYY-NACH5287-ICIC`, Received Date as a real date dd/mm/yyyy), File 2 ICICI + LAN ID (all rows), File 3 **Unmatched UMRN Report** (every row without a LAN, any status, with its Matching Status; headers only if none) | download buttons |
| Runs by collection date with who made, approved and uploaded each one and when, a timeline per run, every file, a ZIP of a period; find any transaction by LAN, Transaction ID, Reference ID, name or collection date; every download logged | **NACH home** |

## A2. Daily use

1. **First time:** *LAN master* → upload the month's **EMI DUE file**, or a master sheet with columns **LAN ID**, **UMRN Number** (an empty template can be downloaded there).
2. Each ICICI file: *New run* → upload (SBL, SGL or both) → **Check** → look at what is held back → tick → **Send for approval** →
   a Checker approves on *Approvals* → on *NACH home* open the run and download File 1. (Admin can switch approval off: then the button is **Create the files**.)
3. Upload **File 1** into AllCloud yourself, then press **Mark as uploaded to AllCloud** on the run.
4. If File 3 has rows: add the missing LAN – reference number rows on *LAN master*, then upload the **same** ICICI file again. The new run only puts the newly matched rows into File 1; rows already put into File 1 earlier are flagged as duplicates and excluded by default.

## A3. Test data

Create the dummy files with `python tools/make_nach_sample.py` (written to `sample_data/nach/`): a 2,034-row master (re-mandated LANs, repeated rows, one number on two LANs, one blank row), a 21-row next-month master, and a 77-row ICICI file in the real ICICI format with every case.
First run: 77 rows, 67 paid (code 00), 57 to AllCloud (₹1,95,850), 7 paid but LAN not found, 1 "Check manually" (Reason Code 00 but Status Failed), 2 bad amount/date, 1 duplicate excluded.
After adding the next-month rows and uploading the same file again, only the newly matched rows go to File 1; rows already in an earlier File 1 are excluded by default.

## A4. Agreed rules (from Mantra's real files)

- The ICICI file's **Unique_Registration_Number** is Mantra's reference number (not the 20-character NPCI UMRN); the master maps it to the LAN.
- Paid = **Reason Code 00** and **Status "Bill Payment Successful"** (codes 04, 21, 51, 68, 70 … are failed debits).
- Ledger Name `ICICI Bank`; voucher ends in `ICIC` as in the AllCloud template (set `NACH_VOUCHER_BANK = "ICICI"` to change).
- Received Date is a real Excel date shown dd/mm/yyyy; the voucher contains the date as DD-MM-YYYY text.
- ICICI dates may be text (`10-11-2026 00:00:00`) or real dates; both are read.

## A5. Code structure and tests

```
engine/nach/
  rules.py     every fixed value of the process document (columns, success rule, statuses, AllCloud template)
  store.py     database tables
  excel.py     reading / writing Excel and CSV
  master.py    step 2  LAN - UMRN master
  matching.py  steps 4-5 matching, success check, duplicates, summary (pure functions)
  outputs.py   File 1, File 2, File 3 (and the Checker's NOT APPROVED copy of File 1)
  runs.py      upload & check -> send for approval -> approve / send back -> mark as uploaded; hand over, discard
  archive.py   runs by date, their files, the ZIP of a period
  lookup.py    find a transaction by LAN, Transaction ID, Reference ID, name or collection date
screens/nach/  one file per screen; screens only show and ask, every rule is in engine/nach
tests/         one test per rule of the process document (made-up data only)
```

* `pytest` runs all tests (on a throw-away SQLite file; set `TEST_DATABASE_URL` to an **empty** PostgreSQL test database to run them on PostgreSQL too); `ruff check app.py ui.py screens engine/nach engine/db.py tests` checks code style.
  To run both on GitHub for every push, someone with GitHub workflow rights adds `.github/workflows/tests.yml` (kept outside the repo for now).
* Real files are checked **only on a PC**, never on GitHub or the test site:
  `python tools/check_nach_real_files.py MASTER.xlsx "NACH-SBL COLLECTION.xlsx" "NACH-SGL COLLECTION.xlsx"`
  (add `--emi` when the master is an EMI DUE file). If an ICICI file has the client's own "Lan" column, every row is
  compared with it and a row-by-row Excel report is written.

---

# Part B – UPI Collection Reconciliation

Matches every UPI credit of the bank statement with the payment screenshots agents post in the WhatsApp collection group,
finds the LAN, and makes the AllCloud file (FinancePayments). Hidden until Admin switches it on (Settings).

**Bank master and runs.** Every day the ICICI (and AU) statement is uploaded exactly as downloaded (*New reconciliation* →
**Bank statement**, Operations or Accounts). Its credits are added to the **bank master** (*UPI reconciliation → Bank master*):
each credit once (UPI credits by UTR), so an overlapping statement adds only the new credits and the same file twice is refused.
**Start reconciliation** makes a run with its own ID (`UR-YYYYMMDD-NNN`) that takes every **open** credit. Several runs a day are
allowed, but only one draft at a time; credits in an open run are locked to it. After approval each credit gets its outcome
(Uploaded to AllCloud, Already in LMS, Left out); an **exception goes back to open and comes into the next run by itself**, and after
30 days it is flagged "Old". A rejected or deleted run gives its credits back. The Bank master page filters by status, date, UTR,
LAN or run and downloads as Excel.

**Who does what**
- **Operations / Accounts:** upload the bank statement daily (Operations is emailed when new UPI credits arrive).
- **Operations:** clicks **Start reconciliation**; keeps the **Due Reports** (SBL `_BL`, SGL `_VL`) and the latest **LMS collection report** up to date; clicks
  **Download WhatsApp payments** (the portal's own WhatsApp Web bot reads the group for the dates, read only); **Match**; fixes the
  **Exceptions** (choose the LAN from the ranked suggestions, type it, or leave the credit out with a reason); **Send for approval**.
  After approval: download the AllCloud file, upload it, **Mark as uploaded**.
- **Checker:** *UPI approvals*: sees exactly what goes to AllCloud and every LAN chosen by hand; approves, sends back or rejects.
- **Admin:** *UPI reconciliation → WhatsApp link*: links the company number by QR (once), sets the group name(s), keep days.

**Matching rules** (`engine/upi/matching.py`, points in `engine/upi/rules.py`): a UTR already in LMS or already uploaded by the
portal → nothing to do. Screenshot ↔ credit by UTR (+ amount); a cut-off UTR only by amount + date + time when exactly one credit fits.
LAN from: the caption, the agent's LAN messages whose customer name is on the screenshot, payer memory (this UPI ID paid this LAN
before), mobile last 4 digits, the agent's own loans, amount = EMI. Message order alone never decides. Auto only when one active LAN
(in the Due Report) clearly wins and the screenshot is paid to M S Savani Financials, successful and dated within ±1 day; otherwise
an Exception. Every screenshot is read once; the same screenshot sent again is flagged. Screenshots are encrypted and deleted after 90 days.

**Outputs:** Matching File (every credit and screenshot with its result), AllCloud Upload File (FinancePayments: AssetNo as text,
amount #,##0.00, Received Date dd/mm/yyyy, Ledger ICICI Bank / AU Small Finance Bank, Voucher = Cheque No = `UPI/<UTR>/`, EMI, Bank, UPI),
Exception File.

**Try it with dummy data:** `python tools/make_upi_sample.py` writes Due Reports, an LMS report, a bank statement and a WhatsApp chat
ZIP to `sample_data/upi/` (upload the ZIP under *WhatsApp payments → chat export*).

**Code:** `engine/upi/` (readers, ocr, whatsapp + `wa_collect.js`, matching, outputs, master, runs, notify, agents, images, daily) and
`screens/upi/`; tables in the PostgreSQL schema `upi`. Tests: `tests/test_upi_*.py`.

## Project layout

```
app.py                  web app: sign-in, menu, Dashboard, routing
ui.py                   Mantra Capital look (brand colours, cards, banners, timeline)
screens/nach/           NACH screens                screens/upi/   UPI screens (+ UPI reconciliation → WhatsApp link)
screens/admin.py        Members, Roles & permissions, Settings, Activity log
engine/db.py            storage (SQLite or PostgreSQL), users, audit log, stored files
engine/nach/            NACH package (see A5)       engine/upi/    UPI package (see above)
tests/                  pytest, made-up data only
tools/                  make_nach_sample.py, make_upi_sample.py, check_nach_real_files.py
```

---

# Deploy (test online, then AWS)

The app keeps its data in **one database chosen by one setting**, `DATABASE_URL`:

| Where | Setting |
|---|---|
| One PC (testing) | leave it out → local file `data/recon.db` |
| Supabase / AWS RDS / office PostgreSQL | `DATABASE_URL` = the database connection link (format in `.streamlit/secrets.toml.example`) |

Tables are created automatically on first start. Output files are also saved in the database, so a cloud restart loses nothing.
Moving to another PostgreSQL later: back up and restore (`pg_dump` / `pg_restore`), then change `DATABASE_URL`.

**Streamlit Community Cloud (test):** share.streamlit.io → New app → this repo, branch `main`, file `app.py` →
Advanced settings → Secrets → paste the lines from `.streamlit/secrets.toml.example` with real values.
For Supabase use the **Session pooler** connection string (Project → Connect).
`packages.txt` installs the system libraries OCR needs. The UPI WhatsApp bot needs a server with Chromium (see SETUP.md 6a).

**Use dummy data only** on test hosting. Real customer files go only on Mantra-approved hosting (AWS Mumbai).

Sample files are not stored in git; create them with `python tools/make_nach_sample.py` and `python tools/make_sample_data.py`.
Put the Mantra logo at `engine/logo.png` (optional).

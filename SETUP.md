# Mantra Capital – Collection Portal: setup guide for the tech team

This ZIP has the **source code only**. Python packages are not included; you install them from `requirements.txt`.
Nothing with real values is included either: no `.env`, keys, passwords, customer files or database.

## 1. What you need

| | Version | Notes |
|---|---|---|
| Python | **3.12** (3.11–3.13 work) | |
| PostgreSQL | **14 or newer** | tested on PostgreSQL 16 and 17 |
| Tesseract OCR | any recent | **UPI side only** (reads payment screenshots). Linux: `sudo apt install tesseract-ocr`. Not needed for NACH. |
| Internet from the server | | `api.brevo.com` (email notices) and PyPI (to install packages) |

## 2. What is in the ZIP

| Path | What it is |
|---|---|
| `app.py` | starts the portal (`streamlit run app.py`) |
| `requirements.txt` | Python packages with exact versions |
| `requirements-dev.txt` | extra packages for tests and the style check |
| `.env.example` | every setting, empty. Copy to `.env` and fill in |
| `database/schema.sql` | PostgreSQL script: all 20 tables (empty) and the starting roles |
| `screens/` | the pages (sign-in, NACH, administration) |
| `engine/` | business rules, database, email, permissions (no screen code) |
| `ui.py` | shared look and components |
| `tests/` | 90 automatic tests (`pytest`) |
| `sample_data/`, `sample_outputs/` | made-up example files (no real customer data) for trying the portal |
| `tools/` | helper scripts (make sample files, check files from the command line) |
| `.streamlit/config.toml` | colours, upload limit (1000 MB) |
| `README.md`, `CONVENTIONS.md` | how the portal works; coding rules for anyone changing the code |
| `run_linux.sh`, `run_windows.bat` | one-click start for a single machine |

## 3. Set up (Linux server)

```bash
# 1. unzip and go into the folder
unzip mantra-collection-portal.zip && cd mantra-collection-portal

# 2. Python environment and packages
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 3. settings
cp .env.example .env
nano .env            # fill in DATABASE_URL, FIRST_ADMIN_EMAIL, FIRST_ADMIN_PASSWORD (and Brevo for email)
chmod 600 .env       # only the service user may read it

# 4. database: create an empty database, then run the script
createdb -h DB_HOST -U DB_USER mantra_portal          # or create it in your cloud console
psql "postgresql://DB_USER:DB_PASSWORD@DB_HOST:5432/mantra_portal" -f database/schema.sql

# 5. start
.venv/bin/streamlit run app.py --server.port 8501 --server.address 0.0.0.0
```

Open `http://SERVER:8501`. Windows: steps are the same with `.venv\Scripts\pip` and `.venv\Scripts\streamlit`
(or double-click `run_windows.bat` on a single PC).

**About the database script:** it is safe to run more than once (it never drops or overwrites anything). The portal also
creates any missing table by itself when it starts, so step 4 can be skipped, but running it first lets your DBA see and
own the schema. The database user needs rights to create tables (first start) and to read/write them.

## 4. First sign-in

1. On an empty database the portal creates **one Admin** from `FIRST_ADMIN_EMAIL` / `FIRST_ADMIN_PASSWORD`.
2. Sign in with that email ID and password. The portal asks for a new strong password straight away.
3. **Administration → Settings → Email notices:** put the portal's address (e.g. `https://collections.mantracapital.in`) and
   click **Send a test email**.
4. **Administration → Members → Add member:** invite the team (roles Operations, Checker, Accounts are already there;
   Admin is built in).
5. After the first sign-in you can delete `FIRST_ADMIN_PASSWORD` from `.env`.

## 5. Settings (`.env`)

| Name | Needed | What it is |
|---|---|---|
| `DATABASE_URL` | yes | `postgresql://USER:PASSWORD@HOST:PORT/DATABASE`. Empty = a local SQLite file (trial only) |
| `FIRST_ADMIN_EMAIL`, `FIRST_ADMIN_PASSWORD` | first start | the first Admin, used only while the database has no members |
| `BREVO_API_KEY`, `MAIL_FROM` | for email | Brevo API key and a sender verified in Brevo. Without them: no emails, no invites, no "forgot password" codes |
| `MAIL_FROM_NAME` | no | sender name (default "Mantra Collection Portal") |
| `NACH_VOUCHER_BANK` | no | voucher ending in File 1: `ICIC` (default) or `ICICI` |

The same names can also be set as normal environment variables (e.g. AWS Secrets Manager / ECS task settings);
a variable already set in the environment wins over `.env`.

## 6. Running it for real (recommended)

- **HTTPS:** put Nginx (or an AWS load balancer) in front, with a certificate. Streamlit needs WebSockets: in Nginx add
  `proxy_http_version 1.1; proxy_set_header Upgrade $http_upgrade; proxy_set_header Connection "upgrade";`
- **Keep it running:** a systemd service, for example `/etc/systemd/system/mantra-portal.service`:
  ```ini
  [Unit]
  Description=Mantra Collection Portal
  After=network.target

  [Service]
  User=mantra
  WorkingDirectory=/opt/mantra-collection-portal
  ExecStart=/opt/mantra-collection-portal/.venv/bin/streamlit run app.py --server.port 8501 --server.address 127.0.0.1
  Restart=always

  [Install]
  WantedBy=multi-user.target
  ```
  then `sudo systemctl enable --now mantra-portal`.
- **Backups:** everything (members, results, LAN master, uploaded and generated files, activity log) is in PostgreSQL.
  Back up the database daily; the server folder holds no data that matters.
- **Database connections:** the portal keeps a small pool (up to 4 idle connections). With a connection pooler
  (e.g. PgBouncer / Supabase) use its transaction mode port.
- **Data location:** customer data must stay on Mantra-approved infrastructure (AWS Mumbai).

## 7. Tests (optional)

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest                                   # 90 tests, on a temporary SQLite database
TEST_DATABASE_URL="postgresql://USER:PASSWORD@HOST:5432/EMPTY_TEST_DB" .venv/bin/pytest   # same tests on PostgreSQL
```
⚠️ `TEST_DATABASE_URL` must be a **separate, empty test database**. The tests wipe it completely (`DROP SCHEMA public`)
before each test. **Never point it at the real portal database.**

## 8. Updating later

Replace the code folder (keep `.env`), run `pip install -r requirements.txt` again, restart the service.
The portal adds any new tables or columns itself when it starts; existing data is never removed.

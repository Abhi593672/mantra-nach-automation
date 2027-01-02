-- Mantra Capital - Collection Portal: PostgreSQL database script
-- Creates every table the portal uses (empty) and the starting roles. PostgreSQL 14 or newer.
-- Safe to run more than once: existing tables and roles are left as they are.
-- Run:  psql "$DATABASE_URL" -f database/schema.sql
-- (The portal also creates any missing table by itself when it starts, so this script is optional.)
-- The first Admin is NOT created here: set FIRST_ADMIN_EMAIL and FIRST_ADMIN_PASSWORD in .env and start the portal.

BEGIN;

-- ============ Sign-in, members, roles and settings

-- portal members (passwords are stored only as salted PBKDF2 hashes)
CREATE TABLE IF NOT EXISTS users (
  username TEXT PRIMARY KEY,
  pw_hash TEXT,
  salt TEXT,
  role TEXT,
  active INTEGER DEFAULT 1,
  created_at TEXT,
  full_name TEXT,
  must_change INTEGER DEFAULT 0,
  failed INTEGER DEFAULT 0,
  last_login TEXT,
  email TEXT
);

-- roles and their permissions (JSON list)
CREATE TABLE IF NOT EXISTS roles (
  name TEXT PRIMARY KEY,
  description TEXT,
  perms TEXT,
  updated_by TEXT,
  updated_at TEXT
);

-- Admin settings (key/value)
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT,
  by_user TEXT,
  at TEXT
);

-- "stay signed in" keys (hashed)
CREATE TABLE IF NOT EXISTS login_keys (
  key_hash TEXT PRIMARY KEY,
  username TEXT,
  created DOUBLE PRECISION,
  last_seen DOUBLE PRECISION,
  page TEXT
);

-- invite links (hashed)
CREATE TABLE IF NOT EXISTS invites (
  username TEXT,
  token_hash TEXT,
  created DOUBLE PRECISION,
  used INTEGER DEFAULT 0,
  by_user TEXT
);

-- forgot-password codes (hashed)
CREATE TABLE IF NOT EXISTS reset_codes (
  username TEXT,
  code_hash TEXT,
  created DOUBLE PRECISION,
  tries INTEGER DEFAULT 0,
  used INTEGER DEFAULT 0
);

-- activity log: every action, who and when
CREATE TABLE IF NOT EXISTS audit (
  at TEXT,
  username TEXT,
  session_id TEXT,
  action TEXT,
  detail TEXT
);

-- uploaded and generated files, kept in the database
CREATE TABLE IF NOT EXISTS stored_files (
  path TEXT PRIMARY KEY,
  data BYTEA,
  at TEXT
);

-- ============ ICICI NACH collection upload

-- LAN ID <-> Reference ID (UMRN) master, append-only
CREATE TABLE IF NOT EXISTS nach_master (
  seq BIGSERIAL PRIMARY KEY,
  lan TEXT,
  umrn TEXT,
  batch TEXT,
  file TEXT,
  by_user TEXT,
  at TEXT
);

-- each master upload
CREATE TABLE IF NOT EXISTS nach_batches (
  id TEXT PRIMARY KEY,
  file TEXT,
  by_user TEXT,
  at TEXT,
  added INTEGER,
  skipped INTEGER,
  notes TEXT,
  source TEXT,
  rows_read INTEGER,
  known INTEGER,
  conflicts INTEGER
);

-- master rows whose LAN differs from the file
CREATE TABLE IF NOT EXISTS nach_conflicts (
  batch TEXT,
  ref TEXT,
  lan_master TEXT,
  lan_file TEXT,
  at TEXT
);

-- each ICICI file result (draft, waiting, approved, ...)
CREATE TABLE IF NOT EXISTS nach_runs (
  id TEXT PRIMARY KEY,
  at TEXT,
  by_user TEXT,
  bank_file TEXT,
  stored TEXT,
  status TEXT,
  rows TEXT,
  summary TEXT,
  decisions TEXT,
  files TEXT,
  done_at TEXT,
  product TEXT,
  maker TEXT,
  checker TEXT,
  approved_at TEXT,
  comment TEXT,
  uploaded_by TEXT,
  uploaded_at TEXT,
  f1_dl INTEGER DEFAULT 0,
  owner TEXT,
  closed_by TEXT,
  closed_at TEXT,
  fingerprint TEXT,
  coll_from TEXT,
  coll_to TEXT,
  n_rows INTEGER
);

-- transactions already sent to AllCloud (stops double upload)
CREATE TABLE IF NOT EXISTS nach_uploaded (
  txn_id TEXT,
  run_id TEXT,
  lan TEXT,
  amount DOUBLE PRECISION,
  date TEXT,
  at TEXT
);

-- ============ UPI reconciliation (first version, no longer used; kept so older databases stay as they were)

-- UPI reconciliation sessions
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY,
  created_at TEXT,
  created_by TEXT,
  status TEXT,
  bank_file TEXT,
  bank_by TEXT,
  bank_at TEXT,
  bank_period TEXT,
  ac_file TEXT,
  ac_by TEXT,
  ac_at TEXT,
  wa_start TEXT,
  wa_end TEXT,
  wa_source TEXT,
  wa_by TEXT,
  wa_at TEXT,
  wa_summary TEXT,
  match_by TEXT,
  match_start TEXT,
  match_end TEXT,
  summary TEXT,
  error TEXT,
  restarts TEXT DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS bank_rows (
  session_id TEXT,
  row_no INTEGER,
  value_date TEXT,
  txn_date TEXT,
  remarks TEXT,
  debit DOUBLE PRECISION,
  credit DOUBLE PRECISION,
  classification TEXT,
  utr TEXT,
  mode TEXT
);

CREATE TABLE IF NOT EXISTS ac_rows (
  session_id TEXT,
  row_no INTEGER,
  lan TEXT,
  date TEXT,
  amount DOUBLE PRECISION,
  utr TEXT,
  mode TEXT,
  raw TEXT
);

CREATE TABLE IF NOT EXISTS wa_messages (
  session_id TEXT,
  seq INTEGER,
  msg_ref TEXT,
  sender TEXT,
  ts TEXT,
  text TEXT,
  attachment TEXT
);

CREATE TABLE IF NOT EXISTS wa_images (
  session_id TEXT,
  img_id TEXT,
  seq INTEGER,
  msg_ref TEXT,
  sender TEXT,
  ts TEXT,
  filename TEXT,
  path TEXT,
  sha256 TEXT,
  caption TEXT,
  lan_raw TEXT,
  lan_id TEXT,
  lan_source_ref TEXT,
  pairing TEXT,
  download_error TEXT,
  dup_flag TEXT,
  dup_of TEXT,
  ocr_text TEXT,
  utr_raw TEXT,
  utr TEXT,
  amount_raw TEXT,
  amount DOUBLE PRECISION,
  date_raw TEXT,
  pay_date TEXT,
  time_raw TEXT,
  status_raw TEXT,
  pay_status TEXT,
  ocr_result TEXT
);

CREATE TABLE IF NOT EXISTS processed_refs (
  key TEXT PRIMARY KEY,
  session_id TEXT,
  at TEXT
);

CREATE TABLE IF NOT EXISTS upload_history (
  utr TEXT PRIMARY KEY,
  lan TEXT,
  amount DOUBLE PRECISION,
  session_id TEXT,
  at TEXT
);

-- ============ UPI reconciliation (schema upi; the older public tables above are no longer used)

CREATE SCHEMA IF NOT EXISTS upi;

-- one UPI result: its credits with their results (JSON), status, maker and checker
CREATE TABLE IF NOT EXISTS upi.runs (
  id TEXT PRIMARY KEY,
  at TEXT,
  by_user TEXT,
  status TEXT,
  maker TEXT,
  owner TEXT,
  checker TEXT,
  approved_at TEXT,
  comment TEXT,
  period_from TEXT,
  period_to TEXT,
  rows TEXT,
  shots TEXT,
  summary TEXT,
  decisions TEXT,
  ckeys TEXT,
  files TEXT,
  matched_at TEXT,
  matched_by TEXT,
  f1_dl INTEGER DEFAULT 0,
  uploaded_by TEXT,
  uploaded_at TEXT,
  closed_by TEXT,
  closed_at TEXT
);

-- bank statements uploaded to the bank master (the file itself is in stored_files)
CREATE TABLE IF NOT EXISTS upi.bank_files (
  id TEXT PRIMARY KEY,
  run_id TEXT,
  bank TEXT,
  file TEXT,
  stored TEXT,
  fingerprint TEXT,
  by_user TEXT,
  at TEXT,
  n_rows INTEGER,
  n_upi INTEGER,
  period_from TEXT,
  period_to TEXT
);

-- Detailed Due Reports and LMS collection reports (the newest Due Report per product is used)
CREATE TABLE IF NOT EXISTS upi.ref_files (
  id TEXT PRIMARY KEY,
  kind TEXT,
  file TEXT,
  stored TEXT,
  fingerprint TEXT,
  by_user TEXT,
  at TEXT,
  n_rows INTEGER,
  period_from TEXT,
  period_to TEXT
);

-- WhatsApp messages read from the collection group(s)
CREATE TABLE IF NOT EXISTS upi.wa_messages (
  msg_id TEXT PRIMARY KEY,
  grp TEXT,
  ts TEXT,
  sender TEXT,
  from_me INTEGER,
  text TEXT,
  n_images INTEGER,
  source TEXT,
  fetched_by TEXT,
  fetched_at TEXT
);

-- payment screenshots (encrypted with SCREENSHOT_KEY) and what OCR read; the image is removed after the keep period
CREATE TABLE IF NOT EXISTS upi.wa_images (
  img_id TEXT PRIMARY KEY,
  msg_id TEXT,
  grp TEXT,
  ts TEXT,
  sender TEXT,
  caption TEXT,
  sha256 TEXT,
  data BYTEA,
  enc INTEGER DEFAULT 0,
  ocr TEXT,
  fetched_at TEXT,
  deleted_at TEXT
);

-- payer memory: which LAN each UPI ID paid (from LMS and approved results)
CREATE TABLE IF NOT EXISTS upi.payer_seen (
  utr TEXT PRIMARY KEY,
  vpa TEXT,
  lan TEXT,
  source TEXT,
  at TEXT
);

-- every UTR sent to AllCloud by the portal (never sent twice)
CREATE TABLE IF NOT EXISTS upi.uploaded (
  utr TEXT PRIMARY KEY,
  run_id TEXT,
  lan TEXT,
  amount DOUBLE PRECISION,
  date TEXT,
  at TEXT
);

-- WhatsApp sender -> Collection Executive
CREATE TABLE IF NOT EXISTS upi.agents (
  phone TEXT PRIMARY KEY,
  name TEXT,
  executive TEXT,
  by_user TEXT,
  at TEXT
);

-- the bank master: every credit of every statement once (UPI credits keyed by UTR), its status and its last run
CREATE TABLE IF NOT EXISTS upi.credits (
  ckey TEXT PRIMARY KEY,
  bank TEXT,
  date TEXT,
  time TEXT,
  amount REAL,
  remark TEXT,
  ref TEXT,
  kind TEXT,
  utr TEXT,
  vpa TEXT,
  payer TEXT,
  last4 TEXT,
  ops_lan TEXT,
  file_id TEXT,
  added_by TEXT,
  added_at TEXT,
  status TEXT,
  run_id TEXT,
  runs INTEGER DEFAULT 0,
  result TEXT,
  lan TEXT,
  note TEXT,
  updated_at TEXT
);

-- WhatsApp tasks (link, download, daily check) and how they ended
CREATE TABLE IF NOT EXISTS upi.wa_jobs (
  id TEXT PRIMARY KEY,
  kind TEXT,
  by_user TEXT,
  at TEXT,
  status TEXT,
  detail TEXT,
  finished_at TEXT
);

-- ============ Starting roles (Admin is built into the portal and always has every permission)

INSERT INTO roles (name, description, perms, updated_by, updated_at)
VALUES ('Accounts', 'Sees NACH results; uploads bank statements for UPI.',
  '["nach.home.view", "nach.runs.view", "nach.files.download", "nach.zip.download", "upi.home.view", "upi.runs.view", "upi.files.download", "upi.bank"]',
  'system', to_char(now(), 'YYYY-MM-DD HH24:MI:SS'))
ON CONFLICT (name) DO NOTHING;

INSERT INTO roles (name, description, perms, updated_by, updated_at)
VALUES ('Checker', 'Checks and approves NACH results.',
  '["nach.home.view", "nach.runs.view", "nach.files.download", "nach.zip.download", "nach.approvals.view", "nach.run.approve", "nach.run.send_back", "nach.run.reject", "upi.home.view", "upi.runs.view", "upi.files.download", "upi.approvals.view", "upi.run.approve", "upi.run.send_back", "upi.run.reject", "upi.agents.view"]',
  'system', to_char(now(), 'YYYY-MM-DD HH24:MI:SS'))
ON CONFLICT (name) DO NOTHING;

INSERT INTO roles (name, description, perms, updated_by, updated_at)
VALUES ('Operations', 'Prepares NACH results and marks them uploaded to AllCloud.',
  '["nach.home.view", "nach.runs.view", "nach.files.download", "nach.zip.download", "nach.new.view", "nach.run.create", "nach.run.send", "nach.run.mark_uploaded", "nach.master.view", "nach.master.edit", "upi.home.view", "upi.runs.view", "upi.files.download", "upi.bank", "upi.inputs", "upi.whatsapp", "upi.run.create", "upi.agents.view", "upi.agents.edit"]',
  'system', to_char(now(), 'YYYY-MM-DD HH24:MI:SS'))
ON CONFLICT (name) DO NOTHING;

-- tells the portal the starting roles are in place (roles Admin deletes later stay deleted)
INSERT INTO settings (key, value, by_user, at) VALUES ('roles_seeded', '1', 'system', to_char(now(), 'YYYY-MM-DD HH24:MI:SS'))
ON CONFLICT (key) DO NOTHING;
INSERT INTO settings (key, value, by_user, at) VALUES ('upi_roles_seeded', '2', 'system', to_char(now(), 'YYYY-MM-DD HH24:MI:SS'))
ON CONFLICT (key) DO NOTHING;

COMMIT;

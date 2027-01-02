"""Database tables and folders of the UPI reconciliation.

All UPI tables live in their own schema `upi` (PostgreSQL: a schema in the same database; local SQLite: a second
file attached as `upi`, see db.conn). The shared tables (users, roles, settings, audit, stored_files) are reused;
NACH tables are never touched.
"""

from __future__ import annotations

import os
from datetime import datetime

from .. import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS upi.runs(id TEXT PRIMARY KEY, at TEXT, by_user TEXT, status TEXT, maker TEXT, owner TEXT,
  checker TEXT, approved_at TEXT, comment TEXT, period_from TEXT, period_to TEXT, rows TEXT, shots TEXT, summary TEXT,
  decisions TEXT, ckeys TEXT, files TEXT, matched_at TEXT, matched_by TEXT, f1_dl INTEGER DEFAULT 0, uploaded_by TEXT, uploaded_at TEXT,
  closed_by TEXT, closed_at TEXT);
CREATE TABLE IF NOT EXISTS upi.bank_files(id TEXT PRIMARY KEY, run_id TEXT, bank TEXT, file TEXT, stored TEXT,
  fingerprint TEXT, by_user TEXT, at TEXT, n_rows INTEGER, n_upi INTEGER, period_from TEXT, period_to TEXT);
CREATE TABLE IF NOT EXISTS upi.ref_files(id TEXT PRIMARY KEY, kind TEXT, file TEXT, stored TEXT, fingerprint TEXT,
  by_user TEXT, at TEXT, n_rows INTEGER, period_from TEXT, period_to TEXT);
CREATE TABLE IF NOT EXISTS upi.wa_messages(msg_id TEXT PRIMARY KEY, grp TEXT, ts TEXT, sender TEXT, from_me INTEGER,
  text TEXT, n_images INTEGER, source TEXT, fetched_by TEXT, fetched_at TEXT);
CREATE TABLE IF NOT EXISTS upi.wa_images(img_id TEXT PRIMARY KEY, msg_id TEXT, grp TEXT, ts TEXT, sender TEXT,
  caption TEXT, sha256 TEXT, data BLOB, enc INTEGER DEFAULT 0, ocr TEXT, fetched_at TEXT, deleted_at TEXT);
CREATE TABLE IF NOT EXISTS upi.payer_seen(utr TEXT PRIMARY KEY, vpa TEXT, lan TEXT, source TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS upi.uploaded(utr TEXT PRIMARY KEY, run_id TEXT, lan TEXT, amount REAL, date TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS upi.agents(phone TEXT PRIMARY KEY, name TEXT, executive TEXT, by_user TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS upi.credits(ckey TEXT PRIMARY KEY, bank TEXT, date TEXT, time TEXT, amount REAL, remark TEXT,
  ref TEXT, kind TEXT, utr TEXT, vpa TEXT, payer TEXT, last4 TEXT, ops_lan TEXT, file_id TEXT, added_by TEXT, added_at TEXT,
  status TEXT, run_id TEXT, runs INTEGER DEFAULT 0, result TEXT, lan TEXT, note TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS upi.wa_jobs(id TEXT PRIMARY KEY, kind TEXT, by_user TEXT, at TEXT, status TEXT, detail TEXT,
  finished_at TEXT)
"""

_ready = False


def init() -> None:
    """Create the schema and tables once per process."""
    global _ready
    if _ready:
        return
    db.init()
    with db.conn() as c:
        if db.PG:
            c.execute('CREATE SCHEMA IF NOT EXISTS upi')
        c.executescript(SCHEMA)
    _add_column('upi.runs', 'ckeys', 'TEXT')        # databases made before the bank master
    _ready = True


def _add_column(table: str, col: str, kind: str) -> None:
    try:
        with db.conn() as c:
            if db.PG:
                c.execute(f'ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {kind}')
            else:
                schema, name = table.split('.')
                if col not in [r[1] for r in c.execute(f'PRAGMA {schema}.table_info({name})').fetchall()]:
                    c.execute(f'ALTER TABLE {table} ADD COLUMN {col} {kind}')
    except Exception:
        pass


def folder(*parts: str) -> str:
    d = os.path.join(db.BASE, 'upi', *parts)
    os.makedirs(d, exist_ok=True)
    return d


def next_id(prefix: str, table: str) -> str:
    """Readable ids such as UR-20261231-001 (one sequence per day and prefix)."""
    day = datetime.now().strftime('%Y%m%d')
    n = len(db.rows(f'SELECT id FROM {table} WHERE id LIKE ?', (f'{prefix}-{day}-%',))) + 1
    return f'{prefix}-{day}-{n:03d}'

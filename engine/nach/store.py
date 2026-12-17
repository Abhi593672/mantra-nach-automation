"""Database tables and folders of the NACH automation."""

from __future__ import annotations

import os
from datetime import datetime

from .. import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS nach_master(seq INTEGER PRIMARY KEY AUTOINCREMENT, lan TEXT, umrn TEXT, batch TEXT, file TEXT, by_user TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS nach_batches(id TEXT PRIMARY KEY, file TEXT, by_user TEXT, at TEXT, added INTEGER, skipped INTEGER, notes TEXT);
CREATE TABLE IF NOT EXISTS nach_runs(id TEXT PRIMARY KEY, at TEXT, by_user TEXT, bank_file TEXT, stored TEXT, status TEXT,
  rows TEXT, summary TEXT, decisions TEXT, files TEXT, done_at TEXT);
CREATE TABLE IF NOT EXISTS nach_uploaded(txn_id TEXT, run_id TEXT, lan TEXT, amount REAL, date TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS nach_conflicts(batch TEXT, ref TEXT, lan_master TEXT, lan_file TEXT, at TEXT);
"""

_ready = False


def init() -> None:
    """Create the tables once per process (and add columns introduced by later versions)."""
    global _ready
    if _ready:
        return
    db.init()
    with db.conn() as c:
        c.executescript(SCHEMA)
    db.add_columns(
        'nach_runs',
        [
            ('product', 'TEXT'),
            ('maker', 'TEXT'),
            ('checker', 'TEXT'),
            ('approved_at', 'TEXT'),
            ('comment', 'TEXT'),
            ('uploaded_by', 'TEXT'),
            ('uploaded_at', 'TEXT'),
            ('f1_dl', 'INTEGER DEFAULT 0'),
            ('owner', 'TEXT'),          # who must mark it as uploaded (the maker, or whom Admin handed it to)
            ('closed_by', 'TEXT'),      # who discarded a draft
            ('closed_at', 'TEXT'),
        ],
    )
    db.add_columns('nach_batches', [('source', 'TEXT'), ('rows_read', 'INTEGER'), ('known', 'INTEGER'), ('conflicts', 'INTEGER')])
    _ready = True


def folder(*parts: str) -> str:
    d = os.path.join(db.BASE, 'nach', *parts)
    os.makedirs(d, exist_ok=True)
    return d


def next_id(prefix: str, table: str) -> str:
    """Readable ids such as NR-20261209-001 (one sequence per day)."""
    day = datetime.now().strftime('%Y%m%d')
    n = len(db.rows(f'SELECT id FROM {table} WHERE id LIKE ?', (f'{prefix}-{day}-%',))) + 1
    return f'{prefix}-{day}-{n:03d}'

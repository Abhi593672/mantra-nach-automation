"""Shared test helpers: a fresh local database per test and small Excel builders (made-up data only)."""

import os
import sys

import pytest
from openpyxl import Workbook

os.environ.pop('DATABASE_URL', None)  # tests run on a throw-away SQLite file ...
os.environ['FIRST_ADMIN_EMAIL'] = 'first.admin@example.com'   # made-up first admin for tests (real ones live in secrets)
os.environ['FIRST_ADMIN_PASSWORD'] = 'Test-Start@123'
PG_URL = os.environ.get('TEST_DATABASE_URL', '')  # ... or, if set, on an empty PostgreSQL test database
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import db  # noqa: E402
from engine.nach import rules, store  # noqa: E402

BANK_HEADER = rules.BANK_COLS
OK = ('Bill Payment Successful', '00', '')
FAIL = ('Bill Payment Failed', '04', 'Balance Insufficient')


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'BASE', str(tmp_path / 'data'))
    monkeypatch.setattr(db, 'DB_PATH', str(tmp_path / 'data' / 'recon.db'))
    monkeypatch.setattr(db, '_ready', False)
    monkeypatch.setattr(store, '_ready', False)
    from engine.nach import runs
    runs._changed()
    from engine.upi import runs as upi_runs
    from engine.upi import store as upi_store
    monkeypatch.setattr(upi_store, '_ready', False)
    upi_runs._changed()
    db._settings_cache['map'] = None
    if PG_URL:
        monkeypatch.setattr(db, 'DATABASE_URL', PG_URL)
        monkeypatch.setattr(db, 'PG', True)
        import psycopg
        with psycopg.connect(PG_URL, autocommit=True) as c:
            c.execute('DROP SCHEMA public CASCADE')
            c.execute('CREATE SCHEMA public')
            c.execute('DROP SCHEMA IF EXISTS upi CASCADE')
        db._pg_idle.clear()
    yield


def xlsx(path, header, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(header)
    for r in rows:
        ws.append(list(r))
    wb.save(path)
    return str(path)


def master_file(tmp_path, pairs, name='master.xlsx', header=('LAN ID', 'UMRN Number')):
    return xlsx(tmp_path / name, header, pairs)


def bank_row(umrn, txn, amount=1000, result=OK, date='10-11-2026 00:00:00', name='TEST CUSTOMER'):
    status, code, desc = result
    return [umrn, txn, 'NACH - ACH - DR', name, amount, date, status, code, desc]


def bank_file(tmp_path, rows, name='NACH-SBL COLLECTION.xlsx', header=None):
    return xlsx(tmp_path / name, header or BANK_HEADER, rows)

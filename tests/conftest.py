"""Shared test helpers: a fresh local database per test and small Excel builders (made-up data only)."""

import os
import sys

import pytest
from openpyxl import Workbook

os.environ.pop('DATABASE_URL', None)  # tests always run on a throw-away SQLite file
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

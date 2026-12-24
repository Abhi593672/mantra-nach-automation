"""Checker Reject, and the output file names (product, collection date, what the file is, when it was made)."""

import os
import re

import pytest
from openpyxl import load_workbook

from engine import nach
from engine.nach.rules import NachError

from .conftest import FAIL, bank_file, bank_row, master_file


@pytest.fixture
def pending(tmp_path):
    nach.master_add(master_file(tmp_path, [('MCL1', 'U1'), ('MCL2', 'U2')]), 'm.xlsx', 'ops')
    path = bank_file(tmp_path, [bank_row('U1', 'T1', 1000), bank_row('U2', 'T2', 500)])
    rid = nach.analyse(path, 'NACH-SBL COLLECTION.xlsx', 'ops')
    nach.generate(rid, {}, 'ops')
    return rid, path


def test_checker_rejects_with_a_reason_and_the_file_can_be_run_again(pending):
    rid, path = pending
    with pytest.raises(NachError, match='cannot reject'):
        nach.reject(rid, 'ops', 'wrong file')                    # not the maker
    with pytest.raises(NachError, match='reason'):
        nach.reject(rid, 'chk', '  ')
    nach.reject(rid, 'chk', 'Wrong collection date')
    r = nach.get_run(rid)
    assert (r['status'], r['comment'], r['checker']) == ('REJECTED', 'Wrong collection date', 'chk')
    assert nach.STATUS_TEXT['REJECTED'] == 'Rejected'
    with pytest.raises(NachError, match='Only a result waiting'):
        nach.approve(rid, 'chk')
    again = nach.analyse(path, 'NACH-SBL COLLECTION.xlsx', 'ops')  # nothing reached AllCloud: same file is allowed
    assert again != rid and nach.summary(nach.get_run(again)['rows'])['Rows ready for AllCloud'] == 2


def test_output_names_say_product_collection_date_kind_and_time(pending):
    rid, _ = pending
    names = [os.path.basename(p) for p in nach.get_run(rid)['files']]
    pat = r'NACH-SBL_10-11-2026_{}_\d{{2}}-\d{{2}}-\d{{4}}_\d{{4}}\.xlsx'
    for name, kind in zip(names, ('AllCloud-Upload', 'ICICI-with-LAN', 'Unmatched-UMRN'), strict=True):
        assert re.fullmatch(pat.format(kind), name), name
    wb = load_workbook(nach.get_run(rid)['files'][0])
    assert wb.properties.subject == rid and wb.sheetnames == ['Upload']        # run ID inside; File 1 still one sheet


def test_empty_file1_explains_why_and_can_be_sent_for_review(tmp_path):
    path = bank_file(tmp_path, [bank_row('U1', 'T1', 1000), bank_row('U2', 'T2', 500, result=FAIL)])
    rid = nach.analyse(path, 'NACH-SGL COLLECTION.xlsx', 'ops')     # LAN master is empty
    b = nach.breakdown(nach.get_run(rid)['rows'])
    assert b['ready'][0] == 0 and b['no_lan'] == (1, 1000.0) and b['not_paid'][0] == 1 and 'LAN master is empty' in b['why']
    with pytest.raises(NachError, match='Send it for review'):
        nach.generate(rid, {}, 'ops')
    nach.generate(rid, {}, 'ops', review_only=True)
    assert nach.get_run(rid)['status'] == 'PENDING'
    with pytest.raises(NachError, match='cannot approve'):
        nach.approve(rid, 'ops')
    nach.approve(rid, 'chk')
    r = nach.get_run(rid)
    assert r['status'] == 'CHECKED' and nach.STATUS_TEXT['CHECKED'] == 'Checked, nothing for AllCloud'
    from engine import db
    assert db.one('SELECT COUNT(*) AS n FROM nach_uploaded')['n'] == 0
    from engine.nach import archive
    assert not any(label.startswith('File 1') for label, _ in archive.run_files(r))      # no File 1 to download


def test_breakdown_when_the_master_has_lans_but_not_these(tmp_path):
    nach.master_add(master_file(tmp_path, [('MCL1', 'OTHER')]), 'm.xlsx', 'ops')
    path = bank_file(tmp_path, [bank_row('U1', 'T1', 1000)])
    rid = nach.analyse(path, 'NACH-SBL COLLECTION.xlsx', 'ops')
    assert 'not in the LAN master' in nach.breakdown(nach.get_run(rid)['rows'])['why']

"""Checker Reject, and the output file names (product, collection date, what the file is, when it was made)."""

import os
import re

import pytest
from openpyxl import load_workbook

from engine import nach
from engine.nach.rules import NachError

from .conftest import bank_file, bank_row, master_file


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
    with pytest.raises(NachError, match='Only a run waiting'):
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

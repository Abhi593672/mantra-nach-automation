"""Which file is which: product, collection date, the same file uploaded twice, search, and the Checker's copy of File 1."""

import pytest
from openpyxl import load_workbook

from engine import nach
from engine.nach.rules import NachError

from .conftest import FAIL, bank_file, bank_row, master_file

MASTER = [('MCL1', 'U1'), ('MCL2', 'U2')]


def _sbl(tmp_path, rows=None, name='NACH-SBL COLLECTION.xlsx'):
    rows = rows or [bank_row('U1', 'T1', 1000, name='ASHA RAO'), bank_row('U2', 'T2', 500), bank_row('NOPE', 'T3', 900)]
    return bank_file(tmp_path, rows, name=name)


def test_run_is_named_by_product_and_collection_date(tmp_path):
    nach.master_add(master_file(tmp_path, MASTER), 'm.xlsx', 'ops')
    rid = nach.analyse(_sbl(tmp_path), 'NACH-SBL COLLECTION.xlsx', 'ops')
    assert nach.run_label(nach.get_run(rid)) == 'SBL · Collection 10-11-2026 · 3 rows'
    rows = [bank_row('U1', 'T9', date='10-11-2026'), bank_row('U2', 'T8', date='12-11-2026')]
    rid2 = nach.analyse(bank_file(tmp_path, rows, name='b.xlsx'), 'b.xlsx', 'ops', product='SGL')
    assert nach.run_label(nach.get_run(rid2)) == 'SGL · Collection 10-11 to 12-11-2026 · 2 rows'


def test_product_must_be_known(tmp_path):
    nach.master_add(master_file(tmp_path, MASTER), 'm.xlsx', 'ops')
    with pytest.raises(NachError, match='Choose the product'):
        nach.analyse(_sbl(tmp_path, name='collection.xlsx'), 'collection.xlsx', 'ops')
    assert nach.product_from_name('NACH-SGL COLLECTION.xlsx') == 'SGL'
    assert nach.product_from_name('SBL and SGL.xlsx') == ''          # unclear: the screen asks


def test_same_file_twice_while_the_first_is_still_open_is_stopped(tmp_path):
    nach.master_add(master_file(tmp_path, MASTER), 'm.xlsx', 'ops')
    path = _sbl(tmp_path)
    rid = nach.analyse(path, 'NACH-SBL COLLECTION.xlsx', 'ops')
    with pytest.raises(nach.AlreadyDone, match=f'This same file is already result {rid}') as e:
        nach.analyse(path, 'renamed copy.xlsx', 'sanskar', product='SBL')
    assert e.value.run_id == rid


def test_same_file_after_it_is_in_allcloud_says_nothing_new(tmp_path):
    nach.master_add(master_file(tmp_path, MASTER), 'm.xlsx', 'ops')
    path = _sbl(tmp_path)
    rid = nach.analyse(path, 'NACH-SBL COLLECTION.xlsx', 'ops')
    nach.generate(rid, {}, 'ops')
    nach.approve(rid, 'chk')
    with pytest.raises(nach.AlreadyDone, match=f'already done.*{rid}.*1 collected row.*no LAN') as e:
        nach.analyse(path, 'NACH-SBL COLLECTION.xlsx', 'ops')
    assert e.value.run_id == rid                                  # the screen offers "Open that run"
    nach.master_add(master_file(tmp_path, [('MCL3', 'NOPE')], 'm2.xlsx'), 'm2.xlsx', 'ops')
    rid2 = nach.analyse(path, 'NACH-SBL COLLECTION.xlsx', 'ops')     # the LAN was added: the fix run is allowed
    assert nach.summary(nach.get_run(rid2)['rows'])['Rows ready for AllCloud'] == 1


def test_a_run_with_an_empty_file1_cannot_be_sent(tmp_path):
    nach.master_add(master_file(tmp_path, MASTER), 'm.xlsx', 'ops')
    rid = nach.analyse(_sbl(tmp_path, [bank_row('U1', 'T1', result=FAIL)]), 'NACH-SBL COLLECTION.xlsx', 'ops')
    with pytest.raises(NachError, match='Nothing to send'):
        nach.generate(rid, {}, 'ops')


def test_search_by_lan_transaction_reference_name_and_date(tmp_path):
    nach.master_add(master_file(tmp_path, [('MCL1001', 'UMRN01'), ('MCL2002', 'UMRN02')]), 'm.xlsx', 'ops')
    rows = [bank_row('UMRN01', 'TXN0001', 1000, name='ASHA RAO'), bank_row('UMRN02', 'TXN0002', 500),
            bank_row('NOPE', 'TXN0003', 900)]
    rid = nach.analyse(bank_file(tmp_path, rows), 'NACH-SBL COLLECTION.xlsx', 'ops')
    nach.generate(rid, {}, 'ops')
    nach.approve(rid, 'chk')
    for q in ('MCL1001', 'TXN0001', 'umrn01', 'asha'):
        hits = nach.find(q)
        assert [h['Transaction ID'] for h in hits] == ['TXN0001'], q
        assert hits[0]['Result ID'] == rid and hits[0]['Result'] == 'In File 1, approved (not yet marked uploaded)'
    assert nach.find('NOPE')[0]['Result'] == 'LAN Not Found'
    assert len(nach.find('10-11-2026')) == 3
    assert nach.find('zz') == []                                     # at least 3 characters


def test_checker_copy_of_file1_cannot_be_mistaken_for_the_real_one(tmp_path):
    from engine.nach import outputs

    nach.master_add(master_file(tmp_path, MASTER), 'm.xlsx', 'ops')
    rid = nach.analyse(_sbl(tmp_path), 'NACH-SBL COLLECTION.xlsx', 'ops')
    nach.generate(rid, {}, 'ops')
    f1 = nach.get_run(rid)['files'][0]
    wb = load_workbook(outputs.file1_for_checking(f1, str(tmp_path / 'NOT_APPROVED.xlsx')))
    assert wb.sheetnames[0] == 'NOT APPROVED' and 'Do not upload' in wb.worksheets[0]['A2'].value
    real = [[c.value for c in r] for r in load_workbook(f1).active.iter_rows()]
    assert [[c.value for c in r] for r in wb.worksheets[1].iter_rows()] == real

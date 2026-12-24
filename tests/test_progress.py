"""Longer actions report their steps in plain English, so the screen can show that they are running."""

from engine import nach

from .conftest import bank_file, bank_row, master_file


def test_master_upload_and_file_check_report_their_steps(tmp_path):
    said = []
    nach.master_add(master_file(tmp_path, [('MCL10001', 'UMRN001')]), 'm.xlsx', 'ops', step=said.append)
    assert said == ['Reading the file…', 'Comparing 1 rows with the master…', 'Saving 1 rows…']
    said.clear()
    nach.analyse(bank_file(tmp_path, [bank_row('UMRN001', 'T1', 500)]), 'ICICI_SBL.xlsx', 'ops', product='SBL', step=said.append)
    assert said[0] == 'Reading the file…' and said[-1] == 'Saving the result…'
    assert any('Finding the LAN for 1 rows' in s for s in said)


def test_steps_are_optional(tmp_path):
    res = nach.master_add(master_file(tmp_path, [('MCL10001', 'UMRN001')]), 'm.xlsx', 'ops')
    assert res['added'] == 1

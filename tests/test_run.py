"""Steps 3-8 of the process document: ICICI file, matching, success check, the three files, errors, summary."""

from datetime import datetime

import pytest
from openpyxl import load_workbook

from engine import nach
from engine.nach.rules import UPLOAD_COLS, Match, NachError

from .conftest import BANK_HEADER, FAIL, bank_file, bank_row, master_file

MASTER = [('MCL10001', 'UMRN001'), ('MCL10001', 'UMRN003'), ('MCL10002', 'UMRN002'), ('MCL20001', 'SAME'), ('MCL20002', 'SAME')]


@pytest.fixture
def run(tmp_path):
    """A master + an ICICI file with one row for every case in section 7 of the document."""
    nach.master_add(master_file(tmp_path, MASTER), 'm.xlsx', 'ops')
    rows = [
        bank_row('UMRN003', 'T1', 1500),  # paid, matched (latest UMRN of MCL10001)
        bank_row('UMRN002', 'T2', 2500, FAIL),  # failed, matched
        bank_row('UMRN001', 'T3', 900),  # paid, only an OLDER umrn -> not accepted
        bank_row('NOPE', 'T4', 700),  # paid, not in master
        bank_row('', 'T5', 800),  # blank UMRN
        bank_row('SAME', 'T6', 600),  # UMRN on two current LANs
        bank_row('UMRN002', 'T7', 'NA'),  # paid, matched, invalid amount
        bank_row('UMRN002', 'T8', 400),  # duplicate transaction id ...
        bank_row('UMRN002', 'T8', 400),  # ... second copy
    ]
    rid = nach.analyse(bank_file(tmp_path, rows), 'NACH-SBL COLLECTION.xlsx', 'ops')
    return rid


def by_txn(rid):
    return {(r['txn'], r['n']): r for r in nach.get_run(rid)['rows']}


def test_missing_bank_column_stops_the_upload_and_names_it(tmp_path):
    header = [h for h in BANK_HEADER if h != 'Reason Code']
    path = bank_file(tmp_path, [bank_row('U', 'T')[:7] + ['']], header=header)
    with pytest.raises(NachError, match='Reason Code'):
        nach.analyse(path, 'x.xlsx', 'ops', product='SBL')


def test_all_rows_are_kept_successful_and_failed(run):
    assert len(nach.get_run(run)['rows']) == 9


def test_matching_rules(run):
    rows = by_txn(run)
    assert rows[('T1', 1)]['lan'] == 'MCL10001' and rows[('T1', 1)]['match'] == Match.MATCHED
    assert rows[('T3', 3)]['match'] == Match.NOT_FOUND and rows[('T3', 3)]['lan'] == ''  # older UMRN not accepted
    assert rows[('T4', 4)]['match'] == Match.NOT_FOUND
    assert rows[('T5', 5)]['match'] == Match.MISSING
    assert rows[('T6', 6)]['match'] == Match.MULTIPLE and rows[('T6', 6)]['lan'] == ''  # never guessed


def test_success_rule_and_file1_eligibility(run):
    rows = by_txn(run)
    assert rows[('T1', 1)]['ok_for_file1']
    assert not rows[('T2', 2)]['ok_for_file1']  # failed
    assert not rows[('T7', 7)]['ok_for_file1']  # invalid amount
    assert any('Invalid amount' in p for p in rows[('T7', 7)]['problems'])


def test_duplicate_transaction_ids_get_include_exclude(run):
    rows = by_txn(run)
    assert rows[('T8', 8)]['decision'] == 'Include' and rows[('T8', 9)]['decision'] == 'Exclude'


def test_summary_comes_from_the_data(run):
    sm = nach.summary(nach.get_run(run)['rows'])
    assert sm['Total bank rows'] == 9
    assert sm['Paid rows (code 00)'] == 8
    assert sm['Rows ready for AllCloud'] == 2  # T1 + first T8
    assert sm['Failed rows (not paid)'] == 1
    assert sm['Unmatched rows (all statuses)'] == 4  # T3, T4, T5, T6
    assert sm['Amount ready for AllCloud (₹)'] == 1900
    assert sm['Amount held, LAN missing (₹)'] == 900 + 700 + 800 + 600


def _files(rid):
    nach.generate(rid, {}, 'ops')
    return nach.get_run(rid)['files']


def test_file1_exact_allcloud_columns_and_values(run):
    ws = load_workbook(_files(run)[0]).active
    assert [c.value for c in ws[1]] == UPLOAD_COLS
    rows = [[c.value for c in r] for r in ws.iter_rows(min_row=2)]
    assert len(rows) == 2
    r = rows[0]
    assert r[0] == 'AgreementNo' and r[1] == 'MCL10001' and r[2] == 1500
    assert r[3] == datetime(2026, 11, 10) and ws.cell(2, 4).number_format == 'dd/mm/yyyy'
    assert r[4] == 'ICICI Bank' and r[6] == 'TPSL-10-11-2026-NACH5287-ICIC'
    assert r[7:11] == ['EMI', None, 'Bank', 'NACH'] and r[15] == 'ToDo'
    assert all(r[i] is None for i in (5, 8, 11, 12, 13, 14, 16))


def test_file2_all_rows_nine_columns_unchanged_plus_lan(run, tmp_path):
    ws = load_workbook(_files(run)[1])['ICICI with LAN']
    assert [c.value for c in ws[1]] == BANK_HEADER + ['LAN ID']
    rows = [[c.value for c in r] for r in ws.iter_rows(min_row=2)]
    assert len(rows) == 9
    assert rows[0][:2] == ['UMRN003', 'T1'] and rows[0][9] == 'MCL10001'
    assert rows[1][9] == 'MCL10002'  # failed rows also get their LAN
    assert rows[3][9] in (None, '')  # unmatched stays blank


def test_file3_only_rows_without_lan_any_status(run):
    ws = load_workbook(_files(run)[2]).active
    assert [c.value for c in ws[1]] == BANK_HEADER + ['LAN ID', 'Matching Status']
    rows = [[c.value for c in r] for r in ws.iter_rows(min_row=2)]
    assert [r[1] for r in rows] == ['T3', 'T4', 'T5', 'T6']
    assert [r[10] for r in rows] == [Match.NOT_FOUND, Match.NOT_FOUND, Match.MISSING, Match.MULTIPLE]
    assert all(r[9] in (None, '') for r in rows)


def test_file3_has_headers_even_when_everything_matched(tmp_path):
    nach.master_add(master_file(tmp_path, [('MCL10001', 'UMRN001')]), 'm.xlsx', 'ops')
    rid = nach.analyse(bank_file(tmp_path, [bank_row('UMRN001', 'T1')]), 'NACH-SBL.xlsx', 'ops')
    nach.generate(rid, {}, 'ops')
    ws = load_workbook(nach.get_run(rid)['files'][2]).active
    assert ws.max_row == 1 and ws.cell(1, 11).value == 'Matching Status'


def test_missing_lan_then_master_fixed_then_same_file_again(tmp_path):
    """Section 6: unmatched -> add to master -> upload the same ICICI file again -> only new rows go to File 1."""
    nach.master_add(master_file(tmp_path, [('MCL10001', 'UMRN001')]), 'm.xlsx', 'ops')
    path = bank_file(tmp_path, [bank_row('UMRN001', 'T1'), bank_row('UMRN002', 'T2')])
    rid = nach.analyse(path, 'NACH-SBL.xlsx', 'ops')
    nach.generate(rid, {}, 'ops')
    nach.approve(rid, 'chk')
    nach.master_add(master_file(tmp_path, [('MCL10002', 'UMRN002')], 'm2.xlsx'), 'm2.xlsx', 'ops')
    rid2 = nach.analyse(path, 'NACH-SBL.xlsx', 'ops')
    rows = {r['txn']: r for r in nach.get_run(rid2)['rows']}
    assert rows['T2']['lan'] == 'MCL10002' and rows['T2'].get('decision', 'Include') == 'Include'
    assert rows['T1']['decision'] == 'Exclude'  # already in an approved File 1
    assert nach.summary(nach.get_run(rid2)['rows'])['Rows ready for AllCloud'] == 1


def test_maker_cannot_approve_and_checker_can(run):
    nach.generate(run, {}, 'ops')
    with pytest.raises(NachError, match='cannot approve'):
        nach.approve(run, 'ops')
    nach.approve(run, 'chk')
    assert nach.get_run(run)['status'] == 'APPROVED'


def test_mark_uploaded_needs_file1_download_first(run):
    nach.generate(run, {}, 'ops')
    nach.approve(run, 'chk')
    with pytest.raises(NachError, match='Download File 1 first'):
        nach.mark_uploaded(run, 'ops')
    nach.file1_downloaded(run, 'ops')
    nach.mark_uploaded(run, 'ops')
    assert nach.get_run(run)['status'] == 'UPLOADED'


def test_approval_switched_off_releases_file1_at_once(run):
    from engine import db

    db.set_setting('nach_approval', 'off', 'admin')
    nach.generate(run, {}, 'ops')
    assert nach.get_run(run)['status'] == 'APPROVED'


def test_reason_code_and_status_disagree_is_never_uploaded(tmp_path):
    nach.master_add(master_file(tmp_path, [('MCL10001', 'UMRN001')]), 'm.xlsx', 'ops')
    rows = [bank_row('UMRN001', 'T1', result=('Bill Payment Failed', '00', '')), bank_row('UMRN001', 'T2')]
    rid = nach.analyse(bank_file(tmp_path, rows), 'NACH-SBL.xlsx', 'ops')
    r = nach.get_run(rid)['rows'][0]
    assert not r['ok_for_file1'] and r['lan'] == 'MCL10001'
    nach.generate(rid, {}, 'ops')
    assert load_workbook(nach.get_run(rid)['files'][2]).active.max_row == 1  # has a LAN, so not in File 3
    assert load_workbook(nach.get_run(rid)['files'][0]).active.max_row == 2  # only T2 goes to AllCloud


def _users(*pairs):
    from engine import db

    for name, role in pairs:
        db.add_user(name, 'Xx-12345678!', role, full_name=name, must_change=0)


def test_only_the_maker_marks_the_run_as_uploaded(run):
    _users(('ops', 'Operations'), ('ops2', 'Operations'), ('chk', 'Checker'))
    nach.generate(run, {}, 'ops')
    nach.approve(run, 'chk')
    nach.file1_downloaded(run, 'ops2')            # anyone may download File 1 ...
    for other in ('ops2', 'chk', 'admin'):        # ... but nobody else may mark it, not even Admin
        with pytest.raises(NachError, match='Only ops, who made this result'):
            nach.mark_uploaded(run, other)
    nach.mark_uploaded(run, 'ops')
    r = nach.get_run(run)
    assert (r['status'], r['uploaded_by']) == ('UPLOADED', 'ops')


def test_admin_hands_a_run_over_and_only_the_new_owner_can_finish(run):
    from engine import db

    _users(('ops', 'Operations'), ('ops2', 'Operations'), ('chk', 'Checker'))
    nach.generate(run, {}, 'ops')
    nach.approve(run, 'chk')
    with pytest.raises(NachError, match='reason'):
        nach.hand_over(run, 'ops2', 'admin', '')
    with pytest.raises(NachError, match='can make NACH results'):
        nach.hand_over(run, 'chk', 'admin', 'on leave')
    nach.hand_over(run, 'ops2', 'admin', 'on leave')
    nach.file1_downloaded(run, 'ops2')
    with pytest.raises(NachError, match='Only ops2'):
        nach.mark_uploaded(run, 'ops')
    nach.mark_uploaded(run, 'ops2')
    log = [x['action'] for x in nach.timeline(run)]
    assert log == ['NACH file uploaded and checked', 'NACH result sent for approval', 'NACH result approved',
                   'NACH result handed over', 'File 1 downloaded', 'Marked as uploaded to AllCloud']
    h = db.one("SELECT detail FROM audit WHERE action='NACH result handed over'")
    assert h['detail'] == 'from ops to ops2: on leave'


def test_a_draft_can_be_discarded_by_its_maker_or_admin_only(run):
    _users(('ops', 'Operations'), ('ops2', 'Operations'))
    with pytest.raises(NachError, match='Only ops'):
        nach.discard(run, 'ops2', False, 'wrong file')
    with pytest.raises(NachError, match='why'):
        nach.discard(run, 'ops', False, ' ')
    nach.discard(run, 'admin', True, 'uploaded twice')
    r = nach.get_run(run)
    assert (r['status'], r['closed_by']) == ('DISCARDED', 'admin')
    assert run not in nach.runs_with_status('REVIEW')
    with pytest.raises(NachError, match='Only a draft'):
        nach.discard(run, 'ops', False, 'again')


def test_every_file_download_is_logged(run):
    nach.generate(run, {}, 'ops')
    nach.file_downloaded(run, 'chk', 'File 2 · ICICI with LAN')
    nach.file_downloaded(run, 'chk', 'File 3 · Unmatched UMRN')
    acts = [(x['username'], x['action'], x['detail']) for x in nach.timeline(run)][-2:]
    assert acts == [('chk', 'NACH file downloaded', 'File 2 · ICICI with LAN'),
                    ('chk', 'NACH file downloaded', 'File 3 · Unmatched UMRN')]

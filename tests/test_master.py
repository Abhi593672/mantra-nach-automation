"""Step 2 of the process document: the LAN - UMRN master."""

import pytest

from engine import nach
from engine.nach.rules import Match, NachError

from .conftest import master_file


def test_first_upload_stores_every_row_in_excel_order(tmp_path):
    pairs = [(f'MCL{10000 + i}', f'UMRN{i:04d}') for i in range(2000)]
    res = nach.master_add(master_file(tmp_path, pairs), 'm.xlsx', 'ops')
    assert res['read'] == res['added'] == 2000
    assert [(r['lan'], r['umrn']) for r in nach.master_rows()] == pairs


def test_new_rows_are_added_after_existing_ones_and_nothing_is_deleted(tmp_path):
    first = [(f'MCL{10000 + i}', f'UMRN{i:04d}') for i in range(2000)]
    nach.master_add(master_file(tmp_path, first), 'm1.xlsx', 'ops')
    new = [(f'MCL{30000 + i}', f'NEW{i:02d}') for i in range(20)]
    nach.master_add(master_file(tmp_path, new, 'm2.xlsx'), 'm2.xlsx', 'ops')
    rows = nach.master_rows()
    assert len(rows) == 2020
    assert [(r['lan'], r['umrn']) for r in rows[-20:]] == new


def test_repeated_row_is_kept(tmp_path):
    """Document: 'If a row is repeated, the system keeps both rows.'"""
    nach.master_add(master_file(tmp_path, [('MCL10001', 'UMRN001')]), 'a.xlsx', 'ops')
    res = nach.master_add(master_file(tmp_path, [('MCL10001', 'UMRN001')], 'b.xlsx'), 'b.xlsx', 'ops')
    assert res['repeated'] == 1
    assert len(nach.master_rows()) == 2


def test_last_stored_row_of_a_lan_is_the_only_umrn_used(tmp_path):
    """Document example: MCL10001 with UMRN001, UMRN003, UMRN004 -> only UMRN004 is used."""
    pairs = [('MCL10001', 'UMRN001'), ('MCL10001', 'UMRN003'), ('MCL10001', 'UMRN004')]
    nach.master_add(master_file(tmp_path, pairs), 'm.xlsx', 'ops')
    lan_cur, umrn_lans, _ = nach.current_map()
    assert lan_cur['MCL10001'] == 'UMRN004'
    assert umrn_lans['UMRN004'] == ['MCL10001']
    assert 'UMRN001' not in umrn_lans and 'UMRN003' not in umrn_lans


def test_one_umrn_on_two_current_lans_is_a_conflict(tmp_path):
    res = nach.master_add(master_file(tmp_path, [('MCL10001', 'UMRN001'), ('MCL10002', 'UMRN001')]), 'm.xlsx', 'ops')
    assert res['conflicts'] and res['conflicts'][0][0] == 'UMRN001'
    assert nach.conflicts() == [('UMRN001', ['MCL10001', 'MCL10002'])]


def test_blank_cells_are_reported_not_silently_dropped(tmp_path):
    res = nach.master_add(
        master_file(tmp_path, [('MCL10001', 'UMRN001'), ('MCL10002', None), (None, 'UMRN009')]), 'm.xlsx', 'ops'
    )
    assert res['read'] == 1 and res['skipped'] == 2
    assert [p[3] for p in res['problems']] == ['Reference ID blank', 'LAN ID blank']


@pytest.mark.parametrize(
    'header',
    [
        ('LAN ID', 'Reference ID'),
        ('LAN ID', 'Reference ID (UMRN)'),
        ('LAN ID', 'UMRN Number'),
        ('LAN ID', 'Unique regi number'),
        ('LAN ID', 'Unique_Registration_Number'),
    ],
)
def test_accepted_master_headings(tmp_path, header):
    res = nach.master_add(master_file(tmp_path, [('MCL10001', 'UMRN001')], header=header), 'm.xlsx', 'ops')
    assert res['read'] == 1


def test_wrong_headings_are_refused_with_a_clear_message(tmp_path):
    with pytest.raises(NachError, match='LAN ID'):
        nach.master_add(master_file(tmp_path, [('MCL10001', 'UMRN001')], header=('Loan', 'Ref')), 'm.xlsx', 'ops')


def test_match_status_names_follow_the_document():
    assert (Match.NOT_FOUND, Match.MISSING, Match.MULTIPLE) == ('LAN Not Found', 'UMRN Missing', 'More Than One LAN Found')

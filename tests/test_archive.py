"""Processing history: filter past runs and download their files (one run, or all as a ZIP)."""

import zipfile
from datetime import date, timedelta

from openpyxl import load_workbook

from engine import db, nach
from engine.nach import archive

from .conftest import bank_file, bank_row, master_file


def _two_runs(tmp_path):
    nach.master_add(master_file(tmp_path, [('MCL1', 'U1'), ('MCL2', 'U2')]), 'm.xlsx', 'ops')
    sbl_file = bank_file(tmp_path, [bank_row('U1', 'T1', 1000), bank_row('U2', 'T2', 500)])
    sbl = nach.analyse(sbl_file, 'NACH-SBL COLLECTION.xlsx', 'ops')
    nach.generate(sbl, {}, 'ops')
    nach.approve(sbl, 'checker')
    sgl_file = bank_file(tmp_path, [bank_row('U2', 'T3', 700)], name='NACH-SGL COLLECTION.xlsx')
    sgl = nach.analyse(sgl_file, 'NACH-SGL COLLECTION.xlsx', 'ops')
    nach.generate(sgl, {}, 'ops')                       # waiting for approval: no File 1 yet
    return sbl, sgl


def test_filters(tmp_path):
    sbl, sgl = _two_runs(tmp_path)
    today = date.today()
    assert [r['id'] for r in archive.find_runs(today, today)] == [sgl, sbl]          # newest first
    assert archive.find_runs(today - timedelta(days=3), today - timedelta(days=1)) == []
    assert [r['id'] for r in archive.find_runs(product='SGL')] == [sgl]
    assert [r['id'] for r in archive.find_runs(statuses=['APPROVED', 'DONE'])] == [sbl]
    assert [r['id'] for r in archive.find_runs(q='sgl collection')] == [sgl]
    t = archive.totals(archive.find_runs())
    assert t['Results'] == 2 and t['Rows in File 1'] == 3 and t['Amount in File 1 (₹)'] == 2200
    assert t['Waiting for approval'] == 1 and t['Approved, not marked in AllCloud'] == 1
    coll = date(2026, 11, 10)                          # the debit date inside both test files
    assert len(archive.find_runs(coll, coll, by='collection')) == 2
    assert archive.find_runs(today, today, by='collection') == []


def test_file1_only_after_approval(tmp_path):
    sbl, sgl = _two_runs(tmp_path)
    runs = {r['id']: r for r in archive.find_runs()}
    assert [lb for lb, _ in archive.run_files(runs[sbl])] == ['File 1 · AllCloud upload', 'File 2 · ICICI with LAN',
                                                             'File 3 · Unmatched UMRN', 'Original ICICI file']
    assert 'File 1 · AllCloud upload' not in [lb for lb, _ in archive.run_files(runs[sgl])]


def test_zip_has_summary_combined_file1_and_a_folder_per_run(tmp_path):
    sbl, sgl = _two_runs(tmp_path)
    path, n = archive.build_zip(archive.find_runs(), str(tmp_path / 'out.zip'))
    names = zipfile.ZipFile(path).namelist()
    day = '2026-11-10'                                   # folders are named by collection date
    assert 'Summary.xlsx' in names and 'Combined_File1_AllCloud_Upload.xlsx' in names
    assert any(x.startswith(f'{day}/{sbl} (SBL)/NACH-SBL_10-11-2026_AllCloud-Upload_') for x in names)
    assert not any(x.startswith(f'{day}/{sgl} (SGL)/NACH-SGL_10-11-2026_AllCloud-Upload_') for x in names)  # not approved
    assert any(x.startswith(f'{day}/{sgl} (SGL)/Original_') for x in names)
    assert n == len(names) == 2 + 4 + 3
    zipfile.ZipFile(path).extract('Combined_File1_AllCloud_Upload.xlsx', tmp_path / 'x')
    ws = load_workbook(tmp_path / 'x' / 'Combined_File1_AllCloud_Upload.xlsx').active
    assert ws.max_row - 1 == 2                           # only the approved run's two File 1 rows
    zipfile.ZipFile(path).extract('Summary.xlsx', tmp_path / 'x')
    s = load_workbook(tmp_path / 'x' / 'Summary.xlsx').active
    assert [s.cell(2, 3).value, s.cell(3, 3).value] == [sgl, sbl]


def test_files_come_back_after_a_restart(tmp_path):
    """On a cloud host the disk is wiped on restart; files are restored from the database."""
    sbl, _ = _two_runs(tmp_path)
    run = archive.find_runs(statuses=['APPROVED'])[0]
    if db.PG:
        import os
        for p in run['files']:
            os.remove(p)
    assert len(archive.run_files(run)) == 4

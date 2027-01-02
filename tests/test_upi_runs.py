"""A UPI result from bank statement to AllCloud file, on the database (made-up data)."""

import json
import os
import re
import zipfile
from datetime import datetime

import pytest
from openpyxl import Workbook, load_workbook

from engine import access, db, upi
from engine.upi import matching, ocr, readers, whatsapp
from engine.upi.rules import Status


def _book(path, title, header, rows):
    wb = Workbook()
    ws = wb.active
    ws.append([title])
    ws.append([])
    ws.append([])
    ws.append(header)
    for r in rows:
        ws.append(list(r))
    wb.save(path)
    return str(path)


def bank(tmp_path, rows, name='ICICI_statement.xlsx'):
    """A raw ICICI download: title rows, then Withdrawal and Deposit columns (only deposits are credits)."""
    head = [
        'S No.',
        'Value Date',
        'Transaction Date',
        'Cheque Number',
        'Transaction Remarks',
        'Withdrawal Amount (INR )',
        'Deposit Amount (INR )',
        'Balance (INR )',
    ]
    return _book(
        tmp_path / name,
        'Detailed Statement',
        head,
        [(i + 1, d, d, '', rem, 0, amt, 100000 + sum(a for _, _, a in rows[: i + 1])) for i, (d, rem, amt) in enumerate(rows)],
    )


def due(tmp_path, loans, name='Detailed_Due_Report_20261207_BL.xlsx'):
    head = [
        'Branch Name',
        'Loan Type',
        'CIF Id',
        'Loan Number',
        'File No',
        'Customer Name',
        'Customer Address',
        'Customer  Contact No',
        'Alternate Contact No',
        'Installment Amount',
        'Arrears In Amount ',
        'DPD',
        'Collection Executive',
    ]
    return _book(
        tmp_path / name,
        'Detail due Report',
        head,
        [('BR', 'Secured Loan', '1', lan, '1', nm, 'addr', mob, mob, emi, 0, 0, 'Ravi') for lan, nm, mob, emi in loans],
    )


def lms(tmp_path, entries, name='SBL_NOVEMBER_COLLECTION.xlsx'):
    head = [
        'AgreementNo',
        'Branch',
        'CentreName',
        'CustomerName',
        'MobileNumber',
        'TransactionDate',
        'ModeOfPayment',
        'Channel',
        'VoucherNo',
        'InstrumentNo',
        'LedgerName',
        'AmountPaid',
    ]
    wb = Workbook()
    ws = wb.active
    ws.append(['Loan Collection'])
    ws.append([])
    ws.append(head)
    for lan, d, utr, amt in entries:
        ws.append([lan, 'BR', 'C', 'NAME', '9000000000', d, 'Bank', 'UPI', f'UPI/{utr}/', '0', 'ICICI Bank', amt])
    wb.save(tmp_path / name)
    return str(tmp_path / name)


LANS = [
    ('MCL19990000000011', 'KESHAVRAM', '9000001111', 3000),
    ('MCL19990000000022', 'ROHIT MAURYA', '9000002222', 4000),
    ('MCL19990000000033', 'ANIL KUMAR', '9000003333', 2232),
]


@pytest.fixture
def people():
    db.init()
    db.add_user('acc@m.in', 'Pw@12345678', 'Accounts', email='acc@m.in', must_change=0)
    db.add_user('ops@m.in', 'Pw@12345678', 'Operations', email='ops@m.in', must_change=0)
    db.add_user('chk@m.in', 'Pw@12345678', 'Checker', email='chk@m.in', must_change=0)


@pytest.fixture
def fake_ocr(monkeypatch):
    """Screenshots in tests are JSON: OCR returns it as read."""
    monkeypatch.setattr(ocr, 'read', lambda data, year=None: {**json.loads(data), 'error': ''})


def screenshot(utr, amount, text='', cut=False, time='10:30'):
    return json.dumps(
        {
            'utr': utr,
            'utr_cut': cut,
            'amount': amount,
            'date': '2026-11-24',
            'time': time,
            'success': True,
            'payee_ok': True,
            'lan': '',
            'text': 'Paid to M S SAVANI FINANCIALS ' + text,
        }
    ).encode()


def statement_run(path, name, bank='ICICI', user='acc@m.in', ops='ops@m.in'):
    """Upload a statement to the bank master, then Operations starts a run with the open credits."""
    upi.upload_bank(path, name, bank, user)
    return upi.start_run(ops)


def setup_inputs(tmp_path, user='ops@m.in'):
    upi.upload_ref(due(tmp_path, LANS), 'Detailed_Due_Report_20261207_BL.xlsx', 'due', user)
    upi.upload_ref(
        due(tmp_path, [('MCL29990000000044', 'NITIN SHARMA', '9000004229', 1000)], name='Due_VL.xlsx'),
        'Detailed_Due_Report_20261207_VL.xlsx',
        'due',
        user,
    )
    upi.upload_ref(
        lms(tmp_path, [('MCL19990000000033', '2026-11-24', '501000000005', 2232)]), 'SBL_NOVEMBER_COLLECTION.xlsx', 'lms', user
    )


def test_full_result_bank_to_allcloud(tmp_path, people, fake_ocr):
    rid = statement_run(
        bank(
            tmp_path,
            [
                ('24/11/2026', 'UPI/501000000001/Payment from Ph/9000001111@axl/FINO PAYMENTS/AXL1', 3000),
                ('24/11/2026', 'UPI/501000000003/UPI/rohit@okicici/SBI/ICI2', 4000),
                ('24/11/2026', 'UPI/501000000005/UPI/anil@ybl/SBI/YBL3', 2232),
                ('24/11/2026', 'UPI/501000000008/UPI/someone@ybl/SBI/YBL4', 8400),
                ('24/11/2026', 'YESF262185858444', 52000),
            ],
        ),
        'ICICI_statement.xlsx',
        'ICICI',
        'acc@m.in',
    )
    run = upi.get_run(rid)
    assert run['status'] == 'REVIEW' and run['period_from'] == run['period_to'] == '2026-11-24'
    with pytest.raises(upi.UpiError, match='Upload the SBL Due Report and the SGL Due Report first'):
        upi.match(rid, 'ops@m.in')
    setup_inputs(tmp_path)
    whatsapp.save_messages(
        [
            {
                'id': 't1',
                'ts': '2026-11-24 12:03',
                'sender': 'Agent One',
                'text': 'ZZ9XX0Y\tMCL19990000000011\tKESHAVRAM .',
                'images': [],
            },
            {'id': 't2', 'ts': '2026-11-24 12:03', 'sender': 'Agent One', 'text': 'MCL19990000000022 ROHIT MAURYA', 'images': []},
            {
                'id': 'm1',
                'ts': '2026-11-24 12:04',
                'sender': 'Agent One',
                'text': '',
                'images': [{'bytes': screenshot('501000000001', 3000, 'from Mr Keshavram')}],
            },
            {
                'id': 'm2',
                'ts': '2026-11-24 12:04',
                'sender': 'Agent One',
                'text': '',
                'images': [{'bytes': screenshot('501000000003', 4000, 'ROHIT MAURYA')}],
            },
            {
                'id': 'm3',
                'ts': '2026-12-30 21:59',
                'sender': 'Agent Two',
                'text': '',
                'images': [{'bytes': screenshot('501000000003', 4000, 'ROHIT MAURYA')}],
            },
        ],
        'Automation',
        'ops@m.in',
        'test',
    )
    sm = upi.match(rid, 'ops@m.in')
    assert sm['Ready to upload'] == 2 and sm['Already in LMS'] == 1 and sm['Exceptions'] == 1 and sm['Not UPI (listed only)'] == 1
    rows = {r['utr']: r for r in upi.get_run(rid)['rows']}
    assert rows['501000000001']['lan'] == 'MCL19990000000011' and rows['501000000003']['lan'] == 'MCL19990000000022'
    with pytest.raises(upi.UpiError, match='not in the Due Report. Did you mean MCL19990000000011'):
        upi.decide(rid, rows['501000000008']['n'], 'ops@m.in', lan='MCL19990000000012')
    upi.decide(rid, rows['501000000008']['n'], 'ops@m.in', leave='Not our customer (refund sent)')
    upi.send(rid, 'ops@m.in')
    run = upi.get_run(rid)
    assert run['status'] == 'PENDING' and len(run['files']) == 3 and all(os.path.exists(f) for f in run['files'])
    with pytest.raises(upi.UpiError, match='cannot approve'):
        upi.approve(rid, 'ops@m.in')
    upi.approve(rid, 'chk@m.in')
    wb = load_workbook(run['files'][1])
    ws = wb['FinancePayments']
    assert [c.value for c in ws[1]][:11] == [
        'AssetType',
        'AssetNo',
        'Received Amount',
        'Received Date',
        'Ledger Name',
        'Late Payment',
        'Voucher Number',
        'Payment Type',
        'Cheque No',
        'Mode of Payment',
        'Channel',
    ]
    first = [c.value for c in ws[2]]
    assert first[:3] == ['AgreementNo', 'MCL19990000000011', 3000] and first[3] == datetime(2026, 11, 24)
    assert first[4:11] == ['ICICI Bank', None, 'UPI/501000000001/', 'EMI', 'UPI/501000000001/', 'Bank', 'UPI']
    assert ws['B2'].number_format == '@' and ws['C2'].number_format == '#,##0.00' and ws['D2'].number_format == 'dd/mm/yyyy'
    assert ws.max_row == 3
    with pytest.raises(upi.UpiError, match='Download the AllCloud upload file first'):
        upi.mark_uploaded(rid, 'ops@m.in')
    upi.file_downloaded(rid, 'ops@m.in', 'AllCloud upload file')
    with pytest.raises(upi.UpiError, match='Only ops@m.in'):
        upi.mark_uploaded(rid, 'chk@m.in')
    upi.mark_uploaded(rid, 'ops@m.in')
    assert upi.get_run(rid)['status'] == 'UPLOADED'
    acts = [t['action'] for t in upi.timeline(rid)]
    for a in (
        'UPI run started',
        'UPI result matched',
        'UPI credit decided',
        'UPI result sent for approval',
        'UPI result approved',
        'UPI result marked as uploaded to AllCloud',
    ):
        assert a in acts
    assert upi.find('501000000001')[0]['LAN'] == 'MCL19990000000011'


def test_a_utr_is_never_uploaded_twice_and_the_same_statement_is_refused(tmp_path, people, fake_ocr):
    setup_inputs(tmp_path)
    path = bank(tmp_path, [('24/11/2026', 'UPI/501000000001/UPI/9000001111@axl/FINO/AXL1', 3000)])
    rid = statement_run(path, 'stmt.xlsx', 'ICICI', 'acc@m.in')
    with pytest.raises(upi.UpiError, match='already uploaded'):
        upi.upload_bank(path, 'stmt again.xlsx', 'ICICI', 'acc@m.in')
    upi.match(rid, 'ops@m.in')
    upi.decide(rid, 1, 'ops@m.in', lan='MCL19990000000011')
    upi.send(rid, 'ops@m.in')
    upi.approve(rid, 'chk@m.in')
    got = upi.upload_bank(
        bank(
            tmp_path,
            [
                ('24/11/2026', 'UPI/501000000001/UPI/9000001111@axl/FINO/AXL1', 3000),
                ('25/11/2026', 'UPI/501000000002/UPI/9000001111@axl/FINO/AXL2', 3000),
            ],
            name='s2.xlsx',
        ),
        's2.xlsx',
        'ICICI',
        'acc@m.in',
    )
    assert (got['in_file'], got['new'], got['already']) == (2, 1, 1)  # the overlapping credit is already in the bank master
    rid2 = upi.start_run('ops@m.in')
    upi.match(rid2, 'ops@m.in')
    rows = upi.get_run(rid2)['rows']
    assert [r['utr'] for r in rows] == ['501000000002']
    assert rows[0]['suggestions'][0]['lan'] == 'MCL19990000000011'  # payer memory: this UPI ID paid this LAN before
    # a credit that reaches the matching with its UTR already uploaded (e.g. a second bank account) is never sent twice
    rows = matching.match([{**rows[0], 'utr': '501000000001', 'n': 1}], {}, [], [], [], memory={},
                          uploaded={'501000000001': rid}, agents={}, decisions={})[0]
    assert rows[0]['status'] == Status.UPLOADED and rid in rows[0]['how']


def test_screenshots_posted_later_count_when_they_show_a_payment_in_the_period(tmp_path, people, fake_ocr):
    rid = statement_run(bank(tmp_path, [('24/11/2026', 'UPI/501000000001/UPI/a@ybl/SBI/Y', 3000)]), 's.xlsx')
    setup_inputs(tmp_path)
    whatsapp.save_messages([
        {'id': 'late', 'ts': '2026-12-04 12:03', 'sender': 'Agent', 'text': 'MCL19990000000011 KESHAVRAM',
         'images': [{'bytes': screenshot('501000000001', 3000, 'from Keshavram')}]},          # screenshot dated 24-11
        {'id': 'other', 'ts': '2026-12-05 10:00', 'sender': 'Agent', 'text': '',
         'images': [{'bytes': screenshot('501000000099', 500).replace(b'2026-11-24', b'2026-12-05')}]},
    ], 'Automation', 'ops@m.in', 'test')
    assert [s['msg_id'] for s in upi.run_screenshots(upi.get_run(rid))] == ['late']
    upi.match(rid, 'ops@m.in')
    row = upi.get_run(rid)['rows'][0]
    assert row['utr'] == '501000000001' and row['lan'] == 'MCL19990000000011'


def test_a_screenshot_of_a_credit_already_in_lms_is_linked_to_that_credit():
    credits = [{'n': 1, 'bank': 'ICICI', 'date': '2026-11-24', 'time': '10:30', 'amount': 3000.0, 'remark': 'UPI/501000000001/x',
                'kind': 'UPI', 'utr': '501000000001', 'vpa': '', 'payer': '', 'last4': '', 'ops_lan': ''}]
    shot = {'img_id': 'i1', 'msg_id': 'm1', 'ts': '2026-11-24 10:31', 'sender': 'A', 'caption': '', 'sha256': 'x',
            'ocr': json.loads(screenshot('501000000001', 3000))}
    rows, shots = matching.match(credits, {}, [{'utr': '501000000001', 'lan': 'MCL19990000000011'}], [shot], [],
                                 memory={}, uploaded={}, agents={}, decisions={})
    assert rows[0]['status'] == Status.IN_LMS and rows[0]['shot'] == 'i1'
    assert shots[0]['state'] == 'Matched to a credit' and shots[0]['credit'] == 1


def test_a_bank_download_that_says_it_is_one_cell_big_is_read_in_full(tmp_path):
    """ICICI's DetailedStatement.xlsx writes <dimension ref="A1"/>: every row must still be read."""
    import zipfile
    src = bank(tmp_path, [('01/11/2026', 'UPI/501000000001/UPI/a@ybl/SBI/Y', 500),
                          ('02/11/2026', 'UPI/501000000002/UPI/b@ybl/SBI/Y', 700)], name='src.xlsx')
    out = tmp_path / 'DetailedStatement.xlsx'
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(out, 'w') as zo:
        for item in zi.infolist():
            data = zi.read(item.filename)
            if item.filename.startswith('xl/worksheets/sheet'):
                data = re.sub(rb'<dimension ref="[^"]*"/>', b'<dimension ref="A1"/>', data)
            zo.writestr(item, data)
    assert [c['utr'] for c in readers.read_bank(str(out), 'ICICI')] == ['501000000001', '501000000002']


def test_repeated_non_upi_credits_are_all_kept_and_an_overlapping_day_is_not_added_twice(tmp_path, people):
    db.init()
    rows = [('01/08/2026', 'YESF262135993041', 1000), ('01/08/2026', 'YESF262135993041', 1000),
            ('01/08/2026', 'YESF262135993041', 2000), ('01/08/2026', 'UPI/501000000001/UPI/a@ybl/SBI/Y', 500)]
    got = upi.upload_bank(bank(tmp_path, rows, name='aug1.xlsx'), 'aug1.xlsx', 'ICICI', 'ops@m.in')
    assert (got['in_file'], got['new']) == (4, 4)  # two identical YESF credits are two credits
    more = rows + [('02/08/2026', 'YESF262135993041', 1000)]
    got = upi.upload_bank(bank(tmp_path, more, name='aug1-2.xlsx'), 'aug1-2.xlsx', 'ICICI', 'ops@m.in')
    assert (got['in_file'], got['new'], got['already']) == (5, 1, 4)


def test_a_raw_statement_uses_the_balance_so_overlapping_downloads_never_double_count(tmp_path, people):
    db.init()
    day1 = [('01/08/2026', 'YESF262135993041', 1000), ('01/08/2026', 'YESF262135993041', 1000),
            ('01/08/2026', 'TPSL-01/08/2026-NACH5287-ICIC', 12581)]
    day2 = [('02/08/2026', 'YESF262135993041', 1000), ('02/08/2026', 'UPI/501000000009/UPI/a@ybl/SBI/Y', 700)]

    def raw(rows, name, start=100000.0):       # a real download: the balance after every line
        bal, out = start, []
        for d, rem, amt in rows:
            bal += amt
            out.append((len(out) + 1, d, d, '', rem, 0, amt, bal))
        head = ['S No.', 'Value Date', 'Transaction Date', 'Cheque Number', 'Transaction Remarks',
                'Withdrawal Amount (INR )', 'Deposit Amount (INR )', 'Balance (INR )']
        return _book(tmp_path / name, 'Detailed Statement', head, out)

    assert upi.upload_bank(raw(day1[1:], 'part.xlsx', 101000.0), 'part.xlsx', 'ICICI', 'ops@m.in')['new'] == 2
    got = upi.upload_bank(raw(day1 + day2, 'both.xlsx'), 'both.xlsx', 'ICICI', 'ops@m.in')
    assert (got['in_file'], got['new'], got['already']) == (5, 3, 2)   # a file starting mid-day: only the new lines
    assert upi.master.counts()['total'] == 5


def test_bank_master_one_draft_at_a_time_and_exceptions_carry_forward(tmp_path, people, fake_ocr):
    setup_inputs(tmp_path)
    with pytest.raises(upi.UpiError, match='No open credits'):
        upi.start_run('ops@m.in')
    upi.upload_bank(bank(tmp_path, [('24/11/2026', 'UPI/501000000001/UPI/9000001111@axl/FINO/AXL1', 3000),
                                    ('24/11/2026', 'UPI/700000000020/UPI/z@ybl/SBI/Y', 650),
                                    ('24/11/2026', 'YESF262185858444', 52000)], name='d1.xlsx'), 'd1.xlsx', 'ICICI', 'ops@m.in')
    c = upi.master.counts()
    assert (c['total'], c['open'], c['carried']) == (3, 2, 0)  # the YESF credit is listed only
    rid = upi.start_run('ops@m.in')
    assert rid.startswith('UR-') and upi.master.counts()['open'] == 0
    with pytest.raises(upi.UpiError, match='still a draft'):
        upi.start_run('ops@m.in')
    # the next day's statement, uploaded while the run is open, waits for the next run
    d2 = bank(tmp_path, [('25/11/2026', 'UPI/700000000021/UPI/y@ybl/SBI/Y', 800)], name='d2.xlsx')
    upi.upload_bank(d2, 'd2.xlsx', 'ICICI', 'ops@m.in')
    assert upi.master.counts()['open'] == 1
    upi.match(rid, 'ops@m.in')
    n = next(r['n'] for r in upi.get_run(rid)['rows'] if r['utr'] == '501000000001')
    upi.decide(rid, n, 'ops@m.in', lan='MCL19990000000011')
    upi.send(rid, 'ops@m.in')
    upi.approve(rid, 'chk@m.in')
    st = {r['utr']: r for r in upi.master.rows_for_screen()}
    assert st['501000000001']['status'] == upi.Credit.APPROVED and st['501000000001']['lan'] == 'MCL19990000000011'
    assert st['501000000001']['note'] == 'LAN chosen by ops@m.in'       # not the old exception reason
    assert st['700000000020']['status'] == upi.Credit.OPEN and st['700000000020']['run_id'] == rid  # carried forward
    c = upi.master.counts()
    assert (c['open'], c['carried']) == (2, 1)
    upi.file_downloaded(rid, 'ops@m.in', 'AllCloud upload file')
    upi.mark_uploaded(rid, 'ops@m.in')
    assert {r['utr']: r for r in upi.master.rows_for_screen()}['501000000001']['status'] == upi.Credit.UPLOADED
    rid2 = upi.start_run('ops@m.in')
    assert rid2 != rid
    sm = upi.match(rid2, 'ops@m.in')
    assert sm['Credits in this run'] == 2 and sm['Carried forward'] == 1
    assert sm['Old exceptions'] == 2  # November 2026 credits are more than 30 days old
    assert all(r['note'].startswith('Old (') for r in upi.get_run(rid2)['rows'] if r['status'] == Status.EXCEPTION)
    # a rejected run gives its credits back as open
    upi.send(rid2, 'ops@m.in')
    upi.reject(rid2, 'chk@m.in', 'wrong')
    assert upi.master.counts()['open'] == 2
    xl = upi.master.excel(upi.master.rows_for_screen())
    assert xl[:2] == b'PK'


def test_send_back_reject_and_delete(tmp_path, people, fake_ocr):
    setup_inputs(tmp_path)
    rid = statement_run(
        bank(tmp_path, [('24/11/2026', 'UPI/700000000009/UPI/x@ybl/SBI/Y', 999)]), 's.xlsx', 'ICICI', 'acc@m.in'
    )
    upi.match(rid, 'ops@m.in')
    upi.send(rid, 'ops@m.in')
    with pytest.raises(upi.UpiError, match='Write a comment'):
        upi.send_back(rid, 'chk@m.in', ' ')
    upi.send_back(rid, 'chk@m.in', 'Check row 1')
    assert upi.get_run(rid)['status'] == 'REVIEW' and upi.get_run(rid)['comment'] == 'Check row 1'
    upi.send(rid, 'ops@m.in')
    upi.reject(rid, 'chk@m.in', 'Wrong statement')
    assert upi.get_run(rid)['status'] == 'REJECTED'
    rid2 = statement_run(
        bank(tmp_path, [('24/11/2026', 'UPI/700000000010/UPI/x@ybl/SBI/Y', 999)], name='t.xlsx'), 't.xlsx', 'ICICI', 'acc@m.in'
    )
    assert len(upi.get_run(rid2)['ckeys']) == 2  # the rejected run's credit came back as open
    with pytest.raises(upi.UpiError, match='Only the person who made this draft'):
        upi.discard(rid2, 'acc@m.in', False, 'wrong')
    upi.discard(rid2, 'ops@m.in', False, 'wrong file')
    assert upi.get_run(rid2)['status'] == 'DISCARDED' and upi.master.counts()['open'] == 2


def test_whatsapp_chat_export_zip(tmp_path, fake_ocr):
    db.init()
    z = tmp_path / 'chat.zip'
    with zipfile.ZipFile(z, 'w') as f:
        f.writestr(
            'WhatsApp Chat with Automation.txt',
            '24/11/26, 12:03 pm - Agent One: MCL19990000000011 KESHAVRAM\n'
            'second line\n'
            '24/11/26, 12:04 pm - Agent One: IMG-20261124-WA0001.jpg (file attached)\n'
            '24/11/26, 12:05 pm - Agent One: <Media omitted>\n',
        )
        f.writestr('IMG-20261124-WA0001.jpg', screenshot('501000000001', 3000))
    got = whatsapp.import_zip(str(z), 'Automation', 'ops@m.in')
    assert got == {'messages': 3, 'new_screenshots': 1}
    msgs = whatsapp.messages('2026-11-24', '2026-11-24')
    assert msgs[0]['text'] == 'MCL19990000000011 KESHAVRAM\nsecond line' and msgs[0]['ts'] == '2026-11-24 12:03'
    shots = whatsapp.screenshots('2026-11-24', '2026-11-24')
    assert shots[0]['ocr']['utr'] == '501000000001'
    assert whatsapp.import_zip(str(z), 'Automation', 'ops@m.in')['new_screenshots'] == 0  # nothing saved twice
    ios = tmp_path / 'ios.zip'
    with zipfile.ZipFile(ios, 'w') as f:
        f.writestr(
            '_chat.txt',
            '[24/11/26, 12:03:11 PM] Agent One: hello\n[24/11/26, 12:04:00 PM] Agent One: <attached: 00000012-PHOTO.jpg>\n',
        )
        f.writestr('00000012-PHOTO.jpg', screenshot('501000000003', 4000))
    assert whatsapp.parse_export(str(ios))[1]['images'] and whatsapp.parse_export(str(ios))[0]['ts'] == '2026-11-24 12:03'


def test_screenshots_are_encrypted_and_deleted_after_the_keep_period(tmp_path, fake_ocr, monkeypatch):
    from cryptography.fernet import Fernet

    monkeypatch.setenv('SCREENSHOT_KEY', Fernet.generate_key().decode())
    db.init()
    data = screenshot('501000000001', 3000)
    whatsapp.save_messages(
        [
            {'id': 'm1', 'ts': '2026-01-01 10:00', 'sender': 'R', 'text': '', 'images': [{'bytes': data}]},
            {'id': 'm2', 'ts': datetime.now().strftime('%Y-%m-%d %H:%M'), 'sender': 'R', 'text': '', 'images': [{'bytes': data}]},
        ],
        'G',
        'ops',
        'test',
    )
    raw = db.one('SELECT data, enc FROM upi.wa_images WHERE img_id=?', ('m1_1',))
    assert raw['enc'] == 1 and bytes(raw['data']) != data and upi.images.load('m1_1') == data
    assert upi.images.purge_old() == 1
    assert upi.images.load('m1_1') is None and upi.images.load('m2_1') == data


def test_upi_permissions_and_roles():
    db.init()
    for page in ('UPI · Home', 'UPI · Runs', 'UPI · New Run', 'UPI · Approvals', 'UPI · Agents', 'UPI · WhatsApp'):
        assert page in access.PAGES
    assert access.can('Accounts', 'upi.bank') and not access.can('Accounts', 'upi.run.create')
    assert access.can('Operations', 'upi.run.create') and not access.can('Operations', 'upi.run.approve')
    assert access.can('Checker', 'upi.run.approve') and not access.can('Checker', 'upi.whatsapp')
    assert access.can_open('Accounts', 'UPI · New Run') and not access.can_open('Checker', 'UPI · New Run')
    assert not access.can('Operations', 'admin.whatsapp') and access.can('Admin', 'admin.whatsapp')


def test_existing_database_gets_upi_access_once(monkeypatch):
    db.init()
    db.execute('UPDATE roles SET perms=? WHERE name=?', (json.dumps(['nach.home.view']), 'Accounts'))
    db.set_setting('upi_roles_seeded', '', 'test')
    access._cache.clear()
    access.init()
    assert access.can('Accounts', 'upi.bank') and access.can('Accounts', 'nach.home.view')
    db.execute('UPDATE roles SET perms=? WHERE name=?', (json.dumps(['nach.home.view']), 'Accounts'))  # Admin removes it later
    access._cache.clear()
    access.init()
    assert not access.can('Accounts', 'upi.bank')  # ... and it stays removed


def test_zip_keeps_screenshots_sent_in_the_same_minute(tmp_path, fake_ocr):
    db.init()
    z = tmp_path / 'chat.zip'
    with zipfile.ZipFile(z, 'w') as f:
        f.writestr(
            'chat.txt',
            ''.join(f'24/11/26, 12:03 pm - Ravi: IMG-{i}.jpg (file attached)\n' for i in range(3)),
        )
        for i in range(3):
            f.writestr(f'IMG-{i}.jpg', screenshot(f'50100000001{i}', 1000 + i))
    assert whatsapp.import_zip(str(z), 'G', 'ops')['new_screenshots'] == 3


def test_whatsapp_link_can_be_given_to_operations_by_role():
    db.init()
    assert access.can_open('Admin', 'UPI · WhatsApp') and not access.can_open('Operations', 'UPI · WhatsApp')
    perms = sorted(access.perms_of('Operations') | {'admin.whatsapp'})
    access.save_role('Operations', perms, 'Prepares results; links WhatsApp', 'admin', old_name='Operations')
    assert access.can_open('Operations', 'UPI · WhatsApp')
    from screens.navigation import OLD_PAGES

    assert OLD_PAGES['Admin · WhatsApp'] == 'UPI · WhatsApp'  # old links and saved sign-ins open the new place


def test_a_cut_off_utr_screenshot_at_the_same_minute_as_the_credit_is_paired():
    c = {'n': 1, 'bank': 'ICICI', 'date': '2026-11-24', 'time': '12:02', 'amount': 1500.0, 'remark': 'UPI/618800000001/x',
         'kind': 'UPI', 'utr': '618800000001', 'vpa': '', 'payer': '', 'last4': '', 'ops_lan': ''}
    o = {**json.loads(screenshot('', 1500, cut=True, time='12:02'))}
    shot = {'img_id': 'i1', 'msg_id': 'm1', 'ts': '2026-11-24 12:05', 'sender': 'A', 'caption': '', 'sha256': 'y', 'ocr': o}
    _rows, shots = matching.match([c], {}, [], [shot], [], memory={}, uploaded={}, agents={}, decisions={})
    assert shots[0]['state'] == 'Matched to a credit'

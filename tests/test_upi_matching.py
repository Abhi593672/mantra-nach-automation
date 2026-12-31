"""UPI matching rules (pure functions, made-up data)."""

from engine.upi import matching as M
from engine.upi.readers import kind_of, parse_remark
from engine.upi.rules import Shot, Status

DUE = {
    'MCL19990000000011': {
        'lan': 'MCL19990000000011',
        'product': 'SBL',
        'name': 'KESHAVRAM',
        'mobile': '9000001111',
        'alt_mobile': '',
        'emi': 3000.0,
        'overdue': 0.0,
        'executive': 'Ravi Kumar',
        'dpd': 0,
    },
    'MCL19990000000022': {
        'lan': 'MCL19990000000022',
        'product': 'SBL',
        'name': 'ROHIT MAURYA',
        'mobile': '9000002222',
        'alt_mobile': '',
        'emi': 4000.0,
        'overdue': 0.0,
        'executive': 'Ravi Kumar',
        'dpd': 0,
    },
    'MCL29990000000044': {
        'lan': 'MCL29990000000044',
        'product': 'SGL',
        'name': 'NITIN SHARMA',
        'mobile': '9000004229',
        'alt_mobile': '',
        'emi': 1000.0,
        'overdue': 0.0,
        'executive': 'Neha',
        'dpd': 0,
    },
    'MCL29990000000055': {
        'lan': 'MCL29990000000055',
        'product': 'SGL',
        'name': 'SITA RAJPUT',
        'mobile': '9000003333',
        'alt_mobile': '',
        'emi': 2500.0,
        'overdue': 0.0,
        'executive': 'Neha',
        'dpd': 0,
    },
}


def credit(n, utr, amount, date='2026-11-24', time='10:31', vpa='', last4='', payer='', kind='UPI'):
    return {
        'n': n,
        'bank': 'ICICI',
        'date': date,
        'time': time,
        'amount': amount,
        'remark': f'UPI/{utr}/x/{vpa}/BANK/ref',
        'kind': kind,
        'utr': utr,
        'vpa': vpa,
        'payer': payer,
        'last4': last4,
        'ops_lan': '',
    }


def shot(
    img,
    msg,
    utr,
    amount,
    text='',
    caption='',
    sender='Agent One',
    ts='2026-11-24 12:03',
    date='2026-11-24',
    time='10:30',
    success=True,
    payee=True,
    cut=False,
):
    return {
        'img_id': img,
        'msg_id': msg,
        'ts': ts,
        'sender': sender,
        'caption': caption,
        'sha256': img,
        'ocr': {
            'utr': utr,
            'utr_cut': cut,
            'amount': amount,
            'date': date,
            'time': time,
            'success': success,
            'payee_ok': payee,
            'lan': '',
            'text': text,
        },
    }


def msg(mid, text, sender='Agent One', ts='2026-11-24 12:03'):
    return {'msg_id': mid, 'ts': ts, 'sender': sender, 'text': text}


def test_bank_remark_both_layouts_and_kinds():
    a = parse_remark('UPI/621337289403/Sent using Payt/8375949984@pthd/Kotak Mahindra /PTM2f61')
    assert (a['utr'], a['vpa'], a['last4']) == ('621337289403', '8375949984@pthd', '9984')
    b = parse_remark('UPI/OMPRAKASH/7981882617-3@y/Payment fr/AIRTEL PAY/975918952782/YBL4819')
    assert (b['utr'], b['payer'], b['last4']) == ('975918952782', 'OMPRAKASH', '2617')
    assert parse_remark('UPI/593806945037/Payment from Ph/XX4318@axl/CANARA BANK/AXL')['last4'] == '4318'
    assert kind_of('UPI/1/2') == 'UPI' and kind_of('YESF262185858444') == 'YESF bulk'
    assert kind_of('NACH - PAYU') == kind_of('TPSL-05') == kind_of('RTGS CR-UTIB -PAYU PAYMENTS PVT LTD') == 'NACH / TPSL / PayU'


def test_utr_already_in_lms_needs_nothing():
    rows, _ = M.match([credit(1, '501000000001', 3000)], DUE, [{'utr': '501000000001', 'lan': 'MCL19990000000011'}], [], [])
    assert rows[0]['status'] == Status.IN_LMS and rows[0]['lan'] == 'MCL19990000000011'


def test_caption_lan_with_matching_screenshot_is_ready():
    s = shot('i1', 'm1', '501000000005', 2232, caption='MCL19990000000022 Bucket 61-90')
    rows, shots = M.match([credit(1, '501000000005', 2232)], DUE, [], [s], [msg('m1', s['caption'])])
    assert rows[0]['status'] == Status.READY and rows[0]['lan'] == 'MCL19990000000022'
    assert shots[0]['state'] == Shot.USED and rows[0]['customer'] == 'ROHIT MAURYA'


def test_name_on_screenshot_picks_the_right_lan_not_the_nearest_message():
    """As in the Automation group: all LAN texts first, then all screenshots. The last text before the screenshots
    belongs to another customer; the payer name on the screenshot decides."""
    msgs = [
        msg('t1', 'ZZ9XX0YY1AAA00001\tMCL19990000000011\t20000001\tKESHAVRAM .'),
        msg('t2', 'ZZ9XX0YY1AAA00002\tMCL19990000000022\t20000002\tROHIT MAURYA'),
        msg('t3', 'Prakash Nov emi part payment done MCL29990000000055'),
        msg('m1', ''),
    ]
    s = shot('i1', 'm1', '501000000001', 3000, text='Payment successful to M S SAVANI FINANCIALS 3,000 from Mr Keshavram')
    rows, _ = M.match([credit(1, '501000000001', 3000)], DUE, [], [s], msgs)
    assert rows[0]['status'] == Status.READY and rows[0]['lan'] == 'MCL19990000000011'
    assert 'name' in rows[0]['how']


def test_only_a_nearby_message_is_a_suggestion_not_a_decision():
    msgs = [msg('t1', 'MCL29990000000055'), msg('m1', '')]
    s = shot('i1', 'm1', '501000000007', 3000, text='Paid to SAVANI 3,000')
    rows, _ = M.match([credit(1, '501000000007', 3000)], DUE, [], [s], msgs)
    assert rows[0]['status'] == Status.EXCEPTION
    assert rows[0]['suggestions'][0]['lan'] == 'MCL29990000000055'


def test_two_lans_fit_is_an_exception_with_both_ranked():
    s = shot('i1', 'm1', '111122223333', 3000, caption='MCL19990000000011 MCL19990000000022')
    rows, _ = M.match([credit(1, '111122223333', 3000)], DUE, [], [s], [msg('m1', s['caption'])])
    assert rows[0]['status'] == Status.EXCEPTION and 'More than one LAN' in rows[0]['note']
    assert {x['lan'] for x in rows[0]['suggestions'][:2]} == {'MCL19990000000011', 'MCL19990000000022'}


def test_lan_not_in_due_report_gets_did_you_mean():
    s = shot('i1', 'm1', '501000000008', 8400, caption='MCL19990000000012')
    rows, _ = M.match([credit(1, '501000000008', 8400)], DUE, [], [s], [msg('m1', s['caption'])])
    assert rows[0]['status'] == Status.EXCEPTION and 'not in the Due Report' in rows[0]['note']
    assert any(x['lan'] == 'MCL19990000000011' and x['valid'] for x in rows[0]['suggestions'])


def test_same_screenshot_sent_again_is_used_once():
    a = shot('i1', 'm1', '501000000003', 4000, caption='MCL19990000000022', ts='2026-11-24 12:03')
    b = shot('i2', 'm2', '501000000003', 4000, caption='MCL19990000000022', ts='2026-12-30 21:59')
    rows, shots = M.match([credit(1, '501000000003', 4000)], DUE, [], [a, b], [msg('m1', a['caption']), msg('m2', b['caption'])])
    assert rows[0]['status'] == Status.READY
    assert [s['state'] for s in shots] == [Shot.USED, Shot.DUPLICATE] and shots[1]['dup_of'] == 'i1'


def test_cut_off_utr_matches_only_when_one_credit_fits():
    s = shot('i1', 'm1', '', 1500, caption='MCL29990000000044', time='12:02', cut=True)
    one = [credit(1, '618000000001', 1500, time='12:04'), credit(2, '618000000002', 1500, time='15:00')]
    rows, _ = M.match(one, DUE, [], [s], [msg('m1', s['caption'])])
    assert rows[0]['status'] == Status.READY and rows[0]['shot'] == 'i1' and rows[1]['shot'] == ''
    two = [credit(1, '618000000001', 1500, time='12:04'), credit(2, '618000000002', 1500, time='12:00')]
    rows, shots = M.match(two, DUE, [], [s], [msg('m1', s['caption'])])
    assert not any(r['shot'] for r in rows) and shots[0]['state'] == Shot.NO_CREDIT


def test_amount_or_date_differs_is_an_exception():
    s = shot('i1', 'm1', '501000000001', 3500, caption='MCL19990000000011')
    rows, _ = M.match([credit(1, '501000000001', 3000)], DUE, [], [s], [msg('m1', s['caption'])])
    assert rows[0]['status'] == Status.EXCEPTION and 'amount on the screenshot' in rows[0]['note']
    s = shot('i2', 'm2', '501000000002', 3000, caption='MCL19990000000011', date='2026-11-20')
    rows, _ = M.match([credit(1, '501000000002', 3000)], DUE, [], [s], [msg('m2', s['caption'])])
    assert rows[0]['status'] == Status.EXCEPTION and 'more than 1 day' in rows[0]['note']


def test_failed_or_wrong_payee_screenshots_are_not_used():
    a = shot('i1', 'm1', '111100002222', 3000, caption='MCL19990000000011', success=False)
    b = shot('i2', 'm2', '111100003333', 3000, caption='MCL19990000000011', payee=False)
    rows, shots = M.match(
        [credit(1, '111100002222', 3000), credit(2, '111100003333', 3000)],
        DUE,
        [],
        [a, b],
        [msg('m1', a['caption']), msg('m2', b['caption'])],
    )
    assert [s['state'] for s in shots] == [Shot.NOT_PAID, Shot.WRONG_PAYEE]
    assert all(r['status'] == Status.EXCEPTION for r in rows)


def test_no_screenshot_needs_two_strong_bank_signals():
    seen_twice = {'payer@ybl': {'MCL29990000000044': 2}}
    rows, _ = M.match([credit(1, '700000000001', 1000, vpa='payer@ybl', last4='4229')], DUE, [], [], [], memory=seen_twice)
    assert rows[0]['status'] == Status.READY and rows[0]['lan'] == 'MCL29990000000044'
    seen_once = {'payer@ybl': {'MCL29990000000044': 1}}
    rows, _ = M.match([credit(1, '700000000001', 1000, vpa='payer@ybl', last4='4229')], DUE, [], [], [], memory=seen_once)
    assert rows[0]['status'] == Status.EXCEPTION and rows[0]['suggestions'][0]['lan'] == 'MCL29990000000044'


def test_people_decide_and_earlier_uploads_are_never_sent_again():
    c = [credit(1, '800000000001', 3000), credit(2, '800000000002', 4000), credit(3, '800000000003', 50)]
    rows, _ = M.match(
        c,
        DUE,
        [],
        [],
        [],
        uploaded={'800000000003': 'UR-20261230-001'},
        decisions={'1': {'lan': 'MCL19990000000011', 'by': 'ops'}, '2': {'leave': 'refund', 'by': 'ops'}},
    )
    assert (rows[0]['status'], rows[0]['lan'], rows[0]['decided_by']) == (Status.READY, 'MCL19990000000011', 'ops')
    assert (rows[1]['status'], rows[1]['note']) == (Status.LEFT_OUT, 'refund')
    assert rows[2]['status'] == Status.UPLOADED


def test_non_upi_credits_are_listed_only_and_a_repeated_utr_is_left_out():
    c = [credit(1, '', 50000, kind='YESF bulk'), credit(2, '900000000001', 100), credit(3, '900000000001', 100)]
    rows, _ = M.match(c, DUE, [], [], [])
    assert rows[0]['status'] == Status.NOT_UPI and rows[2]['status'] == Status.LEFT_OUT
    sm = M.summary(rows)
    assert sm['Not UPI (listed only)'] == 1 and sm['UPI credits'] == 2


def test_name_matching_tolerates_spelling_and_ignores_noise():
    assert M.name_on('Keshavram .', 'paid by mr keshavram')
    assert M.name_on('ROHIT MAURYA', 'From ROHIT MOURYA (SBI)')
    assert not M.name_on('NITIN SHARMA', 'paid by nitin verma')
    assert not M.name_on('EMI payment done', 'emi payment done')
    assert M.lans_in('LAN MCL 1999 0000 000011 paid') == ['MCL19990000000011']


def test_short_typo_lan_is_reported_and_statement_without_times_still_pairs_a_cut_utr():
    s = shot('i1', 'm1', '501000000008', 8400, text='From Mohan Lal Jha', ts='2026-11-24 12:04')
    msgs = [msg('t1', 'Mohan Lal jha MCL000999'), msg('m1', '', ts='2026-11-24 12:04')]
    rows, _ = M.match([credit(1, '501000000008', 8400)], DUE, [], [s], msgs)
    assert rows[0]['status'] == Status.EXCEPTION and rows[0]['note'] == 'LAN not in the Due Report: MCL000999'
    cut = shot('i2', 'm2', '', 1500, caption='MCL29990000000044', cut=True, time='12:02')
    rows, _ = M.match([credit(1, '618000000001', 1500, time='')], DUE, [], [cut], [msg('m2', cut['caption'])])
    assert rows[0]['shot'] == 'i2' and rows[0]['status'] == Status.READY


def test_ocr_reads_amounts_with_odd_rupee_symbols():
    from engine.upi.ocr import fields

    for line in ('₹3,000', '天3,000', 'R3,000', '#3,000', '3,000'):
        assert fields(['Paid to', 'M S SAVANI FINANCIALS', line, 'Completed', 'UTR: 501000000001'])['amount'] == 3000
    f = fields(['Paytm', 'OneThousandFiveHundred', 'Rupees', 'Paid Successfully', '24 Nov, 12:02 PM  Ref No: 618...'], 2026)
    assert (f['amount'], f['utr'], f['utr_cut'], f['date'], f['time']) == (1500, '', True, '2026-11-24', '12:02')

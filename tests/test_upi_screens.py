"""Open every page for every role (Streamlit AppTest): no page may fail, and each role sees only its pages."""

import os
import time

import pytest

from engine import db

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = [
    'home',
    'NACH · Home',
    'NACH · Runs',
    'NACH · New Run',
    'NACH · Approvals',
    'NACH · Master Upload',
    'UPI · Home',
    'UPI · Runs',
    'UPI · New Run',
    'UPI · Approvals',
    'UPI · Agents',
    'UPI · Run',
    'Admin · Members',
    'Admin · Roles',
    'Admin · Settings',
    'Admin · Log',
    'UPI · WhatsApp',
]


def _open(page, role, user):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(os.path.join(ROOT, 'app.py'), default_timeout=60)
    at.session_state.user, at.session_state.role, at.session_state.name = user, role, user
    at.session_state.last_seen, at.session_state.reminder_checked = time.time(), True
    at.session_state.page = page
    at.run()
    return at


@pytest.mark.parametrize('role', ['Admin', 'Operations', 'Checker', 'Accounts'])
def test_every_page_opens_for_every_role(role):
    db.init()
    db.add_user(f'{role.lower()}@m.in', 'Pw@12345678', role, email=f'{role.lower()}@m.in', must_change=0)
    db.set_setting('show_upi', 'on', 'test')
    for page in PAGES:
        at = _open(page, role, f'{role.lower()}@m.in')
        assert not at.exception, f'{role} · {page}: {at.exception}'
        menu = [b.label for b in at.sidebar.button]
        if role == 'Checker':
            assert not any(lbl.startswith('New reconciliation') for lbl in menu)
        if role == 'Accounts':
            assert any(lbl.startswith('New reconciliation') for lbl in menu) and not any(
                lbl.startswith('UPI approvals') for lbl in menu
            )


def test_upi_hidden_when_switched_off():
    db.init()
    at = _open('UPI · Home', 'Admin', 'admin')
    assert not at.exception
    assert not any(b.label.startswith('UPI home') for b in at.sidebar.button)


def test_pages_with_a_result_in_each_state(tmp_path, monkeypatch):
    """A matched draft with an exception, a result waiting for approval and an approved one: every page draws them."""
    import json

    from engine import upi
    from engine.upi import ocr, whatsapp
    from tests.test_upi_runs import bank, screenshot, setup_inputs, statement_run

    monkeypatch.setattr(ocr, 'read', lambda data, year=None: {**json.loads(data), 'error': ''})
    db.init()
    for u, r in (('acc@m.in', 'Accounts'), ('ops@m.in', 'Operations'), ('chk@m.in', 'Checker')):
        db.add_user(u, 'Pw@12345678', r, email=u, must_change=0)
    db.set_setting('show_upi', 'on', 'test')
    setup_inputs(tmp_path)
    whatsapp.save_messages(
        [
            {
                'id': 'm1',
                'ts': '2026-11-24 12:04',
                'sender': 'Agent One',
                'text': 'MCL19990000000011',
                'images': [{'bytes': screenshot('501000000001', 3000)}],
            }
        ],
        'Automation',
        'ops@m.in',
        'test',
    )
    rows = [('24/11/2026', 'UPI/501000000001/UPI/a@ybl/SBI/Y', 3000), ('24/11/2026', 'UPI/700000000001/UPI/b@ybl/SBI/Y', 500)]
    approved = statement_run(bank(tmp_path, rows, name='a.xlsx'), 'a.xlsx', 'ICICI', 'acc@m.in')
    upi.match(approved, 'ops@m.in')
    upi.send(approved, 'ops@m.in')
    upi.approve(approved, 'chk@m.in')
    pending = statement_run(
        bank(tmp_path, [('25/11/2026', 'UPI/700000000002/UPI/c@ybl/SBI/Y', 700)], name='b.xlsx'), 'b.xlsx', 'ICICI', 'acc@m.in'
    )
    upi.match(pending, 'ops@m.in')
    upi.send(pending, 'ops@m.in')
    draft = statement_run(
        bank(tmp_path, [('26/11/2026', 'UPI/700000000003/UPI/d@ybl/SBI/Y', 900)], name='c.xlsx'), 'c.xlsx', 'ICICI', 'acc@m.in'
    )
    upi.match(draft, 'ops@m.in')
    for role, user, page, open_id, must in [
        ('Operations', 'ops@m.in', 'UPI · New Run', None, 'Check and fix'),
        ('Operations', 'ops@m.in', 'UPI · Home', None, 'Waiting for you'),
        ('Operations', 'ops@m.in', 'UPI · Run', approved, 'Mark as uploaded to AllCloud'),
        ('Checker', 'chk@m.in', 'UPI · Approvals', None, 'Your decision'),
        ('Checker', 'chk@m.in', 'UPI · Run', pending, 'Your decision'),
        ('Accounts', 'acc@m.in', 'UPI · New Run', None, 'Bank statement'),
        ('Operations', 'ops@m.in', 'UPI · Bank', None, 'Bank master'),
        ('Accounts', 'acc@m.in', 'UPI · Bank', None, 'open for the next run'),
        ('Admin', 'admin', 'UPI · WhatsApp', None, 'Number and groups'),
        ('Operations', 'ops@m.in', 'home', None, 'UPI result'),
    ]:
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file(os.path.join(ROOT, 'app.py'), default_timeout=60)
        at.session_state.user, at.session_state.role, at.session_state.name = user, role, user
        at.session_state.last_seen, at.session_state.reminder_checked = time.time(), True
        at.session_state.page = page
        if open_id:
            at.session_state.upi_open = open_id
        at.run()
        assert not at.exception, f'{role} · {page}: {at.exception}'
        text = ' '.join(str(m.value) for m in at.markdown) + ' '.join(b.label for b in at.button)
        assert must in text, f'{role} · {page}: "{must}" not shown'


def test_buttons_match_approve_and_send_back(tmp_path, monkeypatch):
    import json

    from streamlit.testing.v1 import AppTest

    from engine import upi
    from engine.upi import ocr
    from tests.test_upi_runs import bank, setup_inputs, statement_run

    monkeypatch.setattr(ocr, 'read', lambda data, year=None: {**json.loads(data), 'error': ''})
    db.init()
    for u, r in (('acc@m.in', 'Accounts'), ('ops@m.in', 'Operations'), ('chk@m.in', 'Checker')):
        db.add_user(u, 'Pw@12345678', r, email=u, must_change=0)
    db.set_setting('show_upi', 'on', 'test')
    setup_inputs(tmp_path)
    rid = statement_run(
        bank(tmp_path, [('24/11/2026', 'UPI/501000000005/UPI/m@ybl/SBI/Y', 2232)]), 's.xlsx', 'ICICI', 'acc@m.in'
    )

    def page(role, user, pid):
        at = AppTest.from_file(os.path.join(ROOT, 'app.py'), default_timeout=60)
        at.session_state.user, at.session_state.role, at.session_state.name = user, role, user
        at.session_state.last_seen, at.session_state.reminder_checked = time.time(), True
        at.session_state.page = pid
        return at.run()

    from engine.upi import whatsapp
    from tests.test_upi_runs import screenshot
    whatsapp.save_messages([{'id': 'w1', 'ts': '2026-11-24 12:00', 'sender': 'Agent', 'text': 'MCL19990000000033 ANIL',
                             'images': [{'bytes': screenshot('501000000005', 2232)}]}], 'Automation', 'ops@m.in', 'test')
    at = page('Operations', 'ops@m.in', 'UPI · New Run')
    text = ' '.join(str(m.value) for m in at.markdown)
    assert 'OCR read:' in text and 'MCL19990000000033' in text      # the screenshot viewer, before Match
    assert any('See the bank master' in e.label for e in at.expander) and at.dataframe
    next(b for b in at.button if b.label == 'Match').click().run()
    assert not at.exception and upi.get_run(rid)['summary']['Already in LMS'] == 1
    at = page('Operations', 'ops@m.in', 'UPI · New Run')
    assert 'Bank credit:' in ' '.join(str(m.value) for m in at.markdown)   # after Match: its bank credit and LAN
    at = page('Operations', 'ops@m.in', 'UPI · New Run')
    next(c for c in at.checkbox if c.label.startswith('I have checked')).check().run()
    next(b for b in at.button if b.label == 'Send for approval').click().run()
    assert not at.exception and upi.get_run(rid)['status'] == 'PENDING'
    at = page('Checker', 'chk@m.in', 'UPI · Approvals')
    at.text_input(key='upi_ap_c_' + rid).input('Recheck the statement').run()
    next(b for b in at.button if b.label == 'Send back to fix').click().run()
    assert not at.exception and upi.get_run(rid)['status'] == 'REVIEW'
    upi.send(rid, 'ops@m.in')
    at = page('Checker', 'chk@m.in', 'UPI · Approvals')
    next(b for b in at.button if b.label == 'Approve').click().run()
    assert not at.exception and upi.get_run(rid)['status'] == 'CHECKED'  # nothing for AllCloud: checked and closed

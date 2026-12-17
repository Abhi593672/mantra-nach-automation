"""Members sign in with their email ID; Admin sets the starting password; old usernames keep working."""

import pytest

from engine import db

PW = 'Start@12345'


def test_first_admin_comes_from_the_secrets_not_the_code(monkeypatch):
    email, pw = db.first_admin()
    db.init()
    assert db.find_user(email)['username'] == 'admin'
    ok, info = db.login(email.upper(), pw)
    assert ok and info['username'] == 'admin' and info['must_change']


def test_no_secrets_no_admin(monkeypatch):
    monkeypatch.delenv('FIRST_ADMIN_PASSWORD')
    db.init()
    assert not db.has_users()


def test_member_added_by_admin_signs_in_with_email_and_must_change():
    db.init()
    db.add_user('priya@mantracapital.in', PW, 'Checker', full_name='Priya', email='Priya@MantraCapital.in')
    ok, info = db.login(' priya@mantracapital.in ', PW)
    assert ok and info['role'] == 'Checker' and info['must_change'] and info['name'] == 'Priya'
    db.set_password(info['username'], 'Own@pass987', must_change=0)
    ok, info = db.login('priya@mantracapital.in', 'Own@pass987')
    assert ok and not info['must_change']


def test_old_username_still_works_until_email_given():
    db.init()
    db.add_user('abhinav.ops', PW, 'Operations')
    assert db.login('abhinav.ops', PW)[0]
    db.set_email('abhinav.ops', 'ops@mantracapital.in')
    ok, info = db.login('ops@mantracapital.in', PW)
    assert ok and info['username'] == 'abhinav.ops'


def test_wrong_password_and_lock():
    db.init()
    db.add_user('a@b.in', PW, 'Operations', email='a@b.in')
    for _ in range(db.MAX_FAILS):
        ok, info = db.login('a@b.in', 'nope')
    assert not ok and 'locked' in info['error']
    db.reset_password('a@b.in', 'Reset@99999')
    ok, info = db.login('a@b.in', 'Reset@99999')
    assert ok and info['must_change']


def test_email_checks():
    db.init()
    db.add_user('x@y.in', PW, 'Accounts', email='x@y.in')
    assert db.valid_email('Name.Surname@mantracapital.in')
    assert not db.valid_email('name@') and not db.valid_email('no-at-sign')
    assert db.email_taken('X@Y.in') and not db.email_taken('x@y.in', except_user='x@y.in')
    assert not db.login('unknown@y.in', PW)[0]


def test_writes_in_one_block_are_all_or_nothing():
    db.init()
    with pytest.raises(RuntimeError), db.conn() as c:
        c.execute('INSERT INTO settings VALUES(?,?,?,?)', ('k1', 'v', 'u', db.now()))
        raise RuntimeError('stop')
    assert db.one('SELECT 1 x FROM settings WHERE key=?', ('k1',)) is None
    with db.conn() as c:
        c.execute('INSERT INTO settings VALUES(?,?,?,?)', ('k2', 'v', 'u', db.now()))
    assert db.get_setting('k2') == 'v'


def test_queries_with_a_literal_percent_sign():
    db.init()
    db.audit('u', 'NR-20261217-001', 'NACH run approved', '1 row')
    assert db.rows("SELECT action FROM audit WHERE session_id LIKE 'NR-%'")[0]['action'] == 'NACH run approved'
    assert db.rows('SELECT action FROM audit WHERE session_id LIKE ? OR action LIKE ?', ('NR-%', 'NACH%'))


def test_stay_signed_in_key_reopens_last_page():
    db.init()
    db.add_user('ops@m.in', PW, 'Operations', email='ops@m.in', must_change=0)
    key = db.new_login('ops@m.in')
    db.touch_login(key, 'NACH · Review')
    info = db.resume_login(key, 1200, 8 * 3600)
    assert info['username'] == 'ops@m.in' and info['role'] == 'Operations' and info['page'] == 'NACH · Review'
    assert db.resume_login('made-up-key', 1200, 8 * 3600) is None
    assert db.one('SELECT 1 x FROM login_keys WHERE key_hash=?', (key,)) is None   # only a hash is stored


def test_stay_signed_in_key_stops_working():
    db.init()
    db.add_user('chk@m.in', PW, 'Checker', email='chk@m.in', must_change=0)
    k1 = db.new_login('chk@m.in')
    db.end_login(k1)                                    # sign out
    assert db.resume_login(k1, 1200, 8 * 3600) is None
    k2 = db.new_login('chk@m.in')
    db.execute('UPDATE login_keys SET last_seen=last_seen-1300')   # idle more than 20 minutes
    assert db.resume_login(k2, 1200, 8 * 3600) is None
    k3 = db.new_login('chk@m.in')
    db.execute('UPDATE login_keys SET created=created-9*3600')     # older than 8 hours
    assert db.resume_login(k3, 1200, 8 * 3600) is None
    k4 = db.new_login('chk@m.in')
    db.reset_password('chk@m.in', 'Reset@99999')        # Admin reset: signed out everywhere
    assert db.resume_login(k4, 1200, 8 * 3600) is None
    db.set_password('chk@m.in', 'Own@pass987', must_change=0)
    k5 = db.new_login('chk@m.in')
    db.set_active('chk@m.in', False)                     # disabled member
    assert db.resume_login(k5, 1200, 8 * 3600) is None

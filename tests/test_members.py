"""Member changes made from the Admin page and the sign-in page: every check lives in engine/members.py."""

import pytest

from engine import db, members
from engine.members import MemberError


def setup_function():
    db.init()


def test_add_with_password_checks_everything_then_adds():
    with pytest.raises(MemberError, match='name'):
        members.add_with_password('a@example.com', ' ', 'Checker', 'Good-Pass@2026', 'Good-Pass@2026', 'boss')
    with pytest.raises(MemberError, match='valid email'):
        members.add_with_password('not-an-email', 'Asha', 'Checker', 'Good-Pass@2026', 'Good-Pass@2026', 'boss')
    with pytest.raises(MemberError, match='not the same'):
        members.add_with_password('a@example.com', 'Asha', 'Checker', 'Good-Pass@2026', 'Other-Pass@2026', 'boss')
    with pytest.raises(MemberError):
        members.add_with_password('a@example.com', 'Asha', 'Checker', 'short', 'short', 'boss')
    msg = members.add_with_password(' A@Example.com ', 'Asha', 'Checker', 'Good-Pass@2026', 'Good-Pass@2026', 'boss')
    assert 'a@example.com' in msg
    u = db.one('SELECT role, must_change FROM users WHERE username=?', ('a@example.com',))
    assert u['role'] == 'Checker' and u['must_change'] == 1
    with pytest.raises(MemberError, match='already has an account'):
        members.add_with_password('a@example.com', 'Asha', 'Checker', 'Good-Pass@2026', 'Good-Pass@2026', 'boss')


def test_admin_reset_email_change_and_disable():
    members.add_with_password('b@example.com', 'Ben', 'Checker', 'Good-Pass@2026', 'Good-Pass@2026', 'boss')
    with pytest.raises(MemberError, match='not the same'):
        members.admin_reset('b@example.com', 'New-Pass@2026', 'x', 'boss')
    members.admin_reset('b@example.com', 'New-Pass@2026', 'New-Pass@2026', 'boss')
    assert db.login('b@example.com', 'New-Pass@2026')[0]
    with pytest.raises(MemberError, match='valid email'):
        members.set_email('b@example.com', 'nope', 'boss')
    members.set_email('b@example.com', 'ben@example.com', 'boss')
    assert db.one('SELECT email FROM users WHERE username=?', ('b@example.com',))['email'] == 'ben@example.com'
    members.set_active('b@example.com', False, 'boss')
    assert not db.login('ben@example.com', 'New-Pass@2026')[0]
    members.set_active('b@example.com', True, 'boss')
    only_admin = db.one("SELECT username FROM users WHERE role='Admin'")['username']
    with pytest.raises(MemberError, match='only active Admin'):
        members.set_active(only_admin, False, 'boss')
    actions = {r['action'] for r in db.rows('SELECT action FROM audit')}
    assert {'Member added', 'Password reset', 'Email ID changed', 'User disabled', 'User enabled'} <= actions


def test_own_password_change_and_reset_code_steps():
    members.add_with_password('c@example.com', 'Cara', 'Checker', 'Start-Pass@2026', 'Start-Pass@2026', 'boss')
    with pytest.raises(MemberError):
        same = 'Start-Pass@2026'                               # the new password may not be the temporary one
        members.change_own_password('c@example.com', same, same, same)
    members.change_own_password('c@example.com', 'Cara-Pass@2026', 'Cara-Pass@2026', 'Start-Pass@2026')
    assert db.one('SELECT must_change FROM users WHERE username=?', ('c@example.com',))['must_change'] == 0
    members.send_reset_code('nobody@example.com')                     # no error, no hint either way
    user, code = db.start_reset('c@example.com')
    with pytest.raises(MemberError, match='not the same'):
        members.reset_with_code('c@example.com', code, 'Next-Pass@2026', 'x')
    with pytest.raises(MemberError, match='wrong or has expired'):
        members.reset_with_code('c@example.com', '000000' if code != '000000' else '111111', 'Next-Pass@2026', 'Next-Pass@2026')
    members.reset_with_code('c@example.com', code, 'Next-Pass@2026', 'Next-Pass@2026')
    assert db.login('c@example.com', 'Next-Pass@2026')[0]

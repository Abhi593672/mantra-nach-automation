"""Invites: a member added with no password sets it from an emailed link (once, within 24 hours)."""

import re

import pytest

from engine import db, mail, members
from engine.members import InviteError


@pytest.fixture
def outbox(monkeypatch):
    db.init()
    sent = []
    monkeypatch.setenv('BREVO_API_KEY', 'test-key-not-real')
    monkeypatch.setenv('MAIL_FROM', 'portal@example.com')
    monkeypatch.setattr(mail, '_post', lambda to, subject, body: (sent.append((tuple(to), subject, body)), (True, 'ok'))[1])
    db.set_setting('portal_url', 'https://portal.example.com/', 'test')
    return sent


def _token(body):
    return re.search(r'invite=([A-Za-z0-9_-]+)', body).group(1)


def test_invite_link_sets_the_password_once(outbox):
    msg = members.invite('Meera@Example.com', 'Meera', 'Checker', 'admin', 'Abhinav')
    assert 'Invite sent to meera@example.com' in msg
    to, subject, body = outbox[-1]
    assert to == ('meera@example.com',) and 'invited' in subject and 'https://portal.example.com/?invite=' in body
    assert members.invite_status('meera@example.com')[0] == 'Invited'
    ok, info = db.login('meera@example.com', 'anything')
    assert not ok and 'invite link' in info['error']                        # cannot sign in before setting a password
    assert 'meera@example.com' not in mail.emails_of(usernames=('meera@example.com',))   # no work emails yet
    token = _token(body)
    assert members.accept_invite(token, 'short')[0] is False
    ok, u = members.accept_invite(token, 'Meera-Pass@2026')
    assert ok and u['role'] == 'Checker' and u['invited_by'] == 'admin'
    assert db.login('meera@example.com', 'Meera-Pass@2026')[0] and members.invite_status('meera@example.com') is None
    assert members.accept_invite(token, 'Other-Pass@2026')[0] is False           # the link works once
    members.joined(u)                                                        # the Admin who invited is told
    assert any(s.startswith('Meera has joined') for _, s, _ in outbox)


def test_resend_replaces_the_link_and_links_expire(outbox, monkeypatch):
    members.invite('ravi@example.com', 'Ravi', 'Operations', 'admin', 'Abhinav')
    old = _token(outbox[-1][2])
    members.resend('ravi@example.com', 'admin', 'Abhinav')
    new = _token(outbox[-1][2])
    assert 'replaced' in members.invite_for(old)[1]
    real = members.time.time
    monkeypatch.setattr(members.time, 'time', lambda: real() + members.INVITE_HOURS * 3600 + 5)
    assert 'expired' in members.invite_for(new)[1]
    assert members.invite_status('ravi@example.com')[0] == 'Invite expired'


def test_cancel_removes_a_member_who_never_joined(outbox):
    members.invite('typo@exmple.com', 'Typo', 'Checker', 'admin', 'Abhinav')
    members.cancel('typo@exmple.com', 'admin')
    assert db.one('SELECT 1 AS x FROM users WHERE username=?', ('typo@exmple.com',)) is None
    with pytest.raises(InviteError, match='already joined'):
        members.cancel(db.one("SELECT username FROM users WHERE role='Admin'")['username'], 'admin')


def test_invite_needs_email_set_up_and_a_new_email_id(outbox, monkeypatch):
    with pytest.raises(InviteError, match='already has an account'):
        members.invite('first.admin@example.com', 'X', 'Checker', 'admin', 'A')
    monkeypatch.delenv('BREVO_API_KEY')
    with pytest.raises(InviteError, match='not set up'):
        members.invite('new@example.com', 'New', 'Checker', 'admin', 'A')


def test_forgot_password_code_also_completes_an_invite(outbox):
    members.invite('asha@example.com', 'Asha', 'Checker', 'admin', 'Abhinav')
    user, code = db.start_reset('asha@example.com')
    assert db.finish_reset('asha@example.com', code, 'Asha-Pass@2026')[0]
    assert members.invite_status('asha@example.com') is None and db.login('asha@example.com', 'Asha-Pass@2026')[0]

"""Email notices: who gets which email, and that email never breaks a run step. Brevo is faked; nothing is sent."""

import pytest

from engine import db, mail, nach

from .test_run import run  # noqa: F401  (the shared run fixture)


@pytest.fixture
def outbox(monkeypatch):
    sent = []

    def fake_post(to, subject, html_body):
        sent.append((tuple(to), subject))
        return True, 'ok'

    monkeypatch.setenv('BREVO_API_KEY', 'test-key-not-real')
    monkeypatch.setenv('MAIL_FROM', 'portal@example.com')
    monkeypatch.setattr(mail, '_post', fake_post)

    def go(target):  # send in the test thread so results are ready at once
        target()
    monkeypatch.setattr(mail.threading, 'Thread', lambda target, daemon: type('T', (), {'start': lambda self: go(target)})())
    people = (('ops', 'Operations', 'ops@example.com'), ('ops2', 'Operations', 'ops2@example.com'),
              ('chk', 'Checker', 'chk@example.com'), ('chk2', 'Checker', None), ('boss', 'Admin', 'boss@example.com'))
    for name, role, email in people:
        db.add_user(name, 'Xx-12345678!', role, full_name=name, must_change=0, email=email)
    return sent


def test_no_key_means_no_email_and_the_run_still_works(run, monkeypatch):  # noqa: F811
    monkeypatch.delenv('BREVO_API_KEY', raising=False)
    assert not mail.configured()
    ok, why = mail.send(['a@example.com'], 's', 'b')
    assert not ok and 'not set up' in why
    nach.generate(run, {}, 'ops')
    assert nach.get_run(run)['status'] == 'PENDING'


def test_sent_for_approval_tells_checkers_and_admins_not_the_maker(run, outbox):  # noqa: F811
    nach.generate(run, {}, 'ops')
    assert len(outbox) == 1
    to, subject = outbox[0]
    assert set(to) == {'chk@example.com', 'boss@example.com', 'first.admin@example.com'}  # chk2 has no email ID
    assert subject.startswith('Waiting for your approval')


def test_approved_and_sent_back_go_to_the_owner(run, outbox):  # noqa: F811
    nach.generate(run, {}, 'ops')
    nach.send_back(run, 'chk', 'Check row 4')
    assert outbox[-1] == (('ops@example.com',), outbox[-1][1]) and outbox[-1][1].startswith('Sent back')
    nach.generate(run, {}, 'ops')
    nach.approve(run, 'chk')
    assert outbox[-1][0] == ('ops@example.com',) and outbox[-1][1].startswith('Approved')
    logged = [r['action'] for r in db.rows('SELECT action FROM audit WHERE action LIKE ?', ('Email%',))]
    assert logged.count('Email sent') == 4


def test_hand_over_tells_the_new_owner(run, outbox):  # noqa: F811
    nach.generate(run, {}, 'ops')
    nach.hand_over(run, 'ops2', 'boss', 'on leave')
    assert outbox[-1][0] == ('ops2@example.com',) and outbox[-1][1].startswith('Handed to you')


def test_admin_can_switch_email_off(run, outbox):  # noqa: F811
    db.set_setting('email_on', 'off', 'boss')
    nach.generate(run, {}, 'ops')
    assert outbox == []


def test_a_brevo_failure_is_logged_and_does_not_stop_the_run(run, outbox, monkeypatch):  # noqa: F811
    monkeypatch.setattr(mail, '_post', lambda to, subject, body: (False, 'Brevo refused it (HTTP 401) Key not found'))
    nach.generate(run, {}, 'ops')
    assert nach.get_run(run)['status'] == 'PENDING'
    r = db.one('SELECT detail FROM audit WHERE action=?', ('Email not sent',))
    assert 'HTTP 401' in r['detail']


def test_approval_off_sends_nothing(run, outbox):  # noqa: F811
    db.set_setting('nach_approval', 'off', 'boss')
    nach.generate(run, {}, 'ops')
    assert outbox == []

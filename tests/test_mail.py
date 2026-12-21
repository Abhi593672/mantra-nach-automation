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


def _mail(outbox, start):
    return {subject.split(':')[0]: set(to) for to, subject in outbox if subject.startswith(start)}


def test_approved_and_sent_back_go_to_the_owner_and_others_hear_it_is_decided(run, outbox):  # noqa: F811
    nach.generate(run, {}, 'ops')
    nach.send_back(run, 'chk', 'Check row 4')
    assert ('ops@example.com',) in [to for to, s in outbox if s.startswith('Changes needed')]
    no_action = [set(to) for to, s in outbox if s.startswith('No action needed')]
    assert no_action and 'chk@example.com' not in no_action[-1] and 'ops@example.com' not in no_action[-1]
    nach.generate(run, {}, 'ops')
    nach.approve(run, 'chk')
    assert ('ops@example.com',) in [to for to, s in outbox if s.startswith('Approved')]
    logged = [r['action'] for r in db.rows('SELECT action FROM audit WHERE action LIKE ?', ('Email%',))]
    assert logged.count('Email sent') == len(outbox)


def test_done_tells_the_checker_and_admins(run, outbox):  # noqa: F811
    nach.generate(run, {}, 'ops')
    nach.approve(run, 'chk')
    nach.file1_downloaded(run, 'ops')
    nach.mark_uploaded(run, 'ops')
    to = [set(t) for t, s in outbox if s.startswith('Completed')][-1]
    assert 'chk@example.com' in to and 'boss@example.com' in to and 'ops@example.com' not in to


def test_discarding_a_sent_back_run_tells_that_checker(run, outbox):  # noqa: F811
    nach.generate(run, {}, 'ops')
    nach.send_back(run, 'chk', 'Wrong file')
    nach.discard(run, 'ops', False, 'Will upload a new file')
    assert [t for t, s in outbox if s.startswith('Discarded')][-1] == ('chk@example.com',)


def test_each_notice_can_be_switched_off(run, outbox):  # noqa: F811
    db.set_setting('notice_nach.waiting', 'off', 'boss')
    nach.generate(run, {}, 'ops')
    assert not any(s.startswith('Waiting for your approval') for _, s in outbox)
    assert mail.notice_on('nach.approved') and not mail.notice_on('nach.waiting')


def test_daily_reminder_for_runs_waiting_over_24_hours(run, outbox, monkeypatch):  # noqa: F811
    from engine.nach import notify
    nach.generate(run, {}, 'ops')
    db.execute('UPDATE nach_runs SET done_at=? WHERE id=?', ('2000-01-01 09:00:00', run))
    assert notify.daily_reminder() == 1
    to, subject = [(t, s) for t, s in outbox if s.startswith('Reminder')][-1]
    assert 'chk@example.com' in to and 'ops@example.com' not in to
    assert notify.daily_reminder() == 0                           # once a day


def test_account_notices(run, outbox):  # noqa: F811
    from engine import access
    access.save_role('Viewer', ['nach.runs.view'], '', 'boss')
    access.set_member_role('ops2', 'Viewer', 'boss')
    assert ('ops2@example.com',) in [t for t, s in outbox if s.startswith('Your role is now Viewer')]
    for _ in range(3):
        db.login('ops2@example.com', 'wrong')
    assert ('ops2@example.com',) in [t for t, s in outbox if s.startswith('Wrong password tried 3 times')]
    for _ in range(2):
        db.login('ops2@example.com', 'wrong')
    locked = [set(t) for t, s in outbox if s.startswith('Account locked')]
    assert locked and 'boss@example.com' in locked[-1]
    _, code = db.start_reset('ops2@example.com')
    db.finish_reset('ops2@example.com', code, 'New-Pass@2026')
    assert ('ops2@example.com',) in [t for t, s in outbox if s.startswith('Your Collection Portal password was changed')]
    db.set_active('ops2', False)
    db.notice('disabled', 'ops2', 'boss', False)
    assert ('ops2@example.com',) in [t for t, s in outbox if s.startswith('Your Collection Portal access was removed')]
    assert any(s.startswith('Member disabled') for _, s in outbox)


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

"""Members: inviting, adding, changing and disabling people, passwords, and the emails about their account.

The screens call these functions and show their result; every check is here, so no screen can skip one.
  * Invites: Admin adds a person with no password; they get an email link (once, for INVITE_HOURS), set their own
    password, and that proves their email ID.
  * Problems the person must fix raise MemberError with the words to show.
  * Every change is written to the activity log; account emails go through engine/mail.py (Admin can switch them off).
"""

from __future__ import annotations

import secrets
import time
from datetime import datetime
from html import escape

from . import db, mail

INVITE_HOURS = 24


class MemberError(Exception):
    """A problem the person must fix (shown on screen as it is)."""


def new_invite(username, by):
    """A fresh 24-hour link; any older link for this person stops working."""
    token = secrets.token_urlsafe(32)
    with db.conn() as c:
        c.execute('UPDATE invites SET used=1 WHERE username=? AND used=0', (username,))
        c.execute('INSERT INTO invites(username, token_hash, created, used, by_user) VALUES(?,?,?,0,?)',
                  (username, db.key_hash('invite:' + token), time.time(), by))
    return token


def invite_status(username):
    """None (joined, or never invited), or ('Invited' | 'Invite expired', sent at text, invited by)."""
    r = db.one('SELECT created, by_user FROM invites WHERE username=? AND used=0 ORDER BY created DESC', (username,))
    if not r:
        return None
    sent = datetime.fromtimestamp(r['created']).strftime('%d-%m-%Y %H:%M')
    expired = time.time() - r['created'] > INVITE_HOURS * 3600
    return ('Invite expired' if expired else 'Invited', sent, r['by_user'])


def pending_invites():
    """Usernames that have not set their password yet (they get no work emails)."""
    return {r['username'] for r in db.rows('SELECT DISTINCT username FROM invites WHERE used=0')}


def invite_for(token):
    """The member an invite link belongs to, or (None, reason)."""
    db.init()
    r = db.one('SELECT * FROM invites WHERE token_hash=?', (db.key_hash('invite:' + (token or '').strip()),))
    if not r:
        return None, 'This invite link is not valid. Ask Admin to send a new invite.'
    if r['used']:
        return None, 'This invite link was already used or replaced by a newer one. Sign in, or ask Admin for a new invite.'
    if time.time() - r['created'] > INVITE_HOURS * 3600:
        return None, f'This invite link has expired (links work for {INVITE_HOURS} hours). Ask Admin to send a new invite.'
    u = db.one('SELECT username, full_name, email, role, active FROM users WHERE username=?', (r['username'],))
    if not u or not u['active']:
        return None, 'This account is no longer active. Contact Admin.'
    return {**u, 'invited_by': r['by_user']}, ''


def accept_invite(token, pw, pw2=None):
    """Set the member's password from their invite link. Returns (True, user) or (False, message)."""
    u, why = invite_for(token)
    if not u:
        return False, why
    try:
        check_password(pw, pw if pw2 is None else pw2)
    except MemberError as e:
        return False, str(e)
    db.execute('UPDATE invites SET used=1 WHERE username=?', (u['username'],))
    db.set_password(u['username'], pw, must_change=0)
    password_changed(u['username'], 'invite')
    return True, u


def cancel_invite(username):
    """Remove a member who never set a password (e.g. a wrong email ID). False if they already joined."""
    u = db.one('SELECT last_login FROM users WHERE username=?', (username,))
    if not u or u.get('last_login') or not invite_status(username):
        return False
    with db.conn() as c:
        c.execute('DELETE FROM invites WHERE username=?', (username,))
        c.execute('DELETE FROM users WHERE username=?', (username,))
    return True


# ---- checks (the one place for them)
def check_new(email: str, full_name: str) -> str:
    """The cleaned email ID of a new member, or MemberError."""
    e = (email or '').strip().lower()
    if not (full_name or '').strip():
        raise MemberError('Enter the name.')
    if not db.valid_email(e):
        raise MemberError('Enter a valid email ID.')
    if db.email_taken(e):
        raise MemberError('This email ID already has an account.')
    return e


def check_password(p1: str, p2: str, old: str | None = None) -> None:
    """Both boxes the same and the password rules met (and not the old one), or MemberError."""
    if p1 != p2:
        raise MemberError('The two passwords are not the same.')
    prob = db.password_problem(p1, old) if old is not None else db.password_problem(p1)
    if prob:
        raise MemberError(prob)


# ---- changes Admin makes to a member
def add_with_password(email: str, full_name: str, role: str, p1: str, p2: str, by: str) -> str:
    """Only when email is off: add a member with a starting password Admin shares; they choose their own at first sign-in."""
    e = check_new(email, full_name)
    check_password(p1, p2)
    db.add_user(e, p1, role, full_name=full_name.strip(), must_change=1, email=e)
    db.audit(by, '', 'Member added', f'{full_name.strip()} <{e}> ({role})')
    return f'{full_name.strip()} added as {role}. They sign in with {e} and the starting password, then set their own.'


def admin_reset(username: str, p1: str, p2: str, by: str) -> str:
    """A new starting password (also unlocks); the member chooses their own at the next sign-in."""
    check_password(p1, p2)
    login = (_person(username).get('email') or username)
    db.reset_password(username, p1)
    db.audit(by, '', 'Password reset', login)
    password_changed(username, 'admin')
    return f'New starting password set for {login}. They must choose their own at the next sign-in.'


def set_email(username: str, email: str, by: str) -> str:
    e = (email or '').strip().lower()
    if not db.valid_email(e):
        raise MemberError('Enter a valid email ID.')
    if db.email_taken(e, except_user=username):
        raise MemberError('This email ID is already used by another member.')
    db.set_email(username, e)
    db.audit(by, '', 'Email ID changed', f'{username} -> {e}')
    return f"{_name(_person(username))} now signs in with {e}."


def set_active(username: str, active: bool, by: str) -> str:
    """Enable or disable a member. The last active Admin cannot be disabled."""
    from . import access
    if not active and not access.can_disable(username):
        raise MemberError('This is the only active Admin, so it cannot be disabled.')
    login = (_person(username).get('email') or username)
    db.set_active(username, active)
    disabled(username, by, active)
    db.audit(by, '', 'User enabled' if active else 'User disabled', login)
    return f"{login} {'enabled' if active else 'disabled'}."


# ---- the member's own password
def change_own_password(username: str, p1: str, p2: str, temporary: str = '') -> None:
    """At the first sign-in (or after an Admin reset): replace the temporary password."""
    check_password(p1, p2, temporary)
    db.set_password(username, p1, must_change=0)
    db.audit(username, '', 'Password changed at sign-in')
    password_changed(username, 'sign-in')


def send_reset_code(email: str) -> None:
    """Forgot password, step 1: email a 6-digit code. Says nothing about whether the email ID has an account."""
    e = (email or '').strip().lower()
    user, code = db.start_reset(e)
    if not user:
        db.audit(e or '?', '', 'Password reset asked, no code sent', code)
        return
    mail.send([e], 'Your password reset code', mail.page('Your password reset code', [
        f'Your code is <b style="font-size:22px;letter-spacing:4px">{code}</b>',
        f'It works once, for {db.RESET_MINUTES} minutes. Type it on the portal with your new password.',
        'If you did not ask for this, ignore this email: your password stays the same.']), user, '')
    db.audit(user, '', 'Password reset code sent', e)


def reset_with_code(email: str, code: str, p1: str, p2: str) -> None:
    """Forgot password, step 2: check the code and set the new password (also unlocks), or MemberError."""
    if p1 != p2:
        raise MemberError('The two passwords are not the same.')
    ok, res = db.finish_reset(email, code, p1)
    if not ok:
        raise MemberError(res)
    db.audit(res, '', 'Password reset with email code')


def link_for(token: str) -> str:
    base = mail.portal_url()
    if not base:
        raise MemberError('Set the portal link first (Settings → Email notices), so the invite email can point to it.')
    return base.rstrip('/') + '/?invite=' + token


def _send(email: str, name: str, role: str, by_name: str, token: str, by: str) -> tuple[bool, str]:
    return mail.send([email], 'You are invited to the Mantra Collection Portal', mail.page('Set your password to start', [
        f'Hello {escape(name or email)},',
        f'<b>{escape(by_name)}</b> added you to the Mantra Capital Collection Portal as <b>{escape(role)}</b>.',
        f'Click the button to choose your password. The link works once, for {INVITE_HOURS} hours.',
        f'Your sign-in email ID is <b>{escape(email)}</b>.',
        'If you were not expecting this, ignore this email.',
    ], 'Set my password', link_for(token)), by, 'invite', wait=True)


def invite(email: str, full_name: str, role: str, by: str, by_name: str) -> str:
    """Create the member and email the invite. Returns the words for the screen."""
    e = check_new(email, full_name)
    if not mail.enabled():
        raise MemberError('Email is not set up or is switched off, so an invite cannot be sent. Set a starting password instead.')
    link_for('check')                                     # the portal link must be set before anything is created
    db.add_user(e, secrets.token_urlsafe(32), role, full_name=full_name.strip(), must_change=0, email=e)  # unusable until they set theirs
    token = new_invite(e, by)
    ok, why = _send(e, full_name, role, by_name, token, by)
    db.audit(by, '', 'Member invited', f'{full_name.strip()} · {e} · {role}' + ('' if ok else f' · email failed: {why}'))
    if not ok:
        return f'{full_name.strip()} was added, but the invite email failed ({why}). Use Resend invite.'
    return f'Invite sent to {e}. They set their own password from the link (it works for {INVITE_HOURS} hours).'


def resend(username: str, by: str, by_name: str) -> str:
    u = db.one('SELECT username, full_name, email, role FROM users WHERE username=?', (username,))
    if not u or not invite_status(username):
        raise MemberError('This member has already joined.')
    if not mail.enabled():
        raise MemberError('Email is not set up or is switched off.')
    token = new_invite(username, by)
    ok, why = _send(u['email'], u['full_name'], u['role'], by_name, token, by)
    db.audit(by, '', 'Invite sent again', u['email'] + ('' if ok else f' · email failed: {why}'))
    if not ok:
        raise MemberError(f'The email failed: {why}')
    return f"A new invite was sent to {u['email']}. The old link no longer works."


def cancel(username: str, by: str) -> str:
    if not cancel_invite(username):
        raise MemberError('This member has already joined; disable them instead.')
    db.audit(by, '', 'Invite cancelled', username)
    return f'Invite for {username} cancelled and the member removed.'


def _person(username: str) -> dict:
    return db.one('SELECT username, full_name, email, role, active FROM users WHERE username=?', (username,)) or {}


def _name(u: dict) -> str:
    return u.get('full_name') or u.get('email') or u.get('username') or ''


def _who(username: str) -> str:
    return _name(_person(username)) or username


def role_changed(username: str, old: str, new: str, by: str) -> None:
    u = _person(username)
    mail.send(mail.emails_of(usernames=(username,)), f'Your role is now {new}', mail.page('Your role was changed', [
        f'Hello {escape(_name(u))},',
        f'<b>{escape(_who(by))}</b> changed your role from <b>{escape(old)}</b> to <b>{escape(new)}</b>.',
        'What you can see and do in the portal has changed with it. Questions? Contact Admin.',
    ], 'Open the portal'), by, '', kind='acct.role_changed')


def password_changed(username: str, how: str) -> None:
    """how: 'reset code', 'invite', 'sign-in', 'admin' (Admin set a temporary one)."""
    u = _person(username)
    what = {'admin': 'Admin set a temporary password for your account. You will choose your own at the next sign-in.',
            'invite': 'You set your password and joined the portal.'}.get(how, 'Your password was changed.')
    mail.send(mail.emails_of(usernames=(username,)), 'Your Collection Portal password was changed', mail.page('Password changed', [
        f'Hello {escape(_name(u))},', f'{escape(what)} ({db.now()[:16]})',
        'If this was not you, contact Admin straight away.',
    ], 'Open the portal'), username, '', kind='acct.password_changed')


def login_failed(username: str, fails: int, max_fails: int) -> None:
    """Warn the person at 3 wrong passwords; when the account locks, tell them and the Admins."""
    u = _person(username)
    if fails == 3 and fails < max_fails:
        mail.send(mail.emails_of(usernames=(username,)), 'Wrong password tried 3 times on your account', mail.page(
            '3 wrong sign-in attempts', [
                f'Hello {escape(_name(u))},',
                f'Someone typed a wrong password for your account 3 times ({db.now()[:16]}). '
                f'After {max_fails - fails} more wrong tries the account locks.',
                'If this was you, use <b>Forgot password?</b> on the sign-in page. If not, contact Admin.',
            ], 'Open the portal'), username, '', kind='acct.failed_logins')
    elif fails == max_fails:
        mail.send(mail.emails_of(usernames=(username,)), 'Your Collection Portal account is locked', mail.page('Account locked', [
            f'Hello {escape(_name(u))},',
            f'Your account was locked after {max_fails} wrong passwords ({db.now()[:16]}).',
            'Use <b>Forgot password?</b> on the sign-in page to unlock it, or ask Admin.',
        ], 'Open the portal'), username, '', kind='acct.failed_logins')
        mail.send(mail.admin_emails(but=(username,)), f'Account locked: {_name(u)}', mail.page('A member’s account is locked', [
            f'<b>{escape(_name(u))}</b> ({escape(u.get("email") or "")}) was locked after {max_fails} wrong passwords at {db.now()[:16]}.',
            'They can unlock it with Forgot password, or you can reset their password on Members.',
        ], 'Open the portal'), username, '', kind='acct.failed_logins')


def disabled(username: str, by: str, now_active: bool) -> None:
    u = _person(username)
    if now_active:
        return
    mail.send([u.get('email')], 'Your Collection Portal access was removed',   # (no longer active, so by address)
              mail.page('Access removed', [f'Hello {escape(_name(u))},',
                                           f'{escape(_who(by))} disabled your account, so you can no longer sign in. '
                                           'Contact Admin if this is a mistake.']), by, '', kind='acct.disabled')
    mail.send(mail.admin_emails(but=(by,)), f'Member disabled: {_name(u)}', mail.page('A member was disabled', [
        f'<b>{escape(_who(by))}</b> disabled <b>{escape(_name(u))}</b> ({escape(u.get("email") or "")}, {escape(u.get("role") or "")}).',
    ], 'Open the portal'), by, '', kind='acct.disabled')


def joined(user: dict) -> None:
    """After the person sets their password: log it and tell the Admin who invited them."""
    db.audit(user['username'], '', 'Member joined (invite accepted)', user.get('email') or '')
    by = user.get('invited_by')
    if by:
        mail.send(mail.emails_of(usernames=(by,)), f"{user.get('full_name') or user['username']} has joined the portal",
                  mail.page('A member has joined', [
                      f"<b>{escape(user.get('full_name') or user['username'])}</b> ({escape(user.get('email') or '')}) set their "
                      f"password and can now sign in as <b>{escape(user.get('role') or '')}</b>."], 'Open the portal'),
                  user['username'], '', kind='acct.joined')

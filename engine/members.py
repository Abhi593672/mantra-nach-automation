"""Inviting members: Admin adds a person with no password; they get an email link, set their own password, and that
proves their email ID. Links work once, for INVITE_HOURS. Every step is in the activity log."""

from __future__ import annotations

import secrets
import time
from datetime import datetime
from html import escape

from . import db, mail

INVITE_HOURS = 24


def new_invite(username, by):
    """A fresh 24-hour link; any older link for this person stops working."""
    token = secrets.token_urlsafe(32)
    with db.conn() as c:
        c.execute('UPDATE invites SET used=1 WHERE username=? AND used=0', (username,))
        c.execute('INSERT INTO invites(username, token_hash, created, used, by_user) VALUES(?,?,?,0,?)',
                  (username, db._key_hash('invite:' + token), time.time(), by))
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
    r = db.one('SELECT * FROM invites WHERE token_hash=?', (db._key_hash('invite:' + (token or '').strip()),))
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


def accept_invite(token, pw):
    """Set the member's password from their invite link. Returns (True, user) or (False, message)."""
    u, why = invite_for(token)
    if not u:
        return False, why
    prob = db.password_problem(pw)
    if prob:
        return False, prob
    db.execute('UPDATE invites SET used=1 WHERE username=?', (u['username'],))
    db.set_password(u['username'], pw, must_change=0)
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


class InviteError(Exception):
    """A problem the Admin must fix (shown on screen as it is)."""


def link_for(token: str) -> str:
    base = mail.portal_url()
    if not base:
        raise InviteError('Set the portal link first (Settings → Email notices), so the invite email can point to it.')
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
    e = (email or '').strip().lower()
    if not (full_name or '').strip():
        raise InviteError('Enter the name.')
    if not db.valid_email(e):
        raise InviteError('Enter a valid email ID.')
    if db.email_taken(e):
        raise InviteError('This email ID already has an account.')
    if not mail.enabled():
        raise InviteError('Email is not set up or is switched off, so an invite cannot be sent. Set a starting password instead.')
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
        raise InviteError('This member has already joined.')
    if not mail.enabled():
        raise InviteError('Email is not set up or is switched off.')
    token = new_invite(username, by)
    ok, why = _send(u['email'], u['full_name'], u['role'], by_name, token, by)
    db.audit(by, '', 'Invite sent again', u['email'] + ('' if ok else f' · email failed: {why}'))
    if not ok:
        raise InviteError(f'The email failed: {why}')
    return f"A new invite was sent to {u['email']}. The old link no longer works."


def cancel(username: str, by: str) -> str:
    if not cancel_invite(username):
        raise InviteError('This member has already joined; disable them instead.')
    db.audit(by, '', 'Invite cancelled', username)
    return f'Invite for {username} cancelled and the member removed.'


def joined(user: dict) -> None:
    """After the person sets their password: log it and tell the Admin who invited them."""
    db.audit(user['username'], '', 'Member joined (invite accepted)', user.get('email') or '')
    by = user.get('invited_by')
    if by:
        mail.send(mail.emails_of(usernames=(by,)), f"{user.get('full_name') or user['username']} has joined the portal",
                  mail.page('A member has joined', [
                      f"<b>{escape(user.get('full_name') or user['username'])}</b> ({escape(user.get('email') or '')}) set their "
                      f"password and can now sign in as <b>{escape(user.get('role') or '')}</b>."], 'Open the portal'),
                  user['username'], '')

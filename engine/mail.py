"""Email through Brevo (https://www.brevo.com), used for short notices such as "a run is waiting for your approval".

Settings come from the hosting secrets or environment variables, never from the code:
  BREVO_API_KEY   the Brevo API key (Brevo -> SMTP & API -> API keys)
  MAIL_FROM       the sender address, verified in Brevo (Senders)
  MAIL_FROM_NAME  optional display name (default "Mantra Collection Portal")
Admin can switch email off (setting email_on) and set the portal link put in each email (setting portal_url).

Email is a convenience: a missing key, a switched-off setting or a Brevo error never stops the portal.
Every attempt is written to the activity log ("Email sent" / "Email not sent") with the recipients and subject.
"""

from __future__ import annotations

import html
import json
import os
import threading
import urllib.error
import urllib.request

from . import db

API_URL = 'https://api.brevo.com/v3/smtp/email'

# Every kind of notice, for Admin's on/off switches (Settings). Invites and password codes are not listed: they are
# always sent, because without them nobody could join or get back in.
NOTICES = [
    ('NACH results', [
        ('nach.waiting', 'Result sent for approval → everyone who can approve'),
        ('nach.reminder', 'Daily reminder: results waiting over 24 hours → everyone who can approve'),
        ('nach.decided', 'Another Checker already decided a result → the other Checkers'),
        ('nach.approved', 'Result approved → its maker'),
        ('nach.sent_back', 'Result sent back with comments → its maker'),
        ('nach.rejected', 'Result rejected with the reason → its maker'),
        ('nach.done', 'Result marked uploaded to AllCloud → the Checker who approved it and Admins'),
        ('nach.discarded', 'A sent-back result was deleted → the Checker who sent it back'),
        ('nach.handed_over', 'Result handed over → the new owner'),
    ]),
    ('UPI results', [
        ('upi.bank', 'Bank statement uploaded → everyone who makes UPI results'),
        ('upi.waiting', 'UPI result sent for approval → everyone who can approve UPI results'),
        ('upi.reminder', 'Daily reminder: UPI results waiting over 24 hours → everyone who can approve'),
        ('upi.decided', 'Another Checker already decided a UPI result → the other Checkers'),
        ('upi.approved', 'UPI result approved → its maker'),
        ('upi.sent_back', 'UPI result sent back with comments → its maker'),
        ('upi.rejected', 'UPI result rejected with the reason → its maker'),
        ('upi.done', 'UPI result marked uploaded to AllCloud → the Checker who approved it and Admins'),
        ('upi.whatsapp', 'WhatsApp is not linked any more (daily check) → Admins'),
    ]),
    ('Accounts', [
        ('acct.joined', 'Invited member joined → the Admin who invited them'),
        ('acct.role_changed', 'Role changed → the member'),
        ('acct.password_changed', 'Password changed → the member'),
        ('acct.failed_logins', '3 wrong passwords → the member; account locked → the member and Admins'),
        ('acct.disabled', 'Member disabled → the member and Admins'),
    ]),
]
NOTICE_LABEL = {k: label for _, items in NOTICES for k, label in items}
TIMEOUT = 10  # seconds
BRAND = '#006668'


def notice_on(kind: str) -> bool:
    return not kind or kind not in NOTICE_LABEL or db.get_setting('notice_' + kind, 'on') != 'off'


def configured() -> bool:
    return bool(os.environ.get('BREVO_API_KEY', '').strip() and os.environ.get('MAIL_FROM', '').strip())


def switched_on() -> bool:
    return db.get_setting('email_on', 'on') == 'on'


def enabled() -> bool:
    return configured() and switched_on()


def sender() -> str:
    return os.environ.get('MAIL_FROM', '').strip()


def portal_url() -> str:
    return (db.get_setting('portal_url', '') or '').strip()


def status_text() -> str:
    if not configured():
        return 'Not set up: BREVO_API_KEY and MAIL_FROM are missing from the hosting secrets.'
    if not switched_on():
        return f'Set up (from {sender()}) but switched off.'
    return f'On. Emails are sent from {sender()}.'


def page(title: str, lines: list[str], button: str = '', link: str = '') -> str:
    """A plain branded email body. lines are already-escaped HTML paragraphs. The button opens link (default: the portal)."""
    url = link or portal_url()
    btn = (f'<p style="margin:24px 0"><a href="{html.escape(url)}" style="background:{BRAND};color:#fff;padding:10px 18px;'
           f'border-radius:6px;text-decoration:none;font-weight:600">{html.escape(button)}</a></p>') if button and url else ''
    body = ''.join(f'<p style="margin:0 0 12px">{x}</p>' for x in lines)
    return (f'<div style="font-family:Arial,sans-serif;font-size:14px;color:#1f2933;max-width:560px">'
            f'<div style="background:{BRAND};color:#fff;padding:14px 18px;font-weight:700">Mantra Capital · Collection Portal</div>'
            f'<div style="padding:18px"><h2 style="font-size:18px;margin:0 0 14px">{html.escape(title)}</h2>{body}{btn}'
            f'<p style="color:#6b7280;font-size:12px;margin-top:24px">This is an automatic message from the Collection Portal. '
            f'Please do not reply.</p></div></div>')


def _post(to: list[str], subject: str, html_body: str) -> tuple[bool, str]:
    payload = {
        'sender': {'email': sender(), 'name': os.environ.get('MAIL_FROM_NAME', 'Mantra Collection Portal')},
        'to': [{'email': e} for e in to],
        'subject': subject,
        'htmlContent': html_body,
    }
    req = urllib.request.Request(
        API_URL, data=json.dumps(payload).encode(), method='POST',
        headers={'api-key': os.environ.get('BREVO_API_KEY', '').strip(), 'content-type': 'application/json', 'accept': 'application/json'},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return True, f'Brevo accepted it (HTTP {r.status}).'
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode() or '{}').get('message', '')
        except Exception:
            msg = ''
        return False, f'Brevo refused it (HTTP {e.code}) {msg}'.strip()
    except Exception as e:  # network, timeout
        return False, f'Could not reach Brevo: {e.__class__.__name__}'


def send(to, subject: str, html_body: str, user: str = 'system', ref: str = '', wait: bool = False,
         kind: str = '') -> tuple[bool, str]:
    """Send one email to the addresses in `to`. Never raises.
    By default it is sent in the background so the screen does not wait; wait=True returns Brevo's answer (test button)."""
    to = sorted({(e or '').strip().lower() for e in (to or []) if db.valid_email(e)})
    if not to:
        return False, 'Nobody to send to (no email ID).'
    if not configured():
        return False, 'Email is not set up (BREVO_API_KEY / MAIL_FROM missing).'
    if not switched_on():
        return False, 'Email is switched off by Admin.'
    if not notice_on(kind):
        return False, 'This notice is switched off by Admin.'

    result = {}

    def go():
        ok, why = _post(to, subject, html_body)
        result['r'] = (ok, why)
        try:
            db.audit(user, ref, 'Email sent' if ok else 'Email not sent', f'{subject} → {", ".join(to)}' + ('' if ok else f' · {why}'))
        except Exception:
            pass

    if wait:
        go()
        return result['r']
    threading.Thread(target=go, daemon=True).start()
    return True, 'Sending.'


def admin_emails(but=()) -> list[str]:
    return [e for e in emails_of(roles=('Admin',)) if e not in emails_of(usernames=tuple(but))]


def emails_of(usernames=(), roles=()) -> list[str]:
    """Email IDs of active users, by username and/or by role."""
    from .members import pending_invites  # (members.py uses this module)
    out, waiting = [], pending_invites()            # invited but not joined yet: no work emails
    for u in db.rows('SELECT username, role, email FROM users WHERE active=1'):
        if u.get('email') and u['username'] not in waiting and (u['username'] in usernames or u['role'] in roles):
            out.append(u['email'])
    return out

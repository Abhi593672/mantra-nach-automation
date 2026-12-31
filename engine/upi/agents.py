"""Agent list: which Collection Executive (Due Report) each WhatsApp sender is. Used as one LAN signal: a screenshot
sent by an agent points a little towards that agent's own loans. A sender is matched by the last 10 digits of the
number shown in WhatsApp, or by the name exactly as WhatsApp shows it."""

from __future__ import annotations

import re

from .. import db
from .readers import _find, _sheet_with, _text
from .rules import UpiError
from .store import init


def key(sender: str) -> str:
    d = re.sub(r'\D', '', sender or '')
    return d[-10:] if len(d) >= 10 else (sender or '').strip().lower()


def rows() -> list:
    init()
    return db.rows('SELECT phone, name, executive, by_user, at FROM upi.agents ORDER BY executive, name')


def lookup() -> dict:
    """{sender key: Collection Executive} for matching."""
    return {r['phone']: r['executive'] for r in rows()}


def save(sender: str, name: str, executive: str, user: str) -> str:
    k = key(sender)
    if not k:
        raise UpiError('Enter the WhatsApp number (or the name exactly as WhatsApp shows it).')
    if not (executive or '').strip():
        raise UpiError('Enter the Collection Executive name as it is in the Due Report.')
    with db.conn() as c:
        c.execute('DELETE FROM upi.agents WHERE phone=?', (k,))
        c.execute('INSERT INTO upi.agents(phone, name, executive, by_user, at) VALUES(?,?,?,?,?)',
                  (k, (name or '').strip(), executive.strip(), user, db.now()))
    db.audit(user, '', 'UPI agent saved', f'{k} → {executive.strip()}')
    return f'{name or k} is saved as {executive.strip()}.'


def delete(phone: str, user: str) -> str:
    db.execute('DELETE FROM upi.agents WHERE phone=?', (phone,))
    db.audit(user, '', 'UPI agent removed', phone)
    return 'Removed.'


def import_file(path: str, user: str) -> str:
    """An Excel list with columns 'WhatsApp number' (or 'Mobile'), optional 'Name', and 'Collection Executive'."""
    headers, data = _sheet_with(path, (('WhatsApp number', 'WhatsApp', 'Mobile', 'Number', 'Phone'), ('Collection Executive', 'Executive')))
    if headers is None:
        raise UpiError('Use columns "WhatsApp number" and "Collection Executive" (and optionally "Name").')
    i_ph = _find(headers, 'WhatsApp number', 'WhatsApp', 'Mobile', 'Number', 'Phone')
    i_ex = _find(headers, 'Collection Executive', 'Executive')
    i_nm = _find(headers, 'Name', 'Agent name')
    n = 0
    for r in data:
        ph, ex = _text(r[i_ph] if i_ph < len(r) else ''), _text(r[i_ex] if i_ex < len(r) else '')
        if ph and ex:
            save(ph, _text(r[i_nm]) if i_nm is not None and i_nm < len(r) else '', ex, user)
            n += 1
    if not n:
        raise UpiError('No rows with both a number and a Collection Executive were found.')
    return f'{n} agent(s) saved.'

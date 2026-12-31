"""Payment screenshots: saved encrypted in the database, read back for the screens, deleted after the keep period.

The key is SCREENSHOT_KEY (hosting secrets / .env, never in code). Without it, screenshots are saved unencrypted and
Admin sees a warning on the WhatsApp link page.
"""

from __future__ import annotations

import hashlib
import os
from datetime import datetime, timedelta

from .. import db
from .rules import keep_days


def _fernet():
    key = os.environ.get('SCREENSHOT_KEY', '').strip()
    if not key:
        return None
    from cryptography.fernet import Fernet
    return Fernet(key.encode())


def encrypted() -> bool:
    return _fernet() is not None


def new_key() -> str:
    """A fresh SCREENSHOT_KEY for the .env file (shown once to whoever sets up the server)."""
    from cryptography.fernet import Fernet
    return Fernet.generate_key().decode()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pack(data: bytes) -> tuple:
    """(bytes to store, 1 if encrypted)."""
    f = _fernet()
    return (f.encrypt(data), 1) if f else (data, 0)


def load(img_id: str) -> bytes | None:
    """The screenshot's image bytes, or None when it was deleted (keep period over) or cannot be decrypted."""
    r = db.one('SELECT data, enc, deleted_at FROM upi.wa_images WHERE img_id=?', (img_id,))
    if not r or r.get('deleted_at') or r.get('data') is None:
        return None
    data = bytes(r['data'])
    if not r.get('enc'):
        return data
    f = _fernet()
    try:
        return f.decrypt(data) if f else None
    except Exception:
        return None


def purge_old(user: str = 'system') -> int:
    """Delete the image of every screenshot older than the keep period (the OCR result and the record stay)."""
    cut = (datetime.now() - timedelta(days=keep_days())).strftime('%Y-%m-%d %H:%M')
    old = db.rows('SELECT img_id FROM upi.wa_images WHERE ts < ? AND deleted_at IS NULL', (cut,))
    if old:
        db.execute('UPDATE upi.wa_images SET data=NULL, deleted_at=? WHERE ts < ? AND deleted_at IS NULL', (db.now(), cut))
        db.audit(user, '', 'UPI screenshots deleted', f'{len(old)} older than {keep_days()} days')
    return len(old)

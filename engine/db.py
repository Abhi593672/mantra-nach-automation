"""Storage for sessions, source data, WhatsApp records, results and audit logs.

One setting decides where data lives:
  DATABASE_URL empty          -> local SQLite file data/recon.db (one PC, testing)
  DATABASE_URL=postgresql://… -> any PostgreSQL: Supabase, AWS RDS, an office server.
Moving later = change DATABASE_URL only. Files the app creates are also copied into the
database (table stored_files) so they survive restarts of a cloud host.
"""
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime

BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data')
DB_PATH = os.path.join(BASE, 'recon.db')

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(username TEXT PRIMARY KEY, pw_hash TEXT, salt TEXT, role TEXT, active INTEGER DEFAULT 1, created_at TEXT);
CREATE TABLE IF NOT EXISTS sessions(
  id TEXT PRIMARY KEY, created_at TEXT, created_by TEXT, status TEXT,
  bank_file TEXT, bank_by TEXT, bank_at TEXT, bank_period TEXT,
  ac_file TEXT, ac_by TEXT, ac_at TEXT,
  wa_start TEXT, wa_end TEXT, wa_source TEXT, wa_by TEXT, wa_at TEXT, wa_summary TEXT,
  match_by TEXT, match_start TEXT, match_end TEXT, summary TEXT, error TEXT, restarts TEXT DEFAULT '[]');
CREATE TABLE IF NOT EXISTS bank_rows(session_id TEXT, row_no INTEGER, value_date TEXT, txn_date TEXT, remarks TEXT,
  debit REAL, credit REAL, classification TEXT, utr TEXT, mode TEXT);
CREATE TABLE IF NOT EXISTS ac_rows(session_id TEXT, row_no INTEGER, lan TEXT, date TEXT, amount REAL, utr TEXT, mode TEXT, raw TEXT);
CREATE TABLE IF NOT EXISTS wa_messages(session_id TEXT, seq INTEGER, msg_ref TEXT, sender TEXT, ts TEXT, text TEXT, attachment TEXT);
CREATE TABLE IF NOT EXISTS wa_images(session_id TEXT, img_id TEXT, seq INTEGER, msg_ref TEXT, sender TEXT, ts TEXT, filename TEXT, path TEXT,
  sha256 TEXT, caption TEXT, lan_raw TEXT, lan_id TEXT, lan_source_ref TEXT, pairing TEXT, download_error TEXT,
  dup_flag TEXT, dup_of TEXT,
  ocr_text TEXT, utr_raw TEXT, utr TEXT, amount_raw TEXT, amount REAL, date_raw TEXT, pay_date TEXT, time_raw TEXT,
  status_raw TEXT, pay_status TEXT, ocr_result TEXT);
CREATE TABLE IF NOT EXISTS processed_refs(key TEXT PRIMARY KEY, session_id TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS upload_history(utr TEXT PRIMARY KEY, lan TEXT, amount REAL, session_id TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS audit(at TEXT, username TEXT, session_id TEXT, action TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS stored_files(path TEXT PRIMARY KEY, data BLOB, at TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT, by_user TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS login_keys(key_hash TEXT PRIMARY KEY, username TEXT, created REAL, last_seen REAL, page TEXT);
CREATE TABLE IF NOT EXISTS invites(username TEXT, token_hash TEXT, created REAL, used INTEGER DEFAULT 0, by_user TEXT);
CREATE TABLE IF NOT EXISTS reset_codes(username TEXT, code_hash TEXT, created REAL, tries INTEGER DEFAULT 0, used INTEGER DEFAULT 0);
"""
DATABASE_URL = os.environ.get('DATABASE_URL', '').strip()
PG = DATABASE_URL.startswith(('postgres://', 'postgresql://'))


def _pg_sql(sql):
    """Translate the SQLite dialect used in this app to PostgreSQL."""
    sql = sql.replace('INTEGER PRIMARY KEY AUTOINCREMENT', 'BIGSERIAL PRIMARY KEY')
    sql = re.sub(r'\bREAL\b', 'DOUBLE PRECISION', sql).replace(' BLOB', ' BYTEA')
    ignore = 'INSERT OR IGNORE' in sql
    sql = sql.replace('INSERT OR IGNORE', 'INSERT').replace('?', '%s')
    if ignore:
        sql = sql.rstrip().rstrip(';') + ' ON CONFLICT DO NOTHING'
    return sql


_pg_pool_lock = threading.Lock()   # guards the list of idle connections only
_pg_idle = []                       # open connections not in use: [(connection, last_used), ...]
_PG_MAX_IDLE = 4
_WRITE = re.compile(r'^\s*(INSERT|UPDATE|DELETE|CREATE|ALTER|DROP)\b', re.I)


def _pg_open():
    """A new connection in autocommit mode: a read costs one trip to the database, not two
    (no separate COMMIT). Writes still run inside a transaction (see _PgConn)."""
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(DATABASE_URL, row_factory=dict_row, prepare_threshold=None, connect_timeout=15,
                           keepalives=1, keepalives_idle=30, autocommit=True)


def _pg_take():
    """Reuse an idle connection (opening a new one to a far-away database costs about a second).
    Several users can now work at the same time instead of queueing for one shared connection."""
    while True:
        with _pg_pool_lock:
            item = _pg_idle.pop() if _pg_idle else None
        if item is None:
            return _pg_open()
        c, used = item
        if c.closed or c.broken:
            continue
        if time.time() - used > 60:   # idle a while: the pooler may have dropped it, test once
            try:
                c.execute('SELECT 1')
            except Exception:
                try:
                    c.close()
                except Exception:
                    pass
                continue
        return c


def _pg_give(c):
    if c is None or c.closed or c.broken:
        return
    with _pg_pool_lock:
        if len(_pg_idle) < _PG_MAX_IDLE:
            _pg_idle.append((c, time.time()))
            return
    c.close()


class _PgConn:
    """Small wrapper so the rest of the app can keep using sqlite-style calls.
    Reads run straight away (autocommit). The first write opens a transaction, so all writes made
    inside one `with db.conn()` block are saved together or not at all."""
    def __init__(self):
        self.c = _pg_take()
        self.tx = False
        self._used = False

    def _begin_if_write(self, sql):
        if not self.tx and _WRITE.match(sql):
            self.c.execute('BEGIN')
            self.tx = True

    def execute(self, sql, args=()):
        import psycopg
        first = not self._used
        self._used = True
        args = args or None   # no parameters: a literal % in the SQL (e.g. LIKE 'NR-%') is then allowed
        try:
            self._begin_if_write(sql)
            return self.c.execute(_pg_sql(sql), args)
        except psycopg.OperationalError:
            if not first:   # only a fresh, dropped connection is retried
                raise
            try:
                self.c.close()
            except Exception:
                pass
            self.c = _pg_open()
            self.tx = False
            self._begin_if_write(sql)
            return self.c.execute(_pg_sql(sql), args)

    def executemany(self, sql, seq):
        seq = list(seq)
        if seq:
            self._used = True
            self._begin_if_write(sql)
            with self.c.cursor() as cur:
                cur.executemany(_pg_sql(sql), seq)

    def executescript(self, script):
        for part in script.split(';'):
            if part.strip():
                self.execute(part)

    def __enter__(self):
        return self

    def __exit__(self, et, ev, tb):
        ok = True
        try:
            if self.tx:
                self.c.execute('COMMIT' if et is None else 'ROLLBACK')
        except Exception:
            ok = False
        if ok:
            _pg_give(self.c)
        else:
            try:
                self.c.close()
            except Exception:
                pass


def now():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')

def conn():
    os.makedirs(BASE, exist_ok=True)
    if PG:
        return _PgConn()
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    # UPI tables are named upi.<table>: on PostgreSQL that is a schema, here a second file next to this one
    c.execute('ATTACH DATABASE ? AS upi', (os.path.join(os.path.dirname(DB_PATH), 'upi.db'),))
    return c

_ready = False


FIRST_ADMIN_USER = 'admin'   # internal name of the first account; people sign in with its email ID
MAX_FAILS = 5


def first_admin():
    """(email, starting password) of the first Admin, from the hosting secrets / environment, never from the code.
    Used once, when the database has no users; the password must be changed at the first sign-in."""
    return (os.environ.get('FIRST_ADMIN_EMAIL', '').strip().lower(), os.environ.get('FIRST_ADMIN_PASSWORD', ''))


def add_columns(table, cols):
    """Add columns to an existing table (for databases created by an older version)."""
    for name, typ in cols:
        try:
            with conn() as c:
                if PG:
                    c.execute(f'ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {typ}')
                else:
                    have = [r[1] for r in c.execute(f'PRAGMA table_info({table})').fetchall()]
                    if name not in have:
                        c.execute(f'ALTER TABLE {table} ADD COLUMN {name} {typ}')
        except Exception:
            pass


def init(default_users=True):
    global _ready
    if _ready:
        return
    with conn() as c:
        c.executescript(SCHEMA)
    add_columns('users', [('full_name', 'TEXT'), ('must_change', 'INTEGER DEFAULT 0'), ('failed', 'INTEGER DEFAULT 0'), ('last_login', 'TEXT'),
                          ('email', 'TEXT')])
    email, pw = first_admin()
    with conn() as c:
        if default_users and email and pw and not c.execute('SELECT 1 FROM users').fetchone():
            add_user(FIRST_ADMIN_USER, pw, 'Admin', c, full_name='Administrator', must_change=1, email=email)
    _ready = True
    from . import access  # roles and permissions live in their own module (it uses this one)
    access.init()


def has_users():
    return bool(one('SELECT 1 x FROM users'))


def _hash(pw, salt):
    return hashlib.pbkdf2_hmac('sha256', pw.encode(), salt.encode(), 120000).hex()

def add_user(username, pw, role, c=None, full_name='', must_change=1, email=None):
    salt = secrets.token_hex(8)
    email = (email or '').strip().lower() or None
    q = 'INSERT INTO users(username,pw_hash,salt,role,active,created_at,full_name,must_change,failed,email) VALUES(?,?,?,?,1,?,?,?,0,?)'
    def go(cx):
        cx.execute('DELETE FROM users WHERE username=?', (username,))
        cx.execute(q, (username, _hash(pw, salt), salt, role, now(), full_name, must_change, email))
    if c is not None:
        go(c)
    else:
        with conn() as cx:
            go(cx)

def check_login(username, pw):
    """Old helper kept for scripts: returns the role or None."""
    ok, info = login(username, pw)
    return info['role'] if ok else None


EMAIL_RE = re.compile(r'^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$')


def valid_email(email):
    return bool(EMAIL_RE.match((email or '').strip().lower()))


def find_user(login_id):
    """The user whose email ID (or, for older accounts, username) is login_id."""
    init()
    k = (login_id or '').strip().lower()
    if not k:
        return None
    return one('SELECT * FROM users WHERE lower(email)=?', (k,)) or one('SELECT * FROM users WHERE username=?', (k,))


def email_taken(email, except_user=None):
    e = (email or '').strip().lower()
    r = one('SELECT username FROM users WHERE lower(email)=? OR username=?', (e, e))
    return bool(r) and r['username'] != except_user


def set_email(username, email):
    execute('UPDATE users SET email=? WHERE username=?', ((email or '').strip().lower() or None, username))


LOCKED_TEXT = f'This account is locked after {MAX_FAILS} wrong attempts. Contact your Admin to unlock it.'
_unknown_fails: dict = {}   # wrong tries for email IDs with no account, so their messages look exactly the same


def _fail_text(fails):
    if fails >= MAX_FAILS:
        return LOCKED_TEXT
    left = MAX_FAILS - fails
    return f"Wrong email ID or password. {left} attempt{'s' if left != 1 else ''} left."


def _unknown_fail(login_id):
    """Same countdown for an email ID that has no account: the message must not tell anyone which email IDs exist."""
    if len(_unknown_fails) > 5000:
        _unknown_fails.clear()
    key = (login_id or '').strip().lower()
    _unknown_fails[key] = min(_unknown_fails.get(key, 0) + 1, MAX_FAILS)
    return _fail_text(_unknown_fails[key])


def login(login_id, pw):
    """Sign in with the email ID (or an older account's username).
    Returns (ok, info). info = {username, role, must_change, name} on success, {error} otherwise.
    Locks after MAX_FAILS wrong passwords."""
    r = find_user(login_id)
    if not r:
        return False, dict(error=_unknown_fail(login_id))
    username = r['username']
    if not r['active']:
        return False, dict(error='This account is disabled. Contact Admin.')
    from .members import invite_status  # invites live in members.py
    if invite_status(username) and not r.get('last_login'):
        return False, dict(error='This account is waiting for its owner to set a password. Open the invite link in your email '
                                 '(check Spam), or ask Admin to send a new invite.')
    fails = r.get('failed') or 0
    if fails >= MAX_FAILS:
        return False, dict(error=LOCKED_TEXT)
    if _hash(pw, r['salt']) != r['pw_hash']:
        fails += 1
        execute('UPDATE users SET failed=? WHERE username=?', (fails, username))
        notice('login_failed', username, fails, MAX_FAILS)
        return False, dict(error=_fail_text(fails))
    execute('UPDATE users SET failed=0, last_login=? WHERE username=?', (now(), username))
    return True, dict(username=username, role=r['role'], must_change=bool(r.get('must_change')), name=r.get('full_name') or username)


def password_problem(pw, old_pw=None):
    if len(pw or '') < 10:
        return 'Use at least 10 characters.'
    if not re.search(r'[A-Z]', pw) or not re.search(r'[0-9]', pw) or not re.search(r'[^A-Za-z0-9]', pw):
        return 'Use a capital letter, a number and a symbol.'
    if old_pw is not None and pw == old_pw:
        return 'Choose a password different from the temporary one.'
    return None


def set_password(username, pw, must_change=0):
    salt = secrets.token_hex(8)
    execute('UPDATE users SET pw_hash=?, salt=?, must_change=?, failed=0 WHERE username=?', (_hash(pw, salt), salt, must_change, username))
    end_user_logins(username)   # a new password signs the person out everywhere


def temp_password():
    return 'Tmp@' + secrets.token_hex(4) + 'X9'


def notice(name, *args):
    """Send an account email (engine/members.py). Email must never stop a sign-in or a password change."""
    try:
        from . import members
        getattr(members, name)(*args)
    except Exception:
        pass


def reset_password(username, pw=None):
    """Set a temporary password (typed by Admin, or made up if none); unlocks the account;
    the user must choose their own at the next sign-in."""
    pw = pw or temp_password()
    set_password(username, pw, must_change=1)
    return pw


def set_active(username, active):
    execute('UPDATE users SET active=? WHERE username=?', (1 if active else 0, username))
    if not active:
        end_user_logins(username)


# ---- "stay signed in": a random key in a browser cookie, checked against the database on every reload.
# Only a hash of the key is stored, so the database alone cannot be used to sign in.
def key_hash(key):
    return hashlib.sha256((key or '').encode()).hexdigest()


def new_login(username, page='home', max_age=8 * 3600):
    """Create a sign-in key for this browser; returns the key (goes into the cookie only)."""
    key = secrets.token_urlsafe(32)
    t = time.time()
    with conn() as c:
        c.execute('DELETE FROM login_keys WHERE created < ?', (t - max_age,))   # tidy up expired keys
        c.execute('INSERT INTO login_keys(key_hash, username, created, last_seen, page) VALUES(?,?,?,?,?)',
                  (key_hash(key), username, t, t, page))
    return key


def resume_login(key, idle_seconds, max_age):
    """The signed-in user for a cookie key, or None if the key is unknown, idle too long, too old,
    or the account is disabled, locked or must set a new password. Refreshes the key's last activity."""
    if not isinstance(key, str) or not key:
        return None
    init()
    k = one('SELECT * FROM login_keys WHERE key_hash=?', (key_hash(key),))
    t = time.time()
    if not k or t - k['last_seen'] > idle_seconds or t - k['created'] > max_age:
        if k:
            end_login(key)
        return None
    u = one('SELECT * FROM users WHERE username=?', (k['username'],))
    if not u or not u['active'] or u.get('must_change') or (u.get('failed') or 0) >= MAX_FAILS:
        end_login(key)
        return None
    execute('UPDATE login_keys SET last_seen=? WHERE key_hash=?', (t, key_hash(key)))
    return dict(username=u['username'], role=u['role'], name=u.get('full_name') or u['username'], page=k.get('page') or 'home')


def touch_login(key, page):
    """Record activity and the page the person is on (to reopen it after a reload)."""
    if key:
        execute('UPDATE login_keys SET last_seen=?, page=? WHERE key_hash=?', (time.time(), page, key_hash(key)))


def end_login(key):
    if key:
        execute('DELETE FROM login_keys WHERE key_hash=?', (key_hash(key),))


def end_user_logins(username):
    execute('DELETE FROM login_keys WHERE username=?', (username,))

# ---- "forgot password": a 6-digit code sent to the person's email ID. Only a hash of the code is stored.
RESET_MINUTES = 5
RESET_TRIES = 5          # wrong codes before that code stops working
RESET_PER_HOUR = 3       # codes one person can ask for in an hour


def start_reset(email):
    """A new code for the active account with this email ID: (username, code), or (None, reason) when no code is made.
    The screen shows the same words either way, so it cannot be used to find out which email IDs have an account."""
    init()
    e = (email or '').strip().lower()
    u = one('SELECT username, active FROM users WHERE lower(email)=?', (e,)) if valid_email(e) else None
    if not u or not u['active']:
        return None, 'no active account with this email ID'
    t = time.time()
    recent = one('SELECT COUNT(*) n FROM reset_codes WHERE username=? AND created > ?', (u['username'], t - 3600))
    if recent and recent['n'] >= RESET_PER_HOUR:
        return None, f'more than {RESET_PER_HOUR} codes asked in an hour'
    code = f'{secrets.randbelow(1_000_000):06d}'
    with conn() as c:
        c.execute('UPDATE reset_codes SET used=1 WHERE username=? AND used=0', (u['username'],))   # only the newest code works
        c.execute('INSERT INTO reset_codes(username, code_hash, created, tries, used) VALUES(?,?,?,0,0)',
                  (u['username'], key_hash(u['username'] + ':' + code), t))
    return u['username'], code


def finish_reset(email, code, new_pw):
    """Check the code and set the new password. Returns (True, username) or (False, message for the screen).
    A good code also unlocks the account and signs the person out everywhere."""
    init()
    e = (email or '').strip().lower()
    u = one('SELECT username, active FROM users WHERE lower(email)=?', (e,)) if valid_email(e) else None
    bad = (False, 'The code is wrong or has expired. Ask for a new code.')
    if not u or not u['active']:
        return bad
    given = key_hash(u['username'] + ':' + (code or '').strip())
    r = one('SELECT * FROM reset_codes WHERE username=? AND used=0 ORDER BY created DESC', (u['username'],))
    if r and secrets.compare_digest(r['code_hash'], given):
        if time.time() - r['created'] > RESET_MINUTES * 60:
            return False, f'This code has expired (codes work for {RESET_MINUTES} minutes). Ask for a new code.'
        if r['tries'] >= RESET_TRIES:
            return bad
    else:
        if r:   # count the wrong try on the newest code (only one code is ever unused)
            execute('UPDATE reset_codes SET tries=tries+1 WHERE username=? AND used=0', (u['username'],))
        if one('SELECT 1 AS x FROM reset_codes WHERE username=? AND code_hash=? AND used=1', (u['username'], given)):
            return False, 'That code was replaced by a newer one. Use the code from the newest email.'
        return bad
    prob = password_problem(new_pw)
    if prob:
        return False, prob
    execute('UPDATE reset_codes SET used=1 WHERE username=?', (u['username'],))
    execute('UPDATE invites SET used=1 WHERE username=? AND used=0', (u['username'],))   # the code proves the email too
    set_password(u['username'], new_pw, must_change=0)      # also clears the wrong-password lock
    notice('password_changed', u['username'], 'reset code')
    return True, u['username']


def audit(user, session_id, action, detail=''):
    with conn() as c:
        c.execute('INSERT INTO audit VALUES(?,?,?,?,?)', (now(), user, session_id, action, detail if isinstance(detail, str) else json.dumps(detail)))

def session_dir(sid):
    d = os.path.join(BASE, 'sessions', sid)
    os.makedirs(os.path.join(d, 'images'), exist_ok=True)
    os.makedirs(os.path.join(d, 'inputs'), exist_ok=True)
    os.makedirs(os.path.join(d, 'outputs'), exist_ok=True)
    return d

def rows(sql, args=()):
    with conn() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]

def one(sql, args=()):
    r = rows(sql, args)
    return r[0] if r else None

def execute(sql, args=()):
    with conn() as c:
        c.execute(sql, args)

def executemany(sql, seq):
    with conn() as c:
        c.executemany(sql, seq)


# ---- files: kept on disk for speed, copied to the database so a cloud restart loses nothing
def _rel(path):
    return os.path.relpath(os.path.abspath(path), BASE).replace(os.sep, '/')


def store_file(path):
    """Copy a file under data/ into the database (no-op for local SQLite: the file is already on disk)."""
    if not PG or not path or not os.path.exists(path):
        return path
    with open(path, 'rb') as f:
        data = f.read()
    with conn() as c:
        c.execute('DELETE FROM stored_files WHERE path=?', (_rel(path),))
        c.execute('INSERT INTO stored_files(path,data,at) VALUES(?,?,?)', (_rel(path), data, now()))
    return path


def fetch_file(path):
    """Make sure a file is on disk, restoring it from the database if the host was restarted."""
    if path and not os.path.exists(path) and PG:
        r = one('SELECT data FROM stored_files WHERE path=?', (_rel(path),))
        if r:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as f:
                f.write(bytes(r['data']))
    return path


_settings_cache = {'at': 0.0, 'map': None}
_SETTINGS_TTL = 30.0   # seconds; settings change rarely, and a change here clears the cache at once


def get_setting(key, default=None):
    init()
    if _settings_cache['map'] is None or time.time() - _settings_cache['at'] > _SETTINGS_TTL:
        _settings_cache['map'] = {r['key']: r['value'] for r in rows('SELECT key, value FROM settings')}
        _settings_cache['at'] = time.time()
    return _settings_cache['map'].get(key, default)


def set_setting(key, value, user=''):
    with conn() as c:
        c.execute('DELETE FROM settings WHERE key=?', (key,))
        c.execute('INSERT INTO settings VALUES(?,?,?,?)', (key, value, user, now()))
    _settings_cache['map'] = None
    audit(user, '', 'Setting changed', f'{key} = {value}')

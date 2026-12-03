"""Storage for sessions, source data, WhatsApp records, results and audit logs.

One setting decides where data lives:
  DATABASE_URL empty          -> local SQLite file data/recon.db (one PC, testing)
  DATABASE_URL=postgresql://… -> any PostgreSQL: Supabase, AWS RDS, an office server.
Moving later = change DATABASE_URL only. Files the app creates are also copied into the
database (table stored_files) so they survive restarts of a cloud host.
"""
import sqlite3, os, re, json, hashlib, secrets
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


class _PgConn:
    """Small wrapper so the rest of the app can keep using sqlite-style calls."""
    def __init__(self):
        import psycopg
        from psycopg.rows import dict_row
        self.c = psycopg.connect(DATABASE_URL, row_factory=dict_row, prepare_threshold=None)

    def execute(self, sql, args=()):
        return self.c.execute(_pg_sql(sql), args)

    def executemany(self, sql, seq):
        seq = list(seq)
        if seq:
            with self.c.cursor() as cur:
                cur.executemany(_pg_sql(sql), seq)

    def executescript(self, script):
        for part in script.split(';'):
            if part.strip():
                self.c.execute(_pg_sql(part))

    def __enter__(self):
        return self

    def __exit__(self, et, ev, tb):
        if et is None: self.c.commit()
        else: self.c.rollback()
        self.c.close()


def now():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')

def conn():
    os.makedirs(BASE, exist_ok=True)
    if PG:
        return _PgConn()
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    return c

_ready = False


def init(default_users=True):
    global _ready
    if _ready:
        return
    with conn() as c:
        c.executescript(SCHEMA)
        if default_users and not c.execute('SELECT 1 FROM users').fetchone():
            for u, p, r in [('admin', 'admin123', 'Admin'), ('accounts', 'accounts123', 'Accounts'), ('operations', 'ops123', 'Operations')]:
                add_user(u, p, r, c)
    _ready = True

def _hash(pw, salt):
    return hashlib.pbkdf2_hmac('sha256', pw.encode(), salt.encode(), 120000).hex()

def add_user(username, pw, role, c=None):
    salt = secrets.token_hex(8)
    q = 'INSERT INTO users(username,pw_hash,salt,role,active,created_at) VALUES(?,?,?,?,1,?)'
    def go(cx):
        cx.execute('DELETE FROM users WHERE username=?', (username,))
        cx.execute(q, (username, _hash(pw, salt), salt, role, now()))
    if c is not None:
        go(c)
    else:
        with conn() as cx:
            go(cx)

def check_login(username, pw):
    with conn() as c:
        r = c.execute('SELECT * FROM users WHERE username=? AND active=1', (username,)).fetchone()
    if r and _hash(pw, r['salt']) == r['pw_hash']:
        return r['role']
    return None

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

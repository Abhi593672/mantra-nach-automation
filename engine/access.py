"""Roles and permissions.

CATALOG is the one list of every screen and feature that can be allowed. Admin ticks them per role on the
Roles & permissions page; roles are saved in the database (table roles). To add a new screen or feature later,
add one line to CATALOG (and PAGES for a screen): it appears on the Roles page, off for every role until ticked.

Fixed rules, whatever is ticked:
  * Admin is a fixed role with every permission; it cannot be edited or deleted, and one active Admin always remains.
  * The person who sent a NACH run cannot approve, send back or reject it; only its maker marks it uploaded.
"""

from __future__ import annotations

import json
import time

from . import db

ADMIN = 'Admin'

# (group, [(permission, what it allows)])
CATALOG = [
    ('NACH home', [
        ('nach.home.view', 'Open NACH home (waiting for you, find a transaction)'),
    ]),
    ('All results and result details', [
        ('nach.runs.view', 'Open All results and a result’s details'),
        ('nach.files.download', 'Download a result’s files (File 1 only after approval)'),
        ('nach.zip.download', 'Download the ZIP of many results'),
    ]),
    ('Upload ICICI file (maker)', [
        ('nach.new.view', 'Open Upload ICICI file'),
        ('nach.run.create', 'Upload ICICI files and make results'),
        ('nach.run.send', 'Send own results for approval'),
        ('nach.run.mark_uploaded', 'Mark own approved results as uploaded to AllCloud'),
        ('nach.drafts.all', 'Continue or discard anyone’s draft'),
    ]),
    ('Approvals (checker)', [
        ('nach.approvals.view', 'Open Approvals'),
        ('nach.run.approve', 'Approve results'),
        ('nach.run.send_back', 'Send results back to fix'),
        ('nach.run.reject', 'Reject results'),
    ]),
    ('LAN master', [
        ('nach.master.view', 'Open LAN master'),
        ('nach.master.edit', 'Add or update LANs'),
    ]),
    ('UPI reconciliation (shown only when switched on)', [
        ('upi.session.view', 'Open Today’s session'),
        ('upi.results.view', 'Open Results, Output files and Session history'),
        ('upi.bank', 'Upload bank statements'),
        ('upi.ac', 'Upload AllCloud reports'),
        ('upi.whatsapp', 'WhatsApp payments and screenshots'),
        ('upi.match', 'Start matching'),
    ]),
    ('Administration', [
        ('admin.members', 'Add and change members'),
        ('admin.roles', 'Create and change roles and permissions'),
        ('admin.settings', 'Change settings'),
        ('admin.log', 'See the activity log'),
        ('nach.run.hand_over', 'Hand a NACH result to another person'),
    ]),
]
ALL = [p for _, items in CATALOG for p, _ in items]
LABEL = {p: label for _, items in CATALOG for p, label in items}

# screen -> the permission that opens it (Home is open to everyone)
PAGES = {
    'NACH · Home': 'nach.home.view', 'NACH · Runs': 'nach.runs.view', 'NACH · Run': 'nach.runs.view',
    'NACH · New Run': 'nach.new.view', 'NACH · Approvals': 'nach.approvals.view', 'NACH · Master Upload': 'nach.master.view',
    'Daily Session': 'upi.session.view', 'Results': 'upi.results.view', 'Reports': 'upi.results.view',
    'Session History': 'upi.results.view', 'WhatsApp Download': 'upi.whatsapp', 'Downloaded Payments': 'upi.whatsapp',
    'Start Matching': 'upi.match',
    'Admin · Members': 'admin.members', 'Admin · Roles': 'admin.roles', 'Admin · Settings': 'admin.settings',
    'Admin · Log': 'admin.log', 'Admin · Failed UPI': 'admin.log',
    'Admin': ('admin.members', 'admin.roles', 'admin.settings', 'admin.log'),   # the older single Admin page: any one of these
}

# the roles the portal starts with: exactly the access they had before roles became editable
DEFAULT_ROLES = {
    'Operations': ('Prepares NACH results and marks them uploaded to AllCloud.', [
        'nach.home.view', 'nach.runs.view', 'nach.files.download', 'nach.zip.download', 'nach.new.view', 'nach.run.create',
        'nach.run.send', 'nach.run.mark_uploaded', 'nach.master.view', 'nach.master.edit',
        'upi.session.view', 'upi.results.view', 'upi.ac', 'upi.whatsapp', 'upi.match']),
    'Checker': ('Checks and approves NACH results.', [
        'nach.home.view', 'nach.runs.view', 'nach.files.download', 'nach.zip.download', 'nach.approvals.view',
        'nach.run.approve', 'nach.run.send_back', 'nach.run.reject', 'upi.results.view']),
    'Accounts': ('Sees NACH results; uploads bank statements for UPI.', [
        'nach.home.view', 'nach.runs.view', 'nach.files.download', 'nach.zip.download',
        'upi.session.view', 'upi.results.view', 'upi.bank']),
}

_cache: dict = {}
CACHE_SECONDS = 30


def init() -> None:
    """Create the roles table. The first time only, fill it with the starting roles (Admin may delete them later)."""
    with db.conn() as c:
        c.execute('CREATE TABLE IF NOT EXISTS roles(name TEXT PRIMARY KEY, description TEXT, perms TEXT, updated_by TEXT, updated_at TEXT)')
    if db.get_setting('roles_seeded', '') != '1':      # only the very first time: roles Admin deletes stay deleted
        if not db.one('SELECT 1 AS x FROM roles'):
            for name, (desc, perms) in DEFAULT_ROLES.items():
                db.execute('INSERT INTO roles(name, description, perms, updated_by, updated_at) VALUES(?,?,?,?,?)',
                           (name, desc, json.dumps(perms), 'system', db.now()))
        db.set_setting('roles_seeded', '1', 'system')
    _cache.clear()


def _table() -> dict:
    key = (db.PG, db.DB_PATH)                 # a cache per database (tests switch databases)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    t = {r['name']: {'description': r.get('description') or '', 'perms': set(json.loads(r['perms'] or '[]')),
                     'updated_by': r.get('updated_by') or '', 'updated_at': r.get('updated_at') or ''}
         for r in db.rows('SELECT * FROM roles')}
    _cache[key] = (time.time(), t)
    return t


def perms_of(role: str) -> set:
    if role == ADMIN:
        return set(ALL)
    return set(_table().get(role, {}).get('perms', set())) & set(ALL)


def can(role: str, perm: str) -> bool:
    return role == ADMIN or perm in perms_of(role)


def can_open(role: str, page: str) -> bool:
    need = PAGES.get(page)
    if need is None:
        return page == 'home' or role == ADMIN
    return any(can(role, p) for p in (need if isinstance(need, tuple) else (need,)))


def role_names() -> list:
    """For the member form: Admin first, then the saved roles."""
    return [ADMIN] + sorted(_table())


def roles() -> list:
    """Every role with its member count, for the Roles page."""
    counts = {r['role']: r['n'] for r in db.rows('SELECT role, COUNT(*) AS n FROM users GROUP BY role')}
    out = [{'name': ADMIN, 'description': 'Full access. Fixed: cannot be changed or deleted.', 'perms': set(ALL),
            'members': counts.get(ADMIN, 0), 'fixed': True, 'updated_by': '', 'updated_at': ''}]
    for name, r in sorted(_table().items()):
        out.append({'name': name, **r, 'members': counts.get(name, 0), 'fixed': False})
    return out


def usernames_with(perm: str) -> list:
    return [u['username'] for u in db.rows('SELECT username, role FROM users WHERE active=1') if can(u['role'], perm)]


class RoleError(Exception):
    """A problem the Admin must fix (shown on screen as it is)."""


def save_role(name: str, perms, description: str, by: str, old_name: str = '') -> None:
    """Create a role, or change one (old_name = its current name; renaming moves its members too)."""
    name = (name or '').strip()
    if not name:
        raise RoleError('Enter the role name.')
    if name.lower() == ADMIN.lower() or (old_name or '').lower() == ADMIN.lower():
        raise RoleError('Admin is a fixed role with full access; it cannot be created or changed.')
    if len(name) > 40:
        raise RoleError('Keep the role name under 40 characters.')
    t = _table()
    taken = {n.lower() for n in t if n != old_name}
    if name.lower() in taken:
        raise RoleError(f'A role named {name} already exists.')
    if old_name and old_name not in t:
        raise RoleError(f'The role {old_name} no longer exists.')
    perms = sorted(set(perms) & set(ALL))
    before = t.get(old_name, {}).get('perms', set()) if old_name else set()
    with db.conn() as c:
        if old_name:
            c.execute('UPDATE roles SET name=?, description=?, perms=?, updated_by=?, updated_at=? WHERE name=?',
                      (name, (description or '').strip(), json.dumps(perms), by, db.now(), old_name))
            if name != old_name:
                c.execute('UPDATE users SET role=? WHERE role=?', (name, old_name))
        else:
            c.execute('INSERT INTO roles(name, description, perms, updated_by, updated_at) VALUES(?,?,?,?,?)',
                      (name, (description or '').strip(), json.dumps(perms), by, db.now()))
    _cache.clear()
    added, removed = sorted(set(perms) - before), sorted(before - set(perms))
    detail = (f'renamed from {old_name}; ' if old_name and name != old_name else '') + \
        f"allowed: {', '.join(LABEL[p] for p in added) or 'nothing new'}" + \
        (f"; removed: {', '.join(LABEL[p] for p in removed)}" if removed else '')
    db.audit(by, '', 'Role changed' if old_name else 'Role created', f'{name}: {detail}')


def delete_role(name: str, by: str) -> None:
    if name == ADMIN:
        raise RoleError('Admin is a fixed role and cannot be deleted.')
    if name not in _table():
        raise RoleError(f'The role {name} no longer exists.')
    n = (db.one('SELECT COUNT(*) AS n FROM users WHERE role=?', (name,)) or {}).get('n', 0)
    if n:
        raise RoleError(f'{n} member(s) have the role {name}. Give them another role first.')
    db.execute('DELETE FROM roles WHERE name=?', (name,))
    _cache.clear()
    db.audit(by, '', 'Role deleted', name)


def can_disable(username: str) -> bool:
    """False for the last active Admin (someone must always be able to manage the portal)."""
    u = db.one('SELECT role, active FROM users WHERE username=?', (username,))
    if not u or u['role'] != ADMIN or not u['active']:
        return True
    return (db.one('SELECT COUNT(*) AS n FROM users WHERE role=? AND active=1', (ADMIN,)) or {}).get('n', 0) > 1


def set_member_role(username: str, role: str, by: str) -> str:
    """Change a member's role. The last active Admin keeps the Admin role."""
    if role not in role_names():
        raise RoleError('Choose one of the roles.')
    u = db.one('SELECT username, role, active FROM users WHERE username=?', (username,))
    if not u:
        raise RoleError('This member no longer exists.')
    if u['role'] == ADMIN and role != ADMIN and u['active']:
        admins = (db.one('SELECT COUNT(*) AS n FROM users WHERE role=? AND active=1', (ADMIN,)) or {}).get('n', 0)
        if admins <= 1:
            raise RoleError('This is the only active Admin. Make another member Admin first.')
    db.execute('UPDATE users SET role=? WHERE username=?', (role, username))
    db.audit(by, '', 'Member role changed', f"{username}: {u['role']} -> {role}")
    if role != u['role']:
        db.notice('role_changed', username, u['role'], role, by)
    name = db.one('SELECT full_name, email FROM users WHERE username=?', (username,)) or {}
    return f"{name.get('full_name') or name.get('email') or username} is now {role}."


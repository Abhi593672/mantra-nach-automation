"""Roles and permissions: starting roles, creating / renaming / deleting roles, the fixed Admin role, page access."""

import pytest

from engine import access, db
from engine.access import RoleError


def setup_function():
    db.init()


def test_starting_roles_keep_todays_access():
    names = access.role_names()
    assert names[0] == 'Admin' and {'Operations', 'Checker', 'Accounts'} <= set(names)
    assert access.can('Operations', 'nach.run.create') and not access.can('Operations', 'nach.run.approve')
    assert access.can('Checker', 'nach.run.approve') and not access.can('Checker', 'nach.run.create')
    assert not access.can('Accounts', 'nach.run.create') and access.can('Accounts', 'nach.runs.view')
    assert access.perms_of('Admin') == set(access.ALL)
    assert access.can_open('Operations', 'NACH · New Run') and not access.can_open('Checker', 'NACH · New Run')
    assert access.can_open('Checker', 'NACH · Approvals') and access.can_open('Accounts', 'home')
    assert not access.can_open('Operations', 'Admin') and access.can_open('Admin', 'Admin')


def test_create_rename_and_delete_a_role():
    access.save_role('Viewer', ['nach.home.view', 'nach.runs.view', 'not.a.permission'], 'Sees runs', 'boss')
    assert access.perms_of('Viewer') == {'nach.home.view', 'nach.runs.view'}          # unknown permissions dropped
    db.add_user('v@example.com', 'Xx-12345678!', 'Viewer', email='v@example.com')
    with pytest.raises(RoleError, match='already exists'):
        access.save_role('viewer', [], '', 'boss')
    access.save_role('Read only', ['nach.runs.view'], 'Sees runs', 'boss', old_name='Viewer')
    assert db.one('SELECT role FROM users WHERE username=?', ('v@example.com',))['role'] == 'Read only'   # members follow
    assert not access.can_open('Read only', 'NACH · Home') and access.can_open('Read only', 'NACH · Runs')
    with pytest.raises(RoleError, match='1 member'):
        access.delete_role('Read only', 'boss')
    access.set_member_role('v@example.com', 'Checker', 'boss')
    access.delete_role('Read only', 'boss')
    assert 'Read only' not in access.role_names()
    actions = [r['action'] for r in db.rows('SELECT action FROM audit')]
    assert {'Role created', 'Role changed', 'Role deleted', 'Member role changed'} <= set(actions)


def test_admin_role_is_fixed_and_one_active_admin_always_remains():
    with pytest.raises(RoleError, match='fixed'):
        access.save_role('Admin', [], '', 'boss')
    with pytest.raises(RoleError, match='fixed'):
        access.save_role('Boss', [], '', 'boss', old_name='Admin')
    with pytest.raises(RoleError, match='fixed'):
        access.delete_role('Admin', 'boss')
    only = db.one("SELECT username FROM users WHERE role='Admin'")['username']
    assert not access.can_disable(only)
    with pytest.raises(RoleError, match='only active Admin'):
        access.set_member_role(only, 'Checker', 'boss')
    db.add_user('second@example.com', 'Xx-12345678!', 'Admin', email='second@example.com')
    assert access.can_disable(only)
    access.set_member_role(only, 'Checker', 'second@example.com')


def test_a_custom_role_with_approve_permission_gets_approval_emails(monkeypatch):
    access.save_role('Senior Checker', ['nach.approvals.view', 'nach.run.approve'], '', 'boss')
    db.add_user('sc@example.com', 'Xx-12345678!', 'Senior Checker', email='sc@example.com')
    db.add_user('ops@example.com', 'Xx-12345678!', 'Operations', email='ops@example.com')
    users = access.usernames_with('nach.run.approve')
    assert 'sc@example.com' in users and 'ops@example.com' not in users


def test_deleted_starting_roles_are_not_created_again():
    for name in ('Operations', 'Checker', 'Accounts'):
        db.execute("UPDATE users SET role='Admin' WHERE role=?", (name,))
        access.delete_role(name, 'boss')
    access.init()                                                   # e.g. the portal restarts
    assert access.role_names() == ['Admin']

"""Administration, four pages: Members (list -> member / Add member), Roles & permissions (list -> role / Add role),
Settings and the Activity log. Every check and change is in the engine (members.py, access.py, db settings);
this file only draws the pages."""
import os
import time

import pandas as pd
import streamlit as st

import ui
from engine import access, db, mail, members, nach, service

from .auth import IDLE_MINUTES, PASSWORD_RULE
from .navigation import upi_on

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _act(fn, doing='Saving', then=None):
    """Run one change from a form: show that it is working, then its message (and a corner note) after the redraw,
    or the problem to fix. then(): what to open next (e.g. back to the list) when it worked."""
    with ui.Working(doing) as w:
        try:
            msg = fn()
            st.session_state.user_msg = msg
            w.done(msg or 'Saved.')
            if then:
                then()
            st.rerun()
        except (members.MemberError, access.RoleError) as e:
            w.failed('Not saved')
            st.error(str(e))


def _email_settings(user):
    """Admin: email notices through Brevo (key and sender live in the hosting secrets)."""
    st.markdown('**Email notices**')
    st.caption('Status: ' + mail.status_text())
    st.caption('Invites and password codes are always sent. Choose below which other notices go out. Every email is in the log.')
    if mail.configured():
        on = mail.switched_on()
        new_on = st.toggle('Send email notices', value=on)
        if new_on != on:
            db.set_setting('email_on', 'on' if new_on else 'off', user)
            ui.toast_next('Email notices switched ' + ('on.' if new_on else 'off.')); st.rerun()
    with st.expander('Which notices to send'):
        for group, items in mail.NOTICES:
            st.markdown(f'<div class="mc-kicker" style="margin-top:8px">{ui.esc(group)}</div>', unsafe_allow_html=True)
            for k, label in items:
                was = mail.notice_on(k)
                if st.checkbox(label, value=was, key='ntc_' + k) != was:
                    db.set_setting('notice_' + k, 'off' if was else 'on', user)
                    db.audit(user, '', 'Notice switched ' + ('off' if was else 'on'), label)
                    ui.toast_next(f"Notice switched {'off' if was else 'on'}: {label}"); st.rerun()
    with st.form('email_link'):
        url = st.text_input('Portal link put in each email', value=mail.portal_url(), placeholder='https://mantra-nach-upi.streamlit.app/')
        if st.form_submit_button('Save link') and url.strip() != mail.portal_url():
            db.set_setting('portal_url', url.strip(), user)
            ui.toast_next('Portal link saved.'); st.rerun()
    me = (db.one('SELECT email FROM users WHERE username=?', (user,)) or {}).get('email') or ''
    if mail.enabled() and me and st.button(f'Send a test email to {me}'):
        with ui.Working(f'Sending a test email to {me}') as w:
            ok, why = mail.send([me], 'Test email from the Collection Portal',
                                mail.page('Email is working', ['This test was sent from <b>Admin → Settings</b>. '
                                                               'Notices about NACH runs will arrive like this.'], 'Open the portal'),
                                user, 'email test', wait=True)
            if ok:
                w.done('Test email sent.', toast=False)
            else:
                w.failed('Test email not sent')
        (st.success if ok else st.error)(('Sent. Check your inbox (and the spam folder). ' if ok else 'Not sent. ') + why)


def assignable_roles():
    """Roles this person may give: only an Admin can make someone Admin."""
    names = access.role_names()
    return names if st.session_state.get('role') == access.ADMIN else [n for n in names if n != access.ADMIN]


# ---------- small shared pieces ----------

def _show(view, **keys):
    """Open a view inside an Administration page (list / one item / add form)."""
    st.session_state.adm_view = view
    for k, v in keys.items():
        st.session_state[k] = v


def _back(label, view):
    if st.button('\u2190 ' + label, type='tertiary', key='adm_back'):
        _show(view, adm_member=None, adm_role=None); st.rerun()


def _title_with_button(title, sub, button, view):
    """Page header with one action button on the right (e.g. Add member)."""
    a, b = st.columns([5, 1], vertical_alignment='bottom')
    with a:
        ui.header('Administration', title, sub)
    if button and b.button(button, type='primary', width='stretch', key='adm_add'):
        _show(view); st.rerun()


def _message():
    if st.session_state.get('user_msg'):
        st.success(st.session_state.pop('user_msg'))


def _clickable_table(rows, key):
    """A list where a click anywhere on a row (or its green Open column) returns that row's index."""
    df = pd.DataFrame([{'Open': 'Open \u203a', **r} for r in rows])
    pick = st.dataframe(df.style.map(lambda v: 'color:#006668; font-weight:600', subset=['Open']), hide_index=True, width='stretch',
                        on_select='rerun', selection_mode='single-cell', height=min(38 * (len(df) + 1) + 4, 560),
                        column_config={'Open': st.column_config.TextColumn('', width='small', pinned=True)},
                        key=f"{key}_{st.session_state.get('adm_table_n', 0)}")
    cells = pick.selection.cells if pick and pick.selection else []
    if cells:
        st.session_state.adm_table_n = st.session_state.get('adm_table_n', 0) + 1   # forget the click
        return cells[0][0]
    return None


# ---------- Members ----------

def _members():
    return db.rows('SELECT username, email, full_name, role, active, must_change, failed, last_login, created_at FROM users '
                   'ORDER BY full_name, username')


def _status_of(u):
    inv = members.invite_status(u['username']) if not u.get('last_login') else None
    if not u['active']:
        return 'Disabled'
    if inv:
        return f'{inv[0]} (sent {inv[1]})'
    if (u.get('failed') or 0) >= db.MAX_FAILS:
        return 'Locked'
    return 'Must set own password' if u.get('must_change') else 'Active'


def members_page(user, role):
    view = st.session_state.get('adm_view', 'list')
    if view == 'add':
        return _add_member(user)
    if view == 'member' and st.session_state.get('adm_member'):
        return _member(user, role, st.session_state.adm_member)
    _title_with_button('Members', 'Everyone who can sign in, their role and status. Click a member to change them.',
                       'Add member', 'add')
    _message()
    us = _members()
    i = _clickable_table([{'Name': u.get('full_name') or '', 'Email ID': u.get('email') or '(none yet: signs in as ' + u['username'] + ')',
                           'Role': u['role'], 'Status': _status_of(u), 'Last sign-in': u.get('last_login') or 'Never'} for u in us],
                         'members_table')
    if i is not None:
        _show('member', adm_member=us[i]['username']); st.rerun()


def _add_member(user):
    _back('Back to members', 'list')
    ui.header('Administration', 'Add member', 'They sign in with their email ID. Choose what they can do with their role.')
    names = assignable_roles()
    first = next((i for i, n in enumerate(names) if n != access.ADMIN), 0)   # never suggest Admin by default
    with st.columns([2, 1])[0].container(border=True):
        if mail.enabled():
            with st.form('invite', clear_on_submit=True, border=False):
                nn = st.text_input('Name')
                ne = st.text_input('Email ID (used to sign in)')
                nr = st.selectbox('Role', names, index=first)
                st.caption(f'They get an email with a link to set their own password (works once, for {members.INVITE_HOURS} hours). '
                           'That also confirms the email ID is right.')
                if st.form_submit_button('Send invite', type='primary'):
                    _act(lambda: members.invite(ne, nn, nr, user, st.session_state.get('name') or user), 'Sending the invite',
                         then=lambda: _show('list'))
        else:
            st.caption('Email is off (Settings \u2192 Email notices), so you set a starting password and share it yourself.')
            with st.form('adduser', clear_on_submit=True, border=False):
                nn = st.text_input('Name', key='au_name')
                ne = st.text_input('Email ID (used to sign in)', key='au_email')
                nr = st.selectbox('Role', names, index=first, key='au_role')
                p1 = st.text_input('Starting password', type='password')
                p2 = st.text_input('Type the password again', type='password')
                st.caption(PASSWORD_RULE + ' They must choose their own password at first sign-in.')
                if st.form_submit_button('Add member', type='primary'):
                    _act(lambda: members.add_with_password(ne, nn, nr, p1, p2, user), 'Adding the member', then=lambda: _show('list'))


def _member(user, role, username):
    _back('Back to members', 'list')
    u = next((x for x in _members() if x['username'] == username), None)
    if not u:
        st.info('This member is no longer in the list.')
        return
    ui.header('Administration', u.get('full_name') or u['username'], u.get('email') or u['username'])
    _message()
    ui.cards([('Role', u['role'], ''), ('Status', _status_of(u), ''), ('Last sign-in', u.get('last_login') or 'Never', ''),
              ('Member since', (u.get('created_at') or '')[:10], '')])
    if u['username'] == user:
        st.info('This is you. Change your own password with Forgot password on the sign-in page; another Admin can change your role.')
        return
    if role != access.ADMIN and u['role'] == access.ADMIN:
        st.info('Only an Admin can change an Admin.')
        return
    inv = members.invite_status(u['username']) if not u.get('last_login') else None
    if inv:
        with st.container(border=True):
            st.markdown('**Invite**')
            st.caption(f'{inv[0]}: sent {inv[1]} by {inv[2]}. They have not set a password yet.')
            a, b = st.columns(2)
            if a.button('Resend invite', width='stretch'):
                _act(lambda: members.resend(u['username'], user, st.session_state.get('name') or user), 'Sending the invite again')
            if b.button('Cancel invite', width='stretch', help='Removes this member (e.g. a wrong email ID).'):
                _act(lambda: members.cancel(u['username'], user), then=lambda: _show('list'))
    left, right = st.columns(2)
    with left.container(border=True):
        st.markdown('**Role**')
        with st.form('setrole', border=False):
            names = assignable_roles()
            nr2 = st.selectbox('Role', names, index=names.index(u['role']) if u['role'] in names else 0, label_visibility='collapsed')
            if st.form_submit_button('Change role', width='stretch') and nr2 != u['role']:
                _act(lambda: access.set_member_role(u['username'], nr2, user))
    with right.container(border=True):
        st.markdown('**Email ID**')
        with st.form('setmail', border=False):
            ce = st.text_input('Email ID', value=u.get('email') or '', label_visibility='collapsed')
            if st.form_submit_button('Save email ID', width='stretch'):
                _act(lambda: members.set_email(u['username'], ce, user))
    left, right = st.columns(2)
    with left.container(border=True):
        st.markdown('**Reset password**')
        st.caption('Sets a new starting password (also unlocks a locked account). They choose their own at the next sign-in.')
        with st.form('resetpw', clear_on_submit=True, border=False):
            r1 = st.text_input('New starting password', type='password')
            r2 = st.text_input('Type it again', type='password')
            st.caption(PASSWORD_RULE)
            if st.form_submit_button('Reset password', width='stretch'):
                _act(lambda: members.admin_reset(u['username'], r1, r2, user))
    with right.container(border=True):
        st.markdown('**Access**')
        if u['active'] and not access.can_disable(u['username']):
            st.caption('This is the only active Admin, so it cannot be disabled.')
        else:
            st.caption('A disabled member cannot sign in. Nothing they did is deleted; enable them again at any time.')
            if st.button('Disable member' if u['active'] else 'Enable member', width='stretch'):
                _act(lambda: members.set_active(u['username'], not u['active'], user))


# ---------- Roles & permissions ----------

def roles_page(user):
    view = st.session_state.get('adm_view', 'list')
    if view == 'add':
        return _role(user, None)
    if view == 'role' and st.session_state.get('adm_role'):
        return _role(user, st.session_state.adm_role)
    _title_with_button('Roles & permissions', 'What each role can see and do. Click a role to see or change it.', 'Add role', 'add')
    _message()
    all_roles = access.roles()
    i = _clickable_table([{'Role': r['name'], 'Members': r['members'],
                           'Permissions': 'All (fixed)' if r['fixed'] else f"{len(r['perms'])} of {len(access.ALL)}",
                           'About': r['description'],
                           'Last changed': f"{r['updated_at'][:16]} by {r['updated_by']}" if r['updated_at'] else ''} for r in all_roles],
                         'roles_table')
    if i is not None:
        _show('role', adm_role=all_roles[i]['name']); st.rerun()


def _role(user, name):
    """One role: what it can do (ticked), who has it, and save / delete. name=None: a new role."""
    _back('Back to roles', 'list')
    all_roles = access.roles()
    cur = next((r for r in all_roles if r['name'] == name), None) if name else None
    if name and not cur:
        st.info('This role is no longer in the list.')
        return
    ui.header('Administration', cur['name'] if cur else 'Add role',
              (cur['description'] or 'What this role can see and do.') if cur else 'Give it a name and tick what it can see and do.')
    _message()
    if cur and cur['fixed']:
        st.info('Admin is fixed: it can see and do everything, and it cannot be changed or deleted.')
    old = cur['name'] if cur else ''
    k = 're_' + (old or 'new') + '_'
    with st.container(border=True):
        a, b = st.columns([1, 2])
        new_name = a.text_input('Role name', value=old, key=k + 'name', placeholder='e.g. Senior Checker', disabled=bool(cur and cur['fixed']))
        about = b.text_input('About this role (optional)', value=cur['description'] if cur else '', key=k + 'about',
                             disabled=bool(cur and cur['fixed']))
    with st.container(border=True):
        st.markdown('**What this role can see and do**')
        have = set(access.ALL) if cur and cur['fixed'] else (cur['perms'] if cur else set())
        locked = bool(cur and cur['fixed'])
        chosen = []
        for group, items in access.CATALOG:
            keys = [k + p for p, _ in items]
            for p, _ in items:
                st.session_state.setdefault(k + p, p in have)

            def all_changed(keys=keys, gk=k + 'all_' + group):
                for x in keys:
                    st.session_state[x] = st.session_state[gk]
            st.markdown(f'<div class="mc-kicker" style="margin-top:8px">{ui.esc(group)}</div>', unsafe_allow_html=True)
            st.session_state[k + 'all_' + group] = all(st.session_state[x] for x in keys)
            st.checkbox('All', key=k + 'all_' + group, on_change=all_changed, disabled=locked)
            cols = st.columns(2)
            for i, (p, label) in enumerate(items):
                if cols[i % 2].checkbox(label, key=k + p, disabled=locked):
                    chosen.append(p)
        st.caption('The person who sent a run still cannot approve or reject it, and only its maker marks it uploaded, '
                   'whatever is ticked. Changes apply to members at their next click.')
    if cur:
        who = [m for m in _members() if m['role'] == cur['name']]
        with st.container(border=True):
            st.markdown(f'**Members with this role ({len(who)})**')
            st.markdown(', '.join(ui.esc(m.get('full_name') or m['username']) for m in who) if who else 'Nobody yet.',
                        unsafe_allow_html=True)
    if locked:
        return
    c1, c2, _ = st.columns([1, 1, 2])
    if c1.button('Save role' if old else 'Create role', type='primary', width='stretch'):
        def save():
            access.save_role(new_name, chosen, about, user, old_name=old)
            for x in [x for x in st.session_state if str(x).startswith(k)]:
                del st.session_state[x]
            return f'Role {new_name.strip()} saved with {len(chosen)} permission(s).'
        _act(save, 'Saving the role', then=lambda: _show('role', adm_role=new_name.strip()))
    if old and c2.button('Delete role', width='stretch', disabled=bool(cur['members']),
                         help='Give its members another role first.' if cur['members'] else None):
        def delete():
            access.delete_role(old, user)
            return f'Role {old} deleted.'
        _act(delete, 'Deleting the role', then=lambda: _show('list', adm_role=None))


# ---------- Settings, Activity log, Failed UPI runs ----------

def settings_page(user):
    ui.header('Administration', 'Settings', 'NACH settings, sign-in rules, email notices and the database.')
    with st.container(border=True):
        st.markdown('**NACH voucher ending**')
        cur = nach.voucher_bank()
        v = st.radio('Voucher ending', ['ICIC', 'ICICI'], index=0 if cur == 'ICIC' else 1, horizontal=True, label_visibility='collapsed')
        st.caption(f'Example: {nach.voucher("10-11-2026") if v == cur else "TPSL-10-11-2026-NACH5287-" + v}')
        if v != cur and st.button('Save', type='primary'):
            db.set_setting('nach_voucher_bank', v, user)
            ui.toast_next(f'Voucher ending saved: {v}.'); st.rerun()
        st.markdown('Ledger Name **ICICI Bank** \u00b7 Payment Type **EMI** \u00b7 Mode **Bank** \u00b7 Channel **NACH** \u00b7 Upload Status **ToDo**')
    with st.container(border=True):
        st.markdown('**NACH approval (maker\u2013checker)**')
        ap = nach.approval_on()
        new_ap = st.toggle('A Checker must approve each run before File 1 can be downloaded', value=ap)
        st.caption('On: Operations sends for approval and another person approves. Off: File 1 is released as soon as Operations creates the files.')
        if new_ap != ap:
            db.set_setting('nach_approval', 'on' if new_ap else 'off', user)
            ui.toast_next('NACH approval switched ' + ('on.' if new_ap else 'off.')); st.rerun()
        st.markdown(f'Sign-in: lock after **{db.MAX_FAILS}** wrong attempts \u00b7 sign out after **{IDLE_MINUTES}** minutes idle')
    with st.container(border=True):
        st.markdown('**UPI reconciliation (second automation)**')
        up = upi_on()
        new_up = st.toggle('Show UPI reconciliation in the menu and on Home', value=up)
        st.caption('Off: the UPI pages are hidden from everyone. Nothing is deleted; switch it on again at any time.')
        if new_up != up:
            db.set_setting('show_upi', 'on' if new_up else 'off', user)
            db.audit(user, '', 'UPI reconciliation shown' if new_up else 'UPI reconciliation hidden')
            ui.toast_next('UPI reconciliation ' + ('shown.' if new_up else 'hidden.')); st.rerun()
    with st.container(border=True):
        st.markdown('**Contacts and names**')
        with st.form('names', border=False):
            hc = st.text_input('Help contact shown in the menu (email or phone)', value=db.get_setting('help_contact', ''))
            wg = (st.text_input('WhatsApp collection group name (UPI)', value=db.get_setting('wa_group', '')) if upi_on()
                  else db.get_setting('wa_group', ''))
            if st.form_submit_button('Save'):
                for k, val in (('help_contact', hc.strip()), ('wa_group', wg.strip())):
                    if val != db.get_setting(k, ''):
                        db.set_setting(k, val, user)
                ui.toast_next('Contacts and names saved.'); st.rerun()
    with st.container(border=True):
        _email_settings(user)
    with st.container(border=True):
        st.markdown('**Database**')
        st.markdown('Database: **' + ('PostgreSQL' if db.PG else 'Local file (SQLite)') + '**')
        if st.button('Check database speed'):
            t0 = time.time()
            for _ in range(3):
                db.one('SELECT 1 x')
            ms = (time.time() - t0) / 3 * 1000
            st.info(f'One trip to the database takes about **{ms:.0f} ms**. A screen needs 3 to 6 trips. '
                    + ('That is slow: the database is far from where the portal runs.' if ms > 150 else 'That is fine.'))
    if upi_on():
        with st.expander('UPI configuration (config.json)'), open(os.path.join(ROOT, 'config.json')) as fh:
            st.code(fh.read(), language='json')


def log_page():
    ui.header('Administration', 'Activity log', 'Every sign-in, upload, approval, download and change, newest first.')
    with st.container(border=True):
        q = st.text_input('Search the log (user, action or detail)')
    logs = db.rows('SELECT at, username, session_id, action, detail FROM audit ORDER BY at DESC LIMIT 2000')
    if q:
        ql = q.lower(); logs = [x for x in logs if ql in ' '.join(str(v) for v in x.values()).lower()]
    if not logs:
        st.info('Nothing in the log yet. Every sign-in, upload, approval and download is added here as it happens.')
    else:
        st.dataframe(pd.DataFrame(logs[:500]).rename(columns={'at': 'Time', 'username': 'User', 'session_id': 'Run / session',
                                                              'action': 'Action', 'detail': 'Detail'}),
                     hide_index=True, width='stretch')


def failed_upi_page(user):
    ui.header('Administration', 'Failed UPI runs', 'UPI sessions that failed or got stuck, with a way to restart them.')
    bad = db.rows("SELECT id, status, match_start, error FROM sessions WHERE status IN ('FAILED','LOCKED','MATCHING')")
    if not bad:
        st.success('No failed or stuck sessions.')
    for b in bad:
        st.error(f"{b['id']} \u00b7 {b['status']} \u00b7 started {b['match_start']}")
        if b['error']:
            st.code(b['error'][:1500])
        if st.button(f"Restart {b['id']} with the same locked data", key='r' + b['id']):
            try:
                service.restart(b['id'], user); st.success('Restarted and completed.'); st.rerun()
            except Exception:
                st.error('The restart did not complete. Check the session in Session history and try again.')


def render(page, user, role):
    """One Administration page (the menu only shows the pages this role may open)."""
    if page == 'Admin \u00b7 Members':
        members_page(user, role)
    elif page == 'Admin \u00b7 Roles':
        roles_page(user)
    elif page == 'Admin \u00b7 Settings':
        settings_page(user)
    elif page == 'Admin \u00b7 Log':
        log_page()
    elif page == 'Admin \u00b7 Failed UPI':
        failed_upi_page(user)

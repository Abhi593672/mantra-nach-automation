"""Administration: members (invite, change, disable), roles & permissions, settings, the activity log.
Every check and change is in the engine (members.py, access.py, db settings); this file only draws the page."""
import os
import time

import pandas as pd
import streamlit as st

import ui
from engine import access, db, mail, members, nach, service

from .auth import IDLE_MINUTES, PASSWORD_RULE
from .navigation import upi_on

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _act(fn, doing='Saving'):
    """Run one change from a form: show that it is working, then its message (and a corner note) after the redraw,
    or the problem to fix."""
    with ui.Working(doing) as w:
        try:
            msg = fn()
            st.session_state.user_msg = msg
            w.done(msg or 'Saved.')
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


def roles_tab(user):
    """Roles & permissions: every role with its members; create a role or change what it can see and do."""
    msg = st.session_state.pop('role_msg', None)
    if msg:
        st.success(msg)
    all_roles = access.roles()
    st.dataframe(pd.DataFrame([{'Role': r['name'], 'Members': r['members'],
                                'Permissions': 'All (fixed)' if r['fixed'] else f"{len(r['perms'])} of {len(access.ALL)}",
                                'About': r['description'], 'Last changed': f"{r['updated_at'][:16]} by {r['updated_by']}" if r['updated_at'] else ''}
                               for r in all_roles]), hide_index=True, width='stretch')
    names = [r['name'] for r in all_roles if not r['fixed']]
    if 'role_pick_next' in st.session_state:          # set before the box is drawn (never after)
        nxt = st.session_state.pop('role_pick_next')
        st.session_state.role_pick = nxt if nxt in names else '➕ New role'
    pick = st.selectbox('Role to change', ['➕ New role'] + names, key='role_pick')
    cur = next((r for r in all_roles if r['name'] == pick), None)
    old = cur['name'] if cur else ''
    k = 're_' + (old or 'new') + '_'
    with st.container(border=True):
        a, b = st.columns([1, 2])
        name = a.text_input('Role name', value=old, key=k + 'name', placeholder='e.g. Senior Checker')
        about = b.text_input('About this role (optional)', value=cur['description'] if cur else '', key=k + 'about')
        st.markdown('**What this role can see and do**')
        have = cur['perms'] if cur else set()
        chosen = []
        for group, items in access.CATALOG:
            keys = [k + p for p, _ in items]
            for p, _ in items:
                st.session_state.setdefault(k + p, p in have)

            def all_changed(keys=keys, gk=k + 'all_' + group):
                for x in keys:
                    st.session_state[x] = st.session_state[gk]
            st.markdown(f'<div class="mc-kicker" style="margin-top:10px">{ui.esc(group)}</div>', unsafe_allow_html=True)
            st.session_state[k + 'all_' + group] = all(st.session_state[x] for x in keys)
            st.checkbox('All', key=k + 'all_' + group, on_change=all_changed)
            cols = st.columns(2)
            for i, (p, label) in enumerate(items):
                if cols[i % 2].checkbox(label, key=k + p):
                    chosen.append(p)
        st.caption('The person who sent a run still cannot approve or reject it, and only its maker marks it uploaded, '
                   'whatever is ticked. Changes apply to members at their next click.')
        c1, c2 = st.columns([1, 1])
        if c1.button('Save role' if old else 'Create role', type='primary', width='stretch'):
            try:
                access.save_role(name, chosen, about, user, old_name=old)
                for x in [x for x in st.session_state if str(x).startswith(k)]:
                    del st.session_state[x]
                st.session_state.role_msg = f'Role {name.strip()} saved with {len(chosen)} permission(s).'
                st.session_state.role_pick_next = name.strip()
                ui.toast_next(st.session_state.role_msg)
                st.rerun()
            except access.RoleError as e:
                st.error(str(e))
        if old and c2.button('Delete role', width='stretch', disabled=bool(cur['members']),
                             help='Give its members another role first.' if cur['members'] else None):
            try:
                access.delete_role(old, user)
                st.session_state.role_msg = f'Role {old} deleted.'
                ui.toast_next(st.session_state.role_msg)
                st.session_state.role_pick_next = ''
                st.rerun()
            except access.RoleError as e:
                st.error(str(e))


def render(user, role):
    """The Admin page: only the tabs this role may use."""
    ui.header('Administration', 'Members, roles & settings', 'Members, what each role can see and do, settings, and every action taken.')
    wanted = [('t1', 'Members', 'admin.members'), ('tr', 'Roles & permissions', 'admin.roles'), ('t2', 'Settings', 'admin.settings'),
              ('t3', 'Activity log', 'admin.log')] + ([('t4', 'Failed UPI runs', 'admin.log')] if upi_on() else [])
    shown = [(k, name) for k, name, perm in wanted if access.can(role, perm)]
    made = dict(zip([k for k, _ in shown], st.tabs([name for _, name in shown]), strict=True))
    t1, tr, t2, t3, t4 = (made.get(k) for k in ('t1', 'tr', 't2', 't3', 't4'))
    if tr is not None:
        with tr:
            roles_tab(user)
    if t1 is not None:
        with t1:
            us = db.rows('SELECT username, email, full_name, role, active, must_change, failed, last_login, created_at FROM users ORDER BY full_name, username')

            def login_of(u):
                return u.get('email') or u['username']

            def status_of(u):
                inv = members.invite_status(u['username']) if not u.get('last_login') else None
                if not u['active']:
                    return 'Disabled'
                if inv:
                    return f'{inv[0]} (sent {inv[1]})'
                if (u.get('failed') or 0) >= db.MAX_FAILS:
                    return 'Locked'
                return 'Must set own password' if u.get('must_change') else 'Active'

            st.dataframe(pd.DataFrame([{'Name': u.get('full_name') or '', 'Email ID': u.get('email') or '(none yet: signs in as ' + u['username'] + ')',
                                        'Role': u['role'], 'Status': status_of(u),
                                        'Last sign-in': u.get('last_login') or 'Never'} for u in us]), hide_index=True, width='stretch')
            if st.session_state.get('user_msg'):
                st.success(st.session_state.pop('user_msg'))
            c1, c2 = st.columns(2)
            with c1.container(border=True):
                st.markdown('**Add a member**')
                if mail.enabled():
                    with st.form('invite', clear_on_submit=True):
                        nn = st.text_input('Name')
                        ne = st.text_input('Email ID (used to sign in)')
                        nr = st.selectbox('Role', assignable_roles())
                        st.caption(f'They get an email with a link to set their own password (works once, for {members.INVITE_HOURS} hours). '
                                   'That also confirms the email ID is right.')
                        if st.form_submit_button('Send invite', type='primary'):
                            _act(lambda: members.invite(ne, nn, nr, user, st.session_state.get('name') or user), 'Sending the invite')
                if mail.enabled():
                    st.caption('Setting a starting password is only offered when email is off (Settings → Email notices).')
                else:
                    with st.expander('Set a starting password instead (no email)', expanded=True), st.form('adduser', clear_on_submit=True):
                        nn = st.text_input('Name', key='au_name')
                        ne = st.text_input('Email ID (used to sign in)', key='au_email')
                        p1 = st.text_input('Starting password', type='password')
                        p2 = st.text_input('Type the password again', type='password')
                        nr = st.selectbox('Role', assignable_roles(), key='au_role')
                        st.caption(PASSWORD_RULE + ' Share it with the person yourself; they must choose their own password at first sign-in.')
                        if st.form_submit_button('Add member'):
                            _act(lambda: members.add_with_password(ne, nn, nr, p1, p2, user), 'Adding the member')
            with c2.container(border=True):
                st.markdown('**Change a member**')
                others = {f"{u.get('full_name') or u['username']}  ·  {login_of(u)}  ·  {u['role']}": u for u in us
                          if u['username'] != user and (role == access.ADMIN or u['role'] != access.ADMIN)}
                pick = st.selectbox('Member', [''] + list(others))
                if pick:
                    u = others[pick]
                    inv = members.invite_status(u['username']) if not u.get('last_login') else None
                    if inv:
                        st.caption(f'{inv[0]}: sent {inv[1]} by {inv[2]}. They have not set a password yet.')
                        a, b = st.columns(2)
                        if a.button('Resend invite', width='stretch'):
                            _act(lambda: members.resend(u['username'], user, st.session_state.get('name') or user), 'Sending the invite again')
                        if b.button('Cancel invite', width='stretch', help='Removes this member (e.g. a wrong email ID).'):
                            _act(lambda: members.cancel(u['username'], user))
                    with st.form('setrole'):
                        names = assignable_roles()
                        nr2 = st.selectbox('Role', names, index=names.index(u['role']) if u['role'] in names else 0)
                        if st.form_submit_button('Change role', width='stretch') and nr2 != u['role']:
                            _act(lambda: access.set_member_role(u['username'], nr2, user))
                    with st.form('resetpw', clear_on_submit=True):
                        st.markdown('Set a new starting password (also unlocks a locked account)')
                        r1 = st.text_input('New starting password', type='password')
                        r2 = st.text_input('Type it again', type='password')
                        st.caption(PASSWORD_RULE)
                        if st.form_submit_button('Reset password', width='stretch'):
                            _act(lambda: members.admin_reset(u['username'], r1, r2, user))
                    with st.form('setmail'):
                        ce = st.text_input('Email ID', value=u.get('email') or '')
                        if st.form_submit_button('Save email ID', width='stretch'):
                            _act(lambda: members.set_email(u['username'], ce, user))
                    if u['active'] and not access.can_disable(u['username']):
                        st.caption('This is the only active Admin, so it cannot be disabled.')
                    elif st.button('Disable member' if u['active'] else 'Enable member', width='stretch'):
                        _act(lambda: members.set_active(u['username'], not u['active'], user))
    if t2 is not None:
        with t2:
            with st.container(border=True):
                st.markdown('**NACH voucher ending**')
                cur = nach.voucher_bank()
                v = st.radio('Voucher ending', ['ICIC', 'ICICI'], index=0 if cur == 'ICIC' else 1, horizontal=True, label_visibility='collapsed')
                st.caption(f'Example: {nach.voucher("10-11-2026") if v == cur else "TPSL-10-11-2026-NACH5287-" + v}')
                if v != cur and st.button('Save', type='primary'):
                    db.set_setting('nach_voucher_bank', v, user)
                    ui.toast_next(f'Voucher ending saved: {v}.'); st.rerun()
                st.markdown('Ledger Name **ICICI Bank** · Payment Type **EMI** · Mode **Bank** · Channel **NACH** · Upload Status **ToDo**')
                st.markdown('**NACH approval (maker–checker)**')
                ap = nach.approval_on()
                new_ap = st.toggle('A Checker must approve each run before File 1 can be downloaded', value=ap)
                st.caption('On: Operations sends for approval and another person approves. Off: File 1 is released as soon as Operations creates the files.')
                if new_ap != ap:
                    db.set_setting('nach_approval', 'on' if new_ap else 'off', user)
                    ui.toast_next('NACH approval switched ' + ('on.' if new_ap else 'off.')); st.rerun()
                st.markdown(f'Sign-in: lock after **{db.MAX_FAILS}** wrong attempts · sign out after **{IDLE_MINUTES}** minutes idle')
                st.markdown('**UPI reconciliation (second automation)**')
                up = upi_on()
                new_up = st.toggle('Show UPI reconciliation in the menu and on Home', value=up)
                st.caption('Off: the UPI pages are hidden from everyone. Nothing is deleted; switch it on again at any time.')
                if new_up != up:
                    db.set_setting('show_upi', 'on' if new_up else 'off', user)
                    db.audit(user, '', 'UPI reconciliation shown' if new_up else 'UPI reconciliation hidden')
                    ui.toast_next('UPI reconciliation ' + ('shown.' if new_up else 'hidden.')); st.rerun()
                st.markdown('**Contacts and names**')
                with st.form('names'):
                    hc = st.text_input('Help contact shown in the menu (email or phone)', value=db.get_setting('help_contact', ''))
                    wg = (st.text_input('WhatsApp collection group name (UPI)', value=db.get_setting('wa_group', '')) if upi_on()
                          else db.get_setting('wa_group', ''))
                    if st.form_submit_button('Save'):
                        for k, v in (('help_contact', hc.strip()), ('wa_group', wg.strip())):
                            if v != db.get_setting(k, ''):
                                db.set_setting(k, v, user)
                        ui.toast_next('Contacts and names saved.'); st.rerun()
                _email_settings(user)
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
    if t3 is not None:
        with t3:
            q = st.text_input('Search the log (user, action or detail)')
            logs = db.rows('SELECT at, username, session_id, action, detail FROM audit ORDER BY at DESC LIMIT 2000')
            if q:
                ql = q.lower(); logs = [x for x in logs if ql in ' '.join(str(v) for v in x.values()).lower()]
            if not logs:
                st.info('Nothing in the log yet. Every sign-in, upload, approval and download is added here as it happens.')
            else:
                st.dataframe(pd.DataFrame(logs[:500]).rename(columns={'at': 'Time', 'username': 'User', 'session_id': 'Run / session', 'action': 'Action', 'detail': 'Detail'}),
                             hide_index=True, width='stretch')
    if t4 is not None:
        with t4:
            bad = db.rows("SELECT id, status, match_start, error FROM sessions WHERE status IN ('FAILED','LOCKED','MATCHING')")
            if not bad:
                st.success('No failed or stuck sessions.')
            for b in bad:
                st.error(f"{b['id']} · {b['status']} · started {b['match_start']}")
                if b['error']:
                    st.code(b['error'][:1500])
                if st.button(f"Restart {b['id']} with the same locked data", key='r' + b['id']):
                    try:
                        service.restart(b['id'], user); st.success('Restarted and completed.'); st.rerun()
                    except Exception as e:
                        st.error(str(e))

"""Signing in: the sign-in page, first-sign-in password, forgot password, the invite page, and "stay signed in".
Every check and change is in engine/members.py and engine/db.py; this file only draws the pages and keeps the session."""
import time

import streamlit as st

import ui
from engine import db, mail, members

from .navigation import OLD_PAGES

IDLE_MINUTES = 20
MAX_HOURS = 8                # sign in again at least once a working day, even when active
LOGIN_COOKIE = 'mc_login'    # holds only a random sign-in key; the database decides whether it is still valid
PASSWORD_RULE = 'At least 10 characters, with a capital letter, a number and a symbol.'


def login_panel():
    """The left half of the sign-in and invite pages; returns the right column."""
    left, right = st.columns(2, gap='large', vertical_alignment='center')   # the form sits level with the middle of the panel
    with left:
        st.markdown(f'<div class="mc-login-left"><div class="mc-logo">{ui.logo_html(56)}</div>'
                    '<div class="name">Collection Portal</div></div>', unsafe_allow_html=True)
    return right.container(key='mc_login_right')


def invite_page(token):
    """Opened from the invite email: the new member sets their own password, which also proves their email ID."""
    with login_panel():
        u, why = members.invite_for(token)
        if not u:
            st.subheader('Invite link')
            st.error(why)
        else:
            st.subheader(f"Welcome, {u.get('full_name') or u['email']}")
            st.caption(f"Choose your password. You will sign in with **{u['email']}** as **{u['role']}**.")
            with st.form('invite_pw'):
                p1 = st.text_input('Password', type='password')
                p2 = st.text_input('Type it again', type='password')
                st.caption(PASSWORD_RULE)
                if st.form_submit_button('Set password and sign in', type='primary', width='stretch'):
                    ok, res = members.accept_invite(token, p1, p2)
                    if not ok:
                        st.error(res)
                    else:
                        members.joined(u)
                        st.query_params.clear()
                        st.session_state.clear()
                        ok, info = db.login(u['email'], p1)
                        if ok:
                            start_session(info['username'], info)
                        st.session_state.login_note = 'Password set. Sign in with your email ID and new password.'
                        st.rerun()
        if st.button('Go to sign in', type='tertiary'):
            st.query_params.clear()
            st.rerun()


def login_screen():
    ui.show_toasts()          # e.g. "You're signed out."
    with login_panel():
        if st.session_state.get('must_change'):
            st.subheader('Set your own password')
            st.caption('This is your first sign-in (or Admin reset your password). Replace the temporary password.')
            with st.form('pw'):
                p1 = st.text_input('New password', type='password')
                p2 = st.text_input('Type it again', type='password')
                st.caption(PASSWORD_RULE)
                if st.form_submit_button('Save and continue', type='primary', width='stretch'):
                    u = st.session_state.must_change
                    try:
                        members.change_own_password(u, p1, p2, st.session_state.get('tmp_pw') or '')
                    except members.MemberError as e:
                        st.error(str(e))
                    else:
                        info = st.session_state.pop('pending_login')
                        st.session_state.pop('must_change'); st.session_state.pop('tmp_pw', None)
                        start_session(u, info)
            return
        if st.session_state.get('forgot'):
            forgot_password()
            return
        st.subheader('Sign in')
        st.caption('Use the account created for you by Admin.')
        note = st.session_state.pop('login_note', None)
        if note:
            st.success(note)
        with st.form('login'):
            u = st.text_input('Email ID', autocomplete='username', placeholder='name@company.com')
            p = st.text_input('Password', type='password', autocomplete='current-password')
            if st.form_submit_button('Sign in', type='primary', width='stretch'):
                ok, info = db.login(u, p)
                if not ok:
                    db.audit((u or '').strip().lower() or '?', '', 'Sign-in failed', info['error'])
                    st.error(info['error'])
                elif info['must_change']:
                    st.session_state.update(must_change=info['username'], tmp_pw=p, pending_login=info); st.rerun()
                else:
                    start_session(info['username'], info)
        if st.button('Forgot password?', type='tertiary'):
            st.session_state.forgot = 'email'; st.rerun()
        if not db.has_users():
            st.warning('No Admin account yet. IT must set FIRST_ADMIN_EMAIL and FIRST_ADMIN_PASSWORD in the hosting secrets '
                       '(see the README), then reload this page.')
        elif first_start():
            st.info('First start: sign in with the Admin email ID and the starting password your IT team set, then add the real users.')


def _back_to_sign_in():
    for k in ('forgot', 'forgot_email'):
        st.session_state.pop(k, None)


def forgot_password():
    """Two steps: email ID -> a 6-digit code by email; code + new password. Same words whether or not the email ID exists."""
    a, b = st.columns([1, 16], vertical_alignment='center', gap='small')
    if a.button('Back to sign in', key='fp_back', icon=':material/arrow_back:', type='tertiary', help='Back to sign in'):
        _back_to_sign_in(); st.rerun()
    b.subheader('Forgot password')
    if not mail.enabled():
        st.info('Email is not set up yet, so codes cannot be sent. Ask Admin to reset your password.')
    elif st.session_state.forgot == 'email':
        st.caption('Type the email ID you sign in with. We will email you a 6-digit code.')
        with st.form('fp_email_form'):
            e = st.text_input('Email ID', placeholder='name@company.com')
            if st.form_submit_button('Send me a code', type='primary', width='stretch'):
                e = (e or '').strip().lower()
                members.send_reset_code(e)
                st.session_state.update(forgot='code', forgot_email=e); st.rerun()
    else:
        e = st.session_state.get('forgot_email', '')
        st.success(f'If {e} has an account, a code is on its way. Check your inbox and the Spam folder. '
                   f'It works for {db.RESET_MINUTES} minutes.')
        with st.form('fp_code_form'):
            code = st.text_input('6-digit code', max_chars=6)
            p1 = st.text_input('New password', type='password')
            p2 = st.text_input('Type it again', type='password')
            st.caption(PASSWORD_RULE)
            if st.form_submit_button('Set new password', type='primary', width='stretch'):
                try:
                    members.reset_with_code(e, code, p1, p2)
                except members.MemberError as err:
                    st.error(str(err))
                else:
                    for k in ('forgot', 'forgot_email'):
                        st.session_state.pop(k, None)
                    st.session_state.login_note = 'Password changed. Sign in with your new password.'
                    st.rerun()
        if st.button('Send a new code', type='tertiary'):
            st.session_state.forgot = 'email'; st.rerun()


@st.cache_data(ttl=300, show_spinner=False)
def first_start():
    """True until Admin has set their own password (asked at most every 5 minutes, not on every screen draw)."""
    return bool(db.one("SELECT 1 x FROM users WHERE role='Admin' AND must_change=1 AND last_login IS NULL"))


def start_session(user, info):
    key = db.new_login(user, 'home', MAX_HOURS * 3600)
    st.session_state.update(user=user, role=info['role'], name=info.get('name', user), page='home', last_seen=time.time(),
                            login_key=key, cookie_to_set=key, key_page='home', key_touch=time.time())
    db.audit(user, '', 'Signed in')
    st.rerun()


_KEEP_JS = """
export default function(component) {
    const { data, setStateValue } = component;
    const NAME = 'mc_login';
    const d = data || {};
    try {
        if (d.set) {
            localStorage.setItem(NAME, JSON.stringify({k: d.set, exp: Date.now() + d.max_age * 1000}));
            const s = location.protocol === 'https:' ? '; Secure' : '';
            document.cookie = NAME + '=' + d.set + '; Path=/; Max-Age=' + d.max_age + '; SameSite=Strict' + s;
        }
        if (d.clear) {
            localStorage.removeItem(NAME);
            document.cookie = NAME + '=; Path=/; Max-Age=0; SameSite=Strict';
        }
        let key = '';
        const raw = localStorage.getItem(NAME);
        if (raw) {
            const v = JSON.parse(raw);
            if (v && v.k && v.exp > Date.now()) { key = v.k; } else { localStorage.removeItem(NAME); }
        }
        if (d.read && window.__mcSent !== key) { window.__mcSent = key; setStateValue('key', key); }
    } catch (e) {
        if (d.read && window.__mcSent !== '') { window.__mcSent = ''; setStateValue('key', ''); }
    }
}
"""
_keeper = None


def login_keeper(**data):
    """A tiny script in the page that keeps this browser's sign-in key (browser storage + cookie) and,
    with read=True, sends it back after a reload. Works even where the hosting does not pass cookies on."""
    global _keeper
    if _keeper is None:
        _keeper = st.components.v2.component('mc_login_keeper', js=_KEEP_JS)
    return _keeper(key='mc_login_keeper', data=data, default={'key': None}, on_key_change=lambda: None)


def write_cookie(value, max_age):
    """Store (or clear, with an empty value) this browser's sign-in key."""
    if value and all(ch.isalnum() or ch in '-_' for ch in value):   # only our own random key ever goes in here
        login_keeper(set=value, max_age=int(max_age))
    elif not value:
        login_keeper(clear=True)


def _valid_key(v):
    return v if isinstance(v, str) and 20 <= len(v) <= 100 and all(ch.isalnum() or ch in '-_' for ch in v) else None


def cookie_key():
    """The sign-in key this browser sent as a cookie, or None (anything odd is ignored, never trusted)."""
    try:
        return _valid_key(st.context.cookies.get(LOGIN_COOKIE))
    except Exception:
        return None


def resume_from_cookie():
    """After a reload or in a new tab: sign back in with the browser's sign-in key and reopen the last page.
    First the cookie (if the hosting passes it on); otherwise the page script reads the key from the browser."""
    if 'user' in st.session_state or st.session_state.get('signed_out'):
        return
    key = cookie_key()
    if not key:
        res = login_keeper(read=True)
        sent = res.get('key') if hasattr(res, 'get') else getattr(res, 'key', None)
        if sent is None and not st.session_state.get('keeper_waited'):
            st.session_state.keeper_waited = True      # the page script has not answered yet: wait for it once
            st.caption('Signing you in…')
            st.button('Show the sign-in page')          # fallback if the browser blocks the page script
            st.stop()
        key = _valid_key(sent)
    info = db.resume_login(key, IDLE_MINUTES * 60, MAX_HOURS * 3600) if key else None
    if info:
        st.session_state.update(user=info['username'], role=info['role'], name=info['name'], page=OLD_PAGES.get(info['page'], info['page']),
                                last_seen=time.time(), login_key=key, key_page=info['page'], key_touch=time.time())


@st.dialog('Sign out?', width='small')
def confirm_sign_out():
    st.write('You will need your email ID and password to sign in again.')
    a, b = st.columns(2)
    if a.button('Cancel', width='stretch'):
        st.rerun()
    if b.button('Sign out', type='primary', width='stretch'):
        sign_out('Signed out')
        ui.toast_next("You're signed out.")
        st.rerun()


def sign_out(reason):
    db.audit(st.session_state.user, '', reason)
    db.end_login(st.session_state.get('login_key'))
    st.session_state.clear()
    st.session_state.signed_out = True      # the old cookie is still sent until the page reloads; never reuse it
    st.session_state.clear_cookie = True


def gate():
    """Run before any page: the invite link, "stay signed in", the idle limit and the sign-in page.
    Stops the page unless someone is signed in."""
    if st.query_params.get('invite'):
        invite_page(st.query_params.get('invite'))
        st.stop()
    resume_from_cookie()
    if 'user' in st.session_state and time.time() - st.session_state.get('last_seen', 0) > IDLE_MINUTES * 60:
        sign_out('Signed out (idle)')
        st.session_state.idle_msg = True
    if 'user' not in st.session_state:
        if st.session_state.pop('clear_cookie', None):
            write_cookie('', 0)
        if st.session_state.pop('idle_msg', None):
            st.warning(f'You were signed out after {IDLE_MINUTES} minutes of no activity.')
        login_screen()
        st.stop()
    st.session_state.pop('signed_out', None)
    if st.session_state.get('cookie_to_set'):
        write_cookie(st.session_state.pop('cookie_to_set'), MAX_HOURS * 3600)
    if not st.session_state.pop('auto_refresh', False):   # an automatic refresh is not activity
        st.session_state.last_seen = time.time()
        st.session_state.user_active = True

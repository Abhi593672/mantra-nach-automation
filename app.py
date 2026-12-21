"""Mantra Capital - Collection Portal (ICICI NACH upload + UPI reconciliation)
Run:  streamlit run app.py
"""
import json
import os
import tempfile
import time
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

# Settings come from the hosting's secrets (Streamlit Cloud "Secrets") or environment variables, never from the code:
#   DATABASE_URL          postgresql://...   (none: a local SQLite file)
#   FIRST_ADMIN_EMAIL     the first Admin's email ID      } used once, on an empty database;
#   FIRST_ADMIN_PASSWORD  their starting password         } it must be changed at the first sign-in
#   BREVO_API_KEY, MAIL_FROM (optional MAIL_FROM_NAME)    email notices through Brevo (none: no emails)
for _key in ('DATABASE_URL', 'FIRST_ADMIN_EMAIL', 'FIRST_ADMIN_PASSWORD', 'BREVO_API_KEY', 'MAIL_FROM', 'MAIL_FROM_NAME'):
    try:
        if _key in st.secrets and not os.environ.get(_key):
            os.environ[_key] = str(st.secrets[_key])
    except Exception:
        pass  # no secrets file
# engine reads DATABASE_URL when imported, so it comes after the secrets above
import ui  # noqa: E402
from engine import access, db, mail, members, nach, service, whatsapp  # noqa: E402
from engine.nach import notify as nach_notify  # noqa: E402

st.set_page_config(page_title='Mantra Capital – Collection Portal', page_icon='💠', layout='wide')
ui.setup()
db.init()
nach.init()
ROOT = os.path.dirname(os.path.abspath(__file__))
LOGO = ui.LOGO
IDLE_MINUTES = 20
MAX_HOURS = 8                # sign in again at least once a working day, even when active
LOGIN_COOKIE = 'mc_login'    # holds only a random sign-in key; the database decides whether it is still valid
CAN = {   # UPI actions -> the permission that allows them (Admin ticks permissions per role)
    'upload_bank': 'upi.bank', 'upload_ac': 'upi.ac', 'whatsapp': 'upi.whatsapp', 'match': 'upi.match',
}
STATUS_ICON = {'OPEN': 'Open', 'LOCKED': 'Locked', 'MATCHING': 'Matching…', 'CLOSED': 'Closed', 'FAILED': 'Failed'}

# ------------------------------------------------------------------ navigation and access
GROUPS = [
    ('Overview', [('home', 'Home')]),
    ('ICICI NACH upload', [('NACH · Home', 'NACH home'), ('NACH · Runs', 'All runs'), ('NACH · New Run', 'New run'),
                           ('NACH · Approvals', 'Approvals'), ('NACH · Master Upload', 'LAN master')]),
    ('UPI reconciliation', [('Daily Session', "Today's session"), ('WhatsApp Download', 'WhatsApp payments'), ('Downloaded Payments', 'Screenshots & OCR'),
                            ('Start Matching', 'Start matching'), ('Results', 'Results'), ('Reports', 'Output files'), ('Session History', 'Session history')]),
    ('Administration', [('Admin', 'Members, roles & settings')]),
]
# pages of the earlier 7-screen NACH layout (saved sign-ins, old links) open their new place
OLD_PAGES = {'NACH · Dashboard': 'NACH · Home', 'NACH · Output Files': 'NACH · Runs', 'NACH · Processing History': 'NACH · Runs',
             'NACH · ICICI File Upload': 'NACH · New Run', 'NACH · Review': 'NACH · New Run'}
LABEL = {pid: lbl for _, items in GROUPS for pid, lbl in items}
UPI_PAGES = {pid for title, items in GROUPS if title == 'UPI reconciliation' for pid, _ in items}
UPI_SUB = {'Daily Session': 'Accounts uploads the bank statement; Operations uploads the AllCloud report.',
           'WhatsApp Download': 'Read the payment screenshots from the collection group for the chosen dates.',
           'Downloaded Payments': 'Each screenshot with its LAN, UTR, amount and status. Problems are highlighted.',
           'Start Matching': 'Check the inputs and lock the session. Matching, files and closing are automatic.',
           'Results': 'Every bank row with its result.', 'Reports': 'Matching File, AllCloud Upload File and Exception File.',
           'Session History': 'Closed sessions stay read-only with their files and activity log.'}


def upi_on():
    """UPI reconciliation is hidden until Admin switches it on (Settings)."""
    return db.get_setting('show_upi', 'off') == 'on'


def can_view(role, pid):
    pid = OLD_PAGES.get(pid, pid)
    if pid in UPI_PAGES and not upi_on():
        return False
    return access.can_open(role, pid)


def go(pid):
    st.session_state.page = pid


# ------------------------------------------------------------------ login
def login_panel():
    """The left half of the sign-in and invite pages; returns the right column."""
    left, gap, right = st.columns([1.1, 0.12, 1])
    with left:
        st.markdown(f'''<div class="mc-login-left"><div class="mc-logo">{ui.logo_html(40)}</div>
<h1>Collection Portal</h1><p>ICICI NACH collection upload{' and UPI reconciliation' if upi_on() else ''}, prepared for AllCloud with every step checked and recorded.</p>
<div class="n"><span>1</span>Upload the ICICI file. The LAN is found automatically.</div>
<div class="n"><span>2</span>Review, then a second person approves.</div>
<div class="n"><span>3</span>Download the AllCloud file in the exact 17-column format.</div>
<p style="font-size:12px;color:#FFFFFF;margin-top:40px">Mantra Capital Ltd · Collection Portal v1.0</p></div>''', unsafe_allow_html=True)
    return right


def invite_page(token):
    """Opened from the invite email: the new member sets their own password, which also proves their email ID."""
    with login_panel():
        st.write('')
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
                st.caption('At least 10 characters, with a capital letter, a number and a symbol.')
                if st.form_submit_button('Set password and sign in', type='primary', width='stretch'):
                    if p1 != p2:
                        st.error('The two passwords are not the same.')
                    else:
                        ok, res = members.accept_invite(token, p1)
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
    with login_panel():
        st.write('')
        if st.session_state.get('must_change'):
            st.subheader('Set your own password')
            st.caption('This is your first sign-in (or Admin reset your password). Replace the temporary password.')
            with st.form('pw'):
                p1 = st.text_input('New password', type='password')
                p2 = st.text_input('Type it again', type='password')
                st.caption('At least 10 characters, with a capital letter, a number and a symbol.')
                if st.form_submit_button('Save and continue', type='primary', width='stretch'):
                    u = st.session_state.must_change
                    prob = 'The two passwords are not the same.' if p1 != p2 else db.password_problem(p1, st.session_state.get('tmp_pw'))
                    if prob:
                        st.error(prob)
                    else:
                        db.set_password(u, p1, must_change=0)
                        db.audit(u, '', 'Password changed at sign-in')
                        db.notice('password_changed', u, 'sign-in')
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
        st.caption(f'{db.MAX_FAILS} wrong attempts lock the account (Forgot password unlocks it); '
                   f'you are signed out after {IDLE_MINUTES} minutes of no activity.')
        if not db.has_users():
            st.warning('No Admin account yet. IT must set FIRST_ADMIN_EMAIL and FIRST_ADMIN_PASSWORD in the hosting secrets '
                       '(see the README), then reload this page.')
        elif first_start():
            st.info('First start: sign in with the Admin email ID and the starting password your IT team set, then add the real users.')


def forgot_password():
    """Two steps: email ID -> a 6-digit code by email; code + new password. Same words whether or not the email ID exists."""
    st.subheader('Forgot password')
    if not mail.enabled():
        st.info('Email is not set up yet, so codes cannot be sent. Ask Admin to reset your password.')
    elif st.session_state.forgot == 'email':
        st.caption('Type the email ID you sign in with. We will email you a 6-digit code.')
        with st.form('fp_email_form'):
            e = st.text_input('Email ID', placeholder='name@company.com')
            if st.form_submit_button('Send me a code', type='primary', width='stretch'):
                e = (e or '').strip().lower()
                user, code = db.start_reset(e)
                if user:
                    mail.send([e], 'Your password reset code', mail.page('Your password reset code', [
                        f'Your code is <b style="font-size:22px;letter-spacing:4px">{code}</b>',
                        f'It works once, for {db.RESET_MINUTES} minutes. Type it on the portal with your new password.',
                        'If you did not ask for this, ignore this email: your password stays the same.']), user, '')
                    db.audit(user, '', 'Password reset code sent', e)
                else:
                    db.audit(e or '?', '', 'Password reset asked, no code sent', code)
                st.session_state.update(forgot='code', forgot_email=e); st.rerun()
    else:
        e = st.session_state.get('forgot_email', '')
        st.success(f'If {e} has an account, a code is on its way. Check your inbox and the Spam folder. '
                   f'It works for {db.RESET_MINUTES} minutes.')
        with st.form('fp_code_form'):
            code = st.text_input('6-digit code', max_chars=6)
            p1 = st.text_input('New password', type='password')
            p2 = st.text_input('Type it again', type='password')
            st.caption('At least 10 characters, with a capital letter, a number and a symbol.')
            if st.form_submit_button('Set new password', type='primary', width='stretch'):
                if p1 != p2:
                    st.error('The two passwords are not the same.')
                else:
                    ok, res = db.finish_reset(e, code, p1)
                    if ok:
                        db.audit(res, '', 'Password reset with email code')
                        for k in ('forgot', 'forgot_email'):
                            st.session_state.pop(k, None)
                        st.session_state.login_note = 'Password changed. Sign in with your new password.'
                        st.rerun()
                    st.error(res)
        if st.button('Send a new code', type='tertiary'):
            st.session_state.forgot = 'email'; st.rerun()
    if st.button('Back to sign in', type='tertiary'):
        for k in ('forgot', 'forgot_email'):
            st.session_state.pop(k, None)
        st.rerun()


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


def sign_out(reason):
    db.audit(st.session_state.user, '', reason)
    db.end_login(st.session_state.get('login_key'))
    st.session_state.clear()
    st.session_state.signed_out = True      # the old cookie is still sent until the page reloads; never reuse it
    st.session_state.clear_cookie = True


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
user, role = st.session_state.user, st.session_state.role
if not st.session_state.get('reminder_checked'):     # once per visit: the first visit of the day sends the approval reminder
    st.session_state.reminder_checked = True
    try:                                              # a reminder must never stop the page
        nach_notify.daily_reminder()
    except Exception:
        pass


def allowed(k):
    return access.can(role, CAN[k])


if not can_view(role, st.session_state.get('page', 'home')):
    st.session_state.page = 'home'
page = OLD_PAGES.get(st.session_state.get('page', 'home'), st.session_state.get('page', 'home'))
st.session_state.page = page
# remember activity and the open page for "stay signed in" (at most one database write a minute, or when the page changes)
if st.session_state.pop('user_active', False) and (page != st.session_state.get('key_page') or time.time() - st.session_state.get('key_touch', 0) > 60):
    db.touch_login(st.session_state.get('login_key'), page)
    st.session_state.update(key_page=page, key_touch=time.time())

# ------------------------------------------------------------------ live updates
@st.fragment(run_every=15)
def watch_nach_runs():
    """Every 15 s: if any NACH run changed status (sent, approved, sent back...), reload the page so
    the Checker sees new runs and Operations sees approvals without signing in again."""
    sig = nach.status_signature()
    old = st.session_state.get('nach_sig')
    st.session_state.nach_sig = sig
    if old is not None and old != sig:
        st.session_state.auto_refresh = True
        st.rerun(scope='app')


# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.markdown(f'<div class="mc-logo" style="margin:4px 0 6px">{ui.logo_html(30)}</div>', unsafe_allow_html=True)
    pending = len(nach.runs_with_status('PENDING')) if access.can(role, 'nach.run.approve') else 0
    for title, items in GROUPS:
        vis = [(pid, lbl) for pid, lbl in items if can_view(role, pid)]
        if not vis:
            continue
        st.markdown(f'<div class="navhead">{title}</div>', unsafe_allow_html=True)
        for pid, lbl in vis:
            text = lbl + (f'  ({pending})' if pid == 'NACH · Approvals' and pending else '')
            if st.button(text, key='nav_' + pid, type='primary' if page == pid else 'secondary', width='stretch'):
                go(pid); st.rerun()
    if page in ('WhatsApp Download', 'Downloaded Payments', 'Start Matching', 'Results', 'Reports', 'Daily Session'):
        sessions = db.rows('SELECT id,status FROM sessions ORDER BY created_at DESC LIMIT 50')
        ids = [s['id'] for s in sessions]
        if ids:
            cur = st.session_state.get('sid') if st.session_state.get('sid') in ids else ids[0]
            st.markdown('<div class="navhead">UPI session</div>', unsafe_allow_html=True)
            st.session_state.sid = st.selectbox('UPI session', ids, index=ids.index(cur), label_visibility='collapsed',
                                                format_func=lambda i: f"{i} · {STATUS_ICON.get(next(s['status'] for s in sessions if s['id'] == i), '')}")
    helpdesk = db.get_setting('help_contact', '')
    st.markdown(f'<div class="sidefoot">Signed in as <b>{ui.esc(st.session_state.get("name") or user)}</b> · {ui.esc(role)}<br>Collection Portal v1.0'
                + (f'<br>Help: {ui.esc(helpdesk)}' if helpdesk else '') + '</div>', unsafe_allow_html=True)
    if st.button('Sign out', key='logout', width='stretch'):
        sign_out('Signed out'); st.rerun()

if page == 'home' or page.startswith('NACH'):   # UPI screens are never refreshed by NACH changes
    watch_nach_runs()

# ------------------------------------------------------------------ home
if page == 'home':
    ui.header('Welcome', f"Hello, {st.session_state.get('name') or user}", 'Your work for today.')
    todo = []
    if access.can(role, 'nach.run.approve'):
        for rid in nach.runs_with_status('PENDING'):
            todo.append((f'NACH run {rid} is waiting for your approval.', 'NACH · Approvals'))
    if access.can(role, 'nach.run.create'):
        for r in db.rows("SELECT id, status, maker, owner, by_user, comment FROM nach_runs WHERE status IN ('REVIEW','APPROVED','DONE') ORDER BY at DESC, id DESC"):
            if nach.owner(r) != user:
                continue      # each person sees only their own runs here
            if r['status'] == 'REVIEW':
                todo.append((f"NACH run {r['id']} is a draft" + (f' (sent back: "{r["comment"]}")' if r.get('comment') else '') +
                             '. Review it and send it for approval, or discard it.', 'NACH · New Run'))
            else:
                todo.append((f"NACH run {r['id']} is approved. Download File 1, upload it into AllCloud, then mark it as uploaded.", 'NACH · Run'))
    for i, (text, target) in enumerate(todo[:6]):
        c1, c2 = st.columns([5, 1])
        c1.markdown(f'<div class="mc-banner" style="background:#FFF4DB;color:#6B4500;margin:0"><b>Waiting for you:</b> {ui.esc(text)}</div>', unsafe_allow_html=True)
        if c2.button('Open', key=f'todo{i}', type='primary', width='stretch'):
            rid = text.split()[2]
            st.session_state['nach_open' if target == 'NACH · Run' else 'nach_run'] = rid
            go(target); st.rerun()
    c1, c2 = st.columns(2) if upi_on() else (st.container(), None)
    with c1.container(border=True):
        st.markdown('<div class="mc-kicker">Automation 1</div>', unsafe_allow_html=True)
        st.markdown('#### ICICI NACH Collection Upload')
        st.caption('Upload the ICICI file → LAN found automatically → review → a Checker approves → File 1 into AllCloud.')
        tgt = 'NACH · Home'
        if st.button('Open NACH upload', type='primary', key='h1'):
            go(tgt); st.rerun()
    if c2 is None:
        st.stop()
    with c2.container(border=True):
        st.markdown('<div class="mc-kicker">Automation 2</div>', unsafe_allow_html=True)
        st.markdown('#### UPI Collection Reconciliation')
        st.caption("Today's session → bank + AllCloud reports → WhatsApp screenshots with OCR → exact matching → three Excel files.")
        tgt = 'Daily Session' if can_view(role, 'Daily Session') else 'Results'
        if st.button('Open UPI reconciliation', key='h2'):
            go(tgt); st.rerun()
    st.stop()

if page.startswith('NACH'):
    from screens import nach as nach_screens
    nach_screens.render(page, user, role, go)
    st.stop()

sid = st.session_state.get('sid')
S = service.get(sid) if sid else None


def need_session():
    if not S:
        st.info("No session yet. Open **Today's session** to start one.")
        st.stop()


def _email_settings(user):
    """Admin: email notices through Brevo (key and sender live in the hosting secrets)."""
    st.markdown('**Email notices**')
    st.caption('Status: ' + mail.status_text())
    st.caption('Invites and password codes are always sent. Choose below which other notices go out. Every email is in the log.')
    if mail.configured():
        on = mail.switched_on()
        new_on = st.toggle('Send email notices', value=on)
        if new_on != on:
            db.set_setting('email_on', 'on' if new_on else 'off', user); st.rerun()
    with st.expander('Which notices to send'):
        for group, items in mail.NOTICES:
            st.markdown(f'<div class="mc-kicker" style="margin-top:8px">{ui.esc(group)}</div>', unsafe_allow_html=True)
            for k, label in items:
                was = mail.notice_on(k)
                if st.checkbox(label, value=was, key='ntc_' + k) != was:
                    db.set_setting('notice_' + k, 'off' if was else 'on', user)
                    db.audit(user, '', 'Notice switched ' + ('off' if was else 'on'), label)
                    st.rerun()
    with st.form('email_link'):
        url = st.text_input('Portal link put in each email', value=mail.portal_url(), placeholder='https://mantra-nach-upi.streamlit.app/')
        if st.form_submit_button('Save link') and url.strip() != mail.portal_url():
            db.set_setting('portal_url', url.strip(), user); st.rerun()
    me = (db.one('SELECT email FROM users WHERE username=?', (user,)) or {}).get('email') or ''
    if mail.enabled() and me and st.button(f'Send a test email to {me}'):
        ok, why = mail.send([me], 'Test email from the Collection Portal',
                            mail.page('Email is working', ['This test was sent from <b>Admin → Settings</b>. '
                                                           'Notices about NACH runs will arrive like this.'], 'Open the portal'),
                            user, 'email test', wait=True)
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
                st.rerun()
            except access.RoleError as e:
                st.error(str(e))
        if old and c2.button('Delete role', width='stretch', disabled=bool(cur['members']),
                             help='Give its members another role first.' if cur['members'] else None):
            try:
                access.delete_role(old, user)
                st.session_state.role_msg = f'Role {old} deleted.'
                st.session_state.role_pick_next = ''
                st.rerun()
            except access.RoleError as e:
                st.error(str(e))


def header(title, sub=''):
    ui.header('UPI reconciliation', LABEL.get(page, title), UPI_SUB.get(page, ''))
    if S:
        kind = {'CLOSED': 'good', 'FAILED': 'bad', 'OPEN': 'info'}.get(S['status'], 'warn')
        st.markdown(f"Session **{S['id']}** &nbsp; {ui.pill(STATUS_ICON.get(S['status'], S['status']), kind)}" + (f" · <span style='color:#333333'>{ui.esc(sub)}</span>" if sub else ''), unsafe_allow_html=True)


def save_upload(f):
    p = os.path.join(tempfile.mkdtemp(), f.name)
    with open(p, 'wb') as o:
        o.write(f.getbuffer())
    return p


# ------------------------------------------------------------------ UPI pages
if page == 'Daily Session':
    today = datetime.now().strftime('%Y%m%d')
    todays = db.rows("SELECT id FROM sessions WHERE id LIKE ? ORDER BY id DESC", (f'RS-{today}-%',))
    if not todays and (allowed('upload_bank') or allowed('upload_ac')):
        st.session_state.sid = service.new_session('system'); st.rerun()
    if todays and (not S or not S['id'].startswith(f'RS-{today}')) and not st.session_state.get('picked_old'):
        st.session_state.sid = todays[0]['id']; S = service.get(st.session_state.sid)
    need_session()
    header('', f"created {S['created_at']} by {S['created_by']}")
    if access.can(role, 'admin.settings') and S['status'] != 'OPEN' and st.button('Start another session for today'):
        st.session_state.sid = service.new_session(user); st.rerun()
    c1, c2 = st.columns(2)
    with c1:
        st.subheader('1. ICICI Bank Statement')
        st.caption('Uploaded by Accounts (.xlsx, .xls or .csv)')
        if S['bank_file']:
            st.success(f"✔ {S['bank_file']}  \nby {S['bank_by']} at {S['bank_at']}  \nPeriod: {S['bank_period']}")
        if S['status'] == 'OPEN' and allowed('upload_bank'):
            f = st.file_uploader('Bank statement', type=['xlsx', 'xls', 'csv'], key='bank', label_visibility='collapsed')
            if f and st.button('Upload bank statement'):
                try:
                    rows, probs = service.upload_bank(sid, save_upload(f), f.name, user)
                    st.success(f'Accepted: {len(rows)} rows'); [st.warning(p) for p in probs]; st.rerun()
                except Exception as e:
                    st.error(str(e))
        elif S['status'] == 'OPEN':
            st.info('Only Accounts or Admin can upload the bank statement.')
        b = db.rows('SELECT classification, COUNT(*) n, SUM(credit) credit FROM bank_rows WHERE session_id=? GROUP BY classification', (sid,))
        if b:
            st.dataframe(pd.DataFrame(b).rename(columns={'classification': 'Classification', 'n': 'Rows', 'credit': 'Credit ₹'}), hide_index=True)
    with c2:
        st.subheader('2. AllCloud Collection Report')
        st.caption('Uploaded by Operations (.xlsx, .xls or .csv)')
        if S['ac_file']:
            st.success(f"✔ {S['ac_file']}  \nby {S['ac_by']} at {S['ac_at']}")
        if S['status'] == 'OPEN' and allowed('upload_ac'):
            f = st.file_uploader('AllCloud report', type=['xlsx', 'xls', 'csv'], key='ac', label_visibility='collapsed')
            if f and st.button('Upload AllCloud report'):
                try:
                    rows, probs = service.upload_allcloud(sid, save_upload(f), f.name, user)
                    st.success(f'Accepted: {len(rows)} rows'); [st.warning(p) for p in probs]; st.rerun()
                except Exception as e:
                    st.error(str(e))
        elif S['status'] == 'OPEN':
            st.info('Only Operations or Admin can upload the AllCloud report.')
        n = db.one('SELECT COUNT(*) n FROM ac_rows WHERE session_id=?', (sid,))['n']
        if n:
            st.metric('AllCloud rows', n)
    st.divider()
    issues = service.readiness(sid)
    if S['status'] == 'OPEN':
        if issues:
            st.warning('Before matching: ' + ' · '.join(issues))
        else:
            st.success('All inputs ready. Go to **Start Matching**.')

elif page == 'WhatsApp Download':
    need_session()
    header('WhatsApp Download')
    if S['wa_summary']:
        w = json.loads(S['wa_summary'])
        st.caption(f"Last download: {S['wa_start']} to {S['wa_end']} · {S['wa_source']} · by {S['wa_by']} at {S['wa_at']}")
        m = st.columns(7)
        for col, (k, lbl) in zip(m, [('messages', 'Messages checked'), ('images', 'Images downloaded'), ('download_errors', 'Download errors'),
                                     ('duplicates', 'Duplicates'), ('ocr_complete', 'OCR complete'), ('unreadable', 'Unreadable / incomplete'),
                                     ('missing_lan', 'Missing / unclear LAN')], strict=True):
            col.metric(lbl, w.get(k, 0))
    if S['status'] != 'OPEN':
        st.info('Session is locked. WhatsApp records can no longer change.')
        st.stop()
    if not allowed('whatsapp'):
        st.info('Only Operations or Admin can download WhatsApp payments.')
        st.stop()
    st.subheader('Select messages')
    c1, c2 = st.columns(2)
    start = c1.date_input('Start date', value=date.today() - timedelta(days=1), format='DD/MM/YYYY')
    end = c2.date_input('End date', value=date.today(), format='DD/MM/YYYY')
    src = st.radio('Source', ['WhatsApp export ZIP (works now)', 'WhatsApp Web RPA – dedicated company number'], horizontal=True)
    zf = None
    if src.startswith('WhatsApp export'):
        st.caption('On the dedicated company phone: open the collection group → ⋮ → More → Export chat → **Include media** → save the ZIP and upload it here.')
        zf = st.file_uploader('WhatsApp export ZIP', type=['zip'])
    else:
        st.warning('The RPA connection will be enabled after the WhatsApp access test (PRD rule 16.9). Use the export ZIP until then.')
    if st.button('⬇️ Download WhatsApp Payments', type='primary', disabled=(start > end) or (src.startswith('WhatsApp export') and not zf)):
        try:
            source = (whatsapp.ExportZipSource(save_upload(zf)) if zf
                      else whatsapp.WhatsAppWebRPASource(db.get_setting('wa_group', ''), 'profile'))
            bar = st.progress(0.0, 'Starting')
            s = service.download_whatsapp(sid, source, start, end, user, progress=lambda p, t: bar.progress(p, t))
            st.success(f"Done: {s['images']} images, {s['download_errors']} download errors, {s['duplicates']} duplicates.")
            st.rerun()
        except Exception as e:
            st.error(str(e))

elif page == 'Downloaded Payments':
    need_session()
    header('Downloaded Payments')
    imgs = db.rows('SELECT * FROM wa_images WHERE session_id=? ORDER BY seq', (sid,))
    if not imgs:
        st.info('No WhatsApp payments downloaded yet.')
        st.stop()
    df = pd.DataFrame([{'ID': i['img_id'], 'Time': i['ts'][:16], 'Sender': i['sender'], 'Caption / text': (i['caption'] or '')[:40],
                        'LAN ID': i['lan_id'] or '—', 'LAN pairing': i['pairing'], 'UTR': i['utr'] or '', 'Amount ₹': i['amount'],
                        'Date': i['pay_date'] or '', 'Status': i['pay_status'] or '', 'OCR': i['ocr_result'] or '',
                        'Flags': ' '.join(x for x in [('⚠ ' + i['download_error']) if i['download_error'] else '', ('⧉ ' + i['dup_flag']) if i['dup_flag'] else ''] if x)}
                       for i in imgs])
    f = st.selectbox('Show', ['All', 'Problems only (no LAN, OCR issue, error, duplicate)'])
    if f != 'All':
        df = df[(df['LAN ID'] == '—') | (df['OCR'] != 'Complete') | (df['Flags'] != '') | (df['Status'] != 'Success')]
    st.dataframe(df, hide_index=True, width='stretch', height=380)
    st.subheader('Screenshot viewer')
    pick = st.selectbox('Screenshot', [i['img_id'] for i in imgs], format_func=lambda x: f"{x} · {next(i['sender'] for i in imgs if i['img_id'] == x)}")
    i = next(i for i in imgs if i['img_id'] == pick)
    c1, c2 = st.columns([1, 2])
    with c1:
        if i['path'] and os.path.exists(i['path']):
            st.image(i['path'], width=280)
        else:
            st.error(i['download_error'] or 'No image')
    with c2:
        st.markdown(f"**Message ref:** {i['msg_ref']}  \n**Sender:** {i['sender']}  \n**Time:** {i['ts']}  \n**Caption:** {i['caption'] or '—'}")
        st.markdown(f"**LAN ID:** {i['lan_id'] or '—'}  \n**Pairing:** {i['pairing']}  \n**LAN text used:** {i['lan_raw'] or '—'}")
        st.markdown(f"**OCR:** {i['ocr_result']}  \nUTR `{i['utr']}` (read: {i['utr_raw']})  \nAmount ₹{i['amount']} (read: {i['amount_raw']})  \n"
                    f"Date {i['pay_date']} {i['time_raw']} (read: {i['date_raw']})  \nStatus {i['pay_status']} (read: {i['status_raw']})")
        if i['dup_flag']:
            st.warning(i['dup_flag'])
        with st.expander('Full OCR text'):
            st.code(i['ocr_text'] or '')

elif page == 'Start Matching':
    need_session()
    header('Start Matching')
    if S['status'] != 'OPEN':
        st.info(f"Matching already ran for this session ({S['status']}). See **Results** and **Reports**.")
        if S['status'] == 'FAILED':
            st.error('Processing stopped with an error. An Admin can restart it from the **Admin** page using the same locked data.')
        st.stop()
    issues = service.readiness(sid)
    w = json.loads(S['wa_summary']) if S['wa_summary'] else {}
    st.subheader('Confirm the inputs')
    st.table(pd.DataFrame([
        ['ICICI bank statement', S['bank_file'] or '❌ missing', S['bank_period'] or ''],
        ['AllCloud collection report', S['ac_file'] or '❌ missing', ''],
        ['WhatsApp date range', f"{S['wa_start']} to {S['wa_end']}" if S['wa_start'] else '❌ not downloaded', S['wa_source'] or ''],
        ['WhatsApp images', w.get('images', 0), f"{w.get('download_errors', 0)} download errors · {w.get('duplicates', 0)} duplicates"],
        ['Known issues', f"{w.get('unreadable', 0)} unreadable · {w.get('missing_lan', 0)} missing/unclear LAN", 'will go to the Exception File'],
    ], columns=['Input', 'Value', 'Notes']))
    if issues:
        st.error('Cannot start: ' + ' · '.join(issues))
        st.stop()
    if not allowed('match'):
        st.info('Only Operations or Admin can start matching.')
        st.stop()
    ok = st.checkbox('I have checked the file names, date range, image count and known errors. Lock the session and start matching.')
    if st.button('🔒 Start Matching', type='primary', disabled=not ok):
        bar = st.progress(0.0, 'Locking session')
        try:
            s = service.start_matching(sid, user, progress=lambda p, t: bar.progress(p, t))
            st.success(f"Matching complete. Session closed. {s['uploads']} AllCloud upload rows, {s['exceptions']} exceptions.")
            st.balloons()
        except Exception as e:
            st.error(f'Matching stopped: {e}')

elif page == 'Results':
    need_session()
    header('Results')
    if not S['summary']:
        st.info('No results yet. Run **Start Matching** first.')
        if S['status'] == 'FAILED':
            st.error(S['error'].split('\n')[0])
        st.stop()
    sm = json.loads(S['summary'])
    stt = sm['statuses']
    m = st.columns(5)
    m[0].metric('Bank rows checked', sm['bank_rows'])
    m[1].metric('Matched / already in AllCloud', stt.get('Matched / Already in AllCloud', 0))
    m[2].metric('New AllCloud uploads', sm['uploads'])
    m[3].metric('Override required', stt.get('Exception - Override Required', 0))
    m[4].metric('Exceptions (all)', sm['exceptions'])
    files = service.output_files(sid)
    fm = next(f for f in files if 'Matching_File' in f)
    fe = next(f for f in files if 'Exception_File' in f)
    fu = next(f for f in files if 'AllCloud_Upload' in f)
    t1, t2, t3 = st.tabs(['Matching (every bank row)', 'Exceptions to review', 'AllCloud upload rows'])
    with t1:
        d = pd.read_excel(fm, sheet_name='Matching', dtype=str).fillna('')
        sel = st.multiselect('Status', sorted(d['Matching Status'].unique()), default=sorted(d['Matching Status'].unique()))
        st.dataframe(d[d['Matching Status'].isin(sel)][['Bank Row', 'Bank Txn Date', 'Bank UTR', 'Credit', 'Verified LAN ID', 'WhatsApp Sender',
                                                         'OCR Amount', 'AllCloud UTR', 'Matching Status', 'Reason']], hide_index=True, width='stretch')
    with t2:
        d = pd.read_excel(fe, dtype=str).fillna('')
        st.dataframe(d[['Exception ID', 'Exception Type', 'Bank UTR', 'Bank Amount', 'WhatsApp Sender', 'LAN ID', 'Current Value', 'Expected Value',
                        'Mismatch', 'Suggested Action']], hide_index=True, width='stretch')
    with t3:
        st.dataframe(pd.read_excel(fu, dtype=str).fillna(''), hide_index=True, width='stretch')

elif page == 'Reports':
    need_session()
    header('Reports')
    files = service.output_files(sid) if S['status'] == 'CLOSED' else []
    if not files:
        st.info('Reports appear here when the session is closed.')
        st.stop()
    labels = {'Matching_File': '📘 Matching File', 'AllCloud_Upload': '📗 AllCloud Upload File', 'Exception_File': '📙 Exception File'}
    for f in files:
        lbl = next(v for k, v in labels.items() if k in f)
        with open(f, 'rb') as fh:
            st.download_button(f'{lbl} — {os.path.basename(f)}', fh.read(), os.path.basename(f), width='stretch')
    with open(service.bundle(sid), 'rb') as fh:
        st.download_button('🗂️ All three files + screenshots (ZIP, screenshot links work)', fh.read(), f'{sid}_outputs.zip', type='primary', width='stretch')
    st.caption('The AllCloud Upload File is only created here. Uploading it into AllCloud is done outside this system.')

elif page == 'Session History':
    ui.header('UPI reconciliation', 'Session history', UPI_SUB['Session History'])
    rows = db.rows('SELECT * FROM sessions ORDER BY created_at DESC')
    if not rows:
        st.info('No sessions yet.'); st.stop()
    df = pd.DataFrame([{'Session': r['id'], 'Status': STATUS_ICON.get(r['status'], r['status']), 'Created': r['created_at'], 'By': r['created_by'],
                        'Bank file': r['bank_file'] or '', 'AllCloud file': r['ac_file'] or '',
                        'WhatsApp range': f"{r['wa_start']} → {r['wa_end']}" if r['wa_start'] else '',
                        'Matching by': r['match_by'] or '', 'Closed': r['match_end'] or '',
                        'Uploads': json.loads(r['summary'])['uploads'] if r['summary'] else '',
                        'Exceptions': json.loads(r['summary'])['exceptions'] if r['summary'] else ''} for r in rows])
    st.dataframe(df, hide_index=True, width='stretch')
    st.caption('Pick a session in the sidebar to open its results and download its files.')
    with st.expander('Activity log for the current session'):
        if sid:
            st.dataframe(pd.DataFrame(db.rows('SELECT at, username, action, detail FROM audit WHERE session_id=? ORDER BY at', (sid,))), hide_index=True, width='stretch')

elif page == 'Admin':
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
            rule = 'At least 10 characters, with a capital letter, a number and a symbol.'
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
                            try:
                                st.session_state.user_msg = members.invite(ne, nn, nr, user, st.session_state.get('name') or user)
                                st.rerun()
                            except members.InviteError as e:
                                st.error(str(e))
                if mail.enabled():
                    st.caption('Setting a starting password is only offered when email is off (Settings → Email notices).')
                else:
                    with st.expander('Set a starting password instead (no email)', expanded=True), st.form('adduser', clear_on_submit=True):
                        nn = st.text_input('Name', key='au_name')
                        ne = st.text_input('Email ID (used to sign in)', key='au_email')
                        p1 = st.text_input('Starting password', type='password')
                        p2 = st.text_input('Type the password again', type='password')
                        nr = st.selectbox('Role', assignable_roles(), key='au_role')
                        st.caption(rule + ' Share it with the person yourself; they must choose their own password at first sign-in.')
                        if st.form_submit_button('Add member'):
                            e = (ne or '').strip().lower()
                            prob = ('Enter the name.' if not (nn or '').strip()
                                    else 'Enter a valid email ID, e.g. name@mantracapital.in.' if not db.valid_email(e)
                                    else 'This email ID is already used by another member.' if db.email_taken(e)
                                    else 'The two passwords are not the same.' if p1 != p2
                                    else db.password_problem(p1))
                            if prob:
                                st.error(prob)
                            else:
                                db.add_user(e, p1, nr, full_name=nn.strip(), must_change=1, email=e)
                                db.audit(user, '', 'Member added', f'{nn.strip()} <{e}> ({nr})')
                                st.session_state.user_msg = f'{nn.strip()} added as {nr}. They sign in with {e} and the starting password, then set their own.'
                                st.rerun()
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
                            try:
                                st.session_state.user_msg = members.resend(u['username'], user, st.session_state.get('name') or user)
                                st.rerun()
                            except members.InviteError as e:
                                st.error(str(e))
                        if b.button('Cancel invite', width='stretch', help='Removes this member (e.g. a wrong email ID).'):
                            try:
                                st.session_state.user_msg = members.cancel(u['username'], user)
                                st.rerun()
                            except members.InviteError as e:
                                st.error(str(e))
                    with st.form('setrole'):
                        names = assignable_roles()
                        nr2 = st.selectbox('Role', names, index=names.index(u['role']) if u['role'] in names else 0)
                        if st.form_submit_button('Change role', width='stretch') and nr2 != u['role']:
                            try:
                                access.set_member_role(u['username'], nr2, user)
                                st.session_state.user_msg = f"{u.get('full_name') or login_of(u)} is now {nr2}."
                                st.rerun()
                            except access.RoleError as e:
                                st.error(str(e))
                    with st.form('resetpw', clear_on_submit=True):
                        st.markdown('Set a new starting password (also unlocks a locked account)')
                        r1 = st.text_input('New starting password', type='password')
                        r2 = st.text_input('Type it again', type='password')
                        st.caption(rule)
                        if st.form_submit_button('Reset password', width='stretch'):
                            prob = 'The two passwords are not the same.' if r1 != r2 else db.password_problem(r1)
                            if prob:
                                st.error(prob)
                            else:
                                db.reset_password(u['username'], r1); db.audit(user, '', 'Password reset', login_of(u)); db.notice('password_changed', u['username'], 'admin')
                                st.session_state.user_msg = f'New starting password set for {login_of(u)}. They must choose their own at the next sign-in.'
                                st.rerun()
                    with st.form('setmail'):
                        ce = st.text_input('Email ID', value=u.get('email') or '')
                        if st.form_submit_button('Save email ID', width='stretch'):
                            e = (ce or '').strip().lower()
                            if not db.valid_email(e):
                                st.error('Enter a valid email ID.')
                            elif db.email_taken(e, except_user=u['username']):
                                st.error('This email ID is already used by another member.')
                            else:
                                db.set_email(u['username'], e); db.audit(user, '', 'Email ID changed', f"{u['username']} -> {e}")
                                st.session_state.user_msg = f'{u.get("full_name") or u["username"]} now signs in with {e}.'
                                st.rerun()
                    if u['active'] and not access.can_disable(u['username']):
                        st.caption('This is the only active Admin, so it cannot be disabled.')
                    elif st.button('Disable member' if u['active'] else 'Enable member', width='stretch'):
                        db.set_active(u['username'], not u['active'])
                        db.notice('disabled', u['username'], user, not u['active'])
                        db.audit(user, '', 'User disabled' if u['active'] else 'User enabled', login_of(u)); st.rerun()
    if t2 is not None:
        with t2:
            with st.container(border=True):
                st.markdown('**NACH voucher ending**')
                cur = nach.voucher_bank()
                v = st.radio('Voucher ending', ['ICIC', 'ICICI'], index=0 if cur == 'ICIC' else 1, horizontal=True, label_visibility='collapsed')
                st.caption(f'Example: {nach.voucher("10-11-2026") if v == cur else "TPSL-10-11-2026-NACH5287-" + v}')
                if v != cur and st.button('Save', type='primary'):
                    db.set_setting('nach_voucher_bank', v, user); st.rerun()
                st.markdown('Ledger Name **ICICI Bank** · Payment Type **EMI** · Mode **Bank** · Channel **NACH** · Upload Status **ToDo**')
                st.markdown('**NACH approval (maker–checker)**')
                ap = nach.approval_on()
                new_ap = st.toggle('A Checker must approve each run before File 1 can be downloaded', value=ap)
                st.caption('On: Operations sends for approval and another person approves. Off: File 1 is released as soon as Operations creates the files.')
                if new_ap != ap:
                    db.set_setting('nach_approval', 'on' if new_ap else 'off', user); st.rerun()
                st.markdown(f'Sign-in: lock after **{db.MAX_FAILS}** wrong attempts · sign out after **{IDLE_MINUTES}** minutes idle')
                st.markdown('**UPI reconciliation (second automation)**')
                up = upi_on()
                new_up = st.toggle('Show UPI reconciliation in the menu and on Home', value=up)
                st.caption('Off: the UPI pages are hidden from everyone. Nothing is deleted; switch it on again at any time.')
                if new_up != up:
                    db.set_setting('show_upi', 'on' if new_up else 'off', user)
                    db.audit(user, '', 'UPI reconciliation shown' if new_up else 'UPI reconciliation hidden'); st.rerun()
                st.markdown('**Contacts and names**')
                with st.form('names'):
                    hc = st.text_input('Help contact shown in the menu (email or phone)', value=db.get_setting('help_contact', ''))
                    wg = (st.text_input('WhatsApp collection group name (UPI)', value=db.get_setting('wa_group', '')) if upi_on()
                          else db.get_setting('wa_group', ''))
                    if st.form_submit_button('Save'):
                        for k, v in (('help_contact', hc.strip()), ('wa_group', wg.strip())):
                            if v != db.get_setting(k, ''):
                                db.set_setting(k, v, user)
                        st.rerun()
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

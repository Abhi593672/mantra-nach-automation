"""Mantra Capital - Collection Portal (ICICI NACH upload + UPI reconciliation)
Run:  streamlit run app.py

This file starts the portal: settings, sign-in gate (screens/auth.py), the menu (screens/navigation.py), Home, and
which screen draws each page (NACH: screens/nach, Admin: screens/admin.py). Business rules live in engine/.
See CONVENTIONS.md before changing anything.
"""
import os
import time

import streamlit as st

# Settings come from a .env file next to this one (servers: copy .env.example to .env), the hosting's secrets
# (Streamlit Cloud "Secrets") or environment variables, never from the code. A value already set in the environment wins:
#   DATABASE_URL          postgresql://...   (none: a local SQLite file)
#   FIRST_ADMIN_EMAIL     the first Admin's email ID      } used once, on an empty database;
#   FIRST_ADMIN_PASSWORD  their starting password         } it must be changed at the first sign-in
#   BREVO_API_KEY, MAIL_FROM (optional MAIL_FROM_NAME)    email notices through Brevo (none: no emails)
#   SCREENSHOT_KEY        encrypts UPI payment screenshots; WA_SESSION_DIR: folder keeping the WhatsApp login
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'), override=False)
except ImportError:
    pass  # python-dotenv not installed: secrets / environment variables only
for _key in ('DATABASE_URL', 'FIRST_ADMIN_EMAIL', 'FIRST_ADMIN_PASSWORD', 'BREVO_API_KEY', 'MAIL_FROM', 'MAIL_FROM_NAME', 'NACH_VOUCHER_BANK',
             'SCREENSHOT_KEY', 'WA_SESSION_DIR'):
    try:
        if _key in st.secrets and not os.environ.get(_key):
            os.environ[_key] = str(st.secrets[_key])
    except Exception:
        pass  # no secrets file
# engine reads DATABASE_URL when imported, so it comes after the secrets above
import ui  # noqa: E402
from engine import access, db, nach, upi  # noqa: E402
from engine.nach import notify as nach_notify  # noqa: E402
from screens import admin, auth  # noqa: E402
from screens.navigation import ADMIN_PAGES, GROUPS, ICONS, OLD_PAGES, can_view, go, upi_on  # noqa: E402

st.set_page_config(page_title='Mantra Capital – Collection Portal', page_icon='💠', layout='wide')
ui.setup()
db.init()
nach.init()
upi.init()

auth.gate()
ui.show_toasts()     # the corner note of an action finished just before the reload
user, role = st.session_state.user, st.session_state.role
if not st.session_state.get('reminder_checked'):     # once per visit: the first visit of the day sends the approval reminder
    st.session_state.reminder_checked = True
    try:                                              # a reminder must never stop the page
        nach_notify.daily_reminder()
    except Exception:
        pass
    if upi_on():
        upi.daily_jobs()                              # UPI reminder, WhatsApp check, old screenshots deleted (never raises)


if not can_view(role, st.session_state.get('page', 'home')):
    st.session_state.page = 'home'
page = OLD_PAGES.get(st.session_state.get('page', 'home'), st.session_state.get('page', 'home'))
st.session_state.page = page
# remember activity and the open page for "stay signed in" (at most one database write a minute, or when the page changes)
if st.session_state.pop('user_active', False) and (page != st.session_state.get('key_page') or time.time() - st.session_state.get('key_touch', 0) > 60):
    db.touch_login(st.session_state.get('login_key'), page)
    st.session_state.update(key_page=page, key_touch=time.time())

def upi_todo(user, role):
    """UPI lines for 'Waiting for you' on the Dashboard (the same as on UPI home)."""
    from screens.upi.home import waiting_for
    return waiting_for(user, role)


# ------------------------------------------------------------------ live updates
@st.fragment(run_every=15)
def watch_nach_runs():
    """Every 15 s: if any NACH run changed status (sent, approved, sent back...), reload the page so
    the Checker sees new runs and Operations sees approvals without signing in again."""
    sig = (nach.status_signature(), upi.status_signature() if upi_on() else ())
    old = st.session_state.get('nach_sig')
    st.session_state.nach_sig = sig
    if old is not None and old != sig:
        st.session_state.auto_refresh = True
        st.rerun(scope='app')


# ------------------------------------------------------------------ sidebar
with st.sidebar:
    mini = st.session_state.get('nav_mini', False)          # folded: only the icons show
    if mini:
        st.markdown(ui.MINI_NAV_CSS, unsafe_allow_html=True)
    top_logo, top_btn = st.columns([4, 1], vertical_alignment='center')
    top_logo.markdown(f'<div class="mc-logo" style="margin:0 0 0 10px;padding:0">{ui.logo_html(30)}</div>', unsafe_allow_html=True)
    if top_btn.button('Show the full menu' if mini else 'Fold the menu to icons', key='nav_toggle',
                      icon=':material/menu:' if mini else ':material/left_panel_close:',
                      help='Show the full menu' if mini else 'Fold the menu to icons'):
        st.session_state.nav_mini = not mini; st.rerun()
    pending = len(nach.runs_with_status('PENDING')) if access.can(role, 'nach.run.approve') else 0
    upi_pending = len(upi.runs_with_status('PENDING')) if upi_on() and access.can(role, 'upi.run.approve') else 0
    for _title, items in GROUPS:
        vis = [(pid, lbl) for pid, lbl in items if can_view(role, pid)]
        if not vis:
            continue
        st.markdown('<div class="navgap"></div>', unsafe_allow_html=True)    # a thin line between groups, no heading
        for pid, lbl in vis:
            text = lbl + (f'  ({pending})' if pid == 'NACH · Approvals' and pending else '') + \
                (f'  ({upi_pending})' if pid == 'UPI · Approvals' and upi_pending else '')
            if st.button(text, key='nav_' + pid, type='primary' if page == pid else 'secondary', width='stretch',
                         icon=f":material/{ICONS.get(pid, 'circle')}:", help=text if mini else None):
                go(pid); st.rerun()
    st.markdown('<div class="navgap"></div>', unsafe_allow_html=True)
    me = st.session_state.get('name') or user
    initials = ''.join(w[0] for w in me.split()[:2]).upper() or '?'
    helpdesk = db.get_setting('help_contact', '')
    st.markdown(f'<div class="mc-user" title="{ui.esc(me)} · {ui.esc(role)}"><div class="av">{ui.esc(initials)}</div>'
                f'<div class="tx"><div class="nm">{ui.esc(me)}</div><div class="rl">{ui.esc(role)}</div>'
                + (f'<div class="rl">Help: {ui.esc(helpdesk)}</div>' if helpdesk else '') + '</div></div>', unsafe_allow_html=True)
    if st.button('Sign out', key='logout', width='stretch', icon=':material/logout:', help='Sign out' if mini else None):
        auth.confirm_sign_out()

if page == 'home' or page.startswith(('NACH', 'UPI')):
    watch_nach_runs()

# ------------------------------------------------------------------ home
if page == 'home':
    ui.header('Dashboard', f"Hello, {st.session_state.get('name') or user}", 'Your work for today.')
    todo = []
    if access.can(role, 'nach.run.approve'):
        for rid in nach.runs_with_status('PENDING'):
            todo.append((f'NACH result {rid} is waiting for your approval.', 'NACH · Approvals'))
    if access.can(role, 'nach.run.create'):
        for r in db.rows("SELECT id, status, maker, owner, by_user, comment FROM nach_runs WHERE status IN ('REVIEW','APPROVED','DONE') ORDER BY at DESC, id DESC"):
            if nach.owner(r) != user:
                continue      # each person sees only their own results here
            if r['status'] == 'REVIEW':
                todo.append((f"NACH result {r['id']} is a draft" + (f' (sent back: "{r["comment"]}")' if r.get('comment') else '') +
                             '. Review it and send it for approval, or delete it.', 'NACH · New Run'))
            else:
                todo.append((f"NACH result {r['id']} is approved. Download File 1, upload it into AllCloud, then mark it as uploaded.", 'NACH · Run'))
    if upi_on():
        todo += upi_todo(user, role)
    for i, (text, target) in enumerate(todo[:6]):
        c1, c2 = st.columns([5, 1], vertical_alignment='center')
        c1.markdown(f'<div class="mc-banner" style="background:#FFF4DB;color:#6B4500"><b>Waiting for you:</b> {ui.esc(text)}</div>', unsafe_allow_html=True)
        if c2.button('Open', key=f'todo{i}', type='primary', width='stretch'):
            rid = text.split()[2]
            if target.startswith('UPI'):
                st.session_state['upi_open' if target == 'UPI · Run' else 'upi_run'] = rid
            else:
                st.session_state['nach_open' if target == 'NACH · Run' else 'nach_run'] = rid
            go(target); st.rerun()
    c1, c2 = st.columns(2) if upi_on() else (st, None)
    with c1.container(border=True):
        st.markdown('#### ICICI NACH Collection Upload')
        st.caption('Upload the ICICI file → LAN found automatically → review → a Checker approves → File 1 into AllCloud.')
        tgt = 'NACH · Home'
        if st.button('Open NACH upload', type='primary', key='h1'):
            go(tgt); st.rerun()
    if c2 is None:
        st.stop()
    with c2.container(border=True):
        st.markdown('#### UPI Collection Reconciliation')
        st.caption('Bank statement → Due Reports + LMS → WhatsApp payments read automatically → LAN matched → '
                   'a Checker approves → AllCloud file.')
        tgt = 'UPI · Home'
        if st.button('Open UPI reconciliation', key='h2'):
            go(tgt); st.rerun()
    st.stop()

if page.startswith('NACH'):
    from screens import nach as nach_screens
    nach_screens.render(page, user, role, go)
    st.stop()

if page.startswith('UPI'):
    from screens import upi as upi_screens
    upi_screens.render(page, user, role, go)
    st.stop()

if page == 'Admin':            # the older single Admin page (saved sign-ins): its first page this role can open
    first = next((p for p in ADMIN_PAGES if can_view(role, p)), None)
    if first:
        go(first); st.rerun()
elif page in ADMIN_PAGES:
    admin.render(page, user, role)

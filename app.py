"""Mantra Capital - Collection Portal (ICICI NACH upload + UPI reconciliation)
Run:  streamlit run app.py

This file starts the portal: settings, sign-in gate (screens/auth.py), the menu (screens/navigation.py), Home, and
which screen draws each page (NACH: screens/nach, Admin: screens/admin.py). Business rules live in engine/.
See CONVENTIONS.md before changing anything.
"""
import json
import os
import tempfile
import time
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

# Settings come from a .env file next to this one (servers: copy .env.example to .env), the hosting's secrets
# (Streamlit Cloud "Secrets") or environment variables, never from the code. A value already set in the environment wins:
#   DATABASE_URL          postgresql://...   (none: a local SQLite file)
#   FIRST_ADMIN_EMAIL     the first Admin's email ID      } used once, on an empty database;
#   FIRST_ADMIN_PASSWORD  their starting password         } it must be changed at the first sign-in
#   BREVO_API_KEY, MAIL_FROM (optional MAIL_FROM_NAME)    email notices through Brevo (none: no emails)
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'), override=False)
except ImportError:
    pass  # python-dotenv not installed: secrets / environment variables only
for _key in ('DATABASE_URL', 'FIRST_ADMIN_EMAIL', 'FIRST_ADMIN_PASSWORD', 'BREVO_API_KEY', 'MAIL_FROM', 'MAIL_FROM_NAME', 'NACH_VOUCHER_BANK'):
    try:
        if _key in st.secrets and not os.environ.get(_key):
            os.environ[_key] = str(st.secrets[_key])
    except Exception:
        pass  # no secrets file
# engine reads DATABASE_URL when imported, so it comes after the secrets above
import ui  # noqa: E402
from engine import access, db, nach, service, whatsapp  # noqa: E402
from engine.nach import notify as nach_notify  # noqa: E402
from screens import admin, auth  # noqa: E402
from screens.navigation import ADMIN_PAGES, GROUPS, ICONS, LABEL, OLD_PAGES, can_view, go, upi_on  # noqa: E402

st.set_page_config(page_title='Mantra Capital – Collection Portal', page_icon='💠', layout='wide')
ui.setup()
db.init()
nach.init()
ROOT = os.path.dirname(os.path.abspath(__file__))
CAN = {   # UPI actions -> the permission that allows them (Admin ticks permissions per role)
    'upload_bank': 'upi.bank', 'upload_ac': 'upi.ac', 'whatsapp': 'upi.whatsapp', 'match': 'upi.match',
}
STATUS_ICON = {'OPEN': 'Open', 'LOCKED': 'Locked', 'MATCHING': 'Matching…', 'CLOSED': 'Closed', 'FAILED': 'Failed'}
UPI_SUB = {'Daily Session': 'Accounts uploads the bank statement; Operations uploads the AllCloud report.',
           'WhatsApp Download': 'Read the payment screenshots from the collection group for the chosen dates.',
           'Downloaded Payments': 'Each screenshot with its LAN, UTR, amount and status. Problems are highlighted.',
           'Start Matching': 'Check the inputs and lock the session. Matching, files and closing are automatic.',
           'Results': 'Every bank row with its result.', 'Reports': 'Matching File, AllCloud Upload File and Exception File.',
           'Session History': 'Closed sessions stay read-only with their files and activity log.'}

auth.gate()
ui.show_toasts()     # the corner note of an action finished just before the reload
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
    for _title, items in GROUPS:
        vis = [(pid, lbl) for pid, lbl in items if can_view(role, pid)]
        if not vis:
            continue
        st.markdown('<div class="navgap"></div>', unsafe_allow_html=True)    # a thin line between groups, no heading
        for pid, lbl in vis:
            text = lbl + (f'  ({pending})' if pid == 'NACH · Approvals' and pending else '')
            if st.button(text, key='nav_' + pid, type='primary' if page == pid else 'secondary', width='stretch',
                         icon=f":material/{ICONS.get(pid, 'circle')}:", help=text if mini else None):
                go(pid); st.rerun()
    if page in ('WhatsApp Download', 'Downloaded Payments', 'Start Matching', 'Results', 'Reports', 'Daily Session'):
        sessions = db.rows('SELECT id,status FROM sessions ORDER BY created_at DESC LIMIT 50')
        ids = [s['id'] for s in sessions]
        if ids:
            cur = st.session_state.get('sid') if st.session_state.get('sid') in ids else ids[0]
            st.markdown('<div class="navgap"></div>', unsafe_allow_html=True)
            st.session_state.sid = st.selectbox('UPI session', ids, index=ids.index(cur), label_visibility='collapsed',
                                                format_func=lambda i: f"{i} · {STATUS_ICON.get(next(s['status'] for s in sessions if s['id'] == i), '')}")
    st.markdown('<div class="navgap"></div>', unsafe_allow_html=True)
    me = st.session_state.get('name') or user
    initials = ''.join(w[0] for w in me.split()[:2]).upper() or '?'
    helpdesk = db.get_setting('help_contact', '')
    st.markdown(f'<div class="mc-user" title="{ui.esc(me)} · {ui.esc(role)}"><div class="av">{ui.esc(initials)}</div>'
                f'<div class="tx"><div class="nm">{ui.esc(me)}</div><div class="rl">{ui.esc(role)}</div>'
                + (f'<div class="rl">Help: {ui.esc(helpdesk)}</div>' if helpdesk else '') + '</div></div>', unsafe_allow_html=True)
    if st.button('Sign out', key='logout', width='stretch', icon=':material/logout:', help='Sign out' if mini else None):
        auth.confirm_sign_out()

if page == 'home' or page.startswith('NACH'):   # UPI screens are never refreshed by NACH changes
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
    for i, (text, target) in enumerate(todo[:6]):
        c1, c2 = st.columns([5, 1], vertical_alignment='center')
        c1.markdown(f'<div class="mc-banner" style="background:#FFF4DB;color:#6B4500"><b>Waiting for you:</b> {ui.esc(text)}</div>', unsafe_allow_html=True)
        if c2.button('Open', key=f'todo{i}', type='primary', width='stretch'):
            rid = text.split()[2]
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

elif page == 'Admin':            # the older single Admin page (saved sign-ins): its first page this role can open
    first = next((p for p in ADMIN_PAGES if can_view(role, p)), None)
    if first:
        go(first); st.rerun()
elif page in ADMIN_PAGES:
    admin.render(page, user, role)

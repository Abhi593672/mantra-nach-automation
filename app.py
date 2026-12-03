"""Mantra Capital - Collection Reconciliation System (UPI)
Run:  streamlit run app.py
"""
import json, os, tempfile
from datetime import date, timedelta
import pandas as pd
import streamlit as st
# Database setting: Streamlit Cloud "Secrets" (DATABASE_URL = "postgresql://...") or an environment variable.
try:
    if 'DATABASE_URL' in st.secrets and not os.environ.get('DATABASE_URL'):
        os.environ['DATABASE_URL'] = st.secrets['DATABASE_URL']
    if 'NACH_VOUCHER_BANK' in st.secrets:
        os.environ['NACH_VOUCHER_BANK'] = st.secrets['NACH_VOUCHER_BANK']
except Exception:
    pass  # no secrets file: local SQLite
from engine import db, service, whatsapp, nach

st.set_page_config(page_title='Collection Reconciliation | Mantra Capital', page_icon='💠', layout='wide')
db.init()
nach.init()
ROOT = os.path.dirname(os.path.abspath(__file__))
LOGO = os.path.join(ROOT, 'engine', 'logo.png')
CAN = {
    'upload_bank': ('Accounts', 'Admin'),
    'upload_ac': ('Operations', 'Admin'),
    'whatsapp': ('Operations', 'Admin'),
    'match': ('Operations', 'Admin'),
    'admin': ('Admin',),
}
STATUS_ICON = {'OPEN': '🟢 OPEN', 'LOCKED': '🔒 LOCKED', 'MATCHING': '⏳ MATCHING', 'CLOSED': '✅ CLOSED', 'FAILED': '⛔ FAILED'}
st.markdown("""<style>
.block-container{padding-top:1.5rem}
div[data-testid="stMetricValue"]{color:#005E64}
.small{color:#5d7375;font-size:0.9rem}
.pill{display:inline-block;padding:2px 10px;border-radius:12px;background:#DCEEEC;color:#005E64;font-weight:600;font-size:0.85rem}
</style>""", unsafe_allow_html=True)


# ------------------------------------------------------------------ login
def login():
    c1, c2, c3 = st.columns([1, 1.2, 1])
    with c2:
        st.image(LOGO, width=260) if os.path.exists(LOGO) else st.markdown('## Mantra Capital')
        st.subheader('Collection Reconciliation System')
        st.caption('UPI payments · daily session-based matching')
        with st.form('login'):
            u = st.text_input('Username')
            p = st.text_input('Password', type='password')
            if st.form_submit_button('Log in', type='primary', width='stretch'):
                role = db.check_login(u.strip(), p)
                if role:
                    st.session_state.user, st.session_state.role = u.strip(), role
                    db.audit(u, '', 'Login')
                    st.rerun()
                st.error('Wrong username or password.')


if 'user' not in st.session_state:
    login()
    st.stop()

user, role = st.session_state.user, st.session_state.role
allowed = lambda k: role in CAN[k]

# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.image(LOGO, width=200) if os.path.exists(LOGO) else st.markdown('### Mantra Capital')
    st.markdown(f'**{user}** <span class="pill">{role}</span>', unsafe_allow_html=True)
    module = st.radio('System', ['NACH Collection Upload', 'UPI Reconciliation'], key='module')
    st.divider()
    if module == 'NACH Collection Upload':
        pages = ['NACH · Master Upload', 'NACH · ICICI File Upload', 'NACH · Processing History']
    else:
        pages = ['Daily Session', 'WhatsApp Download', 'Downloaded Payments', 'Start Matching', 'Results', 'Reports', 'Session History']
    if allowed('admin'):
        pages.append('Admin')
    page = st.radio('Go to', pages, label_visibility='collapsed')
    st.divider()
    sessions = db.rows('SELECT id,status FROM sessions ORDER BY created_at DESC LIMIT 50')
    ids = [s['id'] for s in sessions]
    if ids and module == 'UPI Reconciliation':
        cur = st.session_state.get('sid') if st.session_state.get('sid') in ids else ids[0]
        st.session_state.sid = st.selectbox('Current session', ids, index=ids.index(cur),
                                            format_func=lambda i: f"{i}  ·  {next(s['status'] for s in sessions if s['id'] == i)}")
    if st.button('Log out', width='stretch'):
        st.session_state.clear(); st.rerun()

sid = st.session_state.get('sid')
if page.startswith('NACH'):
    import nach_pages
    nach_pages.render(page, user, role, LOGO)
    st.stop()
S = service.get(sid) if sid else None


def need_session():
    if not S:
        st.info('No session yet. Create one on the **Daily Session** page.')
        st.stop()


def header(title, sub=''):
    st.title(title)
    if S:
        st.markdown(f"Session **{S['id']}** · {STATUS_ICON.get(S['status'], S['status'])}" + (f" · <span class='small'>{sub}</span>" if sub else ''), unsafe_allow_html=True)


def save_upload(f):
    p = os.path.join(tempfile.mkdtemp(), f.name)
    with open(p, 'wb') as o:
        o.write(f.getbuffer())
    return p


# ------------------------------------------------------------------ pages
if page == 'Daily Session':
    st.title('Daily Session')
    if st.button('➕ Create new session', type='primary'):
        st.session_state.sid = service.new_session(user)
        st.rerun()
    need_session()
    header('', '')
    st.markdown(f"Created {S['created_at']} by {S['created_by']}")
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
                                     ('missing_lan', 'Missing / unclear LAN')]):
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
            source = whatsapp.ExportZipSource(save_upload(zf)) if zf else whatsapp.WhatsAppWebRPASource('Mantra Collections', 'profile')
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
    st.title('Session History')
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
    st.title('Admin')
    t1, t2, t3, t4 = st.tabs(['Users', 'Failed runs / restart', 'Technical log', 'Configuration'])
    with t1:
        st.dataframe(pd.DataFrame(db.rows('SELECT username, role, active, created_at FROM users')), hide_index=True)
        with st.form('adduser'):
            c1, c2, c3 = st.columns(3)
            u = c1.text_input('Username'); p = c2.text_input('Password', type='password'); r = c3.selectbox('Role', ['Accounts', 'Operations', 'Admin'])
            if st.form_submit_button('Add / reset user') and u and p:
                with db.conn() as c:
                    db.add_user(u.strip(), p, r, c)
                db.audit(user, '', 'User added/reset', f'{u} ({r})'); st.success('Saved'); st.rerun()
        d = st.selectbox('Deactivate user', [''] + [x['username'] for x in db.rows('SELECT username FROM users WHERE active=1 AND username<>?', (user,))])
        if d and st.button('Deactivate'):
            db.execute('UPDATE users SET active=0 WHERE username=?', (d,)); db.audit(user, '', 'User deactivated', d); st.rerun()
    with t2:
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
    with t3:
        st.dataframe(pd.DataFrame(db.rows('SELECT * FROM audit ORDER BY at DESC LIMIT 500')), hide_index=True, width='stretch')
    with t4:
        st.caption('config.json — LAN format, date rule, column names and upload template. Edit the file on the server to change them.')
        st.code(open(os.path.join(ROOT, 'config.json')).read(), language='json')

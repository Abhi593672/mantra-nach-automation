"""ICICI NACH Collection Upload screens, four of them:
NACH home (what is waiting, every run by date with its timeline and files), New run (upload, review, send),
Approvals (Checker) and LAN master."""
import os
import tempfile
import time

import pandas as pd
import streamlit as st

import ui
from engine import db, nach
from engine.nach import archive

MAKERS = ('Operations', 'Admin')
CHECKERS = ('Checker', 'Admin')
FLOW = ['Uploaded', 'Checked', 'Reviewed', 'Approved', 'Files ready', 'In AllCloud']
REACHED = {'REVIEW': 2, 'PENDING': 3, 'APPROVED': 5, 'DONE': 5, 'UPLOADED': 6}
STATUS_KIND = {'REVIEW': 'info', 'PENDING': 'warn', 'APPROVED': 'good', 'DONE': 'good', 'UPLOADED': 'good', 'DISCARDED': 'none'}
HOME, NEW, APPROVALS, MASTER = 'NACH · Home', 'NACH · New Run', 'NACH · Approvals', 'NACH · Master Upload'
# screens of the earlier 7-screen layout, opened from a saved sign-in or an old link
ALIAS = {'NACH · Dashboard': HOME, 'NACH · Output Files': HOME, 'NACH · Processing History': HOME,
         'NACH · ICICI File Upload': NEW, 'NACH · Review': NEW}
SUB = {
    HOME: 'What is waiting for you, and every run by date: who made it, who approved it and when, with all its files.',
    NEW: 'Upload the ICICI file, check the duplicates and the rows that will not go to AllCloud, then send it for approval.',
    APPROVALS: 'A second person checks the run before File 1 can be downloaded.',
    MASTER: "Turns ICICI's Reference ID (Unique_Registration_Number) into Mantra's LAN. Upload a master sheet (LAN ID + Reference ID), or the month's EMI DUE file.",
}
TITLE = {HOME: 'NACH home', NEW: 'New run', APPROVALS: 'Approvals', MASTER: 'LAN master'}


def _t(at):
    """'2026-12-18 10:02:33' -> '18-12-2026 10:02'."""
    if not at:
        return ''
    s = str(at)
    return f'{s[8:10]}-{s[5:7]}-{s[0:4]} {s[11:16]}'.strip() if len(s) >= 16 and s[4] == '-' else s


def _who(username):
    """A person's name for the screen (the username if no name is set)."""
    if not username:
        return ''
    c = st.session_state.get('_names')
    if not c or time.time() - c[0] > 60:
        c = (time.time(), {u['username']: (u.get('full_name') or u['username']) for u in db.rows('SELECT username, full_name FROM users')})
        st.session_state._names = c
    return c[1].get(username, username)


def _save(f):
    p = os.path.join(tempfile.mkdtemp(), f.name)
    with open(p, 'wb') as o:
        o.write(f.getbuffer())
    return p


def _inr(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return '—'
    s = f'{v:,.2f}'
    whole, dec = s.split('.')
    whole = whole.replace(',', '')
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        head = ','.join([head[max(i - 2, 0):i] for i in range(len(head), 0, -2)][::-1])
        whole = head + ',' + tail
    return '₹' + whole + ('' if dec == '00' else '.' + dec)


def _summary_cards(sm):
    ui.cards([('Total ICICI rows', sm.get('Total bank rows', 0)), ('Paid (Reason Code 00)', sm.get('Paid rows (code 00)', 0)),
              ('Ready for AllCloud', sm.get('Rows ready for AllCloud', 0), '', 'hi'), ('Amount ready', _inr(sm.get('Amount ready for AllCloud (₹)', 0)), '', 'hi')])
    ui.cards([('Failed (not paid)', sm.get('Failed rows (not paid)', 0)),
              ('Paid, LAN not found', sm.get('Paid, LAN not found', 0), _inr(sm.get('Amount held, LAN missing (₹)', 0)) + ' held', 'warn' if sm.get('Paid, LAN not found') else ''),
              ('Check manually', sm.get('Check manually', 0), '', 'bad' if sm.get('Check manually') else ''),
              ('Paid with bad amount/date', sm.get('Paid with bad amount/date', 0), '', 'bad' if sm.get('Paid with bad amount/date') else '')])


def flash(text, kind='good'):
    """Message that survives the page reload after an action (st.success would vanish with st.rerun)."""
    st.session_state.nach_flash = (text, kind)


def _show_flash():
    msg = st.session_state.pop('nach_flash', None)
    if msg:
        ui.banner(msg[0], msg[1])
        st.toast(msg[0].replace('<b>', '').replace('</b>', ''), icon='✅' if msg[1] == 'good' else 'ℹ️')


def _run_line(run):
    reached = REACHED.get(run['status'], 1)
    ui.progress_line(f"Run {run['id']} · {run.get('product') or '—'} · {nach.STATUS_TEXT.get(run['status'], run['status'])}", FLOW, reached)


def _dl(path, label, key, primary=False, on_click=None):
    db.fetch_file(path)
    if not path or not os.path.exists(path):
        st.warning(f'{os.path.basename(path or "")} is no longer available.'); return
    with open(path, 'rb') as fh:
        st.download_button(label, fh.read(), os.path.basename(path), key=key, width='stretch', type='primary' if primary else 'secondary', on_click=on_click)


def _pick_run(statuses, label='Run'):
    ids = nach.runs_with_status(*statuses)
    if not ids:
        return None
    cur = st.session_state.get('nach_run')
    idx = ids.index(cur) if cur in ids else 0
    q = ','.join('?' * len(ids))
    info = {r['id']: r for r in db.rows(f'SELECT id, product, status FROM nach_runs WHERE id IN ({q})', ids)}
    rid = st.selectbox(label, ids, index=idx, format_func=lambda i: f"{i} · {info[i].get('product') or ''} · {nach.STATUS_TEXT.get(info[i]['status'])}")
    st.session_state.nach_run = rid
    return nach.get_run(rid)


def render(page, user, role, go):
    page = ALIAS.get(page, page)
    ui.header('ICICI NACH upload', TITLE[page], SUB[page])
    _show_flash()
    maker = role in MAKERS
    if page == HOME:
        _home(user, role, go)
    elif page == NEW:
        _new_run(user, role, go)
    elif page == APPROVALS:
        _approvals(user, role)
    elif page == MASTER:
        _master(user, maker)


# ------------------------------------------------------------ home
def _todo(user, role, go):
    """The 'waiting for you' list at the top of NACH home."""
    items = []
    if role in CHECKERS:
        for rid in nach.runs_with_status('PENDING'):
            items.append((f'Run <b>{rid}</b> is waiting for your approval.', 'Approve', ('go', APPROVALS, rid)))
    if role in MAKERS:
        mine = archive.find_runs(statuses=['REVIEW', 'APPROVED', 'DONE'])
        for r in mine:
            if nach.owner(r) != user:
                continue
            if r['status'] == 'REVIEW':
                items.append((f"Run <b>{r['id']}</b> is a draft" + (' (sent back by the Checker)' if r.get('comment') else '') +
                              '. Review it and send it for approval, or discard it.', 'Open', ('go', NEW, r['id'])))
            else:
                items.append((f"Run <b>{r['id']}</b> is approved. Download File 1, upload it into AllCloud, then mark it as uploaded.",
                              'Open', ('pick', HOME, r['id'])))
    if not items:
        ui.banner('Nothing is waiting for you.', 'good')
    for i, (text, btn, (kind, target, rid)) in enumerate(items[:8]):
        c1, c2 = st.columns([5, 1])
        c1.markdown(f'<div class="mc-banner" style="background:#FFF4DB;color:#6B4500;margin:0">{text}</div>', unsafe_allow_html=True)
        if c2.button(btn, key=f'nt{i}', type='primary', width='stretch'):
            if kind == 'pick':
                st.session_state.nh_pick_want = rid
            else:
                st.session_state.nach_run = rid
            go(target); st.rerun()


def _home(user, role, go):
    _todo(user, role, go)
    tab_runs, tab_log = st.tabs(['Runs by date', 'Activity log'])
    with tab_runs:
        _runs(user, role)
    with tab_log:
        st.caption('Every NACH action, newest first: master uploads, ICICI uploads, sent for approval, approved, sent back, '
                   'handed over, discarded, every file download and marked as uploaded.')
        q = st.text_input('Search (run, user, action or detail)', key='nach_log_q')
        logs = db.rows("SELECT at, username, session_id, action, detail FROM audit "
                       "WHERE session_id LIKE 'NR-%' OR session_id LIKE 'MB-%' OR action LIKE 'NACH%' ORDER BY at DESC LIMIT 2000")
        if q:
            ql = q.lower(); logs = [x for x in logs if ql in ' '.join(str(v) for v in x.values()).lower()]
        if logs:
            st.dataframe(pd.DataFrame([{'Time': _t(x['at']), 'Who': _who(x['username']), 'Run / batch': x['session_id'], 'Action': x['action'],
                                        'Detail': x['detail']} for x in logs[:500]]), hide_index=True, width='stretch')
        else:
            st.info('No NACH activity recorded yet.')


# ------------------------------------------------------------ new run
def _new_run(user, role, go):
    if role not in MAKERS:
        st.info('Only Operations or Admin can make a run.'); return
    if not nach.master_rows():
        ui.banner('The LAN master is empty. Add it first on <b>LAN master</b>, otherwise every paid row will be "LAN Not Found".', 'warn')
    drafts = [r for r in archive.find_runs(statuses=['REVIEW']) if role == 'Admin' or nach.owner(r) == user]
    with st.container(border=True):
        f = st.file_uploader('Upload a new ICICI NACH file (Excel or CSV · paid and failed rows together · SBL and SGL as separate files)', type=['xlsx', 'csv'])
        if f and st.session_state.get('nach_up_name') != (f.name, f.size):
            st.session_state.nach_up_name = (f.name, f.size)
            with st.spinner('Checking the file…'):
                try:
                    st.session_state.nach_run = nach.analyse(_save(f), f.name, user)
                except Exception as e:
                    st.error(f'{e}  Upload the file exactly as ICICI sent it.')
                    f = None
            if f:
                st.rerun()      # show the new draft in the list below
        if drafts:
            ids = [r['id'] for r in drafts]
            cur = st.session_state.get('nach_run')
            st.session_state.nach_run = st.selectbox(
                'Or continue a draft', ids, index=ids.index(cur) if cur in ids else 0,
                format_func=lambda i: next(f"{i} · {r.get('product') or ''} · {r['bank_file']} · uploaded {_t(r['at'])}"
                                           + (' · sent back' if r.get('comment') else '') for r in drafts if r['id'] == i))
    rid = st.session_state.get('nach_run')
    run = nach.get_run(rid) if rid and rid in [r['id'] for r in drafts] else None
    if not run:
        if not drafts:
            st.caption('Upload a file to start. Drafts you have not sent yet appear here.')
        return
    _run_line(run)
    ui.banner(f"<b>{ui.esc(run['bank_file'])}</b> · {len(run['rows'])} rows · all 9 columns found" +
              (f" · product <b>{run['product']}</b>" if run.get('product') else '') + f" · uploaded by {ui.esc(_who(run['by_user']))} on {_t(run['at'])}", 'good')
    if run.get('comment'):
        ui.banner(f"Sent back by the Checker: “{ui.esc(run['comment'])}”", 'bad')
    _review(run, user, go)
    with st.expander('Discard this draft (wrong file, or uploaded twice)'):
        why = st.text_input('Why is it discarded?', key='disc_' + run['id'])
        if st.button('Discard draft', key='discb_' + run['id']):
            try:
                nach.discard(run['id'], user, role == 'Admin', why)
                st.session_state.pop('nach_run', None)
                flash(f"Draft <b>{run['id']}</b> discarded. It stays in the history as Discarded.", 'warn'); st.rerun()
            except Exception as e:
                st.error(str(e))


def _review(run, user, go):
    rows = run['rows']
    locked = run['status'] != 'REVIEW'
    dups = [r for r in rows if r['dup_group'] and r['ok_for_file1']]
    decisions = {}
    if dups:
        with st.container(border=True):
            st.markdown(f'**Duplicate transactions · Include or Exclude ({len(dups)})**')
            st.caption('Suggested: the first copy is included; a repeat, or a transaction already in an earlier approved File 1, is excluded.')
            df = pd.DataFrame([{'Bank row': r['n'], 'Transaction ID': r['txn'], 'LAN ID': r['lan'], 'Amount': r['amount'], 'Date': r['date'],
                                'Why flagged': r['dup_reason'], 'Decision': r.get('decision', 'Exclude')} for r in dups])
            ed = st.data_editor(df, hide_index=True, width='stretch', disabled=locked or [c for c in df.columns if c != 'Decision'],
                                column_config={'Decision': st.column_config.SelectboxColumn(options=['Include', 'Exclude'], required=True)}, key='dup_' + run['id'])
            decisions = {str(r['Bank row']): r['Decision'] for _, r in ed.iterrows()}
            for r in rows:
                if str(r['n']) in decisions:
                    r['decision'] = decisions[str(r['n'])]
    _summary_cards(nach.summary(rows))
    ng = nach.not_going(rows)
    with st.container(border=True):
        c1, c2 = st.columns([3, 1])
        c1.markdown(f'**Rows that will not go to AllCloud ({len(ng)})**')
        with c2:
            _dl(nach.export_not_found(run['id'], os.path.join(tempfile.mkdtemp(), f"Unmatched_UMRN_{run['id']}.xlsx")), 'Download unmatched list', 'dlnf')
        c1, c2 = st.columns([2, 3])
        q = c1.text_input('Search (LAN, Reference ID or name)', key='ngq').strip().lower()
        grp = c2.radio('Show', ['all', 'nf', 'check', 'dup', 'fail', 'bad'], horizontal=True,
                       format_func=lambda g: {'all': 'All', 'nf': 'LAN not found', 'check': 'Check manually', 'dup': 'Duplicates', 'fail': 'Failed (not paid)', 'bad': 'Bad amount/date'}[g])
        view = [x for x in ng if (grp == 'all' or x['group'] == grp) and (not q or q in f"{x['ref']} {x['name']} {x['lan']}".lower())]
        if view:
            st.dataframe(pd.DataFrame([{'Reference ID': x['ref'], 'Transaction ID': x['txn'], 'Customer': x['name'], 'Amount': x['amount'],
                                        'Reason Code': x['code'], 'Status': x['status'], 'LAN ID': x['lan'], 'Reason': x['reason']} for x in view]),
                         hide_index=True, width='stretch', height=min(38 * (len(view) + 1) + 4, 420))
        else:
            st.caption('No rows match.')
    with st.container(border=True):
        if locked:
            st.markdown(f"Status: **{nach.STATUS_TEXT.get(run['status'])}**. Decisions are locked.")
        else:
            ok = st.checkbox('I have reviewed the duplicates and the summary.', key='rv_' + run['id'])
            appr = nach.approval_on()
            if st.button('Send for approval' if appr else 'Create the three files', type='primary', disabled=not ok):
                try:
                    nach.generate(run['id'], decisions, user)
                    st.session_state.pop('nach_run', None)
                    if appr:
                        flash(f"Run <b>{run['id']}</b> has been sent to the Checker for approval. You will find File 1 here, under the run, "
                              'as soon as it is approved.')
                    else:
                        flash(f"The three files for run <b>{run['id']}</b> are ready (approval is switched off).")
                    st.session_state.nh_pick_want = run['id']
                    go('NACH · Home'); st.rerun()
                except Exception as e:
                    st.error(str(e))


def _approvals(user, role):
    if role not in CHECKERS:
        st.info('Only a Checker or Admin can approve runs.'); return
    if not nach.approval_on():
        ui.banner('Approval is switched off by Admin: File 1 is released as soon as Operations creates the files.', 'none')
    run = _pick_run(['PENDING'], 'Run waiting for approval')
    if not run:
        with st.container(border=True):
            st.markdown('Nothing waiting for approval.')
        return
    _run_line(run)
    st.markdown(f"**{run['id']}** · {run.get('product') or ''} · {ui.esc(run['bank_file'])} · sent by **{ui.esc(_who(run.get('maker') or run['by_user']))}** on {_t(run['done_at'])}")
    _summary_cards(run['summary'] or nach.summary(run['rows']))
    if run['decisions']:
        st.markdown('**Duplicate decisions**')
        st.dataframe(pd.DataFrame([{'Bank row': k, 'Transaction ID': v['txn'], 'Decision': v['decision'], 'Why flagged': v['reason']} for k, v in run['decisions'].items()]),
                     hide_index=True, width='stretch')
    c1, c2 = st.columns(2)
    with c1:
        _dl((run['files'] or [None, None])[1], 'Open File 2 (ICICI with LAN) to check', 'ap2')
    with c2:
        _dl((run['files'] or [None, None, None])[2], 'Open File 3 (Unmatched UMRN Report)', 'ap3')
    cm = st.text_input('Comment (needed when sending back)')
    a, b = st.columns(2)
    if a.button('Approve', type='primary', width='stretch'):
        try:
            nach.approve(run['id'], user)
            flash(f"Run <b>{run['id']}</b> approved. {ui.esc(_who(nach.owner(run)))} can now download File 1 and upload it into AllCloud."); st.rerun()
        except Exception as e:
            st.error(str(e))
    if b.button('Send back to Operations', width='stretch'):
        try:
            nach.send_back(run['id'], user, cm)
            flash(f"Run <b>{run['id']}</b> sent back to Operations with your comment.", 'warn'); st.rerun()
        except Exception as e:
            st.error(str(e))
    st.caption('The person who sent a run cannot approve it.')


def _master(user, maker):
    lan_cur, _, _ = nach.current_map()
    cf = nach.conflicts()
    rows = nach.master_rows()
    ui.cards([('LANs in master', f'{len(lan_cur):,}'), ('Rows stored', f'{len(rows):,}'),
              ('LANs with a newer Reference ID', nach.lans_with_new_number(rows)),
              ('Conflicts to check', len(cf), '', 'warn' if cf else '')])
    with st.container(border=True):
        st.markdown('**Add rows to the master**')
        if not maker:
            st.info('Only Operations or Admin can change the master.')
        else:
            mode = st.radio('What are you uploading?', ['sheet', 'emi'], horizontal=True,
                            format_func=lambda m: 'Master sheet (LAN ID + Reference ID)' if m == 'sheet' else 'EMI DUE file')
            st.caption('A two-column Excel: LAN ID and Reference ID (headings "UMRN Number" or "Unique regi number" also work). Upload only the new rows each time; '
                       'for a LAN with a new Reference ID just add a new row, the latest row is used.'
                       if mode == 'sheet' else "The monthly \"EMI DUE FOR THE MONTH OF …\" Excel as it is: sheet MAIN, LAN from column B, Reference ID from column R.")
            f = st.file_uploader('Master file', type=['xlsx', 'xlsm', 'xlsb', 'csv'] if mode == 'sheet' else ['xlsx', 'xlsm', 'xlsb'], key='mf_' + mode)
            if f and st.button('Add to master', type='primary'):
                st.session_state.mfile = (_save(f), f.name, mode)
                st.session_state.pop('mcols', None); st.session_state.pop('mresult', None)
            if st.session_state.get('mfile'):
                path, name, m = st.session_state.mfile
                try:
                    res = nach.master_add(path, name, user, m, st.session_state.get('mcols'))
                    st.session_state.mresult = res; st.session_state.pop('mfile'); st.session_state.pop('mcols', None)
                    st.rerun()   # refresh the totals at the top of the page
                except nach.NeedColumns as e:
                    st.warning(str(e))
                    sheet = st.selectbox('Sheet', list(e.sheets))
                    opts = e.sheets[sheet]
                    c1, c2 = st.columns(2)
                    li = c1.selectbox('Column with the LAN', opts, format_func=lambda o: o[1])
                    ri = c2.selectbox('Column with the Reference ID', opts, format_func=lambda o: o[1], index=min(1, len(opts) - 1))
                    if st.button('Use these columns', type='primary'):
                        st.session_state.mcols = (sheet, li[0], ri[0]); st.rerun()
                except Exception as e:
                    st.error(str(e)); st.session_state.pop('mfile', None)
            res = st.session_state.get('mresult')
            if res:
                ui.banner(f"<b>{ui.esc(res['detected'])}</b><br>{res['read']:,} rows read · {res['added']:,} stored · {res['repeated']:,} repeated (kept) · "
                          f"{len(res['conflicts'])} conflicts · {res['skipped']:,} skipped (batch {res['batch']})",
                          'good' if not (res['conflicts'] or res['skipped']) else 'warn')
                if res['skipped']:
                    st.markdown(f"**{res['skipped']} row(s) skipped**: a LAN or a Reference ID is missing. Fill them in and upload those rows again.")
                    st.dataframe(pd.DataFrame([{'Excel row': n, 'LAN ID': lan or '(blank)', 'Reference ID': u or '(blank)', 'Why skipped': why}
                                               for n, lan, u, why in res['problems']]), hide_index=True, width='stretch')
                if res['conflicts']:
                    st.dataframe(pd.DataFrame([{'Reference ID': r, 'LAN already in master': a, 'LAN in this file': b, 'What happens': 'Not used until fixed'}
                                               for r, a, b in res['conflicts']]), hide_index=True, width='stretch')
    c1, c2 = st.columns(2)
    with c1.container(border=True):
        st.markdown('**Find a LAN or Reference ID**')
        q = st.text_input('LAN ID or Reference ID', key='lk')
        if q:
            hit = nach.lookup(q)
            if not hit:
                st.warning('Not in the master. Add it with the next EMI DUE file or a master sheet.')
            else:
                last = {}
                for r in rows: last[r['lan']] = r['seq']
                st.dataframe(pd.DataFrame([{'LAN ID': r['lan'], 'Reference ID': r['umrn'], 'Used for matching?': 'Yes (latest row)' if last[r['lan']] == r['seq'] else 'No (older row)',
                                            'Batch': r['batch'], 'By': r['by_user'], 'At': r['at']} for r in hit]), hide_index=True, width='stretch')
        if rows:
            _dl(nach.master_export(os.path.join(tempfile.mkdtemp(), 'LAN_Master.xlsx')), 'Download full master (.xlsx)', 'dlm')
        _dl(nach.master_template(os.path.join(tempfile.mkdtemp(), 'LAN_Master_Template.xlsx')), 'Empty master sheet template', 'dlt')
    with c2.container(border=True):
        st.markdown('**Rules**')
        st.markdown('- Rows are only added, **never deleted**; a repeated row is **kept**.\n- If a LAN appears again with a new Reference ID, its **latest row** is used.\n'
                    '- One Reference ID with two different LANs is a **conflict**, never guessed.\n- Every batch records its source, who uploaded it and when.')
    if cf:
        with st.container(border=True):
            st.markdown(f'**Conflicts to check ({len(cf)})**: these Reference IDs are on more than one LAN and are not used until fixed (upload the correct pair in a master sheet).')
            st.dataframe(pd.DataFrame([{'Reference ID': u, 'LANs': ', '.join(lans)} for u, lans in cf]), hide_index=True, width='stretch')
    b = nach.batches()
    if b:
        with st.container(border=True):
            st.markdown('**Upload batches**')
            st.dataframe(pd.DataFrame([{'Batch': x['id'], 'Source': x.get('source') or 'Master sheet', 'File': x['file'], 'By': x['by_user'], 'At': x['at'],
                                        'Rows read': x.get('rows_read') or x['added'], 'Stored': x['added'], 'Repeated (kept)': x.get('known') or 0,
                                        'Conflicts': x.get('conflicts') or 0, 'Skipped': x.get('skipped') or 0} for x in b]), hide_index=True, width='stretch')


PERIODS = ['Today', 'Yesterday', 'This week', 'This month', 'Last month', 'Choose dates', 'All time']
STATUS_FILTER = {'All': ['REVIEW', 'PENDING', 'APPROVED', 'DONE', 'UPLOADED'], 'Draft': ['REVIEW'], 'Waiting for approval': ['PENDING'],
                 'Approved, not in AllCloud yet': ['APPROVED', 'DONE'], 'Uploaded to AllCloud': ['UPLOADED'], 'Discarded': ['DISCARDED']}


def _period(choice):
    """(from, to) dates for a quick period; None means no limit."""
    from datetime import date, timedelta
    today = date.today()
    if choice == 'Today':
        return today, today
    if choice == 'Yesterday':
        return today - timedelta(days=1), today - timedelta(days=1)
    if choice == 'This week':
        return today - timedelta(days=today.weekday()), today
    if choice == 'This month':
        return today.replace(day=1), today
    if choice == 'Last month':
        end = today.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end
    return None, None


def _runs(user, role):
    """Runs by date: filters, totals, the table with who and when, the ZIP, and one run's timeline, files and actions."""
    from datetime import date
    with st.container(border=True):
        c1, c2, c3, c4 = st.columns([1.3, 0.8, 1.3, 1.2])
        choice = c1.selectbox('Period', PERIODS, index=3, key='nh_period')
        product = c2.selectbox('Product', ['All', 'SBL', 'SGL'], key='nh_product')
        status = c3.selectbox('Status', list(STATUS_FILTER), key='nh_status')
        q = c4.text_input('Search (run or file name)', key='nh_q')
        d_from, d_to = _period(choice)
        if choice == 'Choose dates':
            a, b = st.columns(2)
            d_from = a.date_input('From', value=date.today().replace(day=1), format='DD/MM/YYYY', key='nh_from')
            d_to = b.date_input('To', value=date.today(), format='DD/MM/YYYY', key='nh_to')
            if d_from > d_to:
                st.error('"From" is after "To".'); return
    want = st.session_state.pop('nh_pick_want', None)
    runs = archive.find_runs(d_from, d_to, product, STATUS_FILTER[status], q)
    if want and want not in [r['id'] for r in runs]:      # opened from a to-do: show it even if outside the filter
        extra = archive.find_runs(statuses=None, q=want)
        runs = [r for r in extra if r['id'] == want] + runs
    span = 'all time' if not d_from else (d_from.strftime('%d-%m-%Y') if d_from == d_to else f"{d_from.strftime('%d-%m-%Y')} to {d_to.strftime('%d-%m-%Y')}")
    if not runs:
        st.info(f'No runs for {span} with these filters.'); return
    t = archive.totals(runs)
    ui.cards([('Runs', t['Runs'], span), ('Paid (Reason Code 00)', t['Paid rows (code 00)']),
              ('Rows to AllCloud', t['Rows to AllCloud'], '', 'hi'), ('Amount to AllCloud', _inr(t['Amount to AllCloud (₹)']), '', 'hi'),
              ('Paid, LAN not found', t['Paid, LAN not found'], '', 'warn' if t['Paid, LAN not found'] else '')])

    def amt(r):
        v = r['summary'].get('Amount ready for AllCloud (₹)')
        return _inr(v) if v not in (None, '') else ''

    st.dataframe(pd.DataFrame([{'Uploaded': _t(r['at']), 'Run': r['id'], 'Product': r.get('product') or '',
                                'Status': nach.STATUS_TEXT.get(r['status'], r['status']),
                                'Made by': _who(r.get('maker') or r['by_user']), 'Sent': _t(r.get('done_at')),
                                'Approved by': _who(r.get('checker')), 'Approved': _t(r.get('approved_at')),
                                'In AllCloud (by)': _who(r.get('uploaded_by')), 'In AllCloud (when)': _t(r.get('uploaded_at')),
                                'To AllCloud': r['summary'].get('Rows ready for AllCloud', ''), 'Amount': amt(r),
                                'File': r['bank_file']} for r in runs]),
                 hide_index=True, width='stretch', height=min(38 * (len(runs) + 1) + 4, 420))

    with st.container(border=True):
        st.markdown(f'**Download all files of these {len(runs)} run(s)**')
        st.caption('One ZIP: a Summary sheet, one combined File 1 of the approved runs, and a folder per day and run with '
                   'File 1 (approved runs only), File 2, File 3 and the original ICICI file.')
        sig = (span, product, status, q, tuple(r['id'] + r['status'] for r in runs))
        ready = st.session_state.get('nh_zip')
        if ready and ready[0] == sig:
            path, n = ready[1], ready[2]
            with open(path, 'rb') as fh:
                st.download_button(f'Download ZIP ({n} files)', fh.read(), os.path.basename(path), type='primary', width='stretch',
                                   on_click=lambda: db.audit(user, '', 'NACH files downloaded (ZIP)', f'{span}: {len(runs)} runs, {n} files'))
        elif st.button('Prepare the ZIP', width='stretch'):
            with st.spinner('Collecting the files…'):
                name = 'NACH_outputs_' + span.replace(' ', '_') + '.zip'
                path, n = archive.build_zip(runs, os.path.join(tempfile.mkdtemp(), name))
            st.session_state.nh_zip = (sig, path, n)
            st.rerun()

    ids = [r['id'] for r in runs]
    if want in ids:
        st.session_state.nh_pick = want
    if st.session_state.get('nh_pick') not in ids:
        st.session_state.nh_pick = ids[0]
    with st.container(border=True):
        pick = st.selectbox('Open a run', ids, key='nh_pick',
                            format_func=lambda i: next(f"{i} · {r.get('product') or ''} · {_t(r['at'])} · {nach.STATUS_TEXT.get(r['status'], r['status'])}"
                                                       for r in runs if r['id'] == i))
        _run_detail(next(r for r in runs if r['id'] == pick), user, role)
    ui.banner('LAN not found? Add the missing LANs on <b>LAN master</b>, then upload the <b>same</b> ICICI file again as a new run. '
              'Rows already in an approved File 1 are excluded automatically.', 'none')


NEXT_STEP = {'REVIEW': 'Next: {o} reviews it and sends it for approval.', 'PENDING': 'Next: a Checker approves it or sends it back.',
             'APPROVED': 'Next: {o} downloads File 1, uploads it into AllCloud and marks it as uploaded.',
             'DONE': 'Next: {o} downloads File 1, uploads it into AllCloud and marks it as uploaded.'}


def _run_detail(run, user, role):
    rid, stt = run['id'], run['status']
    own = nach.owner(run)
    c1, c2 = st.columns([1.1, 1])
    with c1:
        st.markdown(f"**{rid}** &nbsp; {ui.pill(nach.STATUS_TEXT.get(stt, stt), STATUS_KIND.get(stt, 'none'))}", unsafe_allow_html=True)
        st.caption(f"{run['bank_file']} · {run.get('product') or ''}")
        steps = [(f"<b>{ui.esc(_who(x['username']))}</b> · {ui.esc(x['action'])}" + (f" · {ui.esc(str(x['detail'])[:120])}" if x['detail'] and not str(x['detail']).startswith('{') else ''),
                  _t(x['at']), False) for x in nach.timeline(rid)]
        if stt in NEXT_STEP:
            steps.append((ui.esc(NEXT_STEP[stt].format(o=_who(own))), '', True))
        ui.timeline(steps or [('No activity recorded for this run.', '', False)])
    with c2:
        st.markdown('**Files**')
        files = archive.run_files(run)
        if stt not in nach.RunStatus.APPROVED_STATES and stt != 'DISCARDED':
            st.caption('File 1 can be downloaded once this run is approved.')
        for label, path in files:
            with open(path, 'rb') as fh:
                st.download_button(label, fh.read(), os.path.basename(path), key='nh_' + label + rid, width='stretch',
                                   type='primary' if label.startswith('File 1') else 'secondary',
                                   on_click=lambda lb=label: nach.file_downloaded(rid, user, lb))
        if not files:
            st.caption('No files for this run yet.')
        if stt in ('APPROVED', 'DONE'):
            if user == own:
                if not run.get('f1_dl'):
                    st.caption('Download File 1 first, upload it into AllCloud, then mark it here.')
                if st.button('Mark as uploaded to AllCloud', type='primary', width='stretch', key='mk_' + rid, disabled=not run.get('f1_dl')):
                    try:
                        nach.mark_uploaded(rid, user)
                        flash(f'Run <b>{rid}</b> marked as uploaded to AllCloud.'); st.rerun()
                    except Exception as e:
                        st.error(str(e))
            else:
                st.caption(f'Only {_who(own)}, who made this run, can mark it as uploaded to AllCloud.')
        if stt == 'REVIEW' and (user == own or role == 'Admin') and role in MAKERS:
            if st.button('Continue this draft', width='stretch', key='cd_' + rid):
                st.session_state.nach_run = rid; st.session_state.page = NEW; st.rerun()
    if role == 'Admin' and stt in ('REVIEW', 'PENDING', 'APPROVED', 'DONE'):
        with st.expander(f'Hand this run to another Operations user (now: {_who(own)})'):
            ops = [u['username'] for u in db.rows("SELECT username FROM users WHERE active=1 AND role IN ('Operations','Admin') ORDER BY username")
                   if u['username'] not in (own, run.get('checker'))]
            if not ops:
                st.caption('No other active Operations user.')
            else:
                to = st.selectbox('Give it to', ops, format_func=_who, key='ho_to_' + rid)
                why = st.text_input('Reason (e.g. on leave)', key='ho_why_' + rid)
                if st.button('Hand over', key='ho_b_' + rid):
                    try:
                        nach.hand_over(rid, to, user, why)
                        flash(f'Run <b>{rid}</b> handed to {ui.esc(_who(to))}. Only they can finish it now.'); st.rerun()
                    except Exception as e:
                        st.error(str(e))
    if stt in nach.RunStatus.APPROVED_STATES and run.get('files'):
        p = db.fetch_file(run['files'][0])
        if p and os.path.exists(p):
            with st.expander('File 1 preview'):
                st.dataframe(pd.read_excel(p, dtype=str).fillna('').head(20), hide_index=True, width='stretch')

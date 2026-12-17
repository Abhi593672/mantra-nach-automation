"""Screens for the ICICI NACH Collection Upload (PRD Section C) with maker–checker approval."""
import os
import tempfile

import pandas as pd
import streamlit as st

import ui
from engine import db, nach
from engine.nach import archive

MAKERS = ('Operations', 'Admin')
CHECKERS = ('Checker', 'Admin')
FLOW = ['Uploaded', 'Checked', 'Reviewed', 'Approved', 'Files ready', 'In AllCloud']
REACHED = {'REVIEW': 2, 'PENDING': 3, 'APPROVED': 5, 'DONE': 5, 'UPLOADED': 6}
STATUS_KIND = {'REVIEW': 'info', 'PENDING': 'warn', 'APPROVED': 'good', 'DONE': 'good', 'UPLOADED': 'good'}
SUB = {
    'NACH · Dashboard': 'Master status, current runs and the five steps of every NACH cycle.',
    'NACH · Master Upload': "Turns ICICI's Reference ID (Unique_Registration_Number) into Mantra's LAN. Upload a master sheet (LAN ID + Reference ID), or the month's EMI DUE file.",
    'NACH · ICICI File Upload': 'Upload the file ICICI sent. It is checked at once and the summary appears below.',
    'NACH · Review': 'Decide duplicates, look at every paid row that will not go to AllCloud, then send for approval.',
    'NACH · Approvals': 'A second person checks the run before File 1 can be downloaded.',
    'NACH · Output Files': 'File 1 goes to AllCloud. File 2 is the ICICI file with LAN added. File 3 is the Unmatched UMRN Report (every row without a LAN).',
    'NACH · Processing History': 'Every run with its maker, checker, totals, status and files.',
}
TITLE = {'NACH · Dashboard': 'NACH dashboard', 'NACH · Master Upload': 'LAN master', 'NACH · ICICI File Upload': 'ICICI file upload', 'NACH · Review': 'Review',
         'NACH · Approvals': 'Approvals', 'NACH · Output Files': 'Output files', 'NACH · Processing History': 'Processing history'}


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
    ui.header('ICICI NACH upload', TITLE[page], SUB[page])
    _show_flash()
    maker = role in MAKERS

    # ------------------------------------------------------------ dashboard
    if page == 'NACH · Dashboard':
        lan_cur, _, _ = nach.current_map()
        cf = nach.conflicts()
        pend = nach.runs_with_status('PENDING'); appr = nach.runs_with_status('APPROVED', 'DONE'); draft = nach.runs_with_status('REVIEW')
        ui.cards([('LAN master', f'{len(lan_cur):,} LANs', f'{len(cf)} conflicts to check' if cf else 'No conflicts', 'warn' if cf else ''),
                  ('Drafts', len(draft), 'to review and send'), ('Waiting for approval', len(pend), '', 'warn' if pend else ''),
                  ('Approved, not in AllCloud yet', len(appr), 'download File 1 and mark it', 'warn' if appr else '')])
        with st.container(border=True):
            st.markdown('**Every NACH cycle**')
            st.markdown('<div class="mc-flow"><div><b>1. Master</b><br>Add new LAN + Reference ID rows (master sheet)</div>'
                        '<div><b>2. ICICI file</b><br>Upload it; the summary appears at once</div><div><b>3. Review</b><br>Decide duplicates, send for approval</div>'
                        '<div><b>4. Approve</b><br>A Checker approves the run</div><div><b>5. AllCloud</b><br>Download File 1, upload it, mark as uploaded</div></div>', unsafe_allow_html=True)
        h = nach.history()
        if h:
            with st.container(border=True):
                st.markdown('**Recent runs**')
                st.dataframe(pd.DataFrame(h[:8])[['Run', 'Product', 'File', 'Paid (00)', 'To AllCloud', 'LAN not found', 'Status']], hide_index=True, width='stretch')

    # ------------------------------------------------------------ master
    elif page == 'NACH · Master Upload':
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

    # ------------------------------------------------------------ upload
    elif page == 'NACH · ICICI File Upload':
        if not nach.master_rows():
            ui.banner('The LAN master is empty. Add it first on <b>LAN master</b>, otherwise every paid row will be "LAN Not Found".', 'warn')
        if not maker:
            st.info('Only Operations or Admin can upload ICICI files.'); return
        with st.container(border=True):
            f = st.file_uploader('Drag the ICICI NACH file here (Excel or CSV · paid and failed rows together · SBL and SGL as separate files)', type=['xlsx', 'csv'])
            if f and st.session_state.get('nach_up_name') != (f.name, f.size):
                with st.spinner('Checking the file…'):
                    try:
                        rid = nach.analyse(_save(f), f.name, user)
                        st.session_state.nach_run = rid; st.session_state.nach_up_name = (f.name, f.size)
                    except Exception as e:
                        st.session_state.nach_up_name = (f.name, f.size)
                        st.error(f'{e}  Upload the file exactly as ICICI sent it.')
        run = nach.get_run(st.session_state.get('nach_run')) if st.session_state.get('nach_run') else None
        if run and run['status'] == 'REVIEW':
            _run_line(run)
            ui.banner(f"<b>{ui.esc(run['bank_file'])}</b> checked · all 9 columns found · {len(run['rows'])} rows" +
                      (f" · product <b>{run['product']}</b> recognised from the file name" if run.get('product') else '') + '. Extra columns (e.g. a manual "Lan") are ignored.', 'good')
            _summary_cards(nach.summary(run['rows']))
            if st.button('Continue to review', type='primary'):
                go('NACH · Review'); st.rerun()

    # ------------------------------------------------------------ review (maker)
    elif page == 'NACH · Review':
        if not maker:
            st.info('Only Operations or Admin can review runs.'); return
        run = _pick_run(['REVIEW', 'PENDING'], 'Run to review')
        if not run:
            ui.banner('No run to review yet. Upload an ICICI file first.', 'warn'); return
        _run_line(run)
        if run.get('comment') and run['status'] == 'REVIEW':
            ui.banner(f"Sent back by the Checker: “{ui.esc(run['comment'])}”", 'bad')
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
                        st.session_state.nach_run = run['id']
                        if appr:
                            flash(f"Run <b>{run['id']}</b> has been sent to the Checker for approval. It is now on their <b>Approvals</b> page; "
                                  'you will see File 1 here as soon as it is approved.')
                        else:
                            flash(f"The three files for run <b>{run['id']}</b> are ready (approval is switched off).")
                        go('NACH · Output Files'); st.rerun()
                    except Exception as e:
                        st.error(str(e))

    # ------------------------------------------------------------ approvals (checker)
    elif page == 'NACH · Approvals':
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
        st.markdown(f"**{run['id']}** · {run.get('product') or ''} · {ui.esc(run['bank_file'])} · sent by **{run.get('maker') or run['by_user']}** at {run['done_at']}")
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
                flash(f"Run <b>{run['id']}</b> approved. Operations can now download File 1."); st.rerun()
            except Exception as e:
                st.error(str(e))
        if b.button('Send back to Operations', width='stretch'):
            try:
                nach.send_back(run['id'], user, cm)
                flash(f"Run <b>{run['id']}</b> sent back to Operations with your comment.", 'warn'); st.rerun()
            except Exception as e:
                st.error(str(e))
        st.caption('The person who sent a run cannot approve it.')

    # ------------------------------------------------------------ output files
    elif page == 'NACH · Output Files':
        run = _pick_run(['PENDING', 'APPROVED', 'DONE', 'UPLOADED'], 'Run')
        if not run:
            ui.banner('No files yet. A run gets files when it is sent for approval.', 'none'); return
        _run_line(run)
        st_ = run['status']
        approved = st_ in ('APPROVED', 'DONE', 'UPLOADED')
        msg = {'PENDING': ('Waiting for a Checker. Files 2 and 3 are available; File 1 unlocks after approval.', 'warn'),
               'APPROVED': (f"Approved by {run.get('checker') or '—'}. Download File 1, upload it into AllCloud, then mark it below.", 'good'),
               'DONE': ('Approved. Download File 1, upload it into AllCloud, then mark it below.', 'good'),
               'UPLOADED': (f"In AllCloud (marked by {run.get('uploaded_by')} at {run.get('uploaded_at')}).", 'good')}[st_]
        ui.banner(msg[0], msg[1])
        files = run['files'] or []
        sm = run['summary'] or {}
        names = [('AllCloud Collection Upload', f"{sm.get('Rows ready for AllCloud', '')} paid rows with LAN · 17 columns · voucher …NACH5287-{nach.voucher_bank()}"),
                 ('ICICI Collection with LAN ID', f"All {sm.get('Total bank rows', '')} ICICI rows, unchanged, plus LAN ID and processing notes"),
                 ('Unmatched UMRN Report', f"{nach.unmatched_count(run['rows'])} rows without a LAN (any status), with the matching status")]
        for i, (n, d) in enumerate(names):
            with st.container(border=True):
                c1, c2 = st.columns([3, 1])
                c1.markdown(f'**File {i + 1} · {n}**  \n<span style="color:#333333;font-size:13px">{ui.esc(d)}</span>', unsafe_allow_html=True)
                with c2:
                    if i == 0 and not approved:
                        st.button('Needs approval', disabled=True, key='f1lock', width='stretch')
                    elif i < len(files):
                        cb = (lambda r=run['id']: nach.file1_downloaded(r, user)) if i == 0 else None
                        _dl(files[i], 'Download .xlsx', f'f{i}', primary=i == 0, on_click=cb)
        if st_ in ('APPROVED', 'DONE') and maker:
            with st.container(border=True):
                c1, c2 = st.columns([3, 1])
                c1.markdown('Uploaded File 1 into AllCloud? Mark it so everyone knows it is done.')
                if c2.button('Mark as uploaded to AllCloud', type='primary', width='stretch'):
                    try:
                        nach.mark_uploaded(run['id'], user)
                        flash(f"Run <b>{run['id']}</b> marked as uploaded to AllCloud."); st.rerun()
                    except Exception as e:
                        st.error(str(e))
        if approved and files:
            db.fetch_file(files[0])
            if os.path.exists(files[0]):
                with st.expander('File 1 preview'):
                    st.dataframe(pd.read_excel(files[0], dtype=str).fillna('').head(20), hide_index=True, width='stretch')

    # ------------------------------------------------------------ history
    elif page == 'NACH · Processing History':
        tab_runs, tab_log = st.tabs(['Runs', 'Activity log'])
        with tab_log:
            st.caption('Every NACH action, newest first: master uploads, ICICI uploads, sent for approval, approved, sent back, '
                       'File 1 downloaded and marked as uploaded.')
            q = st.text_input('Search (run, user, action or detail)', key='nach_log_q')
            logs = db.rows("SELECT at, username, session_id, action, detail FROM audit "
                           "WHERE session_id LIKE 'NR-%' OR session_id LIKE 'MB-%' OR action LIKE 'NACH%' ORDER BY at DESC LIMIT 2000")
            if q:
                ql = q.lower(); logs = [x for x in logs if ql in ' '.join(str(v) for v in x.values()).lower()]
            if logs:
                st.dataframe(pd.DataFrame(logs[:500]).rename(columns={'at': 'Time', 'username': 'User', 'session_id': 'Run / batch',
                                                                      'action': 'Action', 'detail': 'Detail'}), hide_index=True, width='stretch')
            else:
                st.info('No NACH activity recorded yet.')
        with tab_runs:
            _history_runs(user)


PERIODS = ['Today', 'Yesterday', 'This week', 'This month', 'Last month', 'Choose dates', 'All time']
STATUS_FILTER = {'All': None, 'Draft': ['REVIEW'], 'Waiting for approval': ['PENDING'],
                 'Approved, not in AllCloud yet': ['APPROVED', 'DONE'], 'Uploaded to AllCloud': ['UPLOADED']}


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


def _history_runs(user):
    """Processing history: filter runs by date, product and status; download one run's files or all of them as a ZIP."""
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
    runs = archive.find_runs(d_from, d_to, product, STATUS_FILTER[status], q)
    span = 'all time' if not d_from else (d_from.strftime('%d-%m-%Y') if d_from == d_to else f"{d_from.strftime('%d-%m-%Y')} to {d_to.strftime('%d-%m-%Y')}")
    if not runs:
        st.info(f'No runs for {span} with these filters.'); return
    t = archive.totals(runs)
    ui.cards([('Runs', t['Runs'], span), ('Paid (Reason Code 00)', t['Paid rows (code 00)']),
              ('Rows to AllCloud', t['Rows to AllCloud'], '', 'hi'), ('Amount to AllCloud', _inr(t['Amount to AllCloud (₹)']), '', 'hi'),
              ('Paid, LAN not found', t['Paid, LAN not found'], '', 'warn' if t['Paid, LAN not found'] else '')])
    st.dataframe(pd.DataFrame([{'Date': r['at'][:16], 'Run': r['id'], 'Product': r.get('product') or '', 'File': r['bank_file'],
                                'Maker': r.get('maker') or r['by_user'], 'Checker': r.get('checker') or '',
                                'Paid (00)': r['summary'].get('Paid rows (code 00)', ''), 'To AllCloud': r['summary'].get('Rows ready for AllCloud', ''),
                                'Amount ₹': _inr(r['summary']['Amount ready for AllCloud (₹)']) if r['summary'].get('Amount ready for AllCloud (₹)') not in (None, '') else '',
                                'LAN not found': r['summary'].get('Paid, LAN not found', ''),
                                'Status': nach.STATUS_TEXT.get(r['status'], r['status'])} for r in runs]),
                 hide_index=True, width='stretch', height=min(38 * (len(runs) + 1) + 4, 420))

    # ---- all files of the filtered runs as one ZIP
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

    # ---- one run
    with st.container(border=True):
        st.markdown('**One run**')
        pick = st.selectbox('Run', [r['id'] for r in runs], key='nh_pick',
                            format_func=lambda i: next(f"{i} · {r.get('product') or ''} · {r['at'][:16]} · {nach.STATUS_TEXT.get(r['status'], r['status'])}"
                                                       for r in runs if r['id'] == i))
        run = next(r for r in runs if r['id'] == pick)
        files = archive.run_files(run)
        if run['status'] not in nach.RunStatus.APPROVED_STATES:
            st.caption('File 1 can be downloaded once this run is approved.')
        if not files:
            st.caption('No files for this run yet.')
        for col, (label, path) in zip(st.columns(len(files) or 1), files, strict=False):
            with col, open(path, 'rb') as fh:
                st.download_button(label, fh.read(), os.path.basename(path), key='nh_' + label + pick, width='stretch',
                                   type='primary' if label.startswith('File 1') else 'secondary',
                                   on_click=lambda lb=label: db.audit(user, pick, 'NACH file downloaded from history', lb))
        logs = db.rows('SELECT at, username, action, detail FROM audit WHERE session_id=? ORDER BY at', (pick,))
        st.markdown('**Activity for this run**')
        if logs:
            st.dataframe(pd.DataFrame(logs).rename(columns={'at': 'Time', 'username': 'User', 'action': 'Action', 'detail': 'Detail'}),
                         hide_index=True, width='stretch')
        else:
            st.caption('No activity recorded for this run (the log may have been cleared after it was made).')
    ui.banner('LAN not found? Add the missing LANs on <b>LAN master</b>, then upload the <b>same</b> ICICI file again. '
              'A new run is created; rows already in an approved File 1 are excluded automatically.', 'none')

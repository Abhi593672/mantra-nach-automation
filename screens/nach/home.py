"""NACH home: what is waiting for you, find a transaction, runs by collection date, and one run's timeline and files."""
import os
import tempfile
from datetime import date, timedelta

import pandas as pd
import streamlit as st

import ui
from engine import db, nach
from engine.nach import archive

from .common import CHECKERS, MAKERS, STATUS_KIND, download, file1_frame, flash, inr, searchable_table, when, who

PERIODS = ['This month', 'Last month', 'Last 7 days', 'Today', 'Choose dates', 'All time']
STATUS_FILTER = {'All': ['REVIEW', 'PENDING', 'APPROVED', 'DONE', 'UPLOADED'], 'Draft': ['REVIEW'], 'Waiting for approval': ['PENDING'],
                 'Approved, not in AllCloud yet': ['APPROVED', 'DONE'], 'In AllCloud': ['UPLOADED'], 'Discarded': ['DISCARDED']}
NEXT_STEP = {'REVIEW': 'Next: {o} checks it and sends it for approval.', 'PENDING': 'Next: a Checker approves it or sends it back.',
             'APPROVED': 'Next: {o} downloads File 1, uploads it into AllCloud and marks it as uploaded.',
             'DONE': 'Next: {o} downloads File 1, uploads it into AllCloud and marks it as uploaded.'}


def render(user, role, go):
    _waiting_for_you(user, role, go)
    _find_transaction()
    tab_runs, tab_log = st.tabs(['Runs by collection date', 'Activity log'])
    with tab_runs:
        _runs(user, role)
    with tab_log:
        _activity_log()


# ------------------------------------------------------------------ waiting for you
def _waiting_for_you(user, role, go):
    items = []
    if role in CHECKERS:
        for r in archive.find_runs(statuses=['PENDING']):
            items.append((f"<b>{ui.esc(nach.run_label(r))}</b> ({r['id']}) is waiting for your approval.", 'Approve', 'NACH · Approvals', r['id']))
    if role in MAKERS:
        for r in archive.find_runs(statuses=['REVIEW', 'APPROVED', 'DONE']):
            if nach.owner(r) != user:
                continue      # each person sees only their own runs here
            label = f"<b>{ui.esc(nach.run_label(r))}</b> ({r['id']})"
            if r['status'] == 'REVIEW':
                items.append((label + ' is a draft' + (' sent back by the Checker' if r.get('comment') else '')
                              + '. Check it and send it for approval, or discard it.', 'Open', 'NACH · New Run', r['id']))
            else:
                items.append((label + ' is approved. Download File 1, upload it into AllCloud, then mark it as uploaded.',
                              'Open', 'NACH · Home', r['id']))
    if not items:
        ui.banner('Nothing is waiting for you.', 'good')
    for i, (text, button, target, rid) in enumerate(items[:8]):
        c1, c2 = st.columns([5, 1])
        c1.markdown(f'<div class="mc-banner" style="background:#FFF4DB;color:#6B4500;margin:0">{text}</div>', unsafe_allow_html=True)
        if c2.button(button, key=f'wait{i}', type='primary', width='stretch'):
            st.session_state['nh_pick_want' if target == 'NACH · Home' else 'nach_run'] = rid
            go(target)
            st.rerun()


# ------------------------------------------------------------------ find a transaction
def _find_transaction():
    with st.container(border=True):
        st.markdown('**Find a transaction**')
        q = st.text_input('Find', key='nach_find', label_visibility='collapsed',
                          placeholder='LAN, Transaction ID, Reference ID, customer name, or a collection date (DD-MM-YYYY)')
        if len(q.strip()) >= 3:
            hits = nach.find(q)
            if not hits:
                st.caption('Not found in any run.')
            else:
                st.caption(f'{len(hits)} match(es), newest run first' + (' (first 300 shown)' if len(hits) >= 300 else ''))
                st.dataframe(pd.DataFrame(hits), hide_index=True, width='stretch', height=min(38 * (len(hits) + 1) + 4, 380))
        elif q.strip():
            st.caption('Type at least 3 characters.')


# ------------------------------------------------------------------ runs by collection date
def _period(choice):
    """(from, to) collection dates for a quick period; (None, None) means no limit."""
    today = date.today()
    if choice == 'Today':
        return today, today
    if choice == 'Last 7 days':
        return today - timedelta(days=6), today
    if choice == 'This month':
        return today.replace(day=1), today
    if choice == 'Last month':
        end = today.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end
    return None, None


def _runs(user, role):
    with st.container(border=True):
        c1, c2, c3 = st.columns([1.3, 0.8, 1.4])
        choice = c1.selectbox('Collection date', PERIODS, key='nh_period')
        product = c2.selectbox('Product', ['All', *nach.PRODUCTS], key='nh_product')
        status = c3.selectbox('Status', list(STATUS_FILTER), key='nh_status')
        d_from, d_to = _period(choice)
        if choice == 'Choose dates':
            a, b = st.columns(2)
            d_from = a.date_input('From', value=date.today().replace(day=1), format='DD/MM/YYYY', key='nh_from')
            d_to = b.date_input('To', value=date.today(), format='DD/MM/YYYY', key='nh_to')
            if d_from > d_to:
                st.error('"From" is after "To".')
                return
    want = st.session_state.pop('nh_pick_want', None)
    runs = archive.find_runs(d_from, d_to, product, STATUS_FILTER[status], by='collection')
    if want and want not in [r['id'] for r in runs]:      # opened from "waiting for you": show it even outside the filter
        runs = [r for r in archive.find_runs(q=want) if r['id'] == want] + runs
    span = 'all dates' if not d_from else (d_from.strftime('%d-%m-%Y') if d_from == d_to else f"{d_from.strftime('%d-%m-%Y')} to {d_to.strftime('%d-%m-%Y')}")
    if not runs:
        st.info(f'No runs with a collection date in {span} for these filters.')
        return
    t = archive.totals(runs)
    ui.cards([('Runs', t['Runs'], f'collection {span}'),
              ('In File 1 for AllCloud', t['Rows in File 1'], inr(t['Amount in File 1 (₹)']), 'hi'),
              ('Waiting for approval', t['Waiting for approval'], '', 'warn' if t['Waiting for approval'] else ''),
              ('Approved, not in AllCloud yet', t['Approved, not marked in AllCloud'], '', 'warn' if t['Approved, not marked in AllCloud'] else '')])

    def in_file1(r):
        return r['summary'].get('Rows ready for AllCloud', '') if r['status'] in archive.IN_FILE1_STATES else ''

    def amount(r):
        return inr(r['summary'].get('Amount ready for AllCloud (₹)')) if in_file1(r) != '' else ''

    st.dataframe(pd.DataFrame([{
        'Collection': nach.collection_text(r.get('coll_from') or '', r.get('coll_to') or ''), 'Product': r.get('product') or '',
        'Run': r['id'], 'Status': nach.STATUS_TEXT.get(r['status'], r['status']), 'In File 1': in_file1(r), 'Amount': amount(r),
        'Made by': who(r.get('maker') or r['by_user']), 'Sent': when(r.get('done_at')),
        'Approved by': who(r.get('checker')), 'Approved': when(r.get('approved_at')),
        'In AllCloud (by)': who(r.get('uploaded_by')), 'In AllCloud (when)': when(r.get('uploaded_at')),
        'ICICI file': r['bank_file']} for r in runs]), hide_index=True, width='stretch', height=min(38 * (len(runs) + 1) + 4, 420))
    _zip(runs, span, product, status, user)
    _open_run(runs, want, user, role)
    ui.banner('LAN not found? Add the missing LANs on <b>LAN master</b>, then upload the <b>same</b> ICICI file again. '
              'Only the rows not yet in AllCloud go into the new File 1.', 'none')


def _zip(runs, span, product, status, user):
    with st.container(border=True):
        st.markdown(f'**Download all files of these {len(runs)} run(s)**')
        st.caption('One ZIP: a Summary sheet, one combined File 1 of the approved runs, and a folder per collection date and run '
                   'with File 1 (approved runs only), File 2, File 3 and the original ICICI file.')
        sig = (span, product, status, tuple(r['id'] + r['status'] for r in runs))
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


# ------------------------------------------------------------------ one run
def _open_run(runs, want, user, role):
    ids = [r['id'] for r in runs]
    if want in ids:
        st.session_state.nh_pick = want
    if st.session_state.get('nh_pick') not in ids:
        st.session_state.nh_pick = ids[0]
    by_id = {r['id']: r for r in runs}
    with st.container(border=True):
        pick = st.selectbox('Open a run', ids, key='nh_pick', format_func=lambda i: f"{nach.run_label(by_id[i])} · {i} · "
                            f"{nach.STATUS_TEXT.get(by_id[i]['status'], by_id[i]['status'])}")
        _run_detail(by_id[pick], user, role)


def _run_detail(run, user, role):
    rid, status = run['id'], run['status']
    owner = nach.owner(run)
    left, right = st.columns([1.1, 1])
    with left:
        st.markdown(f"**{ui.esc(nach.run_label(run))}** &nbsp; {ui.pill(nach.STATUS_TEXT.get(status, status), STATUS_KIND.get(status, 'none'))}",
                    unsafe_allow_html=True)
        st.caption(f"{rid} · ICICI file: {run['bank_file']}")
        steps = [(f"<b>{ui.esc(who(x['username']))}</b> · {ui.esc(x['action'])}"
                  + (f" · {ui.esc(str(x['detail'])[:120])}" if x['detail'] and not str(x['detail']).startswith('{') else ''),
                  when(x['at']), False) for x in nach.timeline(rid)]
        if status in NEXT_STEP:
            steps.append((ui.esc(NEXT_STEP[status].format(o=who(owner))), '', True))
        ui.timeline(steps or [('No activity recorded for this run.', '', False)])
    with right:
        st.markdown('**Files**')
        files = archive.run_files(run)
        if status not in nach.RunStatus.APPROVED_STATES and status != 'DISCARDED':
            st.caption('File 1 can be downloaded here once the run is approved.')
        for label, path in files:
            download(path, label, f'nh_{label}_{rid}', rid, user, primary=label.startswith('File 1'))
        if not files:
            st.caption('No files for this run yet.')
        _mark_uploaded(run, user, owner)
        if status == 'REVIEW' and role in MAKERS and (user == owner or role == 'Admin'):
            if st.button('Continue this draft', width='stretch', key='cd_' + rid):
                st.session_state.nach_run = rid
                st.session_state.page = 'NACH · New Run'
                st.rerun()
    if role == 'Admin' and status in ('REVIEW', 'PENDING', 'APPROVED', 'DONE'):
        _hand_over(run, user, owner)
    if status in nach.RunStatus.APPROVED_STATES:
        df = file1_frame(run)
        if not df.empty:
            with st.expander(f'File 1 ({len(df)} rows)'):
                searchable_table(df, key='nh_f1_q_' + rid, placeholder='Search File 1')


def _mark_uploaded(run, user, owner):
    rid = run['id']
    if run['status'] not in ('APPROVED', 'DONE'):
        return
    if user != owner:
        st.caption(f'Only {who(owner)}, who made this run, can mark it as uploaded to AllCloud.')
        return
    if not run.get('f1_dl'):
        st.caption('Download File 1 first, upload it into AllCloud, then mark it here.')
    if st.button('Mark as uploaded to AllCloud', type='primary', width='stretch', key='mk_' + rid, disabled=not run.get('f1_dl')):
        try:
            nach.mark_uploaded(rid, user)
            flash(f'<b>{ui.esc(nach.run_label(run))}</b> marked as uploaded to AllCloud.')
            st.rerun()
        except nach.NachError as e:
            st.error(str(e))


def _hand_over(run, user, owner):
    rid = run['id']
    with st.expander(f'Hand this run to another Operations user (now: {who(owner)})'):
        others = [u['username'] for u in db.rows("SELECT username FROM users WHERE active=1 AND role IN ('Operations','Admin') ORDER BY username")
                  if u['username'] not in (owner, run.get('checker'))]
        if not others:
            st.caption('No other active Operations user.')
            return
        to = st.selectbox('Give it to', others, format_func=who, key='ho_to_' + rid)
        why = st.text_input('Reason (e.g. on leave)', key='ho_why_' + rid)
        if st.button('Hand over', key='ho_b_' + rid):
            try:
                nach.hand_over(rid, to, user, why)
                flash(f'{rid} handed to {ui.esc(who(to))}. Only they can finish it now.')
                st.rerun()
            except nach.NachError as e:
                st.error(str(e))


# ------------------------------------------------------------------ activity log
def _activity_log():
    st.caption('Every NACH action, newest first: master uploads, ICICI uploads, sent for approval, approved, sent back, '
               'handed over, discarded, every file download and marked as uploaded.')
    q = st.text_input('Search the log', key='nach_log_q', placeholder='Run, person, action or detail', label_visibility='collapsed')
    logs = db.rows("SELECT at, username, session_id, action, detail FROM audit "
                   "WHERE session_id LIKE 'NR-%' OR session_id LIKE 'MB-%' OR action LIKE 'NACH%' ORDER BY at DESC LIMIT 2000")
    if q:
        ql = q.lower()
        logs = [x for x in logs if ql in ' '.join(str(v) for v in x.values()).lower()]
    if not logs:
        st.info('No NACH activity recorded yet.')
        return
    st.dataframe(pd.DataFrame([{'Time': when(x['at']), 'Who': who(x['username']), 'Run / batch': x['session_id'],
                                'Action': x['action'], 'Detail': x['detail']} for x in logs[:500]]), hide_index=True, width='stretch')

"""Upload ICICI file: upload one or more ICICI files (SBL, SGL or both) in a pop-up, check each draft, then send it for
approval or delete it."""
import os
import re
import tempfile

import pandas as pd
import streamlit as st

import ui
from engine import nach
from engine.nach import archive

from .common import can, download, empty_file1_box, flash, open_run, run_summary_cards, save_upload, searchable_table, when, who

HELD_GROUPS = {'nf': 'LAN not found', 'check': 'Check manually', 'bad': 'Bad amount or date', 'dup': 'Repeated in this file',
               'fail': 'Not paid (failed)'}


def top_action(user, role):
    """Top right of the page: Upload (opens the upload pop-up)."""
    if can(role, 'nach.run.create') and st.columns(2)[1].button('Upload', key='nr_upload', type='primary', width='stretch',
                                                                icon=':material/upload:'):
        _upload_dialog(user)


def render(user, role, go):
    if not can(role, 'nach.run.create'):
        st.info('Your role cannot upload ICICI files.')
        return
    if not nach.master_rows():
        ui.banner('The LAN master is empty. Add it first on <b>LAN master</b>, otherwise every collected row will be "LAN Not Found".', 'warn')
    _results(go)
    drafts = [r for r in archive.find_runs(statuses=['REVIEW']) if can(role, 'nach.drafts.all') or nach.owner(r) == user]
    if not drafts:
        ui.hint('Click <b>Upload</b> (top right) to check an ICICI file. Your drafts appear here.')
        return
    if can(role, 'nach.run.send'):
        _send_all(drafts, user, go)
    _review(drafts, user, role, go)


# ------------------------------------------------------------------ upload pop-up (one or more files)
@st.dialog('Upload ICICI file(s)', width='large')
def _upload_dialog(user):
    ui.hint('One file per product, exactly as ICICI sent it. Upload SBL, SGL, or both together.')
    n = st.session_state.get('nr_upload_n', 0)
    files = st.file_uploader('ICICI files', type=['xlsx', 'csv'], accept_multiple_files=True, key=f'nr_files_{n}',
                             label_visibility='collapsed') or []
    products = {}
    for i, f in enumerate(files):
        guess = nach.product_from_name(f.name)
        options = list(nach.PRODUCTS)
        c1, c2 = st.columns([3, 1], vertical_alignment='center')
        c1.markdown(f'{ui.esc(f.name)}' + ('' if guess else ' · <b>choose the product</b>'), unsafe_allow_html=True)
        products[f.name] = c2.selectbox('Product', options, index=options.index(guess) if guess else None,
                                        key=f'nr_prod_{n}_{i}', label_visibility='collapsed', placeholder='Product')
    chosen = list(products.values())
    problem = ('Choose the product for every file.' if None in chosen
               else 'Two files are marked as the same product. Upload one file per product.' if len(set(chosen)) < len(chosen) else '')
    if problem and files:
        st.warning(problem)
    if not st.button(f'Check {len(files)} file(s)' if files else 'Check', type='primary', disabled=bool(problem) or not files, width='stretch'):
        return
    results = []
    with ui.Working(f'Checking {len(files)} file(s)' if len(files) > 1 else f'Checking the {products[files[0].name]} file',
                    total=len(files)) as w:
        for f in files:
            w.next(f'{products[f.name]} · {f.name}' if len(files) > 1 else f.name)
            try:
                rid = nach.analyse(save_upload(f), f.name, user, product=products[f.name], step=w.step)
                run = nach.get_run(rid)
                sm = nach.summary(run['rows'])
                results.append(('good', f"{f.name}: checked as {rid}. {run['n_rows']:,} rows, "
                                        f"{sm['Rows ready for AllCloud']:,} ready for AllCloud.", None))
                st.session_state.nach_run = rid
            except nach.AlreadyDone as e:   # not an error: the file was handled before; offer that run
                results.append(('info', f'{f.name}: {e}', e.run_id))
            except nach.NachError as e:   # one bad file must not stop the others
                results.append(('bad', f'{f.name}: {e}', None))
            except Exception:
                results.append(('bad', f'{f.name}: this file could not be read. Check that it is the ICICI Excel or CSV '
                                       'as ICICI sent it, and try again.', None))
        good = sum(1 for r in results if r[0] == 'good')
        if good == len(results):
            w.done(results[0][1] if good == 1 else f'{good} files checked. Review each draft.')
        elif good:
            w.done(f'{good} of {len(results)} files checked. See the messages on the page.', toast=False)
        elif any(r[0] == 'bad' for r in results):
            w.failed('No new result was made. See the message on the page.')
        else:
            w.done('This file was handled before. See the page.', toast=False)
    st.session_state.nr_results = results
    st.session_state.nr_upload_n = n + 1          # an empty upload box next time
    st.rerun()                                    # closes the pop-up


def _results(go):
    """What came of the last upload, on the page (the pop-up has closed)."""
    results = st.session_state.get('nr_results', [])
    for i, (kind, text, earlier) in enumerate(results):
        if not earlier:
            ui.banner(ui.esc(text), kind)
            continue
        c1, c2 = st.columns([5, 1], vertical_alignment='center')
        with c1:
            ui.banner(ui.esc(text), kind)
        if c2.button('Open that result', key=f'nr_open_{i}', type='primary', width='stretch'):
            st.session_state.pop('nr_results', None)
            open_run(earlier, go)
    if results and not any(r[2] for r in results):
        st.session_state.pop('nr_results', None)


# ------------------------------------------------------------------ several drafts at once (e.g. SBL and SGL)
def _send_all(drafts, user, go):
    """One button for drafts that need no decision: something goes to File 1 and no transaction is repeated in the file."""
    if len(drafts) < 2 or not nach.approval_on():
        return
    ready = []
    for d in drafts:
        rows = nach.get_run(d['id'])['rows']
        repeats = any(r['dup_group'] and r['ok_for_file1'] and 'Already in File 1' not in r['dup_reason'] for r in rows)
        if not repeats and nach.summary(rows)['Rows ready for AllCloud'] and not d.get('comment'):
            ready.append(d)
    if len(ready) < 2:
        return
    with st.container(border=True):
        st.markdown(f'**Send {len(ready)} drafts together**: ' + ', '.join(ui.esc(nach.run_label(d)) for d in ready), unsafe_allow_html=True)
        ok = st.checkbox('I have checked each of these drafts below.', key='send_all_ok')
        if st.button(f'Send all {len(ready)} for approval', disabled=not ok):
            sent = []
            with ui.Working(f'Sending {len(ready)} drafts for approval', total=len(ready)) as w:
                for d in ready:
                    w.next(nach.run_label(d))
                    w.step('Creating the files for ' + nach.run_label(d) + '…')
                    try:
                        nach.generate(d['id'], {}, user)
                        sent.append(nach.run_label(d))
                    except nach.NachError as e:
                        st.error(f"{d['id']}: {e}")
                if sent:
                    w.done('Sent to the Checker: ' + ', '.join(sent) + '.', toast=False)
                else:
                    w.failed('Nothing was sent')
            if sent:
                flash('Sent to the Checker: ' + ', '.join(ui.esc(x) for x in sent) + '.')
                st.session_state.pop('nach_run', None)
                go('NACH · Home')
                st.rerun()


# ------------------------------------------------------------------ check one draft
def _review(drafts, user, role, go):
    """KPIs with the actions at the top right; below them one box with the draft picker and its table."""
    ids = [r['id'] for r in drafts]
    by_id = {r['id']: r for r in drafts}
    cur = st.session_state.get('nach_run')
    rid = cur if cur in ids else ids[0]
    run = nach.get_run(rid)
    rows = run['rows']
    title, actions = st.columns([1, 1.25], vertical_alignment='center')
    with title:
        st.markdown(f"#### {ui.esc(nach.run_label(run))}"
                    + ui.info(f"{rid} · {run['bank_file']} · uploaded by {who(run['by_user'])} on {when(run['at'])}"), unsafe_allow_html=True)
    if run.get('comment'):
        ui.banner(f"Sent back by the Checker: “{ui.esc(run['comment'])}”", 'bad')
    sm = run_summary_cards(rows)
    empty_file1_box(run, user, with_download=False)
    decisions = _repeats_in_this_file(rows, rid)
    _already_in_allcloud(rows)
    with st.container(border=True):
        pick = st.selectbox(f'Draft ({len(drafts)})', ids, index=ids.index(rid),
                            format_func=lambda i: f"{nach.run_label(by_id[i])} · {i}" + (' · sent back' if by_id[i].get('comment') else ''))
        if pick != rid:
            st.session_state.nach_run = pick; st.rerun()
        st.session_state.nach_run = rid
        _held_back(rows, rid)
    # the actions, drawn last (so the Include/Exclude choices above are known) but shown at the top right
    with actions:
        may_send = can(role, 'nach.run.send')
        approval = nach.approval_on()
        a, b, c = st.columns([1, 1.45, 1.45])
        if a.button('Delete', key='del_' + rid, width='stretch', icon=':material/delete:'):
            st.session_state.pop('del_step', None)
            _delete_dialog(run, user, role)
        with b:
            path = nach.export_not_found(rid, os.path.join(tempfile.mkdtemp(), f'Unmatched_UMRN_{rid}.xlsx'))
            download(path, 'Download unmatched', 'dl_nf_' + rid, rid, user)
        empty = not sm['Rows ready for AllCloud']
        label = ('Send for review' if approval else 'Close as checked') if empty else ('Send for approval' if approval else 'Create the files')
        if c.button(label, key='send_' + rid, type='primary', width='stretch', disabled=not may_send,
                    help=None if may_send else 'Your role can make results but not send them for approval.'):
            _send_dialog(run, decisions, user, go, empty, approval, sm['Rows ready for AllCloud'])


@st.dialog('Send this result?')
def _send_dialog(run, decisions, user, go, empty, approval, n_file1):
    label = nach.run_label(run)
    if empty:
        st.markdown(f'**Nothing goes to AllCloud from {ui.esc(label)}.** '
                    + ('A Checker confirms nothing was missed.' if approval else 'The result is closed as checked.'))
    else:
        st.markdown(f'**{n_file1:,} rows** of {ui.esc(label)} go to File 1. '
                    + ('A Checker must approve before File 1 can be downloaded.' if approval else 'File 1 is ready at once (approval is off).'))
    ok = st.checkbox('I have checked this result.')
    a, b = st.columns(2)
    if a.button('Cancel', width='stretch'):
        st.rerun()
    if b.button('Send' if approval else 'Confirm', type='primary', width='stretch', disabled=not ok):
        with ui.Working('Sending' if approval else 'Creating the files') as w:
            try:
                w.step('Creating the files…')
                nach.generate(run['id'], decisions, user, review_only=empty)
                st.session_state.pop('nach_run', None)
                st.session_state.nh_pick_want = run['id']
                if empty:
                    text = (f"<b>{ui.esc(label)}</b> sent to the Checker for review (0 rows for AllCloud)." if approval
                            else f"<b>{ui.esc(label)}</b> closed as checked: nothing for AllCloud.")
                else:
                    text = (f"<b>{ui.esc(label)}</b> sent to the Checker. File 1 appears under the result on NACH home once approved."
                            if approval else f"Files for <b>{ui.esc(label)}</b> are ready (approval is switched off).")
                w.done(text, toast=False)   # flash() below shows the note
                flash(text)
                go('NACH · Home')
                st.rerun()
            except nach.NachError as e:
                w.failed('Not sent')
                st.error(str(e))


@st.dialog('Delete this draft?')
def _delete_dialog(run, user, role):
    """Two steps in one pop-up: the reason, then a final confirmation."""
    label = nach.run_label(run)
    if st.session_state.get('del_step') != 'confirm':
        st.markdown(f'Why is **{ui.esc(label)}** deleted? (for example: wrong file, or uploaded by mistake)')
        why = st.text_area('Reason', key='del_why_' + run['id'], label_visibility='collapsed')
        a, b = st.columns(2)
        if a.button('Cancel', width='stretch'):
            st.rerun()
        if b.button('Next', type='primary', width='stretch', disabled=not (why or '').strip()):
            st.session_state.del_step = 'confirm'; st.session_state.del_why = why.strip()
            st.rerun(scope='fragment')
        return
    st.markdown(f'Delete **{ui.esc(label)}**? It cannot be sent afterwards. It stays in All results as Deleted, with your reason:')
    st.markdown(f"> {ui.esc(st.session_state.get('del_why', ''))}")
    a, b = st.columns(2)
    if a.button('Back', width='stretch'):
        st.session_state.pop('del_step', None); st.rerun(scope='fragment')
    if b.button('Delete draft', type='primary', width='stretch'):
        try:
            nach.discard(run['id'], user, can(role, 'nach.drafts.all'), st.session_state.get('del_why', ''))
            st.session_state.pop('nach_run', None); st.session_state.pop('del_step', None)
            flash(f"Draft <b>{ui.esc(label)}</b> deleted. It stays in All results as Deleted.", 'warn')
            ui.toast_next(f'Draft {label} deleted.')
            st.rerun()
        except nach.NachError as e:
            st.error(str(e))


def _repeats_in_this_file(rows, rid):
    """The only duplicates a person decides: the same Transaction ID twice in this file. Rows already in AllCloud
    are left out automatically and are not shown here."""
    repeats = [r for r in rows if r['dup_group'] and r['ok_for_file1'] and 'Already in File 1' not in r['dup_reason']]
    if not repeats:
        return {}
    with st.container(border=True):
        st.markdown(f'**Same transaction twice in this file ({len(repeats)} rows) · choose Include or Exclude**')
        st.caption('Suggested: the first copy is included, the repeat excluded.')
        df = pd.DataFrame([{'Bank row': r['n'], 'Transaction ID': r['txn'], 'LAN ID': r['lan'], 'Amount': r['amount'],
                            'Date': r['date'], 'Decision': r.get('decision', 'Exclude')} for r in repeats])
        edited = st.data_editor(df, hide_index=True, width='stretch', disabled=[c for c in df.columns if c != 'Decision'],
                                column_config={'Decision': st.column_config.SelectboxColumn(options=['Include', 'Exclude'], required=True)},
                                key='dup_' + rid)
    decisions = {str(r['Bank row']): r['Decision'] for _, r in edited.iterrows()}
    for r in rows:
        if str(r['n']) in decisions:
            r['decision'] = decisions[str(r['n'])]
    return decisions


def _already_in_allcloud(rows):
    done = [r for r in rows if r['ok_for_file1'] and 'Already in File 1' in r['dup_reason']]
    if not done:
        return
    runs = sorted({x.strip() for r in done for x in re.split(r'Already in File 1 of (?:run|result)', r['dup_reason'])[-1].split(',')})
    with st.expander(f"{len(done)} collected row(s) are already in AllCloud (result {', '.join(runs)}) and are left out automatically"):
        st.dataframe(pd.DataFrame([{'Transaction ID': r['txn'], 'LAN ID': r['lan'], 'Amount': r['amount'], 'Date': r['date']} for r in done]),
                     hide_index=True, width='stretch')


def _held_back(rows, rid):
    """The rows that do not go to AllCloud, with a group filter and a search box above the table."""
    held = nach.not_going([r for r in rows if not (r['ok_for_file1'] and 'Already in File 1' in r['dup_reason'])])
    if not held:
        ui.hint('Every collected row of this draft goes to File 1.')
        return
    counts = {g: len([x for x in held if x['group'] == g]) for g in HELD_GROUPS}
    st.markdown(f'**Not going to AllCloud ({len(held)} rows)**')
    group = st.radio('Show', ['all', *[g for g in HELD_GROUPS if counts[g]]], horizontal=True, key='held_' + rid,
                     format_func=lambda g: f'All ({len(held)})' if g == 'all' else f'{HELD_GROUPS[g]} ({counts[g]})',
                     label_visibility='collapsed')
    view = [x for x in held if group == 'all' or x['group'] == group]
    searchable_table(pd.DataFrame([{'Reference ID': x['ref'], 'Transaction ID': x['txn'], 'Customer': x['name'], 'Amount': x['amount'],
                                    'Reason Code': x['code'], 'LAN ID': x['lan'], 'Why': x['reason']} for x in view]),
                     key='held_q_' + rid, placeholder='Search by LAN, Reference ID, Transaction ID or name')

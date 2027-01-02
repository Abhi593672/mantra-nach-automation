"""New reconciliation: bank statements are added to the bank master (daily); Operations starts a run, which takes every
open credit (new ones and exceptions carried forward), keeps the Due Reports and LMS report up to date, downloads the
WhatsApp payments, matches, fixes the exceptions and sends the run for approval. One draft run at a time."""
import time
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

import ui
from engine import upi
from engine.upi import period_text

from . import bank as bank_screen
from .common import act, can, dmy, inr, save_upload, searchable_table, summary_cards, when, who

STEPS = ['Bank credits', 'Due Reports + LMS', 'WhatsApp payments', 'Match', 'Fix exceptions', 'Send for approval']


def top_action(user, role):
    """Top right: Upload bank statement (to the bank master) and Upload Due Report / LMS."""
    a, b = st.columns(2)
    if can(role, 'upi.inputs') and a.button('Due Report / LMS', key='upi_ref_btn', width='stretch', icon=':material/upload_file:'):
        _ref_dialog(user)
    if can(role, 'upi.bank') and b.button('Bank statement', key='upi_bank_btn', type='primary', width='stretch', icon=':material/upload:'):
        _bank_dialog(user)


def render(user, role, go):
    for kind, text in st.session_state.pop('upi_msgs', []):
        ui.banner(ui.esc(text), kind)
    _reference_box()
    c, text = bank_screen.banner()
    ui.banner(text, 'warn' if c['old'] else 'none')
    if c['total']:
        with st.expander(f"See the bank master ({c['total']:,} credits) and download it"):
            bank_screen.table(role, 'upi_nr_bank')
    drafts = upi.drafts()
    if not drafts:
        _start_box(user, role, c)
        return
    ids = [d['id'] for d in drafts]
    cur = st.session_state.get('upi_run')
    rid = ids[0] if len(ids) == 1 else st.selectbox(f'Drafts ({len(ids)})', ids, index=ids.index(cur) if cur in ids else 0,
                                                    format_func=lambda i: f'{upi.run_label(upi.get_run(i))} · {i}')
    st.session_state.upi_run = rid
    run = upi.get_run(rid)
    if run.get('comment'):
        ui.banner(f"<b>Sent back:</b> {ui.esc(run['comment'])}", 'warn')
    refs = upi.latest_refs()
    ready_refs = all(refs.get(f'due_{p}') for p in upi.PRODUCTS) and refs['lms']
    shots_n = len(upi.run_screenshots(run))
    done = [True, bool(ready_refs), bool(shots_n), bool(run.get('rows')),
            bool(run.get('rows') and not (run['summary'] or {}).get('Exceptions'))]
    reached = next((i for i, d in enumerate(done) if not d), len(done))     # steps are ticked only in order
    ui.progress_line(upi.run_label(run), STEPS, reached)
    _bank_box(run, user, role)
    _whatsapp_box(run, user, role, shots_n)
    if not can(role, 'upi.run.create'):
        if not run.get('rows'):
            st.caption('Operations matches this result next.')
        return
    _match_box(run, user, bool(ready_refs))
    if run.get('rows'):
        _review(run, user)
        _send_box(run, user, role)
    _delete(run, user, role)


def _window(run):
    """Screenshots from one day before to one day after the bank credits."""
    a = datetime.strptime(run['period_from'], '%Y-%m-%d') - timedelta(days=1)
    b = datetime.strptime(run['period_to'], '%Y-%m-%d') + timedelta(days=1)
    return a.strftime('%Y-%m-%d'), b.strftime('%Y-%m-%d')


# ------------------------------------------------------------------ reference files
def _reference_box():
    refs = upi.latest_refs()
    parts = []
    for p in upi.PRODUCTS:
        r = refs.get(f'due_{p}')
        parts.append(f"{p} Due Report: <b>{ui.esc(when(r['at']))}</b> ({r['n_rows']:,} loans)" if r else f'{p} Due Report: <b>missing</b>')
    lms = refs['lms']
    if lms:
        last = max(x['period_to'] for x in lms)
        parts.append(f'LMS: {len(lms)} report(s), entries up to <b>{dmy(last)}</b>')
    else:
        parts.append('LMS report: <b>missing</b>')
    ui.banner(' · '.join(parts), 'none' if all(r for r in (refs.get('due_SBL'), refs.get('due_SGL'), lms)) else 'warn')


@st.dialog('Upload a Due Report or LMS report', width='large')
def _ref_dialog(user):
    ui.hint('Detailed Due Reports: the SBL file ends in <b>_BL</b>, the SGL file in <b>_VL</b> (upload both, monthly or when they change). '
            'LMS collection report: the latest one, daily.')
    n = st.session_state.get('upi_ref_n', 0)
    files = st.file_uploader('Files', type=['xlsx', 'xls', 'xlsb'], accept_multiple_files=True, key=f'upi_ref_{n}',
                             label_visibility='collapsed') or []
    kinds = {}
    for i, f in enumerate(files):
        guess = upi.product_of_due(f.name)
        options = ['SBL Due Report', 'SGL Due Report', 'LMS collection report']
        idx = 0 if guess == 'SBL' else 1 if guess == 'SGL' else 2 if 'COLLECTION' in f.name.upper() else None
        c1, c2 = st.columns([3, 2], vertical_alignment='center')
        c1.markdown(ui.esc(f.name))
        kinds[f.name] = c2.selectbox('Type', options, index=idx, key=f'upi_refk_{n}_{i}', label_visibility='collapsed',
                                     placeholder='What is this file?')
    if not st.button('Upload', type='primary', disabled=not files or None in kinds.values(), width='stretch'):
        return
    msgs = []
    with ui.Working('Reading the files', total=len(files)) as w:
        for f in files:
            w.next(f.name)
            k = kinds[f.name]
            try:
                msgs.append(('good', upi.upload_ref(save_upload(f), f.name, 'lms' if k.startswith('LMS') else 'due', user,
                                                    product=k[:3] if 'Due' in k else '')))
            except upi.UpiError as e:
                msgs.append(('bad', f'{f.name}: {e}'))
            except Exception:
                msgs.append(('bad', f'{f.name}: this file could not be read. Upload it exactly as downloaded.'))
        w.done('Files read.' if all(m[0] == 'good' for m in msgs) else 'Some files were not read. See the page.', toast=False)
    st.session_state.upi_msgs = msgs
    st.session_state.upi_ref_n = n + 1
    st.rerun()


# ------------------------------------------------------------------ bank statement
def _start_box(user, role, c):
    with st.container(border=True):
        st.markdown('**Start a reconciliation**')
        if not c['open']:
            st.caption('No open credits. Upload the latest bank statement (top right): its new credits are added to the bank master.')
            return
        st.caption(f"The run takes every open credit of the bank master: {c['open']:,} now"
                   + (f", {c['carried']:,} of them exceptions carried forward from earlier runs" if c['carried'] else '')
                   + '. Each run gets its own ID. Only one run can be a draft at a time.')
        if can(role, 'upi.run.create'):
            if st.button(f"Start reconciliation ({c['open']:,} open credits)", type='primary', key='upi_start'):
                act('Starting the run', lambda: _start(user))
        else:
            st.caption('Operations starts the run.')


def _start(user):
    rid = upi.start_run(user)
    st.session_state.upi_run = rid
    return f'Run {rid} started: {upi.run_label(upi.get_run(rid))}.'


@st.dialog('Upload a bank statement', width='large')
def _bank_dialog(user):
    ui.hint('Upload the statement exactly as downloaded from the bank. Its credits are added to the <b>bank master</b>; '
            'credits already there (an overlapping file) are skipped, so nothing is counted twice. UPI credits are matched, '
            'the others (YESF, NACH, PayU, login fees) are listed only.')
    n = st.session_state.get('upi_bank_n', 0)
    bank = st.radio('Bank account', upi.BANKS, horizontal=True, key=f'upi_bank_k_{n}')
    f = st.file_uploader('Statement', type=['xlsx', 'xls', 'xlsb', 'csv'], key=f'upi_bank_f_{n}', label_visibility='collapsed')
    if not st.button('Upload and add to the bank master', type='primary', disabled=f is None, width='stretch'):
        return
    with ui.Working(f'Reading the {bank} statement') as w:
        try:
            got = upi.upload_bank(save_upload(f), f.name, bank, user)
            text = (f"{f.name}: {got['in_file']:,} credits in the file ({dmy(got['first'])} to {dmy(got['last'])}) → "
                    f"{got['new']:,} new added to the bank master ({got['new_upi']:,} UPI), {got['already']:,} were already there.")
            w.done(text, toast=False)
            st.session_state.upi_msgs = [('good', text)]
        except upi.UpiError as e:
            w.failed('Not uploaded')
            st.session_state.upi_msgs = [('bad', str(e))]
    st.session_state.upi_bank_n = n + 1
    st.rerun()


def _bank_box(run, user, role):
    with st.container(border=True):
        sm = run.get('summary') or {}
        st.markdown(f"**1 · Bank credits · run {run['id']}**")
        n, carried = sm.get('Credits in this run', len(run.get('ckeys') or [])), sm.get('Carried forward', 0)
        st.caption(f"{n:,} credits from the bank master ({period_text(run)})" + (f", {carried:,} carried forward from earlier runs" if carried else '')
                   + (f", {sm['Old exceptions']:,} exception(s) older than {upi.OLD_DAYS} days" if sm.get('Old exceptions') else '')
                   + '. Statements uploaded after this run started go to the next run.')
        for f in upi.bank_files(run['id']):
            st.markdown(f"{ui.esc(f['bank'])} · {ui.esc(f['file'])} · {dmy(f['period_from'])} to {dmy(f['period_to'])} · "
                        f"uploaded by {ui.esc(who(f['by_user']))} {when(f['at'])}")


# ------------------------------------------------------------------ WhatsApp payments
def _whatsapp_box(run, user, role, shots_n):
    a, b = _window(run)
    with st.container(border=True):
        st.markdown('**2 · WhatsApp payments**')
        st.caption(f'Screenshots for the credits from {dmy(a)} to {dmy(b)}: **{shots_n}** saved (screenshots posted '
                   f'up to {upi.LATE_DAYS} days later count too, if they show a payment in this period).')
        late = min(datetime.now(), datetime.strptime(b, '%Y-%m-%d') + timedelta(days=upi.LATE_DAYS))
        if not can(role, 'upi.whatsapp'):
            return
        c1, c2, c3 = st.columns([2, 2, 2], vertical_alignment='bottom')
        d1 = c1.date_input('From', value=datetime.strptime(a, '%Y-%m-%d'), format='DD-MM-YYYY', key='upi_wa_from')
        d2 = c2.date_input('To', value=max(late, datetime.strptime(b, '%Y-%m-%d')), format='DD-MM-YYYY', key='upi_wa_to')
        if c3.button('Download WhatsApp payments', type='primary', width='stretch', disabled=upi.whatsapp.busy(), key='upi_wa_go'):
            try:
                upi.whatsapp.start_download(d1.strftime('%Y-%m-%d'), d2.strftime('%Y-%m-%d'), user)
                st.session_state.upi_wa_watch = True
                st.rerun()
            except upi.UpiError as e:
                st.error(str(e))
        _job_progress('download')
        last = upi.whatsapp.last_job('download')
        if last and not upi.whatsapp.busy():
            st.caption(f"Last download: {when(last['finished_at'] or last['at'])} by {who(last['by_user'])} · {last['text']}")
        if shots_n:
            with st.expander(f'See the {shots_n} screenshots: what OCR read, the LAN sent, and (after Match) the bank credit'):
                shot_gallery(run, 'wa')
        zkey = f"upi_zip_{st.session_state.get('upi_zip_n', 0)}"
        with st.expander('WhatsApp not working? Upload the group\'s chat export (ZIP)', expanded=bool(st.session_state.get(zkey))):
            st.caption('In WhatsApp on the phone: open the group → ⋮ → More → Export chat → Include media. Upload the ZIP here.')
            z = st.file_uploader('Chat ZIP', type=['zip'], key=zkey, label_visibility='collapsed')
            if z and st.button('Read the ZIP', key='upi_zip_go'):
                st.session_state.upi_zip_n = st.session_state.get('upi_zip_n', 0) + 1
                act('Reading the chat and its screenshots', lambda: _zip(z, user))


def _zip(z, user):
    got = upi.whatsapp.import_zip(save_upload(z), '', user)
    return f"Chat read: {got['messages']} messages, {got['new_screenshots']} new screenshots."


@st.fragment(run_every=2)
def _job_progress(kind):
    """While the WhatsApp bot works in the background: its progress; when it ends, its result (then the page reloads)."""
    s = upi.whatsapp.state()
    if s['kind'] != kind or not st.session_state.get('upi_wa_watch'):
        return
    if s['status'] == 'running':
        st.info(f"{s['text']} ({int(time.time() - s['at'])} s)")
    else:
        st.session_state.upi_wa_watch = False
        if s['status'] == 'done':
            r = s['result'] or {}
            st.session_state.upi_msgs = [('good', f"WhatsApp payments downloaded: {r.get('messages', 0)} messages, "
                                                  f"{r.get('new_screenshots', 0)} new screenshots read.")]
        else:
            st.session_state.upi_msgs = [('bad', s['text'])]
        st.rerun(scope='app')


# ------------------------------------------------------------------ match
def _match_box(run, user, ready_refs):
    with st.container(border=True):
        st.markdown('**3 · Match**')
        if run.get('matched_at'):
            st.caption(f"Matched {when(run['matched_at'])} by {who(run.get('matched_by'))}. Match again after new screenshots, "
                       'a new LMS report or a new Due Report: the LANs you chose are kept.')
        if not ready_refs:
            st.caption('Upload both Due Reports and the latest LMS report first (top right).')
        if st.button('Match again' if run.get('matched_at') else 'Match', type='secondary' if run.get('matched_at') else 'primary',
                     disabled=not ready_refs, key='upi_match'):
            with ui.Working('Matching') as w:
                try:
                    sm = upi.match(run['id'], user, step=w.step)
                    text = (f"Matched: {sm['Ready to upload']} ready to upload ({inr(sm['Amount ready (₹)'])}), "
                            f"{sm['Already in LMS']} already in LMS, {sm['Exceptions']} exceptions.")
                    w.done(text, toast=False)
                    st.session_state.upi_msgs = [('good', text)]
                    st.rerun()
                except upi.UpiError as e:
                    w.failed('Not matched')
                    st.error(str(e))


# ------------------------------------------------------------------ review and fix
TABS = [('Exceptions', [upi.Status.EXCEPTION]), ('Ready to upload', [upi.Status.READY]),
        ('Already in LMS', [upi.Status.IN_LMS, upi.Status.UPLOADED]), ('Left out', [upi.Status.LEFT_OUT]),
        ('Not UPI', [upi.Status.NOT_UPI])]


def _table(rows):
    return pd.DataFrame([{'Row': r['n'], 'Date': dmy(r['date']), 'Time': r['time'], 'Amount': inr(r['amount']), 'UTR': r['utr'],
                          'LAN': r['lan'], 'Customer': r['customer'], 'Why / how': r['note'] or r['how'],
                          'Screenshot': '✓' if r['shot'] else ''} for r in rows])


def _review(run, user):
    rows = run['rows']
    summary_cards(run['summary'])
    with st.container(border=True):
        st.markdown('**4 · Check and fix**')
        names = [f'{t} ({sum(1 for r in rows if r["status"] in sts)})' for t, sts in TABS] + ['Screenshots']
        tab = st.segmented_control('Show', names, default=names[0], key='upi_tab', label_visibility='collapsed') or names[0]
        if tab == 'Screenshots':
            _shots(run)
            return
        sts = TABS[names.index(tab)][1]
        part = [r for r in rows if r['status'] in sts]
        if not part:
            st.caption('None.')
            return
        if sts == [upi.Status.EXCEPTION]:
            _fix(run, part, user)
        else:
            searchable_table(_table(part), key='upi_tbl_' + tab, placeholder='Search by UTR, LAN, amount or name')


def _fix(run, part, user):
    ui.hint('Click a row to see its screenshot and the possible LANs. Choose the right LAN, or leave the credit out with a reason. '
            'The portal remembers your choice for this payer.')
    pick = ui.clickable_table([{'Row': r['n'], 'Date': dmy(r['date']), 'Amount': inr(r['amount']), 'UTR': r['utr'],
                                'Why': r['note'], 'Best guess': (r['suggestions'][0]['lan'] if r['suggestions'] else '')}
                               for r in part], 'upi_exc', widths={'Why': 'large'})
    if pick is not None:
        st.session_state.upi_exc_row = part[pick]['n']
    n = st.session_state.get('upi_exc_row')
    r = next((x for x in part if x['n'] == n), None)
    if not r:
        return
    with st.container(border=True):
        st.markdown(f"**Row {r['n']} · {inr(r['amount'])} · {dmy(r['date'])} {r['time']} · UTR {r['utr']}**")
        st.caption(f"Bank remark: {r['remark']}")
        st.markdown(f"**Why it needs you:** {ui.esc(r['note'])}", unsafe_allow_html=True)
        left, right = st.columns([1, 2])
        with left:
            if r['shot']:
                data = upi.images.load(r['shot'])
                if data:
                    st.image(data, width='stretch')
                else:
                    st.caption('Screenshot no longer kept.')
            else:
                st.caption('No screenshot for this credit.')
        with right:
            for i, s in enumerate(r['suggestions']):
                c1, c2 = st.columns([4, 1], vertical_alignment='center')
                c1.markdown(f"**{ui.esc(s['lan'])}** {ui.esc(s['name'])}" + ('' if s['valid'] else ' · <i>not in the Due Report</i>')
                            + f"<br><span style='font-size:13px'>{ui.esc(s['why'])}</span>", unsafe_allow_html=True)
                if s['valid'] and c2.button('Use', key=f"upi_use_{r['n']}_{i}", width='stretch'):
                    act('Saving', lambda lan=s['lan']: upi.decide(run['id'], r['n'], user, lan=lan))
            lan = st.text_input('Or type the LAN', key=f"upi_lan_{r['n']}", placeholder='MCL…')
            if st.button('Use this LAN', key=f"upi_lan_go_{r['n']}", disabled=not lan.strip()):
                act('Saving', lambda: upi.decide(run['id'], r['n'], user, lan=lan))
            why = st.text_input('Or leave it out: why?', key=f"upi_leave_{r['n']}", placeholder='e.g. not our customer, refund')
            if st.button('Leave out', key=f"upi_leave_go_{r['n']}", disabled=not why.strip()):
                act('Saving', lambda: upi.decide(run['id'], r['n'], user, leave=why))


def _shots(run):
    shot_gallery(run, 'rv')


SHOW = ['All', 'Matched to a bank credit', 'Not matched', 'Sent twice']


def shot_gallery(run, key):
    """Every screenshot of the run's period: the picture, what OCR read, the LAN the agent sent, and after Match the bank
    credit it belongs to, its result and its LAN (checked against the Due Report)."""
    matched = bool(run.get('rows'))
    shots = run.get('shots') if matched else upi.run_screenshots(run)
    if not shots:
        st.caption('No screenshots yet. Download the WhatsApp payments first.')
        return
    rows = {r['n']: r for r in run.get('rows') or []}
    c1, c2 = st.columns([3, 2], vertical_alignment='bottom')
    show = c1.segmented_control('Show', SHOW if matched else ['All', 'Sent twice'], default='All', key=f'upi_sg_{key}_show') or 'All'
    q = c2.text_input('Search', key=f'upi_sg_{key}_q', placeholder='UTR, amount, LAN or name')
    dup = {}
    if not matched:                         # before Match: the same picture posted again is found by its fingerprint
        seen = {}
        for s in shots:
            if s.get('sha256') in seen:
                dup[s['img_id']] = seen[s['sha256']]
            seen.setdefault(s.get('sha256'), s['img_id'])

    def state(s):
        return s.get('state') or ('Same screenshot sent again' if s['img_id'] in dup else 'Not matched yet (click Match)')

    def keep(s):
        st_ = state(s)
        if show == 'Matched to a bank credit' and not s.get('credit'):
            return False
        if show == 'Not matched' and (s.get('credit') or st_ == 'Same screenshot sent again'):
            return False
        if show == 'Sent twice' and st_ != 'Same screenshot sent again':
            return False
        if q:
            r = rows.get(s.get('credit')) or {}
            o = s.get('ocr') or {}
            hay = ' '.join(str(x) for x in (o.get('utr'), o.get('amount'), s.get('caption'), s.get('sender'), r.get('lan'),
                                            r.get('customer'), r.get('utr'))).lower()
            return q.lower() in hay
        return True
    part = [s for s in shots if keep(s)]
    st.caption(f'{len(part)} of {len(shots)} screenshots')
    per = 9
    pages = max(1, -(-len(part) // per))
    page = st.number_input('Page', 1, pages, 1, key=f'upi_sg_{key}_pg') if pages > 1 else 1
    for i in range(0, per, 3):
        cols = st.columns(3)
        for col, s in zip(cols, part[(page - 1) * per + i:(page - 1) * per + i + 3], strict=False):
            with col, st.container(border=True):
                _shot_card(s, rows.get(s.get('credit')), state(s))


def _shot_card(s, r, state):
    o = s.get('ocr') or {}
    data = upi.images.load(s['img_id'])
    try:
        if not data:
            raise ValueError
        st.image(data, width='stretch')
    except Exception:
        st.caption('Picture no longer kept.' if not data else 'Picture cannot be shown.')
    utr = o.get('utr') or ('cut off' if o.get('utr_cut') else 'not read')
    lans = sorted(set(upi.LAN_RE.findall(((s.get('caption') or '') + ' ' + (o.get('text') or '')).upper())))
    lines = [f"**OCR read:** UTR {utr} · {inr(o.get('amount'))} · {o.get('date') or '?'} {o.get('time') or ''}",
             f"**Paid to Mantra:** {'yes' if o.get('payee_ok') else 'no'} · **Successful:** {'yes' if o.get('success') else 'no'}",
             f"**Posted:** {s.get('ts', '')} by {s.get('sender', '')}",
             f"**LAN with the screenshot:** {', '.join(lans) if lans else 'none'}"]
    if r:
        lines += [f"**Bank credit:** row {r['n']} · {dmy(r['date'])} {r['time']} · {inr(r['amount'])} · UTR {r['utr']}",
                  f"**Result:** {r['status']}" + (f" · **LAN {r['lan']}**" if r.get('lan') else ''),
                  f"**Due Report:** {r['customer'] or '—'}" + (f" ({r['product']})" if r.get('product') else ''),
                  f"**Why:** {r.get('how') or r.get('note') or ''}"]
    else:
        lines.append(f"**Result:** {state}")
    st.markdown('  \n'.join(ui.esc(x).replace('**', '**') for x in lines))


# ------------------------------------------------------------------ send / delete
def _send_box(run, user, role):
    sm = run['summary'] or {}
    with st.container(border=True):
        st.markdown('**5 · Send for approval**')
        if sm.get('Exceptions'):
            st.caption(f"{sm['Exceptions']} exception(s) are still open. They go into the Exception File and are not uploaded; "
                       'after approval they go back to the bank master as open and come into the next run automatically.')
        ok = st.checkbox('I have checked the exceptions and the LANs chosen by hand.', key='upi_send_ok_' + run['id'])
        label = 'Send for approval' if upi.approval_on() else 'Create the files'
        if st.button(label, type='primary', disabled=not ok, key='upi_send'):
            act('Creating the files', lambda: (upi.send(run['id'], user), None)[1],
                f"{upi.run_label(run)} ({run['id']}) sent for approval: {sm.get('Ready to upload', 0)} credit(s), "
                f"{inr(sm.get('Amount ready (₹)', 0))}.")


def _delete(run, user, role):
    if not (can(role, 'upi.drafts.all') or user in (run.get('owner'), run.get('by_user'))):
        return
    with st.expander('Delete this draft'):
        why = st.text_input('Why is it deleted?', key='upi_del_why_' + run['id'])
        if st.button('Delete the draft', key='upi_del_' + run['id'], disabled=not why.strip()):
            act('Deleting', lambda: (upi.discard(run['id'], user, can(role, 'upi.drafts.all'), why), None)[1],
                f"Draft {run['id']} deleted.", 'none')

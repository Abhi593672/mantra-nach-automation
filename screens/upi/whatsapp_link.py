"""Administration → WhatsApp link: link the company number by QR, set the collection group(s), check the link,
and how long screenshots are kept."""
import time

import pandas as pd
import streamlit as st

import ui
from engine import db, upi

from .common import when, who


def render(user, role):
    ui.header('Administration', 'WhatsApp link', 'The company WhatsApp number the portal reads payment screenshots from. '
              'The portal only reads the collection group, when someone clicks "Download WhatsApp payments". It never sends.')
    info = upi.whatsapp.linked_info()
    err = st.session_state.pop('wa_error', None)
    if err:
        ui.banner(ui.esc(err), 'bad')
    done = st.session_state.pop('wa_done', None)
    if done:
        ui.banner(ui.esc(done), 'good')
    if not upi.images.encrypted():
        ui.banner('Screenshots are saved <b>without encryption</b>: SCREENSHOT_KEY is not set on the server. Ask DevOps to add it '
                  '(see SETUP.md).', 'warn')
    with st.container(border=True):
        st.markdown('**Status**')
        if info['linked_at'] and info['health'] != 'unlinked':
            ui.banner(f"Linked {when(info['linked_at'])} by {ui.esc(who(info['linked_by']))} · last check: "
                      f"{ui.esc(info['health'] or 'not yet')} {when(info['health_at'])}", 'good')
        elif info['linked_at']:
            ui.banner('<b>Not linked any more</b> (the phone logged the portal out, or WhatsApp ended the session). Link it again below.', 'bad')
        else:
            ui.banner('Not linked yet.', 'none')
        busy = upi.whatsapp.busy()
        linked = bool(info['linked_at']) and info['health'] != 'unlinked'
        a, b = st.columns(2)
        if linked:
            if a.button('Unlink and show a new QR', type='primary', width='stretch', disabled=busy, key='wa_relink'):
                _start(lambda: (upi.whatsapp.unlink(user), upi.whatsapp.start_link(user)))
            if b.button('Check the link now', width='stretch', disabled=busy, key='wa_check'):
                _start(lambda: upi.whatsapp.start_health(user))
            st.caption('The portal has its own WhatsApp login, separate from WhatsApp Web in your Chrome. On the phone it is listed '
                       'under Linked devices. "Unlink and show a new QR" removes the portal\'s login and shows a new QR to scan; '
                       'afterwards also log out the old device on the phone.')
        elif a.button('Link WhatsApp (show QR)', type='primary', width='stretch', disabled=busy, key='wa_link'):
            _start(lambda: upi.whatsapp.start_link(user))
        _progress()
        st.caption('To link: open WhatsApp on the company phone → ⋮ (or Settings) → Linked devices → Link a device → scan the QR '
                   'that appears here. The first time, WhatsApp copies the chat history from the phone: keep the phone online. '
                   'A QR appears only when no number is linked; to change the number, Unlink first.')
    with st.container(border=True):
        st.markdown('**Number and groups**')
        with st.form('wa_settings', border=False):
            num = st.text_input('Company WhatsApp number (for the record)', value=info['number'])
            groups = st.text_area('Collection group name(s), one per line, exactly as in WhatsApp', value='\n'.join(info['groups']), height=96)
            keep = st.number_input('Delete screenshots after (days)', min_value=7, max_value=3650, value=upi.keep_days(), step=1)
            if st.form_submit_button('Save', type='primary'):
                for k, v in (('upi_wa_number', num.strip()), ('upi_wa_groups', '\n'.join(g.strip() for g in groups.splitlines() if g.strip())),
                             ('upi_keep_days', str(int(keep)))):
                    if v != db.get_setting(k, ''):
                        db.set_setting(k, v, user)
                ui.toast_next('WhatsApp settings saved.')
                st.rerun()
        st.caption('Testing: use the test number and the test group. At go-live, change these to the company number and the real '
                   'collection group, then link again. No code changes are needed.')
    jobs = db.rows('SELECT at, kind, by_user, status, detail FROM upi.wa_jobs ORDER BY at DESC LIMIT 20')
    if jobs:
        with st.expander('Recent WhatsApp tasks'):
            st.dataframe(pd.DataFrame([{'When': when(j['at']), 'Task': j['kind'], 'By': who(j['by_user']), 'Result': j['status'],
                                        'Detail': j['detail']} for j in jobs]), hide_index=True, width='stretch')


def _start(fn):
    try:
        fn()
        st.session_state.wa_watch = True
        st.rerun()
    except upi.UpiError as e:
        st.error(str(e))


@st.fragment(run_every=2)
def _progress():
    """The QR code while linking, and the progress of a check; reloads the page when the task ends."""
    s = upi.whatsapp.state()
    if not st.session_state.get('wa_watch') or s['kind'] not in ('link', 'health'):
        return
    if s['status'] == 'running':
        st.info(f"{s['text']} ({int(time.time() - s['at'])} s)")
        if s['kind'] == 'link' and s.get('qr'):
            st.image(s['qr'], width=264)
        return
    st.session_state.wa_watch = False
    if s['status'] == 'done':
        st.session_state.wa_done = str(s['result'])
    else:
        st.session_state.wa_error = s['text']
    st.rerun(scope='app')

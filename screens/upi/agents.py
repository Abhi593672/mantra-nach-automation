"""Agent list: which Collection Executive (as in the Due Report) each WhatsApp sender is."""
import pandas as pd
import streamlit as st

import ui
from engine import upi

from .common import act, can, save_upload, who


def render(user, role, go):
    ui.hint('A screenshot sent by an agent counts a little towards that agent\'s own loans (Due Report "Collection Executive"). '
            'Enter each agent\'s WhatsApp number, or the name exactly as WhatsApp shows it.')
    rows = upi.agents.rows()
    if rows:
        st.dataframe(pd.DataFrame([{'WhatsApp number / name': r['phone'], 'Agent': r['name'], 'Collection Executive': r['executive'],
                                    'Saved by': who(r['by_user']), 'Saved': r['at']} for r in rows]), hide_index=True, width='stretch')
    else:
        st.caption('No agents yet.')
    if not can(role, 'upi.agents.edit'):
        return
    with st.container(border=True):
        st.markdown('**Add or change an agent**')
        with st.form('upi_agent', border=False, clear_on_submit=True):
            c1, c2, c3 = st.columns(3)
            ph = c1.text_input('WhatsApp number')
            nm = c2.text_input('Agent name')
            ex = c3.text_input('Collection Executive (as in the Due Report)')
            if st.form_submit_button('Save', type='primary'):
                act('Saving', lambda: upi.agents.save(ph, nm, ex, user))
    with st.container(border=True):
        st.markdown('**Or upload a list**')
        st.caption('Excel with columns "WhatsApp number", "Name" (optional) and "Collection Executive".')
        f = st.file_uploader('Agent list', type=['xlsx'], key='upi_agents_file', label_visibility='collapsed')
        if f and st.button('Upload the list'):
            act('Reading the list', lambda: upi.agents.import_file(save_upload(f), user))
    if rows:
        with st.expander('Remove an agent'):
            k = st.selectbox('Agent', [r['phone'] for r in rows], format_func=lambda p: next(f"{r['name'] or p} · {r['executive']}" for r in rows if r['phone'] == p))
            if st.button('Remove'):
                act('Removing', lambda: upi.agents.delete(k, user))

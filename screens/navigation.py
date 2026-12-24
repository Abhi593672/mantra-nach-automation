"""The menu: which pages exist, their labels, and who may open them (permissions are in engine/access.py)."""
import streamlit as st

from engine import access, db

GROUPS = [
    ('Overview', [('home', 'Dashboard')]),
    ('ICICI NACH upload', [('NACH · Home', 'NACH home'), ('NACH · Runs', 'All results'), ('NACH · New Run', 'Upload ICICI file'),
                           ('NACH · Approvals', 'Approvals'), ('NACH · Master Upload', 'LAN master')]),
    ('UPI reconciliation', [('Daily Session', "Today's session"), ('WhatsApp Download', 'WhatsApp payments'), ('Downloaded Payments', 'Screenshots & OCR'),
                            ('Start Matching', 'Start matching'), ('Results', 'Results'), ('Reports', 'Output files'), ('Session History', 'Session history')]),
    ('Administration', [('Admin · Members', 'Members'), ('Admin · Roles', 'Roles & permissions'), ('Admin · Settings', 'Settings'),
                        ('Admin · Log', 'Activity log'), ('Admin · Failed UPI', 'Failed UPI runs')]),
]
# pages of the earlier 7-screen NACH layout (saved sign-ins, old links) open their new place
OLD_PAGES = {'NACH · Dashboard': 'NACH · Home', 'NACH · Output Files': 'NACH · Runs', 'NACH · Processing History': 'NACH · Runs',
             'NACH · ICICI File Upload': 'NACH · New Run', 'NACH · Review': 'NACH · New Run'}
LABEL = {pid: lbl for _, items in GROUPS for pid, lbl in items}
ICONS = {   # Material icons shown before each menu item (and alone when the menu is folded)
    'home': 'space_dashboard', 'NACH · Home': 'grid_view', 'NACH · Runs': 'list_alt', 'NACH · New Run': 'upload_file',
    'NACH · Approvals': 'fact_check', 'NACH · Master Upload': 'database',
    'Daily Session': 'today', 'WhatsApp Download': 'chat', 'Downloaded Payments': 'image_search', 'Start Matching': 'join_inner',
    'Results': 'checklist', 'Reports': 'description', 'Session History': 'history',
    'Admin · Members': 'group', 'Admin · Roles': 'admin_panel_settings', 'Admin · Settings': 'settings',
    'Admin · Log': 'receipt_long', 'Admin · Failed UPI': 'error',
}
UPI_PAGES = {pid for title, items in GROUPS if title == 'UPI reconciliation' for pid, _ in items} | {'Admin · Failed UPI'}
ADMIN_PAGES = [pid for title, items in GROUPS if title == 'Administration' for pid, _ in items]


def upi_on():
    """UPI reconciliation is hidden until Admin switches it on (Settings)."""
    return db.get_setting('show_upi', 'off') == 'on'


def can_view(role, pid):
    pid = OLD_PAGES.get(pid, pid)
    if pid == 'Admin':      # the older single Admin page: open if any Administration page can be
        return any(can_view(role, p) for p in ADMIN_PAGES)
    if pid in UPI_PAGES and not upi_on():
        return False
    return access.can_open(role, pid)


def go(pid):
    st.session_state.page = pid
    for k in ('adm_view', 'adm_member', 'adm_role'):   # a page opened from the menu starts at its list
        st.session_state.pop(k, None)

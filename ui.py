"""Mantra Capital look for the Collection Portal (Streamlit): colours, cards, pills, headers, step bar."""
import html
import os

import streamlit as st

# Mantra Capital brand colours (Brand Guidelines, April 2024)
MONSOON, RASPBERRY, DARK_GREEN, WATER, WARM_GREY, TEXT = '#006668', '#ED145B', '#2B5B53', '#E7F0EB', '#E5E7DF', '#333333'
TEAL = MONSOON   # older name, kept for other screens
PINK = RASPBERRY
# Status colours. Good / info / neutral use brand colours. Warnings keep one amber, a deliberate functional
# exception so alerts stand out; problems use Raspberry text. Every status also has words, never colour alone.
TAGS = {'good': (WATER, DARK_GREEN), 'warn': ('#FFF4DB', '#6B4500'), 'bad': ('#FFFFFF', RASPBERRY),
        'info': (WATER, MONSOON), 'none': (WARM_GREY, TEXT)}
ROOT = os.path.dirname(os.path.abspath(__file__))
LOGO = os.path.join(ROOT, 'engine', 'logo.png')   # kept for older code; the portal shows the white logo below

CSS = """
<style>
.stApp {background:#E7F0EB; color:#333333;}
#MainMenu, footer, [data-testid="stMainMenu"], [data-testid="stToolbarActions"], [data-testid="stAppDeployButton"], [data-testid="stDecoration"] {display:none;}
/* keep Streamlit's top bar (it holds the button that opens a closed menu) but make it invisible */
header[data-testid="stHeader"] {background:transparent; height:3rem;}
[data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapsedControl"] button {background:#006668 !important; color:#FFFFFF !important; border-radius:8px;}
[data-testid="stExpandSidebarButton"] *, [data-testid="stSidebarCollapsedControl"] * {fill:#FFFFFF !important; color:#FFFFFF !important;}
/* spacing follows the Mantra design system: 4 / 8 / 16 / 24 / 40 px. Streamlit puts 16px between blocks. */
/* SPACING (Mantra design system): 4 tight pair · 8 parts of one item · 16 items in one group · 24 between groups · 40 page edge.
   Things that belong together sit closer than things that do not (Gestalt proximity); every box has equal padding
   on all four sides (common region). The page itself has 40px on all four sides. */
.block-container {padding:40px !important; max-width:none;}
/* Streamlit's invisible top bar must not swallow clicks on links near the top of the page (e.g. "← Back to members") */
[data-testid="stHeader"] {pointer-events:none; background:transparent;}
[data-testid="stHeader"] [data-testid="stToolbar"] {pointer-events:none;}
[data-testid="stHeader"] button, [data-testid="stHeader"] a {pointer-events:auto;}
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] {gap:24px;}
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > [data-testid="stHorizontalBlock"],
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {column-gap:24px; flex-wrap:nowrap;}
/* the page-wide style block takes no space, so the first line of every page sits exactly 40px from the top */
[data-testid="stElementContainer"]:has(> [data-testid="stMarkdown"] style), [data-testid="stElementContainer"]:has(style.mc-css) {position:absolute !important; width:0; height:0; overflow:hidden;}
section[data-testid="stSidebar"] {background:#006668;}
section[data-testid="stSidebar"] * {color:#FFFFFF;}
section[data-testid="stSidebar"] .navgap {border-top:1px solid rgba(255,255,255,.22); margin:12px 10px;}
section[data-testid="stSidebar"] .mc-user {display:flex; gap:12px; align-items:center; margin:8px 10px 0; color:#FFFFFF;}
section[data-testid="stSidebar"] .mc-user .av {width:36px; height:36px; border-radius:18px; background:#FFFFFF; color:#006668; font-weight:600;
  font-size:14px; display:flex; align-items:center; justify-content:center; flex:none;}
section[data-testid="stSidebar"] .mc-user .nm {font-size:14px; font-weight:600; line-height:18px; color:#FFFFFF;}
section[data-testid="stSidebar"] .mc-user .rl {font-size:12px; line-height:16px; color:#FFFFFF; opacity:.85;}
/* (i): hover or keyboard focus shows the explanation */
.mc-info {display:inline-flex; align-items:center; justify-content:center; width:18px; height:18px; border-radius:9px; border:1.5px solid #006668;
  color:#006668; font-size:12px; font-weight:600; font-style:normal; margin-left:8px; position:relative; cursor:help; vertical-align:middle;}
.mc-info:hover::after, .mc-info:focus::after {content:attr(data-tip); position:absolute; left:0; top:26px; z-index:20; width:max-content; max-width:420px;
  background:#2B5B53; color:#FFFFFF; font-size:13px; font-weight:400; line-height:18px; padding:8px 12px; border-radius:6px; white-space:normal;}
.mc-hint {display:flex; gap:8px; align-items:flex-start; color:#333333; font-size:13px; line-height:18px; margin-bottom:16px !important;}
.mc-i, [data-testid="stMain"] [data-testid="stCaptionContainer"]::before {display:inline-flex; align-items:center; justify-content:center; flex:none;
  width:15px; height:15px; border-radius:8px; border:1.2px solid #6b7280; color:#6b7280; font-size:10px; font-weight:600; margin-top:1px;}
[data-testid="stMain"] [data-testid="stCaptionContainer"] {display:flex; gap:8px; align-items:flex-start;}
[data-testid="stMain"] [data-testid="stCaptionContainer"]::before {content:"i";}
/* filters that sit straight on the page (not in a box) get white fields so they stand out from the page colour */
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] [data-baseweb="input"],
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] [data-baseweb="select"] > div,
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > [data-testid="stHorizontalBlock"] [data-baseweb="input"],
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > [data-testid="stHorizontalBlock"] [data-baseweb="select"] > div
  {background:#FFFFFF !important; border:1px solid #E5E7DF !important;}
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] input,
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > [data-testid="stHorizontalBlock"] input {background:#FFFFFF !important;}
/* one icon family everywhere: thin-line Material Symbols, the same size */
[data-testid="stIconMaterial"] {font-variation-settings:"wght" 300, "FILL" 0; font-weight:300;}

section[data-testid="stSidebar"] .stButton button {width:100%; justify-content:flex-start; text-align:left; background:transparent; border:0; color:#FFFFFF; font-size:14px; font-weight:400; padding:6px 10px; min-height:36px;}
section[data-testid="stSidebar"] .stButton button div, section[data-testid="stSidebar"] .stButton button p {justify-content:flex-start; text-align:left; width:100%;}
section[data-testid="stSidebar"] .stButton {margin-bottom:-14px;}
section[data-testid="stSidebar"] [data-testid="stSidebarHeader"] {display:none;}   /* our own button (.st-key-nav_toggle) folds the menu to icons */
.st-key-nav_toggle button {justify-content:center !important; width:38px !important; min-height:38px; padding:0 !important; background:transparent !important; border:1px solid rgba(255,255,255,.35) !important;}
.st-key-nav_toggle button p {display:none;}
.st-key-fp_back button p {display:none;}
.st-key-fp_back button {padding:0 !important; min-height:0;}
section[data-testid="stSidebar"] .stButton button [data-testid="stIconMaterial"] {font-size:20px; margin-right:4px;}
section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {padding:40px 10px !important;}   /* + the 30px Streamlit already gives = 40px */
section[data-testid="stSidebar"] .stButton button:hover {background:rgba(255,255,255,.12); color:#FFFFFF;}
section[data-testid="stSidebar"] .stButton button[kind="primary"] {background:#FFFFFF; color:#006668; font-weight:600;}
section[data-testid="stSidebar"] .stButton button[kind="primary"] p {color:#006668;}
section[data-testid="stSidebar"] .stButton button[kind="primary"] [data-testid="stIconMaterial"] {color:#006668 !important;}
section[data-testid="stSidebar"] .sidefoot {font-size:12px; line-height:1.6; color:#FFFFFF !important; margin:24px 10px 0;}
.stButton>button[kind="primary"], .stDownloadButton>button[kind="primary"], .stFormSubmitButton>button {background:#006668; border-color:#006668; color:#FFFFFF;}
.stButton>button[kind="primary"]:hover, .stDownloadButton>button[kind="primary"]:hover, .stFormSubmitButton>button:hover {background:#2B5B53; border-color:#2B5B53; color:#FFFFFF;}
.stButton>button, .stDownloadButton>button {border-radius:10px; min-height:42px; font-weight:600;}
/* small text links (Forgot password?, Back to sign in, All runs →): Mantra green, like the links on Google's sign-in page */
[data-testid="stMain"] [data-testid="stBaseButton-tertiary"], [role="dialog"] [data-testid="stBaseButton-tertiary"] {color:#006668 !important; font-weight:600; min-height:0; padding:4px 0;}
[data-testid="stMain"] [data-testid="stBaseButton-tertiary"] p, [role="dialog"] [data-testid="stBaseButton-tertiary"] p {color:#006668 !important; font-weight:600;}
[data-testid="stMain"] [data-testid="stBaseButton-tertiary"]:hover, [data-testid="stMain"] [data-testid="stBaseButton-tertiary"]:hover p {color:#2B5B53 !important; text-decoration:underline;}
/* boxes: white, Warm Grey border, the same padding everywhere (st.container(border=True), expanders, forms) */
[data-testid="stMain"] [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"] {background:#FFFFFF; border-color:#E5E7DF !important; border-radius:10px; padding:24px !important;}
[data-testid="stMain"] [data-testid="stExpander"] details {background:#FFFFFF; border-color:#E5E7DF; border-radius:10px;}
[data-testid="stMain"] [data-testid="stForm"] {background:#FFFFFF; border-color:#E5E7DF; border-radius:10px; padding:24px;}
/* a form that already sits inside a box or a fold-out is part of that group: no second border (one box per group) */
[data-testid="stMain"] [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"] [data-testid="stForm"], [data-testid="stMain"] [data-testid="stExpander"] [data-testid="stForm"] {border:0; padding:0; background:transparent;}
/* headings start flush with their box or column, so the padding above them is exactly the box padding */
[data-testid="stMain"] [data-testid="stHeading"] h2, [data-testid="stMain"] [data-testid="stHeading"] h3 {padding-top:0;}
.mc-kicker {font-size:13px; font-weight:600; color:#ED145B;}
/* Streamlit pulls every markdown block up by 16px (margin-bottom:-16px); our blocks give it back so the
   normal 16px gap between blocks holds. The page header gets 8px more (24px, a section gap). */
.mc-head {margin-bottom:16px;}   /* + the 24px between groups, less Streamlit's -16px = 24px under the header */
/* the hidden "stay signed in" helper takes no space, so the first page after sign-in starts at the same height */
.st-key-mc_login_keeper {position:absolute !important; width:0; height:0; overflow:hidden;}
.mc-cards, .mc-banner, .mc-steps, .mc-flow, .mc-tl {margin-bottom:16px !important;}
.mc-title {font-size:26px; font-weight:600; line-height:1.25; margin:0 0 8px; color:#006668;}
.mc-sub {color:#333333; font-size:14px; font-weight:400; line-height:1.55; margin:0; max-width:780px;}
.mc-cards {display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:16px; margin:0;}
.mc-card {background:#FFFFFF; border:1px solid #E5E7DF; border-radius:10px; padding:16px;}
.mc-card .l {font-size:12px; color:#333333;} .mc-card .v {font-size:22px; font-weight:600; margin-top:8px;} .mc-card .s {font-size:12px; color:#333333; margin-top:4px;}
.mc-pill {display:inline-block; font-size:12px; font-weight:600; border-radius:20px; padding:4px 10px;}
.mc-banner {border-radius:10px; padding:12px 16px; min-height:42px; box-sizing:border-box; font-size:14px; line-height:1.5; margin:0;}
.mc-steps {display:flex; flex-wrap:wrap; gap:8px; align-items:center; background:#FFFFFF; border:1px solid #E5E7DF; border-radius:10px; padding:16px; margin:0;}
.mc-steps .st {display:inline-flex; align-items:center; gap:8px; font-size:12px; font-weight:600;}
.mc-steps .dot {width:20px; height:20px; border-radius:10px; display:inline-flex; align-items:center; justify-content:center; font-size:11px;}
.mc-flow {display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:16px;}
.mc-flow div {background:#E7F0EB; border-radius:10px; padding:16px; font-size:13px; line-height:1.5; color:#333333;}
.mc-flow b {color:#006668;}
.mc-login-left {background:#006668; color:#FFFFFF; border-radius:16px; padding:40px; min-height:calc(100vh - 80px);
  display:flex; flex-direction:column; align-items:center; justify-content:center; gap:16px; text-align:center;}
.mc-login-left .mc-logo img {height:56px !important;}
.mc-login-left .name {color:#FFFFFF; font-size:17px; font-weight:600; line-height:24px;}
/* sign-in form: a comfortable width in the middle of its half, 48px fields and button (easy to click) */
[data-testid="stMain"] .st-key-mc_login_right {max-width:560px; width:100%; margin:0 auto; background:transparent !important; border:0 !important; padding:0 !important;}
[data-testid="stMain"] .st-key-mc_login_right [data-testid="stForm"] {background:#FFFFFF !important; border:1px solid #E5E7DF !important; border-radius:10px; padding:24px !important;}
.st-key-mc_login_right [data-testid="stTextInputRootElement"], .st-key-mc_login_right [data-baseweb="input"] {height:48px; border-radius:10px;}
.st-key-mc_login_right .stFormSubmitButton>button {min-height:48px; border-radius:10px;}
.mc-logo {display:inline-block; padding:8px 0;}
.mc-tl {list-style:none; margin:0; padding:0;}
.mc-tl li {position:relative; padding:0 0 16px 24px; font-size:14px; line-height:1.45; color:#333333;}
.mc-tl li:before {content:''; position:absolute; left:4px; top:5px; width:10px; height:10px; border-radius:5px; background:#006668;}
.mc-tl li:after {content:''; position:absolute; left:8px; top:17px; bottom:0; width:2px; background:#E5E7DF;}
.mc-tl li:last-child:after {display:none;}
.mc-tl li.next:before {background:#FFFFFF; border:2px solid #ED145B; width:6px; height:6px;}
.mc-tl .t {color:#333333; font-size:12px;}
</style>
"""


def setup():
    st.markdown(CSS, unsafe_allow_html=True)


def logo_html(height=36):
    """The white Mantra Capital logo. The brand guidelines allow it only on Mantra Monsoon (#006668), black or a photo,
    with no box behind it; the sidebar and the sign-in panel are Mantra Monsoon."""
    try:
        from engine.logo_data import LOGO_WHITE_PNG_B64 as b64
    except ImportError:
        return f'<b style="color:#FFFFFF;font-size:{int(height * 0.6)}px">Mantra Capital</b>'
    return f'<img src="data:image/png;base64,{b64}" alt="Mantra Capital" style="height:{height}px;display:block">'


def esc(x):
    return html.escape('' if x is None else str(x))


def info(text):
    """An (i) icon that shows text when hovered (longer explanations, so pages stay calm)."""
    return f'<span class="mc-info" tabindex="0" data-tip="{esc(text)}" aria-label="{esc(text)}">i</span>'


def hint(text):
    """Short guidance needed at the moment of acting: shown, with an (i) in front. text may hold simple HTML."""
    st.markdown(f'<div class="mc-hint"><span class="mc-i">i</span><span>{text}</span></div>', unsafe_allow_html=True)


def header(kicker, title, sub=''):
    """Page title; the explanation (sub) sits behind an (i) beside it. kicker is no longer shown."""
    st.markdown(f'<div class="mc-head"><div class="mc-title">{esc(title)}{info(sub) if sub else ""}</div></div>',
                unsafe_allow_html=True)


MINI_NAV_CSS = """<style>
section[data-testid="stSidebar"], section[data-testid="stSidebar"] > div {width:88px !important; min-width:88px !important; max-width:88px !important;}
section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {padding:40px 0 !important;}
section[data-testid="stSidebar"] .mc-user .tx, section[data-testid="stSidebar"] .mc-logo,
section[data-testid="stSidebar"] [data-testid="stSelectbox"] {display:none !important;}
section[data-testid="stSidebar"] .stButton button {justify-content:center !important; padding:6px 0 !important; width:48px !important; margin:0 auto;}
section[data-testid="stSidebar"] .stButton, section[data-testid="stSidebar"] [data-testid="stTooltipHoverTarget"] {display:flex; justify-content:center !important;}
section[data-testid="stSidebar"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child {display:none;}
section[data-testid="stSidebar"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {width:100% !important; flex:1 1 100% !important;}
section[data-testid="stSidebar"] .stButton button p {display:none;}
section[data-testid="stSidebar"] .mc-user {justify-content:center; margin:8px 0 0;}
section[data-testid="stSidebar"] .navgap {margin:12px 16px;}
section[data-testid="stSidebar"] .stButton button [data-testid="stIconMaterial"] {margin:0 !important;}
section[data-testid="stSidebar"] [data-testid="stHorizontalBlock"] {justify-content:center;}
[data-testid="stSidebarResizer"] {display:none;}
</style>"""


def cards(items):
    """items: list of (label, value, sub, kind) — kind '' | 'warn' | 'bad' | 'hi'."""
    out = []
    for it in items:
        label, value, sub, kind = (list(it) + ['', ''])[:4]
        color = {'warn': '#6B4500', 'bad': RASPBERRY}.get(kind, MONSOON)
        bg, line = '#FFFFFF', WARM_GREY          # every KPI card has the same white background
        out.append(f'<div class="mc-card" style="background:{bg};border-color:{line}"><div class="l">{esc(label)}</div><div class="v" style="color:{color}">{esc(value)}</div>'
                   + (f'<div class="s">{esc(sub)}</div>' if sub else '') + '</div>')
    st.markdown('<div class="mc-cards">' + ''.join(out) + '</div>', unsafe_allow_html=True)


def pill(text, kind='none'):
    bg, fg = TAGS.get(kind, TAGS['none'])
    return f'<span class="mc-pill" style="background:{bg};color:{fg}">{esc(text)}</span>'


class Working:
    """Shows that a longer action is running, then what came of it.

        with ui.Working('Checking the SBL file') as w:
            rid = nach.analyse(..., step=w.step)      # each step appears as a line under the title
            w.done('SBL file checked: 77 rows.')       # also shown as a short note in the corner after the reload

    While it runs, the buttons on the page are switched off, so nobody starts the same action twice.
    If the code inside raises, the box turns red with failed(); the caller still shows its own plain message."""

    def __init__(self, title, total=0):
        self.title, self.total, self.n = title, total, 0
        self._lock = st.empty()
        self._lock.markdown('<style>[data-testid="stMain"] button, [data-testid="stSidebar"] button '
                            '{pointer-events:none; opacity:.55;}</style>', unsafe_allow_html=True)
        self.box = st.status(title + '…', expanded=True)
        self.bar = self.box.progress(0.0) if total > 1 else None

    def __enter__(self):
        return self

    def step(self, text):
        self.box.update(expanded=True)
        self.box.write(text)

    def next(self, label):
        """For several items in one go (e.g. SBL and SGL): moves the bar and names the item now running."""
        self.n += 1
        self.box.update(label=f'{self.title}: {label}' + (f' ({self.n} of {self.total})' if self.total > 1 else '') + '…',
                        expanded=True)
        if self.bar:
            self.bar.progress((self.n - 1) / self.total)

    def done(self, text, toast=True):
        if self.bar:
            self.bar.progress(1.0)
        self.box.update(label=text, state='complete', expanded=False)
        if toast:
            toast_next(text)

    def failed(self, text='Stopped'):
        self.box.update(label=text, state='error', expanded=True)
        st.toast(text, icon=':material/error:')       # top right, at once (the page does not reload after a failure)

    def __exit__(self, kind, err, tb):
        self._lock.empty()             # buttons work again
        if kind is not None and kind.__name__ not in ('RerunException', 'StopException'):
            self.box.update(state='error', expanded=True)   # an error left the block: the box turns red
        return False


def plain(text):
    """HTML message -> plain text (for the corner note)."""
    import re
    return html.unescape(re.sub(r'<[^>]+>', '', text or ''))


def clickable_table(rows, key, height=None, widths=None):
    """A table where a click anywhere on a row opens it (returns the row index, else None).
    The cue is a green chevron at the end of each row and the "click a row" hint above; no "Open" labels."""
    import pandas as pd
    df = pd.DataFrame([{**r, ' ': '\u203a'} for r in rows])
    pick = st.dataframe(df.style.map(lambda v: 'color:#006668; font-weight:700; text-align:center', subset=[' ']),
                        hide_index=True, width='stretch', on_select='rerun', selection_mode='single-cell',
                        height=height or min(38 * (len(df) + 1) + 4, 560),
                        column_config={' ': st.column_config.TextColumn(' ', width=36),
                                       **{c: st.column_config.TextColumn(c, width=w) for c, w in (widths or {}).items()}},
                        key=f"{key}_{st.session_state.get(key + '_n', 0)}")
    cells = pick.selection.cells if pick and pick.selection else []
    if cells:
        st.session_state[key + '_n'] = st.session_state.get(key + '_n', 0) + 1   # forget the click for next time
        return cells[0][0]
    return None


def toast_next(text):
    """A short note in the corner of the screen, shown after the page reloads (st.rerun) so it is not lost."""
    st.session_state.setdefault('mc_toasts', []).append(plain(text))


def show_toasts():
    for text in st.session_state.pop('mc_toasts', []):
        st.toast(text, icon=':material/check_circle:')


def banner(text, kind='info'):
    bg, fg = TAGS.get(kind, TAGS['info'])
    st.markdown(f'<div class="mc-banner" style="background:{bg};color:{fg}">{text}</div>', unsafe_allow_html=True)


def progress_line(title, labels, reached):
    parts = []
    for i, label in enumerate(labels):
        done = i < reached
        parts.append(f'<span class="st" style="color:{MONSOON if done else TEXT}"><span class="dot" style="background:{MONSOON if done else WARM_GREY};'
                     f'color:{"#FFFFFF" if done else TEXT}">{"✓" if done else i + 1}</span>{esc(label)}</span>'
                     + (f'<span style="color:{TEXT}">→</span>' if i < len(labels) - 1 else ''))
    st.markdown(f'<div class="mc-steps"><b style="font-size:13px;margin-right:6px">{esc(title)}</b>' + ''.join(parts) + '</div>', unsafe_allow_html=True)


def timeline(items):
    """Vertical list of steps: [(text_html, when, is_next), ...]."""
    li = ''.join(f'<li class="{"next" if nxt else ""}">{t}' + (f'<br><span class="t">{esc(w)}</span>' if w else '') + '</li>' for t, w, nxt in items)
    st.markdown(f'<ul class="mc-tl">{li}</ul>', unsafe_allow_html=True)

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
.block-container {padding-top:2.6rem; max-width:1240px;}
section[data-testid="stSidebar"] {background:#006668;}
section[data-testid="stSidebar"] * {color:#FFFFFF;}
section[data-testid="stSidebar"] .navhead {font-size:12px; font-weight:600; color:#FFFFFF !important; opacity:.85; margin:16px 6px 4px;}
section[data-testid="stSidebar"] .stButton>button {width:100%; justify-content:flex-start; text-align:left; background:transparent; border:0; color:#FFFFFF; font-size:14px; font-weight:400; padding:6px 10px; min-height:38px;}
section[data-testid="stSidebar"] .stButton>button div, section[data-testid="stSidebar"] .stButton>button p {justify-content:flex-start; text-align:left; width:100%;}
section[data-testid="stSidebar"] .stButton {margin-bottom:-12px;}
section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {padding-top:0.5rem;}
section[data-testid="stSidebar"] .stButton>button:hover {background:rgba(255,255,255,.12); color:#FFFFFF;}
section[data-testid="stSidebar"] .stButton>button[kind="primary"] {background:#FFFFFF; color:#006668; font-weight:600;}
section[data-testid="stSidebar"] .stButton>button[kind="primary"] p {color:#006668;}
section[data-testid="stSidebar"] .sidefoot {font-size:12px; line-height:1.6; color:#FFFFFF !important; margin-top:18px;}
.stButton>button[kind="primary"], .stDownloadButton>button[kind="primary"], .stFormSubmitButton>button {background:#006668; border-color:#006668; color:#FFFFFF;}
.stButton>button[kind="primary"]:hover, .stDownloadButton>button[kind="primary"]:hover, .stFormSubmitButton>button:hover {background:#2B5B53; border-color:#2B5B53; color:#FFFFFF;}
.stButton>button, .stDownloadButton>button {border-radius:8px; min-height:42px; font-weight:600;}
div[data-testid="stVerticalBlockBorderWrapper"] {background:#FFFFFF; border-radius:12px;}
.mc-kicker {font-size:13px; font-weight:600; color:#ED145B;}
.mc-title {font-size:26px; font-weight:600; margin:4px 0 4px; color:#006668;}
.mc-sub {color:#333333; font-size:14px; font-weight:400; line-height:1.55; margin-bottom:6px; max-width:780px;}
.mc-cards {display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; margin:6px 0 14px;}
.mc-card {background:#FFFFFF; border:1px solid #E5E7DF; border-radius:12px; padding:14px 16px;}
.mc-card .l {font-size:12px; color:#333333;} .mc-card .v {font-size:22px; font-weight:600; margin-top:6px;} .mc-card .s {font-size:12px; color:#333333; margin-top:3px;}
.mc-pill {display:inline-block; font-size:12px; font-weight:600; border-radius:20px; padding:4px 10px;}
.mc-banner {border-radius:10px; padding:12px 16px; font-size:14px; line-height:1.5; margin:4px 0 12px;}
.mc-steps {display:flex; flex-wrap:wrap; gap:10px; align-items:center; background:#FFFFFF; border:1px solid #E5E7DF; border-radius:12px; padding:12px 16px; margin:4px 0 14px;}
.mc-steps .st {display:inline-flex; align-items:center; gap:6px; font-size:12px; font-weight:600;}
.mc-steps .dot {width:20px; height:20px; border-radius:10px; display:inline-flex; align-items:center; justify-content:center; font-size:11px;}
.mc-flow {display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:10px;}
.mc-flow div {background:#E7F0EB; border-radius:10px; padding:12px 14px; font-size:13px; line-height:1.5; color:#333333;}
.mc-flow b {color:#006668;}
.mc-login-left {background:#006668; color:#FFFFFF; border-radius:16px; padding:40px 36px; min-height:520px;}
.mc-login-left h1 {color:#FFFFFF; font-size:34px; font-weight:600; line-height:1.2; margin:30px 0 10px;}
.mc-login-left p {color:#FFFFFF; font-size:15px; line-height:1.6;}
.mc-login-left .n {display:flex; gap:12px; align-items:flex-start; margin:12px 0; color:#FFFFFF; font-size:14px;}
.mc-login-left .n span {width:26px; height:26px; border-radius:13px; background:#ED145B; display:inline-flex; align-items:center; justify-content:center; font-size:12px; font-weight:600; flex:none; color:#FFFFFF;}
.mc-logo {display:inline-block; padding:6px 0;}
.mc-tl {list-style:none; margin:4px 0 8px; padding:0;}
.mc-tl li {position:relative; padding:0 0 12px 22px; font-size:14px; line-height:1.45; color:#333333;}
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


def header(kicker, title, sub=''):
    st.markdown(f'<div class="mc-kicker">{esc(kicker)}</div><div class="mc-title">{esc(title)}</div>'
                + (f'<div class="mc-sub">{esc(sub)}</div>' if sub else ''), unsafe_allow_html=True)


def cards(items):
    """items: list of (label, value, sub, kind) — kind '' | 'warn' | 'bad' | 'hi'."""
    out = []
    for it in items:
        label, value, sub, kind = (list(it) + ['', ''])[:4]
        color = {'warn': '#6B4500', 'bad': RASPBERRY}.get(kind, MONSOON)
        bg = WATER if kind == 'hi' else '#FFFFFF'
        out.append(f'<div class="mc-card" style="background:{bg}"><div class="l">{esc(label)}</div><div class="v" style="color:{color}">{esc(value)}</div>'
                   + (f'<div class="s">{esc(sub)}</div>' if sub else '') + '</div>')
    st.markdown('<div class="mc-cards">' + ''.join(out) + '</div>', unsafe_allow_html=True)


def pill(text, kind='none'):
    bg, fg = TAGS.get(kind, TAGS['none'])
    return f'<span class="mc-pill" style="background:{bg};color:{fg}">{esc(text)}</span>'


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

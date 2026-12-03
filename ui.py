"""Mantra Capital look for the Collection Portal (Streamlit): colours, cards, pills, headers, step bar."""
import base64, html, os
import streamlit as st

TEAL, TEAL_DARK, PINK = '#005E64', '#00474C', '#E10052'
TAGS = {'good': ('#E6F4EA', '#1E6B34'), 'warn': ('#FFF4DB', '#7A4E00'), 'bad': ('#FDECEF', '#A3123F'),
        'info': ('#E4F1F1', '#00474C'), 'none': ('#EEF1F1', '#4A5E60')}
ROOT = os.path.dirname(os.path.abspath(__file__))
LOGO = os.path.join(ROOT, 'engine', 'logo.png')

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
html, body, [class*="css"], .stApp {font-family: Inter, system-ui, sans-serif;}
.stApp {background:#F3F6F6;}
#MainMenu, footer, header[data-testid="stHeader"] {visibility:hidden; height:0;}
.block-container {padding-top:1.4rem; max-width:1240px;}
section[data-testid="stSidebar"] {background:#00474C;}
section[data-testid="stSidebar"] * {color:#D7ECEC;}
section[data-testid="stSidebar"] .navhead {font-size:11px; font-weight:600; letter-spacing:.8px; text-transform:uppercase; color:#8FC2C4 !important; margin:16px 6px 4px;}
section[data-testid="stSidebar"] .stButton>button {width:100%; justify-content:flex-start; text-align:left; background:transparent; border:0; color:#D7ECEC; font-size:13px; padding:6px 10px; min-height:38px;}
section[data-testid="stSidebar"] .stButton>button div, section[data-testid="stSidebar"] .stButton>button p {justify-content:flex-start; text-align:left; width:100%;}
section[data-testid="stSidebar"] .stButton {margin-bottom:-12px;}
section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {padding-top:0.5rem;}
section[data-testid="stSidebar"] .stButton>button:hover {background:rgba(255,255,255,.08); color:#FFFFFF;}
section[data-testid="stSidebar"] .stButton>button[kind="primary"] {background:#FFFFFF; color:#00474C; font-weight:600;}
section[data-testid="stSidebar"] .stButton>button[kind="primary"] p {color:#00474C;}
section[data-testid="stSidebar"] .sidefoot {font-size:11px; line-height:1.6; color:#8FC2C4 !important; margin-top:18px;}
.stButton>button[kind="primary"], .stDownloadButton>button[kind="primary"], .stFormSubmitButton>button {background:#005E64; border-color:#005E64; color:#FFFFFF;}
.stButton>button[kind="primary"]:hover, .stDownloadButton>button[kind="primary"]:hover {background:#00474C; border-color:#00474C;}
.stButton>button, .stDownloadButton>button {border-radius:8px; min-height:42px; font-weight:600;}
div[data-testid="stVerticalBlockBorderWrapper"] {background:#FFFFFF; border-radius:12px;}
.mc-kicker {font-size:12px; font-weight:600; letter-spacing:.6px; text-transform:uppercase; color:#E10052;}
.mc-title {font-size:26px; font-weight:700; letter-spacing:-.4px; margin:4px 0 4px; color:#13282A;}
.mc-sub {color:#5A6E70; font-size:14px; line-height:1.55; margin-bottom:6px; max-width:780px;}
.mc-cards {display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; margin:6px 0 14px;}
.mc-card {background:#FFFFFF; border:1px solid #DCE5E5; border-radius:12px; padding:14px 16px;}
.mc-card .l {font-size:12px; color:#5A6E70;} .mc-card .v {font-size:22px; font-weight:700; margin-top:6px;} .mc-card .s {font-size:12px; color:#5A6E70; margin-top:3px;}
.mc-pill {display:inline-block; font-size:12px; font-weight:600; border-radius:20px; padding:4px 10px;}
.mc-banner {border-radius:10px; padding:12px 16px; font-size:14px; line-height:1.5; margin:4px 0 12px;}
.mc-steps {display:flex; flex-wrap:wrap; gap:10px; align-items:center; background:#FFFFFF; border:1px solid #DCE5E5; border-radius:12px; padding:12px 16px; margin:4px 0 14px;}
.mc-steps .st {display:inline-flex; align-items:center; gap:6px; font-size:12px; font-weight:600;}
.mc-steps .dot {width:20px; height:20px; border-radius:10px; color:#FFFFFF; display:inline-flex; align-items:center; justify-content:center; font-size:11px;}
.mc-flow {display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:10px;}
.mc-flow div {background:#F1F5F5; border-radius:10px; padding:12px 14px; font-size:13px; line-height:1.5;}
.mc-flow b {color:#005E64;}
.mc-login-left {background:#005E64; color:#FFFFFF; border-radius:16px; padding:40px 36px; min-height:520px;}
.mc-login-left h1 {color:#FFFFFF; font-size:34px; line-height:1.2; margin:26px 0 10px;}
.mc-login-left p {color:#CDE5E6; font-size:15px; line-height:1.6;}
.mc-login-left .n {display:flex; gap:12px; align-items:flex-start; margin:12px 0; color:#E4F1F1; font-size:14px;}
.mc-login-left .n span {width:26px; height:26px; border-radius:13px; background:#E10052; display:inline-flex; align-items:center; justify-content:center; font-size:12px; font-weight:700; flex:none; color:#FFFFFF;}
.mc-logo {background:#FFFFFF; border-radius:10px; padding:12px 16px; display:inline-block;}
</style>
"""


def setup():
    st.markdown(CSS, unsafe_allow_html=True)


def logo_html(height=36):
    if os.path.exists(LOGO):
        b64 = base64.b64encode(open(LOGO, 'rb').read()).decode()
    else:
        try:
            from engine.logo_data import LOGO_PNG_B64 as b64
        except ImportError:
            return '<b style="color:#005E64;font-size:20px">Mantra Capital</b>'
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
        color = {'warn': '#7A4E00', 'bad': '#A3123F'}.get(kind, TEAL)
        bg = '#F0F8F8' if kind == 'hi' else '#FFFFFF'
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
    for i, l in enumerate(labels):
        done = i < reached
        parts.append(f'<span class="st" style="color:{"#1E6B34" if done else "#5A6E70"}"><span class="dot" style="background:{"#1E6B34" if done else "#A9B8B9"}">'
                     f'{"✓" if done else i + 1}</span>{esc(l)}</span>' + ('<span style="color:#C9D6D6">→</span>' if i < len(labels) - 1 else ''))
    st.markdown(f'<div class="mc-steps"><b style="font-size:13px;margin-right:6px">{esc(title)}</b>' + ''.join(parts) + '</div>', unsafe_allow_html=True)

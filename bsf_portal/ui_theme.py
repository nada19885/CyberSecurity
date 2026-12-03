"""BSF corporate look and feel for the Streamlit app (moved unchanged from the original
single-file script; only the Dataiku-dependent logo loading lives in ``platform_io``)."""
from __future__ import annotations

import datetime
import html as _html
import re

import streamlit as st

# ---- Branding configuration ---------------------------------------------------------
ORG_NAME = "Banque Saudi Fransi"
DIVISION_NAME = "Corporate Information Security Division"
PORTAL_NAME = "Cybersecurity Portal"
DATA_CLASSIFICATION = "Confidential"

BSF_THEME_CSS = """
<style>
/* ===== Design tokens ===== */
:root {
  --bsf-950:#00252F; --bsf-900:#00323F; --bsf-800:#00424F; --bsf-700:#005365;
  --bsf-600:#0B6B7F; --bsf-500:#2A8497; --bsf-200:#BBD6DD; --bsf-100:#DCEBEF;
  --bsf-50:#F0F6F8;
  --ink:#13242C; --ink-2:#44565F; --ink-3:#5E6F78;
  --line:#DDE5E9; --line-2:#EAF0F3; --bg:#F3F6F8; --surface:#FFFFFF;
  --crit:#9F1D1D; --crit-bg:#FCEAEA;
  --high:#B93A0B; --high-bg:#FDEEE3;
  --med:#92600A;  --med-bg:#FDF4DC;
  --low:#166534;  --low-bg:#E6F4EA;
  --radius:12px; --radius-sm:8px;
  --shadow-sm:0 1px 2px rgba(0,37,47,.06), 0 1px 3px rgba(0,37,47,.05);
  --shadow-md:0 6px 20px rgba(0,37,47,.14);
  --font:"Segoe UI","Helvetica Neue",Arial,"Noto Sans",sans-serif;
  color-scheme: light;
}

/* ===== App shell ===== */
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {
  background: var(--bg) !important; color: var(--ink); font-family: var(--font);
}
[data-testid="stHeader"] { background: transparent !important; }
#MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"] { display: none !important; }
.block-container, [data-testid="stMainBlockContainer"] {
  padding-top: 1.4rem !important; padding-bottom: 2.5rem !important; max-width: 1360px !important;
}
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5 {
  font-family: var(--font); color: var(--bsf-700); letter-spacing: -.01em; font-weight: 650;
}
.stApp h3 { font-size: 1.15rem; }
.stApp p, .stApp li { line-height: 1.6; }

/* ===== Sidebar ===== */
[data-testid="stSidebar"] { background: var(--surface) !important; border-right: 1px solid var(--line); }
[data-testid="stSidebar"] > div:first-child { background: var(--surface); }
[data-testid="stSidebarContent"], [data-testid="stSidebar"] [data-testid="stSidebarUserContent"] { padding-top: .5rem; }
.bsf-brand { padding: 6px 2px 18px; border-bottom: 1px solid var(--line); margin-bottom: 18px; }
.bsf-brand img { display: block; width: 100%; max-width: 210px; height: auto; }
.bsf-wordmark { font-weight: 800; font-size: 20px; letter-spacing: .06em; color: var(--bsf-700); line-height: 1.1; }
.bsf-brand-portal { margin-top: 16px; font-size: 14px; font-weight: 700; color: var(--bsf-700); }
.bsf-brand-div { font-size: 12px; color: var(--ink-3); margin-top: 2px; }
.bsf-side-label { font-size: 11px; letter-spacing: .12em; text-transform: uppercase; color: var(--ink-3); font-weight: 700; margin: 4px 0 8px; }
.bsf-side-note { font-size: 12px; color: var(--ink-3); line-height: 1.5; padding: 12px 14px; background: var(--bsf-50); border: 1px solid var(--line-2); border-radius: var(--radius-sm); margin-top: 18px; }
.bsf-side-note b { color: var(--bsf-700); }
.bsf-side-foot { font-size: 11.5px; color: var(--ink-3); margin-top: 14px; }

/* radio -> navigation items */
[data-testid="stSidebar"] div[role="radiogroup"] { gap: 8px; width: 100%; }
[data-testid="stSidebar"] div[role="radiogroup"] > label {
  width: 100%; margin: 0; padding: 12px 14px; background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius-sm); cursor: pointer;
  transition: background .15s, border-color .15s, box-shadow .15s;
}
[data-testid="stSidebar"] div[role="radiogroup"] > label:hover { background: var(--bsf-50); border-color: var(--bsf-200); }
[data-testid="stSidebar"] div[role="radiogroup"] > label > div:first-child { display: none; }
[data-testid="stSidebar"] div[role="radiogroup"] > label p { font-size: 14px; font-weight: 600; color: var(--ink) !important; margin: 0; }
[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) {
  background: var(--bsf-50); border-color: var(--bsf-700); box-shadow: inset 4px 0 0 var(--bsf-700);
}
[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) p { color: var(--bsf-700) !important; }
[data-testid="stSidebar"] hr { margin: 1rem 0; border-color: var(--line); }

/* ===== Breadcrumb + hero header ===== */
.bsf-crumb { font-size: 12.5px; color: var(--ink-3); margin: 0 0 10px 2px; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.bsf-crumb b { color: var(--bsf-700); font-weight: 650; }
.bsf-crumb .sep { opacity: .5; }
.bsf-hero {
  position: relative; overflow: hidden; border-radius: var(--radius); padding: 28px 32px 26px;
  background: linear-gradient(118deg, var(--bsf-950) 0%, var(--bsf-800) 52%, var(--bsf-600) 100%);
  box-shadow: var(--shadow-md); display: flex; justify-content: space-between; align-items: flex-start; gap: 24px;
}
.bsf-hero::before {
  content: ""; position: absolute; right: -90px; top: -120px; width: 360px; height: 360px; border-radius: 50%;
  border: 1px solid rgba(255,255,255,.10); box-shadow: 0 0 0 38px rgba(255,255,255,.035), 0 0 0 78px rgba(255,255,255,.025);
}
.bsf-hero > * { position: relative; z-index: 1; }
.bsf-hero .eyebrow { font-size: 11.5px; letter-spacing: .16em; text-transform: uppercase; color: rgba(255,255,255,.72) !important; font-weight: 600; }
.bsf-hero .title { font-size: 28px; line-height: 1.2; font-weight: 700; color: #fff !important; margin: 8px 0 8px; letter-spacing: -.01em; }
.bsf-hero .desc { font-size: 14.5px; color: rgba(255,255,255,.86) !important; max-width: 760px; margin: 0; line-height: 1.55; }
.bsf-chips { display: flex; gap: 8px; flex-wrap: wrap; justify-content: flex-end; }
.bsf-chip { display: inline-flex; align-items: center; gap: 6px; font-size: 11.5px; font-weight: 600; letter-spacing: .04em; padding: 5px 11px; border-radius: 999px; border: 1px solid rgba(255,255,255,.28); color: #fff !important; background: rgba(255,255,255,.10); white-space: nowrap; }
.bsf-chip.lock::before { content: ""; width: 7px; height: 7px; border-radius: 50%; background: #7FD6B3; }

/* ===== Workflow stepper ===== */
.bsf-stepper { display: flex; align-items: center; background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); padding: 14px 22px; margin: 16px 0 18px; box-shadow: var(--shadow-sm); }
.bsf-stp { display: flex; align-items: center; gap: 10px; font-size: 13.5px; font-weight: 600; color: var(--ink-3); white-space: nowrap; }
.bsf-stp .dot { width: 26px; height: 26px; border-radius: 50%; border: 2px solid var(--line); background: var(--surface); display: inline-flex; align-items: center; justify-content: center; font-size: 12px; font-weight: 700; color: var(--ink-3); flex: none; }
.bsf-stp.active { color: var(--bsf-700); }
.bsf-stp.active .dot { border-color: var(--bsf-700); color: var(--bsf-700); box-shadow: 0 0 0 4px var(--bsf-100); }
.bsf-stp.done { color: var(--ink); }
.bsf-stp.done .dot { background: var(--bsf-700); border-color: var(--bsf-700); color: transparent; position: relative; }
.bsf-stp.done .dot::after { content: ""; position: absolute; width: 5px; height: 10px; border: solid #fff; border-width: 0 2px 2px 0; transform: rotate(45deg) translate(-1px,-1px); }
.bsf-stp-bar { flex: 1; height: 2px; background: var(--line); margin: 0 16px; min-width: 24px; border-radius: 2px; }
.bsf-stp-bar.done { background: var(--bsf-700); }

/* ===== Cards ===== */
[class*="st-key-bsf_card"], div[data-testid="stVerticalBlockBorderWrapper"]:has(> div > div[data-testid="stVerticalBlock"] > div > div > [data-testid="stMarkdownContainer"] > .bsf-card-mark) {
  background: var(--surface) !important; border: 1px solid var(--line) !important; border-radius: var(--radius) !important;
  padding: 22px 24px !important; box-shadow: var(--shadow-sm);
}
.bsf-step { display: flex; gap: 12px; align-items: flex-start; margin: 2px 0 12px; }
.bsf-step .num { flex: none; width: 26px; height: 26px; border-radius: 7px; background: var(--bsf-700); color: #fff !important; font-weight: 700; font-size: 13px; display: inline-flex; align-items: center; justify-content: center; margin-top: 1px; }
.bsf-step .t { font-size: 15.5px; font-weight: 700; color: var(--ink) !important; line-height: 1.3; }
.bsf-step .d { font-size: 13px; color: var(--ink-3) !important; margin-top: 2px; line-height: 1.45; }
.bsf-sec-title { font-size: 17px; font-weight: 700; color: var(--bsf-700) !important; margin: 0 0 4px; }
.bsf-sec-desc { font-size: 13.5px; color: var(--ink-3) !important; margin: 0 0 14px; line-height: 1.5; }
.bsf-divider { height: 1px; background: var(--line-2); margin: 18px 0; border: 0; }

/* ===== KPI tiles / status ===== */
.bsf-kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin: 4px 0 16px; }
.bsf-kpi { background: var(--bsf-50); border: 1px solid var(--line-2); border-radius: var(--radius-sm); padding: 12px 14px; min-width: 0; }
.bsf-kpi .k { font-size: 11px; letter-spacing: .1em; text-transform: uppercase; font-weight: 700; color: var(--ink-3) !important; }
.bsf-kpi .v { font-size: 15px; font-weight: 700; color: var(--ink) !important; margin-top: 4px; overflow-wrap: anywhere; line-height: 1.3; }
.bsf-kpi.sev { background: var(--surface); border-left-width: 4px; }
.bsf-kpi.sev .v { font-size: 26px; }
.bsf-kpi.sev-critical { border-left-color: var(--crit); } .bsf-kpi.sev-critical .v { color: var(--crit) !important; }
.bsf-kpi.sev-high { border-left-color: var(--high); } .bsf-kpi.sev-high .v { color: var(--high) !important; }
.bsf-kpi.sev-medium { border-left-color: var(--med); } .bsf-kpi.sev-medium .v { color: var(--med) !important; }
.bsf-kpi.sev-low { border-left-color: var(--low); } .bsf-kpi.sev-low .v { color: var(--low) !important; }
.bsf-pill { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 700; padding: 4px 10px; border-radius: 999px; }
.bsf-pill.ok { background: var(--low-bg); color: var(--low) !important; }
.bsf-pill.ok::before { content: ""; width: 7px; height: 7px; border-radius: 50%; background: var(--low); }
.bsf-sev { display: inline-block; font-size: 11.5px; font-weight: 700; letter-spacing: .03em; padding: 3px 10px; border-radius: 999px; white-space: nowrap; }
.bsf-sev-critical { background: var(--crit-bg); color: var(--crit); }
.bsf-sev-high { background: var(--high-bg); color: var(--high); }
.bsf-sev-medium { background: var(--med-bg); color: var(--med); }
.bsf-sev-low { background: var(--low-bg); color: var(--low); }

/* ===== Empty state ===== */
.bsf-empty { text-align: center; padding: 56px 24px; border: 1.5px dashed var(--bsf-200); border-radius: var(--radius); background: var(--bsf-50); }
.bsf-empty .ico { width: 44px; height: 54px; margin: 0 auto 16px; border: 2px solid var(--bsf-500); border-radius: 6px; position: relative; background: var(--surface); }
.bsf-empty .ico::before { content: ""; position: absolute; left: 8px; right: 8px; top: 14px; height: 2px; background: var(--bsf-200); box-shadow: 0 8px 0 var(--bsf-200), 0 16px 0 var(--bsf-200), 0 24px 0 var(--bsf-200); }
.bsf-empty .t { font-size: 16px; font-weight: 700; color: var(--bsf-700) !important; }
.bsf-empty .d { font-size: 13.5px; color: var(--ink-3) !important; margin: 6px auto 0; max-width: 420px; line-height: 1.55; }

/* ===== Widgets ===== */
[data-testid="stWidgetLabel"] p, .stApp label p { font-size: 13.5px; font-weight: 600; color: var(--ink) !important; }
[data-testid="stFileUploader"] section, [data-testid="stFileUploaderDropzone"] {
  background: var(--bsf-50) !important; border: 1.5px dashed #8FB4BE !important; border-radius: 10px !important; padding: 16px 18px !important;
}
[data-testid="stFileUploaderDropzone"]:hover { border-color: var(--bsf-700) !important; background: #E6F0F3 !important; }
[data-testid="stFileUploaderDropzone"] *, [data-testid="stFileUploader"] small { color: var(--ink-2) !important; }
[data-testid="stFileUploaderFile"] *, [data-testid="stFileUploaderFileName"] { color: var(--ink) !important; }
[data-testid="stFileUploader"] button { border-radius: var(--radius-sm); border: 1px solid var(--bsf-700); color: var(--bsf-700) !important; background: var(--surface) !important; font-weight: 600; }
[data-testid="stFileUploader"] button:hover { background: var(--bsf-50) !important; }
[data-baseweb="select"] > div { background: var(--surface) !important; border-color: #C6D2D8 !important; border-radius: var(--radius-sm) !important; min-height: 42px; }
[data-baseweb="select"] > div:hover, [data-baseweb="select"] > div:focus-within { border-color: var(--bsf-700) !important; }
[data-baseweb="select"] * { color: var(--ink) !important; }
[data-baseweb="popover"] li, [data-baseweb="popover"] ul { background: var(--surface) !important; color: var(--ink) !important; }
[data-baseweb="popover"] li:hover { background: var(--bsf-50) !important; }

/* buttons: primary = BSF teal */
.stButton > button, .stDownloadButton > button, [data-testid="stBaseButton-primary"], [data-testid="stBaseButton-secondary"] {
  border-radius: var(--radius-sm); font-weight: 650; font-size: 14.5px; padding: .62rem 1.25rem; min-height: 44px;
  transition: background .15s, box-shadow .15s, border-color .15s;
}
.stButton > button[kind="primary"], [data-testid="stBaseButton-primary"],
.stDownloadButton > button, [data-testid="stDownloadButton"] button {
  background: var(--bsf-700) !important; border: 1px solid var(--bsf-700) !important; color: #fff !important;
  box-shadow: 0 1px 2px rgba(0,37,47,.18);
}
.stButton > button[kind="primary"] *, [data-testid="stBaseButton-primary"] *, .stDownloadButton > button *, [data-testid="stDownloadButton"] button * { color: #fff !important; }
.stButton > button[kind="primary"]:hover, [data-testid="stBaseButton-primary"]:hover,
.stDownloadButton > button:hover, [data-testid="stDownloadButton"] button:hover {
  background: var(--bsf-800) !important; border-color: var(--bsf-800) !important; box-shadow: 0 4px 12px rgba(0,37,47,.22);
}
.stButton > button:disabled, [data-testid="stBaseButton-primary"]:disabled {
  background: #D5DDE1 !important; border-color: #D5DDE1 !important; box-shadow: none; cursor: not-allowed;
}
.stButton > button:disabled *, [data-testid="stBaseButton-primary"]:disabled * { color: #7C8B93 !important; }
.stButton > button:focus-visible, .stDownloadButton > button:focus-visible { outline: 3px solid var(--bsf-200); outline-offset: 2px; }

/* tabs */
.stTabs [data-baseweb="tab-list"] { gap: 6px; border-bottom: 1px solid var(--line); }
.stTabs [data-baseweb="tab"] { height: 48px; padding: 0 20px; background: transparent; border-radius: 8px 8px 0 0; color: var(--ink-2); font-weight: 600; white-space: pre-wrap; }
.stTabs [data-baseweb="tab"]:hover { background: var(--bsf-50); color: var(--bsf-700); }
.stTabs [aria-selected="true"] { color: var(--bsf-700) !important; font-weight: 700; background: var(--surface); }
.stTabs [data-baseweb="tab"] p { color: inherit !important; font-size: 14.5px; }
.stTabs [data-baseweb="tab-highlight"] { background-color: var(--bsf-700) !important; height: 3px; }
.stTabs [data-baseweb="tab-border"] { background-color: var(--line) !important; }

/* alerts & spinner */
[data-testid="stAlert"] { border-radius: var(--radius-sm); border: 1px solid var(--line); }
[data-testid="stAlert"] p, [data-testid="stAlert"] li { color: var(--ink) !important; }
[data-testid="stSpinner"] p, [data-testid="stSpinner"] { color: var(--bsf-700) !important; }

/* ===== Rendered report / analysis content ===== */
[data-testid="stMarkdownContainer"] table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 13.5px; border: 1px solid var(--line); border-radius: var(--radius-sm); overflow: hidden; margin: 10px 0 18px; }
[data-testid="stMarkdownContainer"] th { background: var(--bsf-700) !important; color: #fff !important; text-align: left; padding: 10px 12px; font-weight: 650; font-size: 12.5px; letter-spacing: .02em; border: 0 !important; }
[data-testid="stMarkdownContainer"] td { padding: 9px 12px; border: 0 !important; border-top: 1px solid var(--line-2) !important; vertical-align: top; color: var(--ink); background: var(--surface); }
[data-testid="stMarkdownContainer"] tr:nth-child(even) td { background: #F8FAFB; }
[data-testid="stMarkdownContainer"] blockquote { border-left: 4px solid var(--bsf-700); background: var(--bsf-50); margin: 10px 0; padding: 10px 16px; border-radius: 0 var(--radius-sm) var(--radius-sm) 0; color: var(--ink-2); }
[data-testid="stMarkdownContainer"] code { background: var(--bsf-50); color: var(--bsf-800); border-radius: 4px; padding: 1px 5px; font-size: .88em; }
[class*="st-key-bsf_card_report"] h1 { font-size: 1.55rem; border-bottom: 2px solid var(--bsf-700); padding-bottom: .4rem; margin-top: 1.4rem; }
[class*="st-key-bsf_card_report"] h2 { font-size: 1.25rem; margin-top: 1.4rem; }
[class*="st-key-bsf_card_report"] h3 { font-size: 1.08rem; margin-top: 1.2rem; }

/* ===== Footer ===== */
.bsf-footer { margin-top: 28px; padding-top: 16px; border-top: 1px solid var(--line); display: flex; justify-content: space-between; gap: 12px 24px; flex-wrap: wrap; font-size: 12px; color: var(--ink-3) !important; line-height: 1.5; }
.bsf-footer b { color: var(--bsf-700); font-weight: 650; }

/* ===== Responsive ===== */
@media (max-width: 900px) {
  .bsf-hero { flex-direction: column; padding: 22px 20px; }
  .bsf-hero .title { font-size: 23px; }
  .bsf-chips { justify-content: flex-start; }
  .bsf-stepper { padding: 12px 14px; overflow-x: auto; }
  .bsf-stp-bar { margin: 0 8px; min-width: 14px; }
}
</style>
"""


def inject_theme():
    st.markdown(BSF_THEME_CSS, unsafe_allow_html=True)


# ---- UI building blocks ---------------------------------------------------------------
def _h(text):
    """HTML-escape any text that originates from users or files."""
    return _html.escape(str(text), quote=True)


def _compact(markup):
    """Collapse HTML to a single line (Streamlit's Markdown parser would otherwise print
    indented raw HTML as a code block)."""
    return "".join(line.strip() for line in markup.splitlines())


def html_block(markup, target=None):
    (target or st).markdown(_compact(markup), unsafe_allow_html=True)


def card(name):
    """A white 'card' container; degrades gracefully on older Streamlit versions."""
    key = f"bsf_card_{name}"
    for kwargs in ({"border": True, "key": key}, {"border": True}, {}):
        try:
            return st.container(**kwargs)
        except TypeError:
            continue
    return st.container()


def render_sidebar_brand(logo_uri=None):
    if logo_uri:
        logo_html = f'<img src="{logo_uri}" alt="{_h(ORG_NAME)} logo"/>'
    else:  # graceful fallback when the logo cannot be read
        logo_html = f'<div class="bsf-wordmark">{_h(ORG_NAME.upper())}</div>'
    html_block(
        f"""
        <div class="bsf-brand">
          {logo_html}
          <div class="bsf-brand-portal">{_h(PORTAL_NAME)}</div>
          <div class="bsf-brand-div">{_h(DIVISION_NAME)}</div>
        </div>
        """,
        st.sidebar,
    )


def render_page_header(workspace_label, eyebrow, title, description):
    html_block(
        f"""
        <div class="bsf-crumb"><b>BSF</b><span class="sep">/</span><span>{_h(PORTAL_NAME)}</span><span class="sep">/</span><span>{_h(workspace_label)}</span></div>
        <div class="bsf-hero">
          <div>
            <div class="eyebrow">{_h(eyebrow)}</div>
            <div class="title" role="heading" aria-level="1">{_h(title)}</div>
            <p class="desc">{_h(description)}</p>
          </div>
          <div class="bsf-chips">
            <span class="bsf-chip lock">{_h(DATA_CLASSIFICATION)}</span>
            <span class="bsf-chip">AI-assisted</span>
          </div>
        </div>
        """
    )


def step_header(number, title, description=""):
    desc = f'<div class="d">{_h(description)}</div>' if description else ""
    html_block(
        f'<div class="bsf-step"><span class="num">{_h(number)}</span>'
        f'<div><div class="t">{_h(title)}</div>{desc}</div></div>'
    )


def section_title(title, description=""):
    desc = f'<p class="bsf-sec-desc">{_h(description)}</p>' if description else ""
    html_block(f'<div class="bsf-sec-title">{_h(title)}</div>{desc}')


def render_stepper(labels, current_index, target=None):
    """Horizontal workflow tracker. Steps before ``current_index`` are done."""
    parts = []
    for idx, label in enumerate(labels):
        if idx < current_index:
            state, dot = "done", ""
        elif idx == current_index:
            state, dot = "active", str(idx + 1)
        else:
            state, dot = "", str(idx + 1)
        parts.append(f'<div class="bsf-stp {state}"><span class="dot">{dot}</span>{_h(label)}</div>')
        if idx < len(labels) - 1:
            bar = "done" if idx < current_index else ""
            parts.append(f'<div class="bsf-stp-bar {bar}"></div>')
    html_block(f'<div class="bsf-stepper">{"".join(parts)}</div>', target)


def render_kpis(items):
    """items: list of (label, value) pairs; values are escaped."""
    tiles = "".join(
        f'<div class="bsf-kpi"><div class="k">{_h(k)}</div><div class="v">{_h(v)}</div></div>' for k, v in items
    )
    html_block(f'<div class="bsf-kpis">{tiles}</div>')


def render_empty_state(title, description):
    html_block(
        f'<div class="bsf-empty"><div class="ico"></div><div class="t">{_h(title)}</div>'
        f'<div class="d">{_h(description)}</div></div>'
    )


def render_footer():
    year = datetime.date.today().year
    html_block(
        f"""
        <div class="bsf-footer">
          <span>&copy; {year} <b>{_h(ORG_NAME)}</b> &middot; {_h(DIVISION_NAME)}</span>
          <span>{_h(DATA_CLASSIFICATION)} &mdash; for authorised personnel only</span>
          <span>AI-assisted output is a draft and must be reviewed by a CISD analyst before use.</span>
        </div>
        """
    )


# ---- Severity helpers (gap-analysis table: display only) ------------------------------
SEVERITY_ORDER = ["Critical", "High", "Medium", "Low"]


def _table_cells(line):
    stripped = line.strip()
    if stripped.startswith("|") and stripped.endswith("|") and len(stripped) > 1:
        return stripped[1:-1].split("|")
    return None


def count_severities(markdown_text):
    """Counts rows whose LAST cell is exactly Critical/High/Medium/Low."""
    counts = {name: 0 for name in SEVERITY_ORDER}
    for line in (markdown_text or "").splitlines():
        cells = _table_cells(line)
        if not cells:
            continue
        last = re.sub(r"[*_`]", "", cells[-1]).strip().lower()
        for name in SEVERITY_ORDER:
            if last == name.lower():
                counts[name] += 1
    return counts


def decorate_severity_table(markdown_text):
    """Turns plain severity words in the last column into colored badges. Text is
    neutralised first (< becomes &lt;) so no stray HTML can be injected into the page."""
    safe = (markdown_text or "").replace("<", "&lt;")
    out = []
    for line in safe.splitlines():
        cells = _table_cells(line)
        if cells:
            last = re.sub(r"[*_`]", "", cells[-1]).strip()
            if last.title() in SEVERITY_ORDER:
                cells[-1] = f' <span class="bsf-sev bsf-sev-{last.lower()}">{last.title()}</span> '
                line = "|" + "|".join(cells) + "|"
        out.append(line)
    return "\n".join(out)


def render_severity_summary(counts):
    tiles = "".join(
        f'<div class="bsf-kpi sev sev-{name.lower()}"><div class="k">{name}</div>'
        f'<div class="v">{counts[name]}</div></div>'
        for name in SEVERITY_ORDER
    )
    html_block(f'<div class="bsf-kpis">{tiles}</div>')

import os
from urllib.parse import urlencode
import streamlit as st

# ── Page config: wide layout, no sidebar ──
st.set_page_config(
    page_title="Causal AI Estimating Procurement Cost at Risk in Automotive Supply Chain Disruptions",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ── Hide Streamlit header, footer, menu & all padding ──
st.markdown(
    """
    <style>
        /* Hide the Streamlit header / toolbar */
        header[data-testid="stHeader"] { display: none !important; }
        /* Hide hamburger menu */
        #MainMenu { display: none !important; }
        /* Hide footer */
        footer { display: none !important; }
        /* Hide deploy button */
        .stDeployButton { display: none !important; }
        /* Remove ALL padding from the main block */
        .block-container {
            padding: 0 !important;
            max-width: 100% !important;
        }
        /* Remove top padding from the app view */
        .appview-container .main .block-container {
            padding-top: 0 !important;
            padding-bottom: 0 !important;
            padding-left: 0 !important;
            padding-right: 0 !important;
        }
        /* Make the app view fill the screen */
        .stApp {
            margin: 0;
            padding: 0;
            height: 100vh;
            overflow: hidden;
        }
        html, body {
            margin: 0;
            padding: 0;
            height: 100%;
            overflow: hidden;
        }
        /* Hide sidebar collapse button */
        [data-testid="collapsedControl"] { display: none !important; }
    </style>
    """,
    unsafe_allow_html=True,
)

# ── URL of the Vite front-end (GitHub Pages) + Optional Cloud Backend URL ──
BASE_VITE_URL = "https://prasad07-droid.github.io/counterverse/"

def _resolve_public_api_url() -> str:
    raw = ""
    try:
        raw = str(st.secrets.get("API_BASE_URL", "") or "").strip()
    except Exception:
        raw = ""
    if not raw:
        raw = str(os.getenv("API_BASE_URL", "") or "").strip()
    raw = raw.rstrip("/")
    if raw.startswith("https://") or raw.startswith("http://"):
        return raw
    return ""

_public_api_url = _resolve_public_api_url()
VITE_URL = (
    f"{BASE_VITE_URL}?{urlencode({'api_url': _public_api_url})}"
    if _public_api_url
    else BASE_VITE_URL
)

# ── Full-viewport iframe ──
st.markdown(
    f"""
    <iframe
        src="{VITE_URL}"
        style="
            position: fixed;
            inset: 0;
            width: 100%;
            height: 100vh;
            border: none;
            margin: 0;
            padding: 0;
            overflow: hidden;
            z-index: 999999;
        "
        allowfullscreen
    ></iframe>
    """,
    unsafe_allow_html=True,
)

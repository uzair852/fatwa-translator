import html
from pathlib import Path

import streamlit as st

from pipeline import translate_with_quran_protection
from quran_data import QURAN_AR_DISPLAY

st.set_page_config(page_title="Fatwa Translator", page_icon="🌙", layout="wide")

SAMPLE_FILE = Path(__file__).parent / "sample_fatwa.txt"

# Subtle 8-point star tile for the header background
PATTERN_SVG = (
    "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='60' height='60' "
    "viewBox='0 0 60 60'><g fill='none' stroke='%23c9a227' stroke-opacity='0.18' stroke-width='1'>"
    "<rect x='17' y='17' width='26' height='26'/>"
    "<rect x='17' y='17' width='26' height='26' transform='rotate(45 30 30)'/>"
    "<circle cx='30' cy='30' r='5'/></g></svg>"
)

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Amiri:wght@400;700&family=Amiri+Quran&family=Inter:wght@400;500;600&family=Cormorant+Garamond:wght@600;700&display=swap');

#MainMenu, footer { visibility: hidden; }
[data-testid="stHeader"] { background: transparent; }
.block-container { padding-top: 2rem; max-width: 1400px; }
html, body, [class*="css"] { font-family: 'Inter', sans-serif; }

[data-testid="stSidebar"] {
    background: #0f2a21;
    border-right: 1px solid rgba(201,162,39,.2);
}

/* ---------- Hero header ---------- */
.hero {
    border-radius: 20px;
    padding: 2.2rem 2.5rem;
    background: url("__PATTERN__"), linear-gradient(135deg, #0f3d2e 0%, #1a5a43 55%, #0f3d2e 100%);
    border: 1px solid rgba(201,162,39,.45);
    box-shadow: 0 10px 30px rgba(0,0,0,.35);
    margin-bottom: 1.6rem;
    text-align: center;
}
.hero .bismillah { font-family: 'Amiri', serif; font-size: 1.9rem; color: #e6c65c; }
.hero .title {
    font-family: 'Cormorant Garamond', serif; font-size: 2.9rem; font-weight: 700;
    color: #f5f1e3; letter-spacing: .5px; line-height: 1.1; margin-top: .3rem;
}
.hero .subtitle { color: #cfe0d6; font-size: 1rem; margin-top: .4rem; }
.divider {
    width: 140px; height: 2px; margin: 1rem auto;
    background: linear-gradient(90deg, transparent, #c9a227, transparent);
}
.badge {
    display: inline-block; padding: .25rem .8rem; margin: .2rem; border-radius: 999px;
    font-size: .78rem; background: rgba(201,162,39,.12);
    border: 1px solid rgba(201,162,39,.4); color: #e6c65c;
}

/* ---------- Section labels ---------- */
.section-label {
    font-family: 'Cormorant Garamond', serif; font-size: 1.6rem; font-weight: 700;
    color: #e6c65c; margin: .6rem 0 .5rem;
}

/* ---------- Input ---------- */
.stTextArea textarea {
    direction: rtl;
    font-family: 'Amiri', serif !important;
    font-size: 1.25rem !important;
    line-height: 2 !important;
    background: #0f2a21 !important;
    border: 1px solid rgba(201,162,39,.35) !important;
    border-radius: 14px !important;
}

/* ---------- Buttons ---------- */
div.stButton > button, div.stDownloadButton > button {
    border-radius: 999px; padding: .5rem 1.6rem; font-weight: 600;
    border: 1px solid rgba(201,162,39,.6);
}
button[kind="primary"], [data-testid="stBaseButton-primary"] {
    background: linear-gradient(135deg, #c9a227, #e6c65c) !important;
    color: #0c1f19 !important; border: none !important;
}

/* ---------- Stats row ---------- */
.stats { display: flex; gap: 1rem; margin: 1rem 0 1.2rem; flex-wrap: wrap; }
.stat {
    flex: 1; min-width: 150px; background: rgba(19,46,37,.85);
    border: 1px solid rgba(201,162,39,.25); border-radius: 14px;
    padding: .9rem 1.1rem; text-align: center;
}
.stat .num { font-family: 'Cormorant Garamond', serif; font-size: 2.1rem; font-weight: 700;
             color: #e6c65c; line-height: 1; }
.stat .lbl { font-size: .75rem; color: #9fbfb0; margin-top: .35rem;
             text-transform: uppercase; letter-spacing: .08em; }

/* ---------- Alerts ---------- */
.warn {
    background: rgba(224,145,58,.12); border-left: 4px solid #e0913a; border-radius: 10px;
    padding: .7rem 1rem; margin: .4rem 0; color: #f3d9b8; font-size: .92rem;
}
.ok {
    background: rgba(63,174,122,.12); border-left: 4px solid #3fae7a; border-radius: 10px;
    padding: .7rem 1rem; margin: .4rem 0; color: #cdebd9; font-size: .92rem;
}

/* ---------- Translation panels ---------- */
.panel {
    background: rgba(19,46,37,.85); border: 1px solid rgba(201,162,39,.25);
    border-radius: 18px; padding: 1.4rem 1.6rem; box-shadow: 0 6px 20px rgba(0,0,0,.25);
}
.panel-head {
    display: flex; justify-content: space-between; align-items: center;
    margin-bottom: .9rem; padding-bottom: .6rem; border-bottom: 1px solid rgba(201,162,39,.2);
}
.panel-title { font-family: 'Cormorant Garamond', serif; font-size: 1.45rem; font-weight: 700;
               color: #e6c65c; }
.panel-tag { font-size: .75rem; color: #9fbfb0; }
.arabic {
    direction: rtl; text-align: right; font-family: 'Amiri', serif; font-size: 1.3rem;
    line-height: 2.2; white-space: pre-wrap; color: #f1ede0;
}
.english { font-size: 1.02rem; line-height: 1.85; white-space: pre-wrap; color: #e9efe9; }

/* ---------- Quran verse cards ---------- */
.verse-card {
    background: rgba(15,42,33,.9); border: 1px solid rgba(201,162,39,.2);
    border-left: 4px solid #c9a227; border-radius: 12px; padding: 1rem 1.3rem; margin-bottom: .8rem;
}
.verse-ref { font-weight: 600; color: #e6c65c; }
.chip { display: inline-block; font-size: .72rem; padding: .15rem .6rem; border-radius: 999px;
        margin-left: .5rem; }
.chip-full { background: rgba(63,174,122,.15); color: #8fe0b5; border: 1px solid rgba(63,174,122,.4); }
.chip-partial { background: rgba(224,145,58,.15); color: #f0c08a; border: 1px solid rgba(224,145,58,.4); }
.verse-ar {
    direction: rtl; text-align: right; font-family: 'Amiri Quran', 'Amiri', serif;
    font-size: 1.6rem; line-height: 2.6; color: #f1ede0; margin-top: .4rem;
}
.verse-en { font-style: italic; color: #e9efe9; margin-top: .3rem; line-height: 1.7; }

.footer-note { text-align: center; color: #7f9d8f; font-size: .8rem; margin-top: 2.5rem; }
</style>
""".replace("__PATTERN__", PATTERN_SVG)

st.markdown(CSS, unsafe_allow_html=True)


# ---------- Helpers ----------
def esc(text: str) -> str:
    return html.escape(text)


def load_example():
    if SAMPLE_FILE.exists():
        st.session_state["arabic_input"] = SAMPLE_FILE.read_text(encoding="utf-8").strip()


def clear_all():
    st.session_state["arabic_input"] = ""
    st.session_state.pop("result", None)
    st.session_state.pop("source", None)


# ---------- Sidebar ----------
with st.sidebar:
    st.markdown('<div class="section-label">How it works</div>', unsafe_allow_html=True)
    st.markdown(
        """
1. **Detect Quran verses** in the Arabic and identify each one (surah:ayah) against the full Quran text.
2. **Protect them** by swapping each verse for a placeholder, so the AI never translates or cites the Quran itself.
3. **Translate** the scholar's words in short parts with Gemini.
4. **Restore verses** using the Sahih International translation. For partial quotes, only the quoted part is shown, and it is verified word for word against the official text.
5. **Safety check** for any verse lost or any reference the AI may have added on its own.
        """
    )
    st.markdown('<div class="divider"></div>', unsafe_allow_html=True)
    st.markdown(
        "**Translation model:** Gemini 3.5 Flash (Google)  \n"
        "**Quran text & translation:** Tanzil.net (Uthmani script, Sahih International)"
    )
    st.markdown('<div class="divider"></div>', unsafe_allow_html=True)
    st.caption(
        "This is a research prototype. Machine translations can miss nuance. "
        "Always check against the Arabic original before relying on a ruling."
    )


# ---------- Hero ----------
st.markdown(
    """
    <div class="hero">
        <div class="bismillah">بسم الله الرحمن الرحيم</div>
        <div class="title">Arabic Fatwa Translator</div>
        <div class="subtitle">Faithful English translations of scholarly rulings, with verified Quran references</div>
        <div class="divider"></div>
        <span class="badge">Quran verses never machine-translated</span>
        <span class="badge">Verified Sahih International text</span>
        <span class="badge">Reference safety checks</span>
    </div>
    """,
    unsafe_allow_html=True,
)


# ---------- Input ----------
st.markdown('<div class="section-label">Arabic Fatwa</div>', unsafe_allow_html=True)

b1, b2, _ = st.columns([1, 1, 6])
with b1:
    st.button("Load example", on_click=load_example, use_container_width=True)
with b2:
    st.button("Clear", on_click=clear_all, use_container_width=True)

st.text_area(
    "Arabic fatwa",
    key="arabic_input",
    height=260,
    placeholder="الصق نص الفتوى هنا...",
    label_visibility="collapsed",
)

if st.button("Translate", type="primary"):
    arabic_text = st.session_state.get("arabic_input", "").strip()
    if not arabic_text:
        st.markdown('<div class="warn">Please paste some Arabic text first.</div>',
                    unsafe_allow_html=True)
    else:
        bar = st.progress(0.0, text="Preparing...")

        def on_progress(done, total):
            if done < total:
                bar.progress(done / total, text=f"Translating part {done + 1} of {total}...")
            else:
                bar.progress(1.0, text="Restoring Quran verses...")

        st.session_state["result"] = translate_with_quran_protection(arabic_text, progress=on_progress)
        st.session_state["source"] = arabic_text
        bar.empty()


# ---------- Results ----------
if "result" in st.session_state:
    result = st.session_state["result"]
    source = st.session_state["source"]

    st.markdown(
        f"""
        <div class="stats">
            <div class="stat"><div class="num">{len(result['verses'])}</div><div class="lbl">Distinct Quran verses</div></div>
            <div class="stat"><div class="num">{result['chunks']}</div><div class="lbl">Parts translated</div></div>
            <div class="stat"><div class="num">{len(result['warnings'])}</div><div class="lbl">Warnings</div></div>
            <div class="stat"><div class="num">{result['seconds']:.0f}s</div><div class="lbl">Time taken</div></div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if result["warnings"]:
        for w in result["warnings"]:
            st.markdown(f'<div class="warn">⚠ {esc(w)}</div>', unsafe_allow_html=True)
    else:
        st.markdown('<div class="ok">✓ All checks passed: every verse was restored and no '
                    'references were added by the AI.</div>', unsafe_allow_html=True)

    col_ar, col_en = st.columns(2, gap="large")
    with col_ar:
        st.markdown(
            f"""
            <div class="panel">
                <div class="panel-head">
                    <span class="panel-title">Arabic Original</span>
                    <span class="panel-tag">source text</span>
                </div>
                <div class="arabic">{esc(source)}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col_en:
        st.markdown(
            f"""
            <div class="panel">
                <div class="panel-head">
                    <span class="panel-title">English Translation</span>
                    <span class="panel-tag">machine translation</span>
                </div>
                <div class="english">{esc(result['english'])}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown('<div class="section-label" style="margin-top:1.5rem">Quran Verses</div>',
                unsafe_allow_html=True)
    if not result["verses"]:
        st.markdown('<div class="ok">No Quran verses detected in this text.</div>',
                    unsafe_allow_html=True)
    for v in result["verses"]:
        chip = ('<span class="chip chip-full">full verse</span>' if v["is_full"]
                else '<span class="chip chip-partial">partially quoted in source</span>')
        arabic_verse = QURAN_AR_DISPLAY.get((v["sura"], v["aya"]), "")
        st.markdown(
            f"""
            <div class="verse-card">
                <span class="verse-ref">Quran {v['sura']}:{v['aya']}</span>{chip}
                <div class="verse-ar">{esc(arabic_verse)}</div>
                <div class="verse-en">{esc(v['text'])}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.download_button(
        "Download translation",
        data=result["english"],
        file_name="fatwa_translation.txt",
        mime="text/plain",
    )

st.markdown(
    '<div class="footer-note">Research prototype · Translation by Gemini · '
    'Quran text (Uthmani) and Sahih International translation from Tanzil.net</div>',
    unsafe_allow_html=True,
)
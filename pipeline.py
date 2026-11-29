import re
import time

from quran_data import QURAN_AR, QURAN_EN
from quran_detect import find_vowelled_spans, identify_verse, normalize
from translate import EXTRACT_MODELS, GEMINI_MODELS, SYSTEM_PROMPT, llm_generate

# A written reference right after a verse. Supports both formats:
#   " [الذاريات:56]"   (binbaz.org.sa style)
#   " البقرة/ 190"     (islamqa.info style)
ARABIC_REF_AFTER = re.compile(
    r"\s*(?:\[[^\]\n]{1,40}?:\s*(\d{1,3})\s*\]"
    r"|[\u0621-\u064A]+(?: [\u0621-\u064A]+)?\s*/\s*(\d{1,3}))"
)
# Any "number:number" in the LLM output, e.g. "39:41"
ENGLISH_REF = re.compile(r"\b\d{1,3}\s*:\s*\d{1,3}\b")
# Brackets/parentheses around quoted verses
QUOTE_BRACKETS = re.compile(r"[()\[\]«»{}﴿﴾]")
PLACEHOLDER = re.compile(r"\[\[Q\d+\]\]")

PARAGRAPH_SPLIT = re.compile(r"\n\s*\n")
MAX_CHUNK_CHARS = 4000        # Gemini handles large parts well; fewer parts = more consistent terms
CONTEXT_CHARS = 1500          # how much of the previous translation to show for consistency
MIN_WORDS_TO_WARN_NO_MATCH = 4  # short vowelled prose phrases are ignored silently

EXTRACT_PROMPT = """You are given a Quran verse in Arabic, its official English translation (Sahih International),
and a FRAGMENT of the Arabic verse that a scholar quoted.

Return ONLY the part of the English translation that corresponds to the Arabic fragment -
no more and no less. Copy it EXACTLY, word for word, from the English translation,
keeping its punctuation. Do not rephrase, add, or remove any words.
Output nothing else - no quotes, no explanation.

Example: for verse 51:56 "And I did not create the jinn and mankind except to worship Me."
and the fragment "إلا ليعبدون", the answer is: except to worship Me"""

_extract_cache = {}


# ---------------------------------------------------------------------------
# Partial-verse extraction
# ---------------------------------------------------------------------------
def _alnum_with_positions(s: str):
    """Lowercased letters/digits only, plus each one's position in the original string."""
    chars, positions = [], []
    for i, ch in enumerate(s):
        if ch.isalnum():
            chars.append(ch.lower())
            positions.append(i)
    return "".join(chars), positions


def find_in_official(candidate: str, full_en: str):
    """Locate the model's answer inside the official translation, ignoring case, spaces and
    punctuation. Returns the EXACT official wording for that span, or None if not found."""
    cand, _ = _alnum_with_positions(candidate)
    if len(cand) < 3:
        return None
    official, positions = _alnum_with_positions(full_en)

    search_from = 0
    while True:
        pos = official.find(cand, search_from)
        if pos == -1:
            return None
        start = positions[pos]
        end = positions[pos + len(cand) - 1] + 1
        # Must start and end on word boundaries (no half-words)
        starts_ok = start == 0 or not full_en[start - 1].isalnum()
        ends_ok = end == len(full_en) or not full_en[end].isalnum()
        if starts_ok and ends_ok:
            break
        search_from = pos + 1

    # Keep square brackets balanced, e.g. "[Fighting in] the sacred month"
    span = full_en[start:end]
    if span.count("]") > span.count("[") and start > 0 and full_en[start - 1] == "[":
        start -= 1
    if span.count("[") > span.count("]") and end < len(full_en) and full_en[end] == "]":
        end += 1
    return full_en[start:end]


def extract_partial_translation(fragment_ar: str, sura: int, aya: int):
    """Ask Gemini to pick the matching part of the official translation.
    Returns that part only if it exists in Sahih International, else None."""
    key = (normalize(fragment_ar), sura, aya)
    if key in _extract_cache:
        return _extract_cache[key]

    full_en = QURAN_EN[(sura, aya)]
    user_msg = (
        f"Arabic verse ({sura}:{aya}):\n{QURAN_AR[(sura, aya)]}\n\n"
        f"English translation:\n{full_en}\n\n"
        f"Arabic fragment:\n{fragment_ar}"
    )
    try:
        candidate = llm_generate(EXTRACT_PROMPT, user_msg, models=EXTRACT_MODELS)
        result = find_in_official(candidate, full_en)
    except RuntimeError:
        result = None  # fall back to showing the full verse

    _extract_cache[key] = result
    return result


# ---------------------------------------------------------------------------
# Quran protection
# ---------------------------------------------------------------------------
def protect_quran(text: str):
    """Replace detected Quran verses with [[Q1]], [[Q2]], ... placeholders.
    Returns (protected_text, verses, warnings)."""
    # Pass 1: detect passages, match them, and use any written reference to narrow matches
    candidates = []
    for start, end in find_vowelled_spans(text):
        span = text[start:end]
        matches = identify_verse(span)

        ref = ARABIC_REF_AFTER.match(text, end)
        written_aya = int(ref.group(1) or ref.group(2)) if ref else None
        ref_end = ref.end() if ref else end

        if written_aya is not None and len(matches) > 1:
            narrowed = [m for m in matches if m[1] == written_aya]
            if narrowed:
                matches = narrowed

        candidates.append({
            "start": start, "end": end, "ref_end": ref_end, "span": span,
            "matches": matches, "written_aya": written_aya,
        })

    # Pass 2: resolve remaining ambiguity by preferring verses already identified in this fatwa
    cited = {(c["matches"][0][0], c["matches"][0][1]) for c in candidates if len(c["matches"]) == 1}
    for c in candidates:
        if len(c["matches"]) > 1:
            narrowed = [m for m in c["matches"] if (m[0], m[1]) in cited]
            if len(narrowed) == 1:
                c["matches"] = narrowed

    # Pass 3: build the protected text
    verses = {}
    warnings = []
    pieces = []
    last = 0
    n = 0

    for c in candidates:
        words = len(c["span"].split())
        if len(c["matches"]) != 1:
            if len(c["matches"]) > 1:
                refs = ", ".join(f"{s}:{a}" for s, a, _ in c["matches"][:5])
                warnings.append(f"A Quran passage (chars {c['start']}-{c['end']}) matches several "
                                f"verses ({refs}) and was not protected - check it manually.")
            elif words >= MIN_WORDS_TO_WARN_NO_MATCH:
                warnings.append(f"A vowelled passage (chars {c['start']}-{c['end']}) did not match "
                                f"any verse and was not protected - check it manually.")
            continue

        sura, aya, is_full = c["matches"][0]
        if c["written_aya"] is not None and c["written_aya"] != aya:
            warnings.append(f"Source says verse {c['written_aya']} but the text matches "
                            f"{sura}:{aya} - check it manually.")

        n += 1
        key = f"[[Q{n}]]"
        verses[key] = {"sura": sura, "aya": aya, "is_full": is_full, "fragment": c["span"]}
        pieces.append(text[last:c["start"]])
        pieces.append(f" {key} ")
        last = c["ref_end"]

    pieces.append(text[last:])
    return "".join(pieces), verses, warnings


# ---------------------------------------------------------------------------
# Chunked translation with context for consistent terminology
# ---------------------------------------------------------------------------
def split_into_chunks(text: str, max_chars: int = MAX_CHUNK_CHARS) -> list:
    """Split text at paragraph breaks into chunks of roughly max_chars."""
    paragraphs = [p.strip() for p in PARAGRAPH_SPLIT.split(text) if p.strip()]
    chunks = []
    current = ""
    for p in paragraphs:
        if current and len(current) + len(p) + 2 > max_chars:
            chunks.append(current)
            current = p
        else:
            current = f"{current}\n\n{p}" if current else p
    if current:
        chunks.append(current)
    return chunks


def translate_chunk(arabic_chunk: str, previous_english: str = "") -> str:
    """Translate one chunk, showing the end of the previous translation so terms stay consistent."""
    if not previous_english:
        return llm_generate(SYSTEM_PROMPT, arabic_chunk, models=GEMINI_MODELS)

    # Hide placeholders in the context so the model can't copy them into the new part
    context = PLACEHOLDER.sub("[verse]", previous_english[-CONTEXT_CHARS:])
    user_msg = (
        "CONTEXT - the end of the English translation of the previous part of this same fatwa. "
        "Use the same English terms and transliterations for the same Arabic terms. "
        "Do NOT translate, repeat, or continue this context:\n"
        f"<context>\n{context}\n</context>\n\n"
        "Translate ONLY the following Arabic text. Output only its English translation:\n"
        f"<arabic>\n{arabic_chunk}\n</arabic>"
    )
    english = llm_generate(SYSTEM_PROMPT, user_msg, models=GEMINI_MODELS)
    return re.sub(r"</?(arabic|context)>", "", english).strip()


def check_llm_output(english: str, verses: dict) -> list:
    """Return warnings about missing or duplicated placeholders, or references the LLM invented."""
    warnings = []
    for key in verses:
        count = english.count(key)
        if count == 0:
            warnings.append(f"Placeholder {key} is missing from the translation - a verse may be lost.")
        elif count > 1:
            warnings.append(f"Placeholder {key} appears {count} times - a verse may be duplicated.")
    for ref in ENGLISH_REF.findall(english):
        warnings.append(f"The model added its own reference '{ref}' - check it.")
    return warnings


def restore_quran(english: str, verses: dict) -> str:
    """Replace placeholders with verified Sahih International text and correct references."""
    for key, v in verses.items():
        sura, aya = v["sura"], v["aya"]
        full_en = QURAN_EN[(sura, aya)]

        if v["is_full"]:
            verse_en = full_en
            label = f"[Quran {sura}:{aya}]"
        else:
            fragment_ar = QUOTE_BRACKETS.sub("", v["fragment"]).strip()
            part = extract_partial_translation(fragment_ar, sura, aya)
            if part:
                verse_en = part
                label = f"[Quran {sura}:{aya}]"
            else:
                verse_en = full_en
                label = f"[Quran {sura}:{aya}] (full verse shown; the source quotes only part of it)"

        verse_en = verse_en.replace('"', "'")  # avoid nested double quotes
        english = english.replace(key, f'"{verse_en}" {label}')
    return english


def unique_verses(verses: dict) -> list:
    """One entry per distinct verse, for display."""
    unique = {}
    for v in verses.values():
        k = (v["sura"], v["aya"])
        if k not in unique:
            unique[k] = {"sura": k[0], "aya": k[1], "is_full": v["is_full"], "text": QURAN_EN[k]}
        else:
            unique[k]["is_full"] = unique[k]["is_full"] and v["is_full"]
    return list(unique.values())


def translate_with_quran_protection(arabic_text: str, progress=None) -> dict:
    """Full pipeline. progress(done, total) is called after each chunk if given.
    Returns english text, detected verses, warnings, chunk count, and time taken."""
    start = time.time()

    protected, verses, warnings = protect_quran(arabic_text)
    chunks = split_into_chunks(protected)

    parts = []
    for i, chunk in enumerate(chunks):
        if progress:
            progress(i, len(chunks))
        previous = parts[-1] if parts else ""
        parts.append(translate_chunk(chunk, previous))
    if progress:
        progress(len(chunks), len(chunks))

    english_raw = "\n\n".join(parts)
    warnings += check_llm_output(english_raw, verses)
    english = restore_quran(english_raw, verses)
    english = english.replace("ﷺ", "(peace be upon him)")  # fixes the empty-box display bug

    return {
        "english": english,
        "verses": unique_verses(verses),
        "quotes": len(verses),
        "warnings": warnings,
        "chunks": len(chunks),
        "seconds": time.time() - start,
    }


if __name__ == "__main__":
    with open("sample_fatwa.txt", "r", encoding="utf-8") as f:
        arabic_text = f.read().strip()

    def print_progress(done, total):
        print(f"  {done}/{total} chunks done")

    print("Translating...\n")
    result = translate_with_quran_protection(arabic_text, progress=print_progress)

    print(f"\nQuran quotes protected: {result['quotes']} ({len(result['verses'])} distinct verses)")
    for w in result["warnings"]:
        print("WARNING:", w)

    print("\nEnglish translation:")
    print(result["english"])
    print(f"\nTime taken: {result['seconds']:.1f} seconds")

    with open("sample_fatwa_translated.txt", "w", encoding="utf-8") as f:
        f.write(result["english"])
    print("Saved to sample_fatwa_translated.txt")
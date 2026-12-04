import re
import time

from quran_data import QURAN_AR, QURAN_EN
from quran_detect import (find_vowelled_spans, locate_quote, normalize, ref_label,
                          verse_text_en)
from translate import EXTRACT_MODELS, GEMINI_MODELS, llm_generate, prompt_for

# A written reference right after a quote. Supports:
#   " [الذاريات:56]"            (binbaz.org.sa style)
#   " البقرة/ 190" or "/19:20"  (islamqa.info style, single verse or range)
#   " (32) سورة الإسراء"        (verse number in brackets, optionally followed by the surah name)
ARABIC_REF_AFTER = re.compile(
    r"\s*(?:\[[^\]\n]{1,40}?:\s*(\d{1,3})(?:\s*[-–]\s*\d{1,3})?\s*\]"
    r"|[ء-ي]+(?: [ء-ي]+)?\s*/\s*(\d{1,3})(?:\s*[-–:]\s*\d{1,3})?"
    r"|\(\s*(\d{1,3})\s*\)(?:\s*سورة\s+[ء-ي]+(?:\s[ء-ي]+)?)?)"
)
# Any "number:number" in the LLM output, e.g. "39:41"
ENGLISH_REF = re.compile(r"\b\d{1,3}\s*:\s*\d{1,3}\b")
# Brackets/parentheses around quoted verses
QUOTE_BRACKETS = re.compile(r"[()\[\]«»{}﴿﴾]")
PLACEHOLDER = re.compile(r"\[\[Q\d+\]\]")

PARAGRAPH_SPLIT = re.compile(r"\n\s*\n")
MAX_CHUNK_CHARS = 4000        # Gemini handles large parts well; fewer parts = more consistent terms
CONTEXT_CHARS = 1500          # how much of the previous translation to show for consistency
MIN_WORDS_UNMATCHED = 4       # unmatched vowelled passages this long are counted (usually hadith)
DROPPED_VERSE_NOTE = "[Quran verse not translated - see the Arabic original]"

INVENTED_PLACEHOLDER_REMINDER = (
    "IMPORTANT: your previous answer contained the placeholder(s) {keys}, which do not appear in "
    "the Arabic text. Do not create placeholders. Translate every part of the text, including any "
    "Quran verse that is not already a placeholder.\n\n"
)

EXTRACT_PROMPT = """You are given one or more consecutive Quran verses in Arabic, their official English
translation (Sahih International), and a FRAGMENT of the Arabic that a scholar quoted.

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


def extract_partial_translation(fragment_ar: str, sura: int, first: int, last: int):
    """Ask Gemini to pick the matching part of the official translation of verses first..last.
    Returns that part only if it exists in Sahih International, else None."""
    key = (normalize(fragment_ar), sura, first, last)
    if key in _extract_cache:
        return _extract_cache[key]

    full_ar = " ".join(QURAN_AR[(sura, a)] for a in range(first, last + 1))
    full_en = verse_text_en(sura, first, last)
    user_msg = (
        f"Arabic verse(s) ({ref_label(sura, first, last)}):\n{full_ar}\n\n"
        f"English translation:\n{full_en}\n\n"
        f"Arabic fragment:\n{fragment_ar}"
    )
    try:
        candidate = llm_generate(EXTRACT_PROMPT, user_msg, models=EXTRACT_MODELS)
        result = find_in_official(candidate, full_en)
    except RuntimeError:
        result = None  # fall back to showing the full verse(s)

    _extract_cache[key] = result
    return result


# ---------------------------------------------------------------------------
# Quran protection
# ---------------------------------------------------------------------------
BRACKET_PAIRS = {("(", ")"), ("﴿", "﴾"), ("«", "»"), ("[", "]"), ('"', '"')}


def _expand_brackets(text: str, start: int, end: int):
    """If the quote is wrapped in brackets (possibly with spaces inside), include them."""
    i, j = start, end
    while i > 0 and text[i - 1].isspace():
        i -= 1
    while j < len(text) and text[j].isspace():
        j += 1
    if i > 0 and j < len(text) and (text[i - 1], text[j]) in BRACKET_PAIRS:
        return i - 1, j + 1
    return start, end


def _overlaps_cited(match, cited_verses) -> bool:
    sura, first, last, _ = match
    return any((sura, a) in cited_verses for a in range(first, last + 1))


def protect_quran(text: str):
    """Replace detected Quran quotes with [[Q1]], [[Q2]], ... placeholders.
    Returns (protected_text, verses, warnings, unmatched_count)."""
    # Pass 1: detect passages, locate the quote inside each, use any written reference to narrow
    candidates = []
    unmatched = 0
    for span_start, span_end in find_vowelled_spans(text):
        matches, start, end = locate_quote(text, span_start, span_end)
        if not matches:
            if len(text[span_start:span_end].split()) >= MIN_WORDS_UNMATCHED:
                unmatched += 1  # usually a vowelled hadith - translated normally, not a problem
            continue

        while end > start and text[end - 1] in ".,:;!?،؛":
            end -= 1  # keep punctuation after the quote (e.g. "قوله تعالى (...):") in the text
        fragment = text[start:end]
        start, end = _expand_brackets(text, start, end)
        ref = ARABIC_REF_AFTER.match(text, end)
        written_aya = None
        ref_end = end
        if ref:
            number = next(g for g in ref.groups() if g is not None)
            written_aya = int(number)
            ref_end = ref.end()

        if written_aya is not None and len(matches) > 1:
            narrowed = [m for m in matches if m[1] <= written_aya <= m[2]]
            if narrowed:
                matches = narrowed

        candidates.append({"start": start, "end": end, "ref_end": ref_end,
                           "span": fragment, "matches": matches,
                           "written_aya": written_aya})

    # Pass 2: resolve remaining ambiguity by preferring verses already identified in this text
    cited_verses = set()
    for c in candidates:
        if len(c["matches"]) == 1:
            sura, first, last, _ = c["matches"][0]
            cited_verses.update((sura, a) for a in range(first, last + 1))
    for c in candidates:
        if len(c["matches"]) > 1:
            narrowed = [m for m in c["matches"] if _overlaps_cited(m, cited_verses)]
            if len(narrowed) == 1:
                c["matches"] = narrowed

    # Pass 3: build the protected text
    verses = {}
    warnings = []
    pieces = []
    last_pos = 0
    n = 0

    for c in candidates:
        if len(c["matches"]) != 1:
            refs = ", ".join(ref_label(s, a, b) for s, a, b, _ in c["matches"][:5])
            warnings.append(f"A Quran passage (chars {c['start']}-{c['end']}) matches several "
                            f"verses ({refs}) and was not protected - check it manually.")
            continue

        sura, first, last, is_full = c["matches"][0]
        w = c["written_aya"]
        if w is not None and not (first <= w <= last):
            warnings.append(f"Source says verse {w} but the text matches "
                            f"{ref_label(sura, first, last)} - check it manually.")

        n += 1
        key = f"[[Q{n}]]"
        verses[key] = {"sura": sura, "first": first, "last": last,
                       "is_full": is_full, "fragment": c["span"]}
        pieces.append(text[last_pos:c["start"]])
        pieces.append(f" {key} ")
        last_pos = c["ref_end"]

    pieces.append(text[last_pos:])
    return "".join(pieces), verses, warnings, unmatched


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


def _build_message(arabic_chunk: str, previous_english: str) -> str:
    if not previous_english:
        return arabic_chunk
    # Hide placeholders in the context so the model can't copy them into the new part
    context = PLACEHOLDER.sub("[verse]", previous_english[-CONTEXT_CHARS:])
    return (
        "CONTEXT - the end of the English translation of the previous part of this same fatwa. "
        "Use the same English terms and transliterations for the same Arabic terms. "
        "Do NOT translate, repeat, or continue this context:\n"
        f"<context>\n{context}\n</context>\n\n"
        "Translate ONLY the following Arabic text. Output only its English translation:\n"
        f"<arabic>\n{arabic_chunk}\n</arabic>"
    )


def translate_chunk(arabic_chunk: str, previous_english: str = "") -> str:
    """Translate one chunk, showing the end of the previous translation so terms stay consistent.
    If the model invents placeholders that are not in the chunk (which drops a verse the detector
    missed), the chunk is translated once more with an explicit reminder."""
    system_prompt = prompt_for(arabic_chunk)
    user_msg = _build_message(arabic_chunk, previous_english)
    allowed = set(PLACEHOLDER.findall(arabic_chunk))

    english = llm_generate(system_prompt, user_msg, models=GEMINI_MODELS)
    invented = set(PLACEHOLDER.findall(english)) - allowed
    if invented:
        reminder = INVENTED_PLACEHOLDER_REMINDER.format(keys=", ".join(sorted(invented)))
        english = llm_generate(system_prompt, reminder + user_msg, models=GEMINI_MODELS)
    return re.sub(r"</?(arabic|context)>", "", english).strip()


def check_llm_output(english: str, verses: dict) -> list:
    """Return warnings about missing, duplicated or invented placeholders, or references the LLM
    invented."""
    warnings = []
    for key in sorted(set(PLACEHOLDER.findall(english)) - set(verses)):
        warnings.append(f"The model inserted {key}, which is not a detected verse - a Quran verse "
                        f"the detector missed may have been left out. Check the Arabic.")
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
        sura, first, last = v["sura"], v["first"], v["last"]
        full_en = verse_text_en(sura, first, last)
        label = f"[Quran {ref_label(sura, first, last)}]"

        if v["is_full"]:
            verse_en = full_en
        else:
            fragment_ar = QUOTE_BRACKETS.sub("", v["fragment"]).strip()
            part = extract_partial_translation(fragment_ar, sura, first, last)
            if part:
                verse_en = part
            else:
                verse_en = full_en
                label += " (full verse shown; the source quotes only part of it)"

        verse_en = verse_en.replace('"', "'")  # avoid nested double quotes
        english = english.replace(key, f'"{verse_en}" {label}')
    # Any placeholder left now was invented by the model; never show it as a bare [[Qn]]
    return PLACEHOLDER.sub(DROPPED_VERSE_NOTE, english)


def unique_verses(verses: dict) -> list:
    """One entry per distinct verse (quotes spanning several verses are listed verse by verse)."""
    unique = {}
    for v in verses.values():
        for aya in range(v["first"], v["last"] + 1):
            k = (v["sura"], aya)
            if k not in unique:
                unique[k] = {"sura": k[0], "aya": aya, "is_full": v["is_full"], "text": QURAN_EN[k]}
            else:
                unique[k]["is_full"] = unique[k]["is_full"] and v["is_full"]
    return list(unique.values())


def translate_with_quran_protection(arabic_text: str, progress=None) -> dict:
    """Full pipeline. progress(done, total) is called after each chunk if given.
    Returns english text, detected verses, warnings, chunk count, and time taken."""
    start = time.time()

    protected, verses, warnings, unmatched = protect_quran(arabic_text)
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
        "unmatched_passages": unmatched,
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
    print(f"Unmatched vowelled passages (usually hadith): {result['unmatched_passages']}")
    for w in result["warnings"]:
        print("WARNING:", w)

    print("\nEnglish translation:")
    print(result["english"])
    print(f"\nTime taken: {result['seconds']:.1f} seconds")

    with open("sample_fatwa_translated.txt", "w", encoding="utf-8") as f:
        f.write(result["english"])
    print("Saved to sample_fatwa_translated.txt")

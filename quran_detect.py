"""Detect Quran quotations in Arabic text and identify them against the full Quran (Tanzil).

Version 2 improvements:
- Spelling variants are unified (e.g. الزنا / الزنى, ءاخر / آخر).
- Quotes that span several consecutive verses are matched (e.g. 25:69-70).
- Short unvowelled words (e.g. لا, إلا) and verse numbers like (68) no longer break a quote apart.
- If a passage has a few extra words at its edges, the quote inside it is still found.
"""
import re
from collections import defaultdict

from quran_data import QURAN_AR, QURAN_EN

# Arabic diacritics (harakat, tanween, shadda, sukun, superscript alef, Quranic marks)
DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭ]")
ARABIC_LETTER = re.compile(r"[ء-ي]")
WORD = re.compile(r"\S+")
OPEN_BRACKETS = "(﴿«["
CLOSE_BRACKETS = ")﴾»]"
ATTACHED_NUMBER = re.compile(r"[(\[﴿][0-9\u0660-\u0669]+[)\]﴾]$")            # word(69)
VERSE_NUMBER = re.compile(r"^[(\[﴿]?[0-9\u0660-\u0669]+[)\]﴾]?[.,:،]?$")   # e.g. (68)  ٦٨  [69]

MIN_MATCH_CHARS = 8        # shortest normalised text accepted as a Quran match
MAX_BRIDGE_LETTERS = 3     # unvowelled words up to this length may sit inside a quote (لا, إلا, من)
MAX_BRIDGE_IN_A_ROW = 2
MAX_EDGE_TRIM = 3          # words that may be trimmed from each edge when searching for the quote
MIN_TRIMMED_WORDS = 3      # a trimmed quote must keep at least this many words...
MIN_TRIMMED_SHARE = 0.6    # ...and at least this share of the passage's words (avoids short common phrases)


def normalize(text: str) -> str:
    """Strip diacritics and unify spelling variants so fatwa text can match Tanzil text."""
    text = DIACRITICS.sub("", text)
    text = text.replace("ـ", "")                  # tatweel
    text = text.replace("ءا", "ا")                      # Uthmani-style ءامنوا / ءاخر
    text = re.sub("[إأآٱ]", "ا", text)                  # alef variants
    text = text.replace("ة", "ه")
    text = re.sub(r"[^ء-ي\s]", " ", text)     # keep Arabic letters only (drops (68), *, etc.)
    text = re.sub(r"\s+", " ", text).strip()
    # Word-final alef / alef maqsura / ya are written inconsistently (الزنا / الزنى, على / علي)
    return " ".join(re.sub("[اىي]$", "ي", w) for w in text.split())


# ---------------------------------------------------------------------------
# Index: each surah as one normalised string, with the position where each verse starts
# ---------------------------------------------------------------------------
_by_sura = defaultdict(list)
for (_sura, _aya), _text in sorted(QURAN_AR.items()):
    _by_sura[_sura].append((_aya, normalize(_text)))

SURA_TEXT = {}     # sura -> " verse1 verse2 ... "
VERSE_STARTS = {}  # sura -> list of (start_position, end_position, aya)
for _sura, _verses in _by_sura.items():
    position = 1
    parts, starts = [], []
    for _aya, _norm in _verses:
        starts.append((position, position + len(_norm), _aya))
        parts.append(_norm)
        position += len(_norm) + 1
    SURA_TEXT[_sura] = " " + " ".join(parts) + " "
    VERSE_STARTS[_sura] = starts

# Kept for older code that expects per-verse normalised text
QURAN_NORM = {ref: normalize(text) for ref, text in QURAN_AR.items()}


def _verse_range(sura: int, start: int, end: int):
    """Map a character range inside SURA_TEXT[sura] to (first_aya, last_aya, is_full)."""
    first = last = None
    full_start = full_end = False
    for v_start, v_end, aya in VERSE_STARTS[sura]:
        if first is None and start < v_end:
            first = aya
            full_start = start == v_start
        if v_start < end:
            last = aya
            full_end = end == v_end
    return first, last, (full_start and full_end)


# ---------------------------------------------------------------------------
# Finding candidate quotes (vowelled passages)
# ---------------------------------------------------------------------------
def _word_kind(word: str) -> str:
    """'vowelled', 'bridge' (short unvowelled word), 'neutral' (verse number or ornament inside a
    quote), 'break' (a lone bracket or other punctuation that ends a quote), or 'plain'."""
    letters = len(ARABIC_LETTER.findall(word))
    if letters == 0:
        if VERSE_NUMBER.match(word) or word in ("*", "۞"):
            return "neutral"
        return "break"
    if DIACRITICS.search(word):
        return "vowelled"
    if letters <= MAX_BRIDGE_LETTERS:
        return "bridge"
    return "plain"


def find_vowelled_spans(text: str, min_words: int = 2, min_avg_marks: float = 1.5):
    """Find runs of vowelled words (likely quotes). Short unvowelled words and verse numbers inside
    a run don't break it. Returns a list of (start_char, end_char)."""
    words = [(m, _word_kind(m.group())) for m in WORD.finditer(text)]
    spans = []
    i = 0
    while i < len(words):
        if words[i][1] != "vowelled":
            i += 1
            continue
        run = [i]
        j = i + 1
        bridges = 0
        while j < len(words):
            last_word = words[run[-1]][0].group().rstrip(".,:;،؛")
            if last_word.endswith(tuple(CLOSE_BRACKETS)) and not ATTACHED_NUMBER.search(last_word):
                break  # a closing bracket ends the quote (but not a verse number like مُهَانًا(69))
            kind = words[j][1]
            if words[j][0].group().startswith(tuple(OPEN_BRACKETS)) and kind != "neutral":
                break  # an opening bracket starts a new quote
            if kind == "vowelled":
                run.append(j)
                bridges = 0
            elif kind in ("bridge", "neutral") and bridges < MAX_BRIDGE_IN_A_ROW:
                bridges += 1 if kind == "bridge" else 0
            else:
                break
            j += 1
        vowelled = [words[k][0] for k in run]
        if len(vowelled) >= min_words:
            marks = sum(len(DIACRITICS.findall(m.group())) for m in vowelled)
            if marks / len(vowelled) >= min_avg_marks:
                spans.append((vowelled[0].start(), vowelled[-1].end()))
        i = run[-1] + 1
    return spans


# ---------------------------------------------------------------------------
# Identifying a passage
# ---------------------------------------------------------------------------
def identify_quote(arabic_span: str):
    """Return a list of (sura, first_aya, last_aya, is_full) whose text contains this passage
    as whole words. Works across consecutive verses."""
    span_norm = normalize(arabic_span)
    if len(span_norm) < MIN_MATCH_CHARS:
        return []
    needle = f" {span_norm} "
    matches = []
    for sura, haystack in SURA_TEXT.items():
        position = haystack.find(needle)
        while position != -1:
            start, end = position + 1, position + 1 + len(span_norm)
            first, last, is_full = _verse_range(sura, start, end)
            matches.append((sura, first, last, is_full))
            position = haystack.find(needle, position + 1)
    return matches


def identify_verse(arabic_span: str):
    """Backward-compatible wrapper: single-verse matches as (sura, aya, is_full)."""
    return [(s, a1, full) for s, a1, a2, full in identify_quote(arabic_span) if a1 == a2]


def locate_quote(text: str, start: int, end: int):
    """Identify the quote inside text[start:end], trimming up to MAX_EDGE_TRIM words from each edge
    if the whole passage doesn't match. Returns (matches, quote_start, quote_end)."""
    words = list(WORD.finditer(text[start:end]))
    for total_trim in range(0, 2 * MAX_EDGE_TRIM + 1):
        for left in range(0, min(total_trim, MAX_EDGE_TRIM) + 1):
            right = total_trim - left
            kept = len(words) - left - right
            if right > MAX_EDGE_TRIM or kept < 2:
                continue
            if total_trim > 0 and (kept < MIN_TRIMMED_WORDS or kept < MIN_TRIMMED_SHARE * len(words)):
                continue
            q_start = start + words[left].start()
            q_end = start + words[len(words) - right - 1].end()
            matches = identify_quote(text[q_start:q_end])
            if matches:
                return matches, q_start, q_end
    return [], start, end


def verse_text_en(sura: int, first: int, last: int) -> str:
    return " ".join(QURAN_EN[(sura, a)] for a in range(first, last + 1))


def ref_label(sura: int, first: int, last: int) -> str:
    return f"{sura}:{first}" if first == last else f"{sura}:{first}-{last}"


if __name__ == "__main__":
    with open("sample_fatwa.txt", "r", encoding="utf-8") as f:
        fatwa = f.read()

    spans = find_vowelled_spans(fatwa)
    print(f"Vowelled passages found: {len(spans)}\n")
    for i, (start, end) in enumerate(spans, 1):
        matches, q_start, q_end = locate_quote(fatwa, start, end)
        print(f"--- Passage {i} (chars {start}-{end}) ---")
        if not matches:
            print("No Quran match found (probably hadith or other quoted text)")
        elif len(matches) > 1:
            print(f"AMBIGUOUS: matches {[ref_label(s, a, b) for s, a, b, _ in matches[:5]]}")
        else:
            s, a, b, full = matches[0]
            print(f"Match: {ref_label(s, a, b)} ({'full' if full else 'partial'})")
            print("EN:", verse_text_en(s, a, b))
        print()

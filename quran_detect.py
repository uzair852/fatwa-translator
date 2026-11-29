import re
from quran_data import QURAN_AR, QURAN_EN

# Arabic diacritics (harakat, tanween, shadda, sukun, superscript alef, Quranic marks)
DIACRITICS = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]")
WORD = re.compile(r"\S+")


def normalize(text: str) -> str:
    """Strip diacritics and unify letter forms so fatwa text can match Tanzil text."""
    text = DIACRITICS.sub("", text)
    text = text.replace("\u0640", "")             # tatweel
    text = re.sub("[إأآٱ]", "ا", text)            # alef variants
    text = text.replace("ى", "ي").replace("ة", "ه")
    text = re.sub(r"[^\u0621-\u064A\s]", " ", text)  # keep Arabic letters only
    return re.sub(r"\s+", " ", text).strip()


# Pre-normalize all verses once (padded with spaces so matches respect word boundaries)
QURAN_NORM = {ref: normalize(text) for ref, text in QURAN_AR.items()}
QURAN_PADDED = {ref: f" {v} " for ref, v in QURAN_NORM.items()}


def find_vowelled_spans(text: str, min_words: int = 2, min_avg_marks: float = 1.5):
    """Find runs of consecutive vowelled words (likely Quran quotes).
    Returns a list of (start_char, end_char)."""
    spans = []
    run = []  # list of (match, mark_count)

    def close_run():
        if len(run) >= min_words:
            total_marks = sum(m for _, m in run)
            if total_marks / len(run) >= min_avg_marks:
                spans.append((run[0][0].start(), run[-1][0].end()))
        run.clear()

    for w in WORD.finditer(text):
        marks = len(DIACRITICS.findall(w.group()))
        if marks >= 1:
            run.append((w, marks))
        else:
            close_run()
    close_run()
    return spans


def identify_verse(arabic_span: str, min_chars: int = 8):
    """Return a list of (sura, aya, is_full) whose text contains this span as whole words."""
    span_norm = normalize(arabic_span)
    if len(span_norm) < min_chars:
        return []
    padded = f" {span_norm} "
    matches = []
    for ref, verse_padded in QURAN_PADDED.items():
        if padded in verse_padded:
            matches.append((ref[0], ref[1], span_norm == QURAN_NORM[ref]))
    return matches


if __name__ == "__main__":
    with open("sample_fatwa.txt", "r", encoding="utf-8") as f:
        fatwa = f.read()

    spans = find_vowelled_spans(fatwa)
    print(f"Vowelled passages found: {len(spans)}\n")

    for i, (start, end) in enumerate(spans, 1):
        span_text = fatwa[start:end]
        matches = identify_verse(span_text)
        print(f"--- Passage {i} (chars {start}-{end}, {len(span_text.split())} words) ---")
        if not matches:
            print("No Quran match found")
        elif len(matches) > 1:
            print(f"AMBIGUOUS: matches {[(s, a) for s, a, _ in matches]}")
        else:
            sura, aya, is_full = matches[0]
            status = "full verse" if is_full else "partial verse"
            print(f"Match: {sura}:{aya} ({status})")
            print("EN:", QURAN_EN[(sura, aya)])
        print()
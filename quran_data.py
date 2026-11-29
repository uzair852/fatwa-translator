from pathlib import Path

DATA_DIR = Path(__file__).parent


def load_tanzil_file(path) -> dict:
    """Load a Tanzil 'sura|aya|text' file into {(sura, aya): text}."""
    verses = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            # Skip blank lines and Tanzil's copyright/comment lines
            if not line or line.startswith("#"):
                continue
            parts = line.split("|", 2)
            if len(parts) != 3:
                continue
            sura, aya, text = parts
            verses[(int(sura), int(aya))] = text
    return verses


# Plain text (no diacritics) - used for MATCHING verses
QURAN_AR = load_tanzil_file(DATA_DIR / "quran-simple-clean.txt")

# Sahih International English translation
QURAN_EN = load_tanzil_file(DATA_DIR / "en.sahih.txt")

# Uthmani script with full harakat - used for DISPLAY only
_uthmani_file = DATA_DIR / "quran-uthmani.txt"
QURAN_AR_DISPLAY = load_tanzil_file(_uthmani_file) if _uthmani_file.exists() else QURAN_AR


if __name__ == "__main__":
    print(f"Arabic (plain) verses loaded:   {len(QURAN_AR)}")
    print(f"Arabic (Uthmani) verses loaded: {len(QURAN_AR_DISPLAY)}")
    print(f"English verses loaded:          {len(QURAN_EN)}")

    for ref in [(51, 56), (21, 25)]:
        print(f"\n--- {ref[0]}:{ref[1]} ---")
        print("EN:", QURAN_EN[ref])
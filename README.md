# Arabic Fatwa Translator

A web app that translates Arabic fatwas (scholarly Islamic rulings) into faithful English, while making sure every Quran verse quoted inside them is shown in a recognised translation with a verified reference. The scholar's own words are translated by an LLM, but Quran verses are never machine-translated: they are detected, protected, and restored from the official Sahih International translation. Anything that can't be verified is flagged.

Built as an independent project, November 2026.

| Translator | Verified Quran verses |
|---|---|
| ![Translator](screenshots/translator.png) | ![Quran verses](screenshots/quran-verses.png) |

## Features

- **Faithful translation:** keeps every attribution, quotation, hadith and citation, transliterates names and book titles, and keeps technical terms consistent throughout
- **Quran verse detection:** finds vowelled passages in the Arabic and identifies each one (surah:ayah) against all 6,236 verses
- **Verses never machine-translated:** each verse is replaced with a placeholder before translation and restored afterwards with the Sahih International text and a correct reference
- **Exact partial quotes:** when a scholar quotes only part of a verse, only that part is shown, checked word for word against the official translation
- **Safety checks:** warns about lost or duplicated verses, references the model added on its own, verse-number mismatches, and passages that couldn't be identified
- **Side-by-side review:** Arabic and English shown together, plus each verse in Uthmani script with harakat
- **Resilient API use:** retries, fallback models and per-call time limits when Gemini is busy

## Architecture

```
Arabic fatwa (pasted into app.py)
   │
   ▼
quran_detect.py ── finds vowelled passages ──► matches them against 6,236 verses (Tanzil)
   │
   ▼
pipeline.py
   ├─ protect: verses → [[Q1]], [[Q2]], …
   ├─ split into parts (~4,000 characters)
   ├─ translate.py → Gemini 3.5 Flash (fallback models, retries, 120 s limit)
   │       └─ end of previous part passed as context for consistent terms
   ├─ safety checks: lost/duplicated verses, invented references
   └─ restore: Sahih International text + verified reference
          └─ partial quotes: Gemini Flash-Lite picks the span → verified against the official text
   │
   ▼
Streamlit UI: Arabic | English side by side, verse cards (Uthmani), warnings, download
```

## Tech Stack

| Component | Technology |
|---|---|
| Web interface | Streamlit with custom CSS |
| Translation | Gemini 3.5 Flash via the Gemini API (falls back to other current Gemini models) |
| Partial-quote extraction | Gemini Flash-Lite, verified in code |
| Quran text and translation | Tanzil.net (Simple Clean, Uthmani, Sahih International) |
| Verse detection | Python (regex, Unicode normalisation) |
| Configuration | python-dotenv |

## Model Comparison

| Model | Result on a full fatwa |
|---|---|
| Helsinki-NLP opus-mt-ar-en | Mistranslated core terms ("scientists" for scholars) |
| NLLB-200 600M | Better, but still mistranslated key terms |
| Qwen 2.5 7B (local) | Dropped a paragraph, reversed a meaning, invented Quran references; ~9 min |
| **Gemini 3.5 Flash** | **Complete and faithful; ~1 min, zero warnings** |

## Running Locally

1. Clone the repo and install dependencies (Python 3.11):
   ```
   git clone https://github.com/uzair852/fatwa-translator.git
   cd fatwa-translator
   pip install -r requirements.txt
   ```
2. Download the Sahih International translation from [tanzil.net/trans](https://tanzil.net/trans/) (English → Sahih International, "Text with aya numbers") and save it in the project folder as `en.sahih.txt`. It isn't included in this repo for copyright reasons. The Arabic Quran files are included.
3. Create a `.env` file with a Gemini API key (free from [Google AI Studio](https://aistudio.google.com)):
   ```
   GEMINI_API_KEY=your_key_here
   ```
4. Start the app:
   ```
   streamlit run app.py
   ```
5. Open http://localhost:8501, paste an Arabic fatwa (or click **Load example**) and click **Translate**.

## Known Limitations

- **Vowelled verses only:** detection relies on verses being printed with harakat. It has been tested on binbaz.org.sa and islamqa.info; unvowelled quotations are translated by the model instead.
- **Hadith not verified:** hadith and other quotations are translated by the model, not checked against a source.
- **Span choice:** verification guarantees partial-quote text is genuine Sahih International wording, not that the exact right span was chosen.
- **Free-tier API:** speed varies with Gemini demand, and Google may use free-tier inputs to improve its products, so only use public texts.
- **One fatwa at a time:** results aren't stored.

Next steps would be hadith verification and a searchable question-and-answer tool over translated fatwas (RAG).

## Documentation

See [Fatwa_Translator_Solution_Document.pdf](Fatwa_Translator_Solution_Document.pdf) for the full design write-up.

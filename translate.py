import os
import time

from dotenv import load_dotenv
from google import genai

load_dotenv()  # reads GEMINI_API_KEY from .env

# Models tried in order (falls back if one is busy, slow, rate-limited, or unavailable).
# gemini-3.5-flash first: it was the fastest in testing.
GEMINI_MODELS = ["gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.7-flash"]        # translation
EXTRACT_MODELS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"]  # verse extraction

REQUEST_TIMEOUT_MS = 120_000  # give up on a single attempt after 120 seconds

# Error markers that mean "try again later" rather than "your request is wrong"
RETRYABLE_MARKERS = ("429", "RESOURCE_EXHAUSTED", "500", "INTERNAL",
                     "503", "UNAVAILABLE", "overloaded", "high demand")
TIMEOUT_MARKERS = ("timed out", "Timeout", "timeout", "DEADLINE_EXCEEDED", "504")
NOT_FOUND_MARKERS = ("404", "NOT_FOUND")

SYSTEM_PROMPT = """You translate Islamic scholarly texts (fatwas and the tafsir quotations inside them)
from Arabic into clear, faithful English.

Faithfulness (most important):
- Translate EVERYTHING. Never skip or summarise any sentence, quotation, list, hadith, or citation.
- Do not add anything that is not in the Arabic: no explanations, no extra honorifics, no labels.
- Keep every attribution exactly: who said what, and whom they quoted
  (e.g. "al-Tabari said: Ibn Abbas said: ...").
- If the text is cut off or ends with "...", stop there and keep the "...".
  Never complete a sentence, verse, or hadith.
- Never add Quran or hadith references that are not written in the Arabic.

Placeholders:
- [[Q1]], [[Q2]], ... each stand for a Quran verse. Copy each one exactly, in the same position.
  Do not translate, explain, or add any verse text or reference around them.

Labels and structure:
- Only write "Q:" or "A:" where the Arabic itself has a label: "السؤال" or "س:" = Q:,
  "الجواب" or "ج:" = A:. Never add labels anywhere else.
- Keep the paragraph structure of the Arabic.

Names, books, citations:
- Transliterate names of people and books in standard academic form
  (e.g. al-Sa'di, Ibn 'Uthaymin, Tafsir al-Tabari). Never translate a book title word by word,
  and never replace one name with another.
- Keep citation details exactly: volume/page such as (3/ 291), editor notes, fatwa numbers.
- Translate honorific phrases where they appear (e.g. رحمه الله = may Allah have mercy on him).

Terminology:
- العلماء = scholars. الكفار / الكافرين = disbelievers.
- Rulings: واجب = obligatory, مستحب = recommended, مكروه = disliked, مباح = permissible, حرام = forbidden.
- For technical terms (fiqh, usul, tafsir, rhetoric), give an English rendering followed by the
  transliteration in parentheses, e.g. "abrogation (naskh)".
- Use the same English word for the same Arabic term throughout.

Output ONLY the English translation, nothing else."""

_api_key = os.environ.get("GEMINI_API_KEY")
if not _api_key:
    raise SystemExit("GEMINI_API_KEY not found - check your .env file is in the project folder.")
_client = genai.Client(api_key=_api_key, http_options={"timeout": REQUEST_TIMEOUT_MS})


def _log(message: str) -> None:
    print(f"[gemini {time.strftime('%H:%M:%S')}] {message}", flush=True)


def llm_generate(system_prompt: str, user_text: str, models=GEMINI_MODELS,
                 retries_per_model: int = 3) -> str:
    """Call Gemini. On busy/rate-limit errors, waits and retries; on timeouts or missing models,
    moves straight to the next model. Prints one line per attempt to the terminal."""
    label = "translate" if models == GEMINI_MODELS else "extract"
    call_start = time.time()
    errors = []  # (model, short reason) for each model that failed

    for model in models:
        for attempt in range(retries_per_model):
            attempt_start = time.time()
            try:
                response = _client.models.generate_content(
                    model=model,
                    contents=user_text,
                    config={"system_instruction": system_prompt},
                )
                text = (response.text or "").strip()
                if not text:
                    raise RuntimeError(f"{model} returned an empty response")
                _log(f"{label}: {model} OK in {time.time() - attempt_start:.1f}s "
                     f"(attempt {attempt + 1}, total {time.time() - call_start:.1f}s)")
                return text
            except Exception as e:  # noqa: BLE001 - we inspect the message below
                msg = f"{type(e).__name__}: {e}"
                took = time.time() - attempt_start

                if any(m in msg for m in TIMEOUT_MARKERS):
                    _log(f"{label}: {model} TOO SLOW (no answer after {took:.0f}s) - moving to next model")
                    errors.append((model, "too slow"))
                    break  # retrying a slow model wastes time - try the next one

                if any(m in msg for m in RETRYABLE_MARKERS) or "empty response" in msg:
                    if attempt < retries_per_model - 1:
                        wait = 10 * (attempt + 1)  # 10s, then 20s
                        _log(f"{label}: {model} BUSY after {took:.1f}s - waiting {wait}s "
                             f"({msg[:70]})")
                        time.sleep(wait)
                        continue
                    _log(f"{label}: {model} still busy - moving to next model")
                    errors.append((model, "busy or rate-limited"))
                    break  # still failing - try the next model

                if any(m in msg for m in NOT_FOUND_MARKERS):
                    _log(f"{label}: {model} NOT AVAILABLE - moving to next model")
                    errors.append((model, "not available"))
                    break  # model not available - try the next model

                _log(f"{label}: {model} ERROR - {msg[:120]}")
                raise  # a real error (e.g. bad key) - show it

    summary = "; ".join(f"{m}: {reason}" for m, reason in errors)
    raise RuntimeError(f"All Gemini models failed ({summary}). Please try again in a few minutes.")


def translate_fatwa(arabic_text: str) -> str:
    """Translate one chunk of a fatwa."""
    return llm_generate(SYSTEM_PROMPT, arabic_text, models=GEMINI_MODELS)


if __name__ == "__main__":
    with open("sample_fatwa.txt", "r", encoding="utf-8") as f:
        arabic_text = f.read().strip()

    print(f"Arabic length: {len(arabic_text)} characters")
    print("Translating...\n")

    start = time.time()
    english_text = translate_fatwa(arabic_text)
    elapsed = time.time() - start

    print("English translation (Gemini):")
    print(english_text)
    print(f"\nTime taken: {elapsed:.1f} seconds")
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
MAX_COOLDOWN_SECONDS = 900    # a rate-limited model is skipped for up to 15 minutes

# Error markers that mean "try again later" rather than "your request is wrong"
QUOTA_MARKERS = ("429", "RESOURCE_EXHAUSTED")
OVERLOADED_MARKERS = ("500", "INTERNAL", "503", "UNAVAILABLE", "overloaded", "high demand")
NETWORK_MARKERS = ("RemoteProtocolError", "Server disconnected", "ConnectError", "ReadError",
                   "WriteError", "Connection reset", "ConnectionError", "RemoteDisconnected")
TIMEOUT_MARKERS = ("timed out", "Timeout", "timeout", "DEADLINE_EXCEEDED", "504")
NOT_FOUND_MARKERS = ("404", "NOT_FOUND")

SYSTEM_PROMPT_BASE = """You translate Islamic scholarly texts (fatwas and the tafsir quotations inside them)
from Arabic into clear, faithful English.

Faithfulness (most important):
- Translate EVERYTHING. Never skip or summarise any sentence, quotation, list, hadith, verse, or citation.
- Do not add anything that is not in the Arabic: no explanations, no extra honorifics, no labels.
- Keep every attribution exactly: who said what, and whom they quoted
  (e.g. "al-Tabari said: Ibn Abbas said: ...").
- If the text is cut off or ends with "...", stop there and keep the "...".
  Never complete a sentence, verse, or hadith.
- Never add Quran or hadith references that are not written in the Arabic.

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

# Added only when the text actually contains placeholders. Mentioning placeholders when there are
# none made the model invent [[Q1]] in place of Quran verses the detector had missed, which
# silently dropped those verses from the translation.
PLACEHOLDER_RULES = """

Placeholders:
- This text contains placeholders [[Q1]], [[Q2]], ... Each stands for a Quran verse that will be
  inserted later. Copy each one exactly, once, in the same position. Do not translate, explain,
  or add any verse text or reference around them.
- Use ONLY the placeholders that appear in the text. Never create a new placeholder.
- Any Quran verse in the text that is NOT already a placeholder must be translated like the rest
  of the text. Never replace it with a placeholder and never leave it out."""

SYSTEM_PROMPT = SYSTEM_PROMPT_BASE + PLACEHOLDER_RULES  # kept for backward compatibility


def prompt_for(text: str) -> str:
    """System prompt for one piece of text: placeholder rules only if it has placeholders."""
    return SYSTEM_PROMPT_BASE + PLACEHOLDER_RULES if "[[Q" in text else SYSTEM_PROMPT_BASE

_api_key = os.environ.get("GEMINI_API_KEY")
if not _api_key:
    raise SystemExit("GEMINI_API_KEY not found - check your .env file is in the project folder.")
_client = genai.Client(api_key=_api_key, http_options={"timeout": REQUEST_TIMEOUT_MS})

# Rate-limited models are skipped for a while instead of being waited on for every request
_cooldown_until = {}   # model -> time.time() when it may be tried again
_strikes = {}          # model -> consecutive rate-limit failures


def _log(message: str) -> None:
    print(f"[gemini {time.strftime('%H:%M:%S')}] {message}", flush=True)


def _cool_down(model: str) -> None:
    _strikes[model] = _strikes.get(model, 0) + 1
    seconds = min(60 * 2 ** (_strikes[model] - 1), MAX_COOLDOWN_SECONDS)  # 1, 2, 4, 8, 15 min
    _cooldown_until[model] = time.time() + seconds
    _log(f"{model}: rate-limited - skipping it for {seconds // 60} min")


def llm_generate(system_prompt: str, user_text: str, models=GEMINI_MODELS,
                 retries_per_model: int = 3) -> str:
    """Call Gemini with retries and fallbacks:
    - rate-limited (429): skip that model for a while and use the next one straight away
    - busy (503), network drops, or slow: wait briefly and retry, then move to the next model
    - not available (404): move to the next model
    Prints one line per event to the terminal so slow runs can be diagnosed."""
    label = "translate" if models == GEMINI_MODELS else "extract"
    call_start = time.time()
    errors = []  # (model, short reason) for each model that failed

    for _pass in range(3):
        tried_any = False
        for model in models:
            if time.time() < _cooldown_until.get(model, 0):
                continue  # still cooling down after a rate limit
            tried_any = True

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
                    _strikes[model] = 0
                    _log(f"{label}: {model} OK in {time.time() - attempt_start:.1f}s "
                         f"(attempt {attempt + 1}, total {time.time() - call_start:.1f}s)")
                    return text
                except Exception as e:  # noqa: BLE001 - we inspect the message below
                    msg = f"{type(e).__name__}: {e}"
                    took = time.time() - attempt_start

                    if any(m in msg for m in QUOTA_MARKERS):
                        if attempt == 0:
                            time.sleep(5)  # a per-minute limit may clear in seconds
                            continue
                        _cool_down(model)
                        errors.append((model, "rate-limited"))
                        break

                    if any(m in msg for m in TIMEOUT_MARKERS):
                        _log(f"{label}: {model} TOO SLOW (no answer after {took:.0f}s) - next model")
                        errors.append((model, "too slow"))
                        break

                    if (any(m in msg for m in OVERLOADED_MARKERS + NETWORK_MARKERS)
                            or "empty response" in msg):
                        if attempt < retries_per_model - 1:
                            wait = 10 * (attempt + 1)  # 10s, then 20s
                            _log(f"{label}: {model} BUSY/NETWORK after {took:.1f}s - waiting {wait}s "
                                 f"({msg[:70]})")
                            time.sleep(wait)
                            continue
                        _log(f"{label}: {model} still failing - next model")
                        errors.append((model, "busy or network error"))
                        break

                    if any(m in msg for m in NOT_FOUND_MARKERS):
                        _log(f"{label}: {model} NOT AVAILABLE - next model")
                        errors.append((model, "not available"))
                        break

                    _log(f"{label}: {model} ERROR - {msg[:120]}")
                    raise  # a real error (e.g. bad key) - show it

        if tried_any:
            break
        # Every model is cooling down: wait for the first one to become available again
        wait = max(1, min(_cooldown_until.get(m, 0) for m in models) - time.time())
        _log(f"{label}: all models are rate-limited - waiting {wait / 60:.1f} min")
        time.sleep(wait)

    summary = "; ".join(f"{m}: {reason}" for m, reason in errors) or "all models rate-limited"
    raise RuntimeError(f"All Gemini models failed ({summary}). Please try again in a few minutes.")


def translate_fatwa(arabic_text: str) -> str:
    """Translate one chunk of a fatwa."""
    return llm_generate(prompt_for(arabic_text), arabic_text, models=GEMINI_MODELS)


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

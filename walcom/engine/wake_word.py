"""Local Wake Word ('Hey WALCOM') & Auto-Sleep matcher.

Zero audio leaves the machine while WALCOM is asleep:
  1. An energy gate sits idle at ~0% CPU until someone speaks a short phrase.
  2. Short bursts are checked locally on CPU (phonetic + fuzzy match against the
     assistant's name, e.g. 'Hey WALCOM', including common phonetic transcriptions
     like 'hey welcome' / 'hi walcom' / 'okay walcom').
  3. If the user says 'Hey WALCOM, open Notepad' in one breath, the remainder
     ('open Notepad') is extracted and returned so it runs immediately without
     making the user repeat themselves!
"""
from __future__ import annotations

import difflib
import re

# Common phonetic transcriptions Whisper produces for "WALCOM" without custom vocab.
WALCOM_HOMOPHONES = (
    "walcom",
    "walkom",
    "walcomm",
    "wallcom",
    "welcome",
    "qualcomm",
    "valcom",
    "malcolm",
)

WAKE_PREFIXES = ("hey", "hi", "hello", "ok", "okay", "yo", "wake up")


def _clean_tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def match_wake_phrase(transcript: str, assistant_name: str = "WALCOM") -> tuple[bool, str]:
    """Check whether `transcript` begins with or contains a wake call for `assistant_name`.

    Returns (woke_up, trailing_command_text).
    """
    raw = transcript.strip()
    if not raw:
        return False, ""

    target = re.sub(r"[^a-z0-9]", "", (assistant_name or "WALCOM").lower()) or "walcom"
    accepted_names = {target}
    if target == "walcom":
        accepted_names.update(WALCOM_HOMOPHONES)

    tokens = _clean_tokens(raw)
    if not tokens:
        return False, ""

    def _is_name(tok: str) -> bool:
        if tok in accepted_names:
            return True
        return any(difflib.SequenceMatcher(None, tok, n).ratio() >= 0.78 for n in accepted_names)

    # Case 1: "<prefix> <name> [command...]" e.g. "Hey WALCOM open notepad"
    for p_len in (2, 1):  # "wake up walcom" (2) or "hey walcom" (1)
        if len(tokens) >= p_len + 1:
            prefix = " ".join(tokens[:p_len])
            if prefix in WAKE_PREFIXES and _is_name(tokens[p_len]):
                remainder = _strip_n_words(raw, p_len + 1)
                return True, remainder

    # Case 2: Standalone "<name>" or "<name>, <command>" at the very start
    # Note: for 'welcome' homophone, require a greeting prefix ('hey welcome') so
    # ordinary background TV saying 'welcome back' is less likely to false-wake.
    first = tokens[0]
    if first == target or (first != "welcome" and _is_name(first)):
        if len(tokens) == 1 or len(tokens) <= 12:
            remainder = _strip_n_words(raw, 1)
            return True, remainder

    return False, ""


def _strip_n_words(raw: str, count: int) -> str:
    """Strip the first `count` word tokens and any leading punctuation from `raw`."""
    pos = 0
    for _ in range(count):
        m = re.search(r"[A-Za-z0-9']+", raw[pos:])
        if not m:
            return ""
        pos += m.end()
    return raw[pos:].lstrip(" ,.:;!?-")

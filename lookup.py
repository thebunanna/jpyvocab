"""Dictionary lookups for the web API.

engine.get_detailed (used by the terminal app) falls back to scraping
jisho.org for any word jamdict can't find. On the VPS that fails (jisho
blocks/rate-limits datacenter IPs), and engine swallows every error and has
no timeout, so words silently get no entry or requests hang.

Nearly all of those misses are conjugated words (使わ, 譲り受け, 始めよう).
SudachiPy already knows each token's dictionary form (使う, 譲り受ける,
始める), so we look that up in the local JMdict first and only hit jisho as
a last resort: with a timeout, logged errors, and a back-off when it fails.

Output format matches engine.get_detailed so the frontend is unchanged:
one list per token: [surface, katakana, hiragana, kanji_forms, kana_forms,
*wrapped senses]; tokens without an entry have just the first three.

Must be called on the engine thread (see app.run_engine): it shares
engine's Jamdict, whose SQLite connection is bound to one thread.
"""
import logging
import textwrap
import time
from functools import lru_cache

import jaconv
import requests

from engine import tokenizer_obj, jam, is_hira, is_not_jp

log = logging.getLogger(__name__)

JISHO_API = "https://jisho.org/api/v1/search/words"
JISHO_TIMEOUT = 5            # seconds
JISHO_BACKOFF = 10 * 60      # seconds to stop trying after a failure
JISHO_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/130.0 Safari/537.36",
    "Accept": "application/json",
}
_jisho_disabled_until = 0.0

# Sudachi POS tags that never need a dictionary entry
SKIP_POS = {"補助記号", "空白"}


def _format(entry, size, query=None):
    kanji = str(entry.kanji_forms)
    if query:
        kanji += f" - {query}"   # show which form matched, like engine does for jisho
    return [kanji, str(entry.kana_forms), *textwrap.wrap(str(entry.senses), width=size)]


def _jam_first(query):
    if not query:
        return None
    entries = jam.lookup(query, strict_lookup=False).entries
    return entries[0] if entries else None


@lru_cache(maxsize=1024)
def _jisho_headword(query):
    """Best-match headword from the jisho API, or None. Cached (incl. misses)."""
    global _jisho_disabled_until
    if time.monotonic() < _jisho_disabled_until:
        return None
    try:
        r = requests.get(JISHO_API, params={"keyword": query},
                         headers=JISHO_HEADERS, timeout=JISHO_TIMEOUT)
        r.raise_for_status()
        data = r.json().get("data") or []
    except Exception as e:  # network, HTTP 403/429, Cloudflare HTML, bad JSON...
        _jisho_disabled_until = time.monotonic() + JISHO_BACKOFF
        _jisho_headword.cache_clear()  # don't cache a transient failure as a miss
        log.warning("jisho lookup failed for %r (%s: %s); disabling jisho for %ds",
                    query, type(e).__name__, e, JISHO_BACKOFF)
        return None
    if not data:
        return None
    jp = data[0].get("japanese") or [{}]
    return jp[0].get("word") or jp[0].get("reading")


def _lookup(morphs, i, size):
    m = morphs[i]
    surface = m.surface()
    nxt = morphs[i + 1].surface() if i + 1 < len(morphs) else None

    # 1) Same local lookups engine does: surface, then surface + following kana
    for q in (surface, surface + nxt if nxt and is_hira(nxt) else None):
        entry = _jam_first(q)
        if entry:
            return _format(entry, size)

    # 2) Deinflected forms from Sudachi (handles conjugated verbs/adjectives)
    for q in dict.fromkeys((m.dictionary_form(), m.normalized_form())):
        if q != surface:
            entry = _jam_first(q)
            if entry:
                return _format(entry, size, q)

    # 3) Last resort: jisho (may be unavailable from the VPS)
    head = _jisho_headword(m.dictionary_form() or surface)
    entry = _jam_first(head)
    if entry:
        return _format(entry, size, head)
    return []


def parse_sentence(text, size=80):
    """Tokenise once and return (words, hiragana, katakana, detailed)."""
    morphs = [m for m in tokenizer_obj.tokenize(text) if m.surface().strip()]
    words, hira, kata, detailed = [], [], [], []
    for i, m in enumerate(morphs):
        surface = m.surface()
        k = m.reading_form()
        h = jaconv.kata2hira(k)
        words.append(surface)
        kata.append(k)
        hira.append(h)
        row = [surface, k, h]
        if not (is_hira(surface) or is_not_jp(surface) or m.part_of_speech()[0] in SKIP_POS):
            row.extend(_lookup(morphs, i, size))
        detailed.append(row)
    return words, hira, kata, detailed

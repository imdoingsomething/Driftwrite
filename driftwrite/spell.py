"""Spell checking through enchant (the backend GNOME's spell checkers use).

Optional: without python-pyenchant and a dictionary (on Arch: ``python-pyenchant``
and ``hunspell-en_us``) the app simply runs with spell check off.
"""

from __future__ import annotations

import re
from typing import Optional

# letters only (so "abc123" is skipped), with inner apostrophes: don't, it's
WORD_RE = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")


class Speller:
    def __init__(self, lang: str = "", backend=None):
        self.available = False
        self.error = ""
        self._dict = None
        self._ignored: set[str] = set()
        self._cache: dict[str, bool] = {}
        if backend is not None:
            self._dict, self.available = backend, True
        else:
            self.load(lang)

    def load(self, lang: str = "") -> None:
        self.available, self._dict, self.error = False, None, ""
        self._cache.clear()
        try:
            import enchant
        except ImportError:
            self.error = "python-pyenchant is not installed"
            return
        for tag in ([lang] if lang else [None, "en_US"]):
            try:
                self._dict = enchant.Dict(tag)
                self.available = True
                return
            except Exception:
                continue
        self.error = (f"no dictionary for '{lang}'" if lang
                      else "no dictionary found (install hunspell-en_us)")

    # ------------------------------------------------------------------ words
    @staticmethod
    def _skippable(word: str) -> bool:
        if len(word) > 1 and word.isupper():          # NASA, OK
            return True
        return any(c.isupper() for c in word[1:])     # iPhone, McDonald

    def is_ok(self, word: str) -> bool:
        if not self.available or self._skippable(word):
            return True
        key = word.replace("’", "'")
        if key.lower() in self._ignored:
            return True
        ok = self._cache.get(key)
        if ok is None:
            try:
                ok = bool(self._dict.check(key))
            except Exception:
                ok = True
            self._cache[key] = ok
        return ok

    def find(self, text: str, open_end: bool = False,
             skip_last: bool = False) -> list[tuple[int, int, str]]:
        """Misspelled words as (start, end, word).

        ``open_end``: the text is still being typed, so a word touching the end
        is unfinished and is not flagged.  ``skip_last``: the last word may
        continue on the next line (a cut long word)."""
        if not self.available:
            return []
        out = []
        for m in WORD_RE.finditer(text):
            if (open_end or skip_last) and m.end() == len(text):
                continue
            before = text[m.start() - 1] if m.start() else ""
            after = text[m.end()] if m.end() < len(text) else ""
            if before.isdigit() or after.isdigit() or before == "_" or after == "_":
                continue                       # part of an id like abc123 / snake_case
            if not self.is_ok(m.group()):
                out.append((m.start(), m.end(), m.group()))
        return out

    def suggest(self, word: str, n: int = 5) -> list[str]:
        if not self.available:
            return []
        try:
            return list(self._dict.suggest(word.replace("’", "'")))[:n]
        except Exception:
            return []

    def add(self, word: str) -> None:
        """Add to the personal dictionary (persisted by enchant)."""
        try:
            self._dict.add(word)
        except Exception:
            self._ignored.add(word.lower())
        self._cache.clear()

    def ignore(self, word: str) -> None:
        self._ignored.add(word.lower())

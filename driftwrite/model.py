"""The document model: pure Python, no GTK, so it can be tested on its own.

A document is a list of ``Line`` objects.  The *last* line is always the
"active" line (the one being typed).  Every other line was committed either by
word-wrapping ("soft"/"cut") or by pressing Enter ("hard").

Pinned lines stay in the list (so the file knows *where* they were pulled out
of the flow) but are flagged ``hidden`` and are skipped by the flowing view.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import count
from typing import Callable, Optional

_ids = count(1)

# How a committed line ended.
SOFT = "soft"   # wrapped at a space: joins the next line with " "
CUT = "cut"     # a very long word was cut: joins the next line with ""
HARD = "hard"   # Enter was pressed: a real line break

Fits = Callable[[str], bool]


@dataclass
class Line:
    text: str = ""
    end: Optional[str] = None       # None for the active line
    pin_slot: Optional[int] = None  # 1-based slot while shown as a pinned note
    retired: bool = False           # was pinned, but its slot got reused
    pin_name: str = ""              # e.g. "Pin 2" (kept for the file callout)
    pin_seq: int = 0                # when it was pinned (oldest gets replaced)
    sealed: bool = False            # has faded: backspace can never reach it again
    id: int = field(default_factory=lambda: next(_ids))

    @property
    def hidden(self) -> bool:
        """True when the line is out of the flow (pinned or retired pin)."""
        return self.pin_slot is not None or self.retired


# --------------------------------------------------------------------- wrapping

def wrap_pieces(text: str, fits: Fits) -> list[tuple[str, Optional[str]]]:
    """Greedy word wrap.  Returns [(piece, end)], the last piece has end=None."""
    pieces: list[tuple[str, Optional[str]]] = []
    cur = ""
    first = True
    for word in text.split(" "):
        trial = word if first else cur + " " + word
        first = False
        if fits(trial):
            cur = trial
            continue
        if cur:
            pieces.append((cur, SOFT))
        cur = word
        # a single word wider than the line: cut it
        while not fits(cur) and len(cur) > 1:
            k = 1
            while k < len(cur) and fits(cur[: k + 1]):
                k += 1
            pieces.append((cur[:k], CUT))
            cur = cur[k:]
    pieces.append((cur, None))
    return pieces


_JOIN = {SOFT: " ", CUT: "", HARD: "\n", None: ""}


class Document:
    def __init__(self, pin_slots: int = 3):
        self.lines: list[Line] = [Line()]
        self.pin_slots = pin_slots
        self._seq = 0

    # ------------------------------------------------------------ basic access
    @property
    def active(self) -> Line:
        return self.lines[-1]

    def flow(self) -> list[Line]:
        """Lines that take part in the flowing view (oldest first)."""
        return [l for l in self.lines if not l.hidden]

    def pins(self) -> dict[int, Line]:
        return {l.pin_slot: l for l in self.lines if l.pin_slot is not None}

    def has_content(self) -> bool:
        return any(l.text.strip() for l in self.lines)

    def _insert_before_active(self, line: Line) -> None:
        self.lines.insert(len(self.lines) - 1, line)

    # ------------------------------------------------------------------ typing
    def insert_text(self, s: str, fits: Fits) -> None:
        for ch in s:
            if ch in "\r\n":
                self.enter()
                continue
            if ch == "\t":
                ch = " "
            if not ch.isprintable():
                continue
            self.active.text += ch
            if not fits(self.active.text):
                self._wrap_active(fits)

    def _wrap_active(self, fits: Fits) -> None:
        pieces = wrap_pieces(self.active.text, fits)
        if len(pieces) == 1:
            return
        for text, end in pieces[:-1]:
            self._insert_before_active(Line(text=text, end=end))
        self.active.text = pieces[-1][0]

    def enter(self) -> None:
        """Force a line break.  Enter twice leaves a blank (paragraph) line."""
        self.active.end = HARD
        self.lines.append(Line())

    def update_seals(self, shown: int) -> None:
        """Lines older than the ``shown`` newest have faded.  They are sealed
        for good: only the hover-reveal edit view can touch them."""
        for age, line in enumerate(reversed(self.flow())):
            if age >= shown:
                line.sealed = True

    def backspace(self) -> bool:
        """Delete one character; may pull the previous line back into the
        active line, unless that line has already faded (sealed)."""
        a = self.active
        if a.text:
            a.text = a.text[:-1]
            return True
        flow = self.flow()
        if len(flow) < 2 or flow[-2].sealed:
            return False
        prev = flow[-2]
        a.text = prev.text + (" " if prev.end == SOFT else "")
        self.lines.remove(prev)
        return True

    # ------------------------------------------------------------------- pins
    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def pin_target(self) -> Optional[Line]:
        """The line a plain 'pin' hotkey should grab."""
        if self.active.text.strip():
            return self.active
        for l in reversed(self.flow()[:-1]):
            if l.text.strip():
                return l
        return None

    def pin(self, line: Optional[Line] = None, slot: Optional[int] = None) -> Optional[Line]:
        """Pull a line out of the flow into a pin slot.

        With no slot, the first free slot is used, otherwise the oldest pin is
        replaced.  With an explicit slot, whatever sits there is replaced (or,
        when moving an existing pin, swapped).
        """
        line = line or self.pin_target()
        if line is None:
            return None
        if line is self.active:
            self.active.end = HARD
            self.lines.append(Line())
        pins = self.pins()
        old_slot = line.pin_slot
        if slot is None:
            if old_slot is not None:
                return line
            free = [s for s in range(1, self.pin_slots + 1) if s not in pins]
            if free:
                slot = free[0]
            else:
                slot = min(pins, key=lambda s: pins[s].pin_seq)
        slot = max(1, min(self.pin_slots, slot))
        other = pins.get(slot)
        if other is line:
            return line
        if other is not None:
            if old_slot is not None:   # moving between slots: swap
                other.pin_slot = old_slot
                other.pin_name = f"Pin {old_slot}"
            else:
                self.retire(other)
        line.pin_slot = slot
        line.retired = False
        line.pin_name = f"Pin {slot}"
        line.pin_seq = self._next_seq()
        return line

    def retire(self, line: Line) -> None:
        line.pin_slot = None
        line.retired = True

    def resize_pin_slots(self, n: int) -> None:
        self.pin_slots = n
        for l in self.lines:
            if l.pin_slot is not None and l.pin_slot > n:
                self.retire(l)

    # ----------------------------------------------------------- edit-view ops
    def delete(self, line: Line) -> None:
        if line is self.active:
            line.text = ""
            return
        self.lines.remove(line)

    def set_text(self, line: Line, text: str) -> None:
        line.text = text

    # ---------------------------------------------------------------- reflow
    def reflow(self, fits: Fits) -> None:
        """Re-wrap everything for a new width (window resize, margin change).
        Hard breaks and pinned lines are left exactly where they are."""
        out: list[Line] = []
        chain: list[Line] = []

        def flush() -> None:
            if not chain:
                return
            last = chain[-1]
            text = ""
            for i, l in enumerate(chain):
                text += l.text + (_JOIN[l.end] if i < len(chain) - 1 else "")
            pieces = wrap_pieces(text, fits)
            sealed = any(l.sealed for l in chain[:-1]) or chain[-1].sealed
            for p, end in pieces[:-1]:
                out.append(Line(text=p, end=end, sealed=sealed))
            last.text = pieces[-1][0]
            out.append(last)
            chain.clear()

        for l in self.lines:
            if l.hidden:
                flush()
                out.append(l)
                continue
            chain.append(l)
            if l.end not in (SOFT, CUT):
                flush()
        flush()
        self.lines = out

    # ----------------------------------------------------------------- export
    def blocks(self) -> list[tuple]:
        """Export structure: ("line", text) and ("pin", label, text)."""
        out: list[tuple] = []
        cur = ""
        for l in self.lines:
            if l.hidden:
                if cur:
                    out.append(("line", cur))
                    cur = ""
                out.append(("pin", l.pin_name or "Pin", l.text))
                continue
            cur += l.text
            if l.end in (HARD, None):
                out.append(("line", cur))
                cur = ""
            else:
                cur += _JOIN[l.end]
        if cur:
            out.append(("line", cur))
        while out and out[-1][0] == "line" and not out[-1][1].strip():
            out.pop()
        return out

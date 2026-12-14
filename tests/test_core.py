import tempfile
import unittest
from pathlib import Path

from driftwrite.config import Config
from driftwrite.model import Document, wrap_pieces
from driftwrite.storage import Saver, render, sanitize_stem, stem_from_pattern
from driftwrite.theme import read_omarchy_palette, line_opacities

fits10 = lambda t: len(t) <= 10


def typed(text, fits=fits10, slots=3):
    d = Document(pin_slots=slots)
    d.insert_text(text, fits)
    return d


class WrapTests(unittest.TestCase):
    def test_wraps_at_spaces(self):
        d = typed("hello big world today")
        self.assertEqual([l.text for l in d.lines], ["hello big", "world", "today"])
        self.assertTrue(all(len(l.text) <= 10 for l in d.lines))
        self.assertEqual(d.blocks(), [("line", "hello big world today")])

    def test_long_word_is_cut(self):
        d = typed("abcdefghijklmnopqrstuvwxyz")
        self.assertTrue(all(len(l.text) <= 10 for l in d.lines))
        self.assertEqual(d.blocks(), [("line", "abcdefghijklmnopqrstuvwxyz")])

    def test_enter_and_paragraph(self):
        d = typed("one\ntwo\n\nthree")
        self.assertEqual(d.blocks(), [("line", "one"), ("line", "two"), ("line", ""), ("line", "three")])

    def test_reflow_keeps_hard_breaks(self):
        d = typed("hello big world today\nnext")
        d.reflow(lambda t: len(t) <= 30)
        self.assertEqual([l.text for l in d.lines], ["hello big world today", "next"])
        d.reflow(fits10)
        self.assertEqual(d.blocks(), [("line", "hello big world today"), ("line", "next")])

    def test_wrap_pieces_single(self):
        self.assertEqual(wrap_pieces("hi", fits10), [("hi", None)])


class BackspaceTests(unittest.TestCase):
    def test_deletes_chars_then_pulls_back_line(self):
        d = typed("ab\ncd")
        for _ in range(2):
            d.backspace()
        self.assertEqual(d.active.text, "")
        d.backspace()                      # pulls "ab" back
        self.assertEqual(d.active.text, "ab")
        self.assertEqual(len(d.lines), 1)

    def test_cannot_reach_faded_lines(self):
        d = typed("ab\ncd")
        d.update_seals(1)                   # only the active line is still visible
        d.backspace(); d.backspace()
        self.assertFalse(d.backspace())
        self.assertEqual(len(d.lines), 2)

    def test_cannot_chain_backspace_through_history(self):
        d = typed("one\ntwo\nthree\nfour")
        d.update_seals(2)                   # "four" + "three" visible; one, two faded
        for _ in range(4):
            d.backspace()                   # delete "four"
        d.backspace()                       # pulls "three" back
        self.assertEqual(d.active.text, "three")
        d.update_seals(2)
        for _ in range(6):
            d.backspace()
        self.assertEqual(d.active.text, "")
        self.assertEqual([l.text for l in d.flow()], ["one", "two", ""])

    def test_soft_wrap_pull_back_restores_space(self):
        d = typed("hello big world")
        # active is "world"; delete it entirely then pull back "hello big"
        for _ in range(5):
            d.backspace()
        d.backspace()
        self.assertEqual(d.active.text, "hello big ")


class PinTests(unittest.TestCase):
    def test_pin_and_replace_oldest(self):
        d = Document(pin_slots=2)
        for w in ("a", "b", "c"):
            d.insert_text(w, fits10)
            d.pin()
        pins = d.pins()
        self.assertEqual({s: l.text for s, l in pins.items()}, {1: "c", 2: "b"})
        self.assertEqual(sum(1 for l in d.lines if l.retired), 1)
        # file keeps all three, in order, as callouts
        kinds = [b for b in d.blocks() if b[0] == "pin"]
        self.assertEqual([b[2] for b in kinds], ["a", "b", "c"])

    def test_pin_takes_last_line_when_active_empty(self):
        d = typed("first\n")
        l = d.pin()
        self.assertEqual(l.text, "first")
        self.assertEqual(l.pin_slot, 1)
        self.assertEqual([x.text for x in d.flow()], [""])

    def test_explicit_slot_and_swap(self):
        d = Document()
        d.insert_text("a", fits10); d.pin()
        d.insert_text("b", fits10); d.pin()
        a, b = d.pins()[1], d.pins()[2]
        d.pin(a, slot=2)
        self.assertEqual((a.pin_slot, b.pin_slot), (2, 1))

    def test_resize_slots_retires(self):
        d = Document(pin_slots=3)
        for w in "abc":
            d.insert_text(w, fits10); d.pin()
        d.resize_pin_slots(1)
        self.assertEqual(len(d.pins()), 1)


class StorageTests(unittest.TestCase):
    def doc(self):
        d = typed("first line\nsecond")
        d.insert_text("\npinned thought", lambda t: True)
        d.pin()
        d.insert_text("after", fits10)
        return d

    def test_md_callout_in_place(self):
        out = render(self.doc().blocks(), ".md").decode()
        self.assertIn("> [!pin] Pin 1\n> pinned thought", out)
        self.assertLess(out.index("second"), out.index("pinned thought"))
        self.assertLess(out.index("pinned thought"), out.index("after"))

    def test_txt(self):
        out = render(self.doc().blocks(), ".txt").decode()
        self.assertIn("[Pin 1] pinned thought", out)

    def test_docx_is_valid(self):
        import zipfile, io
        data = render(self.doc().blocks(), ".docx")
        z = zipfile.ZipFile(io.BytesIO(data))
        self.assertIn("word/document.xml", z.namelist())
        try:
            import docx
        except ImportError:
            return
        d = docx.Document(io.BytesIO(data))
        text = "\n".join(p.text for p in d.paragraphs)
        self.assertIn("first line", text)
        self.assertIn("Pin 1: pinned thought", text)

    def test_saver_lazy_create_rename_and_ext(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = Saver(tmp, ".md", "%Y")
            d = Document()
            self.assertFalse(s.save(d))
            self.assertEqual(list(Path(tmp).iterdir()), [])
            d.insert_text("hi", fits10)
            self.assertTrue(s.save(d))
            self.assertTrue(s.path.exists())
            s.rename("my:note")
            self.assertEqual(s.path.name, "my-note.md")
            self.assertTrue(s.path.exists())
            s.change_ext(".txt", d)
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["my-note.txt"])

    def test_names(self):
        self.assertEqual(sanitize_stem("a/b"), "a-b")
        self.assertRegex(stem_from_pattern("%Y-%m-%d-%H%M"), r"^\d{4}-\d\d-\d\d-\d{4}$")


class MiscTests(unittest.TestCase):
    def test_config_roundtrip_and_clamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "c.json"
            c = Config(); c.lines_shown = 7; c.save(p)
            self.assertEqual(Config.load(p).lines_shown, 7)
            p.write_text('{"lines_shown": 999, "bogus": 1, "font": 5}')
            c = Config.load(p)
            self.assertEqual(c.lines_shown, 12)
            self.assertEqual(c.font, "Monospace")

    def test_omarchy_palette(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "colors.toml").write_text(
                'background = "#101010"\nforeground = "#eeeeee"\naccent = "#ff8800"\n')
            p = read_omarchy_palette(Path(tmp))
            self.assertEqual((p.bg, p.fg, p.accent), ("#101010", "#eeeeee", "#ff8800"))
            self.assertTrue(p.dark)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "alacritty.toml").write_text(
                '[colors.primary]\nbackground = "0xfafafa"\nforeground = "#222222"\n')
            self.assertFalse(read_omarchy_palette(Path(tmp)).dark)
            self.assertIsNone(read_omarchy_palette(Path(tmp) / "nope"))

    def test_opacities(self):
        o = line_opacities(5)
        self.assertEqual(o[0], 1.0)
        self.assertTrue(all(a >= b for a, b in zip(o, o[1:])))
        self.assertGreater(o[-1], 0)


if __name__ == "__main__":
    unittest.main()

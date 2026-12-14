import tempfile
import unittest
from pathlib import Path

from driftwrite.config import Config
from driftwrite.model import Document, wrap_pieces
from driftwrite.storage import Saver, render, sanitize_stem, stem_from_pattern
from driftwrite.theme import read_omarchy_palette, line_opacities, font_from_configs
from driftwrite.spell import Speller
from driftwrite.stats import Session, count_words, fmt_time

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
            self.assertEqual(c.font, "")          # bad type ignored -> default (system font)
            p.write_text('{"font": "Monospace"}')
            self.assertEqual(Config.load(p).font, "")   # legacy default means "follow system"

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


class FakeDict:
    GOOD = {"hello", "world", "don't", "it's", "the", "a", "i"}

    def __init__(self):
        self.added = []

    def check(self, w):
        return w.lower() in self.GOOD or w in self.added

    def suggest(self, w):
        return ["hello", "help"]

    def add(self, w):
        self.added.append(w)


class SpellTests(unittest.TestCase):
    def setUp(self):
        self.sp = Speller(backend=FakeDict())

    def test_flags_unknown_words_with_offsets(self):
        self.assertEqual(self.sp.find("hello wrld"), [(6, 10, "wrld")])

    def test_open_end_skips_word_being_typed(self):
        self.assertEqual(self.sp.find("hello wrl", open_end=True), [])
        self.assertEqual(self.sp.find("hello wrl ", open_end=True), [(6, 9, "wrl")])
        self.assertEqual(self.sp.find("hello wrl", skip_last=True), [])

    def test_skips_numbers_acronyms_camelcase(self):
        self.assertEqual(self.sp.find("abc123 NASA iPhone 42"), [])

    def test_apostrophes_and_curly(self):
        self.assertEqual(self.sp.find("don't don’t it's"), [])

    def test_add_and_ignore(self):
        self.assertEqual(len(self.sp.find("zzz")), 1)
        self.sp.ignore("zzz")
        self.assertEqual(self.sp.find("zzz"), [])
        self.sp.add("qqq")
        self.assertEqual(self.sp.find("qqq"), [])
        self.assertEqual(self.sp.suggest("x"), ["hello", "help"])

    def test_unavailable_is_silent(self):
        sp = Speller(lang="xx_NOPE")
        self.assertFalse(sp.available)
        self.assertEqual(sp.find("anything goes"), [])

    def test_real_enchant_if_present(self):
        try:
            import enchant
            enchant.Dict("en_US")
        except Exception:
            self.skipTest("enchant / en_US dictionary not installed")
        sp = Speller("en_US")
        self.assertTrue(sp.available)
        self.assertEqual([w for _s, _e, w in sp.find("The quick brwon fox, don't stop.")], ["brwon"])
        self.assertIn("brown", sp.suggest("brwon"))


class StatsTests(unittest.TestCase):
    def test_wpm_counts_only_active_time(self):
        t = [0.0]
        s = Session(clock=lambda: t[0])
        self.assertIsNone(s.wpm())
        for _ in range(60):                 # 60 chars over 30 s of steady typing
            s.keystroke(1); t[0] += 0.5
        t[0] += 600                         # a long pause is not writing time
        s.keystroke(1)
        self.assertAlmostEqual(s.wpm(), (61 / 5) / (30 / 60), delta=0.6)
        self.assertGreater(s.elapsed(), 600)

    def test_counts_and_format(self):
        d = typed("one two\nthree")
        d.insert_text("", fits10)
        self.assertEqual(count_words(d.blocks()), 3)
        self.assertEqual(fmt_time(75), "01:15")
        self.assertEqual(fmt_time(3725), "1:02:05")


class ThemeLocationTests(unittest.TestCase):
    def test_state_dir_preferred_and_red_read(self):
        import os
        from driftwrite import theme
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            new = t / "state" / "omarchy" / "current" / "theme"
            old = t / "config" / "omarchy" / "current" / "theme"
            for d, bg in ((new, "#111111"), (old, "#222222")):
                d.mkdir(parents=True)
                (d / "colors.toml").write_text(
                    f'background = "{bg}"\nforeground = "#eeeeee"\naccent = "#ff8800"\ncolor1 = "#aa0000"\n')
            env = {"XDG_STATE_HOME": str(t / "state"), "XDG_CONFIG_HOME": str(t / "config")}
            old_env = {k: os.environ.get(k) for k in env}
            os.environ.update(env)
            try:
                p = theme.read_omarchy_palette()
                self.assertEqual(p.bg, "#111111")
                self.assertEqual(p.error, "#aa0000")
                fp = theme.theme_fingerprint()
                (new.parent / "theme.name").write_text("other\n")
                self.assertNotEqual(fp, theme.theme_fingerprint())
                import shutil; shutil.rmtree(new)      # only the old layout left
                self.assertEqual(theme.read_omarchy_palette().bg, "#222222")
            finally:
                for k, v in old_env.items():
                    if v is None: os.environ.pop(k, None)
                    else: os.environ[k] = v


class FontTests(unittest.TestCase):
    def test_reads_terminal_configs(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = Path(tmp)
            self.assertIsNone(font_from_configs(b))
            (b / "kitty").mkdir()
            (b / "kitty" / "kitty.conf").write_text("font_family  Iosevka Term\n")
            self.assertEqual(font_from_configs(b), "Iosevka Term")
            (b / "alacritty").mkdir()
            (b / "alacritty" / "alacritty.toml").write_text('[font.normal]\nfamily = "Fira Code"\n')
            self.assertEqual(font_from_configs(b), "Fira Code")
            (b / "ghostty").mkdir()
            (b / "ghostty" / "config").write_text('theme = x\nfont-family = "JetBrainsMono Nerd Font"\n')
            self.assertEqual(font_from_configs(b), "JetBrainsMono Nerd Font")


if __name__ == "__main__":
    unittest.main()

"""Headless UI smoke test + screenshots.  Needs GTK4 and a display (xvfb-run).

    xvfb-run -a python3 tests/ui_smoke.py OUTDIR

Drives the real window through the same methods the keyboard handler uses.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

out = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp())
out.mkdir(parents=True, exist_ok=True)
tmp = Path(tempfile.mkdtemp())
os.environ["XDG_CONFIG_HOME"] = str(tmp / "cfg")
os.environ.setdefault("GSK_RENDERER", "cairo")
(tmp / "vault").mkdir()
(tmp / "cfg" / "driftwrite").mkdir(parents=True)
if "--fresh" not in sys.argv:
    (tmp / "cfg" / "driftwrite" / "config.json").write_text(json.dumps(
        {"configured": True, "save_dir": str(tmp / "vault"), "theme_mode": "dark"}))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from driftwrite.app import DriftwriteApp

app = DriftwriteApp()
failures = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


def pump(ms):
    end = GLib.get_monotonic_time() + ms * 1000
    ctx = GLib.MainContext.default()
    while GLib.get_monotonic_time() < end:
        ctx.iteration(False)


def shot(win, name):
    pump(700)
    w, h = win.get_width(), win.get_height()
    paintable = Gtk.WidgetPaintable.new(win)
    snap = Gtk.Snapshot()
    paintable.snapshot(snap, w, h)
    node = snap.to_node()
    tex = win.get_native().get_renderer().render_texture(node, None)
    tex.save_to_png(str(out / f"{name}.png"))


def run(app):
    win = app.props.active_window
    win.present()
    pump(800)
    if "--fresh" in sys.argv:
        shot(win, "00-setup")
        return finish(app)
    check(win.stack.get_visible_child_name() == "write", "starts on the write page")
    check(not isinstance(win.get_focus(), Gtk.Editable), f"initial focus is not a text entry ({type(win.get_focus()).__name__})")
    shot(win, "01-empty-with-bar")
    win._ptr_y = 9999   # Xvfb parks the pointer at the top edge, which holds the bar open
    pump(5600)
    check(not win.topbar_rev.get_reveal_child(), "top bar auto-hides after 5s")

    text = ("The morning was quiet and I could hear the kettle ticking as it cooled, "
            "and I thought about nothing in particular for a while.")
    win.type_text(text)
    check(all(win.fits(l.text) for l in win.doc.lines), "every wrapped line fits the box")
    check(len(win.doc.lines) > 1, f"text wrapped into {len(win.doc.lines)} lines")
    win.press_enter(); win.type_text("Second paragraph starts here."); win.press_enter()
    win.type_text("Third thought, short.")
    win.press_enter()
    for i in range(4):
        win.type_text(f"line number {i} that keeps the flow moving along nicely")
        win.press_enter()
    shot(win, "02-typing")
    n_views = len([v for v in win.flow.views.values() if not v.dying])
    check(n_views <= win.cfg.lines_shown, f"only {n_views} lines visible (limit {win.cfg.lines_shown})")
    check(win.doc.flow()[0].sealed, "oldest line is sealed against backspace")

    # backspace cannot reach faded lines
    before = [l.text for l in win.doc.flow()]
    for _ in range(400):
        win.press_backspace()
    after = [l.text for l in win.doc.flow()]
    check(len(after) >= len(before) - win.cfg.lines_shown, "backspace stops at the faded boundary")
    win.type_text("restored tail line")

    # pin
    win.type_text(" — remember this one")
    win.doc.insert_text("", win.fits)
    win.pin_line()
    win.type_text("after the pin")
    shot(win, "03-pinned")
    check(len(win.doc.pins()) == 1, "line pinned into slot 1")

    # saved file
    win.flush_save()
    files = list(Path(os.environ["XDG_CONFIG_HOME"]).parent.glob("vault/*.md"))
    check(len(files) == 1, f"one .md file created: {[f.name for f in files]}")
    if files:
        body = files[0].read_text()
        print("---- file ----\n" + body + "--------------")
        check("> [!pin] Pin 1" in body and "morning was quiet" in body, "file has text and pin callout")

    # edit view
    win.open_edit()
    shot(win, "04-edit-view")
    check(win.edit_open, "edit view opens")
    eb = win.edit.compute_bounds(win)[1]
    check(eb.get_y() >= win.topbar.get_height() + 4, f"edit view starts below the top bar (y={eb.get_y():.0f}, bar={win.topbar.get_height()})")
    win.type_text("should be ignored")
    check("should be ignored" not in win.doc.active.text, "typing paused while editing")
    win.close_edit()
    check(not win.edit_open, "edit view closes")

    # light theme + up/down direction
    win.apply_setting("theme_mode", "light")
    win.apply_setting("fade_direction", "down")
    win.show_chrome()
    shot(win, "05-light-down")
    win.apply_setting("fade_direction", "up")
    win.apply_setting("theme_mode", "dark")

    # the writing line is vertically centred in both directions; pins stay beside it
    from gi.repository import Graphene
    for direction in ("up", "down"):
        win.apply_setting("fade_direction", direction)
        pump(900)
        av = win.flow.views[win.doc.active.id].widget
        b = av.compute_bounds(win)[1]
        cy = b.get_y() + b.get_height() / 2
        check(abs(cy - win.get_height() / 2) < 3, f"{direction}: writing line centred (y={cy:.0f}, window mid={win.get_height()/2:.0f})")
        pb = win.pinbar.compute_bounds(win)[1]
        check(abs(pb.get_y() + pb.get_height() / 2 - cy) < 4 * win.lh, f"{direction}: pin is near the writing line")
        shot(win, f"08-centred-{direction}")
    win.apply_setting("fade_direction", "up")

    # ---- spell check: squiggles + indicator + fix popover
    check(win.speller.available, "enchant dictionary loaded")
    win.type_text(" and a mispeled wrod here ")
    pump(500)
    bad = win.speller.find(win.doc.active.text, open_end=True)
    check([w for _s, _e, w in bad] == ["mispeled", "wrod"], f"misspellings found: {[w for _s,_e,w in bad]}")
    check(win.topbar.spell_btn.get_label().endswith("spelling") and win.spell_count() >= 2,
          f"indicator: {win.topbar.spell_btn.get_label()!r}")
    win.show_chrome()
    shot(win, "09-squiggles")
    win.apply_setting("spell_check", False)
    check(win.spell_count() is None, "spell check can be switched off")
    win.apply_setting("spell_check", True)

    # ---- metrics footer (off by default, then on)
    check(not win.cfg.show_metrics and not win.stats_rev.get_reveal_child(), "metrics off by default")
    win.apply_setting("show_metrics", True)
    pump(400)
    txt = win.stats_lbl.get_text()
    check("word" in txt and "line" in txt and "wpm" in txt, f"footer text: {txt!r}")
    shot(win, "10-metrics")
    win.type_text("x")
    check(not win.stats_rev.get_reveal_child(), "footer hides while typing")
    win.apply_setting("show_metrics", False)

    # ---- edit view: fix popover button appears for a line with a typo
    win.open_edit()
    pump(300)
    shot(win, "11-edit-squiggles")
    # click the first suggestion in the fix popover for the typo line
    from driftwrite.widgets import open_fix_popover
    row = row_entry = None
    child = win.edit.list.get_first_child()
    while child is not None:
        e = child.get_first_child().get_next_sibling()
        if isinstance(e, Gtk.Entry) and "mispeled" in e.get_text():
            row_entry = e
        child = child.get_next_sibling()
    check(row_entry is not None, "edit view has the line with the typo")
    # clicking the misspelled word itself (hit-test by position) finds it
    from driftwrite.widgets import word_at, open_word_menu
    from gi.repository import Graphene, Pango
    txt0 = row_entry.get_text()
    spans0 = win.speller.find(txt0)
    inner = row_entry.get_delegate()
    lay = inner.create_pango_layout(txt0)
    s0, e0, w0 = spans0[0]
    rect = lay.index_to_pos(len(txt0[:s0 + 1].encode()) - 1)
    ok, pt = inner.compute_point(row_entry, Graphene.Point().init(
        rect.x / Pango.SCALE + 2, rect.y / Pango.SCALE + 4))
    hit = word_at(row_entry, pt.x, pt.y, txt0, spans0)
    check(hit is not None and hit[2] == w0, f"click on misspelled word hit-tests: {hit}")
    check(word_at(row_entry, 1, 4, txt0, spans0) is None or spans0[0][0] == 0, "click elsewhere does not")
    open_word_menu(win, row_entry, txt0, hit, row_entry.set_text, lambda: None, pt.x, pt.y)
    pump(200)
    pop_w = row_entry.get_last_child()
    pop_w.popdown()
    pump(100)
    open_fix_popover(win, row_entry, row_entry.get_text(), row_entry.set_text, lambda: None)
    pump(200)
    pop = [w for w in [row_entry.get_last_child()] if isinstance(w, Gtk.Popover)]
    def buttons(w):
        out = []
        c = w.get_first_child()
        while c:
            out += ([c] if isinstance(c, Gtk.Button) else []) + buttons(c)
            c = c.get_next_sibling()
        return out
    btns = [b for p_ in pop for b in buttons(p_.get_child())]
    sugg = [b for b in btns if b.get_label() not in ("add", "ignore")]
    check(bool(sugg), f"popover offers suggestions: {[b.get_label() for b in sugg][:4]}")
    if sugg:
        sugg[0].emit("clicked")
        pump(200)
        check("mispeled" not in row_entry.get_text(), f"suggestion applied: {row_entry.get_text()!r}")
    win.close_edit()

    # ---- font follows the system by default, override and reset
    check(win.cfg.font == "" and win.resolved_font, f"default font follows system: {win.resolved_font!r}")
    win.apply_setting("font", "DejaVu Serif")
    check(win.resolved_font == "DejaVu Serif", "explicit font override")
    win.apply_setting("font", "")
    check(win.resolved_font != "DejaVu Serif", f"back to system font: {win.resolved_font!r}")

    # every setting applies without error
    vault = Path(os.environ["XDG_CONFIG_HOME"]).parent / "vault"
    win.show_chrome()
    win.topbar.menu.popup()
    pump(400)
    for k, v in [("lines_shown", 8), ("pin_slots", 5), ("box_width", 560), ("font", "DejaVu Sans Mono"),
                 ("font_size", 22), ("theme_mode", "custom"), ("custom_bg", "#102030"),
                 ("custom_fg", "#ffeecc"), ("custom_accent", "#ff8800"), ("lines_shown", 3)]:
        win.apply_setting(k, v)
        pump(150)
    check(all(win.fits(l.text) for l in win.doc.lines), "lines still fit after width/font change")
    shot(win, "07-custom-theme")
    win.topbar.pop.popdown()
    win.apply_setting("file_type", ".docx")
    check([f.name for f in vault.iterdir() if not f.name.startswith(".")] == [win.saver.stem + ".docx"],
          "switching to .docx converted the file")
    win.rename_file("my journal")
    check((vault / "my journal.docx").exists(), "rename moved the file")
    (vault.parent / "vault2").mkdir()
    win.apply_setting("save_dir", str(vault.parent / "vault2"))
    check((vault.parent / "vault2" / "my journal.docx").exists() and not any(vault.iterdir()),
          "changing folder moved the file")
    win.apply_setting("file_type", ".txt")
    win.apply_setting("theme_mode", "dark")
    win.apply_setting("lines_shown", 5)
    win.apply_setting("font_size", 18)
    win.apply_setting("box_width", 720)

    # narrow window reflow
    win.set_default_size(700, 600)
    pump(500)
    shot(win, "06-narrow")
    check(win._last_w > 0, "resize events arrive via the surface layout signal")
    finish(app)


def finish(app):
    print("FAILURES:", failures or "none")
    app.quit()


app.connect("activate", lambda a: GLib.timeout_add(300, lambda: (run(a), False)[1]))
app.run([])
sys.exit(1 if failures else 0)

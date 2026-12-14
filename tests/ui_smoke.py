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

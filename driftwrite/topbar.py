"""The settings / top bar: file name, type, open, edit view, settings popover."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gio, Gtk, Pango  # noqa: E402

from .storage import FILE_TYPES

THEMES = [("system", "Omarchy theme"), ("light", "Light"), ("dark", "Dark"), ("custom", "Custom colours")]


def _rgba(hex_color: str):
    from gi.repository import Gdk
    c = Gdk.RGBA()
    c.parse(hex_color)
    return c


def _hex(c) -> str:
    return "#%02x%02x%02x" % (round(c.red * 255), round(c.green * 255), round(c.blue * 255))


class TopBar(Gtk.WindowHandle):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self._loading = True
        cfg = win.cfg
        self.add_css_class("dw-topbar")

        row = Gtk.Box(spacing=8)
        for m in ("start", "end"):
            getattr(row, f"set_margin_{m}")(12)
        row.set_margin_top(6)
        row.set_margin_bottom(6)
        self.set_child(row)

        self.name = Gtk.Entry()
        self.name.set_width_chars(26)
        self.name.set_placeholder_text("file name")
        self.name.set_tooltip_text("Rename this file (Enter to confirm)")
        self.name.connect("activate", self._rename)
        row.append(self.name)

        self.type_dd = Gtk.DropDown.new_from_strings(FILE_TYPES)
        self.type_dd.connect("notify::selected", self._type_changed)
        row.append(self.type_dd)

        self.open_btn = Gtk.Button(label="open")
        self.open_btn.set_tooltip_text("Open the file in your default app")
        self.open_btn.connect("clicked", lambda *_: win.open_current_file())
        row.append(self.open_btn)

        row.append(Gtk.Box(hexpand=True))

        self.edit_btn = Gtk.Button(label="edit view")
        self.edit_btn.set_tooltip_text("Reveal and edit everything written so far (Ctrl+E)")
        self.edit_btn.connect("clicked", lambda *_: win.toggle_edit())
        row.append(self.edit_btn)

        self.menu = Gtk.MenuButton(label="settings")
        self.pop = Gtk.Popover()
        self.pop.add_css_class("dw-settings")
        self.menu.set_popover(self.pop)
        self.pop.set_child(self._build_settings(cfg))
        row.append(self.menu)

        row.append(Gtk.WindowControls(side=Gtk.PackType.END))
        self._loading = False
        self.refresh()

    # ----------------------------------------------------------- settings UI
    def _build_settings(self, cfg) -> Gtk.Grid:
        g = Gtk.Grid(column_spacing=14, row_spacing=8)
        for m in ("start", "end", "top", "bottom"):
            getattr(g, f"set_margin_{m}")(14)
        r = [0]

        def add(label, widget):
            l = Gtk.Label(label=label, xalign=0)
            g.attach(l, 0, r[0], 1, 1)
            widget.set_hexpand(True)
            g.attach(widget, 1, r[0], 1, 1)
            r[0] += 1
            return widget

        def spin(lo, hi, step, value, key):
            s = Gtk.SpinButton.new_with_range(lo, hi, step)
            s.set_value(value)
            s.connect("value-changed", lambda w: self._set(key, int(w.get_value())))
            return s

        self.lines = add("lines shown", spin(2, 12, 1, cfg.lines_shown, "lines_shown"))
        self.dir_dd = add("fade direction", Gtk.DropDown.new_from_strings(["up", "down"]))
        self.dir_dd.set_selected(0 if cfg.fade_direction == "up" else 1)
        self.dir_dd.connect("notify::selected",
                            lambda w, _p: self._set("fade_direction", "up" if w.get_selected() == 0 else "down"))
        self.slots = add("pin slots", spin(1, 5, 1, cfg.pin_slots, "pin_slots"))
        self.width = add("box width (px)", spin(320, 1600, 20, cfg.box_width, "box_width"))

        self.theme_dd = add("theme", Gtk.DropDown.new_from_strings([t[1] for t in THEMES]))
        self.theme_dd.set_selected([t[0] for t in THEMES].index(cfg.theme_mode))
        self.theme_dd.connect("notify::selected", self._theme_changed)

        self.colors = {}
        for key, label in (("custom_bg", "  background"), ("custom_fg", "  text"), ("custom_accent", "  accent")):
            btn = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog())
            btn.set_rgba(_rgba(getattr(cfg, key)))
            btn.connect("notify::rgba", lambda w, _p, k=key: self._set(k, _hex(w.get_rgba())))
            self.colors[key] = (add(label, btn), g.get_child_at(0, r[0] - 1))

        self.font = add("font", Gtk.FontDialogButton(dialog=Gtk.FontDialog()))
        self.font.set_level(Gtk.FontLevel.FAMILY)
        self.font.set_font_desc(Pango.FontDescription.from_string(cfg.font))
        self.font.connect("notify::font-desc", self._font_changed)
        self.size = add("font size", spin(8, 72, 1, cfg.font_size, "font_size"))

        self.folder = add("save folder", Gtk.Button())
        self.folder.connect("clicked", self._pick_folder)
        self.pattern = add("new file names", Gtk.Entry(text=cfg.name_pattern))
        self.pattern.set_tooltip_text("strftime pattern used for the next new file, e.g. %Y-%m-%d-%H%M")
        self.pattern.connect("changed", lambda w: self._set("name_pattern", w.get_text()))
        self._update_color_rows()
        return g

    def _update_color_rows(self):
        custom = self.win.cfg.theme_mode == "custom"
        for btn, lab in self.colors.values():
            btn.set_visible(custom)
            lab.set_visible(custom)

    # ------------------------------------------------------------- callbacks
    def _set(self, key, value):
        if not self._loading:
            self.win.apply_setting(key, value)

    def _theme_changed(self, dd, _p):
        if self._loading:
            return
        self.win.apply_setting("theme_mode", THEMES[dd.get_selected()][0])
        self._update_color_rows()

    def _font_changed(self, btn, _p):
        desc = btn.get_font_desc()
        if desc and desc.get_family():
            self._set("font", desc.get_family())

    def _type_changed(self, dd, _p):
        if not self._loading:
            self.win.apply_setting("file_type", FILE_TYPES[dd.get_selected()])

    def _rename(self, entry):
        self.win.rename_file(entry.get_text())
        self.win.refocus()

    def _pick_folder(self, *_):
        dialog = Gtk.FileDialog(title="Choose the save folder")
        dialog.set_initial_folder(Gio.File.new_for_path(self.win.cfg.save_dir))

        def done(d, res):
            try:
                f = d.select_folder_finish(res)
            except Exception:
                return
            if f and f.get_path():
                self.win.apply_setting("save_dir", f.get_path())
                self.refresh()

        dialog.select_folder(self.win, None, done)

    # --------------------------------------------------------------- state
    def refresh(self):
        """Re-read file name / type / folder from the window state."""
        self._loading = True
        w = self.win
        if w.saver:
            if not self.name.has_focus():
                self.name.set_text(w.saver.stem)
                self.name.select_region(0, 0)
            self.type_dd.set_selected(FILE_TYPES.index(w.saver.ext))
        self.folder.set_label(w.cfg.save_dir or "choose…")
        self.folder.set_tooltip_text(w.cfg.save_dir)
        self._loading = False

    def is_busy(self) -> bool:
        """True while the user is interacting (popover open or typing a name)."""
        if self.pop.get_visible():
            return True
        f = self.win.get_focus()
        return bool(f and f.is_ancestor(self))

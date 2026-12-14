"""First-run page: three required choices before anything can be typed."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, Gtk  # noqa: E402

from .storage import FILE_TYPES, PATTERN_PRESETS, stem_from_pattern


def _label(text: str, css: str) -> Gtk.Label:
    l = Gtk.Label(label=text, xalign=0)
    l.add_css_class(css)
    return l


class SetupPage(Gtk.Box):
    def __init__(self, win, cfg, on_done):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win, self.cfg, self.on_done = win, cfg, on_done
        self.folder = cfg.save_dir or ""
        self.add_css_class("dw-setup")

        top = Gtk.WindowHandle()
        bar = Gtk.Box()
        bar.set_size_request(-1, 40)
        spacer = Gtk.Box(hexpand=True)
        bar.append(spacer)
        bar.append(Gtk.WindowControls(side=Gtk.PackType.END))
        top.set_child(bar)
        self.append(top)

        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        col.set_size_request(520, -1)
        col.set_halign(Gtk.Align.CENTER)
        col.set_valign(Gtk.Align.CENTER)
        col.set_vexpand(True)
        self.append(col)

        title = Gtk.Label(label="driftwrite", xalign=0)
        title.add_css_class("title")
        col.append(title)
        sub = _label("before you start, choose three things. change them any time later.", "dim")
        sub.set_wrap(True)
        sub.set_margin_bottom(18)
        col.append(sub)

        # 1. file type
        col.append(_label("FILE TYPE", "dw-label"))
        self.type_dd = Gtk.DropDown.new_from_strings(FILE_TYPES)
        self.type_dd.set_selected(FILE_TYPES.index(cfg.file_type) if cfg.file_type in FILE_TYPES else 0)
        self.type_dd.connect("notify::selected", lambda *_: self._preview())
        col.append(self.type_dd)
        hint = _label(".md for an Obsidian vault · .txt plain text · .docx for Word", "dim")
        hint.set_margin_bottom(14)
        col.append(hint)

        # 2. naming convention
        col.append(_label("FILE NAMES", "dw-label"))
        self.preset_dd = Gtk.DropDown.new_from_strings([p[0] for p in PATTERN_PRESETS] + ["Custom pattern"])
        col.append(self.preset_dd)
        self.pattern = Gtk.Entry(text=cfg.name_pattern)
        self.pattern.connect("changed", lambda *_: self._preview())
        col.append(self.pattern)
        self.example = _label("", "dim")
        self.example.set_margin_bottom(14)
        col.append(self.example)
        patterns = [p[1] for p in PATTERN_PRESETS]
        self.preset_dd.set_selected(patterns.index(cfg.name_pattern) if cfg.name_pattern in patterns
                                    else len(patterns))
        self.preset_dd.connect("notify::selected", self._preset_changed)

        # 3. folder
        col.append(_label("SAVE FOLDER", "dw-label"))
        self.folder_btn = Gtk.Button()
        self.folder_btn.connect("clicked", self._choose_folder)
        col.append(self.folder_btn)
        hint2 = _label("any folder, e.g. your Obsidian vault", "dim")
        hint2.set_margin_bottom(22)
        col.append(hint2)

        self.start = Gtk.Button(label="start writing")
        self.start.add_css_class("suggested")
        self.start.connect("clicked", self._finish)
        col.append(self.start)
        self._preview()

    def _preset_changed(self, dd, _p):
        i = dd.get_selected()
        if i < len(PATTERN_PRESETS):
            self.pattern.set_text(PATTERN_PRESETS[i][1])

    def _preview(self):
        ext = FILE_TYPES[self.type_dd.get_selected()]
        self.example.set_text("e.g. " + stem_from_pattern(self.pattern.get_text() or "%Y-%m-%d-%H%M") + ext)
        self.folder_btn.set_label(self.folder or "choose a folder…")
        self.start.set_sensitive(bool(self.folder))

    def _choose_folder(self, *_):
        dialog = Gtk.FileDialog(title="Choose your save folder")
        if self.folder:
            dialog.set_initial_folder(Gio.File.new_for_path(self.folder))

        def done(d, res):
            try:
                f = d.select_folder_finish(res)
            except Exception:
                return
            if f and f.get_path():
                self.folder = f.get_path()
                self._preview()

        dialog.select_folder(self.win, None, done)

    def _finish(self, *_):
        if not self.folder:
            return
        self.on_done(FILE_TYPES[self.type_dd.get_selected()],
                     self.pattern.get_text().strip() or "%Y-%m-%d-%H%M", self.folder)

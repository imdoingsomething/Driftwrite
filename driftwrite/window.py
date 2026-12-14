"""The Driftwrite main window."""

from __future__ import annotations

import math
from typing import Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from . import spell as spellmod
from . import stats as statsmod
from . import theme
from .config import Config
from .model import CUT, Document, Line
from .setup_page import SetupPage
from .storage import Saver, open_with_default_app
from .topbar import TopBar
from .widgets import (CTL_W, attach_word_menu, ctl_button, fade_in, hover_wrap, line_controls,
                      open_fix_popover, pin_controls, squiggles)

IDLE_HIDE_MS = 5000      # chrome hides after this long without interaction
SAVE_DEBOUNCE_MS = 250
REVEAL_DWELL_MS = 350    # pointer must rest at the horizon this long to peel back the fade
BLINK_MS = 530


# ============================================================ flowing viewport

class LineView:
    """One line of the flow: its own widget with its own fade state + controls."""

    def __init__(self, flow: "FlowView", line: Line):
        self.flow, self.line = flow, line
        self.y = self.tgt_y = 0.0
        self.op = self.tgt_op = 0.0
        self.dying = False

        self.widget = Gtk.Box()
        self.widget.set_size_request(flow.total_w, flow.lh)
        pad = Gtk.Box()
        pad.set_size_request(CTL_W, -1)
        self.widget.append(pad)
        self.label = Gtk.Label(xalign=0)
        self.label.add_css_class("dw-line")
        self.widget.append(self.label)
        attach_word_menu(
            flow.win, self.label, lambda: self.line.text,
            lambda: (self.line is flow.win.doc.active, self.line.end == CUT),
            lambda t: flow.win.edit_line(self.line, t), flow.win.refresh_spell)
        self.caret = Gtk.Box()
        self.caret.add_css_class("dw-caret")
        self.caret.set_valign(Gtk.Align.CENTER)
        self.caret.set_size_request(2, int(flow.lh * 0.62))
        self.caret.set_margin_start(1)
        self.widget.append(self.caret)
        self.widget.append(Gtk.Box(hexpand=True))
        self.controls = line_controls(flow.win, line)
        self.wrap = hover_wrap(self.controls, self.widget)
        self.widget.append(self.wrap)

    def update(self, is_active: bool) -> None:
        self.label.set_text(self.line.text)
        self.label.set_attributes(self.flow.win.spell_attrs(self.line.text, is_active, self.line.end == CUT))
        self.caret.set_visible(is_active)
        self.wrap.set_visible(not is_active)


class FlowView(Gtk.Fixed):
    """Holds the last few lines.  Older lines drift off the horizon and dissolve."""

    def __init__(self, win: "DriftwriteWindow"):
        super().__init__()
        self.win = win
        self.views: dict[int, LineView] = {}
        self.n, self.up, self.lh, self.col_w = 5, True, 40, 720
        self._tick = 0
        self._last = None
        self.set_overflow(Gtk.Overflow.VISIBLE)
        self.caret_on = True
        GLib.timeout_add(BLINK_MS, self._blink)

    @property
    def total_w(self) -> int:
        return self.col_w + 2 * CTL_W

    def configure(self, n: int, up: bool, lh: int, col_w: int) -> None:
        self.n, self.up, self.lh, self.col_w = n, up, lh, col_w
        self.set_size_request(self.total_w, (2 * n + 1) * lh)
        for v in list(self.views.values()):
            self._drop(v)
        self.sync(snap=True)

    def row_y(self, age: int) -> float:
        # Symmetric viewport: the active line (age 0) always sits in the middle row,
        # so it stays centred whichever way the older lines recede.
        return (self.n - age) * self.lh if self.up else (self.n + age) * self.lh

    def hot_zone(self, y: float) -> bool:
        """Is y (viewport coords) at the horizon edge, where hovering peels back the fade?"""
        h = (2 * self.n + 1) * self.lh
        return y < 2 * self.lh if self.up else y > h - 2 * self.lh

    def _drop(self, v: LineView) -> None:
        self.views.pop(v.line.id, None)
        if v.widget.get_parent() is self:
            self.remove(v.widget)

    def sync(self, snap: bool = False) -> None:
        doc = self.win.doc
        flow = doc.flow()
        total = len(flow)
        opac = theme.line_opacities(self.n)
        present = set()
        shift = 0.5 * self.lh * (1 if self.up else -1)
        for i, line in enumerate(flow):
            age = total - 1 - i
            present.add(line.id)
            v = self.views.get(line.id)
            if age >= self.n:
                if v:                       # crossing the horizon: dissolve
                    v.dying = True
                    v.tgt_op = 0.0
                    v.tgt_y = self.row_y(self.n) - shift
                continue
            if v is None:
                v = LineView(self, line)
                self.views[line.id] = v
                v.tgt_y = self.row_y(age)
                v.tgt_op = opac[age]
                v.y = v.tgt_y if snap else v.tgt_y + shift
                v.op = v.tgt_op if snap else 0.0
                self.put(v.widget, 0, v.y)
                v.widget.set_opacity(v.op)
            v.dying = False
            v.tgt_y = self.row_y(age)
            v.tgt_op = opac[age]
            v.update(line is doc.active)
        for lid, v in list(self.views.items()):
            if lid not in present:          # pinned / deleted / pulled back
                v.dying = True
                v.tgt_op = 0.0
                if snap:
                    self._drop(v)
        if snap:
            for v in self.views.values():
                v.y, v.op = v.tgt_y, v.tgt_op
                self.move(v.widget, 0, v.y)
                v.widget.set_opacity(v.op)
        else:
            self._start_tick()

    def _start_tick(self) -> None:
        if not self._tick:
            self._last = None
            self._tick = self.add_tick_callback(self._on_tick)

    def _on_tick(self, _w, clock) -> bool:
        t = clock.get_frame_time()
        dt = 0.016 if self._last is None else min(0.05, (t - self._last) / 1e6)
        self._last = t
        k = 1 - math.exp(-dt * 14)
        moving = False
        for v in list(self.views.values()):
            dy, do = v.tgt_y - v.y, v.tgt_op - v.op
            if abs(dy) > 0.3 or abs(do) > 0.01:
                v.y += dy * k
                v.op += do * k
                moving = True
            else:
                v.y, v.op = v.tgt_y, v.tgt_op
            self.move(v.widget, 0, v.y)
            v.widget.set_opacity(max(0.0, min(1.0, v.op)))
            if v.dying and v.tgt_op == 0.0 and v.op < 0.03:
                self._drop(v)
        if not moving:
            self._tick = 0
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _blink(self) -> bool:
        self.caret_on = not self.caret_on
        self.set_caret_visible(self.caret_on)
        return GLib.SOURCE_CONTINUE

    def set_caret_visible(self, on: bool) -> None:
        for v in self.views.values():
            v.caret.set_opacity(1.0 if on else 0.0)

    def solid_caret(self) -> None:
        self.caret_on = True
        self.set_caret_visible(True)


# ============================================================== pinned notes

class PinBar(Gtk.Box):
    def __init__(self, win: "DriftwriteWindow"):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.win = win
        self._sig = None
        self.set_halign(Gtk.Align.CENTER)

    def sync(self, force: bool = False) -> None:
        pins = self.win.doc.pins()
        sig = (tuple((s, l.id, l.text) for s, l in sorted(pins.items())),
               self.win.flow.col_w, self.win.doc.pin_slots)
        if sig == self._sig and not force:
            return
        old = self._sig[0] if self._sig else ()
        self._sig = sig
        while (c := self.get_first_child()) is not None:
            self.remove(c)
        for slot, line in sorted(pins.items()):
            row = self._row(slot, line)
            self.append(row)
            if not any(o[1] == line.id for o in old):
                fade_in(row)

    def _row(self, slot: int, line: Line) -> Gtk.Box:
        row = Gtk.Box()
        pad = Gtk.Box()
        pad.set_size_request(CTL_W, -1)
        row.append(pad)
        card = Gtk.Box(spacing=12)
        card.add_css_class("dw-pin")
        card.set_size_request(self.win.flow.col_w, -1)
        badge = Gtk.Label(label=f"pin {slot}")
        badge.add_css_class("dw-badge")
        card.append(badge)
        text = Gtk.Label(label=line.text, xalign=0, hexpand=True)
        text.add_css_class("dw-pin-text")
        text.set_ellipsize(Pango.EllipsizeMode.END)
        text.set_tooltip_text(line.text)
        card.append(text)
        row.append(card)

        def edit():
            entry = Gtk.Entry(text=line.text, hexpand=True)
            entry.add_css_class("dw-edit-entry")
            card.remove(text)
            card.append(entry)
            entry.grab_focus()

            def commit(*_):
                if entry.get_parent() is card:
                    self.win.edit_line(line, entry.get_text())
                    self.sync(force=True)
                    self.win.refocus()

            def key(_c, kv, *_):
                if kv == Gdk.KEY_Escape:
                    self.sync(force=True)
                    self.win.refocus()
                    return True
                return False

            entry.connect("activate", commit)
            kc = Gtk.EventControllerKey()
            kc.connect("key-pressed", key)
            entry.add_controller(kc)

        ctl = pin_controls(self.win, line, edit)
        row.append(hover_wrap(ctl, row))
        return row


# ================================================================= edit view

class EditPanel(Gtk.Box):
    """The hover-reveal view: everything written so far, editable line by line."""

    def __init__(self, win: "DriftwriteWindow"):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = win
        self.touched = False
        self.add_css_class("dw-edit")
        self.set_size_request(win.flow.total_w, -1)
        self.set_halign(Gtk.Align.CENTER)
        self.set_vexpand(True)
        self.set_margin_top(54)      # clear of the (auto-revealing) top bar
        self.set_margin_bottom(14)

        head = Gtk.Box(spacing=10)
        head.set_margin_start(CTL_W)
        head.set_margin_end(14)
        head.set_margin_top(10)
        head.set_margin_bottom(6)
        lab = Gtk.Label(label="edit view · typing is paused", xalign=0, hexpand=True)
        lab.add_css_class("dw-label")
        head.append(lab)
        exit_btn = Gtk.Button(label="exit view  (esc)")
        exit_btn.add_css_class("dw-ctl")
        exit_btn.set_can_focus(False)
        exit_btn.connect("clicked", lambda *_: win.close_edit())
        head.append(exit_btn)
        self.append(head)

        # while editing, pinned notes move to the very top, above all the text
        self.pins = PinBar(win)
        self.pins.set_margin_bottom(8)
        self.append(self.pins)

        self.scroll = Gtk.ScrolledWindow(vexpand=True)
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.scroll.set_child(self.list)
        self.append(self.scroll)

        motion = Gtk.EventControllerMotion()
        motion.connect("notify::contains-pointer", self._pointer)
        self.add_controller(motion)
        self._leave_timer = 0

    def _pointer(self, motion, _p):
        if self._leave_timer:
            GLib.source_remove(self._leave_timer)
            self._leave_timer = 0
        if not motion.get_property("contains-pointer") and not self.touched:
            self._leave_timer = GLib.timeout_add(600, self._leave)

    def _leave(self):
        self._leave_timer = 0
        self.win.close_edit()
        return GLib.SOURCE_REMOVE

    def rebuild(self, to_end: bool = False) -> None:
        adj = self.scroll.get_vadjustment()
        keep = adj.get_value()
        while (c := self.list.get_first_child()) is not None:
            self.list.remove(c)
        doc = self.win.doc
        self.pins.sync(force=True)
        for line in doc.lines:
            if line is doc.active and not line.text:
                continue
            self.list.append(self._row(line))
        if to_end:
            GLib.idle_add(lambda: adj.set_value(adj.get_upper()) and False)
        else:
            GLib.idle_add(lambda: adj.set_value(keep) and False)

    def _row(self, line: Line) -> Gtk.Box:
        row = Gtk.Box()
        row.add_css_class("dw-row")
        if line.retired:
            row.add_css_class("dw-retired")
        if line.pin_slot:
            row.add_css_class("dw-pinned-row")   # highlighted where it was pinned
        badge = Gtk.Label(xalign=1)
        badge.add_css_class("dw-badge")
        badge.set_size_request(CTL_W - 14, -1)
        badge.set_margin_end(14)
        if line.pin_slot:
            badge.set_text(f"pin {line.pin_slot}")
        elif line.retired:
            badge.set_text("old pin")
        row.append(badge)
        entry = Gtk.Entry(text=line.text, hexpand=True)
        entry.set_has_frame(False)
        entry.add_css_class("dw-edit-entry")
        doc = self.win.doc

        def attrs(e=entry, l=line):
            e.set_attributes(self.win.spell_attrs(e.get_text(), l is doc.active, l.end == CUT))

        def on_changed(e, l=line):
            attrs()
            self.win.edit_line(l, e.get_text(), from_edit=True)

        entry.connect("changed", on_changed)
        attach_word_menu(
            self.win, entry, entry.get_text,
            lambda l=line: (l is doc.active, l.end == CUT),
            entry.set_text, lambda: (attrs(), self.win.refresh_spell()))
        attrs()
        fc = Gtk.EventControllerFocus()
        fc.connect("enter", lambda *_: setattr(self, "touched", True))
        entry.add_controller(fc)
        row.append(entry)
        fix = None
        if self.win.spell_on and self.win.speller.find(line.text):
            fix = ctl_button("abc", "Fix spelling in this line", lambda e=entry: open_fix_popover(
                self.win, e, e.get_text(), e.set_text, lambda: (attrs(), self.win.refresh_spell())))
        ctl = (pin_controls(self.win, line, extra=fix) if line.pin_slot
               else line_controls(self.win, line, extra=fix))
        row.append(hover_wrap(ctl, row, width=CTL_W + 14))
        return row


# ================================================================ main window

class DriftwriteWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Driftwrite")
        self.add_css_class("driftwrite")
        self.set_default_size(1100, 760)
        self.set_decorated(False)   # we draw our own (auto-hiding) controls

        self.cfg = Config.load()
        self.speller = spellmod.Speller(self.cfg.spell_lang)
        self.session = statsmod.Session()
        self.error_rgb = theme.DARK.error
        self.resolved_font = "monospace"
        self.doc = Document(self.cfg.pin_slots)
        self.saver: Optional[Saver] = None
        self.edit_open = False
        self._save_id = 0
        self._idle_id = 0
        self._dwell_id = 0
        self._reflow_id = 0
        self._ptr_y = 9999.0
        self._last_w = -1
        self._typed = False
        self._watch_fp = None
        self._stats_id = 0
        self._stats_tick = 0
        self._spell_id = 0
        self.provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), self.provider, Gtk.STYLE_PROVIDER_PRIORITY_USER)

        # ---- layout
        self.root = Gtk.Overlay()
        self.root.add_css_class("dw-root")
        self.set_child(self.root)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.root.set_child(self.stack)

        self.flow = FlowView(self)
        self.pinbar = PinBar(self)
        self.edit = EditPanel(self)
        self._build_write_page()

        self.ruler = Gtk.Label(label="Ag")
        self.ruler.add_css_class("dw-line")
        self.ruler.set_opacity(0)
        self.ruler.set_can_target(False)
        self.ruler.set_halign(Gtk.Align.START)
        self.ruler.set_valign(Gtk.Align.START)
        self.root.add_overlay(self.ruler)

        self.topbar = TopBar(self)
        self.topbar_rev = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.CROSSFADE,
                                       transition_duration=250)
        self.topbar_rev.set_valign(Gtk.Align.START)
        self.topbar_rev.set_child(self.topbar)
        self.root.add_overlay(self.topbar_rev)

        self.stats_lbl = Gtk.Label()
        self.stats_lbl.add_css_class("dw-stats")
        self.stats_rev = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.CROSSFADE,
                                      transition_duration=400)
        self.stats_rev.set_halign(Gtk.Align.CENTER)
        self.stats_rev.set_valign(Gtk.Align.END)
        self.stats_rev.set_margin_bottom(16)
        self.stats_rev.set_can_target(False)
        self.stats_rev.set_child(self.stats_lbl)
        self.root.add_overlay(self.stats_rev)

        self.toast_lbl = Gtk.Label()
        self.toast_lbl.add_css_class("dw-toast")
        self.toast_rev = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.CROSSFADE)
        self.toast_rev.set_halign(Gtk.Align.CENTER)
        self.toast_rev.set_valign(Gtk.Align.END)
        self.toast_rev.set_margin_bottom(28)
        self.toast_rev.set_can_target(False)
        self.toast_rev.set_child(self.toast_lbl)
        self.root.add_overlay(self.toast_rev)
        self._toast_id = 0

        # ---- input
        self.im = Gtk.IMMulticontext()
        self.im.connect("commit", lambda _im, text: self.type_text(text))
        keys = Gtk.EventControllerKey()
        keys.set_im_context(self.im)
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)
        self.im.set_client_widget(self)

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_pointer)
        self.root.add_controller(motion)
        self.topbar.pop.connect("notify::visible", lambda *_: self._arm_idle())

        self.connect("close-request", self._on_close)
        self.connect("realize", lambda *_: self.get_surface().connect("layout", self._on_layout))
        GLib.timeout_add_seconds(2, self._watch_theme)

        self.apply_theme()
        self.connect("map", lambda *_: GLib.idle_add(self.refocus))
        if self.cfg.configured and self.cfg.save_dir:
            self._start_session()
        else:
            self._show_setup()

    def refocus(self) -> None:
        """Put keyboard focus back on the writing surface."""
        self.surface.grab_focus()

    # ------------------------------------------------------------- building
    def _build_write_page(self) -> None:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        center = Gtk.Overlay()
        center.set_vexpand(True)
        holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        holder.set_halign(Gtk.Align.CENTER)
        holder.set_valign(Gtk.Align.CENTER)
        holder.set_focusable(True)          # keeps keyboard focus off the top bar's widgets
        holder.add_css_class("dw-surface")
        self.surface = holder
        # Pins live in the empty half of the viewport, just past the writing line.
        flow_overlay = Gtk.Overlay()
        flow_overlay.set_child(self.flow)
        flow_overlay.add_overlay(self.pinbar)
        flow_overlay.set_clip_overlay(self.pinbar, False)
        flow_overlay.set_overflow(Gtk.Overflow.VISIBLE)
        holder.append(flow_overlay)
        center.set_child(holder)

        self.hint = Gtk.Label(label="just write.  what you write will drift away.\n\n"
                              "ctrl+p  pin a line     ctrl+e  edit view     move to the top edge for settings")
        self.hint.set_justify(Gtk.Justification.CENTER)
        self.hint.add_css_class("dw-hint")
        self.hint.set_halign(Gtk.Align.CENTER)
        self.hint.set_valign(Gtk.Align.CENTER)
        self.hint.set_can_target(False)
        center.add_overlay(self.hint)

        self.edit_rev = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.CROSSFADE,
                                     transition_duration=220)
        self.edit_rev.set_child(self.edit)
        self.edit_rev.set_halign(Gtk.Align.CENTER)
        self.edit_rev.set_valign(Gtk.Align.FILL)
        center.add_overlay(self.edit_rev)
        page.append(center)
        self.stack.add_named(page, "write")

        # hovering the horizon edge of the flow peels back the fade
        hm = Gtk.EventControllerMotion()
        hm.connect("motion", self._on_horizon_motion)
        hm.connect("leave", lambda *_: self._cancel_dwell())
        self.flow.add_controller(hm)

    def _show_setup(self) -> None:
        page = SetupPage(self, self.cfg, self._setup_done)
        self.stack.add_named(page, "setup")
        self.stack.set_visible_child_name("setup")
        self.topbar_rev.set_reveal_child(False)

    def _setup_done(self, file_type, pattern, folder) -> None:
        self.cfg.file_type, self.cfg.name_pattern, self.cfg.save_dir = file_type, pattern, folder
        self.cfg.configured = True
        self.cfg.save()
        self._start_session()
        self.stack.set_visible_child_name("write")
        self.refocus()

    def _start_session(self) -> None:
        self.saver = Saver(self.cfg.save_dir, self.cfg.file_type, self.cfg.name_pattern)
        self.stack.set_visible_child_name("write")
        self.topbar.refresh()
        GLib.idle_add(self._relayout)
        self.topbar_rev.set_reveal_child(True)   # shown briefly, then auto-hides
        self._arm_idle()
        self._arm_stats()
        self.refresh_spell()

    # --------------------------------------------------------------- layout
    def _relayout(self) -> bool:
        """Recompute font metrics and column width, then rebuild the viewport."""
        layout = self.ruler.create_pango_layout("Ag")
        self.lh = max(24, int(layout.get_pixel_size()[1] * 1.45))
        self.col_w = self._column_width()
        self.flow.configure(self.cfg.lines_shown, self.cfg.fade_direction == "up", self.lh, self.col_w)
        self.edit.set_size_request(self.flow.total_w, -1)
        self._place_pins()
        self.doc.reflow(self.fits)
        self.changed(save=False, snap=True)
        return GLib.SOURCE_REMOVE

    def _place_pins(self) -> None:
        """Pins sit a little past the writing line, on the side the text is NOT
        receding toward, so they stay in view."""
        n, lh = self.cfg.lines_shown, self.lh
        offset = int((n + 1.4) * lh)
        pb = self.pinbar
        pb.set_halign(Gtk.Align.CENTER)
        if self.cfg.fade_direction == "up":
            pb.set_valign(Gtk.Align.START)
            pb.set_margin_top(offset)
            pb.set_margin_bottom(0)
        else:
            pb.set_valign(Gtk.Align.END)
            pb.set_margin_bottom(offset)
            pb.set_margin_top(0)

    def _column_width(self, width: Optional[int] = None) -> int:
        avail = max(240, (width or self.get_width() or 1100) - 2 * (CTL_W + 16))
        return max(240, min(self.cfg.box_width, avail))

    def _on_layout(self, _surface, width, _height) -> None:
        """Window was resized: re-wrap after the drag settles (no per-frame polling)."""
        if width == self._last_w:
            return
        self._last_w = width
        if hasattr(self, "lh") and self._column_width(width) != self.col_w:
            if self._reflow_id:
                GLib.source_remove(self._reflow_id)
            self._reflow_id = GLib.timeout_add(120, self._do_reflow)

    def _do_reflow(self) -> bool:
        self._reflow_id = 0
        self._relayout()
        self.pinbar.sync(force=True)
        if self.edit_open:
            self.edit.rebuild()
        return GLib.SOURCE_REMOVE

    @property
    def fits_width(self) -> int:
        return getattr(self, "col_w", 720) - 6

    def fits(self, text: str) -> bool:
        return self.ruler.create_pango_layout(text).get_pixel_size()[0] <= self.fits_width

    # --------------------------------------------------------------- theme
    def apply_theme(self) -> None:
        pal = theme.resolve_palette(self.cfg)
        self.resolved_font = self.cfg.font or theme.system_font()
        self.error_rgb = pal.error
        css = theme.build_css(pal, self.resolved_font, self.cfg.font_size)
        self.provider.load_from_string(css)
        settings = Gtk.Settings.get_default()
        scheme = getattr(Gtk, "InterfaceColorScheme", None)
        if scheme is not None and settings.find_property("gtk-interface-color-scheme"):
            settings.set_property("gtk-interface-color-scheme", scheme.DARK if pal.dark else scheme.LIGHT)
        else:   # GTK older than 4.20
            settings.set_property("gtk-application-prefer-dark-theme", pal.dark)
        self._watch_fp = self._fingerprint()

    def _fingerprint(self) -> tuple:
        return (theme.theme_fingerprint() if self.cfg.theme_mode == "system" else (),
                theme.font_fingerprint() if not self.cfg.font else ())

    def _watch_theme(self) -> bool:
        """Follow Omarchy live: theme switches and font changes."""
        if self._fingerprint() != self._watch_fp:
            self.apply_theme()
            GLib.idle_add(self._relayout)
            self.topbar.refresh()
        return GLib.SOURCE_CONTINUE

    # ------------------------------------------------------------- settings
    def apply_setting(self, key: str, value) -> None:
        setattr(self.cfg, key, value)
        self.cfg.save()
        if key in ("theme_mode", "custom_bg", "custom_fg", "custom_accent"):
            self.apply_theme()
        elif key in ("font", "font_size"):
            self.apply_theme()
            GLib.idle_add(self._relayout)
            self.topbar.refresh()
        elif key in ("spell_check", "spell_lang"):
            if key == "spell_lang":
                self.speller.load(value)
                if not self.speller.available:
                    self.toast(f"spell check: {self.speller.error}")
            self.changed(save=False)
            self.refresh_spell()
        elif key == "show_metrics" or key.startswith("stat_"):
            if self.cfg.show_metrics:
                self.show_stats()
            else:
                self.hide_stats()
        elif key in ("lines_shown", "fade_direction", "box_width"):
            self._relayout()
            self.pinbar.sync(force=True)
        elif key == "pin_slots":
            self.doc.resize_pin_slots(value)
            self._relayout()
            self.pinbar.sync(force=True)
            self.changed()
        elif key == "file_type" and self.saver:
            try:
                self.saver.change_ext(value, self.doc)
            except OSError as e:
                self.toast(f"couldn't change file type: {e}")
            self.topbar.refresh()
        elif key == "save_dir" and self.saver:
            try:
                self.saver.change_folder(value, self.doc)
                self.toast(f"saving to {value}")
            except OSError as e:
                self.toast(f"couldn't move file: {e}")

    # -------------------------------------------------------------- editing
    def changed(self, save: bool = True, snap: bool = False, from_edit: bool = False) -> None:
        self.doc.update_seals(self.cfg.lines_shown)
        self.flow.sync(snap=snap)
        self.pinbar.sync()
        self.flow.solid_caret()
        if self.doc.has_content() and not self._typed:
            self._typed = True
            self.hint.set_visible(False)
        if self.edit_open and not from_edit:
            self.edit.rebuild()
        self.refresh_spell()
        if save:
            self.schedule_save()

    def type_text(self, text: str) -> None:
        if self.stack.get_visible_child_name() != "write" or self.edit_open or not text:
            return
        self._cancel_dwell()
        self.hint.set_visible(False)
        self.hide_chrome(force=True)
        self._keystroke(len(text))
        self.doc.insert_text(text, self.fits)
        self.changed()

    def press_enter(self) -> None:
        if self.edit_open:
            return
        self.hide_chrome(force=True)
        self._keystroke(1)
        self.doc.enter()
        self.changed()

    def press_backspace(self) -> None:
        if self.edit_open:
            return
        self.hide_chrome(force=True)
        self._keystroke(0)
        if self.doc.backspace():
            self.changed()

    def pin_line(self, line: Optional[Line] = None, slot: Optional[int] = None) -> None:
        if self.doc.pin(line, slot) is None:
            self.toast("nothing to pin yet")
        self.changed()

    def delete_line(self, line: Line) -> None:
        self.doc.delete(line)
        self.changed()

    def edit_line(self, line: Line, text: str, from_edit: bool = False) -> None:
        self.doc.set_text(line, text)
        self.changed(from_edit=from_edit)

    # ---------------------------------------------------------- spell + stats
    @property
    def spell_on(self) -> bool:
        return self.cfg.spell_check and self.speller.available

    def spell_attrs(self, text: str, open_end: bool = False, cut: bool = False):
        """Pango attributes that draw a wavy underline under misspelled words."""
        spans = self.speller.find(text, open_end, cut) if self.spell_on else []
        return squiggles(text, spans, self.error_rgb)

    def spell_count(self) -> Optional[int]:
        if not self.spell_on:
            return None
        return sum(len(self.speller.find(l.text, l is self.doc.active, l.end == CUT))
                   for l in self.doc.lines)

    def refresh_spell(self) -> None:
        """Update the indicator (debounced: counting every keystroke is wasteful)."""
        if self._spell_id:
            return
        self._spell_id = GLib.timeout_add(300, self._spell_fire)

    def _spell_fire(self) -> bool:
        self._spell_id = 0
        self.topbar.set_spell(self.spell_count())
        if self.stats_rev.get_reveal_child():
            self._update_stats_text()
        return GLib.SOURCE_REMOVE

    def _update_stats_text(self) -> None:
        c, parts = self.cfg, []
        if c.stat_words:
            n = statsmod.count_words(self.doc.blocks())
            parts.append(f"{n} word{'' if n == 1 else 's'}")
        if c.stat_lines:
            n = sum(1 for l in self.doc.lines if l.text.strip())
            parts.append(f"{n} line{'' if n == 1 else 's'}")
        if c.stat_wpm:
            w = self.session.wpm()
            parts.append(f"{w:.0f} wpm" if w is not None else "– wpm")
        if c.stat_timer:
            parts.append(statsmod.fmt_time(self.session.elapsed()))
        if c.stat_spell and self.spell_on:
            parts.append(f"{self.spell_count()} spelling")
        self.stats_lbl.set_text("  ·  ".join(parts))

    def show_stats(self) -> None:
        if not (self.cfg.show_metrics and self.stack.get_visible_child_name() == "write"
                and not self.edit_open):
            return
        self._update_stats_text()
        self.stats_rev.set_reveal_child(True)
        if not self._stats_tick:
            self._stats_tick = GLib.timeout_add_seconds(1, self._stats_tock)

    def _stats_tock(self) -> bool:
        if not self.stats_rev.get_reveal_child():
            self._stats_tick = 0
            return GLib.SOURCE_REMOVE
        self._update_stats_text()
        return GLib.SOURCE_CONTINUE

    def hide_stats(self) -> None:
        self.stats_rev.set_reveal_child(False)

    def _arm_stats(self) -> None:
        """The footer fades in once you pause, and out as soon as you type."""
        if self._stats_id:
            GLib.source_remove(self._stats_id)
            self._stats_id = 0
        if self.cfg.show_metrics:
            self._stats_id = GLib.timeout_add(2000, self._stats_fire)

    def _stats_fire(self) -> bool:
        self._stats_id = 0
        self.show_stats()
        return GLib.SOURCE_REMOVE

    def _keystroke(self, nchars: int) -> None:
        self.session.keystroke(nchars)
        self.hide_stats()
        self._arm_stats()

    # ----------------------------------------------------------- edit view
    def toggle_edit(self) -> None:
        self.close_edit() if self.edit_open else self.open_edit()

    def open_edit(self) -> None:
        if self.edit_open or self.stack.get_visible_child_name() != "write":
            return
        self._cancel_dwell()
        self.edit_open = True
        self.pinbar.set_visible(False)      # pins show at the top of the edit view instead
        self.hide_stats()
        self.edit.touched = False
        self.edit.rebuild(to_end=True)
        self.edit_rev.set_reveal_child(True)
        self.hide_chrome(force=True)

    def close_edit(self) -> None:
        if not self.edit_open:
            return
        self.edit_open = False
        self.pinbar.set_visible(True)
        self._arm_stats()
        self.edit_rev.set_reveal_child(False)
        self.refocus()
        self.doc.reflow(self.fits)      # edited lines may have a new length
        self.changed(snap=True)
        self.pinbar.sync(force=True)

    def _on_horizon_motion(self, _c, _x, y) -> None:
        if self.edit_open or not self.doc.has_content():
            return
        if self.flow.hot_zone(y):
            if not self._dwell_id:
                self._dwell_id = GLib.timeout_add(REVEAL_DWELL_MS, self._dwell_fire)
        else:
            self._cancel_dwell()

    def _dwell_fire(self) -> bool:
        self._dwell_id = 0
        self.open_edit()
        return GLib.SOURCE_REMOVE

    def _cancel_dwell(self) -> None:
        if self._dwell_id:
            GLib.source_remove(self._dwell_id)
            self._dwell_id = 0

    # -------------------------------------------------------------- chrome
    def _on_pointer(self, _c, _x, y) -> None:
        self._ptr_y = y
        if self.stack.get_visible_child_name() != "write":
            return
        if self.cfg.show_metrics and y >= self.get_height() - 70:
            self.show_stats()
        if y <= 44:
            self.show_chrome()
        elif self.topbar_rev.get_reveal_child() and y <= 90:
            self._arm_idle()

    def show_chrome(self) -> None:
        self.topbar_rev.set_reveal_child(True)
        self._arm_idle()

    def _arm_idle(self) -> None:
        if self._idle_id:
            GLib.source_remove(self._idle_id)
        self._idle_id = GLib.timeout_add(IDLE_HIDE_MS, self._idle_fire)

    def _idle_fire(self) -> bool:
        self._idle_id = 0
        self.hide_chrome()
        return GLib.SOURCE_REMOVE

    def hide_chrome(self, force: bool = False) -> None:
        if not self.topbar_rev.get_reveal_child():
            return
        if not force and (self.topbar.is_busy() or self._ptr_y <= 70):
            self._arm_idle()
            return
        if force and self.topbar.pop.get_visible():
            return
        self.topbar_rev.set_reveal_child(False)
        if self._idle_id:
            GLib.source_remove(self._idle_id)
            self._idle_id = 0
        f = self.get_focus()
        if f and f.is_ancestor(self.topbar):
            self.refocus()

    def toast(self, msg: str) -> None:
        self.toast_lbl.set_text(msg)
        self.toast_rev.set_reveal_child(True)
        if self._toast_id:
            GLib.source_remove(self._toast_id)
        self._toast_id = GLib.timeout_add(2800, self._toast_hide)

    def _toast_hide(self) -> bool:
        self._toast_id = 0
        self.toast_rev.set_reveal_child(False)
        return GLib.SOURCE_REMOVE

    # --------------------------------------------------------------- input
    def _on_key(self, _c, keyval, _code, state) -> bool:
        if self.stack.get_visible_child_name() != "write":
            return False
        focus = self.get_focus()
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        char = chr(keyval).lower() if 32 < keyval < 127 else ""
        if ctrl and char == "q":
            self.close()
            return True
        if keyval == Gdk.KEY_Escape:
            if focus and focus.get_ancestor(Gtk.Popover):
                return False
            if self.edit_open:
                self.close_edit()
            else:
                self.refocus()
                self.hide_chrome(force=True)
            return True
        if focus is not None and (focus.get_ancestor(Gtk.Popover) or isinstance(focus, Gtk.Editable)):
            return False
        if ctrl:
            if char == "p":
                self.pin_line()
            elif char == "e":
                self.toggle_edit()
            else:
                return False
            return True
        if self.edit_open:
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.press_enter()
            return True
        if keyval == Gdk.KEY_BackSpace:
            self.press_backspace()
            return True
        return False

    # ----------------------------------------------------------- saving etc
    def schedule_save(self) -> None:
        if self._save_id:
            return
        self._save_id = GLib.timeout_add(SAVE_DEBOUNCE_MS, self._save_fire)

    def _save_fire(self) -> bool:
        self._save_id = 0
        self.flush_save()
        return GLib.SOURCE_REMOVE

    def flush_save(self) -> None:
        if self._save_id:
            GLib.source_remove(self._save_id)
            self._save_id = 0
        if not self.saver:
            return
        try:
            self.saver.save(self.doc)
        except OSError as e:
            self.toast(f"couldn't save: {e}")
        else:
            self.topbar.refresh()

    def rename_file(self, new_stem: str) -> None:
        if not self.saver:
            return
        try:
            self.saver.rename(new_stem)
            self.flush_save()
            self.toast(f"renamed to {self.saver.path.name}")
        except OSError as e:
            self.toast(f"couldn't rename: {e}")
        self.topbar.refresh()

    def open_current_file(self) -> None:
        self.flush_save()
        if not self.saver or not self.saver.path.exists():
            self.toast("nothing written yet")
        elif not open_with_default_app(self.saver.path):
            self.toast("no xdg-open or gio found")

    def _on_close(self, *_) -> bool:
        self.flush_save()
        self.cfg.save()
        return False

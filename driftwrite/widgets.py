"""Small reusable GTK pieces: hover controls, fade-in helper."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

CTL_W = 200   # horizontal room reserved on each side of the text for hover controls


def ctl_button(text: str, tip: str, callback) -> Gtk.Button:
    b = Gtk.Button(label=text)
    b.add_css_class("dw-ctl")
    b.set_tooltip_text(tip)
    b.set_focus_on_click(False)
    b.set_can_focus(False)
    b.connect("clicked", lambda *_: callback())
    return b


def line_controls(win, line, include_pin: bool = True) -> Gtk.Box:
    """Hover controls for a flowing line: pin / pin into slot N / delete."""
    box = Gtk.Box(spacing=3)
    if include_pin:
        box.append(ctl_button("pin", "Pin (Ctrl+P). The oldest pin is replaced when all slots are full",
                              lambda: win.pin_line(line)))
        for n in range(1, win.doc.pin_slots + 1):
            box.append(ctl_button(str(n), f"Pin into slot {n}",
                                  lambda n=n: win.pin_line(line, n)))
    box.append(ctl_button("×", "Delete this line", lambda: win.delete_line(line)))
    return box


def pin_controls(win, line, on_edit=None) -> Gtk.Box:
    """Hover controls for a pinned note: replace / reassign to slot N / delete."""
    box = Gtk.Box(spacing=3)
    if on_edit:
        box.append(ctl_button("edit", "Replace the text of this note", on_edit))
    for n in range(1, win.doc.pin_slots + 1):
        if n != line.pin_slot:
            box.append(ctl_button(str(n), f"Move to slot {n}",
                                  lambda n=n: win.pin_line(line, n)))
    box.append(ctl_button("×", "Delete this note", lambda: win.delete_line(line)))
    return box


def hover_wrap(controls: Gtk.Widget, target: Gtk.Widget, width: int = CTL_W) -> Gtk.Box:
    """A fixed-width slot holding controls that appear while ``target`` is hovered."""
    wrap = Gtk.Box()
    wrap.set_size_request(width, -1)
    controls.set_halign(Gtk.Align.END)
    controls.set_hexpand(True)
    controls.set_valign(Gtk.Align.CENTER)
    controls.set_visible(False)
    wrap.append(controls)

    def changed(motion, _pspec):
        controls.set_visible(motion.get_property("contains-pointer"))

    motion = Gtk.EventControllerMotion()
    motion.connect("notify::contains-pointer", changed)
    target.add_controller(motion)
    return wrap


def fade_in(widget: Gtk.Widget, ms: int = 350) -> None:
    widget.set_opacity(0.0)
    state = {"t0": None}

    def tick(w, clock):
        t = clock.get_frame_time()
        if state["t0"] is None:
            state["t0"] = t
        p = min(1.0, (t - state["t0"]) / (ms * 1000))
        w.set_opacity(p * p * (3 - 2 * p))
        return GLib.SOURCE_CONTINUE if p < 1.0 else GLib.SOURCE_REMOVE

    widget.add_tick_callback(tick)

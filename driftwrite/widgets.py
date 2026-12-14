"""Small reusable GTK pieces: hover controls, fade-in helper."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, GLib, Graphene, Gtk, Pango  # noqa: E402

CTL_W = 200   # horizontal room reserved on each side of the text for hover controls


def ctl_button(text: str, tip: str, callback) -> Gtk.Button:
    b = Gtk.Button(label=text)
    b.add_css_class("dw-ctl")
    b.set_tooltip_text(tip)
    b.set_focus_on_click(False)
    b.set_can_focus(False)
    b.connect("clicked", lambda *_: callback())
    return b


def squiggles(text: str, spans, color: str) -> Pango.AttrList:
    """A wavy error underline under each (start, end, word) span (char offsets)."""
    lst = Pango.AttrList()
    r, g, b = (int(color[i:i + 2], 16) * 257 for i in (1, 3, 5))
    for start, end, _w in spans:
        bs, be = len(text[:start].encode()), len(text[:end].encode())
        for attr in (Pango.attr_underline_new(Pango.Underline.ERROR),
                     Pango.attr_underline_color_new(r, g, b)):
            attr.start_index, attr.end_index = bs, be
            lst.insert(attr)
    return lst


def open_fix_popover(win, anchor: Gtk.Widget, text: str, set_text, refresh) -> None:
    """Suggestions for each misspelling in ``text``.  ``set_text(new)`` applies one."""
    spans = win.speller.find(text)
    pop = Gtk.Popover()
    pop.set_parent(anchor)
    pop.add_css_class("dw-settings")
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    for m in ("start", "end", "top", "bottom"):
        getattr(box, f"set_margin_{m}")(12)
    pop.set_child(box)
    if not spans:
        box.append(Gtk.Label(label="no misspellings in this line"))
    for start, end, word in spans:
        row = Gtk.Box(spacing=6)
        lab = Gtk.Label(label=word, xalign=0)
        lab.set_width_chars(10)
        row.append(lab)
        sugg = win.speller.suggest(word, 4)
        for sug in sugg:
            b = Gtk.Button(label=sug)
            b.connect("clicked", lambda _b, sug=sug, start=start, end=end:
                      (set_text(text[:start] + sug + text[end:]), pop.popdown()))
            row.append(b)
        if not sugg:
            row.append(Gtk.Label(label="no suggestions"))
        add = Gtk.Button(label="add")
        add.set_tooltip_text("Add to your personal dictionary")
        add.connect("clicked", lambda _b, w=word: (win.speller.add(w), refresh(), pop.popdown()))
        ign = Gtk.Button(label="ignore")
        ign.set_tooltip_text("Ignore this word for this session")
        ign.connect("clicked", lambda _b, w=word: (win.speller.ignore(w), refresh(), pop.popdown()))
        row.append(add)
        row.append(ign)
        box.append(row)
    pop.connect("closed", lambda p: GLib.idle_add(p.unparent))
    pop.popup()


def word_at(widget: Gtk.Widget, x: float, y: float, text: str, spans):
    """The misspelled span (start, end, word) under widget-space point (x, y), or None."""
    if isinstance(widget, Gtk.Label):
        layout = widget.get_layout()
        ox, oy = widget.get_layout_offsets()
        lx, ly = x - ox, y - oy
    else:                                    # Gtk.Entry: lay the text out like its inner Gtk.Text
        inner = widget.get_delegate() if isinstance(widget, Gtk.Editable) else widget
        ok, pt = widget.compute_point(inner, Graphene.Point().init(x, y))
        if not ok:
            return None
        lx, ly = pt.x, pt.y
        layout = inner.create_pango_layout(text)
    inside, idx, _trail = layout.xy_to_index(int(lx * Pango.SCALE), int(ly * Pango.SCALE))
    if not inside:
        return None
    char = len(text.encode()[:idx].decode(errors="ignore"))
    for start, end, word in spans:
        if start <= char < end:
            return (start, end, word)
    return None


def open_word_menu(win, anchor: Gtk.Widget, text: str, span, set_text, refresh, x: float, y: float) -> None:
    """A small menu for one misspelled word: suggestions, add to dictionary, ignore."""
    start, end, word = span
    pop = Gtk.Popover()
    pop.set_parent(anchor)
    pop.set_has_arrow(False)
    pop.set_position(Gtk.PositionType.BOTTOM)
    rect = Gdk.Rectangle()
    rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
    pop.set_pointing_to(rect)
    pop.add_css_class("dw-settings")
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    for m in ("start", "end", "top", "bottom"):
        getattr(box, f"set_margin_{m}")(6)
    pop.set_child(box)

    def item(label: str, cb, tip: str = "") -> None:
        b = Gtk.Button(label=label, has_frame=False)
        b.get_child().set_xalign(0)
        b.set_can_focus(False)
        if tip:
            b.set_tooltip_text(tip)
        b.connect("clicked", lambda *_: (pop.popdown(), cb()))
        box.append(b)

    sugg = win.speller.suggest(word, 6)
    for sug in sugg:
        item(sug, lambda sug=sug: (set_text(text[:start] + sug + text[end:]), refresh()))
    if not sugg:
        box.append(Gtk.Label(label="no suggestions", xalign=0))
    box.append(Gtk.Separator())
    item("add to dictionary", lambda: (win.speller.add(word), refresh()),
         "Add to your personal dictionary")
    item("ignore", lambda: (win.speller.ignore(word), refresh()),
         "Ignore this word for this session")
    pop.connect("closed", lambda p: (GLib.idle_add(p.unparent), None if win.edit_open else win.refocus()))
    pop.popup()


def attach_word_menu(win, widget: Gtk.Widget, get_text, get_flags, set_text, refresh) -> None:
    """Left or right click on a misspelled word in ``widget`` opens its suggestion menu.

    ``get_flags()`` -> (open_end, cut) as for Speller.find; ``set_text(new)`` applies a fix."""
    def on_click(g, _n, x, y):
        if not win.spell_on:
            return
        text = get_text()
        spans = win.speller.find(text, *get_flags())
        span = word_at(widget, x, y, text, spans) if spans else None
        if span:
            g.set_state(Gtk.EventSequenceState.CLAIMED)
            open_word_menu(win, widget, text, span, set_text, refresh, x, y)

    for button in (Gdk.BUTTON_PRIMARY, Gdk.BUTTON_SECONDARY):
        g = Gtk.GestureClick(button=button)
        g.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        g.connect("released" if button == Gdk.BUTTON_PRIMARY else "pressed", on_click)
        widget.add_controller(g)


def line_controls(win, line, include_pin: bool = True, extra=None) -> Gtk.Box:
    """Hover controls for a flowing line: pin / pin into slot N / delete."""
    box = Gtk.Box(spacing=3)
    if extra is not None:
        box.append(extra)
    if include_pin:
        box.append(ctl_button("pin", "Pin (Ctrl+P). The oldest pin is replaced when all slots are full",
                              lambda: win.pin_line(line)))
        for n in range(1, win.doc.pin_slots + 1):
            box.append(ctl_button(str(n), f"Pin into slot {n}",
                                  lambda n=n: win.pin_line(line, n)))
    box.append(ctl_button("×", "Delete this line", lambda: win.delete_line(line)))
    return box


def pin_controls(win, line, on_edit=None, extra=None) -> Gtk.Box:
    """Hover controls for a pinned note: replace / reassign to slot N / delete."""
    box = Gtk.Box(spacing=3)
    if extra is not None:
        box.append(extra)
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

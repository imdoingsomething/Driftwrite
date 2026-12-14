"""Application entry point."""

import sys

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from . import APP_ID
from .window import DriftwriteWindow


class DriftwriteApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)

    def do_activate(self):
        win = self.props.active_window or DriftwriteWindow(self)
        win.present()


def main() -> int:
    return DriftwriteApp().run(sys.argv)

"""Single-instance Gtk.Application for nfile."""
from __future__ import annotations

import os
import sys
from typing import List

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk

from nfile import __app_id__
from nfile.dbus_service import FileManager1Service
from nfile.i18n import set_language
from nfile.settings import Settings
from nfile.window import NFileWindow


def _load_nos_css(settings: Settings) -> None:
    if settings.get("theme", "nos-dark") != "nos-dark":
        return
    css_path = os.path.join(os.path.dirname(__file__), "style", "nfile-dark.css")
    if not os.path.isfile(css_path):
        return
    provider = Gtk.CssProvider()
    try:
        provider.load_from_path(css_path)
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
    except Exception:
        pass


class NFileApplication(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id=__app_id__,
            flags=Gio.ApplicationFlags.HANDLES_OPEN,
        )
        self.settings = Settings()
        set_language(str(self.settings.get("language", "auto")))
        self._css_loaded = False
        self._fm1 = FileManager1Service(lambda uri: self._open_window(uri))

    def do_startup(self) -> None:
        Gtk.Application.do_startup(self)
        self._load_theme()
        self._fm1.register()

    def _load_theme(self) -> None:
        if self._css_loaded:
            return
        self._css_loaded = True
        _load_nos_css(self.settings)

    def _open_window(self, start_uri: str | None = None) -> NFileWindow:
        win = NFileWindow(self, self.settings, start_uri=start_uri)
        win.show_all()
        win.present()
        return win

    def do_activate(self) -> None:
        self._open_window(None)

    def do_open(self, files: List[Gio.File], _n_files: int, _hint: str) -> None:
        if not files:
            self._open_window(None)
            return
        for gfile in files:
            self._open_window(gfile.get_uri())


def main(argv: List[str] | None = None) -> int:
    args = list(sys.argv if argv is None else argv)
    if "--desktop" in args:
        # Distinct WM_CLASS so bamfdaemon/Plank never confuses the DESKTOP
        # window with normal org.nos.NFile file manager windows.
        GLib.set_prgname("nfile-desktop")
        GLib.set_application_name("nfile-desktop")
        import subprocess

        settings = Settings()
        set_language(str(settings.get("language", "auto")))
        _load_nos_css(settings)
        from nfile.desktop.desktop_window import DesktopWindow

        def _open_folder(uri: str) -> None:
            if not uri or uri == "mypc:///":
                subprocess.Popen(["nfile"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                subprocess.Popen(["nfile", uri], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        win = DesktopWindow(on_open_folder=_open_folder)
        win.connect("destroy", Gtk.main_quit)
        win.show_all()
        Gtk.main()
        return 0
    GLib.set_prgname("org.nos.NFile")
    GLib.set_application_name("org.nos.NFile")
    app = NFileApplication()
    return int(app.run(args))

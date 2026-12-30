"""Deep recursive folder search dialog (runs off the UI thread)."""
from __future__ import annotations

import os
import threading
from typing import Callable

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk

from nfile.utils import format_size


class DeepSearchDialog(Gtk.Dialog):
    def __init__(
        self,
        parent: Gtk.Window,
        root_dir: str,
        on_open_folder: Callable[[str], None],
    ) -> None:
        super().__init__(
            title=f"Search in {os.path.basename(root_dir) or root_dir}",
            transient_for=parent,
            flags=Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        self.root_dir = root_dir
        self._on_open_folder = on_open_folder
        self._cancel = threading.Event()
        self.set_default_size(680, 460)
        self.set_border_width(12)

        box = self.get_content_area()
        box.set_spacing(8)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._entry = Gtk.SearchEntry()
        self._entry.get_style_context().add_class("nfile-search")
        self._entry.set_placeholder_text("Search filenames recursively…")
        self._entry.connect("activate", lambda *_: self._start_search())
        row.pack_start(self._entry, True, True, 0)

        self._btn_search = Gtk.Button(label="Search")
        self._btn_search.get_style_context().add_class("nfile-tool")
        self._btn_search.connect("clicked", lambda *_: self._start_search())
        row.pack_start(self._btn_search, False, False, 0)
        box.pack_start(row, False, False, 0)

        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        # (name, folder, size_text, full_path)
        self._store = Gtk.ListStore(str, str, str, str)
        self._tv = Gtk.TreeView(model=self._store)
        for idx, title, expand in ((0, "Name", False), (1, "Location", True), (2, "Size", False)):
            col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=idx)
            col.set_expand(expand)
            col.set_resizable(True)
            self._tv.append_column(col)
        self._tv.connect("row-activated", self._on_row_activated)
        sc.add(self._tv)
        box.pack_start(sc, True, True, 0)

        self._status = Gtk.Label(label=f"Root: {root_dir}", xalign=0)
        self._status.get_style_context().add_class("nfile-preview-meta")
        box.pack_start(self._status, False, False, 0)

        self.add_button("Close", Gtk.ResponseType.CLOSE)
        self.connect("response", lambda *_: self.destroy())
        self.connect("destroy", lambda *_: self._cancel.set())
        self.show_all()
        self._entry.grab_focus()

    def _start_search(self) -> None:
        query = self._entry.get_text().strip().casefold()
        if not query:
            return
        self._cancel.set()
        self._cancel = threading.Event()
        cancel_ev = self._cancel
        self._store.clear()
        self._status.set_text("Searching…")

        def _worker() -> None:
            found = 0
            for root, dirs, files in os.walk(self.root_dir):
                if cancel_ev.is_set():
                    break
                for name in dirs + files:
                    if cancel_ev.is_set():
                        break
                    if query in name.casefold():
                        full = os.path.join(root, name)
                        try:
                            sz = "—" if os.path.isdir(full) else format_size(os.path.getsize(full))
                        except OSError:
                            sz = "—"
                        GLib.idle_add(self._store.append, [name, root, sz, full])
                        found += 1
                        if found >= 500:
                            cancel_ev.set()
                            break
            GLib.idle_add(
                self._status.set_text,
                f"Found {found} match(es)" + (" (limit 500 reached)." if found >= 500 else "."),
            )

        threading.Thread(target=_worker, daemon=True).start()

    def _on_row_activated(self, _tv, path, _col) -> None:
        it = self._store.get_iter(path)
        full = self._store.get_value(it, 3)
        if os.path.isdir(full):
            self._on_open_folder(full)
        else:
            try:
                Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(full).get_uri(), None)
            except Exception:
                self._on_open_folder(os.path.dirname(full))

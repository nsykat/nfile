"""Batch Rename dialog with live preview (Find/Replace, Prefix/Suffix, Numbering, Case)."""
from __future__ import annotations

import os
from typing import Callable, List, Tuple

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, Gtk

from nfile.model import FileEntry


def compute_renamed_name(
    original: str,
    index: int,
    find: str = "",
    replace: str = "",
    prefix: str = "",
    suffix: str = "",
    add_number: bool = False,
    start_num: int = 1,
    pad: int = 2,
    case_mode: str = "keep",
    is_dir: bool = False,
) -> str:
    """Compute a new filename while preserving extension for files."""
    if is_dir:
        stem, ext = original, ""
    else:
        stem, ext = os.path.splitext(original)
    if find:
        stem = stem.replace(find, replace)
    if case_mode == "lower":
        stem = stem.lower()
    elif case_mode == "upper":
        stem = stem.upper()
    elif case_mode == "title":
        stem = stem.title()
    if prefix:
        stem = prefix + stem
    if suffix:
        stem = stem + suffix
    if add_number:
        num = str(start_num + index).zfill(max(1, pad))
        stem = f"{stem}_{num}"
    return stem + ext


class BatchRenameDialog(Gtk.Dialog):
    def __init__(self, parent: Gtk.Window, entries: List[FileEntry], on_done: Callable[[], None]) -> None:
        super().__init__(
            title=f"Batch Rename ({len(entries)} items)",
            transient_for=parent,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        self.entries = entries
        self._on_done = on_done
        self.set_default_size(600, 440)
        self.set_border_width(12)

        box = self.get_content_area()
        box.set_spacing(8)

        grid = Gtk.Grid(column_spacing=8, row_spacing=6)
        self._find = self._mk_entry(grid, 0, 0, "Find:")
        self._repl = self._mk_entry(grid, 0, 2, "Replace:")
        self._prefix = self._mk_entry(grid, 1, 0, "Prefix:")
        self._suffix = self._mk_entry(grid, 1, 2, "Suffix:")

        self._num_chk = Gtk.CheckButton(label="Add sequence number")
        self._num_chk.connect("toggled", lambda *_: self._refresh_preview())
        grid.attach(self._num_chk, 0, 2, 2, 1)

        case_lbl = Gtk.Label(label="Case:", xalign=1)
        self._case = Gtk.ComboBoxText()
        for cid, clbl in (("keep", "Keep"), ("lower", "lowercase"), ("upper", "UPPERCASE"), ("title", "Title Case")):
            self._case.append(cid, clbl)
        self._case.set_active_id("keep")
        self._case.connect("changed", lambda *_: self._refresh_preview())
        grid.attach(case_lbl, 2, 2, 1, 1)
        grid.attach(self._case, 3, 2, 1, 1)
        box.pack_start(grid, False, False, 0)

        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        self._store = Gtk.ListStore(str, str)
        tv = Gtk.TreeView(model=self._store)
        tv.append_column(Gtk.TreeViewColumn("Original", Gtk.CellRendererText(), text=0))
        tv.append_column(Gtk.TreeViewColumn("New Name", Gtk.CellRendererText(), text=1))
        sc.add(tv)
        box.pack_start(sc, True, True, 0)

        self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        self.add_button("Rename All", Gtk.ResponseType.OK)
        self._refresh_preview()
        self.show_all()

        if self.run() == Gtk.ResponseType.OK:
            self._apply()
        self.destroy()

    def _mk_entry(self, grid: Gtk.Grid, row: int, col: int, label: str) -> Gtk.Entry:
        lbl = Gtk.Label(label=label, xalign=1)
        ent = Gtk.Entry()
        ent.set_hexpand(True)
        ent.get_style_context().add_class("nfile-entry")
        ent.connect("changed", lambda *_: self._refresh_preview())
        grid.attach(lbl, col, row, 1, 1)
        grid.attach(ent, col + 1, row, 1, 1)
        return ent

    def _plan(self) -> List[Tuple[FileEntry, str]]:
        out = []
        for idx, e in enumerate(self.entries):
            new_n = compute_renamed_name(
                e.display_name,
                idx,
                find=self._find.get_text(),
                replace=self._repl.get_text(),
                prefix=self._prefix.get_text(),
                suffix=self._suffix.get_text(),
                add_number=self._num_chk.get_active(),
                case_mode=self._case.get_active_id() or "keep",
                is_dir=e.is_dir,
            )
            out.append((e, new_n))
        return out

    def _refresh_preview(self) -> None:
        self._store.clear()
        for e, new_n in self._plan():
            self._store.append([e.display_name, new_n])

    def _apply(self) -> None:
        for e, new_n in self._plan():
            if not new_n or new_n == e.display_name:
                continue
            try:
                Gio.File.new_for_uri(e.uri).set_display_name(new_n, None)
            except Exception:
                pass
        self._on_done()

"""Compact horizontal-flow icon list view built on Gtk.IconView."""
from __future__ import annotations

from typing import Callable, List

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gtk, Pango

from nfile.model import FileEntry
from nfile.views import load_entry_icon


class CompactView(Gtk.ScrolledWindow):
    def __init__(
        self,
        icon_size: int,
        click_mode: str,
        on_activate: Callable[[FileEntry], None],
        on_selection_change: Callable[[List[FileEntry]], None],
        on_context_menu: Callable[[List[FileEntry], Gdk.EventButton], None],
    ) -> None:
        super().__init__()
        self._icon_size = max(16, min(32, icon_size // 3))
        self._on_activate = on_activate
        self._on_selection_change = on_selection_change
        self._on_context_menu = on_context_menu
        self._entries: List[FileEntry] = []

        self.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.get_style_context().add_class("nfile-content")

        self._store = Gtk.ListStore(str, GdkPixbuf.Pixbuf)
        self._iv = Gtk.IconView(model=self._store)
        self._iv.get_style_context().add_class("nfile-view")
        self._iv.set_item_orientation(Gtk.Orientation.HORIZONTAL)
        self._iv.set_text_column(0)
        self._iv.set_pixbuf_column(1)
        self._iv.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        self._iv.set_activate_on_single_click(click_mode == "single")
        self._iv.set_row_spacing(2)
        self._iv.set_column_spacing(14)
        self._iv.set_margin(10)
        self._iv.set_item_width(210)
        for cell in self._iv.get_cells():
            if isinstance(cell, Gtk.CellRendererText):
                cell.set_property("ellipsize", Pango.EllipsizeMode.END)
                cell.set_property("xalign", 0.0)

        self._iv.connect("item-activated", self._handle_activate)
        self._iv.connect("selection-changed", lambda *_: self._on_selection_change(self.get_selected()))
        self._iv.connect("button-press-event", self._handle_button)
        self._iv.enable_model_drag_source(
            Gdk.ModifierType.BUTTON1_MASK,
            [Gtk.TargetEntry.new("text/uri-list", 0, 1)],
            Gdk.DragAction.COPY | Gdk.DragAction.MOVE,
        )
        self._iv.connect("drag-data-get", self._handle_drag_get)
        self.add(self._iv)

    def set_icon_size(self, size: int) -> None:
        new_sz = max(16, min(32, size // 3))
        if new_sz == self._icon_size:
            return
        self._icon_size = new_sz
        self.set_entries(self._entries)

    def set_click_mode(self, mode: str) -> None:
        self._iv.set_activate_on_single_click(mode == "single")

    def set_entries(self, entries: List[FileEntry]) -> None:
        self._entries = list(entries)
        self._store.clear()
        for e in self._entries:
            self._store.append([e.display_name, load_entry_icon(e, self._icon_size)])

    def get_selected(self) -> List[FileEntry]:
        out: List[FileEntry] = []
        for path in self._iv.get_selected_items():
            idx = path.get_indices()[0]
            if 0 <= idx < len(self._entries):
                out.append(self._entries[idx])
        return out

    def select_all(self) -> None:
        self._iv.select_all()

    def _handle_activate(self, _iv: Gtk.IconView, path: Gtk.TreePath) -> None:
        idx = path.get_indices()[0]
        if 0 <= idx < len(self._entries):
            self._on_activate(self._entries[idx])

    def _handle_button(self, _iv: Gtk.IconView, event: Gdk.EventButton) -> bool:
        if event.button != 3:
            return False
        path = self._iv.get_path_at_pos(int(event.x), int(event.y))
        if path is not None:
            if not self._iv.path_is_selected(path):
                self._iv.unselect_all()
                self._iv.select_path(path)
            sel = self.get_selected()
        else:
            self._iv.unselect_all()
            sel = []
        self._on_context_menu(sel, event)
        return True

    def _handle_drag_get(self, _iv, _ctx, sel_data, _info, _time) -> None:
        uris = [e.uri for e in self.get_selected()]
        if uris:
            sel_data.set_uris(uris)

"""Icon grid view built on Gtk.IconView."""
from __future__ import annotations

from typing import Callable, List

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gtk

from nfile.model import FileEntry
from nfile.thumbnails import ThumbnailService
from nfile.views import load_entry_icon


class GridView(Gtk.ScrolledWindow):
    def __init__(
        self,
        thumbs: ThumbnailService,
        icon_size: int,
        click_mode: str,
        show_thumbnails: bool,
        on_activate: Callable[[FileEntry], None],
        on_selection_change: Callable[[List[FileEntry]], None],
        on_context_menu: Callable[[List[FileEntry], Gdk.EventButton], None],
    ) -> None:
        super().__init__()
        self._thumbs = thumbs
        self._icon_size = icon_size
        self._click_mode = click_mode
        self._show_thumbnails = show_thumbnails
        self._on_activate = on_activate
        self._on_selection_change = on_selection_change
        self._on_context_menu = on_context_menu
        self._entries: List[FileEntry] = []
        self._uri_to_row: dict[str, Gtk.TreeIter] = {}

        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.get_style_context().add_class("nfile-content")

        # (display_name, pixbuf, uri)
        self._store = Gtk.ListStore(str, GdkPixbuf.Pixbuf, str)
        self._iv = Gtk.IconView(model=self._store)
        self._iv.get_style_context().add_class("nfile-view")
        self._iv.set_text_column(0)
        self._iv.set_pixbuf_column(1)
        self._iv.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        self._iv.set_activate_on_single_click(click_mode == "single")
        self._iv.set_row_spacing(10)
        self._iv.set_column_spacing(8)
        self._iv.set_margin(12)
        self._apply_item_width()

        self._iv.connect("item-activated", self._handle_activate)
        self._iv.connect("selection-changed", self._handle_selection)
        self._iv.connect("button-press-event", self._handle_button)
        self._iv.enable_model_drag_source(
            Gdk.ModifierType.BUTTON1_MASK,
            [Gtk.TargetEntry.new("text/uri-list", 0, 1)],
            Gdk.DragAction.COPY | Gdk.DragAction.MOVE,
        )
        self._iv.connect("drag-data-get", self._handle_drag_get)
        self.add(self._iv)

    def _apply_item_width(self) -> None:
        self._iv.set_item_width(max(86, self._icon_size + 36))

    def set_icon_size(self, size: int) -> None:
        if size == self._icon_size:
            return
        self._icon_size = size
        self._apply_item_width()
        self.set_entries(self._entries)

    def set_click_mode(self, mode: str) -> None:
        self._click_mode = mode
        self._iv.set_activate_on_single_click(mode == "single")

    def set_show_thumbnails(self, enabled: bool) -> None:
        self._show_thumbnails = enabled
        self.set_entries(self._entries)

    def set_entries(self, entries: List[FileEntry]) -> None:
        self._entries = list(entries)
        self._uri_to_row.clear()
        self._store.clear()
        sz = self._icon_size
        for entry in self._entries:
            pb = None
            if self._show_thumbnails and entry.path and self._thumbs.can_thumbnail(entry.path, entry.content_type):
                pb = self._thumbs.request(entry.uri, entry.path, entry.content_type, sz, self._on_thumb_ready)
            if pb is None:
                pb = load_entry_icon(entry, sz)
            it = self._store.append([entry.display_name, pb, entry.uri])
            self._uri_to_row[entry.uri] = it

    def _on_thumb_ready(self, uri: str, pb: GdkPixbuf.Pixbuf) -> None:
        it = self._uri_to_row.get(uri)
        if it is not None and self._store.iter_is_valid(it):
            self._store.set_value(it, 1, pb)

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

    def _handle_selection(self, _iv: Gtk.IconView) -> None:
        self._on_selection_change(self.get_selected())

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

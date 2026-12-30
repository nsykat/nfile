"""Detailed sortable list view built on Gtk.TreeView."""
from __future__ import annotations

from typing import Callable, List

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gtk, Pango

from nfile.model import FileEntry
from nfile.thumbnails import ThumbnailService
from nfile.views import load_entry_icon


class ListView(Gtk.ScrolledWindow):
    def __init__(
        self,
        thumbs: ThumbnailService,
        icon_size: int,
        click_mode: str,
        show_thumbnails: bool,
        on_activate: Callable[[FileEntry], None],
        on_selection_change: Callable[[List[FileEntry]], None],
        on_context_menu: Callable[[List[FileEntry], Gdk.EventButton], None],
        on_sort_request: Callable[[str], None],
    ) -> None:
        super().__init__()
        self._thumbs = thumbs
        self._icon_size = max(16, min(48, icon_size // 2))
        self._click_mode = click_mode
        self._show_thumbnails = show_thumbnails
        self._on_activate = on_activate
        self._on_selection_change = on_selection_change
        self._on_context_menu = on_context_menu
        self._on_sort_request = on_sort_request
        self._entries: List[FileEntry] = []
        self._uri_to_row: dict[str, Gtk.TreeIter] = {}

        self.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.get_style_context().add_class("nfile-content")

        # (pixbuf, name, size_text, type_desc, mtime_text, mode_text, uri)
        self._store = Gtk.ListStore(GdkPixbuf.Pixbuf, str, str, str, str, str, str)
        self._tv = Gtk.TreeView(model=self._store)
        self._tv.get_style_context().add_class("nfile-view")
        self._tv.set_headers_visible(True)
        self._tv.set_rubber_banding(True)
        self._tv.set_activate_on_single_click(click_mode == "single")
        sel = self._tv.get_selection()
        sel.set_mode(Gtk.SelectionMode.MULTIPLE)
        sel.connect("changed", lambda *_: self._on_selection_change(self.get_selected()))

        # Name column (icon + text)
        name_col = Gtk.TreeViewColumn("Name")
        name_col.set_expand(True)
        name_col.set_resizable(True)
        name_col.set_clickable(True)
        name_col.connect("clicked", lambda *_: self._on_sort_request("name"))
        px_r = Gtk.CellRendererPixbuf()
        name_col.pack_start(px_r, False)
        name_col.add_attribute(px_r, "pixbuf", 0)
        tx_r = Gtk.CellRendererText()
        tx_r.set_property("ellipsize", Pango.EllipsizeMode.END)
        name_col.pack_start(tx_r, True)
        name_col.add_attribute(tx_r, "text", 1)
        self._tv.append_column(name_col)

        for col_idx, title, sort_key, xalign, min_w in (
            (2, "Size", "size", 1.0, 82),
            (3, "Type", "type", 0.0, 130),
            (4, "Modified", "mtime", 0.0, 128),
            (5, "Permissions", "", 0.0, 96),
        ):
            r = Gtk.CellRendererText()
            r.set_property("xalign", xalign)
            r.set_property("ellipsize", Pango.EllipsizeMode.END)
            col = Gtk.TreeViewColumn(title, r, text=col_idx)
            col.set_resizable(True)
            col.set_min_width(min_w)
            if sort_key:
                col.set_clickable(True)
                col.connect("clicked", lambda _c, k=sort_key: self._on_sort_request(k))
            self._tv.append_column(col)

        self._tv.connect("row-activated", self._handle_activate)
        self._tv.connect("button-press-event", self._handle_button)
        self._tv.enable_model_drag_source(
            Gdk.ModifierType.BUTTON1_MASK,
            [Gtk.TargetEntry.new("text/uri-list", 0, 1)],
            Gdk.DragAction.COPY | Gdk.DragAction.MOVE,
        )
        self._tv.connect("drag-data-get", self._handle_drag_get)
        self.add(self._tv)

    def set_icon_size(self, size: int) -> None:
        new_sz = max(16, min(48, size // 2))
        if new_sz == self._icon_size:
            return
        self._icon_size = new_sz
        self.set_entries(self._entries)

    def set_click_mode(self, mode: str) -> None:
        self._click_mode = mode
        self._tv.set_activate_on_single_click(mode == "single")

    def set_show_thumbnails(self, enabled: bool) -> None:
        self._show_thumbnails = enabled
        self.set_entries(self._entries)

    def set_entries(self, entries: List[FileEntry]) -> None:
        self._entries = list(entries)
        self._uri_to_row.clear()
        self._store.clear()
        sz = self._icon_size
        for e in self._entries:
            pb = None
            if self._show_thumbnails and e.path and self._thumbs.can_thumbnail(e.path, e.content_type):
                pb = self._thumbs.request(e.uri, e.path, e.content_type, sz, self._on_thumb_ready)
            if pb is None:
                pb = load_entry_icon(e, sz)
            it = self._store.append([pb, e.display_name, e.size_text, e.type_desc, e.mtime_text, e.mode_text, e.uri])
            self._uri_to_row[e.uri] = it

    def _on_thumb_ready(self, uri: str, pb: GdkPixbuf.Pixbuf) -> None:
        it = self._uri_to_row.get(uri)
        if it is not None and self._store.iter_is_valid(it):
            self._store.set_value(it, 0, pb)

    def get_selected(self) -> List[FileEntry]:
        _model, paths = self._tv.get_selection().get_selected_rows()
        out: List[FileEntry] = []
        for path in paths:
            idx = path.get_indices()[0]
            if 0 <= idx < len(self._entries):
                out.append(self._entries[idx])
        return out

    def select_all(self) -> None:
        self._tv.get_selection().select_all()

    def _handle_activate(self, _tv: Gtk.TreeView, path: Gtk.TreePath, _col) -> None:
        idx = path.get_indices()[0]
        if 0 <= idx < len(self._entries):
            self._on_activate(self._entries[idx])

    def _handle_button(self, _tv: Gtk.TreeView, event: Gdk.EventButton) -> bool:
        if event.button != 3:
            return False
        hit = self._tv.get_path_at_pos(int(event.x), int(event.y))
        sel_obj = self._tv.get_selection()
        if hit is not None:
            path = hit[0]
            if not sel_obj.path_is_selected(path):
                sel_obj.unselect_all()
                sel_obj.select_path(path)
            sel = self.get_selected()
        else:
            sel_obj.unselect_all()
            sel = []
        self._on_context_menu(sel, event)
        return True

    def _handle_drag_get(self, _tv, _ctx, sel_data, _info, _time) -> None:
        uris = [e.uri for e in self.get_selected()]
        if uris:
            sel_data.set_uris(uris)

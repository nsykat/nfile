"""Reusable FilePane widget encapsulating one folder view, history, and model.

Used for both single-pane tabs and F3 Dual-Pane side-by-side split views.
"""
from __future__ import annotations

import os
from typing import Callable, List, Optional
from urllib.parse import unquote, urlparse

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, Gtk

from nfile.model import FileEntry, FolderModel, filter_and_sort
from nfile.settings import Settings
from nfile.thumbnails import ThumbnailService
from nfile.utils import human_uri_display
from nfile.views.compact import CompactView
from nfile.views.grid import GridView
from nfile.views.listview import ListView

_URI_TARGETS = [Gtk.TargetEntry.new("text/uri-list", 0, 1)]


class FilePane(Gtk.Box):
    def __init__(
        self,
        settings: Settings,
        thumbs: ThumbnailService,
        start_uri: str,
        on_focus: Callable[["FilePane"], None],
        on_state_change: Callable[["FilePane"], None],
        on_activate: Callable[["FilePane", FileEntry], None],
        on_context_menu: Callable[["FilePane", List[FileEntry], Gdk.EventButton], None],
        on_drop: Callable[["FilePane", List[str], bool], None],
        on_sort_request: Callable[[str], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.get_style_context().add_class("nfile-pane")
        self.settings = settings
        self.thumbs = thumbs
        self._on_focus = on_focus
        self._on_state_change = on_state_change
        self._on_activate = on_activate
        self._on_context_menu = on_context_menu
        self._on_drop = on_drop

        self.history: List[str] = []
        self.history_idx: int = -1
        self.raw_entries: List[FileEntry] = []
        self.filtered: List[FileEntry] = []
        self.free_bytes: Optional[int] = None
        self.loading: bool = False
        self.search_query: str = ""
        self.view_mode: str = str(settings.get("view_mode", "grid"))

        # Compact mini-path header shown only when Dual-Pane split is active
        self.mini_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.mini_bar.get_style_context().add_class("nfile-pane-hdr")
        self._mini_lbl = Gtk.Label(label="", xalign=0)
        self._mini_lbl.set_ellipsize(3)
        self.mini_bar.pack_start(self._mini_lbl, True, True, 4)
        self.mini_bar.set_no_show_all(True)
        self.pack_start(self.mini_bar, False, False, 0)

        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.NONE)
        init_sz = int(settings.get("icon_size", 64))
        click_mode = str(settings.get("click_mode", "double"))
        show_thumbs = bool(settings.get("show_thumbnails", True))

        self.grid_view = GridView(
            thumbs, init_sz, click_mode, show_thumbs,
            lambda e: self._on_activate(self, e),
            lambda _s: self._handle_sel_change(),
            lambda s, ev: (self._on_focus(self), self._on_context_menu(self, s, ev)),
        )
        self.list_view = ListView(
            thumbs, init_sz, click_mode, show_thumbs,
            lambda e: self._on_activate(self, e),
            lambda _s: self._handle_sel_change(),
            lambda s, ev: (self._on_focus(self), self._on_context_menu(self, s, ev)),
            on_sort_request,
        )
        self.compact_view = CompactView(
            init_sz, click_mode,
            lambda e: self._on_activate(self, e),
            lambda _s: self._handle_sel_change(),
            lambda s, ev: (self._on_focus(self), self._on_context_menu(self, s, ev)),
        )

        self._stack.add_named(self.grid_view, "grid")
        self._stack.add_named(self.list_view, "list")
        self._stack.add_named(self.compact_view, "compact")

        for v in (self.grid_view, self.list_view, self.compact_view):
            v.drag_dest_set(Gtk.DestDefaults.ALL, _URI_TARGETS, Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
            v.connect("drag-data-received", self._handle_drop_received)
            v.connect("button-press-event", self._handle_focus_click)

        self._err_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._err_box.set_vexpand(True)
        self._err_box.set_hexpand(True)
        self._err_box.get_style_context().add_class("nfile-content")
        err_inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        err_inner.set_valign(Gtk.Align.CENTER)
        err_inner.set_halign(Gtk.Align.CENTER)
        self._err_title = Gtk.Label(label="Empty Folder")
        self._err_title.get_style_context().add_class("nfile-empty-title")
        self._err_sub = Gtk.Label(label="")
        self._err_sub.get_style_context().add_class("nfile-empty-sub")
        err_inner.pack_start(self._err_title, False, False, 0)
        err_inner.pack_start(self._err_sub, False, False, 0)
        self._err_box.pack_start(err_inner, True, False, 0)
        self._stack.add_named(self._err_box, "message")

        self.pack_start(self._stack, True, True, 0)

        self.model = FolderModel(self._on_batch, self._on_error, self._on_free_space)
        self.navigate(start_uri)

    @property
    def current_uri(self) -> str:
        return self.model.current_uri

    @property
    def is_trash(self) -> bool:
        return self.model.current_uri.startswith("trash:///")

    @property
    def local_path(self) -> Optional[str]:
        uri = self.model.current_uri
        if uri.startswith("file://"):
            return unquote(urlparse(uri).path)
        return None

    @property
    def short_title(self) -> str:
        if self.is_trash:
            return "Trash"
        p = self.local_path
        if p:
            home = os.path.expanduser("~")
            if p == home:
                return "Home"
            return os.path.basename(p.rstrip("/")) or "/"
        return human_uri_display(self.current_uri)

    def set_pane_active(self, active: bool) -> None:
        ctx = self.get_style_context()
        if active:
            ctx.add_class("nfile-pane-active")
        else:
            ctx.remove_class("nfile-pane-active")

    def set_split_header_visible(self, visible: bool) -> None:
        if visible:
            self._mini_lbl.set_text(human_uri_display(self.current_uri))
            self.mini_bar.set_no_show_all(False)
            self.mini_bar.show_all()
        else:
            self.mini_bar.hide()

    def active_view(self):
        if self.view_mode == "list":
            return self.list_view
        if self.view_mode == "compact":
            return self.compact_view
        return self.grid_view

    def get_selected(self) -> List[FileEntry]:
        return self.active_view().get_selected()

    def select_all(self) -> None:
        self.active_view().select_all()

    def navigate(self, uri_or_path: str, add_history: bool = True) -> None:
        gfile = Gio.File.new_for_commandline_arg(uri_or_path)
        uri = gfile.get_uri()
        if add_history:
            if self.history_idx < len(self.history) - 1:
                self.history = self.history[:self.history_idx + 1]
            if not self.history or self.history[-1] != uri:
                self.history.append(uri)
                self.history_idx = len(self.history) - 1
        self.loading = True
        self.free_bytes = None
        self._mini_lbl.set_text(human_uri_display(uri))
        self.model.load(uri)
        self._on_state_change(self)

    def reload(self) -> None:
        if self.model.current_uri:
            self.navigate(self.model.current_uri, add_history=False)

    def go_back(self) -> None:
        if self.history_idx > 0:
            self.history_idx -= 1
            self.navigate(self.history[self.history_idx], add_history=False)

    def go_forward(self) -> None:
        if self.history_idx < len(self.history) - 1:
            self.history_idx += 1
            self.navigate(self.history[self.history_idx], add_history=False)

    def go_up(self) -> None:
        if not self.model.current_uri:
            return
        parent = Gio.File.new_for_uri(self.model.current_uri).get_parent()
        if parent is not None:
            self.navigate(parent.get_uri())

    def set_search_query(self, query: str) -> None:
        self.search_query = query
        self.apply_filter_sort()

    def set_view_mode(self, mode: str) -> None:
        if mode not in ("grid", "list", "compact"):
            return
        self.view_mode = mode
        if self.filtered or self.loading:
            self._stack.set_visible_child_name(mode)
            self.active_view().set_entries(self.filtered)

    def set_icon_size(self, size: int) -> None:
        self.grid_view.set_icon_size(size)
        self.list_view.set_icon_size(size)
        self.compact_view.set_icon_size(size)

    def apply_filter_sort(self) -> None:
        self.filtered = filter_and_sort(
            self.raw_entries,
            show_hidden=bool(self.settings.get("show_hidden", False)),
            query=self.search_query,
            sort_by=str(self.settings.get("sort_by", "name")),
            sort_asc=bool(self.settings.get("sort_asc", True)),
            folders_first=bool(self.settings.get("folders_first", True)),
        )
        if not self.filtered and not self.loading:
            q = self.search_query.strip()
            if self.is_trash:
                self._err_title.set_text("Trash Is Empty")
                self._err_sub.set_text("")
            else:
                self._err_title.set_text("No Matching Files" if q else "This Folder Is Empty")
                self._err_sub.set_text(f'No items match "{q}".' if q else "")
            self._stack.set_visible_child_name("message")
        else:
            self._stack.set_visible_child_name(self.view_mode)
            self.active_view().set_entries(self.filtered)
        self._on_state_change(self)

    def _on_batch(self, entries: List[FileEntry], done: bool) -> None:
        self.raw_entries = entries
        self.loading = not done
        self.apply_filter_sort()

    def _on_error(self, message: str) -> None:
        self.loading = False
        self._err_title.set_text("Cannot Open Folder")
        self._err_sub.set_text(message)
        self._stack.set_visible_child_name("message")
        self._on_state_change(self)

    def _on_free_space(self, free_bytes: Optional[int]) -> None:
        self.free_bytes = free_bytes
        self._on_state_change(self)

    def _handle_sel_change(self) -> None:
        self._on_focus(self)
        self._on_state_change(self)

    def _handle_focus_click(self, *_args) -> bool:
        self._on_focus(self)
        return False

    def _handle_drop_received(self, _widget, context, _x, _y, sel_data, _info, time) -> None:
        from nfile.clipboard import parse_uri_list

        if self.is_trash:
            Gtk.drag_finish(context, False, False, time)
            return
        raw = sel_data.get_data()
        uris = parse_uri_list(raw.decode("utf-8", errors="replace")) if raw else []
        if not uris:
            Gtk.drag_finish(context, False, False, time)
            return
        is_move = context.get_selected_action() == Gdk.DragAction.MOVE
        self._on_drop(self, uris, is_move)
        Gtk.drag_finish(context, True, is_move, time)

    def cleanup(self) -> None:
        self.model.cancel()

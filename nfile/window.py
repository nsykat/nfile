"""Main nfile application window (Phase 0 + Phase 1 Browsing MVP)."""
from __future__ import annotations

import os
from typing import List, Optional
from urllib.parse import unquote, urlparse

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, Gtk

from nfile import __app_name__
from nfile.menus import build_context_menu, show_open_with_dialog
from nfile.model import FileEntry, FolderModel, filter_and_sort
from nfile.nos_integration import open_terminal_in
from nfile.pathbar import PathBar
from nfile.settings import Settings
from nfile.sidebar import Sidebar
from nfile.statusbar import StatusBar
from nfile.thumbnails import ThumbnailService
from nfile.utils import human_uri_display
from nfile.views.compact import CompactView
from nfile.views.grid import GridView
from nfile.views.listview import ListView


class NFileWindow(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application, settings: Settings, start_uri: Optional[str] = None) -> None:
        super().__init__(application=app, title=__app_name__)
        self.settings = settings
        self.thumbs = ThumbnailService(max_workers=2)
        self.history: List[str] = []
        self.history_idx: int = -1
        self._raw_entries: List[FileEntry] = []
        self._filtered: List[FileEntry] = []
        self._free_bytes: Optional[int] = None
        self._loading: bool = False
        self._search_visible: bool = False

        self.set_default_size(
            int(settings.get("window_width", 1060)),
            int(settings.get("window_height", 680)),
        )
        self.set_icon_name("org.nos.NFile")
        self.get_style_context().add_class("nfile-root")

        # Header Bar
        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.get_style_context().add_class("nfile-header")
        self.set_titlebar(header)

        # Nav buttons: Back / Forward / Up
        self._btn_back = self._make_tool_btn("go-previous-symbolic", "Back (Alt+Left)", self.go_back)
        self._btn_fwd = self._make_tool_btn("go-next-symbolic", "Forward (Alt+Right)", self.go_forward)
        self._btn_up = self._make_tool_btn("go-up-symbolic", "Parent Folder (Alt+Up / Backspace)", self.go_up)
        header.pack_start(self._btn_back)
        header.pack_start(self._btn_fwd)
        header.pack_start(self._btn_up)

        # Breadcrumb path bar in center
        self.pathbar = PathBar(self.navigate)
        header.set_custom_title(self.pathbar)

        # Right-side header controls
        self._btn_search = Gtk.ToggleButton()
        self._btn_search.get_style_context().add_class("nfile-tool")
        self._btn_search.set_tooltip_text("Filter current folder (Ctrl+F)")
        self._btn_search.add(Gtk.Image.new_from_icon_name("system-search-symbolic", Gtk.IconSize.MENU))
        self._btn_search.connect("toggled", self._on_search_toggled)
        header.pack_end(self._btn_search)

        self._btn_hidden = Gtk.ToggleButton()
        self._btn_hidden.get_style_context().add_class("nfile-tool")
        self._btn_hidden.set_tooltip_text("Show Hidden Files (Ctrl+H)")
        self._btn_hidden.add(Gtk.Image.new_from_icon_name("view-reveal-symbolic", Gtk.IconSize.MENU))
        self._btn_hidden.set_active(bool(settings.get("show_hidden", False)))
        self._btn_hidden.connect("toggled", self._on_hidden_toggled)
        header.pack_end(self._btn_hidden)

        btn_refresh = self._make_tool_btn("view-refresh-symbolic", "Reload (F5)", lambda: self.reload())
        header.pack_end(btn_refresh)

        # Main vertical layout
        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(vbox)

        # Collapsible search/filter bar
        self._search_revealer = Gtk.Revealer()
        search_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        search_box.set_border_width(6)
        self._search_entry = Gtk.SearchEntry()
        self._search_entry.get_style_context().add_class("nfile-search")
        self._search_entry.set_placeholder_text("Filter files in this folder…")
        self._search_entry.connect("search-changed", lambda *_: self._apply_filter_sort())
        self._search_entry.connect("stop-search", lambda *_: self._btn_search.set_active(False))
        search_box.pack_start(self._search_entry, True, True, 0)
        self._search_revealer.add(search_box)
        vbox.pack_start(self._search_revealer, False, False, 0)

        # Sidebar + Content Paned
        self._paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self._paned.set_position(int(settings.get("sidebar_width", 220)))
        self.sidebar = Sidebar(self.navigate)
        self._paned.pack1(self.sidebar, False, False)

        # View Stack (Grid / List / Compact / Empty / Error)
        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.NONE)
        init_sz = int(settings.get("icon_size", 64))
        click_mode = str(settings.get("click_mode", "double"))
        show_thumbs = bool(settings.get("show_thumbnails", True))

        self.grid_view = GridView(
            self.thumbs, init_sz, click_mode, show_thumbs,
            self._activate_entry, self._on_selection_change, self._show_context_menu,
        )
        self.list_view = ListView(
            self.thumbs, init_sz, click_mode, show_thumbs,
            self._activate_entry, self._on_selection_change, self._show_context_menu, self.set_sort,
        )
        self.compact_view = CompactView(
            init_sz, click_mode,
            self._activate_entry, self._on_selection_change, self._show_context_menu,
        )
        self._stack.add_named(self.grid_view, "grid")
        self._stack.add_named(self.list_view, "list")
        self._stack.add_named(self.compact_view, "compact")

        self._err_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._err_box.set_valign(Gtk.Align.CENTER)
        self._err_box.get_style_context().add_class("nfile-content")
        self._err_title = Gtk.Label(label="Empty Folder")
        self._err_title.get_style_context().add_class("nfile-empty-title")
        self._err_sub = Gtk.Label(label="")
        self._err_sub.get_style_context().add_class("nfile-empty-sub")
        self._err_box.pack_start(self._err_title, False, False, 0)
        self._err_box.pack_start(self._err_sub, False, False, 0)
        self._stack.add_named(self._err_box, "message")

        self._paned.pack2(self._stack, True, False)
        vbox.pack_start(self._paned, True, True, 0)

        # Bottom Status Bar (with bottom-right View Switcher + Zoom slider)
        self.view_mode = str(settings.get("view_mode", "grid"))
        self.statusbar = StatusBar(self.view_mode, init_sz, self.set_view_mode, self.set_icon_size)
        vbox.pack_start(self.statusbar, False, False, 0)

        # Async FolderModel
        self.model = FolderModel(self._on_model_batch, self._on_model_error, self._on_free_space)

        self.connect("key-press-event", self._on_key_press)
        self.connect("destroy", self._on_destroy)

        initial_target = start_uri or os.path.expanduser("~")
        self.navigate(initial_target)

    def _make_tool_btn(self, icon_name: str, tooltip: str, cb) -> Gtk.Button:
        btn = Gtk.Button()
        btn.get_style_context().add_class("nfile-tool")
        btn.set_tooltip_text(tooltip)
        btn.add(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU))
        btn.connect("clicked", lambda *_: cb())
        return btn

    def _current_local_path(self) -> Optional[str]:
        uri = self.model.current_uri
        if uri.startswith("file://"):
            return unquote(urlparse(uri).path)
        return None

    def _active_view(self):
        if self.view_mode == "list":
            return self.list_view
        if self.view_mode == "compact":
            return self.compact_view
        return self.grid_view

    def navigate(self, uri_or_path: str, add_history: bool = True) -> None:
        gfile = Gio.File.new_for_commandline_arg(uri_or_path)
        uri = gfile.get_uri()

        if add_history:
            if self.history_idx < len(self.history) - 1:
                self.history = self.history[:self.history_idx + 1]
            if not self.history or self.history[-1] != uri:
                self.history.append(uri)
                self.history_idx = len(self.history) - 1

        self._update_nav_buttons()
        self.pathbar.set_uri(uri)
        self.sidebar.select_uri(uri)
        self.set_title(f"{human_uri_display(uri)} — {__app_name__}")
        self._loading = True
        self._free_bytes = None
        self.statusbar.update_info(0, loading=True)
        self.model.load(uri)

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
        gfile = Gio.File.new_for_uri(self.model.current_uri)
        parent = gfile.get_parent()
        if parent is not None:
            self.navigate(parent.get_uri())

    def _update_nav_buttons(self) -> None:
        self._btn_back.set_sensitive(self.history_idx > 0)
        self._btn_fwd.set_sensitive(self.history_idx < len(self.history) - 1)
        gfile = Gio.File.new_for_uri(self.history[self.history_idx]) if self.history_idx >= 0 else None
        self._btn_up.set_sensitive(bool(gfile and gfile.get_parent() is not None))

    def _on_model_batch(self, entries: List[FileEntry], done: bool) -> None:
        self._raw_entries = entries
        self._loading = not done
        self._apply_filter_sort()

    def _on_model_error(self, message: str) -> None:
        self._loading = False
        self._err_title.set_text("Cannot Open Folder")
        self._err_sub.set_text(message)
        self._stack.set_visible_child_name("message")
        self.statusbar.update_info(0, free_bytes=self._free_bytes, loading=False)

    def _on_free_space(self, free_bytes: Optional[int]) -> None:
        self._free_bytes = free_bytes
        self._on_selection_change(self._active_view().get_selected())

    def _apply_filter_sort(self) -> None:
        self._filtered = filter_and_sort(
            self._raw_entries,
            show_hidden=bool(self.settings.get("show_hidden", False)),
            query=self._search_entry.get_text(),
            sort_by=str(self.settings.get("sort_by", "name")),
            sort_asc=bool(self.settings.get("sort_asc", True)),
            folders_first=bool(self.settings.get("folders_first", True)),
        )
        if not self._filtered and not self._loading:
            q = self._search_entry.get_text().strip()
            self._err_title.set_text("No Matching Files" if q else "This Folder Is Empty")
            self._err_sub.set_text(f"No items match \"{q}\"." if q else "")
            self._stack.set_visible_child_name("message")
        else:
            self._stack.set_visible_child_name(self.view_mode)
            self._active_view().set_entries(self._filtered)
        self.statusbar.update_info(len(self._filtered), free_bytes=self._free_bytes, loading=self._loading)

    def set_view_mode(self, mode: str) -> None:
        if mode not in ("grid", "list", "compact"):
            return
        self.view_mode = mode
        self.settings.set("view_mode", mode)
        self.statusbar.set_view_mode(mode)
        if self._filtered or self._loading:
            self._stack.set_visible_child_name(mode)
            self._active_view().set_entries(self._filtered)

    def set_icon_size(self, size: int) -> None:
        size = max(32, min(128, size))
        self.settings.set("icon_size", size)
        self.grid_view.set_icon_size(size)
        self.list_view.set_icon_size(size)
        self.compact_view.set_icon_size(size)
        self.statusbar.set_zoom(size)

    def set_sort(self, sort_by: str) -> None:
        if self.settings.get("sort_by") == sort_by:
            self.settings.set("sort_asc", not bool(self.settings.get("sort_asc", True)))
        else:
            self.settings.set("sort_by", sort_by)
            self.settings.set("sort_asc", True)
        self._apply_filter_sort()

    def _on_hidden_toggled(self, btn: Gtk.ToggleButton) -> None:
        self.settings.set("show_hidden", btn.get_active())
        self._apply_filter_sort()

    def _on_search_toggled(self, btn: Gtk.ToggleButton) -> None:
        active = btn.get_active()
        self._search_revealer.set_reveal_child(active)
        if active:
            self._search_entry.grab_focus()
        else:
            self._search_entry.set_text("")

    def _activate_entry(self, entry: FileEntry) -> None:
        if entry.is_dir:
            self.navigate(entry.uri)
            return
        try:
            Gio.AppInfo.launch_default_for_uri(entry.uri, None)
        except GLib.Error:
            show_open_with_dialog(self, entry)

    def _on_selection_change(self, selected: List[FileEntry]) -> None:
        total_bytes = sum(e.size for e in selected if not e.is_dir)
        self.statusbar.update_info(
            len(self._filtered),
            selected_count=len(selected),
            selected_bytes=total_bytes,
            free_bytes=self._free_bytes,
            loading=self._loading,
        )

    def _add_bookmark(self, entry: FileEntry) -> None:
        bfile = os.path.expanduser("~/.config/gtk-3.0/bookmarks")
        os.makedirs(os.path.dirname(bfile), exist_ok=True)
        existing = ""
        if os.path.isfile(bfile):
            with open(bfile, "r", encoding="utf-8") as fh:
                existing = fh.read()
        if entry.uri not in existing:
            with open(bfile, "a", encoding="utf-8") as fh:
                fh.write(f"{entry.uri} {entry.display_name}\n")
        self.sidebar.refresh()

    def _show_context_menu(self, selected: List[FileEntry], event: Gdk.EventButton) -> None:
        menu = build_context_menu(
            selected=selected,
            current_path=self._current_local_path(),
            show_hidden=bool(self.settings.get("show_hidden", False)),
            on_open=self._activate_entry,
            on_open_with=lambda e: show_open_with_dialog(self, e),
            on_toggle_hidden=lambda: self._btn_hidden.set_active(not self._btn_hidden.get_active()),
            on_select_all=lambda: self._active_view().select_all(),
            on_set_view=self.set_view_mode,
            on_set_sort=self.set_sort,
            on_add_bookmark=self._add_bookmark,
        )
        menu.popup_at_pointer(event)

    def _on_key_press(self, _win, event: Gdk.EventKey) -> bool:
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        alt = bool(event.state & Gdk.ModifierType.MOD1_MASK)
        key = event.keyval

        if ctrl and key == Gdk.KEY_l:
            self.pathbar.enter_edit_mode()
            return True
        if ctrl and key == Gdk.KEY_f:
            self._btn_search.set_active(True)
            return True
        if ctrl and key == Gdk.KEY_h:
            self._btn_hidden.set_active(not self._btn_hidden.get_active())
            return True
        if ctrl and key == Gdk.KEY_1:
            self.set_view_mode("grid")
            return True
        if ctrl and key == Gdk.KEY_2:
            self.set_view_mode("list")
            return True
        if ctrl and key == Gdk.KEY_3:
            self.set_view_mode("compact")
            return True
        if ctrl and key in (Gdk.KEY_plus, Gdk.KEY_equal):
            self.set_icon_size(int(self.settings.get("icon_size", 64)) + 8)
            return True
        if ctrl and key == Gdk.KEY_minus:
            self.set_icon_size(int(self.settings.get("icon_size", 64)) - 8)
            return True
        if ctrl and key == Gdk.KEY_0:
            self.set_icon_size(64)
            return True
        if alt and key == Gdk.KEY_Left:
            self.go_back()
            return True
        if alt and key == Gdk.KEY_Right:
            self.go_forward()
            return True
        if alt and key == Gdk.KEY_Up:
            self.go_up()
            return True
        if key == Gdk.KEY_F4:
            p = self._current_local_path()
            if p:
                open_terminal_in(p)
            return True
        if key == Gdk.KEY_F5:
            self.reload()
            return True
        if key == Gdk.KEY_BackSpace and not isinstance(self.get_focus(), Gtk.Entry):
            self.go_up()
            return True
        return False

    def _on_destroy(self, *_args) -> None:
        w, h = self.get_size()
        self.settings.set("window_width", w, autosave=False)
        self.settings.set("window_height", h, autosave=False)
        self.settings.set("sidebar_width", self._paned.get_position(), autosave=False)
        self.settings.save()
        self.model.cancel()
        self.thumbs.shutdown()

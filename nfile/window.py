"""Main nfile application window (Phase 0 + 1 + 2: Browsing & File Operations)."""
from __future__ import annotations

import os
from typing import List, Optional
from urllib.parse import unquote, urlparse

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, Gtk

from nfile import __app_name__
from nfile.clipboard import FileClipboard, parse_uri_list
from nfile.menus import build_context_menu, show_open_with_dialog
from nfile.model import FileEntry, FolderModel, filter_and_sort
from nfile.nos_integration import open_terminal_in
from nfile.ops.queue import OpsQueue
from nfile.ops.undo import UndoRecord, UndoStack
from nfile.pathbar import PathBar
from nfile.settings import Settings
from nfile.sidebar import Sidebar
from nfile.statusbar import StatusBar
from nfile.thumbnails import ThumbnailService
from nfile.utils import human_uri_display, unique_dest_name
from nfile.views.compact import CompactView
from nfile.views.grid import GridView
from nfile.views.listview import ListView

_URI_TARGETS = [Gtk.TargetEntry.new("text/uri-list", 0, 1)]


class NFileWindow(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application, settings: Settings, start_uri: Optional[str] = None) -> None:
        super().__init__(application=app, title=__app_name__)
        self.settings = settings
        self.thumbs = ThumbnailService(max_workers=2)
        self.clipboard = FileClipboard()
        self.undo = UndoStack(max_items=40)
        self.ops = OpsQueue(self, self._on_op_progress, self._on_op_done)

        self.history: List[str] = []
        self.history_idx: int = -1
        self._raw_entries: List[FileEntry] = []
        self._filtered: List[FileEntry] = []
        self._free_bytes: Optional[int] = None
        self._loading: bool = False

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

        self._btn_back = self._make_tool_btn("go-previous-symbolic", "Back (Alt+Left)", self.go_back)
        self._btn_fwd = self._make_tool_btn("go-next-symbolic", "Forward (Alt+Right)", self.go_forward)
        self._btn_up = self._make_tool_btn("go-up-symbolic", "Parent Folder (Alt+Up / Backspace)", self.go_up)
        header.pack_start(self._btn_back)
        header.pack_start(self._btn_fwd)
        header.pack_start(self._btn_up)

        self.pathbar = PathBar(self.navigate)
        header.set_custom_title(self.pathbar)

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

        btn_mkdir = self._make_tool_btn("folder-new-symbolic", "New Folder (Ctrl+Shift+N)", self.create_new_folder)
        header.pack_end(btn_mkdir)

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

        # View Stack (Grid / List / Compact / Message)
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

        # Enable drag-and-drop onto the main file area (from external apps or desktop)
        for v in (self.grid_view, self.list_view, self.compact_view):
            v.drag_dest_set(Gtk.DestDefaults.ALL, _URI_TARGETS, Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
            v.connect("drag-data-received", self._on_drop_received)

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

        # Collapsible Operations Progress Bar
        self._prog_revealer = Gtk.Revealer()
        prog_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        prog_box.get_style_context().add_class("nfile-progress-bar")
        self._prog_lbl = Gtk.Label(label="", xalign=0)
        self._prog_lbl.get_style_context().add_class("nfile-status-text")
        self._prog_bar = Gtk.ProgressBar()
        self._prog_bar.get_style_context().add_class("nfile-prog")
        self._prog_bar.set_size_request(180, -1)
        self._prog_bar.set_valign(Gtk.Align.CENTER)
        prog_cancel = self._make_tool_btn("process-stop-symbolic", "Cancel operation", self.ops.cancel)
        prog_box.pack_start(self._prog_lbl, True, True, 0)
        prog_box.pack_start(self._prog_bar, False, False, 0)
        prog_box.pack_end(prog_cancel, False, False, 0)
        self._prog_revealer.add(prog_box)
        vbox.pack_start(self._prog_revealer, False, False, 0)

        # Bottom Status Bar (bottom-right View Switcher + Zoom slider)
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

    def _is_trash(self) -> bool:
        return self.model.current_uri.startswith("trash:///")

    def _active_view(self):
        if self.view_mode == "list":
            return self.list_view
        if self.view_mode == "compact":
            return self.compact_view
        return self.grid_view

    def _show_error(self, title: str, message: str) -> None:
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
            message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.OK,
            text=title,
        )
        dlg.format_secondary_text(message)
        dlg.run()
        dlg.destroy()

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
            if self._is_trash():
                self._err_title.set_text("Trash Is Empty")
                self._err_sub.set_text("")
            else:
                self._err_title.set_text("No Matching Files" if q else "This Folder Is Empty")
                self._err_sub.set_text(f'No items match "{q}".' if q else "")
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

    # --- Phase 2: File Operations ---

    def _on_op_progress(self, active: bool, text: str, fraction: float) -> None:
        self._prog_revealer.set_reveal_child(active)
        if active:
            self._prog_lbl.set_text(text)
            self._prog_bar.set_fraction(max(0.0, min(1.0, fraction)))

    def _on_op_done(self, rec: Optional[UndoRecord], err_msg: Optional[str]) -> None:
        if rec is not None:
            self.undo.push(rec)
        if err_msg:
            self._show_error("Operation Completed With Errors", err_msg)
        self.reload()

    def _prompt_name(self, title: str, initial: str, select_stem: bool = False) -> Optional[str]:
        dlg = Gtk.Dialog(
            title=title,
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dlg.set_default_size(380, -1)
        dlg.set_border_width(12)
        box = dlg.get_content_area()
        box.set_spacing(8)
        entry = Gtk.Entry()
        entry.get_style_context().add_class("nfile-entry")
        entry.set_text(initial)
        entry.set_activates_default(True)
        box.pack_start(entry, False, False, 0)
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dlg.add_button("OK", Gtk.ResponseType.OK)
        dlg.set_default_response(Gtk.ResponseType.OK)
        dlg.show_all()
        if select_stem and "." in initial and not initial.startswith("."):
            stem_len = len(os.path.splitext(initial)[0])
            entry.select_region(0, stem_len)
        else:
            entry.select_region(0, -1)
        entry.grab_focus()
        resp = dlg.run()
        name = entry.get_text().strip()
        dlg.destroy()
        return name if resp == Gtk.ResponseType.OK and name else None

    def create_new_folder(self) -> None:
        if self._is_trash() or not self.model.current_uri:
            return
        existing = {e.name for e in self._raw_entries}
        default = unique_dest_name(existing, "New Folder")
        name = self._prompt_name("New Folder", default)
        if not name:
            return
        dst = Gio.File.new_for_uri(self.model.current_uri).get_child(name)
        try:
            dst.make_directory(None)
            self.undo.push(UndoRecord(kind="mkdir", label=f"New Folder '{name}'", pairs=[("", dst.get_uri())]))
            self.reload()
        except Exception as err:
            self._show_error("Cannot Create Folder", str(err))

    def create_new_file(self, template_path: Optional[str] = None) -> None:
        if self._is_trash() or not self.model.current_uri:
            return
        existing = {e.name for e in self._raw_entries}
        base = os.path.basename(template_path) if template_path else "Untitled.txt"
        default = unique_dest_name(existing, base)
        name = self._prompt_name("New Document", default, select_stem=True)
        if not name:
            return
        dst = Gio.File.new_for_uri(self.model.current_uri).get_child(name)
        try:
            if template_path and os.path.isfile(template_path):
                Gio.File.new_for_path(template_path).copy(dst, Gio.FileCopyFlags.NONE, None, None, None)
            else:
                stream = dst.create(Gio.FileCreateFlags.NONE, None)
                stream.close(None)
            self.undo.push(UndoRecord(kind="new_file", label=f"New File '{name}'", pairs=[("", dst.get_uri())]))
            self.reload()
        except Exception as err:
            self._show_error("Cannot Create File", str(err))

    def rename_entry(self, entry: FileEntry) -> None:
        if self._is_trash():
            return
        new_name = self._prompt_name("Rename", entry.display_name, select_stem=not entry.is_dir)
        if not new_name or new_name == entry.display_name:
            return
        gf = Gio.File.new_for_uri(entry.uri)
        try:
            new_gf = gf.set_display_name(new_name, None)
            self.undo.push(UndoRecord(kind="rename", label=f"Rename '{entry.display_name}'", pairs=[(entry.uri, new_gf.get_uri())]))
            self.reload()
        except Exception as err:
            self._show_error("Cannot Rename", str(err))

    def cut_selected(self, entries: Optional[List[FileEntry]] = None) -> None:
        items = entries if entries is not None else self._active_view().get_selected()
        if items:
            self.clipboard.set_files("cut", [e.uri for e in items])

    def copy_selected(self, entries: Optional[List[FileEntry]] = None) -> None:
        items = entries if entries is not None else self._active_view().get_selected()
        if items:
            self.clipboard.set_files("copy", [e.uri for e in items])

    def paste_into(self, dest_uri: Optional[str] = None) -> None:
        if self._is_trash():
            return
        target = dest_uri or self.model.current_uri
        action, uris = self.clipboard.get_files()
        if not uris or not target:
            return
        is_move = action == "cut"
        if is_move:
            self.clipboard.clear_cut_state()
        self.ops.copy_or_move(uris, target, move=is_move)

    def duplicate_selected(self, entries: List[FileEntry]) -> None:
        if entries and not self._is_trash():
            self.ops.copy_or_move([e.uri for e in entries], self.model.current_uri, duplicate=True)

    def trash_selected(self, entries: Optional[List[FileEntry]] = None) -> None:
        items = entries if entries is not None else self._active_view().get_selected()
        if not items:
            return
        if self._is_trash():
            self.delete_permanent_selected(items)
            return
        self.ops.trash([e.uri for e in items])

    def delete_permanent_selected(self, entries: Optional[List[FileEntry]] = None) -> None:
        items = entries if entries is not None else self._active_view().get_selected()
        if not items:
            return
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.NONE,
            text=f"Permanently delete {len(items)} item(s)?",
        )
        dlg.format_secondary_text("This cannot be undone. Items will bypass the Trash.")
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dlg.add_button("Delete Permanently", Gtk.ResponseType.OK)
        resp = dlg.run()
        dlg.destroy()
        if resp == Gtk.ResponseType.OK:
            self.ops.delete_permanent([e.uri for e in items])

    def restore_selected(self, entries: List[FileEntry]) -> None:
        if entries:
            self.ops.restore_from_trash([e.uri for e in entries])

    def empty_trash(self) -> None:
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.NONE,
            text="Empty the Trash?",
        )
        dlg.format_secondary_text("All items in the Trash will be permanently erased.")
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dlg.add_button("Empty Trash", Gtk.ResponseType.OK)
        resp = dlg.run()
        dlg.destroy()
        if resp == Gtk.ResponseType.OK:
            self.ops.empty_trash()

    def perform_undo(self) -> None:
        rec = self.undo.pop_undo()
        if rec is None:
            return
        if rec.kind == "rename" and rec.pairs:
            old_uri, new_uri = rec.pairs[0]
            try:
                old_name = Gio.File.new_for_uri(old_uri).get_basename()
                if old_name:
                    Gio.File.new_for_uri(new_uri).set_display_name(old_name, None)
                    self.reload()
            except Exception as err:
                self._show_error("Undo Failed", str(err))
        elif rec.kind == "move":
            for src_uri, dst_uri in rec.pairs:
                parent = Gio.File.new_for_uri(src_uri).get_parent()
                if parent is not None:
                    self.ops.copy_or_move([dst_uri], parent.get_uri(), move=True)
        elif rec.kind in ("copy", "mkdir", "new_file"):
            self.ops.trash([dst for _, dst in rec.pairs if dst])
        elif rec.kind == "trash":
            self._show_error("Undo Trash", "Open Trash in the sidebar and click Restore to recover trashed files.")

    def perform_redo(self) -> None:
        rec = self.undo.pop_redo()
        if rec is None:
            return
        if rec.kind == "rename" and rec.pairs:
            old_uri, new_uri = rec.pairs[0]
            try:
                new_name = Gio.File.new_for_uri(new_uri).get_basename()
                if new_name:
                    Gio.File.new_for_uri(old_uri).set_display_name(new_name, None)
                    self.reload()
            except Exception as err:
                self._show_error("Redo Failed", str(err))
        elif rec.kind == "move":
            for src_uri, dst_uri in rec.pairs:
                parent = Gio.File.new_for_uri(dst_uri).get_parent()
                if parent is not None:
                    self.ops.copy_or_move([src_uri], parent.get_uri(), move=True)

    def _on_drop_received(self, _widget, context, _x, _y, sel_data, _info, time) -> None:
        if self._is_trash():
            Gtk.drag_finish(context, False, False, time)
            return
        raw = sel_data.get_data()
        uris = parse_uri_list(raw.decode("utf-8", errors="replace")) if raw else []
        if not uris:
            Gtk.drag_finish(context, False, False, time)
            return
        action = context.get_selected_action()
        is_move = action == Gdk.DragAction.MOVE
        self.ops.copy_or_move(uris, self.model.current_uri, move=is_move)
        Gtk.drag_finish(context, True, is_move, time)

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
            is_trash=self._is_trash(),
            show_hidden=bool(self.settings.get("show_hidden", False)),
            can_paste=self.clipboard.has_files(),
            undo_label=self.undo.peek_undo_label(),
            on_open=self._activate_entry,
            on_open_with=lambda e: show_open_with_dialog(self, e),
            on_new_folder=self.create_new_folder,
            on_new_file=self.create_new_file,
            on_cut=self.cut_selected,
            on_copy=self.copy_selected,
            on_paste=self.paste_into,
            on_duplicate=self.duplicate_selected,
            on_rename=self.rename_entry,
            on_trash=self.trash_selected,
            on_delete_perm=self.delete_permanent_selected,
            on_restore=self.restore_selected,
            on_empty_trash=self.empty_trash,
            on_undo=self.perform_undo,
            on_toggle_hidden=lambda: self._btn_hidden.set_active(not self._btn_hidden.get_active()),
            on_select_all=lambda: self._active_view().select_all(),
            on_set_view=self.set_view_mode,
            on_set_sort=self.set_sort,
            on_add_bookmark=self._add_bookmark,
        )
        menu.popup_at_pointer(event)

    def _on_key_press(self, _win, event: Gdk.EventKey) -> bool:
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        alt = bool(event.state & Gdk.ModifierType.MOD1_MASK)
        key = event.keyval
        in_entry = isinstance(self.get_focus(), Gtk.Entry)

        if ctrl and key == Gdk.KEY_l:
            self.pathbar.enter_edit_mode()
            return True
        if ctrl and key == Gdk.KEY_f:
            self._btn_search.set_active(True)
            return True
        if ctrl and key == Gdk.KEY_h:
            self._btn_hidden.set_active(not self._btn_hidden.get_active())
            return True
        if ctrl and shift and key in (Gdk.KEY_N, Gdk.KEY_n):
            self.create_new_folder()
            return True
        if not in_entry and ctrl and key == Gdk.KEY_x:
            self.cut_selected()
            return True
        if not in_entry and ctrl and key == Gdk.KEY_c:
            self.copy_selected()
            return True
        if not in_entry and ctrl and key == Gdk.KEY_v:
            self.paste_into()
            return True
        if not in_entry and ctrl and shift and key in (Gdk.KEY_Z, Gdk.KEY_z):
            self.perform_redo()
            return True
        if not in_entry and ctrl and key == Gdk.KEY_z:
            self.perform_undo()
            return True
        if not in_entry and key == Gdk.KEY_F2:
            sel = self._active_view().get_selected()
            if len(sel) == 1:
                self.rename_entry(sel[0])
            return True
        if not in_entry and key == Gdk.KEY_Delete:
            if shift:
                self.delete_permanent_selected()
            else:
                self.trash_selected()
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
        if key == Gdk.KEY_BackSpace and not in_entry:
            self.go_up()
            return True
        return False

    def _on_destroy(self, *_args) -> None:
        w, h = self.get_size()
        self.settings.set("window_width", w, autosave=False)
        self.settings.set("window_height", h, autosave=False)
        self.settings.set("sidebar_width", self._paned.get_position(), autosave=False)
        self.settings.save()
        self.ops.cancel()
        self.model.cancel()
        self.thumbs.shutdown()

"""Main nfile application window (Phase 0–3: Browsing, Ops, Tabs, Dual-Pane & Preview)."""
from __future__ import annotations

import os
from typing import List, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, Gtk

from nfile import __app_name__
from nfile.batch_rename import BatchRenameDialog
from nfile.clipboard import FileClipboard
from nfile.menus import build_context_menu, show_open_with_dialog
from nfile.model import FileEntry
from nfile.network import ConnectServerDialog
from nfile.nos_integration import open_terminal_in
from nfile.ops.archive import extract_here_async, prompt_compress_dialog
from nfile.ops.queue import OpsQueue
from nfile.ops.undo import UndoRecord, UndoStack
from nfile.pane import FilePane
from nfile.pathbar import PathBar
from nfile.prefs_dialog import PreferencesDialog
from nfile.preview.pane import PreviewPane
from nfile.preview.quicklook import QuickLookWindow
from nfile.properties import PropertiesDialog
from nfile.search import DeepSearchDialog
from nfile.settings import Settings
from nfile.sidebar import Sidebar
from nfile.statusbar import StatusBar
from nfile.thumbnails import ThumbnailService
from nfile.utils import human_uri_display, unique_dest_name


class _TabSlot:
    """One tab containing either a single FilePane or a F3 Dual-Pane split."""

    def __init__(self, split_paned: Gtk.Paned, left: FilePane, right: Optional[FilePane] = None) -> None:
        self.container = split_paned
        self.left = left
        self.right = right
        self.active: FilePane = left
        self.tab_label: Optional[Gtk.Label] = None


class NFileWindow(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application, settings: Settings, start_uri: Optional[str] = None) -> None:
        super().__init__(application=app, title=__app_name__)
        self.settings = settings
        self.thumbs = ThumbnailService(max_workers=2)
        self.clipboard = FileClipboard()
        self.undo = UndoStack(max_items=40)
        self.ops = OpsQueue(self, self._on_op_progress, self._on_op_done)
        self._tabs: List[_TabSlot] = []
        self._dual_pane = bool(settings.get("dual_pane", False))
        self.view_mode = str(settings.get("view_mode", "grid"))

        w = max(920, int(settings.get("window_width", 1120)))
        h = max(600, int(settings.get("window_height", 700)))
        self.set_default_size(w, h)
        self.set_size_request(720, 460)
        self.resize(w, h)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_icon_name("org.nos.NFile")
        self.get_style_context().add_class("nfile-root")

        # Header Bar
        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.get_style_context().add_class("nfile-header")
        self.set_titlebar(header)

        self._btn_back = self._make_tool_btn("go-previous-symbolic", "Back (Alt+Left)", lambda: self.active_pane.go_back())
        self._btn_fwd = self._make_tool_btn("go-next-symbolic", "Forward (Alt+Right)", lambda: self.active_pane.go_forward())
        self._btn_up = self._make_tool_btn("go-up-symbolic", "Parent Folder (Alt+Up / Backspace)", lambda: self.active_pane.go_up())
        header.pack_start(self._btn_back)
        header.pack_start(self._btn_fwd)
        header.pack_start(self._btn_up)

        self.pathbar = PathBar(lambda uri: self.active_pane.navigate(uri))
        header.set_custom_title(self.pathbar)

        # Right-side header toggles: Preview (F9), Split (F3), Search (Ctrl+F), Hidden (Ctrl+H), New Tab, New Folder
        self._btn_preview = Gtk.ToggleButton()
        self._btn_preview.get_style_context().add_class("nfile-tool")
        self._btn_preview.set_tooltip_text("Toggle Preview Pane (F9)")
        self._btn_preview.add(Gtk.Image.new_from_icon_name("dialog-information-symbolic", Gtk.IconSize.MENU))
        self._btn_preview.set_active(bool(settings.get("show_preview", False)))
        self._btn_preview.connect("toggled", self._on_preview_toggled)
        header.pack_end(self._btn_preview)

        self._btn_split = Gtk.ToggleButton()
        self._btn_split.get_style_context().add_class("nfile-tool")
        self._btn_split.set_tooltip_text("Toggle Dual-Pane Split View (F3)")
        self._btn_split.add(Gtk.Image.new_from_icon_name("view-dual-symbolic", Gtk.IconSize.MENU))
        self._btn_split.set_active(self._dual_pane)
        self._btn_split.connect("toggled", self._on_split_toggled)
        header.pack_end(self._btn_split)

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

        btn_new_tab = self._make_tool_btn("tab-new-symbolic", "New Tab (Ctrl+T)", lambda: self.add_tab(self.active_pane.current_uri))
        header.pack_end(btn_new_tab)

        btn_prefs = self._make_tool_btn("emblem-system-symbolic", "Preferences (Ctrl+,)", self.open_preferences)
        header.pack_end(btn_prefs)

        # Main vertical layout
        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(vbox)

        # Collapsible search/filter bar
        self._search_revealer = Gtk.Revealer()
        search_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        search_box.set_border_width(6)
        self._search_entry = Gtk.SearchEntry()
        self._search_entry.get_style_context().add_class("nfile-search")
        self._search_entry.set_placeholder_text("Filter files in active pane…")
        self._search_entry.connect("search-changed", lambda *_: self.active_pane.set_search_query(self._search_entry.get_text()))
        self._search_entry.connect("stop-search", lambda *_: self._btn_search.set_active(False))
        search_box.pack_start(self._search_entry, True, True, 0)
        self._search_revealer.add(search_box)
        vbox.pack_start(self._search_revealer, False, False, 0)

        # Main horizontal layout: Sidebar | Tabs(Left/Right Panes) | PreviewPane
        self._main_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self._main_paned.set_position(int(settings.get("sidebar_width", 220)))
        self.sidebar = Sidebar(lambda uri: self.active_pane.navigate(uri), on_connect_server=self.open_connect_server)
        self._main_paned.pack1(self.sidebar, False, False)

        self._right_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self.notebook = Gtk.Notebook()
        self.notebook.get_style_context().add_class("nfile-tabs")
        self.notebook.set_scrollable(True)
        self.notebook.set_show_border(False)
        self.notebook.connect("switch-page", self._on_tab_switched)
        self._right_paned.pack1(self.notebook, True, False)

        self.preview_pane = PreviewPane()
        self.preview_pane.set_no_show_all(True)
        self._right_paned.pack2(self.preview_pane, False, False)
        self._main_paned.pack2(self._right_paned, True, False)
        vbox.pack_start(self._main_paned, True, True, 0)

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
        init_sz = int(settings.get("icon_size", 64))
        self.statusbar = StatusBar(self.view_mode, init_sz, self.set_view_mode, self.set_icon_size)
        vbox.pack_start(self.statusbar, False, False, 0)

        self.connect("key-press-event", self._on_key_press)
        self.connect("destroy", self._on_destroy)

        initial_target = start_uri or os.path.expanduser("~")
        self.add_tab(initial_target)
        if bool(settings.get("show_preview", False)):
            self.preview_pane.show_all()

    @property
    def active_slot(self) -> _TabSlot:
        idx = self.notebook.get_current_page()
        if 0 <= idx < len(self._tabs):
            return self._tabs[idx]
        return self._tabs[0]

    @property
    def active_pane(self) -> FilePane:
        return self.active_slot.active

    def _opposite_pane(self) -> Optional[FilePane]:
        slot = self.active_slot
        if slot.right is None:
            return None
        return slot.right if slot.active is slot.left else slot.left

    def _make_tool_btn(self, icon_name: str, tooltip: str, cb) -> Gtk.Button:
        btn = Gtk.Button()
        btn.get_style_context().add_class("nfile-tool")
        btn.set_tooltip_text(tooltip)
        btn.add(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU))
        btn.connect("clicked", lambda *_: cb())
        return btn

    def _make_pane(self, uri: str) -> FilePane:
        return FilePane(
            settings=self.settings,
            thumbs=self.thumbs,
            start_uri=uri,
            on_focus=self._on_pane_focused,
            on_state_change=self._on_pane_state_change,
            on_activate=self._activate_entry,
            on_context_menu=self._show_context_menu,
            on_drop=self._on_pane_drop,
            on_sort_request=self.set_sort,
        )

    def add_tab(self, start_uri: Optional[str] = None) -> None:
        uri = start_uri or os.path.expanduser("~")
        split = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        left = self._make_pane(uri)
        split.pack1(left, True, False)
        right: Optional[FilePane] = None
        if self._dual_pane:
            right = self._make_pane(uri)
            split.pack2(right, True, False)
            left.set_split_header_visible(True)
            right.set_split_header_visible(True)
            left.set_pane_active(True)
            right.set_pane_active(False)

        slot = _TabSlot(split, left, right)

        tab_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl = Gtk.Label(label=left.short_title, xalign=0)
        lbl.set_width_chars(8)
        lbl.set_max_width_chars(22)
        lbl.set_ellipsize(3)
        slot.tab_label = lbl
        close_btn = Gtk.Button()
        close_btn.get_style_context().add_class("nfile-tab-close")
        close_btn.set_tooltip_text("Close Tab (Ctrl+W)")
        close_btn.add(Gtk.Image.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU))
        close_btn.connect("clicked", lambda _b, s=slot: self.close_tab(s))
        tab_box.pack_start(lbl, True, True, 2)
        tab_box.pack_end(close_btn, False, False, 0)
        tab_box.show_all()

        split.show_all()
        self._tabs.append(slot)
        page_num = self.notebook.append_page(split, tab_box)
        self.notebook.set_tab_reorderable(split, True)
        self.notebook.set_show_tabs(len(self._tabs) > 1)
        self.notebook.set_current_page(page_num)
        self._sync_chrome(slot.active)

    def close_tab(self, slot: Optional[_TabSlot] = None) -> None:
        if len(self._tabs) <= 1:
            return
        target = slot or self.active_slot
        idx = self._tabs.index(target)
        target.left.cleanup()
        if target.right is not None:
            target.right.cleanup()
        self._tabs.pop(idx)
        self.notebook.remove_page(idx)
        self.notebook.set_show_tabs(len(self._tabs) > 1)
        self._sync_chrome(self.active_pane)

    def _on_tab_switched(self, _nb, _page, page_num: int) -> None:
        if 0 <= page_num < len(self._tabs):
            slot = self._tabs[page_num]
            self._sync_chrome(slot.active)

    def _on_pane_focused(self, pane: FilePane) -> None:
        for slot in self._tabs:
            if pane is slot.left or pane is slot.right:
                slot.active = pane
                if slot.right is not None:
                    slot.left.set_pane_active(pane is slot.left)
                    slot.right.set_pane_active(pane is slot.right)
                self._sync_chrome(pane)
                return

    def _on_pane_state_change(self, pane: FilePane) -> None:
        for slot in self._tabs:
            if pane is slot.left or pane is slot.right:
                if slot.tab_label is not None and pane is slot.active:
                    slot.tab_label.set_text(pane.short_title)
                if slot is self.active_slot and pane is slot.active:
                    self._sync_chrome(pane)
                return

    def _sync_chrome(self, pane: FilePane) -> None:
        uri = pane.current_uri
        if not uri:
            return
        self.pathbar.set_uri(uri)
        self.sidebar.select_uri(uri)
        self.set_title(f"{human_uri_display(uri)} — {__app_name__}")
        self._btn_back.set_sensitive(pane.history_idx > 0)
        self._btn_fwd.set_sensitive(pane.history_idx < len(pane.history) - 1)
        parent = Gio.File.new_for_uri(uri).get_parent()
        self._btn_up.set_sensitive(parent is not None)
        sel = pane.get_selected()
        total_bytes = sum(e.size for e in sel if not e.is_dir)
        self.statusbar.update_info(
            len(pane.filtered),
            selected_count=len(sel),
            selected_bytes=total_bytes,
            free_bytes=pane.free_bytes,
            loading=pane.loading,
        )
        if self._btn_preview.get_active():
            self.preview_pane.show_entry(sel[0] if len(sel) == 1 else None)

    def _on_split_toggled(self, btn: Gtk.ToggleButton) -> None:
        self._dual_pane = btn.get_active()
        self.settings.set("dual_pane", self._dual_pane)
        for slot in self._tabs:
            if self._dual_pane and slot.right is None:
                slot.right = self._make_pane(slot.left.current_uri)
                slot.container.pack2(slot.right, True, False)
                slot.left.set_split_header_visible(True)
                slot.right.set_split_header_visible(True)
                slot.left.set_pane_active(slot.active is slot.left)
                slot.right.set_pane_active(slot.active is slot.right)
                slot.container.show_all()
            elif not self._dual_pane and slot.right is not None:
                slot.right.cleanup()
                slot.container.remove(slot.right)
                slot.right = None
                slot.active = slot.left
                slot.left.set_split_header_visible(False)
                slot.left.set_pane_active(False)
        self._sync_chrome(self.active_pane)

    def _on_preview_toggled(self, btn: Gtk.ToggleButton) -> None:
        show = btn.get_active()
        self.settings.set("show_preview", show)
        if show:
            self.preview_pane.set_no_show_all(False)
            self.preview_pane.show_all()
            sel = self.active_pane.get_selected()
            self.preview_pane.show_entry(sel[0] if len(sel) == 1 else None)
        else:
            self.preview_pane.hide()

    def open_quick_look(self, entry: Optional[FileEntry] = None) -> None:
        target = entry
        if target is None:
            sel = self.active_pane.get_selected()
            if not sel:
                return
            target = sel[0]
        ql = QuickLookWindow(self, target)
        ql.show_all()

    def copy_or_move_to_other_pane(self, move: bool) -> None:
        other = self._opposite_pane()
        if other is None or other.is_trash:
            return
        sel = self.active_pane.get_selected()
        if not sel:
            return
        self.ops.copy_or_move([e.uri for e in sel], other.current_uri, move=move)

    def reload_all(self) -> None:
        for slot in self._tabs:
            slot.left.reload()
            if slot.right is not None:
                slot.right.reload()

    def set_view_mode(self, mode: str) -> None:
        if mode not in ("grid", "list", "compact"):
            return
        self.view_mode = mode
        self.settings.set("view_mode", mode)
        self.statusbar.set_view_mode(mode)
        for slot in self._tabs:
            slot.left.set_view_mode(mode)
            if slot.right is not None:
                slot.right.set_view_mode(mode)

    def set_icon_size(self, size: int) -> None:
        size = max(32, min(128, size))
        self.settings.set("icon_size", size)
        self.statusbar.set_zoom(size)
        for slot in self._tabs:
            slot.left.set_icon_size(size)
            if slot.right is not None:
                slot.right.set_icon_size(size)

    def set_sort(self, sort_by: str) -> None:
        if self.settings.get("sort_by") == sort_by:
            self.settings.set("sort_asc", not bool(self.settings.get("sort_asc", True)))
        else:
            self.settings.set("sort_by", sort_by)
            self.settings.set("sort_asc", True)
        for slot in self._tabs:
            slot.left.apply_filter_sort()
            if slot.right is not None:
                slot.right.apply_filter_sort()

    def _on_hidden_toggled(self, btn: Gtk.ToggleButton) -> None:
        self.settings.set("show_hidden", btn.get_active())
        for slot in self._tabs:
            slot.left.apply_filter_sort()
            if slot.right is not None:
                slot.right.apply_filter_sort()

    def _on_search_toggled(self, btn: Gtk.ToggleButton) -> None:
        active = btn.get_active()
        self._search_revealer.set_reveal_child(active)
        if active:
            self._search_entry.grab_focus()
        else:
            self._search_entry.set_text("")
            self.active_pane.set_search_query("")

    def _activate_entry(self, pane: FilePane, entry: FileEntry) -> None:
        if entry.is_dir:
            pane.navigate(entry.uri)
            return
        try:
            Gio.AppInfo.launch_default_for_uri(entry.uri, None)
        except GLib.Error:
            show_open_with_dialog(self, entry)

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

    # --- File Operations ---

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
        self.reload_all()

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
            entry.select_region(0, len(os.path.splitext(initial)[0]))
        else:
            entry.select_region(0, -1)
        entry.grab_focus()
        resp = dlg.run()
        name = entry.get_text().strip()
        dlg.destroy()
        return name if resp == Gtk.ResponseType.OK and name else None

    def create_new_folder(self) -> None:
        pane = self.active_pane
        if pane.is_trash or not pane.current_uri:
            return
        existing = {e.name for e in pane.raw_entries}
        name = self._prompt_name("New Folder", unique_dest_name(existing, "New Folder"))
        if not name:
            return
        dst = Gio.File.new_for_uri(pane.current_uri).get_child(name)
        try:
            dst.make_directory(None)
            self.undo.push(UndoRecord(kind="mkdir", label=f"New Folder '{name}'", pairs=[("", dst.get_uri())]))
            pane.reload()
        except Exception as err:
            self._show_error("Cannot Create Folder", str(err))

    def create_new_file(self, template_path: Optional[str] = None) -> None:
        pane = self.active_pane
        if pane.is_trash or not pane.current_uri:
            return
        existing = {e.name for e in pane.raw_entries}
        base = os.path.basename(template_path) if template_path else "Untitled.txt"
        name = self._prompt_name("New Document", unique_dest_name(existing, base), select_stem=True)
        if not name:
            return
        dst = Gio.File.new_for_uri(pane.current_uri).get_child(name)
        try:
            if template_path and os.path.isfile(template_path):
                Gio.File.new_for_path(template_path).copy(dst, Gio.FileCopyFlags.NONE, None, None, None)
            else:
                stream = dst.create(Gio.FileCreateFlags.NONE, None)
                stream.close(None)
            self.undo.push(UndoRecord(kind="new_file", label=f"New File '{name}'", pairs=[("", dst.get_uri())]))
            pane.reload()
        except Exception as err:
            self._show_error("Cannot Create File", str(err))

    def rename_entry(self, entry: FileEntry) -> None:
        if self.active_pane.is_trash:
            return
        new_name = self._prompt_name("Rename", entry.display_name, select_stem=not entry.is_dir)
        if not new_name or new_name == entry.display_name:
            return
        try:
            new_gf = Gio.File.new_for_uri(entry.uri).set_display_name(new_name, None)
            self.undo.push(UndoRecord(kind="rename", label=f"Rename '{entry.display_name}'", pairs=[(entry.uri, new_gf.get_uri())]))
            self.reload_all()
        except Exception as err:
            self._show_error("Cannot Rename", str(err))

    def cut_selected(self, entries: Optional[List[FileEntry]] = None) -> None:
        items = entries if entries is not None else self.active_pane.get_selected()
        if items:
            self.clipboard.set_files("cut", [e.uri for e in items])

    def copy_selected(self, entries: Optional[List[FileEntry]] = None) -> None:
        items = entries if entries is not None else self.active_pane.get_selected()
        if items:
            self.clipboard.set_files("copy", [e.uri for e in items])

    def paste_into(self, dest_uri: Optional[str] = None) -> None:
        if self.active_pane.is_trash:
            return
        target = dest_uri or self.active_pane.current_uri
        action, uris = self.clipboard.get_files()
        if not uris or not target:
            return
        is_move = action == "cut"
        if is_move:
            self.clipboard.clear_cut_state()
        self.ops.copy_or_move(uris, target, move=is_move)

    def duplicate_selected(self, entries: List[FileEntry]) -> None:
        if entries and not self.active_pane.is_trash:
            self.ops.copy_or_move([e.uri for e in entries], self.active_pane.current_uri, duplicate=True)

    def trash_selected(self, entries: Optional[List[FileEntry]] = None) -> None:
        items = entries if entries is not None else self.active_pane.get_selected()
        if not items:
            return
        if self.active_pane.is_trash:
            self.delete_permanent_selected(items)
            return
        self.ops.trash([e.uri for e in items])

    def delete_permanent_selected(self, entries: Optional[List[FileEntry]] = None) -> None:
        items = entries if entries is not None else self.active_pane.get_selected()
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
                    self.reload_all()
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
                    self.reload_all()
            except Exception as err:
                self._show_error("Redo Failed", str(err))
        elif rec.kind == "move":
            for src_uri, dst_uri in rec.pairs:
                parent = Gio.File.new_for_uri(dst_uri).get_parent()
                if parent is not None:
                    self.ops.copy_or_move([src_uri], parent.get_uri(), move=True)

    def _on_pane_drop(self, pane: FilePane, uris: List[str], is_move: bool) -> None:
        self.ops.copy_or_move(uris, pane.current_uri, move=is_move)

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

    def _open_in_other_pane(self, entry: FileEntry) -> None:
        if not self._dual_pane:
            self._btn_split.set_active(True)
        other = self._opposite_pane()
        if other is not None:
            other.navigate(entry.uri)

    def _open_properties(self, entry: FileEntry) -> None:
        dlg = PropertiesDialog(self, entry)
        dlg.run()
        dlg.destroy()
        self.reload_all()

    def _open_batch_rename(self, entries: List[FileEntry]) -> None:
        BatchRenameDialog(self, entries, self.reload_all)

    def _compress_entries(self, entries: List[FileEntry]) -> None:
        paths = [e.path for e in entries if e.path]
        dest = self.active_pane.local_path
        if not paths or not dest:
            return
        def _done(err):
            if err:
                self._show_error("Compression Failed", err)
            self.reload_all()
        prompt_compress_dialog(self, paths, dest, _done)

    def _extract_entry(self, entry: FileEntry) -> None:
        if not entry.path:
            return
        def _done(err):
            if err:
                self._show_error("Extraction Failed", err)
            self.reload_all()
        extract_here_async(entry.path, _done)

    def _open_deep_search(self) -> None:
        root = self.active_pane.local_path
        if root and os.path.isdir(root):
            DeepSearchDialog(self, root, lambda p: self.active_pane.navigate(p))

    def open_connect_server(self) -> None:
        ConnectServerDialog(
            self,
            on_connected=lambda uri: self.active_pane.navigate(uri),
            on_bookmark_added=self.sidebar.refresh,
        )

    def open_preferences(self) -> None:
        def _apply() -> None:
            mode = str(self.settings.get("click_mode", "double"))
            thumbs = bool(self.settings.get("show_thumbnails", True))
            vmode = str(self.settings.get("view_mode", "grid"))
            for slot in self._tabs:
                for p in (slot.left, slot.right):
                    if p is None:
                        continue
                    p.grid_view.set_click_mode(mode)
                    p.list_view.set_click_mode(mode)
                    p.compact_view.set_click_mode(mode)
                    p.grid_view.set_show_thumbnails(thumbs)
                    p.list_view.set_show_thumbnails(thumbs)
                    p.set_view_mode(vmode)
                    p.apply_filter_sort()
            self.statusbar.set_view_mode(vmode)

        dlg = PreferencesDialog(self, self.settings, _apply)
        dlg.run()
        dlg.destroy()

    def _show_context_menu(self, pane: FilePane, selected: List[FileEntry], event: Gdk.EventButton) -> None:
        menu = build_context_menu(
            selected=selected,
            current_path=pane.local_path,
            is_trash=pane.is_trash,
            show_hidden=bool(self.settings.get("show_hidden", False)),
            can_paste=self.clipboard.has_files(),
            undo_label=self.undo.peek_undo_label(),
            on_open=lambda e: self._activate_entry(pane, e),
            on_open_with=lambda e: show_open_with_dialog(self, e),
            on_open_new_tab=lambda e: self.add_tab(e.uri),
            on_open_other_pane=self._open_in_other_pane,
            on_quick_look=self.open_quick_look,
            on_new_folder=self.create_new_folder,
            on_new_file=self.create_new_file,
            on_cut=self.cut_selected,
            on_copy=self.copy_selected,
            on_paste=self.paste_into,
            on_duplicate=self.duplicate_selected,
            on_rename=self.rename_entry,
            on_batch_rename=self._open_batch_rename,
            on_compress=self._compress_entries,
            on_extract=self._extract_entry,
            on_properties=self._open_properties,
            on_deep_search=self._open_deep_search,
            on_trash=self.trash_selected,
            on_delete_perm=self.delete_permanent_selected,
            on_restore=self.restore_selected,
            on_empty_trash=self.empty_trash,
            on_undo=self.perform_undo,
            on_toggle_hidden=lambda: self._btn_hidden.set_active(not self._btn_hidden.get_active()),
            on_select_all=pane.select_all,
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

        if ctrl and key == Gdk.KEY_comma:
            self.open_preferences()
            return True
        if ctrl and key == Gdk.KEY_k:
            self.open_connect_server()
            return True
        if ctrl and key == Gdk.KEY_t:
            self.add_tab(self.active_pane.current_uri)
            return True
        if ctrl and key == Gdk.KEY_w:
            self.close_tab()
            return True
        if ctrl and key == Gdk.KEY_Tab:
            other = self._opposite_pane()
            if other is not None:
                self._on_pane_focused(other)
            else:
                self.notebook.next_page()
            return True
        if ctrl and key == Gdk.KEY_l:
            self.pathbar.enter_edit_mode()
            return True
        if ctrl and shift and key in (Gdk.KEY_F, Gdk.KEY_f):
            self._open_deep_search()
            return True
        if ctrl and key == Gdk.KEY_f:
            self._btn_search.set_active(True)
            return True
        if alt and key == Gdk.KEY_Return:
            sel = self.active_pane.get_selected()
            if len(sel) == 1:
                self._open_properties(sel[0])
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
            sel = self.active_pane.get_selected()
            if len(sel) == 1:
                self.rename_entry(sel[0])
            return True
        if key == Gdk.KEY_F3:
            self._btn_split.set_active(not self._btn_split.get_active())
            return True
        if key == Gdk.KEY_F4:
            p = self.active_pane.local_path
            if p:
                open_terminal_in(p)
            return True
        if key == Gdk.KEY_F5:
            if self._dual_pane and self.active_pane.get_selected():
                self.copy_or_move_to_other_pane(move=False)
            else:
                self.reload_all()
            return True
        if key == Gdk.KEY_F6 and self._dual_pane:
            self.copy_or_move_to_other_pane(move=True)
            return True
        if key == Gdk.KEY_F9:
            self._btn_preview.set_active(not self._btn_preview.get_active())
            return True
        if not in_entry and key == Gdk.KEY_space:
            self.open_quick_look()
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
            self.active_pane.go_back()
            return True
        if alt and key == Gdk.KEY_Right:
            self.active_pane.go_forward()
            return True
        if alt and key == Gdk.KEY_Up:
            self.active_pane.go_up()
            return True
        if key == Gdk.KEY_BackSpace and not in_entry:
            self.active_pane.go_up()
            return True
        return False

    def _on_destroy(self, *_args) -> None:
        w, h = self.get_size()
        if w >= 720 and h >= 460:
            self.settings.set("window_width", w, autosave=False)
            self.settings.set("window_height", h, autosave=False)
        sb_pos = self._main_paned.get_position()
        if 150 <= sb_pos <= 420:
            self.settings.set("sidebar_width", sb_pos, autosave=False)
        self.settings.save()
        self.ops.cancel()
        for slot in self._tabs:
            slot.left.cleanup()
            if slot.right is not None:
                slot.right.cleanup()
        self.thumbs.shutdown()

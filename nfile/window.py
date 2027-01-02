"""Main nfile application window (Phase 0–3: Browsing, Ops, Tabs, Dual-Pane & Preview)."""
from __future__ import annotations

import os
from typing import List, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk

from nfile import __app_name__
from nfile.batch_rename import BatchRenameDialog
from nfile.clipboard import FileClipboard
from nfile.menus import build_context_menu, show_open_with_dialog
from nfile.model import FileEntry
from nfile.network import ConnectServerDialog
from nfile.nos_integration import open_terminal_in
from nfile.ops.archive import extract_here_async, prompt_compress_dialog
from nfile.ops.progress_dialog import CopyProgressDialog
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
from nfile.i18n import tr
from nfile.sidebar import Sidebar
from nfile.storage import StorageDialog, ThisPCView, root_low_disk_info
from nfile.statusbar import StatusBar
from nfile.tags import TAG_HEX, TagStore
from nfile.thumbnails import ThumbnailService
from nfile.utils import human_uri_display, unique_dest_name


class _TabSlot:
    """One tab containing 1, 2 (horizontal/vertical), or 4 (quad grid) FilePanes."""

    def __init__(self, container: Gtk.Box, panes: List[FilePane]) -> None:
        self.container = container
        self.panes: List[FilePane] = panes
        self.active: FilePane = panes[0]
        self.tab_label: Optional[Gtk.Label] = None
        self.tab_icon: Optional[Gtk.Image] = None

    @property
    def left(self) -> FilePane:
        return self.panes[0]

    @property
    def right(self) -> Optional[FilePane]:
        return self.panes[1] if len(self.panes) > 1 else None


class NFileWindow(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application, settings: Settings, start_uri: Optional[str] = None) -> None:
        super().__init__(application=app, title=__app_name__)
        self.settings = settings
        self.thumbs = ThumbnailService(max_workers=2)
        self.clipboard = FileClipboard()
        self.undo = UndoStack(max_items=40)
        self.tags = TagStore()
        self._copy_dlg: Optional[CopyProgressDialog] = None
        self.ops = OpsQueue(self, self._on_op_progress, self._on_op_done, on_detail=self._on_op_detail)
        self._tabs: List[_TabSlot] = []
        saved_layout = str(settings.get("pane_layout", ""))
        if saved_layout in ("single", "dual_h", "dual_v", "quad"):
            self._pane_layout = saved_layout
        else:
            self._pane_layout = "dual_h" if bool(settings.get("dual_pane", False)) else "single"
        self._dual_pane = self._pane_layout != "single"
        self.view_mode = str(settings.get("view_mode", "grid"))

        w = max(920, int(settings.get("window_width", 1120)))
        h = max(600, int(settings.get("window_height", 700)))
        self._is_maximized = bool(settings.get("window_maximized", False))
        self._mapped_once = False
        self._geometry_saved = False
        self._pending_maximize = self._is_maximized
        self.set_default_size(w, h)
        self.set_size_request(720, 460)
        self.resize(w, h)
        self.set_position(Gtk.WindowPosition.CENTER)
        if self._is_maximized:
            self.maximize()
        self.connect("map-event", self._on_map_event)
        self.connect("window-state-event", self._on_window_state)
        self.connect("delete-event", self._on_delete_event)
        self.set_wmclass("org.nos.NFile", "org.nos.NFile")
        self.set_skip_taskbar_hint(False)
        self.set_skip_pager_hint(False)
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
        self._btn_refresh = self._make_tool_btn("view-refresh-symbolic", "Refresh (F5)", self.reload_all)
        header.pack_start(self._btn_back)
        header.pack_start(self._btn_fwd)
        header.pack_start(self._btn_up)
        header.pack_start(self._btn_refresh)

        self.pathbar = PathBar(lambda uri: self.active_pane.navigate(uri))
        header.set_custom_title(self.pathbar)

        # Right-side inline Search box (Ctrl+F focuses it)
        self._search_entry = Gtk.SearchEntry()
        self._search_entry.set_valign(Gtk.Align.CENTER)
        self._search_entry.get_style_context().add_class("nfile-search")
        self._search_entry.set_placeholder_text("Search folder…")
        self._search_entry.set_size_request(190, -1)
        self._search_entry.set_tooltip_text("Filter current folder (Ctrl+F)")
        self._search_entry.connect("search-changed", self._on_search_changed)
        self._search_entry.connect("stop-search", self._on_search_stop)
        header.pack_end(self._search_entry)

        # Hidden toggle state kept for shortcuts/menus
        self._show_hidden = bool(settings.get("show_hidden", False))

        # Main vertical layout
        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(vbox)

        # Slim Command / Action Bar (features inspired by modern Explorer, NOS dark-glass style)
        cmdbar = self._build_command_bar()
        vbox.pack_start(cmdbar, False, False, 0)

        # Low-disk safety warning banner (auto-shown when / is >= 90% full or < 1 GB free)
        self._low_disk_rev = Gtk.Revealer()
        ld_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        ld_box.set_margin_start(10)
        ld_box.set_margin_end(10)
        ld_box.set_margin_top(4)
        ld_box.set_margin_bottom(4)
        self._low_disk_lbl = Gtk.Label(label="", xalign=0)
        ld_box.pack_start(self._low_disk_lbl, True, True, 0)
        ld_btn = Gtk.Button(label="Clean Up…")
        ld_btn.connect("clicked", lambda *_: self.open_storage(initial_tab=2))
        ld_box.pack_end(ld_btn, False, False, 0)
        self._low_disk_rev.add(ld_box)
        vbox.pack_start(self._low_disk_rev, False, False, 0)
        self._refresh_low_disk_banner()

        # Main horizontal layout: Sidebar | Tabs(Left/Right Panes) | PreviewPane
        self._main_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self._main_paned.set_position(int(settings.get("sidebar_width", 220)))
        self.sidebar = Sidebar(
            lambda uri: (self._content_stack.set_visible_child_name("files"), self.active_pane.navigate(uri)),
            on_connect_server=self.open_connect_server,
            on_open_new_tab=lambda u: (self._content_stack.set_visible_child_name("files"), self.add_tab(u)),
            on_open_new_window=self.open_new_window,
            on_open_other_pane=self._open_uri_in_other_pane,
            on_empty_trash=self.empty_trash,
            on_open_terminal=open_terminal_in,
            tag_store=self.tags,
            on_open_tag=self._open_tag_dialog,
            on_open_storage=self.show_this_pc,
        )
        self._main_paned.pack1(self.sidebar, False, False)

        self._right_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self._content_stack = Gtk.Stack()
        self._content_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._content_stack.set_transition_duration(120)

        self.notebook = Gtk.Notebook()
        self.notebook.get_style_context().add_class("nfile-tabs")
        self.notebook.set_scrollable(True)
        self.notebook.set_show_border(False)
        self.notebook.connect("switch-page", self._on_tab_switched)

        btn_tab_add = Gtk.Button()
        btn_tab_add.get_style_context().add_class("nfile-tab-add")
        btn_tab_add.set_tooltip_text("New Tab (Ctrl+T)")
        btn_tab_add.add(Gtk.Image.new_from_icon_name("list-add-symbolic", Gtk.IconSize.MENU))
        btn_tab_add.connect("clicked", lambda *_: self.add_tab(self.active_pane.current_uri))
        btn_tab_add.show_all()
        self.notebook.set_action_widget(btn_tab_add, Gtk.PackType.END)

        self._this_pc = ThisPCView(
            on_open_folder=self._open_from_this_pc,
            on_open_storage_tab=lambda tab_idx, mp: self.open_storage(initial_tab=tab_idx, scan_path=mp),
        )
        self._content_stack.add_named(self.notebook, "files")
        self._content_stack.add_named(self._this_pc, "this_pc")
        self._right_paned.pack1(self._content_stack, True, False)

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
        if not start_uri:
            self.show_this_pc()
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
        if len(slot.panes) < 2:
            return None
        try:
            idx = slot.panes.index(slot.active)
        except ValueError:
            idx = 0
        return slot.panes[(idx + 1) % len(slot.panes)]

    def _refresh_low_disk_banner(self) -> None:
        info = root_low_disk_info()
        if info is not None:
            free_b, pct = info
            from nfile.utils import format_size as fmt_size
            self._low_disk_lbl.set_markup(
                f'<span foreground="#fca5a5" weight="bold">Low Disk Space:</span> '
                f'<span foreground="#f1f5f9">Only {fmt_size(free_b)} free on / ({pct:.0f}% used). Clean up to avoid login issues.</span>'
            )
            self._low_disk_rev.set_reveal_child(True)
        else:
            self._low_disk_rev.set_reveal_child(False)

    def _open_from_this_pc(self, path: str) -> None:
        self._content_stack.set_visible_child_name("files")
        self.active_pane.navigate(path)

    def show_this_pc(self) -> None:
        self._this_pc.refresh()
        self._content_stack.set_visible_child_name("this_pc")
        self.set_title("My PC — nfile")

    def open_storage(self, initial_tab: int = 0, scan_path: Optional[str] = None) -> None:
        StorageDialog(
            self,
            on_open_folder=self._open_from_this_pc,
            initial_tab=initial_tab,
            initial_scan_path=scan_path,
            on_cleaned=lambda: (self._refresh_low_disk_banner(), self._this_pc.refresh()),
        )

    def open_new_window(self, uri: Optional[str] = None) -> None:
        app = self.get_application()
        if app is not None and hasattr(app, "_open_window"):
            app._open_window(uri or self.active_pane.current_uri)

    def _make_tool_btn(self, icon_name: str, tooltip: str, cb) -> Gtk.Button:
        btn = Gtk.Button()
        btn.set_valign(Gtk.Align.CENTER)
        btn.get_style_context().add_class("nfile-tool")
        btn.set_tooltip_text(tooltip)
        btn.add(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU))
        btn.connect("clicked", lambda *_: cb())
        return btn

    def _make_cmd_btn(self, icon_name: str, tooltip: str, cb) -> Gtk.Button:
        btn = Gtk.Button()
        btn.get_style_context().add_class("nfile-cmd-btn")
        btn.set_tooltip_text(tooltip)
        btn.add(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU))
        btn.connect("clicked", lambda *_: cb())
        return btn

    def _make_cmd_menu_btn(self, icon_name: str, label: str, tooltip: str, builder) -> Gtk.Button:
        btn = Gtk.Button()
        btn.get_style_context().add_class("nfile-cmd-btn")
        btn.set_tooltip_text(tooltip)
        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        inner.pack_start(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU), False, False, 0)
        if label:
            inner.pack_start(Gtk.Label(label=label), False, False, 0)
            inner.pack_start(Gtk.Image.new_from_icon_name("pan-down-symbolic", Gtk.IconSize.MENU), False, False, 0)
        btn.add(inner)

        def _popup(b: Gtk.Button) -> None:
            menu = builder()
            menu.attach_to_widget(b, None)
            menu.show_all()
            menu.popup_at_widget(b, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, None)

        btn.connect("clicked", _popup)
        return btn

    def _cmd_sep(self) -> Gtk.Separator:
        sep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        sep.get_style_context().add_class("nfile-cmd-sep")
        return sep

    def _build_command_bar(self) -> Gtk.Box:
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        bar.get_style_context().add_class("nfile-cmdbar")

        # + New dropdown
        self._btn_new = self._make_cmd_menu_btn(
            "list-add-symbolic", "New", "Create new folder, file, or tab", self._build_new_menu
        )
        bar.pack_start(self._btn_new, False, False, 0)
        bar.pack_start(self._cmd_sep(), False, False, 4)

        # Selection-aware quick actions
        self._btn_cut = self._make_cmd_btn("edit-cut-symbolic", "Cut (Ctrl+X)", self.cut_selected)
        self._btn_copy = self._make_cmd_btn("edit-copy-symbolic", "Copy (Ctrl+C)", self.copy_selected)
        self._btn_paste = self._make_cmd_btn("edit-paste-symbolic", "Paste (Ctrl+V)", self.paste_into)
        self._btn_rename = self._make_cmd_btn("document-edit-symbolic", "Rename (F2)", self._rename_first_selected)
        self._btn_trash = self._make_cmd_btn("user-trash-symbolic", "Move to Trash (Delete)", self.trash_selected)
        for b in (self._btn_cut, self._btn_copy, self._btn_paste, self._btn_rename, self._btn_trash):
            bar.pack_start(b, False, False, 0)

        bar.pack_start(self._cmd_sep(), False, False, 4)

        # Sort & View dropdowns + Overflow menu
        btn_sort = self._make_cmd_menu_btn(
            "view-sort-ascending-symbolic", "Sort", "Sort items", self._build_sort_menu
        )
        btn_view = self._make_cmd_menu_btn(
            "view-grid-symbolic", "View", "View layout & options", self._build_view_menu
        )
        btn_more = self._make_cmd_menu_btn(
            "view-more-horizontal-symbolic", "", "More actions", self._build_more_menu
        )
        bar.pack_start(btn_sort, False, False, 0)
        bar.pack_start(btn_view, False, False, 0)
        bar.pack_start(btn_more, False, False, 0)

        # Far right: Preview / Details toggle (F9)
        self._btn_preview = Gtk.ToggleButton()
        self._btn_preview.get_style_context().add_class("nfile-cmd-btn")
        self._btn_preview.set_tooltip_text("Toggle Preview / Details Pane (F9)")
        pv_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        pv_box.pack_start(Gtk.Image.new_from_icon_name("dialog-information-symbolic", Gtk.IconSize.MENU), False, False, 0)
        pv_box.pack_start(Gtk.Label(label="Preview"), False, False, 0)
        self._btn_preview.add(pv_box)
        self._btn_preview.set_active(bool(self.settings.get("show_preview", False)))
        self._btn_preview.connect("toggled", self._on_preview_toggled)
        bar.pack_end(self._btn_preview, False, False, 0)

        return bar

    def _rename_first_selected(self) -> None:
        sel = self.active_pane.get_selected()
        if len(sel) == 1:
            self.rename_entry(sel[0])

    def _build_new_menu(self) -> Gtk.Menu:
        menu = Gtk.Menu()
        is_trash = self.active_pane.is_trash

        def _add(label: str, cb, enabled: bool = True) -> None:
            mi = Gtk.MenuItem(label=label)
            mi.set_sensitive(enabled)
            mi.connect("activate", lambda *_: cb())
            menu.append(mi)

        _add("Folder\t(Ctrl+Shift+N)", self.create_new_folder, not is_trash)
        _add("Text Document", self.create_new_file, not is_trash)
        tdir = os.path.expanduser("~/Templates")
        if os.path.isdir(tdir):
            tfiles = sorted(f for f in os.listdir(tdir) if not f.startswith(".") and os.path.isfile(os.path.join(tdir, f)))
            if tfiles:
                menu.append(Gtk.SeparatorMenuItem())
                for tf in tfiles[:10]:
                    full = os.path.join(tdir, tf)
                    _add(os.path.splitext(tf)[0], lambda p=full: self.create_new_file(p), not is_trash)
        menu.append(Gtk.SeparatorMenuItem())
        _add("New Tab\t(Ctrl+T)", lambda: self.add_tab(self.active_pane.current_uri), True)
        _add("New Window\t(Ctrl+N)", lambda: self.open_new_window(), True)
        return menu

    def _build_sort_menu(self) -> Gtk.Menu:
        menu = Gtk.Menu()
        cur = str(self.settings.get("sort_by", "name"))
        asc = bool(self.settings.get("sort_asc", True))
        for key, label in (("name", "Name"), ("size", "Size"), ("type", "Item type"), ("mtime", "Date modified")):
            mi = Gtk.CheckMenuItem(label=label)
            mi.set_active(cur == key)
            mi.connect("activate", lambda _w, k=key: self.set_sort(k))
            menu.append(mi)
        menu.append(Gtk.SeparatorMenuItem())
        mi_asc = Gtk.CheckMenuItem(label="Ascending")
        mi_asc.set_active(asc)
        mi_asc.connect("activate", lambda *_: self._set_sort_order(True))
        menu.append(mi_asc)
        mi_desc = Gtk.CheckMenuItem(label="Descending")
        mi_desc.set_active(not asc)
        mi_desc.connect("activate", lambda *_: self._set_sort_order(False))
        menu.append(mi_desc)
        return menu

    def _set_sort_order(self, asc: bool) -> None:
        self.settings.set("sort_asc", asc)
        for slot in self._tabs:
            for p in slot.panes:
                p.apply_filter_sort()

    def _build_view_menu(self) -> Gtk.Menu:
        menu = Gtk.Menu()
        for key, label in (("grid", "Grid icons\t(Ctrl+1)"), ("list", "Details list\t(Ctrl+2)"), ("compact", "Compact\t(Ctrl+3)")):
            mi = Gtk.CheckMenuItem(label=label)
            mi.set_active(self.view_mode == key)
            mi.connect("activate", lambda _w, k=key: self.set_view_mode(k))
            menu.append(mi)
        menu.append(Gtk.SeparatorMenuItem())
        for lkey, llabel in (
            ("single", "1 Pane (Single)"),
            ("dual_h", "2 Panes Side-by-Side\t(F3)"),
            ("dual_v", "2 Panes Top / Bottom"),
            ("quad", "4 Panes Quad Grid\t(Ctrl+Shift+4)"),
        ):
            mi_l = Gtk.CheckMenuItem(label=llabel)
            mi_l.set_active(self._pane_layout == lkey)
            mi_l.connect("activate", lambda _w, k=lkey: self.set_pane_layout(k))
            menu.append(mi_l)
        menu.append(Gtk.SeparatorMenuItem())
        mi_hid = Gtk.CheckMenuItem(label="Show hidden files\t(Ctrl+H)")
        mi_hid.set_active(self._show_hidden)
        mi_hid.connect("activate", lambda *_: self._toggle_hidden())
        menu.append(mi_hid)
        return menu

    def _build_more_menu(self) -> Gtk.Menu:
        menu = Gtk.Menu()
        sel = self.active_pane.get_selected()

        def _add(label: str, cb, enabled: bool = True) -> None:
            mi = Gtk.MenuItem(label=label)
            mi.set_sensitive(enabled)
            mi.connect("activate", lambda *_: cb())
            menu.append(mi)

        for lkey, llabel in (
            ("single", "Layout: 1 Pane"),
            ("dual_h", "Layout: 2 Side-by-Side\t(F3)"),
            ("dual_v", "Layout: 2 Top / Bottom"),
            ("quad", "Layout: 4 Quad Grid\t(Ctrl+Shift+4)"),
        ):
            mi_l = Gtk.CheckMenuItem(label=llabel)
            mi_l.set_active(self._pane_layout == lkey)
            mi_l.connect("activate", lambda _w, k=lkey: self.set_pane_layout(k))
            menu.append(mi_l)

        menu.append(Gtk.SeparatorMenuItem())
        _add("New Window\t(Ctrl+N)", lambda: self.open_new_window(), True)
        _add("Deep search…\t(Ctrl+Shift+F)", self._open_deep_search, bool(self.active_pane.local_path))
        _add("Open in Terminal\t(F4)", lambda: open_terminal_in(self.active_pane.local_path) if self.active_pane.local_path else None, bool(self.active_pane.local_path))
        menu.append(Gtk.SeparatorMenuItem())
        _add("Batch rename…", lambda: self._open_batch_rename(sel), len(sel) > 0 and not self.active_pane.is_trash)
        _add("Properties…\t(Alt+Enter)", lambda: self._open_properties(sel[0]), len(sel) == 1)
        menu.append(Gtk.SeparatorMenuItem())
        _add("Connect to server…\t(Ctrl+K)", self.open_connect_server, True)
        _add("Preferences…\t(Ctrl+,)", self.open_preferences, True)
        return menu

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

    def _layout_needed_count(self, layout: str) -> int:
        if layout == "quad":
            return 4
        if layout in ("dual_h", "dual_v"):
            return 2
        return 1

    def _detach_pane_parents(self, panes: List[FilePane]) -> None:
        for p in panes:
            parent = p.get_parent()
            if parent is not None:
                parent.remove(p)

    def _pack_slot_layout(self, slot: _TabSlot, layout: str) -> None:
        base_uri = slot.panes[0].current_uri if slot.panes else os.path.expanduser("~")
        needed = self._layout_needed_count(layout)

        # Detach existing panes safely before rebuilding paned tree
        self._detach_pane_parents(slot.panes)
        for ch in slot.container.get_children():
            slot.container.remove(ch)

        while len(slot.panes) < needed:
            slot.panes.append(self._make_pane(base_uri))
        while len(slot.panes) > needed:
            extra = slot.panes.pop()
            extra.cleanup()

        if slot.active not in slot.panes:
            slot.active = slot.panes[0]

        multi = needed > 1
        for p in slot.panes:
            p.set_split_header_visible(multi)
            p.set_pane_active(multi and p is slot.active)

        if layout == "single":
            slot.container.pack_start(slot.panes[0], True, True, 0)
        elif layout == "dual_h":
            sp = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
            sp.pack1(slot.panes[0], True, False)
            sp.pack2(slot.panes[1], True, False)
            slot.container.pack_start(sp, True, True, 0)
        elif layout == "dual_v":
            sp = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
            sp.pack1(slot.panes[0], True, False)
            sp.pack2(slot.panes[1], True, False)
            slot.container.pack_start(sp, True, True, 0)
        elif layout == "quad":
            top = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
            top.pack1(slot.panes[0], True, False)
            top.pack2(slot.panes[1], True, False)
            bot = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
            bot.pack1(slot.panes[2], True, False)
            bot.pack2(slot.panes[3], True, False)
            outer = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
            outer.pack1(top, True, False)
            outer.pack2(bot, True, False)
            slot.container.pack_start(outer, True, True, 0)

        slot.container.show_all()

    def add_tab(self, start_uri: Optional[str] = None) -> None:
        uri = start_uri or os.path.expanduser("~")
        container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        first = self._make_pane(uri)
        slot = _TabSlot(container, [first])
        self._pack_slot_layout(slot, self._pane_layout)

        tab_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        tab_icon = Gtk.Image.new_from_icon_name(self._tab_icon_name(first), Gtk.IconSize.MENU)
        lbl = Gtk.Label(label=first.short_title, xalign=0)
        lbl.set_width_chars(8)
        lbl.set_max_width_chars(22)
        lbl.set_ellipsize(3)
        slot.tab_icon = tab_icon
        slot.tab_label = lbl
        close_btn = Gtk.Button()
        close_btn.get_style_context().add_class("nfile-tab-close")
        close_btn.set_tooltip_text("Close Tab (Ctrl+W)")
        close_btn.add(Gtk.Image.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU))
        close_btn.connect("clicked", lambda _b, s=slot: self.close_tab(s))
        tab_box.pack_start(tab_icon, False, False, 0)
        tab_box.pack_start(lbl, True, True, 2)
        tab_box.pack_end(close_btn, False, False, 0)
        tab_box.show_all()

        tab_ev = Gtk.EventBox()
        tab_ev.set_visible_window(False)
        tab_ev.add(tab_box)
        tab_ev.connect("button-press-event", self._on_tab_label_press, slot)
        tab_ev.show_all()

        container.show_all()
        self._tabs.append(slot)
        page_num = self.notebook.append_page(container, tab_ev)
        self.notebook.set_tab_reorderable(container, True)
        self.notebook.set_show_tabs(len(self._tabs) > 1)
        self.notebook.set_current_page(page_num)
        self._sync_chrome(slot.active)

    def _on_tab_label_press(self, widget: Gtk.Widget, event: Gdk.EventButton, slot: _TabSlot) -> bool:
        if event.button != 3:
            return False
        menu = Gtk.Menu()

        def _add(label: str, cb, enabled: bool = True) -> None:
            mi = Gtk.MenuItem(label=label)
            mi.set_sensitive(enabled)
            mi.connect("activate", lambda *_: cb())
            menu.append(mi)

        _add(tr("Duplicate Tab"), lambda: self.add_tab(slot.active.current_uri))
        _add(tr("Detach to New Window"), lambda: self._detach_tab(slot), len(self._tabs) > 1)
        menu.append(Gtk.SeparatorMenuItem())
        _add(tr("Close Tab"), lambda: self.close_tab(slot), len(self._tabs) > 1)
        _add(tr("Close Other Tabs"), lambda: self._close_other_tabs(slot), len(self._tabs) > 1)
        menu.attach_to_widget(widget, None)
        menu.show_all()
        menu.popup_at_pointer(event)
        return True

    def _detach_tab(self, slot: _TabSlot) -> None:
        if len(self._tabs) <= 1:
            return
        uri = slot.active.current_uri
        self.open_new_window(uri)
        self.close_tab(slot)

    def _close_other_tabs(self, keep: _TabSlot) -> None:
        for s in list(self._tabs):
            if s is not keep:
                self.close_tab(s)

    def _set_entries_tag(self, entries: List[FileEntry], color: Optional[str]) -> None:
        for e in entries:
            self.tags.set(e.uri, color)
        self.sidebar.refresh()

    def _open_tag_dialog(self, color_key: str, color_name: str) -> None:
        uris = self.tags.uris_for(color_key)
        dlg = Gtk.Dialog(
            title=f"{tr('Tags')} — {tr(color_name)}",
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dlg.set_default_size(480, 340)
        dlg.set_border_width(12)
        dlg.get_style_context().add_class("nfile-root")
        content = dlg.get_content_area()
        content.set_spacing(8)

        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_vexpand(True)
        lb = Gtk.ListBox()
        lb.get_style_context().add_class("nfile-sidebar")
        hex_c = TAG_HEX.get(color_key, "#38bdf8")
        rows_uri: dict[Gtk.ListBoxRow, str] = {}
        for u in uris:
            row = Gtk.ListBoxRow()
            lbl = Gtk.Label(xalign=0)
            disp = human_uri_display(u)
            lbl.set_markup(f'<span foreground="{hex_c}">●</span>  {disp}')
            lbl.set_ellipsize(3)
            row.add(lbl)
            rows_uri[row] = u
            lb.add(row)
        if not uris:
            row = Gtk.ListBoxRow()
            row.set_selectable(False)
            row.add(Gtk.Label(label="No items tagged yet.", xalign=0))
            lb.add(row)
        sc.add(lb)
        content.pack_start(sc, True, True, 0)

        def _on_act(_lb, r) -> None:
            u = rows_uri.get(r)
            if not u:
                return
            gf = Gio.File.new_for_uri(u)
            p = gf.get_parent()
            if p is not None and not os.path.isdir(gf.get_path() or ""):
                self.active_pane.navigate(p.get_uri())
            else:
                self.active_pane.navigate(u)
            dlg.response(Gtk.ResponseType.CLOSE)

        lb.connect("row-activated", _on_act)
        close_btn = dlg.add_button(tr("Close"), Gtk.ResponseType.CLOSE)
        close_btn.get_style_context().add_class("nfile-tool")
        dlg.show_all()
        dlg.run()
        dlg.destroy()

    def close_tab(self, slot: Optional[_TabSlot] = None) -> None:
        if len(self._tabs) <= 1:
            return
        target = slot or self.active_slot
        idx = self._tabs.index(target)
        for p in target.panes:
            p.cleanup()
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
            if pane in slot.panes:
                slot.active = pane
                multi = len(slot.panes) > 1
                for p in slot.panes:
                    p.set_pane_active(multi and p is pane)
                self._sync_chrome(pane)
                return

    @staticmethod
    def _tab_icon_name(pane: FilePane) -> str:
        if pane.is_trash:
            return "user-trash-symbolic"
        p = pane.local_path
        if p and os.path.normpath(p) == os.path.normpath(os.path.expanduser("~")):
            return "user-home-symbolic"
        return "folder-symbolic"

    def _on_pane_state_change(self, pane: FilePane) -> None:
        for slot in self._tabs:
            if pane in slot.panes:
                if slot.tab_label is not None and pane is slot.active:
                    slot.tab_label.set_text(pane.short_title)
                if slot.tab_icon is not None and pane is slot.active:
                    slot.tab_icon.set_from_icon_name(self._tab_icon_name(pane), Gtk.IconSize.MENU)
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
        self._search_entry.set_placeholder_text(f"Search {pane.short_title}…")
        sel = pane.get_selected()
        has_sel = len(sel) > 0
        is_trash = pane.is_trash
        self._btn_new.set_sensitive(not is_trash)
        self._btn_cut.set_sensitive(has_sel and not is_trash)
        self._btn_copy.set_sensitive(has_sel)
        self._btn_paste.set_sensitive(self.clipboard.has_files() and not is_trash)
        self._btn_rename.set_sensitive(len(sel) == 1 and not is_trash)
        self._btn_trash.set_sensitive(has_sel)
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

    def set_pane_layout(self, layout: str) -> None:
        if layout not in ("single", "dual_h", "dual_v", "quad"):
            return
        self._pane_layout = layout
        self._dual_pane = layout != "single"
        self.settings.set("pane_layout", layout, autosave=False)
        self.settings.set("dual_pane", self._dual_pane, autosave=True)
        for slot in self._tabs:
            self._pack_slot_layout(slot, layout)
        self._sync_chrome(self.active_pane)

    def _toggle_split(self) -> None:
        self.set_pane_layout("single" if self._pane_layout != "single" else "dual_h")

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
            for p in slot.panes:
                p.reload()

    def set_view_mode(self, mode: str) -> None:
        if mode not in ("grid", "list", "compact"):
            return
        self.view_mode = mode
        self.settings.set("view_mode", mode)
        self.statusbar.set_view_mode(mode)
        for slot in self._tabs:
            for p in slot.panes:
                p.set_view_mode(mode)

    def set_icon_size(self, size: int) -> None:
        size = max(32, min(128, size))
        self.settings.set("icon_size", size)
        self.statusbar.set_zoom(size)
        for slot in self._tabs:
            for p in slot.panes:
                p.set_icon_size(size)

    def set_sort(self, sort_by: str) -> None:
        if self.settings.get("sort_by") == sort_by:
            self.settings.set("sort_asc", not bool(self.settings.get("sort_asc", True)))
        else:
            self.settings.set("sort_by", sort_by)
            self.settings.set("sort_asc", True)
        for slot in self._tabs:
            for p in slot.panes:
                p.apply_filter_sort()

    def _toggle_hidden(self) -> None:
        self._show_hidden = not self._show_hidden
        self.settings.set("show_hidden", self._show_hidden)
        for slot in self._tabs:
            for p in slot.panes:
                p.apply_filter_sort()

    def _on_search_changed(self, entry: Gtk.SearchEntry) -> None:
        self.active_pane.set_search_query(entry.get_text())

    def _on_search_stop(self, entry: Gtk.SearchEntry) -> None:
        entry.set_text("")
        self.active_pane.set_search_query("")
        self.active_pane.active_view().grab_focus()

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

    def _on_op_detail(
        self,
        active: bool,
        action: str,
        route: str,
        current_file: str,
        fraction: float,
        bytes_done: int,
        bytes_total: int,
        speed_bps: float,
        items_done: int,
        items_total: int,
    ) -> None:
        if not active:
            if self._copy_dlg is not None:
                self._copy_dlg.hide()
            return
        if self._copy_dlg is None:
            self._copy_dlg = CopyProgressDialog(self, self.ops.cancel)
        if items_done == 0 and bytes_done == 0 and fraction == 0.0:
            self._copy_dlg.reset_for_new_op()
        self._copy_dlg.update_state(
            action, route, current_file, fraction, bytes_done, bytes_total, speed_bps, items_done, items_total
        )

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

    def _open_uri_in_other_pane(self, uri: str) -> None:
        if not self._dual_pane:
            self._toggle_split()
        other = self._opposite_pane()
        if other is not None:
            other.navigate(uri)

    def _open_in_other_pane(self, entry: FileEntry) -> None:
        self._open_uri_in_other_pane(entry.uri)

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
                for p in slot.panes:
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
            on_toggle_hidden=self._toggle_hidden,
            on_select_all=pane.select_all,
            on_set_view=self.set_view_mode,
            on_set_sort=self.set_sort,
            on_add_bookmark=self._add_bookmark,
            on_set_tag=self._set_entries_tag,
            current_tag=self.tags.get(selected[0].uri) if len(selected) == 1 else None,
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
        if ctrl and key == Gdk.KEY_n:
            self.open_new_window()
            return True
        if ctrl and shift and key in (Gdk.KEY_dollar, Gdk.KEY_4):
            self.set_pane_layout("quad" if self._pane_layout != "quad" else "single")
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
            self._search_entry.grab_focus()
            return True
        if alt and key == Gdk.KEY_Return:
            sel = self.active_pane.get_selected()
            if len(sel) == 1:
                self._open_properties(sel[0])
            return True
        if ctrl and key == Gdk.KEY_h:
            self._toggle_hidden()
            return True
        if ctrl and shift and key in (Gdk.KEY_N, Gdk.KEY_n):
            self.create_new_folder()
            return True
        if not in_entry and ctrl and key == Gdk.KEY_x:
            self.cut_selected()
            return True
        if not in_entry and ctrl and shift and key in (Gdk.KEY_C, Gdk.KEY_c):
            sel = self.active_pane.get_selected()
            if sel:
                text = "\n".join(e.path or e.uri for e in sel)
                Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1)
            return True
        if not in_entry and ctrl and key == Gdk.KEY_d:
            sel = self.active_pane.get_selected()
            if sel:
                self.duplicate_selected(sel)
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
            self._toggle_split()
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

    def _on_map_event(self, *_args) -> bool:
        if not self._mapped_once:
            self._mapped_once = True
            if self._pending_maximize:
                self._pending_maximize = False
                GLib.idle_add(self.maximize)
        return False

    def _on_window_state(self, _win, event: Gdk.EventWindowState) -> bool:
        is_max = bool(event.new_window_state & Gdk.WindowState.MAXIMIZED)
        if self._pending_maximize and not is_max:
            return False
        if self._mapped_once and is_max != self._is_maximized:
            self._is_maximized = is_max
            self.settings.set("window_maximized", is_max, autosave=True)
        else:
            self._is_maximized = is_max
        return False

    def _save_window_geometry(self) -> None:
        gdk_win = self.get_window()
        if gdk_win is not None:
            is_max = bool(gdk_win.get_state() & Gdk.WindowState.MAXIMIZED)
            self._is_maximized = is_max
        self.settings.set("window_maximized", self._is_maximized, autosave=False)
        if not self._is_maximized:
            w, h = self.get_size()
            if w >= 720 and h >= 460:
                self.settings.set("window_width", w, autosave=False)
                self.settings.set("window_height", h, autosave=False)
        sb_pos = self._main_paned.get_position()
        if 150 <= sb_pos <= 420:
            self.settings.set("sidebar_width", sb_pos, autosave=False)
        self.settings.save()

    def _on_delete_event(self, *_args) -> bool:
        self._save_window_geometry()
        self._geometry_saved = True
        return False

    def _on_destroy(self, *_args) -> None:
        if not self._geometry_saved:
            self._save_window_geometry()
        self.ops.cancel()
        for slot in self._tabs:
            for p in slot.panes:
                p.cleanup()
        self.thumbs.shutdown()

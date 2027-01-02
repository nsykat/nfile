"""Sidebar with Favorites, GTK Bookmarks, Live Devices (mount/eject), and Trash."""
from __future__ import annotations

import os
from typing import Callable, List
from urllib.parse import unquote

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk


from nfile.i18n import tr
from nfile.tags import TAG_HEX, TagStore


def _load_gtk_bookmarks() -> List[tuple[str, str]]:
    bfile = os.path.expanduser("~/.config/gtk-3.0/bookmarks")
    out: List[tuple[str, str]] = []
    if not os.path.isfile(bfile):
        return out
    try:
        with open(bfile, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                parts = line.split(" ", 1)
                uri = parts[0]
                label = parts[1].strip() if len(parts) > 1 else unquote(os.path.basename(uri.rstrip("/")))
                out.append((label or uri, uri))
    except Exception:
        pass
    return out


class Sidebar(Gtk.ScrolledWindow):
    def __init__(
        self,
        on_navigate: Callable[[str], None],
        on_connect_server: Callable[[], None] | None = None,
        on_open_new_tab: Callable[[str], None] | None = None,
        on_open_new_window: Callable[[str], None] | None = None,
        on_open_other_pane: Callable[[str], None] | None = None,
        on_empty_trash: Callable[[], None] | None = None,
        on_open_terminal: Callable[[str], None] | None = None,
        tag_store: TagStore | None = None,
        on_open_tag: Callable[[str, str], None] | None = None,
        on_open_storage: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self._on_navigate = on_navigate
        self._on_connect_server = on_connect_server
        self._on_open_new_tab = on_open_new_tab
        self._on_open_new_window = on_open_new_window
        self._on_open_other_pane = on_open_other_pane
        self._on_empty_trash = on_empty_trash
        self._on_open_terminal = on_open_terminal
        self._tag_store = tag_store
        self._on_open_tag = on_open_tag
        self._on_open_storage = on_open_storage
        self._rows_meta: dict[Gtk.ListBoxRow, dict] = {}
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.get_style_context().add_class("nfile-sidebar")

        self._listbox = Gtk.ListBox()
        self._listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._listbox.set_activate_on_single_click(True)
        self._listbox.connect("row-activated", self._on_row_activated)
        self._listbox.connect("button-press-event", self._on_button_press)
        self.add(self._listbox)

        self._vol_monitor = Gio.VolumeMonitor.get()
        for sig in ("mount-added", "mount-removed", "volume-added", "volume-removed"):
            self._vol_monitor.connect(sig, lambda *_: self.refresh())

        self.refresh()

    def _add_header(self, text: str) -> None:
        row = Gtk.ListBoxRow()
        row.set_selectable(False)
        row.set_activatable(False)
        lbl = Gtk.Label(label=text, xalign=0)
        lbl.get_style_context().add_class("nfile-sidebar-hdr")
        row.add(lbl)
        self._listbox.add(row)

    def _add_place(
        self,
        label: str,
        icon_name: str,
        uri: str,
        mount: Gio.Mount | None = None,
        volume: Gio.Volume | None = None,
        bookmark: bool = False,
    ) -> None:
        row = Gtk.ListBoxRow()
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=9)
        img = Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU)
        lbl = Gtk.Label(label=label, xalign=0)
        lbl.set_ellipsize(3)  # Pango.EllipsizeMode.END
        box.pack_start(img, False, False, 0)
        box.pack_start(lbl, True, True, 0)

        if mount is not None and (mount.can_unmount() or mount.can_eject()):
            ej = Gtk.Button()
            ej.get_style_context().add_class("nfile-eject")
            ej.set_tooltip_text("Eject" if mount.can_eject() else "Unmount")
            ej.add(Gtk.Image.new_from_icon_name("media-eject-symbolic", Gtk.IconSize.MENU))
            ej.connect("clicked", lambda _b, m=mount: self._eject_mount(m))
            box.pack_end(ej, False, False, 0)

        row.add(box)
        self._rows_meta[row] = {"uri": uri, "mount": mount, "volume": volume, "bookmark": bookmark}
        self._listbox.add(row)

    def refresh(self) -> None:
        for ch in self._listbox.get_children():
            self._listbox.remove(ch)
        self._rows_meta.clear()

        home = os.path.expanduser("~")
        self._add_header(tr("FAVORITES"))
        favs = [
            (tr("Home"), "user-home-symbolic", home),
            (tr("Desktop"), "user-desktop-symbolic", GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP) or os.path.join(home, "Desktop")),
            (tr("Documents"), "folder-documents-symbolic", GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOCUMENTS) or os.path.join(home, "Documents")),
            (tr("Downloads"), "folder-download-symbolic", GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or os.path.join(home, "Downloads")),
            (tr("Pictures"), "folder-pictures-symbolic", GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES) or os.path.join(home, "Pictures")),
            (tr("Videos"), "folder-videos-symbolic", GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_VIDEOS) or os.path.join(home, "Videos")),
            (tr("Music"), "folder-music-symbolic", GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_MUSIC) or os.path.join(home, "Music")),
            (tr("Trash"), "user-trash-symbolic", "trash:///"),
        ]
        for label, icon, path in favs:
            if path.startswith("trash:///") or os.path.isdir(path):
                self._add_place(label, icon, path)

        bookmarks = _load_gtk_bookmarks()
        if bookmarks:
            self._add_header(tr("BOOKMARKS"))
            for label, uri in bookmarks:
                self._add_place(label, "folder-symbolic", uri, bookmark=True)

        self._add_header(tr("DEVICES"))
        if self._on_open_storage is not None:
            row_pc = Gtk.ListBoxRow()
            box_pc = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=9)
            box_pc.pack_start(Gtk.Image.new_from_icon_name("computer-symbolic", Gtk.IconSize.MENU), False, False, 0)
            box_pc.pack_start(Gtk.Label(label=tr("This PC / Storage"), xalign=0), True, True, 0)
            row_pc.add(box_pc)
            self._rows_meta[row_pc] = {"uri": "", "mount": None, "volume": None, "storage": True}
            self._listbox.add(row_pc)
        self._add_place(tr("File System"), "drive-harddisk-symbolic", "/")
        seen_uris = {"file:///"}
        for mount in self._vol_monitor.get_mounts():
            root = mount.get_root()
            uri = root.get_uri()
            if uri in seen_uris:
                continue
            seen_uris.add(uri)
            self._add_place(mount.get_name(), "drive-removable-media-symbolic", uri, mount=mount)

        for vol in self._vol_monitor.get_volumes():
            if vol.get_mount() is not None:
                continue
            self._add_place(vol.get_name(), "drive-removable-media-symbolic", "", volume=vol)

        if self._tag_store is not None and self._on_open_tag is not None:
            active_tags = self._tag_store.active_colors()
            if active_tags:
                self._add_header(tr("TAGS"))
                for tkey, tname, thex in active_tags:
                    row = Gtk.ListBoxRow()
                    lbl = Gtk.Label(xalign=0)
                    lbl.set_markup(f'<span foreground="{thex}">●</span>  {tr(tname)}')
                    row.add(lbl)
                    self._rows_meta[row] = {"uri": "", "mount": None, "volume": None, "tag": (tkey, tname)}
                    self._listbox.add(row)

        if self._on_connect_server is not None:
            self._add_header(tr("NETWORK"))
            row = Gtk.ListBoxRow()
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=9)
            box.pack_start(Gtk.Image.new_from_icon_name("network-server-symbolic", Gtk.IconSize.MENU), False, False, 0)
            box.pack_start(Gtk.Label(label=tr("Connect to Server…"), xalign=0), True, True, 0)
            row.add(box)
            self._rows_meta[row] = {"uri": "", "mount": None, "volume": None, "connect": True}
            self._listbox.add(row)

        self._listbox.show_all()

    def select_uri(self, uri: str) -> None:
        guri = Gio.File.new_for_commandline_arg(uri).get_uri()
        for row, meta in self._rows_meta.items():
            if not meta["uri"]:
                continue
            if Gio.File.new_for_commandline_arg(meta["uri"]).get_uri() == guri:
                self._listbox.select_row(row)
                return
        self._listbox.unselect_all()

    def _on_row_activated(self, _lb: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        meta = self._rows_meta.get(row)
        if not meta:
            return
        if meta.get("storage") and self._on_open_storage is not None:
            self._on_open_storage()
            return
        if meta.get("tag") and self._on_open_tag is not None:
            tkey, tname = meta["tag"]
            self._on_open_tag(tkey, tname)
            return
        if meta.get("connect") and self._on_connect_server is not None:
            self._on_connect_server()
            return
        if meta["uri"]:
            self._on_navigate(meta["uri"])
        elif meta["volume"] is not None:
            vol: Gio.Volume = meta["volume"]
            vol.mount(Gio.MountMountFlags.NONE, None, None, self._on_mount_done, vol)

    def _on_mount_done(self, vol: Gio.Volume, res: Gio.AsyncResult, _data) -> None:
        try:
            vol.mount_finish(res)
            mount = vol.get_mount()
            if mount is not None:
                self._on_navigate(mount.get_root().get_uri())
            self.refresh()
        except GLib.Error:
            pass

    def _on_button_press(self, lb: Gtk.ListBox, event: Gdk.EventButton) -> bool:
        if event.button != 3:
            return False
        row = lb.get_row_at_y(int(event.y))
        if row is None:
            return False
        meta = self._rows_meta.get(row)
        if not meta:
            return False

        menu = Gtk.Menu()

        def _add(label: str, cb, enabled: bool = True) -> None:
            mi = Gtk.MenuItem(label=label)
            mi.set_sensitive(enabled)
            mi.connect("activate", lambda *_: cb())
            menu.append(mi)

        if meta.get("storage") and self._on_open_storage is not None:
            self._on_open_storage()
            return
        if meta.get("tag") and self._on_open_tag is not None:
            tkey, tname = meta["tag"]
            self._on_open_tag(tkey, tname)
            return
        if meta.get("connect") and self._on_connect_server is not None:
            _add("Connect to Server…", self._on_connect_server)
        elif meta["volume"] is not None and not meta["uri"]:
            vol: Gio.Volume = meta["volume"]
            _add("Mount", lambda: vol.mount(Gio.MountMountFlags.NONE, None, None, self._on_mount_done, vol))
        else:
            uri = meta["uri"]
            _add("Open", lambda: self._on_navigate(uri))
            if self._on_open_new_tab is not None:
                _add("Open in New Tab", lambda: self._on_open_new_tab(uri))
            if self._on_open_new_window is not None:
                _add("Open in New Window", lambda: self._on_open_new_window(uri))
            if self._on_open_other_pane is not None:
                _add("Open in Other Pane", lambda: self._on_open_other_pane(uri))

            gfile = Gio.File.new_for_commandline_arg(uri)
            local_path = gfile.get_path()
            if uri == "trash:///":
                if self._on_empty_trash is not None:
                    menu.append(Gtk.SeparatorMenuItem())
                    _add("Empty Trash", self._on_empty_trash)
            else:
                menu.append(Gtk.SeparatorMenuItem())
                if local_path and self._on_open_terminal is not None:
                    _add("Open in Terminal", lambda p=local_path: self._on_open_terminal(p))
                copy_text = local_path or gfile.get_uri()
                _add("Copy Path", lambda t=copy_text: Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(t, -1))

            mount = meta.get("mount")
            if mount is not None and (mount.can_unmount() or mount.can_eject()):
                menu.append(Gtk.SeparatorMenuItem())
                _add("Eject" if mount.can_eject() else "Unmount", lambda m=mount: self._eject_mount(m))

            if meta.get("bookmark"):
                menu.append(Gtk.SeparatorMenuItem())
                _add("Remove from Sidebar", lambda u=uri: self._remove_bookmark(u))

        menu.attach_to_widget(lb, None)
        menu.show_all()
        menu.popup_at_pointer(event)
        return True

    def _remove_bookmark(self, uri: str) -> None:
        bfile = os.path.expanduser("~/.config/gtk-3.0/bookmarks")
        if not os.path.isfile(bfile):
            return
        try:
            with open(bfile, "r", encoding="utf-8") as fh:
                lines = fh.readlines()
            kept = [ln for ln in lines if not ln.strip().startswith(uri)]
            with open(bfile, "w", encoding="utf-8") as fh:
                fh.writelines(kept)
            self.refresh()
        except Exception:
            pass

    def _eject_mount(self, mount: Gio.Mount) -> None:
        if mount.can_eject():
            mount.eject_with_operation(Gio.MountUnmountFlags.NONE, None, None, lambda *_: self.refresh(), None)
        elif mount.can_unmount():
            mount.unmount_with_operation(Gio.MountUnmountFlags.NONE, None, None, lambda *_: self.refresh(), None)

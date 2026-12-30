"""Desktop window (`nfile --desktop`): draws wallpaper, ~/Desktop items, and mounts."""
from __future__ import annotations

import os
import shutil
import subprocess
from typing import Callable, List, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

from nfile.desktop.wallpaper import load_cover_pixbuf, resolve_wallpaper_path, save_wallpaper_path
from nfile.nos_integration import open_terminal_in
from nfile.utils import unique_dest_name


class DesktopWindow(Gtk.Window):
    def __init__(self, on_open_folder: Callable[[str], None]) -> None:
        super().__init__(title="nfile Desktop")
        self._on_open_folder = on_open_folder
        self._desktop_dir = (
            GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP)
            or os.path.expanduser("~/Desktop")
        )
        os.makedirs(self._desktop_dir, exist_ok=True)

        self.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_below(True)
        self.set_app_paintable(True)
        self.stick()

        screen = self.get_screen()
        self._sw = screen.get_width()
        self._sh = screen.get_height()
        self.set_default_size(self._sw, self._sh)
        self.move(0, 0)
        self.resize(self._sw, self._sh)

        self._wp_pb: Optional[GdkPixbuf.Pixbuf] = None
        self._reload_wallpaper()

        overlay = Gtk.Overlay()
        bg = Gtk.DrawingArea()
        bg.connect("draw", self._on_draw_bg)
        overlay.add(bg)

        # Transparent IconView over wallpaper
        # (display_name, pixbuf, uri, is_dir, is_mount)
        self._store = Gtk.ListStore(str, GdkPixbuf.Pixbuf, str, bool, bool)
        self._iv = Gtk.IconView(model=self._store)
        self._iv.set_text_column(0)
        self._iv.set_pixbuf_column(1)
        self._iv.set_item_width(96)
        self._iv.set_row_spacing(12)
        self._iv.set_column_spacing(10)
        self._iv.set_margin(28)
        self._iv.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        self._iv.set_activate_on_single_click(False)
        self._iv.get_style_context().add_class("nfile-desktop-iv")

        for cell in self._iv.get_cells():
            if isinstance(cell, Gtk.CellRendererText):
                cell.set_property("foreground", "#f8fafc")
                cell.set_property("ellipsize", Pango.EllipsizeMode.END)
                cell.set_property("wrap-mode", Pango.WrapMode.WORD_CHAR)
                cell.set_property("wrap-width", 88)

        self._iv.connect("item-activated", self._on_item_activated)
        self._iv.connect("button-press-event", self._on_button_press)
        self._iv.connect("key-press-event", self._on_key_press)
        overlay.add_overlay(self._iv)
        self.add(overlay)

        # Live monitors for ~/Desktop and mounted volumes
        self._mon = None
        try:
            gdir = Gio.File.new_for_path(self._desktop_dir)
            self._mon = gdir.monitor_directory(Gio.FileMonitorFlags.NONE, None)
            self._mon.connect("changed", lambda *_: GLib.idle_add(self._reload_items))
        except GLib.Error:
            pass

        self._vol_mon = Gio.VolumeMonitor.get()
        for sig in ("mount-added", "mount-removed"):
            self._vol_mon.connect(sig, lambda *_: GLib.idle_add(self._reload_items))

        self._reload_items()

    def _reload_wallpaper(self) -> None:
        self._wp_pb = load_cover_pixbuf(resolve_wallpaper_path(), self._sw, self._sh)

    def _on_draw_bg(self, _widget, cr) -> bool:
        if self._wp_pb is not None:
            Gdk.cairo_set_source_pixbuf(cr, self._wp_pb, 0, 0)
            cr.paint()
        else:
            cr.set_source_rgb(0.04, 0.06, 0.13)
            cr.paint()
        return False

    def _resolve_icon(self, gicon: Optional[Gio.Icon], fallback: str, size: int = 48) -> GdkPixbuf.Pixbuf:
        theme = Gtk.IconTheme.get_default()
        if gicon is not None:
            try:
                info = theme.lookup_by_gicon(gicon, size, Gtk.IconLookupFlags.FORCE_SIZE)
                if info is not None:
                    return info.load_icon()
            except Exception:
                pass
        try:
            return theme.load_icon(fallback, size, Gtk.IconLookupFlags.FORCE_SIZE)
        except Exception:
            pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, size, size)
            pb.fill(0x00000000)
            return pb

    def _reload_items(self) -> bool:
        self._store.clear()
        # 1. Mounted drives (e.g. USB, VirtualBox shared folders)
        for mount in self._vol_mon.get_mounts():
            root = mount.get_root()
            uri = root.get_uri()
            if uri == "file:///":
                continue
            pb = self._resolve_icon(mount.get_icon(), "drive-removable-media", 48)
            self._store.append([mount.get_name(), pb, uri, True, True])

        # 2. ~/Desktop files and folders
        try:
            names = sorted(os.listdir(self._desktop_dir), key=str.casefold)
        except OSError:
            names = []
        for name in names:
            if name.startswith("."):
                continue
            full = os.path.join(self._desktop_dir, name)
            gf = Gio.File.new_for_path(full)
            try:
                info = gf.query_info(
                    f"{Gio.FILE_ATTRIBUTE_STANDARD_ICON},{Gio.FILE_ATTRIBUTE_STANDARD_TYPE},{Gio.FILE_ATTRIBUTE_STANDARD_DISPLAY_NAME}",
                    Gio.FileQueryInfoFlags.NONE,
                    None,
                )
                is_dir = info.get_file_type() == Gio.FileType.DIRECTORY
                label = info.get_display_name() or name
                pb = self._resolve_icon(info.get_icon(), "folder" if is_dir else "text-x-generic", 48)
                self._store.append([label, pb, gf.get_uri(), is_dir, False])
            except GLib.Error:
                continue
        return False

    def _on_item_activated(self, _iv, path) -> None:
        it = self._store.get_iter(path)
        uri = self._store.get_value(it, 2)
        is_dir = self._store.get_value(it, 3)
        if is_dir:
            self._on_open_folder(uri)
        else:
            try:
                Gio.AppInfo.launch_default_for_uri(uri, None)
            except GLib.Error:
                pass

    def _on_key_press(self, _iv, event: Gdk.EventKey) -> bool:
        if event.keyval == Gdk.KEY_Delete:
            for path in self._iv.get_selected_items():
                it = self._store.get_iter(path)
                if not self._store.get_value(it, 4):
                    uri = self._store.get_value(it, 2)
                    try:
                        Gio.File.new_for_uri(uri).trash(None)
                    except GLib.Error:
                        pass
            return True
        if event.keyval == Gdk.KEY_F5:
            self._reload_wallpaper()
            self.queue_draw()
            self._reload_items()
            return True
        return False

    def _on_button_press(self, _iv, event: Gdk.EventButton) -> bool:
        if event.button != 3:
            return False
        hit = self._iv.get_path_at_pos(int(event.x), int(event.y))
        menu = Gtk.Menu()
        if hit is not None:
            if not self._iv.path_is_selected(hit):
                self._iv.unselect_all()
                self._iv.select_path(hit)
            it = self._store.get_iter(hit)
            uri = self._store.get_value(it, 2)
            is_mount = self._store.get_value(it, 4)

            open_mi = Gtk.MenuItem(label="Open")
            open_mi.connect("activate", lambda *_: self._on_item_activated(self._iv, hit))
            menu.append(open_mi)
            if not is_mount:
                tr_mi = Gtk.MenuItem(label="Move to Trash")
                tr_mi.connect("activate", lambda *_: Gio.File.new_for_uri(uri).trash(None))
                menu.append(tr_mi)
        else:
            self._iv.unselect_all()
            mk_mi = Gtk.MenuItem(label="New Folder")
            mk_mi.connect("activate", lambda *_: self._mkdir())
            menu.append(mk_mi)

            wp_mi = Gtk.MenuItem(label="Change Wallpaper…")
            wp_mi.connect("activate", lambda *_: self._pick_wallpaper())
            menu.append(wp_mi)

            if shutil.which("nos-dock-settings"):
                ds_mi = Gtk.MenuItem(label="Desktop and Dock Settings…")
                ds_mi.connect("activate", lambda *_: subprocess.Popen(["nos-dock-settings"]))
                menu.append(ds_mi)

            menu.append(Gtk.SeparatorMenuItem())
            rf_mi = Gtk.MenuItem(label="Refresh Desktop")
            rf_mi.connect("activate", lambda *_: (self._reload_wallpaper(), self.queue_draw(), self._reload_items()))
            menu.append(rf_mi)

            term_mi = Gtk.MenuItem(label="Open Terminal Here")
            term_mi.connect("activate", lambda *_: open_terminal_in(self._desktop_dir))
            menu.append(term_mi)

        menu.show_all()
        menu.popup_at_pointer(event)
        return True

    def _mkdir(self) -> None:
        existing = set(os.listdir(self._desktop_dir))
        name = unique_dest_name(existing, "New Folder")
        try:
            os.makedirs(os.path.join(self._desktop_dir, name), exist_ok=True)
        except OSError:
            pass

    def _pick_wallpaper(self) -> None:
        dlg = Gtk.FileChooserDialog(
            title="Select Desktop Wallpaper",
            parent=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dlg.add_button("Set Wallpaper", Gtk.ResponseType.OK)
        flt = Gtk.FileFilter()
        flt.set_name("Images")
        for pat in ("*.png", "*.jpg", "*.jpeg", "*.webp", "*.bmp"):
            flt.add_pattern(pat)
        dlg.add_filter(flt)
        if os.path.isdir("/usr/share/backgrounds"):
            dlg.set_current_folder("/usr/share/backgrounds")
        resp = dlg.run()
        chosen = dlg.get_filename()
        dlg.destroy()
        if resp == Gtk.ResponseType.OK and chosen and os.path.isfile(chosen):
            save_wallpaper_path(chosen)
            self._reload_wallpaper()
            self.queue_draw()

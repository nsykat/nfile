"""Desktop window (`nfile --desktop`): wallpaper, free-movable icons, and full menu."""
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

from nfile.clipboard import FileClipboard
from nfile.desktop.layout import (
    DesktopPositions,
    GRID_H,
    GRID_W,
    ORIGIN_X,
    ORIGIN_Y,
    next_free_slot,
    snap_to_grid,
)
from nfile.desktop.wallpaper import load_cover_pixbuf, resolve_wallpaper_path, save_wallpaper_path
from nfile.model import FileEntry
from nfile.nos_integration import open_terminal_in
from nfile.ops.progress_dialog import CopyProgressDialog
from nfile.ops.queue import OpsQueue
from nfile.properties import PropertiesDialog
from nfile.utils import unique_dest_name


@dataclass
class _DeskItem:
    key: str
    label: str
    uri: str
    path: Optional[str]
    is_dir: bool
    is_mount: bool
    pixbuf: GdkPixbuf.Pixbuf
    entry: Optional[FileEntry] = None
    widget: Optional[Gtk.EventBox] = None
    x: int = ORIGIN_X
    y: int = ORIGIN_Y


class DesktopWindow(Gtk.Window):
    def __init__(self, on_open_folder: Callable[[str], None]) -> None:
        super().__init__(title="nfile Desktop")
        self._on_open_folder = on_open_folder
        self._desktop_dir = (
            GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP)
            or os.path.expanduser("~/Desktop")
        )
        os.makedirs(self._desktop_dir, exist_ok=True)
        self._positions = DesktopPositions()
        self._clipboard = FileClipboard()
        self._copy_dlg: Optional[CopyProgressDialog] = None
        self._ops = OpsQueue(
            self,
            lambda *_args: None,
            lambda _rec, _err: self._reload_items(),
            on_detail=self._on_op_detail,
        )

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
        screen.connect("size-changed", self._on_screen_resized)
        screen.connect("monitors-changed", self._on_screen_resized)

        self._wp_pb: Optional[GdkPixbuf.Pixbuf] = None
        self._reload_wallpaper()

        self._items: Dict[str, _DeskItem] = {}
        self._selected: set[str] = set()
        self._drag_key: Optional[str] = None
        self._drag_start_root: Tuple[float, float] = (0.0, 0.0)
        self._drag_origin: Tuple[int, int] = (0, 0)
        self._drag_moved: bool = False
        self._drag_ghost: Optional[Gtk.Window] = None
        self._last_menu_time: int = -1

        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
        )
        self.connect("button-press-event", self._on_window_press)
        self.connect("button-release-event", self._on_window_release)

        overlay = Gtk.Overlay()
        self._bg_area = Gtk.DrawingArea()
        self._bg_area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self._bg_area.connect("draw", self._on_draw_bg)
        self._bg_area.connect("button-press-event", self._on_bg_press)
        overlay.add(self._bg_area)

        self._fixed = Gtk.Fixed()
        overlay.add_overlay(self._fixed)
        overlay.set_overlay_pass_through(self._fixed, False)
        self.add(overlay)

        self.connect("key-press-event", self._on_key_press)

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

    def _on_screen_resized(self, screen: Gdk.Screen) -> None:
        nw = screen.get_width()
        nh = screen.get_height()
        if nw <= 0 or nh <= 0 or (nw == self._sw and nh == self._sh):
            return
        self._sw = nw
        self._sh = nh
        self.move(0, 0)
        self.resize(nw, nh)
        self._reload_wallpaper()
        self._bg_area.queue_draw()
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

    def _clear_widgets(self) -> None:
        for ch in self._fixed.get_children():
            self._fixed.remove(ch)

    def _build_item_widget(self, item: _DeskItem) -> Gtk.EventBox:
        ev = Gtk.EventBox()
        ev.set_visible_window(False)
        ev.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
        )
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_size_request(92, -1)
        box.get_style_context().add_class("nfile-desk-item")
        if item.key in self._selected:
            box.get_style_context().add_class("nfile-desk-selected")

        img = Gtk.Image.new_from_pixbuf(item.pixbuf)
        img.set_halign(Gtk.Align.CENTER)
        box.pack_start(img, False, False, 0)

        lbl = Gtk.Label(label=item.label)
        lbl.set_justify(Gtk.Justification.CENTER)
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        lbl.set_max_width_chars(13)
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        lbl.set_lines(2)
        lbl.get_style_context().add_class("nfile-desk-lbl")
        box.pack_start(lbl, False, False, 0)

        ev.add(box)
        ev.connect("button-press-event", self._on_item_press, item.key)
        ev.connect("motion-notify-event", self._on_item_motion, item.key)
        ev.connect("button-release-event", self._on_item_release, item.key)
        return ev

    def _update_selection_styles(self) -> None:
        for key, item in self._items.items():
            if item.widget is None:
                continue
            inner = item.widget.get_child()
            ctx = inner.get_style_context()
            if key in self._selected:
                ctx.add_class("nfile-desk-selected")
            else:
                ctx.remove_class("nfile-desk-selected")

    def _reload_items(self) -> bool:
        self._clear_widgets()
        self._items.clear()
        used: set[Tuple[int, int]] = set()
        raw_items: List[_DeskItem] = []

        # 0. Configurable special desktop icons (My PC, Home, Documents, Trash)
        home_dir = os.path.expanduser("~")
        if self._positions.show_my_pc:
            pb = self._resolve_icon(None, "computer", self._positions.icon_size)
            raw_items.append(_DeskItem(
                key="special:my_pc", label="My PC", uri="mypc:///",
                path=None, is_dir=True, is_mount=True, pixbuf=pb, entry=None,
            ))
        if self._positions.show_home and os.path.isdir(home_dir):
            pb = self._resolve_icon(None, "user-home", self._positions.icon_size)
            raw_items.append(_DeskItem(
                key="special:home", label="Home", uri=Gio.File.new_for_path(home_dir).get_uri(),
                path=home_dir, is_dir=True, is_mount=True, pixbuf=pb, entry=None,
            ))
        if self._positions.show_documents:
            docs_dir = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOCUMENTS) or os.path.join(home_dir, "Documents")
            if os.path.isdir(docs_dir):
                pb = self._resolve_icon(None, "folder-documents", self._positions.icon_size)
                raw_items.append(_DeskItem(
                    key="special:documents", label="Documents", uri=Gio.File.new_for_path(docs_dir).get_uri(),
                    path=docs_dir, is_dir=True, is_mount=True, pixbuf=pb, entry=None,
                ))
        if self._positions.show_trash:
            trash_files = os.path.join(home_dir, ".local", "share", "Trash", "files")
            try:
                is_empty = not os.listdir(trash_files)
            except OSError:
                is_empty = True
            pb = self._resolve_icon(None, "user-trash" if is_empty else "user-trash-full", self._positions.icon_size)
            raw_items.append(_DeskItem(
                key="special:trash", label="Trash", uri="trash:///",
                path=None, is_dir=True, is_mount=True, pixbuf=pb, entry=None,
            ))

        # 1. Mounted drives (optional — hidden by default since they live inside My PC)
        if self._positions.show_volumes:
            for mount in self._vol_mon.get_mounts():
                root = mount.get_root()
                uri = root.get_uri()
                if uri == "file:///":
                    continue
                name = mount.get_name()
                pb = self._resolve_icon(mount.get_icon(), "drive-removable-media", self._positions.icon_size)
                entry = FileEntry(
                    name=name, display_name=name, uri=uri, path=root.get_path(),
                    is_dir=True, is_hidden=False, is_symlink=False, size=0, mtime=0,
                    mode=None, content_type="inode/directory", type_desc="Mounted Drive",
                    gicon=mount.get_icon(),
                )
                raw_items.append(_DeskItem(key=f"mount:{name}", label=name, uri=uri, path=root.get_path(), is_dir=True, is_mount=True, pixbuf=pb, entry=entry))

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
                    ",".join((
                        Gio.FILE_ATTRIBUTE_STANDARD_ICON,
                        Gio.FILE_ATTRIBUTE_STANDARD_TYPE,
                        Gio.FILE_ATTRIBUTE_STANDARD_DISPLAY_NAME,
                        Gio.FILE_ATTRIBUTE_STANDARD_SIZE,
                        Gio.FILE_ATTRIBUTE_STANDARD_CONTENT_TYPE,
                        Gio.FILE_ATTRIBUTE_TIME_MODIFIED,
                        Gio.FILE_ATTRIBUTE_UNIX_MODE,
                    )),
                    Gio.FileQueryInfoFlags.NONE,
                    None,
                )
                is_dir = info.get_file_type() == Gio.FileType.DIRECTORY
                label = info.get_display_name() or name
                ctype = info.get_content_type() or ("inode/directory" if is_dir else "application/octet-stream")
                try:
                    tdesc = Gio.content_type_get_description(ctype)
                except Exception:
                    tdesc = "Folder" if is_dir else "File"
                pb = self._resolve_icon(info.get_icon(), "folder" if is_dir else "text-x-generic", self._positions.icon_size)
                entry = FileEntry(
                    name=name,
                    display_name=label,
                    uri=gf.get_uri(),
                    path=full,
                    is_dir=is_dir,
                    is_hidden=False,
                    is_symlink=False,
                    size=int(info.get_size() or 0),
                    mtime=int(info.get_attribute_uint64(Gio.FILE_ATTRIBUTE_TIME_MODIFIED) or 0),
                    mode=info.get_attribute_uint32(Gio.FILE_ATTRIBUTE_UNIX_MODE) if info.has_attribute(Gio.FILE_ATTRIBUTE_UNIX_MODE) else None,
                    content_type=ctype,
                    type_desc=tdesc,
                    gicon=info.get_icon(),
                )
                raw_items.append(_DeskItem(key=f"file:{name}", label=label, uri=gf.get_uri(), path=full, is_dir=is_dir, is_mount=False, pixbuf=pb, entry=entry))
            except GLib.Error:
                continue

        if not self._positions.show_icons:
            self._fixed.show_all()
            return False

        # Sort items cleanly when auto-arranging or choosing a sort order
        def _sort_key(it: _DeskItem):
            if it.is_mount:
                return (0, it.label.casefold())
            sb = self._positions.sort_by
            if sb == "size" and it.entry:
                return (1, it.entry.size)
            if sb == "type" and it.entry:
                return (1, it.entry.type_desc.casefold())
            if sb == "mtime" and it.entry:
                return (1, -it.entry.mtime)
            return (1, it.label.casefold())

        if self._positions.auto_arrange:
            raw_items.sort(key=_sort_key)

        # Place items at saved coordinates or next free column slot (never overlap!)
        dirty_pos = False
        for item in raw_items:
            saved = None if self._positions.auto_arrange else self._positions.get(item.key)
            if saved is not None:
                x, y = saved
                x = max(8, min(x, max(8, self._sw - GRID_W)))
                y = max(36, min(y, max(36, self._sh - GRID_H - 40)))
                collides = any(abs(x - ux) < GRID_W // 2 and abs(y - uy) < GRID_H // 2 for ux, uy in used)
                if collides:
                    x, y = next_free_slot(used, self._sh, self._sw)
                    self._positions.set(item.key, x, y)
                    dirty_pos = True
            else:
                x, y = next_free_slot(used, self._sh, self._sw)
                self._positions.set(item.key, x, y)
                dirty_pos = True
            used.add((x, y))
            item.x, item.y = x, y
            widget = self._build_item_widget(item)
            item.widget = widget
            self._fixed.put(widget, x, y)
            self._items[item.key] = item
        if dirty_pos:
            self._positions.save()

        self._selected = {k for k in self._selected if k in self._items}
        self._fixed.show_all()
        return False

    def _on_item_press(self, _w, event: Gdk.EventButton, key: str) -> bool:
        item = self._items.get(key)
        if item is None:
            return True
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        if event.button == 1:
            if event.type == Gdk.EventType._2BUTTON_PRESS:
                self._open_item(item)
                return True
            if ctrl:
                if key in self._selected:
                    self._selected.remove(key)
                else:
                    self._selected.add(key)
            elif key not in self._selected:
                self._selected = {key}
            self._update_selection_styles()
            self._drag_key = key
            self._drag_start_root = (event.x_root, event.y_root)
            self._drag_origin = (item.x, item.y)
            self._drag_moved = False
            return True
        if event.button == 3:
            if key not in self._selected:
                self._selected = {key}
                self._update_selection_styles()
            self._show_item_menu(item, event)
            return True
        return False

    def _can_pin_item(self, item: _DeskItem) -> bool:
        return bool(
            item.path
            and (item.is_dir or item.path.endswith(".desktop"))
            and shutil.which("ndock")
        )

    def _is_in_dock_zone(self, x_root: float, y_root: float) -> bool:
        try:
            disp = self.get_display()
            mon = disp.get_monitor_at_point(int(x_root), int(y_root)) or disp.get_primary_monitor()
            if mon is not None:
                geo = mon.get_geometry()
                in_y = y_root >= (geo.y + geo.height - 115)
                cx = geo.x + geo.width / 2.0
                half_w = min(geo.width * 0.40, 460.0)
                in_x = abs(x_root - cx) <= half_w
                return in_y and in_x
        except Exception:
            pass
        cx = self._sw / 2.0
        return y_root >= self._sh - 115 and abs(x_root - cx) <= min(self._sw * 0.40, 460.0)

    def _show_drag_ghost(self, item: _DeskItem, x_root: float, y_root: float, over_dock: bool) -> None:
        if self._drag_ghost is None:
            ghost = Gtk.Window(type=Gtk.WindowType.POPUP)
            ghost.set_decorated(False)
            ghost.set_skip_taskbar_hint(True)
            ghost.set_skip_pager_hint(True)
            ghost.set_app_paintable(True)
            screen = ghost.get_screen()
            visual = screen.get_rgba_visual()
            if visual is not None and screen.is_composited():
                ghost.set_visual(visual)
            ghost.connect("draw", lambda w, cr: (cr.set_source_rgba(0, 0, 0, 0), cr.set_operator(1), cr.paint(), False)[-1])
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            img = Gtk.Image.new_from_pixbuf(item.pixbuf)
            img.set_halign(Gtk.Align.CENTER)
            box.pack_start(img, False, False, 0)
            badge = Gtk.Label(label="+ Pin to NDock")
            badge_css = Gtk.CssProvider()
            badge_css.load_from_data(
                b"label { background: rgba(11, 16, 32, 0.90); color: #e2e8f0; "
                b"border: 1px solid rgba(56, 189, 248, 0.55); border-radius: 9px; "
                b"padding: 2px 8px; font-size: 11px; font-weight: 600; }"
            )
            badge.get_style_context().add_provider(
                badge_css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
            badge.set_halign(Gtk.Align.CENTER)
            box.pack_start(badge, False, False, 0)
            ghost.add(box)
            ghost._badge = badge  # type: ignore[attr-defined]
            ghost.set_opacity(0.92)
            self._drag_ghost = ghost
        badge = getattr(self._drag_ghost, "_badge", None)
        if badge is not None:
            badge.set_visible(over_dock)
        self._drag_ghost.show()
        self._drag_ghost.get_child().show()
        for ch in self._drag_ghost.get_child().get_children():
            if ch is badge:
                ch.set_visible(over_dock)
            else:
                ch.show()
        gw = max(56, item.pixbuf.get_width())
        gh = max(56, item.pixbuf.get_height())
        self._drag_ghost.move(int(x_root - gw // 2), int(y_root - gh // 2))

    def _hide_drag_ghost(self) -> None:
        if self._drag_ghost is not None:
            try:
                self._drag_ghost.destroy()
            except Exception:
                pass
            self._drag_ghost = None

    def _set_drag_cursor(self, copy_mode: bool) -> None:
        gdk_win = self.get_window()
        if gdk_win is None:
            return
        if copy_mode:
            try:
                gdk_win.set_cursor(Gdk.Cursor.new_from_name(self.get_display(), "copy"))
            except Exception:
                pass
        else:
            gdk_win.set_cursor(None)

    def _finish_drag(self, key: str, x_root: float, y_root: float) -> None:
        item = self._items.get(key)
        self._hide_drag_ghost()
        self._set_drag_cursor(False)
        if item is not None and item.widget is not None:
            item.widget.set_opacity(1.0)
            if self._drag_moved:
                # Dragging a desktop folder or .desktop onto the bottom NDock pill pins it
                if self._can_pin_item(item) and self._is_in_dock_zone(x_root, y_root):
                    try:
                        subprocess.Popen(
                            ["ndock", "--pin", item.path],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                    except Exception:
                        pass
                    ox, oy = self._drag_origin
                    item.x, item.y = ox, oy
                    self._fixed.move(item.widget, ox, oy)
                    self._drag_key = None
                    self._drag_moved = False
                    return
                x, y = item.x, item.y
                if self._positions.snap:
                    x, y = snap_to_grid(x, y, self._sw, self._sh)
                item.x, item.y = x, y
                self._fixed.move(item.widget, x, y)
                self._positions.set(key, x, y)
                self._positions.save()
        self._drag_key = None
        self._drag_moved = False

    def _on_item_motion(self, _w, event: Gdk.EventMotion, key: str) -> bool:
        if self._drag_key != key:
            return False
        item = self._items.get(key)
        if item is None or item.widget is None:
            return False
        dx = int(round(event.x_root - self._drag_start_root[0]))
        dy = int(round(event.y_root - self._drag_start_root[1]))
        if abs(dx) > 3 or abs(dy) > 3:
            self._drag_moved = True
        if self._drag_moved:
            can_pin = self._can_pin_item(item)
            over_dock = can_pin and self._is_in_dock_zone(event.x_root, event.y_root)
            if over_dock:
                # Keep desktop icon at its original slot (dimmed) and float a POPUP ghost above NDock
                ox, oy = self._drag_origin
                self._fixed.move(item.widget, ox, oy)
                item.widget.set_opacity(0.45)
                self._show_drag_ghost(item, event.x_root, event.y_root, over_dock=True)
                self._set_drag_cursor(True)
            else:
                self._hide_drag_ghost()
                self._set_drag_cursor(False)
                item.widget.set_opacity(1.0)
                nx = max(8, min(self._drag_origin[0] + dx, max(8, self._sw - GRID_W)))
                ny = max(36, min(self._drag_origin[1] + dy, max(36, self._sh - GRID_H - 40)))
                item.x, item.y = nx, ny
                self._fixed.move(item.widget, nx, ny)
        return True

    def _on_item_release(self, _w, event: Gdk.EventButton, key: str) -> bool:
        if event.button == 1 and self._drag_key == key:
            self._finish_drag(key, event.x_root, event.y_root)
            return True
        return False

    def _on_window_release(self, _w, event: Gdk.EventButton) -> bool:
        if event.button == 1 and self._drag_key is not None:
            self._finish_drag(self._drag_key, event.x_root, event.y_root)
            return True
        return False

    def _on_window_press(self, _w, event: Gdk.EventButton) -> bool:
        # Fallback handler when clicks bubble past DrawingArea / empty space
        if event.button == 3 and event.time != self._last_menu_time:
            self._selected.clear()
            self._update_selection_styles()
            self._show_desktop_menu(event)
            return True
        if event.button == 1:
            self._selected.clear()
            self._update_selection_styles()
        return False

    def _on_bg_press(self, _w, event: Gdk.EventButton) -> bool:
        if event.button == 1:
            self._selected.clear()
            self._update_selection_styles()
            return False
        if event.button == 3:
            if event.time == self._last_menu_time:
                return True
            self._selected.clear()
            self._update_selection_styles()
            self._show_desktop_menu(event)
            return True
        return False

    def _open_item(self, item: _DeskItem) -> None:
        if item.is_dir:
            self._on_open_folder(item.uri)
        else:
            try:
                Gio.AppInfo.launch_default_for_uri(item.uri, None)
            except GLib.Error:
                pass

    def _rename_item(self, item: _DeskItem) -> None:
        if item.is_mount:
            return
        dlg = Gtk.Dialog(title="Rename", transient_for=self, flags=Gtk.DialogFlags.MODAL)
        dlg.set_default_size(340, -1)
        dlg.set_border_width(12)
        ent = Gtk.Entry()
        ent.set_text(item.label)
        ent.set_activates_default(True)
        dlg.get_content_area().pack_start(ent, False, False, 0)
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dlg.add_button("OK", Gtk.ResponseType.OK)
        dlg.set_default_response(Gtk.ResponseType.OK)
        dlg.show_all()
        if not item.is_dir and "." in item.label and not item.label.startswith("."):
            ent.select_region(0, len(os.path.splitext(item.label)[0]))
        else:
            ent.select_region(0, -1)
        resp = dlg.run()
        new_name = ent.get_text().strip()
        dlg.destroy()
        if resp == Gtk.ResponseType.OK and new_name and new_name != item.label:
            try:
                Gio.File.new_for_uri(item.uri).set_display_name(new_name, None)
                self._positions.set(f"file:{new_name}", item.x, item.y)
                self._positions.save()
                self._reload_items()
            except Exception:
                pass

    def _trash_selected(self) -> None:
        uris = [
            self._items[k].uri
            for k in list(self._selected)
            if k in self._items and not self._items[k].is_mount
        ]
        if uris:
            self._ops.trash(uris)

    def _copy_selected(self, cut: bool = False) -> None:
        uris = [self._items[k].uri for k in self._selected if k in self._items]
        if uris:
            self._clipboard.set_files("cut" if cut else "copy", uris)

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
            self._copy_dlg = CopyProgressDialog(self, self._ops.cancel)
        if items_done == 0 and bytes_done == 0 and fraction == 0.0:
            self._copy_dlg.reset_for_new_op()
        self._copy_dlg.update_state(
            action, route, current_file, fraction, bytes_done, bytes_total, speed_bps, items_done, items_total
        )

    def _paste_here(self) -> None:
        act, uris = self._clipboard.get_files()
        if not uris:
            return
        if act == "cut":
            self._clipboard.clear_cut_state()
        self._ops.copy_or_move(uris, Gio.File.new_for_path(self._desktop_dir).get_uri(), move=(act == "cut"))

    def _arrange_icons(self) -> None:
        self._positions.clear_all()
        self._positions.save()
        self._reload_items()

    def _show_item_menu(self, item: _DeskItem, event: Gdk.EventButton) -> None:
        menu = Gtk.Menu()
        self._add_mi(menu, "Open", lambda: self._open_item(item))
        if item.key == "special:trash":
            menu.append(Gtk.SeparatorMenuItem())
            self._add_mi(menu, "Empty Trash", lambda: self._ops.empty_trash())
        elif not item.is_mount:
            menu.append(Gtk.SeparatorMenuItem())
            self._add_mi(menu, "Cut", lambda: self._copy_selected(cut=True))
            self._add_mi(menu, "Copy", lambda: self._copy_selected(cut=False))
            self._add_mi(menu, "Rename…  (F2)", lambda: self._rename_item(item))
            self._add_mi(menu, "Move to Trash  (Del)", self._trash_selected)
        if item.path:
            menu.append(Gtk.SeparatorMenuItem())
            if (item.is_dir or item.path.endswith(".desktop")) and shutil.which("ndock"):
                self._add_mi(
                    menu,
                    "Pin to NDock",
                    lambda p=item.path: subprocess.Popen(["ndock", "--pin", p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL),
                )
            self._add_mi(menu, "Copy Path", lambda: Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(item.path, -1))
        if item.entry is not None:
            self._add_mi(menu, "Properties…", lambda: self._show_props(item.entry))
        self._last_menu_time = int(event.time)
        menu.attach_to_widget(self, None)
        menu.show_all()
        menu.popup_at_pointer(event)

    def _make_icon_mi(self, label: str, icon_name: str, cb=None, sensitive: bool = True, submenu: Gtk.Menu | None = None) -> Gtk.MenuItem:
        mi = Gtk.MenuItem()
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        img = Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU)
        img.set_size_request(16, 16)
        lbl = Gtk.Label(label=label, xalign=0)
        box.pack_start(img, False, False, 0)
        box.pack_start(lbl, True, True, 0)
        mi.add(box)
        mi.set_sensitive(sensitive)
        if submenu is not None:
            mi.set_submenu(submenu)
        elif cb is not None:
            mi.connect("activate", lambda *_: cb())
        return mi

    def _set_icon_size(self, sz: int) -> None:
        self._positions.icon_size = sz
        self._positions.save()
        self._reload_items()

    def _set_sort(self, sort_by: str) -> None:
        self._positions.sort_by = sort_by
        self._positions.auto_arrange = True
        self._positions.save()
        self._reload_items()

    def _open_display_settings(self) -> None:
        for cmd in ("nos-display-settings", "lxrandr", "arandr", "xfce4-display-settings"):
            if shutil.which(cmd):
                subprocess.Popen([cmd], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
        if shutil.which("nos-control-center"):
            subprocess.Popen(["nos-control-center"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _show_desktop_menu(self, event: Gdk.EventButton) -> None:
        menu = Gtk.Menu()
        menu.get_style_context().add_class("nfile-desk-menu")

        # View submenu (matches modern dark-glass desktop menu)
        view_sub = Gtk.Menu()
        view_sub.get_style_context().add_class("nfile-desk-menu")
        for lbl, sz in (("Large icons", 64), ("Medium icons", 48), ("Small icons", 32)):
            mark = "●  " if self._positions.icon_size == sz else "    "
            view_sub.append(self._make_icon_mi(f"{mark}{lbl}", "view-grid-symbolic", lambda s=sz: self._set_icon_size(s)))
        view_sub.append(Gtk.SeparatorMenuItem())
        auto_mi = Gtk.CheckMenuItem(label="Auto arrange icons")
        auto_mi.set_active(self._positions.auto_arrange)
        auto_mi.connect("toggled", lambda w: (setattr(self._positions, "auto_arrange", w.get_active()), self._positions.save(), self._reload_items()))
        view_sub.append(auto_mi)
        snap_mi = Gtk.CheckMenuItem(label="Align icons to grid")
        snap_mi.set_active(self._positions.snap)
        snap_mi.connect("toggled", lambda w: (setattr(self._positions, "snap", w.get_active()), self._positions.save()))
        view_sub.append(snap_mi)
        show_mi = Gtk.CheckMenuItem(label="Show desktop icons")
        show_mi.set_active(self._positions.show_icons)
        show_mi.connect("toggled", lambda w: (setattr(self._positions, "show_icons", w.get_active()), self._positions.save(), self._reload_items()))
        view_sub.append(show_mi)
        view_sub.append(Gtk.SeparatorMenuItem())
        for tlabel, tattr in (
            ("Show My PC icon", "show_my_pc"),
            ("Show Trash icon", "show_trash"),
            ("Show Documents icon", "show_documents"),
            ("Show Home icon", "show_home"),
            ("Show mounted drives on desktop", "show_volumes"),
        ):
            tmi = Gtk.CheckMenuItem(label=tlabel)
            tmi.set_active(getattr(self._positions, tattr))
            tmi.connect("toggled", lambda w, a=tattr: (setattr(self._positions, a, w.get_active()), self._positions.save(), self._reload_items()))
            view_sub.append(tmi)
        menu.append(self._make_icon_mi("View", "view-grid-symbolic", submenu=view_sub))

        # Sort by submenu
        sort_sub = Gtk.Menu()
        sort_sub.get_style_context().add_class("nfile-desk-menu")
        for lbl, key in (("Name", "name"), ("Size", "size"), ("Item type", "type"), ("Date modified", "mtime")):
            mark = "●  " if self._positions.sort_by == key else "    "
            sort_sub.append(self._make_icon_mi(f"{mark}{lbl}", "view-sort-ascending-symbolic", lambda k=key: self._set_sort(k)))
        menu.append(self._make_icon_mi("Sort by", "view-sort-ascending-symbolic", submenu=sort_sub))

        menu.append(self._make_icon_mi("Refresh", "view-refresh-symbolic", lambda: (self._reload_wallpaper(), self._bg_area.queue_draw(), self._reload_items())))
        menu.append(self._make_icon_mi("Paste", "edit-paste-symbolic", self._paste_here, sensitive=self._clipboard.has_files()))

        menu.append(Gtk.SeparatorMenuItem())

        # New submenu
        new_sub = Gtk.Menu()
        new_sub.get_style_context().add_class("nfile-desk-menu")
        new_sub.append(self._make_icon_mi("Folder", "folder-new-symbolic", self._mkdir))
        new_sub.append(self._make_icon_mi("Text Document", "document-new-symbolic", self._mkfile))
        menu.append(self._make_icon_mi("New", "list-add-symbolic", submenu=new_sub))

        menu.append(Gtk.SeparatorMenuItem())
        menu.append(self._make_icon_mi("Display settings", "video-display-symbolic", self._open_display_settings))

        pers_sub = Gtk.Menu()
        pers_sub.get_style_context().add_class("nfile-desk-menu")
        pers_sub.append(self._make_icon_mi("Change wallpaper…", "preferences-desktop-wallpaper-symbolic", self._pick_wallpaper))
        if shutil.which("nos-dock-settings"):
            pers_sub.append(self._make_icon_mi("Desktop and Dock Settings…", "preferences-desktop-symbolic", lambda: subprocess.Popen(["nos-dock-settings"])))
        menu.append(self._make_icon_mi("Personalize", "preferences-desktop-appearance-symbolic", submenu=pers_sub))

        menu.append(Gtk.SeparatorMenuItem())
        menu.append(self._make_icon_mi("Open in Terminal", "utilities-terminal-symbolic", lambda: open_terminal_in(self._desktop_dir)))

        self._last_menu_time = int(event.time)
        menu.attach_to_widget(self, None)
        menu.show_all()
        menu.popup_at_pointer(event)

    def _add_mi(self, menu: Gtk.Menu, label: str, cb, sensitive: bool = True) -> None:
        mi = Gtk.MenuItem(label=label)
        mi.set_sensitive(sensitive)
        mi.connect("activate", lambda *_: cb())
        menu.append(mi)

    def _show_props(self, entry: FileEntry) -> None:
        dlg = PropertiesDialog(self, entry)
        dlg.run()
        dlg.destroy()

    def _mkdir(self) -> None:
        name = unique_dest_name(set(os.listdir(self._desktop_dir)), "New Folder")
        os.makedirs(os.path.join(self._desktop_dir, name), exist_ok=True)

    def _mkfile(self) -> None:
        name = unique_dest_name(set(os.listdir(self._desktop_dir)), "Untitled.txt")
        open(os.path.join(self._desktop_dir, name), "a", encoding="utf-8").close()

    def _on_key_press(self, _w, event: Gdk.EventKey) -> bool:
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        if ctrl and shift and event.keyval in (Gdk.KEY_2, Gdk.KEY_at):
            self._set_icon_size(64)
            return True
        if ctrl and shift and event.keyval in (Gdk.KEY_3, Gdk.KEY_numbersign):
            self._set_icon_size(48)
            return True
        if ctrl and shift and event.keyval in (Gdk.KEY_4, Gdk.KEY_dollar):
            self._set_icon_size(32)
            return True
        if event.keyval == Gdk.KEY_Delete:
            self._trash_selected()
            return True
        if event.keyval == Gdk.KEY_F2 and len(self._selected) == 1:
            k = next(iter(self._selected))
            if k in self._items:
                self._rename_item(self._items[k])
            return True
        if ctrl and event.keyval == Gdk.KEY_c:
            self._copy_selected(cut=False)
            return True
        if ctrl and event.keyval == Gdk.KEY_x:
            self._copy_selected(cut=True)
            return True
        if ctrl and event.keyval == Gdk.KEY_v:
            self._paste_here()
            return True
        if ctrl and event.keyval == Gdk.KEY_a:
            self._selected = set(self._items.keys())
            self._update_selection_styles()
            return True
        if event.keyval == Gdk.KEY_F5:
            self._reload_wallpaper()
            self._bg_area.queue_draw()
            self._reload_items()
            return True
        return False

    def _apply_wallpaper_path(self, path: str) -> None:
        if path and os.path.isfile(path):
            save_wallpaper_path(path)
            self._reload_wallpaper()
            self._bg_area.queue_draw()

    def _pick_wallpaper(self) -> None:
        dlg = Gtk.Dialog(
            title="Desktop Wallpaper",
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dlg.set_default_size(640, 440)
        dlg.set_border_width(12)
        dlg.get_style_context().add_class("nfile-root")

        content = dlg.get_content_area()
        content.set_spacing(10)

        hdr = Gtk.Label(label="Choose a wallpaper (click any image to apply immediately)", xalign=0)
        hdr.get_style_context().add_class("nfile-preview-meta")
        content.pack_start(hdr, False, False, 0)

        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_vexpand(True)

        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_max_children_per_line(4)
        flow.set_min_children_per_line(2)
        flow.set_column_spacing(10)
        flow.set_row_spacing(10)
        flow.set_border_width(6)

        exts = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
        candidates: List[str] = []
        skip_names = {"nos-boot-splash.png", "nos-grub.png"}
        for folder in ("/usr/share/backgrounds", os.path.expanduser("~/Pictures")):
            if not os.path.isdir(folder):
                continue
            try:
                for fn in sorted(os.listdir(folder), key=str.casefold):
                    if fn in skip_names or fn.startswith("."):
                        continue
                    if fn.lower().endswith(exts):
                        full = os.path.join(folder, fn)
                        if os.path.isfile(full):
                            candidates.append(full)
            except OSError:
                continue

        for path in candidates:
            btn = Gtk.Button()
            btn.get_style_context().add_class("nfile-tool")
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            card.set_border_width(4)
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 168, 102, False)
                card.pack_start(Gtk.Image.new_from_pixbuf(pb), False, False, 0)
            except Exception:
                img = Gtk.Image.new_from_icon_name("image-x-generic", Gtk.IconSize.DIALOG)
                img.set_size_request(168, 102)
                card.pack_start(img, False, False, 0)
            lbl_text = os.path.splitext(os.path.basename(path))[0].replace("nos-wallpaper-", "").replace("-", " ").title()
            lbl = Gtk.Label(label=lbl_text)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            lbl.set_max_width_chars(20)
            lbl.get_style_context().add_class("nfile-preview-meta")
            card.pack_start(lbl, False, False, 0)
            btn.add(card)
            btn.connect("clicked", lambda _b, p=path: self._apply_wallpaper_path(p))
            flow.add(btn)

        sc.add(flow)
        content.pack_start(sc, True, True, 0)

        browse_btn = Gtk.Button(label="Browse Custom Image…")
        browse_btn.get_style_context().add_class("nfile-tool")

        def _browse(_b) -> None:
            fc = Gtk.FileChooserDialog(
                title="Select Custom Wallpaper",
                parent=dlg,
                action=Gtk.FileChooserAction.OPEN,
            )
            fc.add_button("Cancel", Gtk.ResponseType.CANCEL)
            fc.add_button("Set Wallpaper", Gtk.ResponseType.OK)
            flt = Gtk.FileFilter()
            flt.set_name("Images")
            for pat in ("*.png", "*.jpg", "*.jpeg", "*.webp", "*.bmp"):
                flt.add_pattern(pat)
            fc.add_filter(flt)
            preview = Gtk.Image()
            fc.set_preview_widget(preview)

            def _update_prev(chooser) -> None:
                fn = chooser.get_preview_filename()
                ok = False
                if fn and os.path.isfile(fn):
                    try:
                        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(fn, 220, 160, True)
                        preview.set_from_pixbuf(pb)
                        ok = True
                    except Exception:
                        ok = False
                chooser.set_preview_widget_active(ok)

            fc.connect("update-preview", _update_prev)
            resp = fc.run()
            chosen = fc.get_filename()
            fc.destroy()
            if resp == Gtk.ResponseType.OK and chosen:
                self._apply_wallpaper_path(chosen)

        browse_btn.connect("clicked", _browse)
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        footer.pack_start(browse_btn, False, False, 0)
        done_btn = Gtk.Button(label="Done")
        done_btn.get_style_context().add_class("nfile-tool")
        done_btn.connect("clicked", lambda *_: dlg.response(Gtk.ResponseType.CLOSE))
        footer.pack_end(done_btn, False, False, 0)
        content.pack_start(footer, False, False, 0)

        dlg.show_all()
        dlg.run()
        dlg.destroy()

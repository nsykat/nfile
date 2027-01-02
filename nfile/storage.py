"""Windows-Explorer-style Drives overview, Disk Analyzer & Safe 1-Click Cleaner for nfile."""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk

from nfile.utils import format_size as fmt_size

_SKIP_TOP = {"/proc", "/sys", "/dev", "/run", "/tmp/.mount_"}

_NETWORK_FSTYPES = {
    "vboxsf",
    "cifs",
    "smb3",
    "smbfs",
    "nfs",
    "nfs4",
    "sshfs",
    "fuse.sshfs",
    "fuse.gvfsd-fuse",
    "fuse.rclone",
    "fuse.smb",
    "ftpfs",
    "curlftpfs",
    "davfs",
    "glusterfs",
    "ceph",
}


def _read_mount_fstypes() -> dict[str, str]:
    """Map normalized mount point -> filesystem type from /proc/mounts."""
    fs_map: dict[str, str] = {}
    try:
        with open("/proc/mounts", "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 3:
                    mp = parts[1].replace("\\040", " ").replace("\\011", "\t")
                    fs_map[os.path.abspath(mp)] = parts[2].lower()
    except OSError:
        pass
    return fs_map


def _classify_drive(name: str, mp: str, fstype: str) -> tuple[str, str]:
    """Return (category, icon_name) for a drive: 'local', 'removable', or 'network'."""
    if mp == "/":
        return "local", "drive-harddisk-symbolic"
    if (
        fstype in _NETWORK_FSTYPES
        or "/gvfs/" in mp
        or mp.endswith("/gvfs")
        or name.lower().startswith("sf_")
    ):
        return "network", "folder-remote-symbolic"
    if mp.startswith("/media/") or mp.startswith("/run/media/"):
        return "removable", "drive-removable-media-symbolic"
    return "local", "drive-harddisk-symbolic"


@dataclass
class DriveInfo:
    name: str
    mount_point: str
    total: int
    used: int
    free: int
    pct: float
    icon_name: str
    category: str = "local"  # "local" | "removable" | "network"
    fstype: str = ""


@dataclass
class CleanupItem:
    key: str
    label: str
    desc: str
    size_bytes: int
    needs_root: bool
    default_on: bool


def get_drives() -> List[DriveInfo]:
    """Return live mounted drives with statvfs usage stats (always includes /)."""
    drives: List[DriveInfo] = []
    seen: set[str] = set()
    fs_map = _read_mount_fstypes()

    def _add(name: str, mp: str) -> None:
        mp = os.path.abspath(mp)
        if mp in seen or not os.path.isdir(mp):
            return
        try:
            st = os.statvfs(mp)
            total = st.f_blocks * st.f_frsize
            free = st.f_bavail * st.f_frsize
            used = max(0, total - (st.f_bfree * st.f_frsize))
            if total <= 0:
                return
            fstype = fs_map.get(mp, "")
            category, icon = _classify_drive(name, mp, fstype)
            pct = min(100.0, (used / total) * 100.0)
            seen.add(mp)
            drives.append(
                DriveInfo(
                    name=name,
                    mount_point=mp,
                    total=total,
                    used=used,
                    free=free,
                    pct=pct,
                    icon_name=icon,
                    category=category,
                    fstype=fstype,
                )
            )
        except OSError:
            return

    _add("NOS (File System)", "/")
    try:
        for mount in Gio.VolumeMonitor.get().get_mounts():
            root = mount.get_root()
            mp = root.get_path()
            if mp:
                _add(mount.get_name() or os.path.basename(mp), mp)
    except Exception:
        pass
    return drives


def root_low_disk_info() -> Optional[Tuple[int, float]]:
    """Return (free_bytes, pct_used) if / is critically low (<10% or <1 GB free)."""
    for d in get_drives():
        if d.mount_point == "/":
            if d.pct >= 90.0 or d.free < 1024 * 1024 * 1024:
                return d.free, d.pct
    return None


def _dir_size(path: str, max_depth: int = 3, same_dev: Optional[int] = None) -> int:
    total = 0
    try:
        stack = [(path, 0)]
        while stack:
            cur, depth = stack.pop()
            try:
                with os.scandir(cur) as it:
                    for entry in it:
                        try:
                            if entry.is_symlink():
                                continue
                            st = entry.stat(follow_symlinks=False)
                            if same_dev is not None and st.st_dev != same_dev:
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                if depth < max_depth:
                                    stack.append((entry.path, depth + 1))
                            else:
                                total += st.st_size
                        except OSError:
                            continue
            except OSError:
                continue
    except OSError:
        pass
    return total


def scan_folder_sizes(root_path: str, limit: int = 16) -> List[Tuple[str, str, int]]:
    """Return top subfolders/files sorted largest -> smallest: [(name, full_path, bytes)]."""
    results: List[Tuple[str, str, int]] = []
    try:
        root_dev = os.stat(root_path).st_dev
    except OSError:
        root_dev = None

    try:
        with os.scandir(root_path) as it:
            for entry in it:
                full = entry.path
                if any(full == s or full.startswith(s) for s in _SKIP_TOP):
                    continue
                try:
                    if entry.is_symlink():
                        continue
                    st = entry.stat(follow_symlinks=False)
                    if root_dev is not None and st.st_dev != root_dev:
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        sz = _dir_size(full, max_depth=4, same_dev=root_dev)
                    else:
                        sz = st.st_size
                    if sz > 0:
                        results.append((entry.name, full, sz))
                except OSError:
                    continue
    except OSError:
        pass

    results.sort(key=lambda r: r[2], reverse=True)
    return results[:limit]


def _glob_size(pattern: str) -> int:
    total = 0
    for p in glob.glob(pattern):
        try:
            if os.path.isfile(p) and not os.path.islink(p):
                total += os.path.getsize(p)
        except OSError:
            pass
    return total


def get_cleanup_items() -> List[CleanupItem]:
    home = os.path.expanduser("~")
    apt_sz = _glob_size("/var/cache/apt/archives/*.deb")
    cache_sz = _dir_size(os.path.join(home, ".cache"), max_depth=4)
    trash_sz = _dir_size(os.path.join(home, ".local", "share", "Trash", "files"), max_depth=4)
    tmp_deb_sz = _glob_size("/tmp/*.deb")
    journal_sz = _dir_size("/var/log/journal", max_depth=3)
    return [
        CleanupItem("apt_clean", "APT Package Cache", "Downloaded .deb installer archives (/var/cache/apt/archives)", apt_sz, True, True),
        CleanupItem("apt_auto", "Unused Packages & Old Kernels", "Run `apt autoremove --purge` to remove unneeded packages", 0, True, True),
        CleanupItem("journal", "System Journal Logs", "Shrink systemd logs older than 20 MB", max(0, journal_sz - 20 * 1024 * 1024), True, True),
        CleanupItem("user_cache", "User App Cache (~/.cache)", "Temporary browser/app cache (safe to clear)", cache_sz, False, True),
        CleanupItem("tmp_deb", "Temp Installer Files (/tmp/*.deb)", "Leftover downloaded .deb files in /tmp", tmp_deb_sz, False, True),
        CleanupItem("trash", "Trash Bin", "Permanently delete items currently inside Trash", trash_sz, False, False),
    ]


def _bar_color(pct: float) -> str:
    if pct >= 90.0:
        return "#ef4444"
    if pct >= 75.0:
        return "#f59e0b"
    return "#38bdf8"


def _make_usage_bar_widget(pct: float) -> Gtk.DrawingArea:
    da = Gtk.DrawingArea()
    da.set_size_request(-1, 8)
    color_hex = _bar_color(pct)
    rgba = Gdk.RGBA()
    rgba.parse(color_hex)

    def _draw(w, cr):
        alloc = w.get_allocation()
        cr.set_source_rgba(0.12, 0.16, 0.26, 0.95)
        cr.rectangle(0, 0, alloc.width, alloc.height)
        cr.fill()
        fill_w = max(0.0, min(alloc.width, alloc.width * (pct / 100.0)))
        if fill_w > 0:
            cr.set_source_rgba(rgba.red, rgba.green, rgba.blue, 0.95)
            cr.rectangle(0, 0, fill_w, alloc.height)
            cr.fill()
        return False

    da.connect("draw", _draw)
    return da


class ThisPCView(Gtk.ScrolledWindow):
    """Inline Windows-Explorer-style 'This PC' view embedded directly inside nfile."""

    def __init__(
        self,
        on_open_folder: Callable[[str], None],
        on_open_storage_tab: Callable[[int, str], None],
    ) -> None:
        super().__init__()
        self._on_open_folder = on_open_folder
        self._on_open_storage_tab = on_open_storage_tab
        self._selected_key: Optional[str] = None
        self._selected_path: Optional[str] = None
        self._card_widgets: dict[str, Gtk.Widget] = {}
        self._drive_revealers: dict[str, Gtk.Revealer] = {}
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        css = Gtk.CssProvider()
        css.load_from_data(
            b"""
            .nfile-thispc-root {
                background-color: #0d1426;
                padding: 18px 22px;
            }
            .nfile-thispc-hdr {
                color: #94a3b8;
                font-size: 8.5pt;
                font-weight: 700;
                letter-spacing: 0.8px;
                margin-top: 8px;
                margin-bottom: 2px;
            }
            .nfile-pc-card {
                background-image: none;
                background-color: rgba(20, 29, 49, 0.82);
                border: 1px solid rgba(148, 163, 184, 0.18);
                border-radius: 12px;
                padding: 12px 14px;
                box-shadow: none;
            }
            .nfile-pc-card:hover {
                background-color: rgba(30, 44, 72, 0.92);
                border-color: rgba(56, 189, 248, 0.42);
            }
            .nfile-pc-card-selected {
                background-color: rgba(30, 52, 86, 0.96);
                border: 1px solid rgba(56, 189, 248, 0.78);
            }
            .nfile-pc-title { color: #f8fafc; font-weight: 600; font-size: 10pt; }
            .nfile-pc-sub { color: #94a3b8; font-size: 8.4pt; }
            .nfile-pc-act-row {
                margin-top: 8px;
            }
            .nfile-pc-mini {
                background-image: none;
                background-color: rgba(30, 41, 59, 0.90);
                border: 1px solid rgba(148, 163, 184, 0.24);
                border-radius: 7px;
                color: #cbd5e1;
                padding: 3px 10px;
                font-size: 8.2pt;
                font-weight: 600;
                box-shadow: none;
            }
            .nfile-pc-mini:hover {
                background-color: rgba(56, 189, 248, 0.24);
                border-color: rgba(56, 189, 248, 0.55);
                color: #ffffff;
            }
            .nfile-pc-mini-primary {
                background-color: rgba(56, 189, 248, 0.22);
                border-color: rgba(56, 189, 248, 0.55);
                color: #e0f2fe;
            }
            .nfile-pc-mini-primary:hover {
                background-color: rgba(56, 189, 248, 0.38);
                border-color: rgba(125, 211, 252, 0.85);
                color: #ffffff;
            }
            """
        )
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self._root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self._root.get_style_context().add_class("nfile-thispc-root")
        self.add(self._root)
        self.refresh()

    def _select_item(self, key: Optional[str], path: Optional[str] = None) -> None:
        self._selected_key = key
        self._selected_path = path
        for k, widget in self._card_widgets.items():
            ctx = widget.get_style_context()
            if k == key:
                ctx.add_class("nfile-pc-card-selected")
            else:
                ctx.remove_class("nfile-pc-card-selected")
        for k, rev in self._drive_revealers.items():
            rev.set_reveal_child(k == key)

    def _on_card_button_press(
        self,
        _widget: Gtk.Widget,
        event: Gdk.EventButton,
        key: str,
        path: str,
    ) -> bool:
        if event.button != 1:
            return False
        if event.type == Gdk.EventType._2BUTTON_PRESS:
            self._on_open_folder(path)
            return True
        self._select_item(key, path)
        return True

    def _build_drive_section(self, title: str, drives: List[DriveInfo]) -> None:
        if not drives:
            return
        d_hdr = Gtk.Label(label=title, xalign=0)
        d_hdr.get_style_context().add_class("nfile-thispc-hdr")
        self._root.pack_start(d_hdr, False, False, 0)

        d_grid = Gtk.FlowBox()
        d_grid.set_selection_mode(Gtk.SelectionMode.NONE)
        d_grid.set_max_children_per_line(3)
        d_grid.set_min_children_per_line(1)
        d_grid.set_column_spacing(12)
        d_grid.set_row_spacing(12)
        d_grid.set_homogeneous(True)

        for d in drives:
            key = f"drive:{d.mount_point}"
            ebox = Gtk.EventBox()
            ebox.set_visible_window(True)
            ebox.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
            ebox.connect("button-press-event", self._on_card_button_press, key, d.mount_point)

            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.get_style_context().add_class("nfile-pc-card")
            ebox.add(card)

            hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            img = Gtk.Image.new_from_icon_name(d.icon_name, Gtk.IconSize.DND)
            img.set_pixel_size(34)
            hdr.pack_start(img, False, False, 0)
            tbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t_lbl = Gtk.Label(label=d.name, xalign=0)
            t_lbl.get_style_context().add_class("nfile-pc-title")
            t_lbl.set_ellipsize(3)  # PANGO_ELLIPSIZE_END
            s_lbl = Gtk.Label(label=f"{fmt_size(d.free)} free of {fmt_size(d.total)} ({d.pct:.0f}%)", xalign=0)
            s_lbl.get_style_context().add_class("nfile-pc-sub")
            tbox.pack_start(t_lbl, False, False, 0)
            tbox.pack_start(s_lbl, False, False, 0)
            hdr.pack_start(tbox, True, True, 0)
            card.pack_start(hdr, False, False, 0)

            card.pack_start(_make_usage_bar_widget(d.pct), False, False, 0)

            # Action buttons revealed only when this drive card is selected (single-click)
            rev = Gtk.Revealer()
            rev.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
            rev.set_transition_duration(120)
            rev.set_reveal_child(key == self._selected_key)

            act = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            act.get_style_context().add_class("nfile-pc-act-row")
            b_op = Gtk.Button(label="Open")
            b_op.get_style_context().add_class("nfile-pc-mini")
            b_op.get_style_context().add_class("nfile-pc-mini-primary")
            b_op.connect("clicked", lambda _b, mp=d.mount_point: self._on_open_folder(mp))
            b_an = Gtk.Button(label="Analyze")
            b_an.get_style_context().add_class("nfile-pc-mini")
            b_an.connect("clicked", lambda _b, mp=d.mount_point: self._on_open_storage_tab(1, mp))
            act.pack_start(b_op, False, False, 0)
            act.pack_start(b_an, False, False, 0)
            if d.mount_point == "/":
                b_cl = Gtk.Button(label="Clean Up")
                b_cl.get_style_context().add_class("nfile-pc-mini")
                b_cl.connect("clicked", lambda _b, mp=d.mount_point: self._on_open_storage_tab(2, mp))
                act.pack_start(b_cl, False, False, 0)
            rev.add(act)
            card.pack_start(rev, False, False, 0)

            self._card_widgets[key] = card
            self._drive_revealers[key] = rev
            if key == self._selected_key:
                card.get_style_context().add_class("nfile-pc-card-selected")

            d_grid.add(ebox)

        self._root.pack_start(d_grid, False, False, 0)

    def refresh(self) -> None:
        self._card_widgets.clear()
        self._drive_revealers.clear()
        for ch in self._root.get_children():
            self._root.remove(ch)

        # Section 1: Quick Folders (single-click select, double-click open)
        home = os.path.expanduser("~")
        folders = [
            ("Desktop", "user-desktop-symbolic", GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP) or os.path.join(home, "Desktop")),
            ("Documents", "folder-documents-symbolic", GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOCUMENTS) or os.path.join(home, "Documents")),
            ("Downloads", "folder-download-symbolic", GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or os.path.join(home, "Downloads")),
            ("Pictures", "folder-pictures-symbolic", GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES) or os.path.join(home, "Pictures")),
            ("Videos", "folder-videos-symbolic", GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_VIDEOS) or os.path.join(home, "Videos")),
            ("Music", "folder-music-symbolic", GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_MUSIC) or os.path.join(home, "Music")),
        ]
        f_hdr = Gtk.Label(label="FOLDERS", xalign=0)
        f_hdr.get_style_context().add_class("nfile-thispc-hdr")
        self._root.pack_start(f_hdr, False, False, 0)

        f_grid = Gtk.FlowBox()
        f_grid.set_selection_mode(Gtk.SelectionMode.NONE)
        f_grid.set_max_children_per_line(3)
        f_grid.set_min_children_per_line(2)
        f_grid.set_column_spacing(12)
        f_grid.set_row_spacing(10)
        f_grid.set_homogeneous(True)
        for label, icon, path in folders:
            if not os.path.isdir(path):
                continue
            key = f"folder:{path}"
            ebox = Gtk.EventBox()
            ebox.set_visible_window(True)
            ebox.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
            ebox.connect("button-press-event", self._on_card_button_press, key, path)

            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            card.get_style_context().add_class("nfile-pc-card")
            img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.LARGE_TOOLBAR)
            card.pack_start(img, False, False, 0)
            lbl = Gtk.Label(label=label, xalign=0)
            lbl.get_style_context().add_class("nfile-pc-title")
            card.pack_start(lbl, True, True, 0)
            ebox.add(card)

            self._card_widgets[key] = card
            if key == self._selected_key:
                card.get_style_context().add_class("nfile-pc-card-selected")

            f_grid.add(ebox)
        self._root.pack_start(f_grid, False, False, 0)

        # Categorized drives: Local, Removable (if present), Network & Shared (if present)
        all_drives = get_drives()
        local_drives = [d for d in all_drives if d.category == "local"]
        removable_drives = [d for d in all_drives if d.category == "removable"]
        network_drives = [d for d in all_drives if d.category == "network"]

        self._build_drive_section("DEVICES AND DRIVES", local_drives)
        self._build_drive_section("REMOVABLE DRIVES", removable_drives)
        self._build_drive_section("NETWORK & SHARED LOCATIONS", network_drives)

        self._root.show_all()


class StorageDialog(Gtk.Dialog):
    """Dark frosted-glass This PC / Drives, Disk Analyzer & Safe Cleaner."""

    def __init__(
        self,
        parent: Gtk.Window,
        on_open_folder: Callable[[str], None],
        initial_tab: int = 0,
        initial_scan_path: Optional[str] = None,
        on_cleaned: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(
            title="This PC — Storage, Analyzer & Cleanup",
            transient_for=parent,
            flags=Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        self._on_open_folder = on_open_folder
        self._on_cleaned = on_cleaned
        self._scan_path = initial_scan_path or os.path.expanduser("~")
        self._clean_checks: dict[str, Gtk.CheckButton] = {}
        self._clean_items: List[CleanupItem] = []

        self.set_default_size(680, 500)
        self.set_border_width(10)
        self.get_style_context().add_class("nfile-root")

        css = Gtk.CssProvider()
        css.load_from_data(
            b"""
            .nfile-disk-card {
                background-color: rgba(17, 24, 39, 0.88);
                border: 1px solid rgba(148, 163, 184, 0.22);
                border-radius: 12px;
                padding: 12px 14px;
            }
            .nfile-disk-title { color: #f8fafc; font-weight: 700; font-size: 10.5pt; }
            .nfile-disk-sub { color: #94a3b8; font-size: 8.8pt; }
            .nfile-bar-bg {
                background-color: rgba(30, 41, 59, 0.90);
                border-radius: 6px;
                min-height: 10px;
            }
            """
        )
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self._nb = Gtk.Notebook()
        self._nb.append_page(self._build_drives_tab(), Gtk.Label(label="Drives"))
        self._nb.append_page(self._build_analyzer_tab(), Gtk.Label(label="Analyzer"))
        self._nb.append_page(self._build_cleaner_tab(), Gtk.Label(label="Clean Up"))
        self.get_content_area().pack_start(self._nb, True, True, 0)

        done = self.add_button("Close", Gtk.ResponseType.CLOSE)
        done.connect("clicked", lambda *_: self.destroy())
        self.show_all()
        self._nb.set_current_page(initial_tab)
        if initial_tab == 1:
            self._start_scan(self._scan_path)

    def _make_usage_bar(self, pct: float) -> Gtk.DrawingArea:
        da = Gtk.DrawingArea()
        da.set_size_request(-1, 10)
        color_hex = _bar_color(pct)
        rgba = Gdk.RGBA()
        rgba.parse(color_hex)

        def _draw(w, cr):
            alloc = w.get_allocation()
            r = 5.0
            cr.set_source_rgba(0.12, 0.16, 0.24, 0.95)
            cr.rectangle(0, 0, alloc.width, alloc.height)
            cr.fill()
            fill_w = max(0.0, min(alloc.width, alloc.width * (pct / 100.0)))
            if fill_w > 0:
                cr.set_source_rgba(rgba.red, rgba.green, rgba.blue, 0.95)
                cr.rectangle(0, 0, fill_w, alloc.height)
                cr.fill()
            return False

        da.connect("draw", _draw)
        return da

    # ---------- Tab 1: Drives Overview (Windows "This PC" style) ----------
    def _build_drives_tab(self) -> Gtk.Widget:
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._drives_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self._drives_box.set_border_width(12)
        sw.add(self._drives_box)
        self._populate_drives()
        return sw

    def _populate_drives(self) -> None:
        for ch in self._drives_box.get_children():
            self._drives_box.remove(ch)
        for d in get_drives():
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.get_style_context().add_class("nfile-disk-card")

            hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            img = Gtk.Image.new_from_icon_name(d.icon_name, Gtk.IconSize.LARGE_TOOLBAR)
            hdr.pack_start(img, False, False, 0)
            tbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t_lbl = Gtk.Label(label=f"{d.name}  ({d.mount_point})", xalign=0)
            t_lbl.get_style_context().add_class("nfile-disk-title")
            s_lbl = Gtk.Label(
                label=f"{fmt_size(d.free)} free of {fmt_size(d.total)}   •   {fmt_size(d.used)} used ({d.pct:.0f}%)",
                xalign=0,
            )
            s_lbl.get_style_context().add_class("nfile-disk-sub")
            tbox.pack_start(t_lbl, False, False, 0)
            tbox.pack_start(s_lbl, False, False, 0)
            hdr.pack_start(tbox, True, True, 0)
            card.pack_start(hdr, False, False, 0)

            card.pack_start(self._make_usage_bar(d.pct), False, False, 0)

            btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            b_open = Gtk.Button(label="Open in nfile")
            b_open.connect("clicked", lambda _b, mp=d.mount_point: (self._on_open_folder(mp), self.destroy()))
            b_ana = Gtk.Button(label="Analyze")
            b_ana.connect("clicked", lambda _b, mp=d.mount_point: (self._nb.set_current_page(1), self._start_scan(mp)))
            b_cln = Gtk.Button(label="Clean Up")
            b_cln.connect("clicked", lambda _b: self._nb.set_current_page(2))
            btn_row.pack_start(b_open, False, False, 0)
            btn_row.pack_start(b_ana, False, False, 0)
            if d.mount_point == "/":
                btn_row.pack_start(b_cln, False, False, 0)
            card.pack_start(btn_row, False, False, 0)
            self._drives_box.pack_start(card, False, False, 0)
        self._drives_box.show_all()

    # ---------- Tab 2: Disk Analyzer ----------
    def _build_analyzer_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(12)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._ana_path_lbl = Gtk.Label(label=self._scan_path, xalign=0)
        self._ana_path_lbl.get_style_context().add_class("nfile-disk-title")
        top.pack_start(self._ana_path_lbl, True, True, 0)
        b_home = Gtk.Button(label="Scan Home")
        b_home.connect("clicked", lambda *_: self._start_scan(os.path.expanduser("~")))
        b_root = Gtk.Button(label="Scan /")
        b_root.connect("clicked", lambda *_: self._start_scan("/"))
        top.pack_end(b_root, False, False, 0)
        top.pack_end(b_home, False, False, 0)
        box.pack_start(top, False, False, 0)

        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._ana_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sw.add(self._ana_box)
        box.pack_start(sw, True, True, 0)
        return box

    def _start_scan(self, path: str) -> None:
        self._scan_path = path
        self._ana_path_lbl.set_text(f"Scanning {path}…")
        for ch in self._ana_box.get_children():
            self._ana_box.remove(ch)
        self._ana_box.pack_start(Gtk.Label(label="Analyzing folder sizes…"), False, False, 16)
        self._ana_box.show_all()

        def _worker() -> None:
            rows = scan_folder_sizes(path, limit=18)
            GLib.idle_add(self._render_scan, path, rows)

        threading.Thread(target=_worker, daemon=True).start()

    def _render_scan(self, path: str, rows: List[Tuple[str, str, int]]) -> bool:
        self._ana_path_lbl.set_text(path)
        for ch in self._ana_box.get_children():
            self._ana_box.remove(ch)
        if not rows:
            self._ana_box.pack_start(Gtk.Label(label="No accessible items found."), False, False, 16)
            self._ana_box.show_all()
            return False
        total = max(1, sum(r[2] for r in rows))
        for name, full, sz in rows:
            pct = (sz / total) * 100.0
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            card.get_style_context().add_class("nfile-disk-card")
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            is_dir = os.path.isdir(full)
            row.pack_start(Gtk.Image.new_from_icon_name("folder-symbolic" if is_dir else "text-x-generic-symbolic", Gtk.IconSize.MENU), False, False, 0)
            lbl = Gtk.Label(label=name, xalign=0)
            lbl.get_style_context().add_class("nfile-disk-title")
            row.pack_start(lbl, True, True, 0)
            sz_lbl = Gtk.Label(label=f"{fmt_size(sz)}  ({pct:.0f}%)", xalign=1)
            sz_lbl.get_style_context().add_class("nfile-disk-sub")
            row.pack_end(sz_lbl, False, False, 0)
            if is_dir:
                b_in = Gtk.Button(label="Drill In")
                b_in.connect("clicked", lambda _b, p=full: self._start_scan(p))
                row.pack_end(b_in, False, False, 0)
                b_op = Gtk.Button(label="Open")
                b_op.connect("clicked", lambda _b, p=full: (self._on_open_folder(p), self.destroy()))
                row.pack_end(b_op, False, False, 0)
            card.pack_start(row, False, False, 0)
            card.pack_start(self._make_usage_bar(pct), False, False, 0)
            self._ana_box.pack_start(card, False, False, 0)
        self._ana_box.show_all()
        return False

    # ---------- Tab 3: Safe 1-Click Disk Cleaner ----------
    def _build_cleaner_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(12)

        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._clean_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sw.add(self._clean_box)
        box.pack_start(sw, True, True, 0)

        foot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._clean_status = Gtk.Label(label="", xalign=0)
        self._clean_status.get_style_context().add_class("nfile-disk-title")
        foot.pack_start(self._clean_status, True, True, 0)
        self._clean_btn = Gtk.Button(label="Clean Selected")
        self._clean_btn.get_style_context().add_class("suggested-action")
        self._clean_btn.connect("clicked", self._on_run_clean)
        foot.pack_end(self._clean_btn, False, False, 0)
        box.pack_start(foot, False, False, 0)

        self._populate_cleanup()
        return box

    def _populate_cleanup(self) -> None:
        for ch in self._clean_box.get_children():
            self._clean_box.remove(ch)
        self._clean_checks.clear()
        self._clean_items = get_cleanup_items()
        for it in self._clean_items:
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            card.get_style_context().add_class("nfile-disk-card")
            chk = Gtk.CheckButton()
            chk.set_active(it.default_on)
            chk.connect("toggled", lambda *_: self._update_clean_total())
            self._clean_checks[it.key] = chk
            card.pack_start(chk, False, False, 0)
            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t = Gtk.Label(label=it.label, xalign=0)
            t.get_style_context().add_class("nfile-disk-title")
            d = Gtk.Label(label=it.desc, xalign=0)
            d.get_style_context().add_class("nfile-disk-sub")
            info.pack_start(t, False, False, 0)
            info.pack_start(d, False, False, 0)
            card.pack_start(info, True, True, 0)
            sz_txt = fmt_size(it.size_bytes) if it.size_bytes > 0 else "Auto"
            sz_l = Gtk.Label(label=sz_txt, xalign=1)
            sz_l.get_style_context().add_class("nfile-disk-sub")
            card.pack_end(sz_l, False, False, 0)
            self._clean_box.pack_start(card, False, False, 0)
        self._clean_box.show_all()
        self._update_clean_total()

    def _update_clean_total(self) -> None:
        total = sum(
            it.size_bytes
            for it in self._clean_items
            if self._clean_checks.get(it.key) and self._clean_checks[it.key].get_active()
        )
        self._clean_status.set_text(f"Estimated to free: {fmt_size(total)} (+ unused packages)")

    def _on_run_clean(self, *_args) -> None:
        selected = {k for k, chk in self._clean_checks.items() if chk.get_active()}
        if not selected:
            return
        self._clean_btn.set_sensitive(False)
        self._clean_status.set_text("Cleaning selected items…")

        def _worker() -> None:
            home = os.path.expanduser("~")
            if "user_cache" in selected:
                cdir = os.path.join(home, ".cache")
                if os.path.isdir(cdir):
                    for n in os.listdir(cdir):
                        p = os.path.join(cdir, n)
                        try:
                            shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
                        except OSError:
                            pass
            if "tmp_deb" in selected:
                for p in glob.glob("/tmp/*.deb"):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
            if "trash" in selected:
                for sub in ("files", "info"):
                    td = os.path.join(home, ".local", "share", "Trash", sub)
                    if os.path.isdir(td):
                        for n in os.listdir(td):
                            p = os.path.join(td, n)
                            try:
                                shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
                            except OSError:
                                pass

            root_cmds: List[str] = []
            if "apt_clean" in selected:
                root_cmds.append("apt-get clean")
            if "apt_auto" in selected:
                root_cmds.append("apt-get autoremove -y --purge")
            if "journal" in selected:
                root_cmds.append("journalctl --vacuum-size=20M")
            if root_cmds:
                shell_cmd = " && ".join(root_cmds)
                if os.path.isfile("/usr/local/bin/nos-auth-dialog") and os.access("/usr/local/bin/nos-auth-dialog", os.X_OK):
                    subprocess.call(
                        [
                            "/usr/local/bin/nos-auth-dialog",
                            "--title", "Disk Cleanup",
                            "--message", "Enter your password to clean selected system caches.",
                            "--exec", "--", "/bin/sh", "-c", shell_cmd,
                        ],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                else:
                    subprocess.call(["pkexec", "/bin/sh", "-c", shell_cmd], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

            GLib.idle_add(self._finish_clean)

        threading.Thread(target=_worker, daemon=True).start()

    def _finish_clean(self) -> bool:
        self._clean_btn.set_sensitive(True)
        self._populate_drives()
        self._populate_cleanup()
        self._clean_status.set_text("Cleanup complete!")
        if self._on_cleaned is not None:
            self._on_cleaned()
        return False

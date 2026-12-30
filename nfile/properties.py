"""Properties dialog (General, Permissions & on-demand MD5/SHA-1/SHA-256 Checksums)."""
from __future__ import annotations

import hashlib
import os
import stat
import threading
from typing import Tuple

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk

from nfile.model import FileEntry
from nfile.utils import format_mtime, format_size
from nfile.views import load_entry_icon


def compute_checksums(path: str) -> Tuple[str, str, str]:
    """Compute (md5, sha1, sha256) hex digests for a file."""
    md5 = hashlib.md5()
    sha1 = hashlib.sha1()
    sha256 = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            md5.update(chunk)
            sha1.update(chunk)
            sha256.update(chunk)
    return md5.hexdigest(), sha1.hexdigest(), sha256.hexdigest()


def _folder_size_and_count(path: str, cancel: threading.Event) -> Tuple[int, int]:
    total_bytes = 0
    total_items = 0
    for root, dirs, files in os.walk(path):
        if cancel.is_set():
            break
        total_items += len(dirs) + len(files)
        for fn in files:
            try:
                total_bytes += os.path.getsize(os.path.join(root, fn))
            except OSError:
                pass
    return total_bytes, total_items


def _copy_to_clipboard(text: str) -> None:
    clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    clip.set_text(text, -1)
    clip.store()


class PropertiesDialog(Gtk.Dialog):
    def __init__(self, parent: Gtk.Window, entry: FileEntry) -> None:
        super().__init__(
            title=f"{entry.display_name} — Properties",
            transient_for=parent,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        self.entry = entry
        self._cancel = threading.Event()
        self.set_default_size(460, 420)
        self.set_border_width(12)
        self.get_style_context().add_class("nfile-root")

        nb = Gtk.Notebook()
        nb.get_style_context().add_class("nfile-tabs")
        nb.append_page(self._build_general(), Gtk.Label(label="General"))
        if not entry.is_dir and entry.content_type:
            nb.append_page(self._build_open_with(), Gtk.Label(label="Open With"))
        if entry.path and os.path.exists(entry.path):
            nb.append_page(self._build_permissions(), Gtk.Label(label="Permissions"))
            if not entry.is_dir:
                nb.append_page(self._build_checksums(), Gtk.Label(label="Checksums"))

        self.get_content_area().pack_start(nb, True, True, 0)
        close_btn = self.add_button("Close", Gtk.ResponseType.CLOSE)
        close_btn.get_style_context().add_class("nfile-tool")
        self.connect("destroy", lambda *_: self._cancel.set())
        self.show_all()

    def _build_general(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_border_width(14)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        top.pack_start(Gtk.Image.new_from_pixbuf(load_entry_icon(self.entry, 56)), False, False, 0)
        name_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        nl = Gtk.Label(label=self.entry.display_name, xalign=0)
        nl.set_line_wrap(True)
        nl.get_style_context().add_class("nfile-preview-name")
        tl = Gtk.Label(label=self.entry.type_desc, xalign=0)
        tl.get_style_context().add_class("nfile-preview-meta")
        name_box.pack_start(nl, False, False, 0)
        name_box.pack_start(tl, False, False, 0)
        top.pack_start(name_box, True, True, 0)
        box.pack_start(top, False, False, 0)

        box.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 2)

        grid = Gtk.Grid(column_spacing=14, row_spacing=8)
        location = os.path.dirname(self.entry.path) if self.entry.path else self.entry.uri
        self._size_lbl = Gtk.Label(
            label="Calculating…" if (self.entry.is_dir and self.entry.path) else self.entry.size_text,
            xalign=0,
        )
        self._size_lbl.set_selectable(True)

        rows = [
            ("Location:", Gtk.Label(label=location, xalign=0)),
            ("Size:", self._size_lbl),
            ("Modified:", Gtk.Label(label=format_mtime(self.entry.mtime), xalign=0)),
            ("MIME Type:", Gtk.Label(label=self.entry.content_type or "—", xalign=0)),
        ]
        for idx, (k, widget) in enumerate(rows):
            kl = Gtk.Label(label=k, xalign=0)
            kl.get_style_context().add_class("nfile-preview-key")
            if isinstance(widget, Gtk.Label):
                widget.set_selectable(True)
                widget.set_line_wrap(True)
            grid.attach(kl, 0, idx, 1, 1)
            grid.attach(widget, 1, idx, 1, 1)
        box.pack_start(grid, False, False, 0)

        if self.entry.is_dir and self.entry.path:
            def _calc() -> None:
                sz, cnt = _folder_size_and_count(self.entry.path, self._cancel)
                if not self._cancel.is_set():
                    GLib.idle_add(
                        self._size_lbl.set_text,
                        f"{format_size(sz)}  ({cnt} item{'s' if cnt != 1 else ''})",
                    )

            threading.Thread(target=_calc, daemon=True).start()
        return box

    def _build_open_with(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_border_width(14)

        ctype = self.entry.content_type or ""
        cur_default = Gio.AppInfo.get_default_for_type(ctype, False)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_k = Gtk.Label(label="Default for this type:", xalign=0)
        lbl_k.get_style_context().add_class("nfile-preview-key")
        cur_lbl = Gtk.Label(
            label=cur_default.get_display_name() if cur_default else "None set",
            xalign=0,
        )
        cur_lbl.get_style_context().add_class("nfile-preview-meta")
        top.pack_start(lbl_k, False, False, 0)
        top.pack_start(cur_lbl, True, True, 0)
        box.pack_start(top, False, False, 0)

        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_vexpand(True)

        lb = Gtk.ListBox()
        lb.set_selection_mode(Gtk.SelectionMode.SINGLE)
        lb.get_style_context().add_class("nfile-sidebar")

        seen_ids: set[str] = set()
        rows_app: dict[Gtk.ListBoxRow, Gio.AppInfo] = {}

        def _add_app(app: Gio.AppInfo) -> None:
            aid = app.get_id() or app.get_display_name()
            if aid in seen_ids or not app.should_show():
                return
            seen_ids.add(aid)
            row = Gtk.ListBoxRow()
            rb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            gicon = app.get_icon()
            if gicon is not None:
                img = Gtk.Image.new_from_gicon(gicon, Gtk.IconSize.MENU)
            else:
                img = Gtk.Image.new_from_icon_name("application-x-executable", Gtk.IconSize.MENU)
            rb.pack_start(img, False, False, 0)
            rb.pack_start(Gtk.Label(label=app.get_display_name(), xalign=0), True, True, 0)
            row.add(rb)
            rows_app[row] = app
            lb.add(row)
            if cur_default is not None and aid == (cur_default.get_id() or cur_default.get_display_name()):
                lb.select_row(row)

        for app in Gio.AppInfo.get_all_for_type(ctype):
            _add_app(app)
        for app in sorted(Gio.AppInfo.get_all(), key=lambda a: a.get_display_name().casefold()):
            _add_app(app)

        sc.add(lb)
        box.pack_start(sc, True, True, 0)

        status_lbl = Gtk.Label(label=f"MIME type: {ctype}", xalign=0)
        status_lbl.get_style_context().add_class("nfile-preview-key")
        box.pack_start(status_lbl, False, False, 0)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        set_btn = Gtk.Button(label="Set as Default")
        set_btn.get_style_context().add_class("nfile-tool")

        def _set_default(_b) -> None:
            sel = lb.get_selected_row()
            app = rows_app.get(sel) if sel is not None else None
            if app is None:
                status_lbl.set_text("Select an application first.")
                return
            try:
                app.set_as_default_for_type(ctype)
                cur_lbl.set_text(app.get_display_name())
                status_lbl.set_text(f"Default set to {app.get_display_name()}.")
            except GLib.Error as err:
                status_lbl.set_text(f"Error: {err.message}")

        set_btn.connect("clicked", _set_default)
        btn_row.pack_end(set_btn, False, False, 0)

        open_btn = Gtk.Button(label="Open Now")
        open_btn.get_style_context().add_class("nfile-tool")

        def _open_now(_b) -> None:
            sel = lb.get_selected_row()
            app = rows_app.get(sel) if sel is not None else None
            if app is not None:
                try:
                    app.launch_uris([self.entry.uri], None)
                except GLib.Error as err:
                    status_lbl.set_text(f"Error: {err.message}")

        open_btn.connect("clicked", _open_now)
        btn_row.pack_end(open_btn, False, False, 0)
        box.pack_start(btn_row, False, False, 0)
        return box

    def _build_permissions(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_border_width(14)

        mode = stat.S_IMODE(os.stat(self.entry.path).st_mode)
        grid = Gtk.Grid(column_spacing=18, row_spacing=8)
        for col, title in enumerate(("Read", "Write", "Execute"), start=1):
            grid.attach(Gtk.Label(label=title), col, 0, 1, 1)

        bits = [
            ("Owner", (stat.S_IRUSR, stat.S_IWUSR, stat.S_IXUSR)),
            ("Group", (stat.S_IRGRP, stat.S_IWGRP, stat.S_IXGRP)),
            ("Others", (stat.S_IROTH, stat.S_IWOTH, stat.S_IXOTH)),
        ]
        checks = []
        for row_idx, (who, mask_tuple) in enumerate(bits, start=1):
            grid.attach(Gtk.Label(label=who, xalign=0), 0, row_idx, 1, 1)
            for col_idx, bit in enumerate(mask_tuple, start=1):
                cb = Gtk.CheckButton()
                cb.set_active(bool(mode & bit))
                grid.attach(cb, col_idx, row_idx, 1, 1)
                checks.append((bit, cb))
        box.pack_start(grid, False, False, 0)

        status_lbl = Gtk.Label(label=f"Octal mode: {oct(mode)}", xalign=0)
        status_lbl.get_style_context().add_class("nfile-preview-meta")
        box.pack_start(status_lbl, False, False, 4)

        apply_btn = Gtk.Button(label="Apply Permissions")
        apply_btn.get_style_context().add_class("nfile-tool")

        def _apply(_b) -> None:
            new_mode = 0
            for bit, cb in checks:
                if cb.get_active():
                    new_mode |= bit
            try:
                os.chmod(self.entry.path, new_mode)
                status_lbl.set_text(f"Updated mode to {oct(new_mode)}.")
            except OSError as err:
                status_lbl.set_text(f"Error: {err}")

        apply_btn.connect("clicked", _apply)
        box.pack_start(apply_btn, False, False, 0)
        return box

    def _build_checksums(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_border_width(14)

        entries = {}
        grid = Gtk.Grid(column_spacing=8, row_spacing=8)
        for idx, alg in enumerate(("MD5", "SHA-1", "SHA-256")):
            kl = Gtk.Label(label=f"{alg}:", xalign=0)
            kl.get_style_context().add_class("nfile-preview-key")
            val = Gtk.Entry()
            val.set_editable(False)
            val.set_hexpand(True)
            val.get_style_context().add_class("nfile-entry")
            copy_b = Gtk.Button(label="Copy")
            copy_b.get_style_context().add_class("nfile-tool")
            copy_b.connect("clicked", lambda _b, e=val: _copy_to_clipboard(e.get_text()))
            grid.attach(kl, 0, idx, 1, 1)
            grid.attach(val, 1, idx, 1, 1)
            grid.attach(copy_b, 2, idx, 1, 1)
            entries[alg] = val
        box.pack_start(grid, False, False, 0)

        calc_btn = Gtk.Button(label="Calculate Checksums")
        calc_btn.get_style_context().add_class("nfile-tool")
        status = Gtk.Label(label="Click to compute MD5, SHA-1, and SHA-256 hashes.", xalign=0)
        status.get_style_context().add_class("nfile-preview-meta")

        def _start(_b) -> None:
            calc_btn.set_sensitive(False)
            status.set_text("Calculating…")

            def _worker() -> None:
                try:
                    m, s1, s256 = compute_checksums(self.entry.path)
                    if not self._cancel.is_set():
                        GLib.idle_add(_done, m, s1, s256, None)
                except OSError as err:
                    GLib.idle_add(_done, "", "", "", str(err))

            def _done(m: str, s1: str, s256: str, err) -> bool:
                calc_btn.set_sensitive(True)
                if err:
                    status.set_text(f"Error: {err}")
                else:
                    entries["MD5"].set_text(m)
                    entries["SHA-1"].set_text(s1)
                    entries["SHA-256"].set_text(s256)
                    status.set_text("Done.")
                return False

            threading.Thread(target=_worker, daemon=True).start()

        calc_btn.connect("clicked", _start)
        box.pack_start(calc_btn, False, False, 0)
        box.pack_start(status, False, False, 0)
        return box

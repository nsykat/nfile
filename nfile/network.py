"""Connect to Server dialog for SMB, SFTP, FTP, and WebDAV shares via GVFS."""
from __future__ import annotations

import os
from typing import Callable

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk


class ConnectServerDialog(Gtk.Dialog):
    def __init__(
        self,
        parent: Gtk.Window,
        on_connected: Callable[[str], None],
        on_bookmark_added: Callable[[], None],
    ) -> None:
        super().__init__(
            title="Connect to Server",
            transient_for=parent,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        self._on_connected = on_connected
        self._on_bookmark_added = on_bookmark_added
        self.set_default_size(460, -1)
        self.set_border_width(12)

        box = self.get_content_area()
        box.set_spacing(8)

        box.pack_start(Gtk.Label(label="Server address (smb://, sftp://, ftp://, dav://):", xalign=0), False, False, 0)
        self._entry = Gtk.Entry()
        self._entry.get_style_context().add_class("nfile-entry")
        self._entry.set_placeholder_text("smb://192.168.1.10/share  or  sftp://user@host/path")
        self._entry.set_activates_default(True)
        box.pack_start(self._entry, False, False, 0)

        self._bm_chk = Gtk.CheckButton(label="Save to sidebar Bookmarks")
        self._bm_chk.set_active(True)
        box.pack_start(self._bm_chk, False, False, 2)

        self._status = Gtk.Label(label="", xalign=0)
        self._status.set_line_wrap(True)
        self._status.get_style_context().add_class("nfile-preview-meta")
        box.pack_start(self._status, False, False, 0)

        self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        self._connect_btn = self.add_button("Connect", Gtk.ResponseType.OK)
        self.set_default_response(Gtk.ResponseType.OK)
        self.connect("response", self._on_response)
        self.show_all()

    def _on_response(self, _dlg, resp: int) -> None:
        if resp != Gtk.ResponseType.OK:
            self.destroy()
            return
        uri = self._entry.get_text().strip()
        if not uri or "://" not in uri:
            self._status.set_text("Please enter a valid URI (for example smb://server/share).")
            return
        self._connect_btn.set_sensitive(False)
        self._status.set_text("Connecting…")
        gfile = Gio.File.new_for_uri(uri)
        op = Gtk.MountOperation.new(self)
        gfile.mount_enclosing_volume(Gio.MountMountFlags.NONE, op, None, self._on_mount_done, uri)

    def _on_mount_done(self, gfile: Gio.File, res: Gio.AsyncResult, uri: str) -> None:
        self._connect_btn.set_sensitive(True)
        try:
            gfile.mount_enclosing_volume_finish(res)
        except GLib.Error as err:
            if not err.matches(Gio.io_error_quark(), Gio.IOErrorEnum.ALREADY_MOUNTED):
                self._status.set_text(f"Connection failed: {err.message}")
                return
        if self._bm_chk.get_active():
            self._save_bookmark(uri)
        self._on_connected(uri)
        self.destroy()

    def _save_bookmark(self, uri: str) -> None:
        bfile = os.path.expanduser("~/.config/gtk-3.0/bookmarks")
        os.makedirs(os.path.dirname(bfile), exist_ok=True)
        existing = ""
        if os.path.isfile(bfile):
            with open(bfile, "r", encoding="utf-8") as fh:
                existing = fh.read()
        if uri not in existing:
            label = uri.split("://", 1)[1].rstrip("/")
            with open(bfile, "a", encoding="utf-8") as fh:
                fh.write(f"{uri} {label}\n")
            self._on_bookmark_added()

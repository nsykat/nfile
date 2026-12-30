"""Async GIO folder model with live monitoring, natural sorting, and filtering."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable, List, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib

from nfile.utils import format_mode, format_mtime, format_size, natural_sort_key

FOLDER_ATTRS = ",".join((
    Gio.FILE_ATTRIBUTE_STANDARD_NAME,
    Gio.FILE_ATTRIBUTE_STANDARD_DISPLAY_NAME,
    Gio.FILE_ATTRIBUTE_STANDARD_TYPE,
    Gio.FILE_ATTRIBUTE_STANDARD_SIZE,
    Gio.FILE_ATTRIBUTE_STANDARD_ICON,
    Gio.FILE_ATTRIBUTE_STANDARD_CONTENT_TYPE,
    Gio.FILE_ATTRIBUTE_STANDARD_IS_HIDDEN,
    Gio.FILE_ATTRIBUTE_STANDARD_IS_SYMLINK,
    Gio.FILE_ATTRIBUTE_TIME_MODIFIED,
    Gio.FILE_ATTRIBUTE_UNIX_MODE,
    Gio.FILE_ATTRIBUTE_THUMBNAIL_PATH,
    Gio.FILE_ATTRIBUTE_TRASH_ORIG_PATH,
))

BATCH_SIZE = 200


@dataclass
class FileEntry:
    name: str
    display_name: str
    uri: str
    path: Optional[str]
    is_dir: bool
    is_hidden: bool
    is_symlink: bool
    size: int
    mtime: int
    mode: Optional[int]
    content_type: str
    type_desc: str
    gicon: Optional[Gio.Icon]
    thumbnail_path: Optional[str] = None
    sort_name_key: tuple = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if not self.sort_name_key:
            self.sort_name_key = natural_sort_key(self.display_name)

    @property
    def size_text(self) -> str:
        return format_size(self.size, is_dir=self.is_dir)

    @property
    def mtime_text(self) -> str:
        return format_mtime(self.mtime)

    @property
    def mode_text(self) -> str:
        return format_mode(self.mode)


class FolderModel:
    """Loads a directory asynchronously in batches and watches for live changes."""

    def __init__(
        self,
        on_batch: Callable[[List[FileEntry], bool], None],
        on_error: Callable[[str], None],
        on_free_space: Callable[[Optional[int]], None] | None = None,
    ) -> None:
        self._on_batch = on_batch
        self._on_error = on_error
        self._on_free_space = on_free_space
        self._cancellable: Optional[Gio.Cancellable] = None
        self._monitor: Optional[Gio.FileMonitor] = None
        self._reload_timer: int = 0
        self._generation: int = 0
        self.current_uri: str = ""
        self.entries: List[FileEntry] = []

    def cancel(self) -> None:
        self._generation += 1
        if self._cancellable is not None:
            self._cancellable.cancel()
            self._cancellable = None
        if self._reload_timer:
            GLib.source_remove(self._reload_timer)
            self._reload_timer = 0
        if self._monitor is not None:
            self._monitor.cancel()
            self._monitor = None

    def load(self, uri_or_path: str) -> None:
        self.cancel()
        gen = self._generation
        gfile = Gio.File.new_for_commandline_arg(uri_or_path)
        self.current_uri = gfile.get_uri()
        self.entries = []

        cancellable = Gio.Cancellable()
        self._cancellable = cancellable

        # Query free space asynchronously
        if self._on_free_space is not None:
            gfile.query_filesystem_info_async(
                Gio.FILE_ATTRIBUTE_FILESYSTEM_FREE,
                GLib.PRIORITY_DEFAULT,
                cancellable,
                self._on_fs_info,
                gen,
            )

        # Start live monitor
        try:
            mon = gfile.monitor_directory(Gio.FileMonitorFlags.NONE, None)
            mon.connect("changed", self._on_dir_changed)
            self._monitor = mon
        except GLib.Error:
            self._monitor = None

        gfile.enumerate_children_async(
            FOLDER_ATTRS,
            Gio.FileQueryInfoFlags.NONE,
            GLib.PRIORITY_DEFAULT,
            cancellable,
            self._on_enum_ready,
            (gfile, gen),
        )

    def _on_fs_info(self, gfile: Gio.File, res: Gio.AsyncResult, gen: int) -> None:
        if gen != self._generation or self._on_free_space is None:
            return
        try:
            info = gfile.query_filesystem_info_finish(res)
            if info.has_attribute(Gio.FILE_ATTRIBUTE_FILESYSTEM_FREE):
                free_bytes = info.get_attribute_uint64(Gio.FILE_ATTRIBUTE_FILESYSTEM_FREE)
                self._on_free_space(int(free_bytes))
                return
        except GLib.Error:
            pass
        self._on_free_space(None)

    def _on_dir_changed(self, _mon, _f, _other, _event) -> None:
        if self._reload_timer:
            GLib.source_remove(self._reload_timer)
        self._reload_timer = GLib.timeout_add(180, self._do_debounced_reload)

    def _do_debounced_reload(self) -> bool:
        self._reload_timer = 0
        if self.current_uri:
            self.load(self.current_uri)
        return False

    def _on_enum_ready(self, gfile: Gio.File, res: Gio.AsyncResult, data) -> None:
        parent, gen = data
        if gen != self._generation:
            return
        try:
            enum = gfile.enumerate_children_finish(res)
        except GLib.Error as err:
            if not err.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                self._on_error(err.message)
            return
        self._next_batch(enum, parent, gen)

    def _next_batch(self, enum: Gio.FileEnumerator, parent: Gio.File, gen: int) -> None:
        if gen != self._generation or self._cancellable is None:
            return
        enum.next_files_async(
            BATCH_SIZE,
            GLib.PRIORITY_DEFAULT,
            self._cancellable,
            self._on_files_ready,
            (parent, gen),
        )

    def _on_files_ready(self, enum: Gio.FileEnumerator, res: Gio.AsyncResult, data) -> None:
        parent, gen = data
        if gen != self._generation:
            return
        try:
            infos = enum.next_files_finish(res)
        except GLib.Error as err:
            if not err.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                self._on_error(err.message)
            return

        if not infos:
            try:
                enum.close_async(GLib.PRIORITY_DEFAULT, None, None, None)
            except Exception:
                pass
            self._on_batch(self.entries, True)
            return

        for info in infos:
            name = info.get_name()
            if not name:
                continue
            child = parent.get_child(name)
            ftype = info.get_file_type()
            is_dir = ftype == Gio.FileType.DIRECTORY
            ctype = info.get_content_type() or ("inode/directory" if is_dir else "application/octet-stream")
            try:
                type_desc = Gio.content_type_get_description(ctype) if ctype else "File"
            except Exception:
                type_desc = "Folder" if is_dir else "File"
            mode = (
                info.get_attribute_uint32(Gio.FILE_ATTRIBUTE_UNIX_MODE)
                if info.has_attribute(Gio.FILE_ATTRIBUTE_UNIX_MODE)
                else None
            )
            thumb = info.get_attribute_byte_string(Gio.FILE_ATTRIBUTE_THUMBNAIL_PATH)
            display_name = info.get_display_name() or name
            is_hidden = bool(info.get_is_hidden() or name.startswith("."))
            self.entries.append(
                FileEntry(
                    name=name,
                    display_name=display_name,
                    uri=child.get_uri(),
                    path=child.get_path(),
                    is_dir=is_dir,
                    is_hidden=is_hidden,
                    is_symlink=bool(info.get_is_symlink()),
                    size=int(info.get_size() or 0),
                    mtime=int(info.get_attribute_uint64(Gio.FILE_ATTRIBUTE_TIME_MODIFIED) or 0),
                    mode=mode,
                    content_type=ctype,
                    type_desc=type_desc,
                    gicon=info.get_icon(),
                    thumbnail_path=thumb or None,
                )
            )

        self._on_batch(self.entries, False)
        self._next_batch(enum, parent, gen)


def filter_and_sort(
    entries: List[FileEntry],
    show_hidden: bool = False,
    query: str = "",
    sort_by: str = "name",
    sort_asc: bool = True,
    folders_first: bool = True,
) -> List[FileEntry]:
    """Filter and sort FileEntry items cleanly."""
    q = query.strip().casefold()
    out = []
    for e in entries:
        if not show_hidden and e.is_hidden:
            continue
        if q and q not in e.display_name.casefold():
            continue
        out.append(e)

    def _key(entry: FileEntry):
        if sort_by == "size":
            val = entry.size
        elif sort_by == "mtime":
            val = entry.mtime
        elif sort_by == "type":
            val = entry.type_desc.casefold()
        else:
            val = entry.sort_name_key
        return val

    if folders_first:
        dirs = sorted((e for e in out if e.is_dir), key=_key, reverse=not sort_asc)
        files = sorted((e for e in out if not e.is_dir), key=_key, reverse=not sort_asc)
        return dirs + files
    return sorted(out, key=_key, reverse=not sort_asc)

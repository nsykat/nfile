"""Background file operations worker (copy, move, trash, delete, restore)."""
from __future__ import annotations

import os
import shutil
import threading
import time
from typing import Callable, List, Optional, Tuple

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk

from nfile.ops.conflict import ask_conflict
from nfile.ops.undo import UndoRecord
from nfile.utils import unique_dest_name


def _query_stat(gfile: Gio.File) -> Tuple[int, int]:
    try:
        info = gfile.query_info(
            f"{Gio.FILE_ATTRIBUTE_STANDARD_SIZE},{Gio.FILE_ATTRIBUTE_TIME_MODIFIED}",
            Gio.FileQueryInfoFlags.NONE,
            None,
        )
        return (
            int(info.get_size() or 0),
            int(info.get_attribute_uint64(Gio.FILE_ATTRIBUTE_TIME_MODIFIED) or 0),
        )
    except GLib.Error:
        return 0, 0


def _list_names(folder: Gio.File) -> set[str]:
    names: set[str] = set()
    try:
        enum = folder.enumerate_children(Gio.FILE_ATTRIBUTE_STANDARD_NAME, Gio.FileQueryInfoFlags.NONE, None)
        while True:
            info = enum.next_file(None)
            if info is None:
                break
            n = info.get_name()
            if n:
                names.add(n)
        enum.close(None)
    except GLib.Error:
        pass
    return names


def _measure_recursive(target: Gio.File, cancellable: Gio.Cancellable) -> Tuple[int, int]:
    """Return (file_count, total_bytes) for a file or folder tree."""
    if cancellable.is_cancelled():
        return 0, 0
    try:
        info = target.query_info(
            f"{Gio.FILE_ATTRIBUTE_STANDARD_TYPE},{Gio.FILE_ATTRIBUTE_STANDARD_SIZE}",
            Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS,
            cancellable,
        )
    except GLib.Error:
        return 0, 0
    if info.get_file_type() == Gio.FileType.DIRECTORY:
        files = 0
        total = 0
        try:
            enum = target.enumerate_children(
                f"{Gio.FILE_ATTRIBUTE_STANDARD_NAME},{Gio.FILE_ATTRIBUTE_STANDARD_TYPE},{Gio.FILE_ATTRIBUTE_STANDARD_SIZE}",
                Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS,
                cancellable,
            )
            while not cancellable.is_cancelled():
                ci = enum.next_file(cancellable)
                if ci is None:
                    break
                name = ci.get_name()
                if not name:
                    continue
                if ci.get_file_type() == Gio.FileType.DIRECTORY:
                    cf, cb = _measure_recursive(target.get_child(name), cancellable)
                    files += cf
                    total += cb
                else:
                    files += 1
                    total += int(ci.get_size() or 0)
            enum.close(cancellable)
        except GLib.Error:
            pass
        return files, total
    return 1, int(info.get_size() or 0)


def _copy_recursive(
    src: Gio.File,
    dst: Gio.File,
    overwrite: bool,
    cancellable: Gio.Cancellable,
    on_file_progress: Optional[Callable[[str, int, int, bool], None]] = None,
) -> None:
    if cancellable.is_cancelled():
        return
    ftype = src.query_file_type(Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, cancellable)
    if ftype == Gio.FileType.DIRECTORY:
        if not dst.query_exists(cancellable):
            dst.make_directory_with_parents(cancellable)
        enum = src.enumerate_children(Gio.FILE_ATTRIBUTE_STANDARD_NAME, Gio.FileQueryInfoFlags.NONE, cancellable)
        while not cancellable.is_cancelled():
            info = enum.next_file(cancellable)
            if info is None:
                break
            name = info.get_name()
            if name:
                _copy_recursive(src.get_child(name), dst.get_child(name), overwrite, cancellable, on_file_progress)
        enum.close(cancellable)
    else:
        fname = src.get_basename() or "file"
        flags = Gio.FileCopyFlags.OVERWRITE if overwrite else Gio.FileCopyFlags.NONE

        def _gio_cb(cur: int, tot: int, _data=None) -> None:
            if on_file_progress is not None:
                on_file_progress(fname, int(cur), int(tot), False)

        src.copy(
            dst,
            flags | Gio.FileCopyFlags.NOFOLLOW_SYMLINKS,
            cancellable,
            _gio_cb if on_file_progress is not None else None,
            None,
        )
        if on_file_progress is not None:
            try:
                sz = int(dst.query_info(Gio.FILE_ATTRIBUTE_STANDARD_SIZE, Gio.FileQueryInfoFlags.NONE, None).get_size() or 0)
            except GLib.Error:
                sz = 0
            on_file_progress(fname, sz, sz, True)


def _delete_recursive(target: Gio.File, cancellable: Gio.Cancellable) -> None:
    if cancellable.is_cancelled():
        return
    ftype = target.query_file_type(Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, cancellable)
    if ftype == Gio.FileType.DIRECTORY:
        enum = target.enumerate_children(Gio.FILE_ATTRIBUTE_STANDARD_NAME, Gio.FileQueryInfoFlags.NONE, cancellable)
        while not cancellable.is_cancelled():
            info = enum.next_file(cancellable)
            if info is None:
                break
            name = info.get_name()
            if name:
                _delete_recursive(target.get_child(name), cancellable)
        enum.close(cancellable)
    target.delete(cancellable)


class OpsQueue:
    """Runs file operations off the UI thread with progress, conflict prompts, and cancel."""

    def __init__(
        self,
        parent: Gtk.Window,
        on_progress: Callable[[bool, str, float], None],
        on_done: Callable[[Optional[UndoRecord], Optional[str]], None],
        on_detail: Optional[Callable[..., None]] = None,
    ) -> None:
        self._parent = parent
        self._on_progress = on_progress
        self._on_done = on_done
        self._on_detail = on_detail
        self._cancellable: Optional[Gio.Cancellable] = None

    def cancel(self) -> None:
        if self._cancellable is not None:
            self._cancellable.cancel()

    def _ask_conflict_sync(self, name: str, s_sz: int, s_mt: int, d_sz: int, d_mt: int) -> Tuple[str, bool]:
        done = threading.Event()
        result: List[Tuple[str, bool]] = [("cancel", False)]

        def _prompt() -> bool:
            result[0] = ask_conflict(self._parent, name, s_sz, s_mt, d_sz, d_mt)
            done.set()
            return False

        GLib.idle_add(_prompt)
        done.wait()
        return result[0]

    def copy_or_move(self, src_uris: List[str], dest_dir_uri: str, move: bool = False, duplicate: bool = False) -> None:
        if not src_uris:
            return
        cancellable = Gio.Cancellable()
        self._cancellable = cancellable
        label = "Moving" if move else ("Duplicating" if duplicate else "Copying")
        dest_base = Gio.File.new_for_uri(dest_dir_uri).get_basename() or dest_dir_uri
        first_src = Gio.File.new_for_uri(src_uris[0])
        src_parent_name = first_src.get_parent().get_basename() if first_src.get_parent() else ""
        route = f"From {src_parent_name}  →  {dest_base}" if src_parent_name else f"To {dest_base}"
        GLib.idle_add(self._on_progress, True, f"{label} {len(src_uris)} item(s)…", 0.0)
        if self._on_detail is not None:
            GLib.idle_add(self._on_detail, True, f"{label} {len(src_uris)} item(s)", route, "Scanning files…", 0.0, 0, 0, 0.0, 0, 0)

        def _worker() -> None:
            dest_dir = Gio.File.new_for_uri(dest_dir_uri)
            existing = _list_names(dest_dir)
            conflict_action: Optional[str] = None
            pairs: List[Tuple[str, str]] = []
            errors: List[str] = []
            total_top = len(src_uris)

            # Fast pre-scan for accurate percentage, bytes & ETA (Windows-style)
            total_files = 0
            total_bytes = 0
            for suri in src_uris:
                if cancellable.is_cancelled():
                    break
                cf, cb = _measure_recursive(Gio.File.new_for_uri(suri), cancellable)
                total_files += cf
                total_bytes += cb

            start_t = time.monotonic()
            last_ui_t = 0.0
            bytes_completed = 0
            files_completed = 0

            def _emit(fname: str, cur_file_bytes: int, finished: bool) -> None:
                nonlocal bytes_completed, files_completed, last_ui_t
                if finished:
                    bytes_completed += cur_file_bytes
                    files_completed += 1
                    cur_done = bytes_completed
                else:
                    cur_done = bytes_completed + cur_file_bytes
                now = time.monotonic()
                if not finished and (now - last_ui_t) < 0.09:
                    return
                last_ui_t = now
                elapsed = max(0.05, now - start_t)
                speed = cur_done / elapsed
                if total_bytes > 0:
                    frac = min(1.0, cur_done / total_bytes)
                elif total_files > 0:
                    frac = min(1.0, files_completed / total_files)
                else:
                    frac = 0.0
                pct = int(round(frac * 100))
                heading = f"{label} {first_src.get_basename() or 'items'}" if total_top == 1 else f"{label} {total_top} items"
                GLib.idle_add(self._on_progress, True, f"{heading} — {pct}%  ({fname})", frac)
                if self._on_detail is not None:
                    GLib.idle_add(
                        self._on_detail,
                        True,
                        heading,
                        route,
                        f"{label}: {fname}",
                        frac,
                        cur_done,
                        total_bytes,
                        speed,
                        files_completed,
                        total_files,
                    )

            def _prog_cb(fname: str, cur: int, _tot: int, finished: bool) -> None:
                _emit(fname, cur, finished)

            for idx, suri in enumerate(src_uris, start=1):
                if cancellable.is_cancelled():
                    break
                src = Gio.File.new_for_uri(suri)
                name = src.get_basename() or "item"
                same_dir = src.get_parent() and src.get_parent().get_uri() == dest_dir.get_uri()
                if duplicate or (not move and same_dir):
                    target_name = unique_dest_name(existing, name)
                    overwrite = False
                else:
                    target_name = name
                    overwrite = False
                    if target_name in existing:
                        if move and same_dir:
                            continue
                        if conflict_action is None:
                            s_sz, s_mt = _query_stat(src)
                            d_sz, d_mt = _query_stat(dest_dir.get_child(target_name))
                            act, apply_all = self._ask_conflict_sync(name, s_sz, s_mt, d_sz, d_mt)
                            if act == "cancel":
                                cancellable.cancel()
                                break
                            if apply_all:
                                conflict_action = act
                        else:
                            act = conflict_action
                        if act == "skip":
                            continue
                        if act == "keep":
                            target_name = unique_dest_name(existing, name)
                        elif act == "replace":
                            overwrite = True

                dst = dest_dir.get_child(target_name)
                try:
                    if move:
                        flags = Gio.FileCopyFlags.OVERWRITE if overwrite else Gio.FileCopyFlags.NONE

                        def _mv_cb(cur: int, _tot: int, _data=None, fn=target_name) -> None:
                            _emit(fn, int(cur), False)

                        src.move(dst, flags | Gio.FileCopyFlags.NOFOLLOW_SYMLINKS, cancellable, _mv_cb, None)
                    else:
                        _copy_recursive(src, dst, overwrite, cancellable, _prog_cb)
                    existing.add(target_name)
                    pairs.append((src.get_uri(), dst.get_uri()))
                except GLib.Error as err:
                    if not err.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                        errors.append(f"{name}: {err.message}")
                    if err.matches(Gio.io_error_quark(), Gio.IOErrorEnum.NOT_SUPPORTED) and move:
                        try:
                            _copy_recursive(src, dst, overwrite, cancellable, _prog_cb)
                            _delete_recursive(src, cancellable)
                            existing.add(target_name)
                            pairs.append((src.get_uri(), dst.get_uri()))
                            errors.pop()
                        except Exception as exc:
                            errors[-1] = f"{name}: {exc}"

            rec = None
            if pairs:
                kind = "move" if move else "copy"
                rec = UndoRecord(kind=kind, label=f"{'Move' if move else 'Copy'} {len(pairs)} item(s)", pairs=pairs)
            err_msg = "\n".join(errors) if errors else None
            GLib.idle_add(self._on_progress, False, "", 1.0)
            if self._on_detail is not None:
                GLib.idle_add(self._on_detail, False, "", "", "", 1.0, total_bytes, total_bytes, 0.0, total_files, total_files)
            GLib.idle_add(self._on_done, rec, err_msg)

        threading.Thread(target=_worker, daemon=True).start()

    def trash(self, uris: List[str]) -> None:
        if not uris:
            return
        cancellable = Gio.Cancellable()
        self._cancellable = cancellable
        GLib.idle_add(self._on_progress, True, f"Moving {len(uris)} item(s) to Trash…", 0.0)

        def _worker() -> None:
            pairs: List[Tuple[str, str]] = []
            errors: List[str] = []
            total = len(uris)
            for idx, uri in enumerate(uris, start=1):
                if cancellable.is_cancelled():
                    break
                gf = Gio.File.new_for_uri(uri)
                try:
                    gf.trash(cancellable)
                    pairs.append((uri, ""))
                except GLib.Error as err:
                    errors.append(f"{gf.get_basename() or uri}: {err.message}")
                GLib.idle_add(self._on_progress, True, f"Trashing ({idx}/{total})…", idx / total)
            rec = UndoRecord(kind="trash", label=f"Trash {len(pairs)} item(s)", pairs=pairs) if pairs else None
            GLib.idle_add(self._on_progress, False, "", 1.0)
            GLib.idle_add(self._on_done, rec, "\n".join(errors) if errors else None)

        threading.Thread(target=_worker, daemon=True).start()

    def delete_permanent(self, uris: List[str]) -> None:
        if not uris:
            return
        cancellable = Gio.Cancellable()
        self._cancellable = cancellable
        GLib.idle_add(self._on_progress, True, f"Deleting {len(uris)} item(s)…", 0.0)

        def _worker() -> None:
            errors: List[str] = []
            total = len(uris)
            for idx, uri in enumerate(uris, start=1):
                if cancellable.is_cancelled():
                    break
                gf = Gio.File.new_for_uri(uri)
                try:
                    _delete_recursive(gf, cancellable)
                except GLib.Error as err:
                    errors.append(f"{gf.get_basename() or uri}: {err.message}")
                GLib.idle_add(self._on_progress, True, f"Deleting ({idx}/{total})…", idx / total)
            GLib.idle_add(self._on_progress, False, "", 1.0)
            GLib.idle_add(self._on_done, None, "\n".join(errors) if errors else None)

        threading.Thread(target=_worker, daemon=True).start()

    def restore_from_trash(self, trash_uris: List[str]) -> None:
        if not trash_uris:
            return
        cancellable = Gio.Cancellable()
        self._cancellable = cancellable
        GLib.idle_add(self._on_progress, True, f"Restoring {len(trash_uris)} item(s)…", 0.0)

        def _worker() -> None:
            errors: List[str] = []
            for idx, turi in enumerate(trash_uris, start=1):
                if cancellable.is_cancelled():
                    break
                gf = Gio.File.new_for_uri(turi)
                try:
                    info = gf.query_info(Gio.FILE_ATTRIBUTE_TRASH_ORIG_PATH, Gio.FileQueryInfoFlags.NONE, cancellable)
                    orig = info.get_attribute_byte_string(Gio.FILE_ATTRIBUTE_TRASH_ORIG_PATH)
                    if not orig:
                        errors.append(f"{gf.get_basename()}: unknown original location")
                        continue
                    dst = Gio.File.new_for_path(orig)
                    parent = dst.get_parent()
                    if parent is not None and not parent.query_exists(cancellable):
                        parent.make_directory_with_parents(cancellable)
                    gf.move(dst, Gio.FileCopyFlags.NOFOLLOW_SYMLINKS, cancellable, None, None)
                except GLib.Error as err:
                    errors.append(f"{gf.get_basename()}: {err.message}")
                GLib.idle_add(self._on_progress, True, f"Restoring ({idx}/{len(trash_uris)})…", idx / len(trash_uris))
            GLib.idle_add(self._on_progress, False, "", 1.0)
            GLib.idle_add(self._on_done, None, "\n".join(errors) if errors else None)

        threading.Thread(target=_worker, daemon=True).start()

    def empty_trash(self) -> None:
        cancellable = Gio.Cancellable()
        self._cancellable = cancellable
        GLib.idle_add(self._on_progress, True, "Emptying Trash…", 0.0)

        def _worker() -> None:
            errors: List[str] = []
            trash_root = Gio.File.new_for_uri("trash:///")
            try:
                enum = trash_root.enumerate_children(Gio.FILE_ATTRIBUTE_STANDARD_NAME, Gio.FileQueryInfoFlags.NONE, cancellable)
                while not cancellable.is_cancelled():
                    info = enum.next_file(cancellable)
                    if info is None:
                        break
                    name = info.get_name()
                    if name:
                        try:
                            trash_root.get_child(name).delete(cancellable)
                        except GLib.Error as err:
                            errors.append(err.message)
                enum.close(cancellable)
            except GLib.Error as err:
                errors.append(err.message)
            GLib.idle_add(self._on_progress, False, "", 1.0)
            GLib.idle_add(self._on_done, None, "\n".join(errors) if errors else None)

        threading.Thread(target=_worker, daemon=True).start()

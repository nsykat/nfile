"""Archive compress & extract helpers (zip, tar.gz, tar.xz, 7z)."""
from __future__ import annotations

import os
import shutil
import subprocess
import tarfile
import threading
import zipfile
from typing import Callable, List, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

from nfile.utils import unique_dest_name

ARCHIVE_EXTS = (".zip", ".tar.gz", ".tgz", ".tar.xz", ".tar.bz2", ".tar", ".7z")


def is_archive(path: Optional[str]) -> bool:
    if not path:
        return False
    low = path.lower()
    return any(low.endswith(ext) for ext in ARCHIVE_EXTS)


def extract_archive_sync(archive_path: str, dest_dir: str) -> None:
    os.makedirs(dest_dir, exist_ok=True)
    low = archive_path.lower()
    if low.endswith(".zip"):
        with zipfile.ZipFile(archive_path, "r") as zf:
            zf.extractall(dest_dir)
    elif low.endswith((".tar.gz", ".tgz", ".tar.xz", ".tar.bz2", ".tar")):
        with tarfile.open(archive_path, "r:*") as tf:
            tf.extractall(dest_dir)
    elif low.endswith(".7z"):
        tool = shutil.which("7z") or shutil.which("7za")
        if not tool:
            raise RuntimeError("Install p7zip-full to extract .7z archives.")
        subprocess.check_call([tool, "x", "-y", f"-o{dest_dir}", archive_path], stdout=subprocess.DEVNULL)
    else:
        raise RuntimeError(f"Unsupported archive format: {os.path.basename(archive_path)}")


def compress_paths_sync(paths: List[str], out_path: str, fmt: str) -> None:
    if fmt == "zip":
        with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for p in paths:
                base = os.path.dirname(p)
                if os.path.isdir(p):
                    for root, _, files in os.walk(p):
                        for fn in files:
                            full = os.path.join(root, fn)
                            zf.write(full, os.path.relpath(full, base))
                else:
                    zf.write(p, os.path.basename(p))
    elif fmt in ("tar.gz", "tar.xz"):
        mode = "w:xz" if fmt == "tar.xz" else "w:gz"
        with tarfile.open(out_path, mode) as tf:
            for p in paths:
                tf.add(p, arcname=os.path.basename(p))
    elif fmt == "7z":
        tool = shutil.which("7z") or shutil.which("7za")
        if not tool:
            raise RuntimeError("Install p7zip-full to create .7z archives.")
        subprocess.check_call([tool, "a", out_path] + paths, stdout=subprocess.DEVNULL)
    else:
        raise RuntimeError(f"Unsupported format: {fmt}")


def prompt_compress_dialog(
    parent: Gtk.Window,
    paths: List[str],
    dest_dir: str,
    on_done: Callable[[Optional[str]], None],
) -> None:
    default_stem = os.path.splitext(os.path.basename(paths[0]))[0] if len(paths) == 1 else "archive"
    dlg = Gtk.Dialog(
        title="Compress Files",
        transient_for=parent,
        flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
    )
    dlg.set_default_size(400, -1)
    dlg.set_border_width(12)
    box = dlg.get_content_area()
    box.set_spacing(8)

    name_ent = Gtk.Entry()
    name_ent.get_style_context().add_class("nfile-entry")
    name_ent.set_text(default_stem)
    box.pack_start(Gtk.Label(label="Archive name:", xalign=0), False, False, 0)
    box.pack_start(name_ent, False, False, 0)

    fmt_combo = Gtk.ComboBoxText()
    fmt_combo.append("zip", ".zip (Standard)")
    fmt_combo.append("tar.gz", ".tar.gz (Linux Fast)")
    fmt_combo.append("tar.xz", ".tar.xz (High Compression)")
    if shutil.which("7z") or shutil.which("7za"):
        fmt_combo.append("7z", ".7z (7-Zip)")
    fmt_combo.set_active_id("zip")
    box.pack_start(Gtk.Label(label="Format:", xalign=0), False, False, 0)
    box.pack_start(fmt_combo, False, False, 0)

    dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
    dlg.add_button("Create", Gtk.ResponseType.OK)
    dlg.show_all()
    resp = dlg.run()
    stem = name_ent.get_text().strip() or "archive"
    fmt = fmt_combo.get_active_id() or "zip"
    dlg.destroy()
    if resp != Gtk.ResponseType.OK:
        return

    existing = set(os.listdir(dest_dir)) if os.path.isdir(dest_dir) else set()
    out_name = unique_dest_name(existing, f"{stem}.{fmt}")
    out_path = os.path.join(dest_dir, out_name)

    def _worker() -> None:
        err = None
        try:
            compress_paths_sync(paths, out_path, fmt)
        except Exception as exc:
            err = str(exc)
        GLib.idle_add(on_done, err)

    threading.Thread(target=_worker, daemon=True).start()


def extract_here_async(archive_path: str, on_done: Callable[[Optional[str]], None]) -> None:
    parent = os.path.dirname(archive_path)

    def _worker() -> None:
        err = None
        try:
            extract_archive_sync(archive_path, parent)
        except Exception as exc:
            err = str(exc)
        GLib.idle_add(on_done, err)

    threading.Thread(target=_worker, daemon=True).start()

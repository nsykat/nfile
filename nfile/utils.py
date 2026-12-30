"""Pure-Python helpers for sorting, formatting, and safe path handling."""
from __future__ import annotations

import datetime
import os
import re
import stat
from typing import Tuple

_NAT_RE = re.compile(r"(\d+)")


def natural_sort_key(text: str) -> Tuple:
    """Case-insensitive natural sort key so 'file2' comes before 'file10'."""
    parts = _NAT_RE.split(text.casefold())
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in parts if p)


def format_size(num_bytes: int | None, is_dir: bool = False, child_count: int | None = None) -> str:
    """Format a byte size or directory item count for display."""
    if is_dir:
        if child_count is None:
            return "—"
        return "1 item" if child_count == 1 else f"{child_count} items"
    if num_bytes is None or num_bytes < 0:
        return "—"
    if num_bytes < 1024:
        return f"{num_bytes} B"
    val = float(num_bytes)
    for unit in ("KB", "MB", "GB", "TB", "PB"):
        val /= 1024.0
        if val < 1024.0 or unit == "PB":
            return f"{val:.1f} {unit}" if val < 10 else f"{val:.0f} {unit}"
    return f"{num_bytes} B"


def format_mtime(timestamp: float | int | None) -> str:
    """Format Unix timestamp cleanly for list view."""
    if not timestamp:
        return "—"
    try:
        dt = datetime.datetime.fromtimestamp(float(timestamp))
        now = datetime.datetime.now()
        if dt.date() == now.date():
            return f"Today, {dt.strftime('%H:%M')}"
        if dt.year == now.year:
            return dt.strftime("%b %d, %H:%M")
        return dt.strftime("%Y-%m-%d")
    except (OSError, OverflowError, ValueError):
        return "—"


def format_mode(mode: int | None) -> str:
    """Format POSIX mode bits as rwxr-xr-x string."""
    if mode is None:
        return "—"
    try:
        return stat.filemode(mode)
    except Exception:
        return "—"


def human_uri_display(uri_or_path: str) -> str:
    """Return a friendly display path for breadcrumbs/title."""
    if uri_or_path.startswith("trash:///"):
        return "Trash"
    home = os.path.expanduser("~")
    if uri_or_path.startswith("file://"):
        from urllib.parse import unquote, urlparse

        path = unquote(urlparse(uri_or_path).path)
    else:
        path = uri_or_path
    if path == home:
        return "Home"
    if path.startswith(home + os.sep):
        return "~" + path[len(home):]
    return path or "/"


def unique_dest_name(existing_names: set[str], filename: str) -> str:
    """Generate a non-colliding 'name (1).ext' filename."""
    if filename not in existing_names:
        return filename
    stem, ext = os.path.splitext(filename)
    # Keep multi-part archive suffixes intact
    for multi in (".tar.gz", ".tar.xz", ".tar.bz2", ".tar.zst"):
        if filename.lower().endswith(multi):
            stem = filename[:-len(multi)]
            ext = filename[-len(multi):]
            break
    n = 1
    while True:
        candidate = f"{stem} ({n}){ext}"
        if candidate not in existing_names:
            return candidate
        n += 1

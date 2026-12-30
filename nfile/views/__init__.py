"""File view widgets for nfile."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GdkPixbuf, Gio, Gtk

from nfile.model import FileEntry

_ICON_CACHE: dict[tuple[str, int], GdkPixbuf.Pixbuf] = {}


def load_entry_icon(entry: FileEntry, size: int) -> GdkPixbuf.Pixbuf:
    """Resolve a Gio.Icon for a FileEntry with a simple in-memory cache."""
    theme = Gtk.IconTheme.get_default()
    fallback_name = "folder" if entry.is_dir else "text-x-generic"
    cache_key = ""
    if entry.gicon is not None:
        cache_key = entry.gicon.to_string() or ""
    key = (cache_key or fallback_name, size)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]

    pb = None
    if entry.gicon is not None:
        try:
            info = theme.lookup_by_gicon(entry.gicon, size, Gtk.IconLookupFlags.FORCE_SIZE)
            if info is not None:
                pb = info.load_icon()
        except Exception:
            pb = None
    if pb is None:
        try:
            pb = theme.load_icon(fallback_name, size, Gtk.IconLookupFlags.FORCE_SIZE)
        except Exception:
            pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, size, size)
            pb.fill(0x00000000)

    if len(_ICON_CACHE) > 500:
        _ICON_CACHE.clear()
    _ICON_CACHE[key] = pb
    return pb

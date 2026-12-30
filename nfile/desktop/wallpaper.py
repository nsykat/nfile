"""Wallpaper loader & aspect-fill scaler for nfile --desktop."""
from __future__ import annotations

import os
from typing import Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GdkPixbuf

_FALLBACKS = (
    "/usr/share/backgrounds/nos-background.jpg",
    "/usr/share/backgrounds/nos-wallpaper-free-mountain.jpg",
)


def resolve_wallpaper_path() -> Optional[str]:
    state = os.path.expanduser("~/.config/nos-wallpaper")
    if os.path.isfile(state):
        try:
            saved = open(state, "r", encoding="utf-8").read().strip()
            if saved and os.path.isfile(saved):
                return saved
        except OSError:
            pass
    for fb in _FALLBACKS:
        if os.path.isfile(fb):
            return fb
    return None


def save_wallpaper_path(path: str) -> None:
    state = os.path.expanduser("~/.config/nos-wallpaper")
    try:
        os.makedirs(os.path.dirname(state), exist_ok=True)
        with open(state, "w", encoding="utf-8") as fh:
            fh.write(path + "\n")
    except OSError:
        pass


def load_cover_pixbuf(path: Optional[str], target_w: int, target_h: int) -> Optional[GdkPixbuf.Pixbuf]:
    """Load an image scaled to cover (target_w, target_h) preserving aspect ratio."""
    if not path or not os.path.isfile(path) or target_w <= 0 or target_h <= 0:
        return None
    try:
        src = GdkPixbuf.Pixbuf.new_from_file(path)
        sw, sh = src.get_width(), src.get_height()
        if sw <= 0 or sh <= 0:
            return None
        scale = max(target_w / sw, target_h / sh)
        nw = max(1, int(round(sw * scale)))
        nh = max(1, int(round(sh * scale)))
        scaled = src.scale_simple(nw, nh, GdkPixbuf.InterpType.BILINEAR)
        if scaled is None:
            return None
        ox = max(0, (nw - target_w) // 2)
        oy = max(0, (nh - target_h) // 2)
        return scaled.new_subpixbuf(ox, oy, min(target_w, nw - ox), min(target_h, nh - oy))
    except Exception:
        return None

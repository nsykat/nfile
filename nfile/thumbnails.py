"""Background thumbnail loader using the freedesktop cache (~/.cache/thumbnails)."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Dict, Optional, Tuple

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GdkPixbuf, GLib

_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".ico", ".tiff")
_VIDEO_EXTS = (".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".flv")
MAX_THUMB_IMAGE_BYTES = 25 * 1024 * 1024


def _cache_dir() -> str:
    xdg = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(xdg, "thumbnails", "normal")


def _thumb_cache_path(uri: str) -> str:
    digest = hashlib.md5(uri.encode("utf-8", errors="replace")).hexdigest()
    return os.path.join(_cache_dir(), f"{digest}.png")


class ThumbnailService:
    def __init__(self, max_workers: int = 2) -> None:
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="nfile-thumb")
        self._mem_cache: Dict[Tuple[str, int], Optional[GdkPixbuf.Pixbuf]] = {}
        self._pending: set[Tuple[str, int]] = set()
        self._ffmpeg_thumb = shutil.which("ffmpegthumbnailer")

    def can_thumbnail(self, path: Optional[str], content_type: str = "") -> bool:
        if not path:
            return False
        low = path.lower()
        if content_type.startswith("image/") or low.endswith(_IMAGE_EXTS):
            return True
        if self._ffmpeg_thumb and (content_type.startswith("video/") or low.endswith(_VIDEO_EXTS)):
            return True
        return False

    def request(
        self,
        uri: str,
        path: str,
        content_type: str,
        size: int,
        callback: Callable[[str, GdkPixbuf.Pixbuf], None],
    ) -> Optional[GdkPixbuf.Pixbuf]:
        key = (uri, size)
        if key in self._mem_cache:
            return self._mem_cache[key]
        if key in self._pending:
            return None
        self._pending.add(key)

        def _work() -> None:
            pb = self._load_or_create(uri, path, content_type, size)
            GLib.idle_add(self._finish, key, uri, pb, callback)

        self._pool.submit(_work)
        return None

    def _finish(self, key, uri, pb, callback) -> bool:
        self._pending.discard(key)
        if len(self._mem_cache) > 600:
            self._mem_cache.clear()
        self._mem_cache[key] = pb
        if pb is not None:
            callback(uri, pb)
        return False

    def _load_or_create(self, uri: str, path: str, content_type: str, size: int) -> Optional[GdkPixbuf.Pixbuf]:
        try:
            st = os.stat(path)
        except OSError:
            return None

        cache_file = _thumb_cache_path(uri)
        # Reuse cached PNG if newer than source
        if os.path.isfile(cache_file):
            try:
                if os.path.getmtime(cache_file) >= st.st_mtime:
                    return GdkPixbuf.Pixbuf.new_from_file_at_scale(cache_file, size, size, True)
            except Exception:
                pass

        low = path.lower()
        if content_type.startswith("image/") or low.endswith(_IMAGE_EXTS):
            if st.st_size > MAX_THUMB_IMAGE_BYTES:
                return None
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, max(size, 128), max(size, 128), True)
                os.makedirs(os.path.dirname(cache_file), exist_ok=True)
                pb.savev(cache_file, "png", [], [])
                if pb.get_width() > size or pb.get_height() > size:
                    return GdkPixbuf.Pixbuf.new_from_file_at_scale(cache_file, size, size, True)
                return pb
            except Exception:
                return None

        if self._ffmpeg_thumb and (content_type.startswith("video/") or low.endswith(_VIDEO_EXTS)):
            try:
                os.makedirs(os.path.dirname(cache_file), exist_ok=True)
                rc = subprocess.call(
                    [self._ffmpeg_thumb, "-i", path, "-o", cache_file, "-s", str(max(size, 128)), "-t", "10%"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if rc == 0 and os.path.isfile(cache_file):
                    return GdkPixbuf.Pixbuf.new_from_file_at_scale(cache_file, size, size, True)
            except Exception:
                return None

        return None

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

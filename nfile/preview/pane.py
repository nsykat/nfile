"""Right-side live Preview Pane (F9) for images, text/code, PDF, and metadata."""
from __future__ import annotations

import os
from typing import Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GdkPixbuf, Gtk, Pango

from nfile.model import FileEntry
from nfile.views import load_entry_icon

_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".ico", ".tiff")
_TEXT_EXTS = (
    ".txt", ".md", ".py", ".sh", ".js", ".ts", ".json", ".yaml", ".yml", ".toml",
    ".ini", ".cfg", ".conf", ".css", ".html", ".xml", ".c", ".h", ".cpp", ".rs",
    ".go", ".java", ".sql", ".csv", ".log", ".desktop", ".vala",
)
MAX_TEXT_PREVIEW_BYTES = 16 * 1024


def render_pdf_first_page(path: str, max_w: int, max_h: int) -> Optional[GdkPixbuf.Pixbuf]:
    """Optional PDF thumbnail via Poppler if installed."""
    try:
        import cairo
        gi.require_version("Poppler", "0.18")
        from gi.repository import Poppler, Gdk

        doc = Poppler.Document.new_from_file(f"file://{path}", None)
        if doc.get_n_pages() <= 0:
            return None
        page = doc.get_page(0)
        pw, ph = page.get_size()
        scale = min(max_w / max(pw, 1.0), max_h / max(ph, 1.0))
        tw, th = max(1, int(pw * scale)), max(1, int(ph * scale))
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, tw, th)
        cr = cairo.Context(surf)
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        cr.scale(scale, scale)
        page.render(cr)
        return Gdk.pixbuf_get_from_surface(surf, 0, 0, tw, th)
    except Exception:
        return None


def read_text_snippet(path: str) -> Optional[str]:
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_TEXT_PREVIEW_BYTES)
        if b"\x00" in raw:
            return None
        return raw.decode("utf-8", errors="replace")
    except OSError:
        return None


def count_dir_items_fast(path: str) -> Optional[int]:
    try:
        with os.scandir(path) as it:
            n = 0
            for _ in it:
                n += 1
                if n > 5000:
                    return 5000
            return n
    except OSError:
        return None


class PreviewPane(Gtk.ScrolledWindow):
    def __init__(self) -> None:
        super().__init__()
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.set_size_request(250, -1)
        self.get_style_context().add_class("nfile-preview")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_border_width(14)
        self.add(box)

        hdr = Gtk.Label(label="PREVIEW", xalign=0)
        hdr.get_style_context().add_class("nfile-sidebar-hdr")
        box.pack_start(hdr, False, False, 0)

        # Visual preview area (image / pdf / icon)
        self._image = Gtk.Image()
        self._image.set_halign(Gtk.Align.CENTER)
        box.pack_start(self._image, False, False, 4)

        # Optional text snippet box
        self._text_scroll = Gtk.ScrolledWindow()
        self._text_scroll.set_min_content_height(150)
        self._text_scroll.set_no_show_all(True)
        self._text_view = Gtk.TextView()
        self._text_view.set_editable(False)
        self._text_view.set_cursor_visible(False)
        self._text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._text_view.get_style_context().add_class("nfile-preview-text")
        self._text_scroll.add(self._text_view)
        box.pack_start(self._text_scroll, False, False, 0)

        self._name_lbl = Gtk.Label(label="Select a file to preview", xalign=0)
        self._name_lbl.set_line_wrap(True)
        self._name_lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self._name_lbl.get_style_context().add_class("nfile-preview-name")
        box.pack_start(self._name_lbl, False, False, 0)

        self._type_lbl = Gtk.Label(label="", xalign=0)
        self._type_lbl.get_style_context().add_class("nfile-preview-meta")
        box.pack_start(self._type_lbl, False, False, 0)

        self._sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        box.pack_start(self._sep, False, False, 2)

        self._meta_grid = Gtk.Grid(column_spacing=10, row_spacing=5)
        box.pack_start(self._meta_grid, False, False, 0)

        self._cur_entry: Optional[FileEntry] = None

    def show_entry(self, entry: Optional[FileEntry]) -> None:
        self._cur_entry = entry
        for ch in self._meta_grid.get_children():
            self._meta_grid.remove(ch)
        self._text_scroll.hide()

        if entry is None:
            self._image.clear()
            self._name_lbl.set_text("No Selection")
            self._type_lbl.set_text("Click a file or folder to inspect it.")
            return

        self._name_lbl.set_text(entry.display_name)
        self._type_lbl.set_text(entry.type_desc)

        rows = []
        path = entry.path
        low = (path or "").lower()
        preview_shown = False

        if path and not entry.is_dir:
            if entry.content_type.startswith("image/") or low.endswith(_IMAGE_EXTS):
                try:
                    fmt, iw, ih = GdkPixbuf.Pixbuf.get_file_info(path)
                    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 220, 220, True)
                    self._image.set_from_pixbuf(pb)
                    if iw and ih:
                        rows.append(("Dimensions", f"{iw} × {ih} px"))
                    preview_shown = True
                except Exception:
                    pass
            elif entry.content_type == "application/pdf" or low.endswith(".pdf"):
                pb = render_pdf_first_page(path, 220, 260)
                if pb is not None:
                    self._image.set_from_pixbuf(pb)
                    preview_shown = True
            elif entry.content_type.startswith("text/") or low.endswith(_TEXT_EXTS):
                snippet = read_text_snippet(path)
                if snippet is not None:
                    self._image.set_from_pixbuf(load_entry_icon(entry, 48))
                    self._text_view.get_buffer().set_text(snippet)
                    self._text_scroll.show_all()
                    preview_shown = True

        if not preview_shown:
            self._image.set_from_pixbuf(load_entry_icon(entry, 72))

        if entry.is_dir and path:
            cnt = count_dir_items_fast(path)
            if cnt is not None:
                lbl = "5000+ items" if cnt >= 5000 else ("1 item" if cnt == 1 else f"{cnt} items")
                rows.append(("Contents", lbl))
        else:
            rows.append(("Size", entry.size_text))
        rows.append(("Modified", entry.mtime_text))
        if entry.mode is not None:
            rows.append(("Permissions", entry.mode_text))

        for idx, (k, v) in enumerate(rows):
            kl = Gtk.Label(label=k, xalign=0)
            kl.get_style_context().add_class("nfile-preview-key")
            vl = Gtk.Label(label=v, xalign=0)
            vl.set_ellipsize(Pango.EllipsizeMode.END)
            vl.get_style_context().add_class("nfile-preview-meta")
            self._meta_grid.attach(kl, 0, idx, 1, 1)
            self._meta_grid.attach(vl, 1, idx, 1, 1)

        self._meta_grid.show_all()

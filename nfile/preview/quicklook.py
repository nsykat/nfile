"""macOS-style Quick Look floating preview dialog (Space key)."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gtk

from nfile.model import FileEntry
from nfile.preview.pane import (
    _IMAGE_EXTS,
    _TEXT_EXTS,
    read_text_snippet,
    render_pdf_first_page,
)
from nfile.views import load_entry_icon


class QuickLookWindow(Gtk.Window):
    def __init__(self, parent: Gtk.Window, entry: FileEntry) -> None:
        super().__init__(title=f"Quick Look — {entry.display_name}")
        self.set_transient_for(parent)
        self.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        self.set_default_size(680, 500)
        self.set_border_width(14)
        self.get_style_context().add_class("nfile-root")

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.add(vbox)

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        title = Gtk.Label(label=entry.display_name, xalign=0)
        title.get_style_context().add_class("nfile-preview-name")
        meta = Gtk.Label(label=f"{entry.type_desc}  ·  {entry.size_text}", xalign=1)
        meta.get_style_context().add_class("nfile-preview-meta")
        hdr.pack_start(title, True, True, 0)
        hdr.pack_end(meta, False, False, 0)
        vbox.pack_start(hdr, False, False, 0)

        path = entry.path or ""
        low = path.lower()
        body_added = False

        if path and not entry.is_dir:
            if entry.content_type.startswith("image/") or low.endswith(_IMAGE_EXTS):
                try:
                    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 640, 420, True)
                    img = Gtk.Image.new_from_pixbuf(pb)
                    img.set_halign(Gtk.Align.CENTER)
                    img.set_valign(Gtk.Align.CENTER)
                    vbox.pack_start(img, True, True, 0)
                    body_added = True
                except Exception:
                    pass
            elif entry.content_type == "application/pdf" or low.endswith(".pdf"):
                pb = render_pdf_first_page(path, 620, 430)
                if pb is not None:
                    sc = Gtk.ScrolledWindow()
                    sc.add(Gtk.Image.new_from_pixbuf(pb))
                    vbox.pack_start(sc, True, True, 0)
                    body_added = True
            elif entry.content_type.startswith("text/") or low.endswith(_TEXT_EXTS):
                snippet = read_text_snippet(path)
                if snippet is not None:
                    sc = Gtk.ScrolledWindow()
                    tv = Gtk.TextView()
                    tv.set_editable(False)
                    tv.set_cursor_visible(False)
                    tv.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
                    tv.get_style_context().add_class("nfile-preview-text")
                    tv.get_buffer().set_text(snippet)
                    sc.add(tv)
                    vbox.pack_start(sc, True, True, 0)
                    body_added = True

        if not body_added:
            img = Gtk.Image.new_from_pixbuf(load_entry_icon(entry, 128))
            img.set_halign(Gtk.Align.CENTER)
            img.set_valign(Gtk.Align.CENTER)
            vbox.pack_start(img, True, True, 0)

        hint = Gtk.Label(label="Press Space or Esc to close", xalign=0.5)
        hint.get_style_context().add_class("nfile-empty-sub")
        vbox.pack_end(hint, False, False, 0)

        self.connect("key-press-event", self._on_key)

    def _on_key(self, _w, event: Gdk.EventKey) -> bool:
        if event.keyval in (Gdk.KEY_space, Gdk.KEY_Escape):
            self.destroy()
            return True
        return False

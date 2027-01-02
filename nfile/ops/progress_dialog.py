"""Windows-Explorer-style dark frosted-glass file copy/move progress dialog."""
from __future__ import annotations

from typing import Callable, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk

from nfile.utils import format_size as fmt_size


def _fmt_eta(seconds: float) -> str:
    if seconds <= 0 or seconds > 86400 * 7:
        return "Calculating…"
    s = int(round(seconds))
    if s < 60:
        return f"About {s}s remaining"
    m, sec = divmod(s, 60)
    if m < 60:
        return f"About {m}m {sec}s remaining"
    h, m = divmod(m, 60)
    return f"About {h}h {m}m remaining"


class CopyProgressDialog(Gtk.Window):
    """Floating non-modal copy/move progress dialog with live bytes, speed & ETA."""

    def __init__(self, parent: Gtk.Window, on_cancel: Callable[[], None]) -> None:
        super().__init__(title="File Transfer")
        self._on_cancel = on_cancel
        self._hidden_by_user = False

        self.set_transient_for(parent)
        self.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        self.set_default_size(460, -1)
        self.set_resizable(False)
        self.set_skip_taskbar_hint(False)
        self.set_destroy_with_parent(True)
        self.get_style_context().add_class("nfile-copy-win")

        css = Gtk.CssProvider()
        css.load_from_data(
            b"""
            window.nfile-copy-win {
                background-color: #0d1426;
                color: #f1f5f9;
            }
            .nfile-copy-body {
                padding: 16px 20px 14px 20px;
            }
            .nfile-copy-heading {
                color: #f8fafc;
                font-size: 11.5pt;
                font-weight: 700;
            }
            .nfile-copy-route {
                color: #38bdf8;
                font-size: 8.8pt;
                font-weight: 600;
            }
            .nfile-copy-file {
                color: #cbd5e1;
                font-size: 8.8pt;
            }
            .nfile-copy-stats {
                color: #94a3b8;
                font-size: 8.4pt;
            }
            .nfile-copy-btn {
                background-image: none;
                background-color: rgba(30, 41, 59, 0.90);
                border: 1px solid rgba(148, 163, 184, 0.24);
                border-radius: 7px;
                color: #e2e8f0;
                padding: 5px 14px;
                font-size: 8.8pt;
                font-weight: 600;
                box-shadow: none;
            }
            .nfile-copy-btn:hover {
                background-color: rgba(56, 189, 248, 0.22);
                border-color: rgba(56, 189, 248, 0.50);
                color: #ffffff;
            }
            .nfile-copy-cancel:hover {
                background-color: rgba(239, 68, 68, 0.26);
                border-color: rgba(239, 68, 68, 0.55);
                color: #fecaca;
            }
            """
        )
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.connect("delete-event", self._on_delete)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.get_style_context().add_class("nfile-copy-body")
        self.add(root)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._heading = Gtk.Label(label="Preparing…", xalign=0)
        self._heading.get_style_context().add_class("nfile-copy-heading")
        self._pct_lbl = Gtk.Label(label="0%", xalign=1)
        self._pct_lbl.get_style_context().add_class("nfile-copy-heading")
        top.pack_start(self._heading, True, True, 0)
        top.pack_end(self._pct_lbl, False, False, 0)
        root.pack_start(top, False, False, 0)

        self._route_lbl = Gtk.Label(label="", xalign=0)
        self._route_lbl.get_style_context().add_class("nfile-copy-route")
        self._route_lbl.set_ellipsize(3)  # PANGO_ELLIPSIZE_END
        root.pack_start(self._route_lbl, False, False, 0)

        self._bar_frac = 0.0
        self._bar = Gtk.DrawingArea()
        self._bar.set_size_request(-1, 10)
        self._bar.connect("draw", self._draw_bar)
        root.pack_start(self._bar, False, False, 2)

        self._file_lbl = Gtk.Label(label="Scanning files…", xalign=0)
        self._file_lbl.get_style_context().add_class("nfile-copy-file")
        self._file_lbl.set_ellipsize(3)  # PANGO_ELLIPSIZE_END
        root.pack_start(self._file_lbl, False, False, 0)

        self._stats_lbl = Gtk.Label(label="", xalign=0)
        self._stats_lbl.get_style_context().add_class("nfile-copy-stats")
        root.pack_start(self._stats_lbl, False, False, 0)

        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btns.set_margin_top(4)
        self._hide_btn = Gtk.Button(label="Run in Background")
        self._hide_btn.get_style_context().add_class("nfile-copy-btn")
        self._hide_btn.connect("clicked", lambda *_: self._minimize_to_bg())
        self._cancel_btn = Gtk.Button(label="Cancel")
        self._cancel_btn.get_style_context().add_class("nfile-copy-btn")
        self._cancel_btn.get_style_context().add_class("nfile-copy-cancel")
        self._cancel_btn.connect("clicked", self._handle_cancel)
        btns.pack_end(self._cancel_btn, False, False, 0)
        btns.pack_end(self._hide_btn, False, False, 0)
        root.pack_start(btns, False, False, 0)

    def _draw_bar(self, w: Gtk.Widget, cr) -> bool:
        alloc = w.get_allocation()
        cr.set_source_rgba(0.12, 0.16, 0.26, 0.95)
        cr.rectangle(0, 0, alloc.width, alloc.height)
        cr.fill()
        fill_w = max(0.0, min(alloc.width, alloc.width * self._bar_frac))
        if fill_w > 0:
            cr.set_source_rgba(0.22, 0.74, 0.97, 0.98)
            cr.rectangle(0, 0, fill_w, alloc.height)
            cr.fill()
        return False

    def _minimize_to_bg(self) -> None:
        self._hidden_by_user = True
        self.hide()

    def _on_delete(self, *_args) -> bool:
        self._minimize_to_bg()
        return True

    def _handle_cancel(self, *_args) -> None:
        self._cancel_btn.set_sensitive(False)
        self._file_lbl.set_text("Cancelling…")
        self._on_cancel()

    def update_state(
        self,
        action: str,
        route: str,
        current_file: str,
        fraction: float,
        bytes_done: int,
        bytes_total: int,
        speed_bps: float,
        items_done: int,
        items_total: int,
    ) -> None:
        pct = int(round(max(0.0, min(1.0, fraction)) * 100))
        self._bar_frac = max(0.0, min(1.0, fraction))
        self._bar.queue_draw()
        self.set_title(f"{action} — {pct}%")
        self._heading.set_text(action)
        self._pct_lbl.set_text(f"{pct}%")
        if route:
            self._route_lbl.set_text(route)
            self._route_lbl.show()
        else:
            self._route_lbl.hide()
        self._file_lbl.set_text(current_file)

        parts = []
        if bytes_total > 0:
            parts.append(f"{fmt_size(bytes_done)} of {fmt_size(bytes_total)}")
        elif bytes_done > 0:
            parts.append(fmt_size(bytes_done))
        if speed_bps > 0:
            parts.append(f"{fmt_size(int(speed_bps))}/s")
        if speed_bps > 0 and bytes_total > bytes_done:
            parts.append(_fmt_eta((bytes_total - bytes_done) / speed_bps))
        if items_total > 0:
            parts.append(f"{items_done} of {items_total} item(s)")
        self._stats_lbl.set_text("  •  ".join(parts))

        if not self._hidden_by_user and not self.get_visible():
            self._cancel_btn.set_sensitive(True)
            self.show_all()

    def reset_for_new_op(self) -> None:
        self._hidden_by_user = False
        self._cancel_btn.set_sensitive(True)
        self._bar_frac = 0.0
        self._bar.queue_draw()

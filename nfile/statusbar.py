"""Bottom status bar with item/selection info, free space, view switcher & zoom slider."""
from __future__ import annotations

from typing import Callable, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

from nfile.utils import format_size


class StatusBar(Gtk.Box):
    def __init__(
        self,
        initial_view: str,
        initial_zoom: int,
        on_view_change: Callable[[str], None],
        on_zoom_change: Callable[[int], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.get_style_context().add_class("nfile-statusbar")
        self._on_view_change = on_view_change
        self._on_zoom_change = on_zoom_change
        self._updating = False

        self._info_lbl = Gtk.Label(label="Ready", xalign=0)
        self._info_lbl.get_style_context().add_class("nfile-status-text")
        self.pack_start(self._info_lbl, True, True, 2)

        # Bottom-right view switcher (Grid / List / Compact)
        vgroup = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        vgroup.get_style_context().add_class("nfile-view-group")
        self._view_btns: dict[str, Gtk.ToggleButton] = {}
        for mode, icon, tip in (
            ("grid", "view-grid-symbolic", "Icon Grid (Ctrl+1)"),
            ("list", "view-list-symbolic", "Detailed List (Ctrl+2)"),
            ("compact", "view-continuous-symbolic", "Compact List (Ctrl+3)"),
        ):
            btn = Gtk.ToggleButton()
            btn.get_style_context().add_class("nfile-view-btn")
            btn.set_tooltip_text(tip)
            btn.add(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU))
            btn.set_active(mode == initial_view)
            btn.connect("toggled", self._on_btn_toggled, mode)
            self._view_btns[mode] = btn
            vgroup.pack_start(btn, False, False, 0)
        self.pack_end(vgroup, False, False, 0)

        # Bottom-right zoom slider
        self._zoom = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 32, 128, 8)
        self._zoom.get_style_context().add_class("nfile-zoom")
        self._zoom.set_draw_value(False)
        self._zoom.set_size_request(96, -1)
        self._zoom.set_tooltip_text("Icon size (Ctrl+/Ctrl-)")
        self._zoom.set_value(initial_zoom)
        self._zoom.connect("value-changed", self._on_zoom_val)
        self.pack_end(self._zoom, False, False, 4)

    def _on_btn_toggled(self, btn: Gtk.ToggleButton, mode: str) -> None:
        if self._updating:
            return
        if not btn.get_active():
            if all(not b.get_active() for b in self._view_btns.values()):
                self._updating = True
                btn.set_active(True)
                self._updating = False
            return
        self._updating = True
        for m, b in self._view_btns.items():
            if m != mode:
                b.set_active(False)
        self._updating = False
        self._on_view_change(mode)

    def _on_zoom_val(self, scale: Gtk.Scale) -> None:
        if self._updating:
            return
        self._on_zoom_change(int(scale.get_value()))

    def set_view_mode(self, mode: str) -> None:
        self._updating = True
        for m, b in self._view_btns.items():
            b.set_active(m == mode)
        self._updating = False

    def set_zoom(self, size: int) -> None:
        self._updating = True
        self._zoom.set_value(max(32, min(128, size)))
        self._updating = False

    def update_info(
        self,
        total_items: int,
        selected_count: int = 0,
        selected_bytes: int = 0,
        free_bytes: Optional[int] = None,
        loading: bool = False,
    ) -> None:
        if loading and total_items == 0:
            self._info_lbl.set_text("Loading…")
            return
        parts = [f"1 item" if total_items == 1 else f"{total_items} items"]
        if selected_count > 0:
            if selected_bytes > 0:
                parts.append(f"{selected_count} selected ({format_size(selected_bytes)})")
            else:
                parts.append(f"{selected_count} selected")
        if free_bytes is not None:
            parts.append(f"{format_size(free_bytes)} free")
        if loading:
            parts.append("loading…")
        self._info_lbl.set_text("  ·  ".join(parts))

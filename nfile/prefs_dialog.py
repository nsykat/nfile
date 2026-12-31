"""Preferences dialog for nfile (Ctrl+,)."""
from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

from nfile.i18n import set_language, tr
from nfile.settings import Settings


class PreferencesDialog(Gtk.Dialog):
    def __init__(
        self,
        parent: Gtk.Window,
        settings: Settings,
        on_apply: Callable[[], None],
    ) -> None:
        super().__init__(
            title="nfile Preferences",
            transient_for=parent,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        self.settings = settings
        self._on_apply = on_apply
        self.set_default_size(440, 360)
        self.set_border_width(12)
        self.get_style_context().add_class("nfile-root")

        nb = Gtk.Notebook()
        nb.get_style_context().add_class("nfile-tabs")
        nb.append_page(self._build_appearance(), Gtk.Label(label=tr("Appearance")))
        nb.append_page(self._build_behavior(), Gtk.Label(label=tr("Behavior")))
        self.get_content_area().pack_start(nb, True, True, 0)

        close_btn = self.add_button(tr("Close"), Gtk.ResponseType.CLOSE)
        close_btn.get_style_context().add_class("nfile-tool")
        self.show_all()

    def _build_appearance(self) -> Gtk.Widget:
        grid = Gtk.Grid(column_spacing=14, row_spacing=12)
        grid.set_border_width(14)

        grid.attach(Gtk.Label(label="Theme (restart to switch):", xalign=0), 0, 0, 1, 1)
        theme_combo = Gtk.ComboBoxText()
        theme_combo.append("nos-dark", "NOS Dark Frosted Glass")
        theme_combo.append("system", "Follow System GTK Theme")
        theme_combo.set_active_id(str(self.settings.get("theme", "nos-dark")))
        theme_combo.connect("changed", lambda w: self.settings.set("theme", w.get_active_id() or "nos-dark"))
        grid.attach(theme_combo, 1, 0, 1, 1)

        grid.attach(Gtk.Label(label="Default View:", xalign=0), 0, 1, 1, 1)
        view_combo = Gtk.ComboBoxText()
        view_combo.append("grid", "Icon Grid")
        view_combo.append("list", "Detailed List")
        view_combo.append("compact", "Compact List")
        view_combo.set_active_id(str(self.settings.get("view_mode", "grid")))
        view_combo.connect("changed", lambda w: (self.settings.set("view_mode", w.get_active_id() or "grid"), self._on_apply()))
        grid.attach(view_combo, 1, 1, 1, 1)

        thumb_chk = Gtk.CheckButton(label="Show image & video thumbnails")
        thumb_chk.set_active(bool(self.settings.get("show_thumbnails", True)))
        thumb_chk.connect("toggled", lambda w: (self.settings.set("show_thumbnails", w.get_active()), self._on_apply()))
        grid.attach(thumb_chk, 0, 2, 2, 1)

        prev_chk = Gtk.CheckButton(label="Show right-side Preview Pane on startup")
        prev_chk.set_active(bool(self.settings.get("show_preview", False)))
        prev_chk.connect("toggled", lambda w: self.settings.set("show_preview", w.get_active()))
        grid.attach(prev_chk, 0, 3, 2, 1)

        dual_chk = Gtk.CheckButton(label="Open Dual-Pane Split View on startup")
        dual_chk.set_active(bool(self.settings.get("dual_pane", False)))
        dual_chk.connect("toggled", lambda w: self.settings.set("dual_pane", w.get_active()))
        grid.attach(dual_chk, 0, 4, 2, 1)

        return grid

    def _build_behavior(self) -> Gtk.Widget:
        grid = Gtk.Grid(column_spacing=14, row_spacing=12)
        grid.set_border_width(14)

        grid.attach(Gtk.Label(label="Open items with:", xalign=0), 0, 0, 1, 1)
        click_combo = Gtk.ComboBoxText()
        click_combo.append("double", "Double-click (Default)")
        click_combo.append("single", "Single-click")
        click_combo.set_active_id(str(self.settings.get("click_mode", "double")))
        click_combo.connect("changed", lambda w: (self.settings.set("click_mode", w.get_active_id() or "double"), self._on_apply()))
        grid.attach(click_combo, 1, 0, 1, 1)

        folders_chk = Gtk.CheckButton(label="Sort folders before files")
        folders_chk.set_active(bool(self.settings.get("folders_first", True)))
        folders_chk.connect("toggled", lambda w: (self.settings.set("folders_first", w.get_active()), self._on_apply()))
        grid.attach(folders_chk, 0, 1, 2, 1)

        hidden_chk = Gtk.CheckButton(label="Show hidden files by default")
        hidden_chk.set_active(bool(self.settings.get("show_hidden", False)))
        hidden_chk.connect("toggled", lambda w: (self.settings.set("show_hidden", w.get_active()), self._on_apply()))
        grid.attach(hidden_chk, 0, 2, 2, 1)

        grid.attach(Gtk.Label(label=f"{tr('Language')} (restart to apply):", xalign=0), 0, 3, 1, 1)
        lang_combo = Gtk.ComboBoxText()
        lang_combo.append("auto", "Auto (System)")
        lang_combo.append("en", "English")
        lang_combo.append("bn", "বাংলা (Bangla)")
        lang_combo.set_active_id(str(self.settings.get("language", "auto")))
        lang_combo.connect("changed", lambda w: (self.settings.set("language", w.get_active_id() or "auto"), set_language(w.get_active_id() or "auto"), self._on_apply()))
        grid.attach(lang_combo, 1, 3, 1, 1)

        return grid

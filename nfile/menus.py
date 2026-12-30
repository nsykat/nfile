"""Context menus for files, folders, and empty directory space."""
from __future__ import annotations

import os
from typing import Callable, List

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, Gtk

from nfile.model import FileEntry
from nfile.nos_integration import get_smart_actions, open_terminal_in


def _add_item(menu: Gtk.Menu, label: str, callback: Callable[[], None], sensitive: bool = True) -> None:
    item = Gtk.MenuItem(label=label)
    item.set_sensitive(sensitive)
    item.connect("activate", lambda *_: callback())
    menu.append(item)


def _add_sep(menu: Gtk.Menu) -> None:
    menu.append(Gtk.SeparatorMenuItem())


def _copy_text(text: str) -> None:
    clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    clip.set_text(text, -1)
    clip.store()


def build_context_menu(
    selected: List[FileEntry],
    current_path: str | None,
    show_hidden: bool,
    on_open: Callable[[FileEntry], None],
    on_open_with: Callable[[FileEntry], None],
    on_toggle_hidden: Callable[[], None],
    on_select_all: Callable[[], None],
    on_set_view: Callable[[str], None],
    on_set_sort: Callable[[str], None],
    on_add_bookmark: Callable[[FileEntry], None],
) -> Gtk.Menu:
    menu = Gtk.Menu()

    if selected:
        first = selected[0]
        _add_item(menu, "Open" if len(selected) == 1 else f"Open ({len(selected)})", lambda: [on_open(e) for e in selected])
        if len(selected) == 1:
            _add_item(menu, "Open With…", lambda: on_open_with(first))

            # NOS smart actions (auto-hidden on distros without NOS helpers)
            smart = get_smart_actions(first.path or "", first.is_dir)
            if smart:
                _add_sep(menu)
                for lbl, cb in smart:
                    _add_item(menu, lbl, cb)

            if first.is_dir:
                _add_sep(menu)
                _add_item(menu, "Add to Bookmarks", lambda: on_add_bookmark(first))
                if first.path:
                    _add_item(menu, "Open Terminal Here", lambda: open_terminal_in(first.path))

        _add_sep(menu)
        paths_text = "\n".join(e.path or e.uri for e in selected)
        _add_item(menu, "Copy Path" if len(selected) == 1 else "Copy Paths", lambda: _copy_text(paths_text))
    else:
        view_sub = Gtk.Menu()
        _add_item(view_sub, "Icon Grid", lambda: on_set_view("grid"))
        _add_item(view_sub, "Detailed List", lambda: on_set_view("list"))
        _add_item(view_sub, "Compact List", lambda: on_set_view("compact"))
        view_root = Gtk.MenuItem(label="View")
        view_root.set_submenu(view_sub)
        menu.append(view_root)

        sort_sub = Gtk.Menu()
        _add_item(sort_sub, "Name", lambda: on_set_sort("name"))
        _add_item(sort_sub, "Size", lambda: on_set_sort("size"))
        _add_item(sort_sub, "Type", lambda: on_set_sort("type"))
        _add_item(sort_sub, "Modified", lambda: on_set_sort("mtime"))
        sort_root = Gtk.MenuItem(label="Sort By")
        sort_root.set_submenu(sort_sub)
        menu.append(sort_root)

        _add_sep(menu)
        hidden_item = Gtk.CheckMenuItem(label="Show Hidden Files")
        hidden_item.set_active(show_hidden)
        hidden_item.connect("toggled", lambda *_: on_toggle_hidden())
        menu.append(hidden_item)

        _add_item(menu, "Select All", on_select_all)
        if current_path and os.path.isdir(current_path):
            _add_sep(menu)
            _add_item(menu, "Open Terminal Here", lambda: open_terminal_in(current_path))

    menu.show_all()
    return menu


def show_open_with_dialog(parent: Gtk.Window, entry: FileEntry) -> None:
    dlg = Gtk.AppChooserDialog.new_for_content_type(
        parent,
        Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        entry.content_type or "application/octet-stream",
    )
    dlg.set_title(f"Open '{entry.display_name}' With…")
    resp = dlg.run()
    if resp == Gtk.ResponseType.OK:
        app_info = dlg.get_app_info()
        if app_info is not None:
            try:
                app_info.launch_uris([entry.uri], None)
            except Exception:
                pass
    dlg.destroy()

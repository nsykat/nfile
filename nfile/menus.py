"""Context menus for files, folders, Trash, and empty directory space."""
from __future__ import annotations

import os
from typing import Callable, List

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk

from nfile.i18n import tr
from nfile.model import FileEntry
from nfile.nos_integration import get_smart_actions, open_terminal_in
from nfile.ops.archive import is_archive
from nfile.tags import TAG_COLORS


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


def _list_templates() -> List[tuple[str, str]]:
    tdir = os.path.expanduser("~/Templates")
    if not os.path.isdir(tdir):
        return []
    out = []
    try:
        for fn in sorted(os.listdir(tdir)):
            fp = os.path.join(tdir, fn)
            if os.path.isfile(fp) and not fn.startswith("."):
                out.append((fn, fp))
    except OSError:
        pass
    return out


def build_context_menu(
    selected: List[FileEntry],
    current_path: str | None,
    is_trash: bool,
    show_hidden: bool,
    can_paste: bool,
    undo_label: str | None,
    on_open: Callable[[FileEntry], None],
    on_open_with: Callable[[FileEntry], None],
    on_open_new_tab: Callable[[FileEntry], None] | None,
    on_open_other_pane: Callable[[FileEntry], None] | None,
    on_quick_look: Callable[[FileEntry], None] | None,
    on_new_folder: Callable[[], None],
    on_new_file: Callable[[str | None], None],
    on_cut: Callable[[List[FileEntry]], None],
    on_copy: Callable[[List[FileEntry]], None],
    on_paste: Callable[[str | None], None],
    on_duplicate: Callable[[List[FileEntry]], None],
    on_rename: Callable[[FileEntry], None],
    on_batch_rename: Callable[[List[FileEntry]], None] | None,
    on_compress: Callable[[List[FileEntry]], None] | None,
    on_extract: Callable[[FileEntry], None] | None,
    on_properties: Callable[[FileEntry], None] | None,
    on_deep_search: Callable[[], None] | None,
    on_trash: Callable[[List[FileEntry]], None],
    on_delete_perm: Callable[[List[FileEntry]], None],
    on_restore: Callable[[List[FileEntry]], None],
    on_empty_trash: Callable[[], None],
    on_undo: Callable[[], None],
    on_toggle_hidden: Callable[[], None],
    on_select_all: Callable[[], None],
    on_set_view: Callable[[str], None],
    on_set_sort: Callable[[str], None],
    on_add_bookmark: Callable[[FileEntry], None],
    on_set_tag: Callable[[List[FileEntry], str | None], None] | None = None,
    current_tag: str | None = None,
) -> Gtk.Menu:
    menu = Gtk.Menu()

    if is_trash:
        if selected:
            _add_item(menu, "Restore", lambda: on_restore(selected))
            _add_item(menu, "Delete Permanently", lambda: on_delete_perm(selected))
            _add_sep(menu)
        _add_item(menu, "Empty Trash", on_empty_trash)
        _add_sep(menu)
        _add_item(menu, "Select All", on_select_all)
        menu.show_all()
        return menu

    if selected:
        first = selected[0]
        _add_item(
            menu,
            "Open" if len(selected) == 1 else f"Open ({len(selected)})",
            lambda: [on_open(e) for e in selected],
        )
        if len(selected) == 1:
            _add_item(menu, "Open With…", lambda: on_open_with(first))
            if first.is_dir and on_open_new_tab is not None:
                _add_item(menu, "Open in New Tab", lambda: on_open_new_tab(first))
            if first.is_dir and on_open_other_pane is not None:
                _add_item(menu, "Open in Other Pane", lambda: on_open_other_pane(first))
            if on_quick_look is not None:
                _add_item(menu, "Quick Look  (Space)", lambda: on_quick_look(first))
            smart = get_smart_actions(first.path or "", first.is_dir)
            if smart:
                _add_sep(menu)
                for lbl, cb in smart:
                    _add_item(menu, lbl, cb)

        _add_sep(menu)
        _add_item(menu, "Cut", lambda: on_cut(selected))
        _add_item(menu, "Copy", lambda: on_copy(selected))
        if len(selected) == 1 and first.is_dir and can_paste:
            _add_item(menu, "Paste Into Folder", lambda: on_paste(first.uri))
        _add_item(menu, "Duplicate", lambda: on_duplicate(selected))

        _add_sep(menu)
        if len(selected) == 1:
            _add_item(menu, "Rename…  (F2)", lambda: on_rename(first))
        elif len(selected) > 1 and on_batch_rename is not None:
            _add_item(menu, f"Batch Rename ({len(selected)})…", lambda: on_batch_rename(selected))
        if on_compress is not None:
            _add_item(menu, "Compress…", lambda: on_compress(selected))
        if len(selected) == 1 and not first.is_dir and is_archive(first.path) and on_extract is not None:
            _add_item(menu, "Extract Here", lambda: on_extract(first))
        _add_item(menu, "Move to Trash  (Del)", lambda: on_trash(selected))
        _add_item(menu, "Delete Permanently", lambda: on_delete_perm(selected))

        _add_sep(menu)
        paths_text = "\n".join(e.path or e.uri for e in selected)
        _add_item(menu, tr("Copy Path") if len(selected) == 1 else "Copy Paths", lambda: _copy_text(paths_text))
        if on_set_tag is not None:
            tag_sub = Gtk.Menu()
            for tkey, tname, thex in TAG_COLORS:
                mi = Gtk.MenuItem()
                lbl = Gtk.Label(xalign=0)
                mark = " ✓" if current_tag == tkey else ""
                lbl.set_markup(f'<span foreground="{thex}">●</span>  {tr(tname)}{mark}')
                mi.add(lbl)
                mi.connect("activate", lambda _w, k=tkey: on_set_tag(selected, k))
                tag_sub.append(mi)
            _add_sep(tag_sub)
            _add_item(tag_sub, tr("Clear Tag"), lambda: on_set_tag(selected, None))
            tag_root = Gtk.MenuItem(label=tr("Tags"))
            tag_root.set_submenu(tag_sub)
            menu.append(tag_root)
        if len(selected) == 1 and first.is_dir:
            _add_item(menu, "Add to Bookmarks", lambda: on_add_bookmark(first))
            if first.path:
                _add_item(menu, "Open Terminal Here", lambda: open_terminal_in(first.path))
        if len(selected) == 1 and on_properties is not None:
            _add_sep(menu)
            _add_item(menu, "Properties…  (Alt+Enter)", lambda: on_properties(first))
    else:
        _add_item(menu, "New Folder…", on_new_folder)

        new_doc_sub = Gtk.Menu()
        _add_item(new_doc_sub, "Empty File", lambda: on_new_file(None))
        templates = _list_templates()
        if templates:
            _add_sep(new_doc_sub)
            for tname, tpath in templates:
                _add_item(new_doc_sub, tname, lambda tp=tpath: on_new_file(tp))
        new_doc_root = Gtk.MenuItem(label="New Document")
        new_doc_root.set_submenu(new_doc_sub)
        menu.append(new_doc_root)

        _add_sep(menu)
        _add_item(menu, "Paste", lambda: on_paste(None), sensitive=can_paste)
        if undo_label:
            _add_item(menu, f"Undo {undo_label}", on_undo)

        _add_sep(menu)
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
            if on_deep_search is not None:
                _add_item(menu, "Search Subfolders…  (Ctrl+Shift+F)", on_deep_search)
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

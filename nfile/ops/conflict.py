"""File name conflict resolution dialog (Replace / Skip / Keep Both)."""
from __future__ import annotations

from typing import Tuple

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

from nfile.utils import format_mtime, format_size


def ask_conflict(
    parent: Gtk.Window,
    src_name: str,
    src_size: int,
    src_mtime: int,
    dst_size: int,
    dst_mtime: int,
) -> Tuple[str, bool]:
    """Ask user how to resolve a filename collision.

    Returns (action, apply_to_all) where action in {'replace', 'skip', 'keep', 'cancel'}.
    """
    dlg = Gtk.Dialog(
        title="File Already Exists",
        transient_for=parent,
        flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
    )
    dlg.set_default_size(440, -1)
    dlg.set_border_width(12)

    box = dlg.get_content_area()
    box.set_spacing(10)

    hdr = Gtk.Label(
        label=f'"{src_name}" already exists in this folder.',
        xalign=0,
    )
    hdr.set_line_wrap(True)
    hdr.set_markup(f'<b>"{src_name}"</b> already exists in this folder.')
    box.pack_start(hdr, False, False, 0)

    cmp_lbl = Gtk.Label(
        label=(
            f"Incoming:  {format_size(src_size)}  ·  Modified {format_mtime(src_mtime)}\n"
            f"Existing:  {format_size(dst_size)}  ·  Modified {format_mtime(dst_mtime)}"
        ),
        xalign=0,
    )
    box.pack_start(cmp_lbl, False, False, 2)

    apply_all = Gtk.CheckButton(label="Apply this action to all remaining conflicts")
    box.pack_start(apply_all, False, False, 4)

    dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
    dlg.add_button("Skip", 1)
    dlg.add_button("Keep Both", 2)
    dlg.add_button("Replace", 3)
    dlg.set_default_response(2)
    dlg.show_all()
    resp = dlg.run()
    all_flag = apply_all.get_active()
    dlg.destroy()

    if resp == 3:
        return "replace", all_flag
    if resp == 2:
        return "keep", all_flag
    if resp == 1:
        return "skip", all_flag
    return "cancel", False

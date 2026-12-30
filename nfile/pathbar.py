"""Interactive breadcrumb path bar with Ctrl+L editable mode & Tab completion."""
from __future__ import annotations

import os
from typing import Callable, List
from urllib.parse import unquote, urlparse

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk


class PathBar(Gtk.Stack):
    def __init__(self, on_navigate: Callable[[str], None]) -> None:
        super().__init__()
        self._on_navigate = on_navigate
        self._current_uri = ""
        self.set_transition_type(Gtk.StackTransitionType.NONE)
        self.set_hexpand(True)
        self.set_valign(Gtk.Align.CENTER)

        # Breadcrumb mode
        crumb_outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        crumb_outer.set_valign(Gtk.Align.CENTER)
        crumb_outer.get_style_context().add_class("nfile-pathbar")
        self._crumb_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self._crumb_box.set_valign(Gtk.Align.CENTER)
        crumb_outer.pack_start(self._crumb_box, False, False, 0)

        # Clicking empty space switches to editable entry
        spacer_ev = Gtk.EventBox()
        spacer_ev.set_visible_window(False)
        spacer_ev.connect("button-press-event", lambda *_: self.enter_edit_mode())
        crumb_outer.pack_start(spacer_ev, True, True, 0)

        edit_btn = Gtk.Button()
        edit_btn.get_style_context().add_class("nfile-crumb")
        edit_btn.set_tooltip_text("Edit location (Ctrl+L)")
        edit_btn.add(Gtk.Image.new_from_icon_name("document-edit-symbolic", Gtk.IconSize.MENU))
        edit_btn.connect("clicked", lambda *_: self.enter_edit_mode())
        crumb_outer.pack_end(edit_btn, False, False, 0)
        self.add_named(crumb_outer, "crumbs")

        # Editable text entry mode
        self._entry = Gtk.Entry()
        self._entry.set_valign(Gtk.Align.CENTER)
        self._entry.get_style_context().add_class("nfile-entry")
        self._entry.connect("activate", self._on_activate)
        self._entry.connect("key-press-event", self._on_entry_key)
        self._entry.connect("focus-out-event", lambda *_: self._leave_edit_mode())
        self.add_named(self._entry, "entry")

        self.set_visible_child_name("crumbs")

    def set_uri(self, uri_or_path: str) -> None:
        self._current_uri = uri_or_path
        for ch in self._crumb_box.get_children():
            self._crumb_box.remove(ch)

        if uri_or_path.startswith("trash:///"):
            self._add_crumb("Trash", "trash:///", active=True)
        elif uri_or_path.startswith("file://") or uri_or_path.startswith("/"):
            path = unquote(urlparse(uri_or_path).path) if uri_or_path.startswith("file://") else uri_or_path
            path = os.path.normpath(path)
            home = os.path.expanduser("~")
            crumbs: List[tuple[str, str]] = []
            if path == home or path.startswith(home + os.sep):
                crumbs.append(("Home", home))
                rel = path[len(home):].strip("/")
                acc = home
                if rel:
                    for part in rel.split("/"):
                        acc = os.path.join(acc, part)
                        crumbs.append((part, acc))
            else:
                crumbs.append(("/", "/"))
                acc = ""
                for part in path.strip("/").split("/"):
                    if not part:
                        continue
                    acc = acc + "/" + part
                    crumbs.append((part, acc))

            for idx, (label, target) in enumerate(crumbs):
                if idx > 0:
                    sep = Gtk.Label(label="›")
                    sep.get_style_context().add_class("nfile-crumb-sep")
                    self._crumb_box.pack_start(sep, False, False, 0)
                self._add_crumb(label, target, active=(idx == len(crumbs) - 1))
        else:
            self._add_crumb(uri_or_path, uri_or_path, active=True)

        self._crumb_box.show_all()

    def _add_crumb(self, label: str, target: str, active: bool = False) -> None:
        btn = Gtk.Button(label=label)
        ctx = btn.get_style_context()
        ctx.add_class("nfile-crumb")
        if active:
            ctx.add_class("nfile-crumb-active")
        btn.connect("clicked", lambda _b, t=target: self._on_navigate(t))
        self._crumb_box.pack_start(btn, False, False, 0)

    def enter_edit_mode(self) -> None:
        if self._current_uri.startswith("file://"):
            text = unquote(urlparse(self._current_uri).path)
        else:
            text = self._current_uri
        self._entry.set_text(text)
        self.set_visible_child_name("entry")
        self._entry.grab_focus()
        self._entry.select_region(0, -1)

    def _leave_edit_mode(self) -> bool:
        self.set_visible_child_name("crumbs")
        return False

    def _on_activate(self, _entry: Gtk.Entry) -> None:
        raw = self._entry.get_text().strip()
        if raw:
            expanded = os.path.expanduser(raw)
            self._on_navigate(expanded if raw.startswith("~") else raw)
        self._leave_edit_mode()

    def _on_entry_key(self, _entry: Gtk.Entry, event: Gdk.EventKey) -> bool:
        if event.keyval == Gdk.KEY_Escape:
            self._leave_edit_mode()
            return True
        if event.keyval == Gdk.KEY_Tab:
            self._autocomplete()
            return True
        return False

    def _autocomplete(self) -> None:
        raw = os.path.expanduser(self._entry.get_text())
        if not raw.startswith("/"):
            return
        parent = raw if raw.endswith("/") else os.path.dirname(raw)
        prefix = "" if raw.endswith("/") else os.path.basename(raw)
        if not os.path.isdir(parent):
            return
        try:
            matches = sorted(
                name for name in os.listdir(parent)
                if name.startswith(prefix) and os.path.isdir(os.path.join(parent, name))
            )
        except OSError:
            return
        if not matches:
            return
        if len(matches) == 1:
            completed = os.path.join(parent, matches[0]) + "/"
        else:
            common = os.path.commonprefix(matches)
            completed = os.path.join(parent, common)
        self._entry.set_text(completed)
        self._entry.set_position(-1)

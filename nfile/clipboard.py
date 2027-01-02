"""Cross-app file clipboard compatible with Nemo, PCManFM, Nautilus, and Dolphin.

Uses `x-special/gnome-copied-files` + `text/uri-list` atoms so files copied or
cut in another file manager paste cleanly into nfile and vice versa.
"""
from __future__ import annotations

import json
import os
from typing import List, Tuple

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk

_GNOME_TARGET = Gdk.Atom.intern("x-special/gnome-copied-files", False)
_URI_TARGET = Gdk.Atom.intern("text/uri-list", False)


def _shared_clip_path() -> str:
    xdg = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(xdg, "nfile", "clipboard.json")


def _write_shared_clip(action: str, uris: List[str]) -> None:
    try:
        path = _shared_clip_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"action": action, "uris": uris}, fh)
        os.replace(tmp, path)
    except OSError:
        pass


def _read_shared_clip() -> Tuple[str, List[str]]:
    try:
        path = _shared_clip_path()
        if not os.path.isfile(path):
            return "copy", []
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            act = "cut" if data.get("action") == "cut" else "copy"
            uris = [str(u) for u in data.get("uris", []) if isinstance(u, str) and "://" in u]
            return act, uris
    except Exception:
        pass
    return "copy", []


def format_gnome_payload(action: str, uris: List[str]) -> bytes:
    """Format 'copy\\nfile:///a\\nfile:///b' bytes for clipboard."""
    act = "cut" if action == "cut" else "copy"
    body = "\n".join([act] + [u for u in uris if u])
    return body.encode("utf-8")


def parse_gnome_payload(data: bytes) -> Tuple[str, List[str]]:
    """Parse x-special/gnome-copied-files bytes into (action, [uris])."""
    text = data.decode("utf-8", errors="replace").replace("\r\n", "\n")
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    if not lines:
        return "copy", []
    action = "cut" if lines[0] == "cut" else "copy"
    uris = [ln for ln in lines[1:] if "://" in ln]
    return action, uris


def parse_uri_list(text: str) -> List[str]:
    """Parse RFC 2483 text/uri-list string."""
    out: List[str] = []
    for ln in text.replace("\r\n", "\n").split("\n"):
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        if "://" in ln:
            out.append(ln)
    return out


class FileClipboard:
    def __init__(self) -> None:
        self._clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        self._fallback_action = "copy"
        self._fallback_uris: List[str] = []

    def set_files(self, action: str, uris: List[str]) -> None:
        uris = [u for u in uris if u]
        if not uris:
            return
        act = "cut" if action == "cut" else "copy"
        self._fallback_action = act
        self._fallback_uris = list(uris)
        _write_shared_clip(act, uris)

        gnome_bytes = format_gnome_payload(act, uris)
        uri_bytes = ("\r\n".join(uris) + "\r\n").encode("utf-8")

        targets = [
            Gtk.TargetEntry.new("x-special/gnome-copied-files", 0, 1),
            Gtk.TargetEntry.new("text/uri-list", 0, 2),
        ]

        def _get_cb(_clip, sel_data, info, _data) -> None:
            if info == 1:
                sel_data.set(_GNOME_TARGET, 8, gnome_bytes)
            elif info == 2:
                sel_data.set(_URI_TARGET, 8, uri_bytes)

        def _clear_cb(_clip, _data) -> None:
            pass

        self._clip.set_with_data(targets, _get_cb, _clear_cb, None)
        self._clip.store()

    def get_files(self) -> Tuple[str, List[str]]:
        sel = self._clip.wait_for_contents(_GNOME_TARGET)
        if sel is not None and sel.get_data():
            act, uris = parse_gnome_payload(sel.get_data())
            if uris:
                return act, uris
        uri_sel = self._clip.wait_for_contents(_URI_TARGET)
        if uri_sel is not None and uri_sel.get_data():
            uris = parse_uri_list(uri_sel.get_data().decode("utf-8", errors="replace"))
            if uris:
                return "copy", uris
        if self._fallback_uris:
            return self._fallback_action, list(self._fallback_uris)
        s_act, s_uris = _read_shared_clip()
        if s_uris:
            return s_act, s_uris
        return "copy", []

    def has_files(self) -> bool:
        _, uris = self.get_files()
        return bool(uris)

    def clear_cut_state(self) -> None:
        if self._fallback_action == "cut":
            self._fallback_action = "copy"
            self._fallback_uris = []
        s_act, _ = _read_shared_clip()
        if s_act == "cut":
            _write_shared_clip("copy", [])

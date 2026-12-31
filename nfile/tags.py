"""Persistent macOS Finder-style color tags for files and folders."""
from __future__ import annotations

import json
import os
from typing import Dict, List

TAG_COLORS: List[tuple[str, str, str]] = [
    ("red", "Red", "#ef4444"),
    ("orange", "Orange", "#f97316"),
    ("yellow", "Yellow", "#eab308"),
    ("green", "Green", "#22c55e"),
    ("blue", "Blue", "#3b82f6"),
    ("purple", "Purple", "#a855f7"),
    ("gray", "Gray", "#94a3b8"),
]

TAG_HEX: Dict[str, str] = {k: hx for k, _, hx in TAG_COLORS}
TAG_DOT: Dict[str, str] = {k: "●" for k, _, _ in TAG_COLORS}


def default_tags_path() -> str:
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(xdg, "nfile", "tags.json")


class TagStore:
    def __init__(self, path: str | None = None) -> None:
        self.path = path or default_tags_path()
        self._map: Dict[str, str] = {}
        self.load()

    def load(self) -> None:
        if not os.path.isfile(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                self._map = {str(k): str(v) for k, v in data.items() if str(v) in TAG_HEX}
        except Exception:
            pass

    def save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self._map, fh, indent=2, sort_keys=True)
            os.replace(tmp, self.path)
        except Exception:
            pass

    def get(self, uri: str) -> str | None:
        return self._map.get(uri)

    def set(self, uri: str, color: str | None) -> None:
        if color and color in TAG_HEX:
            self._map[uri] = color
        else:
            self._map.pop(uri, None)
        self.save()

    def uris_for(self, color: str) -> List[str]:
        return [u for u, c in sorted(self._map.items()) if c == color]

    def active_colors(self) -> List[tuple[str, str, str]]:
        present = set(self._map.values())
        return [t for t in TAG_COLORS if t[0] in present]

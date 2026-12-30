"""JSON settings manager stored in ~/.config/nfile/settings.json."""
from __future__ import annotations

import json
import os
from typing import Any, Dict

DEFAULT_SETTINGS: Dict[str, Any] = {
    "theme": "nos-dark",          # "nos-dark" or "system"
    "view_mode": "grid",          # "grid", "list", or "compact"
    "icon_size": 64,              # 32..128
    "sort_by": "name",            # "name", "size", "type", "mtime"
    "sort_asc": True,
    "folders_first": True,
    "show_hidden": False,
    "show_thumbnails": True,
    "click_mode": "double",       # "double" (default) or "single"
    "window_width": 1060,
    "window_height": 680,
    "sidebar_width": 220,
    "show_preview": False,
    "dual_pane": False,
    "terminal_cmd": "",           # auto-detect if blank
}


def config_path() -> str:
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(xdg, "nfile", "settings.json")


class Settings:
    def __init__(self, path: str | None = None) -> None:
        self.path = path or config_path()
        self.data: Dict[str, Any] = dict(DEFAULT_SETTINGS)
        self.load()

    def load(self) -> None:
        if not os.path.isfile(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                for key, val in loaded.items():
                    if key in DEFAULT_SETTINGS:
                        self.data[key] = val
        except Exception:
            pass

    def save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, indent=2, sort_keys=True)
            os.replace(tmp, self.path)
        except Exception:
            pass

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, DEFAULT_SETTINGS.get(key, default))

    def set(self, key: str, value: Any, autosave: bool = True) -> None:
        self.data[key] = value
        if autosave:
            self.save()

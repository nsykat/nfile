"""Persistent desktop icon positions, view size, sorting, and grid options."""
from __future__ import annotations

import json
import os
from typing import Dict, Tuple

GRID_W = 104
GRID_H = 98
ORIGIN_X = 20
ORIGIN_Y = 48  # Safe clearance below 28px NOS top menu bar


def default_positions_path() -> str:
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(xdg, "nfile", "desktop_positions.json")


def snap_to_grid(x: int, y: int, max_w: int = 1920, max_h: int = 1080) -> Tuple[int, int]:
    col = max(0, round((x - ORIGIN_X) / GRID_W))
    row = max(0, round((y - ORIGIN_Y) / GRID_H))
    sx = ORIGIN_X + col * GRID_W
    sy = ORIGIN_Y + row * GRID_H
    sx = max(ORIGIN_X, min(sx, max(ORIGIN_X, max_w - GRID_W)))
    sy = max(ORIGIN_Y, min(sy, max(ORIGIN_Y, max_h - GRID_H - 64)))
    return sx, sy


def next_free_slot(
    used: set[Tuple[int, int]],
    screen_h: int,
    screen_w: int = 1920,
) -> Tuple[int, int]:
    """Find next free top-to-bottom column slot (classic PCManFM/Windows order)."""
    max_rows = max(1, (screen_h - ORIGIN_Y - 76) // GRID_H)
    max_cols = max(1, (screen_w - ORIGIN_X) // GRID_W)
    for col in range(max_cols):
        for row in range(max_rows):
            pos = (ORIGIN_X + col * GRID_W, ORIGIN_Y + row * GRID_H)
            if pos not in used:
                return pos
    return ORIGIN_X, ORIGIN_Y


class DesktopPositions:
    def __init__(self, path: str | None = None) -> None:
        self.path = path or default_positions_path()
        self.coords: Dict[str, Tuple[int, int]] = {}
        self.snap: bool = True
        self.auto_arrange: bool = False
        self.show_icons: bool = True
        self.show_my_pc: bool = True
        self.show_trash: bool = True
        self.show_documents: bool = True
        self.show_home: bool = False
        self.show_volumes: bool = False
        self.icon_size: int = 48  # 64 large, 48 medium, 32 small
        self.sort_by: str = "name"  # "name", "size", "type", "mtime"
        self.load()

    def load(self) -> None:
        if not os.path.isfile(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                self.snap = bool(data.get("snap", True))
                self.auto_arrange = bool(data.get("auto_arrange", False))
                self.show_icons = bool(data.get("show_icons", True))
                self.show_my_pc = bool(data.get("show_my_pc", True))
                self.show_trash = bool(data.get("show_trash", True))
                self.show_documents = bool(data.get("show_documents", True))
                self.show_home = bool(data.get("show_home", False))
                self.show_volumes = bool(data.get("show_volumes", False))
                sz = int(data.get("icon_size", 48))
                self.icon_size = sz if sz in (32, 48, 64) else 48
                sb = str(data.get("sort_by", "name"))
                self.sort_by = sb if sb in ("name", "size", "type", "mtime") else "name"
                raw = data.get("items", {})
                if isinstance(raw, dict):
                    for k, v in raw.items():
                        if isinstance(v, list) and len(v) == 2:
                            self.coords[str(k)] = (int(v[0]), int(v[1]))
        except Exception:
            pass

    def save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            payload = {
                "snap": self.snap,
                "auto_arrange": self.auto_arrange,
                "show_icons": self.show_icons,
                "show_my_pc": self.show_my_pc,
                "show_trash": self.show_trash,
                "show_documents": self.show_documents,
                "show_home": self.show_home,
                "show_volumes": self.show_volumes,
                "icon_size": self.icon_size,
                "sort_by": self.sort_by,
                "items": {k: [x, y] for k, (x, y) in self.coords.items()},
            }
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2, sort_keys=True)
            os.replace(tmp, self.path)
        except Exception:
            pass

    def get(self, key: str) -> Tuple[int, int] | None:
        return self.coords.get(key)

    def set(self, key: str, x: int, y: int) -> None:
        self.coords[key] = (int(x), int(y))

    def clear_all(self) -> None:
        self.coords.clear()

"""Optional NOS desktop integrations (auto-detected at runtime).

nfile remains 100% portable on Debian/Ubuntu/Mint; NOS-specific menu actions
appear only when the corresponding helper exists on the system.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from typing import List, Tuple

_EXE_EXTS = (".exe", ".msi")
_INSTALL_EXTS = (".deb", ".tar.gz", ".tgz", ".tar.xz")
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")


def _find_helper(name: str) -> str | None:
    path = shutil.which(name)
    if path:
        return path
    local = os.path.join("/usr/local/bin", name)
    if os.path.isfile(local) and os.access(local, os.X_OK):
        return local
    return None


def get_terminal_cmd() -> List[str]:
    """Find the best available terminal emulator."""
    for cmd in ("lxterminal", "xfce4-terminal", "gnome-terminal", "konsole", "mate-terminal", "xterm"):
        found = _find_helper(cmd)
        if found:
            return [found]
    return ["x-terminal-emulator"]


def open_terminal_in(directory: str) -> None:
    term = get_terminal_cmd()
    try:
        subprocess.Popen(
            term,
            cwd=directory if directory and os.path.isdir(directory) else os.path.expanduser("~"),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def get_smart_actions(path: str, is_dir: bool) -> List[Tuple[str, callable]]:
    """Return list of (label, callback) NOS smart actions for a file path."""
    if is_dir or not path:
        return []
    low = path.lower()
    actions: List[Tuple[str, callable]] = []

    exe_runner = _find_helper("nos-exe-runner")
    if exe_runner and low.endswith(_EXE_EXTS):
        actions.append((
            "Run with Wine (NOS)",
            lambda p=path, exe=exe_runner: subprocess.Popen(
                [exe, p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            ),
        ))

    sw_center = _find_helper("nos-software-center")
    if sw_center and low.endswith(_INSTALL_EXTS):
        actions.append((
            "Open NOS Software Center",
            lambda exe=sw_center: subprocess.Popen(
                [exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            ),
        ))

    snip_edit = _find_helper("nos-snip-edit")
    if snip_edit and low.endswith(_IMAGE_EXTS):
        actions.append((
            "Edit in NOS Snip & Edit",
            lambda p=path, exe=snip_edit: subprocess.Popen(
                [exe, p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            ),
        ))

    if low.endswith(_IMAGE_EXTS) and _find_helper("feh"):
        actions.append((
            "Set as Desktop Wallpaper",
            lambda p=path: _set_wallpaper(p),
        ))

    return actions


def _set_wallpaper(path: str) -> None:
    feh = _find_helper("feh")
    if feh:
        subprocess.Popen([feh, "--bg-fill", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pcmanfm = _find_helper("pcmanfm")
    if pcmanfm:
        subprocess.Popen([pcmanfm, "--set-wallpaper", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wp_state = os.path.expanduser("~/.config/nos-wallpaper")
        os.makedirs(os.path.dirname(wp_state), exist_ok=True)
        with open(wp_state, "w", encoding="utf-8") as fh:
            fh.write(path + "\n")
    except Exception:
        pass

# nfile

**Lightweight, dark frosted-glass GTK 3 file manager for [NOS](https://nos.nsykat.com/) and any Debian/Ubuntu/Linux Mint desktop.**

![Version](https://img.shields.io/badge/version-1.3.0-0ea5e9?style=flat-square)
![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20GTK%203-1d4ed8?style=flat-square)
![License](https://img.shields.io/badge/license-GPL--3.0-22c55e?style=flat-square)

---

## Features

- **Modern NOS Dark-Glass UI** — macOS-style traffic lights, compact header bar, inline `Search <folder>…`, slim action/command bar, and seamless `#0d1426` dark slate theme (or follow your system GTK theme).
- **1 / 2 / 4-Pane Layouts** — Switch between **Single**, **2 Side-by-Side (`F3`)**, **2 Top / Bottom**, and **4-Pane Quad Grid (`Ctrl+Shift+4`)** inside any tab.
- **Tabs & Windows** — Dynamic folder/home/trash icons, `+` new-tab button, and right-click tab menu (`Detach to New Window`, `Duplicate Tab`, `Close Other Tabs`).
- **Right-Side Preview Pane (`F9`) & Quick Look (`Space`)** — Images with dimensions, text/code preview, optional PDF preview, folder item counts, and file metadata.
- **Color Tags (macOS Finder-style)** — Right-click any file or folder → **Tags** (`Red`, `Orange`, `Yellow`, `Green`, `Blue`, `Purple`, `Gray`), shown live in the sidebar.
- **Properties (`Alt+Enter`) with `Open With` Tab** — View details, edit POSIX permissions, compute MD5/SHA-1/SHA-256 checksums, and change the **default application** (`Set as Default`) right inside Properties.
- **Power File Ops** — Cross-app clipboard, Drag & Drop across panes, Undo/Redo (`Ctrl+Z` / `Ctrl+Shift+Z`), conflict resolution dialog, Batch Rename, Archives (`.zip`, `.tar.gz`, `.tar.xz`, `.7z`), Deep Search (`Ctrl+Shift+F`), and GVFS Network (`smb://`, `sftp://`, `ftp://`, `dav://`).
- **Built-in Desktop Mode (`nfile --desktop`)** — Free-movable snap-to-grid icons, collision protection, configurable **Trash / Documents / Home** icons, screen-resize wallpaper scaling, and a dark-glass **Wallpaper Picker** with live thumbnail cards.
- **English & Bangla (`bn`)** — Switchable in **Preferences (`Ctrl+,`) → Behavior → Language** (auto-detects `bn_*` system locale).
- **Window State Memory** — Remembers maximized/normal state and last normal dimensions like Windows Explorer.

---

## Install

### On NOS (Automatic OTA Updates)
`nfile` is published directly in the official NOS APT repository:
```bash
sudo apt update && sudo apt install -y nfile
```

### On Debian / Ubuntu / Linux Mint
Download the latest `.deb` from [GitHub Releases](https://github.com/nsykat/nfile/releases/latest):
```bash
curl -fL https://github.com/nsykat/nfile/releases/download/v1.3.0/nfile_1.3.0_all.deb -o /tmp/nfile.deb
sudo apt install -y /tmp/nfile.deb
```

### Desktop Mode (Optional)
```bash
nfile --desktop &
```

---

## Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `Ctrl+T` / `Ctrl+W` | New tab / Close tab |
| `Ctrl+N` | New window |
| `F3` | Toggle 2-pane side-by-side split view |
| `Ctrl+Shift+4` | Toggle 4-pane quad grid |
| `Ctrl+Tab` | Cycle active pane / tab |
| `F5` / `F6` | Copy / Move to next pane (or refresh in single pane) |
| `F9` | Toggle right-side Preview Pane |
| `Space` | Quick Look |
| `Ctrl+F` / `Ctrl+Shift+F` | Focus inline filter / Deep search |
| `Ctrl+L` | Edit path bar |
| `Ctrl+H` | Toggle hidden files |
| `Ctrl+D` | Duplicate selected item(s) |
| `Ctrl+Shift+C` | Copy path(s) |
| `Ctrl+Shift+N` | New folder |
| `F2` | Rename |
| `F4` | Open Terminal here |
| `Alt+Enter` | Properties (`General`, `Open With`, `Permissions`, `Checksums`) |
| `Ctrl+K` | Connect to Server (GVFS) |
| `Ctrl+,` | Preferences |
| `Ctrl+1` / `2` / `3` | Grid / Details list / Compact view |
| `Ctrl++` / `-` / `0` | Zoom in / out / reset |
| `Delete` / `Shift+Delete` | Trash / Delete permanently |
| `Ctrl+Z` / `Ctrl+Shift+Z` | Undo / Redo |

---

## License

GPL-3.0-or-later — Part of the **NOS** ecosystem by **SOFTOPARKBD**.

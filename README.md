<p align="center">
  <img src="data/icons/hicolor/scalable/apps/org.nos.NFile.svg" width="96" height="96" alt="nfile icon" />
</p>

<h1 align="center">nfile</h1>

<p align="center">
  Lightweight dark frosted-glass GTK 3 file manager by <strong>SOFTOPARKBD / NOS</strong>.<br/>
  Built to be fast on low-RAM PCs and portable across Debian, Ubuntu, Linux Mint, and NOS.
</p>

---

## Features (v0.1.0 — Browsing MVP)

- **Fast & non-blocking:** Async batched folder loading (`GIO/GVFS`) + debounced live file monitor.
- **macOS + NOS dark frosted-glass UI** (optional system-theme fallback).
- **Views & bottom-right controls:** Icon Grid (`Ctrl+1`), Detailed List (`Ctrl+2`), Compact List (`Ctrl+3`) + live Icon Zoom slider.
- **Breadcrumb path bar:** Click segments to jump or press `Ctrl+L` to edit with Tab completion.
- **Sidebar:** Favorites, GTK Bookmarks (`~/.config/gtk-3.0/bookmarks`), live mounted Devices (with eject/unmount), and Trash.
- **Background thumbnails:** Cached in `~/.cache/thumbnails` with optional `ffmpegthumbnailer` video support.
- **Double-click to open** by default (single-click configurable) + **Open With…** chooser (`Gio.AppInfo`).
- **Auto-detected NOS extras:** Run `.exe`/`.msi` with Wine (`nos-exe-runner`), open Software Center for `.deb`/`.tar.gz`, edit images in NOS Snip & Edit, and set wallpaper.

## Coming Next

- **0.2:** Cross-app clipboard, copy/move/trash queue with progress & conflict dialog, rename, new folder/file, drag-and-drop, Undo/Redo.
- **0.3:** Tabs, `F3` Dual-Pane split view (`F5`/`F6` copy/move), `F9` right-side preview pane, `Space` Quick Look.
- **0.4+:** Properties/permissions/checksums, recursive search, archives, batch rename, network shares, Bangla (`bn`) translation, and `nfile --desktop` mode.

## Install & Run from Source

```bash
# Dependencies (Debian/Ubuntu/Mint)
sudo apt install python3 python3-gi gir1.2-gtk-3.0 gvfs gvfs-backends

# Run directly from source
./bin/nfile
```

## Build `.deb` Package

```bash
./packaging/build-nfile-deb.sh
sudo dpkg -i output/nfile_*.deb
```

## License

GPL-3.0-or-later

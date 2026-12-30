<p align="center">
  <img src="data/icons/hicolor/scalable/apps/org.nos.NFile.svg" width="96" height="96" alt="nfile icon" />
</p>

<h1 align="center">nfile</h1>

<p align="center">
  Lightweight dark frosted-glass GTK 3 file manager by <strong>SOFTOPARKBD / NOS</strong>.<br/>
  Fast on low-RAM PCs and portable across Debian, Ubuntu, Linux Mint, and NOS.
</p>

---

## Features (v0.5.0)

- **Browsing & Views:** Async batched `GIO/GVFS` loading, debounced live file monitor, Icon Grid (`Ctrl+1`), Detailed List (`Ctrl+2`), Compact List (`Ctrl+3`), bottom-right View Switcher + Icon Zoom slider.
- **Navigation:** Breadcrumb path bar (`Ctrl+L` with Tab completion), Back/Forward/Up, Sidebar (Favorites, GTK Bookmarks, live Devices with mount/eject, Trash, Network).
- **Tabs & Dual-Pane:** Multi-tab browsing (`Ctrl+T`/`Ctrl+W`), **`F3` Dual-Pane Split View** (`Ctrl+Tab` switch, **`F5` copy** / **`F6` move** to other pane).
- **Preview & Quick Look:** **`F9` right-side Preview Pane** (images + dimensions, text/code, optional PDF via Poppler, folder counts) and **`Space` Quick Look**.
- **File Operations:** Cross-app clipboard (`x-special/gnome-copied-files`), background queue with progress bar & Cancel, Conflict dialog (Replace / Skip / Keep Both), Undo/Redo (`Ctrl+Z`/`Ctrl+Shift+Z`), New Folder (`Ctrl+Shift+N`), New Document from `~/Templates`, Rename (`F2`), Duplicate, Trash/Restore/Empty Trash, and Drag & Drop.
- **Power Tools:** Properties (`Alt+Enter` with background folder size, interactive Permissions, MD5/SHA-1/SHA-256 Checksums), Archive Compress/Extract (`.zip`, `.tar.gz`, `.tar.xz`, `.7z`), Batch Rename (live preview), and Deep Recursive Search (`Ctrl+Shift+F`).
- **System Integration:** Preferences (`Ctrl+,`), **Connect to Server** (`Ctrl+K` — `smb://`, `sftp://`, `ftp://`, `dav://`), **`org.freedesktop.FileManager1`** D-Bus ("Show in Folder" from Chrome/VS Code), and optional NOS smart actions (`.exe`/`.msi` Wine, Software Center, Snip & Edit, Wallpaper).

## Install on Debian / Ubuntu / Linux Mint / NOS

```bash
curl -fL https://github.com/nsykat/nfile/releases/download/v0.5.0/nfile_0.5.0_all.deb -o /tmp/nfile.deb
sudo apt install -y /tmp/nfile.deb
nfile
```

On **NOS**, install with 1 click from **NOS Software Center → System → nfile File Manager**, and switch to it anytime in **Desktop and Dock Settings → Default File Manager**.

## License

GPL-3.0-or-later

"""Minimal org.freedesktop.FileManager1 D-Bus service.

Allows browsers (Chrome, Firefox) and editors (VS Code) to invoke
'Show in Folder' and open nfile directly at the requested location.
"""
from __future__ import annotations

from typing import Callable, List

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib

_INTROSPECTION_XML = """
<node>
  <interface name="org.freedesktop.FileManager1">
    <method name="ShowFolders">
      <arg type="as" name="URIs" direction="in"/>
      <arg type="s" name="StartupId" direction="in"/>
    </method>
    <method name="ShowItems">
      <arg type="as" name="URIs" direction="in"/>
      <arg type="s" name="StartupId" direction="in"/>
    </method>
    <method name="ShowItemProperties">
      <arg type="as" name="URIs" direction="in"/>
      <arg type="s" name="StartupId" direction="in"/>
    </method>
  </interface>
</node>
"""


class FileManager1Service:
    def __init__(self, on_open_uri: Callable[[str], None]) -> None:
        self._on_open_uri = on_open_uri
        self._owner_id = 0
        self._reg_id = 0

    def register(self) -> None:
        try:
            node_info = Gio.DBusNodeInfo.new_for_xml(_INTROSPECTION_XML)
            iface = node_info.lookup_interface("org.freedesktop.FileManager1")
            conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self._reg_id = conn.register_object(
                "/org/freedesktop/FileManager1",
                iface,
                self._on_method_call,
                None,
                None,
            )
            self._owner_id = Gio.bus_own_name_on_connection(
                conn,
                "org.freedesktop.FileManager1",
                Gio.BusNameOwnerFlags.NONE,
                None,
                None,
            )
        except Exception:
            # Non-fatal if another file manager owns the name or no session bus exists
            pass

    def _on_method_call(self, _conn, _sender, _path, _iface, method: str, params: GLib.Variant, invocation) -> None:
        uris: List[str] = list(params.unpack()[0]) if params else []
        if method in ("ShowFolders", "ShowItems", "ShowItemProperties") and uris:
            first = uris[0]
            if method == "ShowItems":
                parent = Gio.File.new_for_uri(first).get_parent()
                target = parent.get_uri() if parent is not None else first
            else:
                target = first
            GLib.idle_add(self._on_open_uri, target)
        invocation.return_value(None)

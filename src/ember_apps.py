import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import gi

from gi.repository import Gio, GLib


def applications():
    if os.environ.get("EMBER_SYSTEM_APPS") != "1":
        path = Path(__file__).parent / "assets" / "terminal.png"
        yield "Terminal", Gio.FileIcon.new(Gio.File.new_for_path(str(path))), "Terminal"
    for app in sorted(Gio.AppInfo.get_all(), key=lambda a: a.get_display_name().casefold()):
        if not isinstance(app, Gio.DesktopAppInfo) or not app.should_show():
            continue
        if app.get_boolean("Terminal") or app.get_id() in {
            "foot.desktop", "footclient.desktop", "foot-server.desktop"
        }:
            continue
        yield app.get_display_name(), app.get_icon(), app


def launch(target):
    if target == "Terminal":
        subprocess.Popen([sys.executable, str(Path(os.environ["EMBER_BIN"]) / "ember-terminal")])
    else:
        Gio.DesktopAppInfo.new_from_filename(target).launch([], None)


def write_catalog(directory, entries):
    gi.require_version("Gtk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, Gtk

    theme = Gtk.IconTheme.get_default()
    targets = {}
    names = []
    for name, icon, target in entries:
        name = " ".join(name.split())[:128]
        if not name:
            continue
        key = str(len(names))
        names.append(name)
        targets[key] = target if isinstance(target, str) else target.get_filename()
        if icon and theme:
            try:
                info = theme.lookup_by_gicon(icon, 64, Gtk.IconLookupFlags.FORCE_SIZE)
                if info:
                    icon = info.load_icon().scale_simple(64, 64, GdkPixbuf.InterpType.BILINEAR)
                    if not icon.get_has_alpha():
                        icon = icon.add_alpha(False, 0, 0, 0)
                    (directory / f"{key}.rgba").write_bytes(icon.get_pixels())
            except GLib.Error:
                pass
        if len(names) == 512:
            break
    (directory / "targets").write_text(json.dumps(targets))
    (directory / "names.tmp").write_text("\n".join(names), encoding="utf-8")
    (directory / "names.tmp").replace(directory / "names")
    return targets


def serve(directory):
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
        channel.bind(str(directory / "launch"))
        subprocess.run([sys.executable, __file__, "--catalog", str(directory)], check=True)
        catalog = directory / "targets"
        targets = {key.encode(): target for key, target in json.loads(catalog.read_text()).items()}
        catalog.unlink()
        os.environ.update(GDK_BACKEND="wayland", QT_QPA_PLATFORM="wayland",
                          WAYLAND_DISPLAY=str(directory.parent / "wayland-0"))
        while True:
            key = channel.recv(16)
            if key not in targets or not Path(os.environ["WAYLAND_DISPLAY"]).is_socket():
                continue
            try:
                launch(targets[key])
            except (GLib.Error, OSError, TypeError) as error:
                print(f"Ember launch failed: {error}", file=sys.stderr)


if __name__ == "__main__":
    if sys.argv[1] == "--catalog":
        write_catalog(Path(sys.argv[2]), applications())
    else:
        serve(Path(sys.argv[1]))

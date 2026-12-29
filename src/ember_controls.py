import json
import os
import re
import select
import signal
import socket
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import ember_connections
import ember_devices
from ember_account import Account, CATALOG, login_picture
from ember_linux import audio, change_audio, query, read


POWER = {"poweroff": "Shut down", "reboot": "Restart", "suspend": "Suspend",
         "logout": "Sign out", "lock": "Lock"}
IDLE_SECONDS = 10
ACCOUNTS = Path("/usr/share/dbus-1/system-services/org.freedesktop.Accounts.service")


def powered(run):
    if run("busctl", "--system", "status", "org.bluez") is None:
        return None
    match = re.search(r"Powered:\s*(yes|no)", run("bluetoothctl", "show") or "")
    return match and match[1] == "yes"


def status(run=query, root=Path("/sys/class/net")):
    user = Account()
    result = {"name": user.name, "login": user.login, "network": "Network",
              "picture": str(user.picture()),
              "avatar": user.avatar, "login_picture": ACCOUNTS.exists(),
              "avatars": [{"index": index, "label": label(path)}
                          for index, (path, _) in CATALOG.items() if user.picture(index).is_file()]}
    sound = audio(run)
    if sound:
        result.update(volume=min(sound[0], 100), muted=sound[1])
    source = run("pactl", "get-default-source")
    mic = None if not source or source.endswith(".monitor") else run(
        "pactl", "get-source-mute", "@DEFAULT_SOURCE@")
    if mic in ("Mute: yes", "Mute: no"):
        result.update(mic=mic == "Mute: no", input="Muted" if mic == "Mute: yes" else "On")
    light = run("brightnessctl", "-c", "backlight", "-m")
    if light and (match := re.search(r",(\d+)%", light)):
        result["brightness"] = min(int(match[1]), 100)
    devices = run("nmcli", "-t", "-e", "no", "-f", "TYPE,STATE,CONNECTION", "device", "status")
    if devices is not None:
        result["connection"] = "Disconnected"
        for line in devices.splitlines():
            fields = line.split(":", 2)
            if len(fields) != 3 or fields[0] not in ("wifi", "ethernet"):
                continue
            kind, state, name = fields
            if state.startswith("connected"):
                result.update(network="Wi-Fi" if kind == "wifi" else "Ethernet",
                              wired=kind == "ethernet", connected=True, connection=name[:80])
                if kind == "wifi":
                    result.update(strength(run))
                break
            if kind == "wifi":
                result.update(network="Wi-Fi", connection="Off" if state == "unavailable" else "Disconnected")
    else:
        for link in sorted(root.glob("*")):
            if link.name != "lo" and read(link / "operstate") == "up":
                result.update(connection=link.name, wired=not (link / "wireless").is_dir(), connected=True)
                break
    active = powered(run)
    if active is not None:
        result.update(bluetooth=active, adapter="On" if active else "Off")
        if active:
            connected = run("bluetoothctl", "devices", "Connected")
            if connected:
                result["adapter"] = connected.splitlines()[0].split(" ", 2)[-1][:64]
    return result


def label(path):
    return Path(path).stem.removeprefix("avatar_").replace("_", " ").capitalize()


def save_profile(command, login=login_picture):
    """Handles profile:<request>:<avatar>:<use at login>:<name>."""
    match = re.fullmatch(r"profile:(\d{1,20}):(\d{1,4}):([01]):(.*)", command, re.DOTALL)
    if not match:
        return {}
    request, avatar, at_login, name = match.groups()
    error = ""
    try:
        user = Account()
        user.save(" ".join(name.split()), int(avatar))
        if at_login == "1":
            login(user.picture())
    except (OSError, ValueError) as problem:
        error = str(problem)
    return {"id": request, "error": error}


def strength(run):
    for line in (run("nmcli", "-t", "-f", "IN-USE,SIGNAL", "device", "wifi", "list",
                     "--rescan", "no") or "").splitlines():
        used, _, signal_level = line.partition(":")
        if used == "*" and signal_level.isdecimal():
            return {"signal": min(int(signal_level), 100)}
    return {}


def queue(commands, command):
    """Adds a command, keeping only the latest position of a dragged slider."""
    key, separator, _ = command.partition(":")
    if separator:
        commands[:] = [c for c in commands if not c.startswith(key + ":")]
    if command != "refresh":
        commands.append(command)


def change(action, run=query):
    key, _, value = action.partition(":")
    if key in ("brightness", "volume") and re.fullmatch(r"\d{1,3}", value):
        level = int(value)
        if level > 100:
            return False
        if key == "brightness":
            return run("brightnessctl", "-c", "backlight", "set", f"{max(level, 5)}%") is not None
        if run("pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{level}%") is None:
            return False
        return run("pactl", "set-sink-mute", "@DEFAULT_SINK@", "0" if level else "1") is not None
    if action in ("up", "down", "mute"):
        return change_audio(action, run)
    if action == "mic":
        return run("pactl", "set-source-mute", "@DEFAULT_SOURCE@", "toggle") is not None
    if action == "wifi":
        radio = run("nmcli", "radio", "wifi")
        return radio in ("enabled", "disabled") and run(
            "nmcli", "radio", "wifi", "off" if radio == "enabled" else "on") is not None
    if action == "bluetooth":
        active = powered(run)
        return active is not None and run("bluetoothctl", "power", "off" if active else "on") is not None
    if action in ("brighter", "dimmer"):
        return run("brightnessctl", "-c", "backlight", "-n", "1", "set",
                   "+5%" if action == "brighter" else "5%-") is not None
    return False


def menu(action, session):
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    def prompt(title, message, confirm=False):
        box = Gtk.MessageDialog(text=title, message_type=Gtk.MessageType.QUESTION if confirm
                                else Gtk.MessageType.INFO, buttons=Gtk.ButtonsType.NONE)
        box.format_secondary_text(message)
        box.add_button("Cancel" if confirm else "Close", Gtk.ResponseType.CANCEL)
        if confirm:
            box.add_button(title, Gtk.ResponseType.OK)
        box.set_default_response(Gtk.ResponseType.CANCEL)
        accepted = box.run() == Gtk.ResponseType.OK
        box.destroy()
        return accepted

    if action not in POWER:
        prompt("Ember", action)
        return
    if action != "logout" and os.getenv("EMBER_LOGIN_SESSION") != "1":
        prompt(POWER[action], "This action is available in a dedicated Ember login session.")
        return
    if action in ("poweroff", "reboot", "logout") and not prompt(
            POWER[action], "Unsaved work in open applications may be lost.", True):
        return
    if action == "logout":
        os.kill(session, signal.SIGTERM)
        return
    try:
        if action in ("lock", "suspend"):
            # i3lock refuses to start when it sees a Wayland display.
            env = {k: v for k, v in os.environ.items() if k != "WAYLAND_DISPLAY"}
            subprocess.run(["i3lock", "-c", "202938"], env=env, check=True, timeout=10)
        if action != "lock":
            subprocess.run(["systemctl", action], check=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as error:
        prompt("Action failed", str(error))


def serve(directory, session):
    os.environ.update(GDK_BACKEND="wayland", QT_QPA_PLATFORM="wayland",
                      WAYLAND_DISPLAY=str(directory.parent / "wayland-0"))
    tools = {"network": [sys.executable, str(Path(os.environ["EMBER_BIN"]) / "ember-terminal"), "--network"]}
    children = []

    def dialog(message):
        children.append(subprocess.Popen([sys.executable, __file__, "--dialog", message, str(session)]))

    result = {}

    def refresh():
        path = directory / "status.tmp"
        path.write_text(json.dumps({"profile_result": result, **status()}))
        path.replace(directory / "status")

    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel, ThreadPoolExecutor(1) as worker:
        channel.bind(str(directory / "control"))
        threading.Thread(target=ember_connections.serve, args=(directory,), daemon=True).start()
        threading.Thread(target=ember_devices.serve, args=(directory,), daemon=True).start()
        pending = worker.submit(refresh)
        while True:
            commands = []
            select.select([channel], [], [], IDLE_SECONDS)
            for _ in range(64):
                try:
                    queue(commands, channel.recv(512, socket.MSG_DONTWAIT).decode("utf-8", "ignore"))
                except BlockingIOError:
                    break
            children[:] = [p for p in children if p.poll() is None]
            for command in commands:
                if command.startswith("profile:"):
                    result = save_profile(command)
                elif command in POWER:
                    dialog(command)
                elif command in tools:
                    try:
                        children.append(subprocess.Popen(tools[command]))
                    except OSError as error:
                        dialog(str(error))
                elif not change(command):
                    print(f"Ember control unavailable: {command}", file=sys.stderr)
            if pending.done():
                pending.result()
                pending = worker.submit(refresh)


if __name__ == "__main__":
    if sys.argv[1] == "--dialog":
        menu(sys.argv[2], int(sys.argv[3]))
    elif sys.argv[1] == "--send":
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
            channel.sendto(sys.argv[3].encode(), sys.argv[2])
    else:
        serve(Path(sys.argv[1]), int(sys.argv[2]))

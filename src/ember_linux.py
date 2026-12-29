import os
import platform
import re
import subprocess


def distribution():
    try:
        info = platform.freedesktop_os_release()
    except (OSError, ValueError):
        info = {}
    name = " ".join(info.get("NAME", "").split()) or "Linux"
    pretty = " ".join(info.get("PRETTY_NAME", "").split())
    if not pretty or (pretty == "Linux" and name != "Linux"):
        pretty = f"{name} {info.get('VERSION_ID', '')}".strip()
    return name.removesuffix(" GNU/Linux") or name, pretty


def query(*args):
    try:
        return subprocess.check_output(
            args, env=dict(os.environ, LC_ALL="C"), text=True,
            stderr=subprocess.DEVNULL, timeout=3
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def audio(run=query):
    levels = run("pactl", "get-sink-volume", "@DEFAULT_SINK@")
    mute = run("pactl", "get-sink-mute", "@DEFAULT_SINK@")
    values = re.findall(r"(\d+)%", levels or "")
    if not values or mute not in ("Mute: yes", "Mute: no"):
        return None
    return max(map(int, values)), mute == "Mute: yes"


def change_audio(action, run=query):
    if action == "mute":
        return run("pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle") is not None
    state = audio(run)
    if state is None:
        return False
    level = max(0, min(100, state[0] + {"down": -5, "up": 5}[action]))
    return run("pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{level}%") is not None


if __name__ == "__main__":
    name, release = distribution()
    print(f"--ember-os-name={name}")
    print(f"--ember-os-release={release}")
    print(f"--ember-kernel=Linux {platform.release()} · {platform.machine()}")

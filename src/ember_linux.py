import os
import platform
import re
import subprocess
import sys
from pathlib import Path


# A PC sold with 4 GB reports a little less than that.
LOW_MEMORY_KB = 3_500_000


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


def low_memory(meminfo=Path("/proc/meminfo")):
    choice = os.environ.get("EMBER_LOW_MEMORY")
    if choice in ("0", "1"):
        return choice == "1"
    total = re.search(r"^MemTotal: +(\d+) kB", read(meminfo), re.MULTILINE)
    return bool(total) and int(total[1]) < LOW_MEMORY_KB


def memory_switches(desktop, features=()):
    """Turns off what Ember never uses. PCs with little memory also share processes."""
    result = ["--disable-features=ApiGlicPrivate,ApiContextualTasksPrivate,ApiContextualTasksPrivateAba"]
    features = [*features]
    if low_memory():
        features += ["NetworkServiceInProcess2", "RunVideoCaptureServiceInBrowserProcess"]
        if desktop:
            result.append("--renderer-process-limit=1")
    if features:
        result.append("--enable-features=" + ",".join(features))
    return result


if __name__ == "__main__":
    name, release = distribution()
    print(f"--ember-os-name={name}")
    print(f"--ember-os-release={release}")
    print(f"--ember-kernel=Linux {platform.release()} · {platform.machine()}")
    print("\n".join(memory_switches(True, sys.argv[1:])))

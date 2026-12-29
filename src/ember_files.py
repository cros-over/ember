import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from gi.repository import GLib


FOLDERS = {
    "desktop": "Desktop", "documents": "Documents", "download": "Downloads",
    "music": "Music", "pictures": "Pictures", "videos": "Videos",
    "templates": "Templates", "publicshare": "Public",
}


def user_folders(home, lookup=GLib.get_user_special_dir):
    for key, default in FOLDERS.items():
        enum = "PUBLIC_SHARE" if key == "publicshare" else key.upper()
        path = Path(lookup(getattr(GLib.UserDirectory, "DIRECTORY_" + enum)) or home / default)
        if path.is_absolute() and path != home and path != Path("/") and path.is_dir():
            yield key, path


def mount(source, target, readonly):
    target.mkdir(parents=True, mode=0o700)
    options = ["--no-allow-other", "-o", "nodev,nosuid,noexec"]
    if readonly:
        options.append("-r")
    try:
        subprocess.run(["bindfs", *options, str(source), str(target)], check=True)
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"Ember Files cannot mount {source}: {error}", file=sys.stderr)
        target.rmdir()
        return False
    return True


def prepare(home, directory):
    if not home.is_absolute() or home == Path("/") or not home.is_dir():
        raise ValueError("Expected a regular user's home directory")
    if not mount(home, directory / "home", False):
        return
    yield f"--ember-files-home={directory / 'home'}"
    if mount(Path("/"), directory / "root", True):
        yield f"--ember-files-root={directory / 'root'}"
    seen = set()
    icons = {}
    for key, path in user_folders(home):
        resolved = path.resolve()
        if resolved in (Path("/"), home) or home.is_relative_to(resolved):
            continue
        if key == "download":
            yield f"--ember-downloads={resolved}"
        if resolved in seen:
            continue
        seen.add(resolved)
        if resolved.parent == home and not resolved.name.startswith("."):
            icons["/" + resolved.name] = key
            continue
        target = directory / key / resolved.name
        if mount(resolved, target, False):
            yield f"--ember-files-xdg-{key}={target}"
    yield "--ember-xdg-icons=" + json.dumps(icons)


def cleanup(directory):
    for key in (*FOLDERS, "root", "home"):
        parent = directory / key
        if not parent.is_dir():
            continue
        targets = [parent] if key in ("root", "home") else list(parent.iterdir())
        for target in targets:
            if os.path.ismount(target):
                unmount = shutil.which("fusermount3") or "fusermount"
                subprocess.run([unmount, "-uz", str(target)], check=True)
            target.rmdir()
        if key in FOLDERS:
            parent.rmdir()
    directory.rmdir()


if __name__ == "__main__":
    directory = Path(sys.argv[2])
    if sys.argv[1] == "prepare":
        directory.mkdir(mode=0o700)
        config = Path(GLib.get_user_config_dir()) / "user-dirs.dirs"
        if not config.exists() and not os.getenv("EMBER_SMOKE_TEST") and shutil.which("xdg-user-dirs-update"):
            subprocess.run(["xdg-user-dirs-update"], stdout=sys.stderr)
        for arg in prepare(Path.home().resolve(), directory):
            sys.stdout.buffer.write(os.fsencode(arg) + b"\0")
    elif sys.argv[1] == "cleanup":
        cleanup(directory)

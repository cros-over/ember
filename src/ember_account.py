import hashlib
import json
import os
import pwd
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


MANIFEST = Path(__file__).with_name("avatars.txt")
CATALOG = {int(index): (path, digest) for index, path, digest in
           (line.split() for line in MANIFEST.read_text().splitlines())}
BASE = "https://www.gstatic.com/chromecast/home/chromeos/avatars/default_200_percent/"


def cached():
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ember/avatars"


def login_picture(picture):
    service = "org.freedesktop.Accounts"
    result = subprocess.run(
        ["busctl", "--system", "--timeout=15", "call", service,
         f"/org/freedesktop/Accounts/User{os.getuid()}", service + ".User",
         "SetIconFile", "s", str(picture.resolve())],
        capture_output=True, text=True)
    if result.returncode:
        raise ValueError("Linux could not update the login picture. Check AccountsService permissions.")


def prepare(directory, source=None):
    directory.mkdir(parents=True, exist_ok=True)

    def copy(index):
        path, digest = CATALOG[index]
        target = directory / f"{index}.png"
        if source:
            data = (source / target.name).read_bytes()
        else:
            data = target.read_bytes() if target.is_file() else b""
            if hashlib.sha256(data).hexdigest() != digest:
                data = subprocess.check_output(["curl", "-fsS", "--max-time", "60",
                                                "--retry", "2", BASE + path])
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Invalid avatar {index}")
        if source or not target.exists() or target.read_bytes() != data:
            target.write_bytes(data)
            target.chmod(0o644)

    with ThreadPoolExecutor(5) as workers:
        list(workers.map(copy, CATALOG))


class Account:
    def __init__(self):
        user = pwd.getpwuid(os.getuid())
        self.login = user.pw_name
        self.name = user.pw_gecos.split(",")[0].strip() or self.login
        self.avatar = 83
        config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        self.file = config / "ember" / "accounts" / f"{user.pw_uid}.json"
        self.images = Path(__file__).parent / "avatars"
        if not self.images.is_dir():
            self.images = cached()
        try:
            data = json.loads(self.file.read_text())
            name, avatar = data["name"], data["avatar"]
            if isinstance(name, str) and name.strip() and type(avatar) is int and avatar in CATALOG:
                self.name, self.avatar = name.strip()[:64], avatar
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def picture(self, index=None):
        return self.images / f"{self.avatar if index is None else index}.png"

    def save(self, name, avatar):
        name = name.strip()
        if not 1 <= len(name) <= 64 or avatar not in CATALOG:
            raise ValueError("Choose a picture and enter a name of 1–64 characters.")
        if not self.picture(avatar).is_file():
            raise ValueError("Missing avatar. Run fetch.sh or reinstall Ember.")
        self.file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=self.file.parent, delete=False) as f:
            json.dump({"name": name, "avatar": avatar}, f)
        os.replace(f.name, self.file)
        self.name, self.avatar = name, avatar


if __name__ == "__main__":
    if len(sys.argv) == 3:
        prepare(Path(sys.argv[2]), Path(sys.argv[1]))
    else:
        prepare(cached())
    print(f"Verified {len(CATALOG)} ChromeOS profile pictures")

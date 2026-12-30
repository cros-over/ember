import argparse
import json
import os
import re
import signal
import socket
import subprocess
import sys
from pathlib import Path

import gi

gi.require_version("LightDM", "1")
from gi.repository import GLib, LightDM

from ember_linux import memory_switches


HERE = Path(__file__).resolve().parent
WALLPAPER = Path("/usr/share/backgrounds/cros-over.png")
AVATAR = HERE / "avatars/83.png"
START_SECONDS = 60


def local_state(users, first=None):
    """Describes the PC's accounts to Ash. Returns its Local State and a map of emails to names."""
    users = sorted(users, key=lambda user: user["name"] != first)
    emails = {f"user{index}@localhost": user for index, user in enumerate(users)}
    images = {}
    for email, user in emails.items():
        picture = next((path for path in (user["image"], AVATAR)
                        if path and os.path.isfile(path) and os.access(path, os.R_OK)), None)
        if picture:
            images[email] = {"index": -1, "path": str(picture)}
    names = {email: user["display"] or user["name"] for email, user in emails.items()}
    state = {
        "LoggedInUsers": list(emails),
        "UserDisplayName": names,
        "UserGivenName": names,
        "UserDisplayEmail": {email: user["name"] for email, user in emails.items()},
        "OAuthTokenStatus": dict.fromkeys(emails, 4),
        "user_image_info": images,
        "OobeComplete": True,
        "DeviceRegistered": 1,
    }
    return state, {email: user["name"] for email, user in emails.items()}


class Login:
    """Checks one password at a time with LightDM and starts the session if it is right."""

    def __init__(self, greeter, fail, started):
        self.greeter, self.fail, self.started = greeter, fail, started
        self.password = None
        self.active = False
        self.messages = []
        greeter.connect("show-prompt", self.prompt)
        greeter.connect("show-message", lambda greeter, text, kind: self.messages.append(text.strip()))
        greeter.connect("authentication-complete", self.complete)

    def begin(self, user, password):
        self.password, self.active, self.messages = password, True, []
        self.request(self.greeter.authenticate, user)

    def request(self, call, *args):
        try:
            call(*args)
        except GLib.Error as error:
            self.stop(error.message)

    def stop(self, message):
        self.active, self.password = False, None
        self.fail(message)

    def prompt(self, greeter, text, kind):
        if not self.active:
            return
        if kind == LightDM.PromptType.SECRET and self.password is not None:
            password, self.password = self.password, None
            self.request(greeter.respond, password)
            return
        self.active = False
        try:
            greeter.cancel_authentication()
        except GLib.Error:
            pass
        self.stop(f"This account needs a sign-in step that this screen can't show: {text.strip()}")

    def complete(self, greeter):
        if not self.active:
            return
        if not greeter.get_is_authenticated():
            self.stop(" ".join(filter(None, self.messages)))
            return
        self.active, self.password = False, None
        self.started()


class Screen:
    """Runs Ash as the login screen."""

    def __init__(self, options):
        self.loop = GLib.MainLoop()
        self.status = 1
        self.greeter = LightDM.Greeter()
        self.greeter.connect_to_daemon_sync()
        self.login = Login(self.greeter, self.failed, self.start_session)
        if self.greeter.get_hide_users_hint():
            raise RuntimeError("LightDM is set to hide the account list")
        users = [{"name": user.get_name(), "display": user.get_display_name(), "image": user.get_image()}
                 for user in LightDM.UserList.get_instance().get_users()]
        if not users:
            raise RuntimeError("LightDM lists no accounts")
        self.data = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ember-greeter"
        self.data.mkdir(parents=True, exist_ok=True)
        last = self.data / "last-user"
        first = self.greeter.get_select_user_hint() or (last.read_text() if last.is_file() else None)
        state, self.users = local_state(users, first)
        (self.data / "Local State").write_text(json.dumps(state))
        self.size = re.search(r"dimensions: +(\d+x\d+)", self.run("xdpyinfo")).group(1)
        self.launch(options)

    def run(self, *args):
        return subprocess.run(args, env=dict(os.environ, LC_ALL="C"), stdout=subprocess.PIPE,
                              text=True, check=True, timeout=10).stdout

    def launch(self, options):
        wallpaper = options.wallpaper if os.access(options.wallpaper, os.R_OK) else HERE / "assets/coast.png"
        restore = self.run(sys.executable, str(HERE / "ember_devices.py"), "restore").splitlines()
        self.channel, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        chrome = os.environ.get("EMBER_CHROME") or HERE / "chromium/chrome"
        self.ash = subprocess.Popen(
            [chrome, "--login-manager", f"--ember-greeter-fd={theirs.fileno()}", *restore,
             "--ember-power-supply=/sys/class/power_supply", f"--user-data-dir={self.data}",
             f"--default-wallpaper-small={wallpaper}", f"--default-wallpaper-large={wallpaper}",
             "--no-first-run", "--disable-sync", "--ozone-platform=x11", *memory_switches(False),
             f"--ash-host-window-bounds={self.size}"],
            pass_fds=[theirs.fileno()],
            env=dict(os.environ, FONTCONFIG_FILE=str(HERE / "assets/fonts.conf")))
        theirs.close()
        GLib.child_watch_add(GLib.PRIORITY_DEFAULT, self.ash.pid, self.exited)
        GLib.io_add_watch(self.channel, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, self.receive)
        self.timer = GLib.timeout_add_seconds(START_SECONDS, self.quit, "The login screen took too long to start")

    def quit(self, reason=None):
        if reason:
            print(f"ember-greeter: {reason}", file=sys.stderr)
        self.loop.quit()
        return False

    def exited(self, pid, status):
        self.ash.returncode = os.waitstatus_to_exitcode(status)
        self.quit(None if self.status == 0 else f"Ash exited with status {self.ash.returncode}")

    def receive(self, source, condition):
        data = self.channel.recv(65536)
        if not data:
            return False
        request = json.loads(data)
        if request["action"] == "ready" and self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
            self.focus()
        elif request["action"] == "login":
            self.user = self.users[request["user"]]
            self.login.begin(self.user, request["password"])
        elif request["action"] == "shutdown":
            try:
                LightDM.shutdown()
            except GLib.Error as error:
                self.quit(f"Could not shut down: {error.message}")
        return True

    def focus(self):
        for line in self.run("xwininfo", "-root", "-children").splitlines():
            fields = line.split()
            if len(fields) > 1 and fields[-2] == f"{self.size}+0+0":
                subprocess.run(["xdotool", "windowfocus", fields[0]], timeout=10)
                return

    def failed(self, message):
        self.channel.send(json.dumps({"message": message}).encode())

    def start_session(self):
        try:
            self.greeter.start_session_sync(None)
        except GLib.Error as error:
            self.failed(f"The desktop could not start: {error.message}")
            return
        (self.data / "last-user").write_text(self.user)
        self.status = 0
        self.quit()

    def close(self):
        if self.ash.returncode is None:
            self.ash.terminate()
            try:
                self.ash.wait(5)
            except subprocess.TimeoutExpired:
                self.ash.kill()
                self.ash.wait()


def main():
    parser = argparse.ArgumentParser(description="ChromeOS login screen for LightDM")
    parser.add_argument("--wallpaper", type=Path, default=WALLPAPER)
    options = parser.parse_args()
    os.umask(0o077)
    screen = Screen(options)
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, number, screen.quit)
    try:
        screen.loop.run()
    finally:
        screen.close()
    return screen.status


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (GLib.Error, OSError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f"ember-greeter: {error}")

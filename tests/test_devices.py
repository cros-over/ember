import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import ember_devices
from ember_devices import Devices, parse_displays, parse_layouts, parse_sound, queue

LAPTOP = """Screen 0: minimum 320 x 200, current 3840 x 1080, maximum 16384 x 16384
eDP-1 connected primary 1920x1080+0+0 (normal left inverted right x axis y axis) 344mm x 194mm
   1920x1080     60.01*+  60.01    48.00
   1280x720      60.00    59.99
HDMI-1 connected 1080x1920+1920+0 left (normal left inverted right x axis y axis) 510mm x 290mm
   1920x1080     60.00*   50.00
   1280x720      60.00 +
DP-1 disconnected (normal left inverted right x axis y axis)
"""
SINKS = """Sink #1
\tState: RUNNING
\tName: speakers
\tDescription: Built-in: Audio
\tMute: no
\tVolume: front-left: 26214 /  40% / -23.88 dB,   front-right: 32768 /  50% / -18.06 dB
\t        balance 0.00
\tBase Volume: 65536 / 100% / 0.00 dB
Sink #2
\tName: hdmi
\tDescription: HDMI
\tMute: yes
\tVolume: mono: 78643 / 120% / 4.75 dB
"""
RULES = """! model
  pc105           Generic 105-key PC

! layout
  us              English (US)
  de              German
  custom          A user-defined custom Layout

! variant
  nodeadkeys      de: German (no dead keys)
  dvorak          us: English (Dvorak)

! option
  grp             Switching to another layout
"""


class Tools:
    """Answers commands from a table and records the rest."""

    def __init__(self, **answers):
        self.answers, self.calls = answers, []

    def __call__(self, *args):
        self.calls.append(args)
        return self.answers.get(args[0] if len(args) == 1 else f"{args[0]} {args[1]}".replace("-", "_"), "")


class DevicesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.rules = self.folder / "rules"
        self.rules.write_text(RULES)

    def devices(self, run=lambda *args: ""):
        return Devices(run, self.folder / "ember/devices.json", self.rules)

    def test_displays(self):
        size, outputs = parse_displays(LAPTOP)
        self.assertEqual(size, (3840, 1080))
        self.assertEqual([o["id"] for o in outputs], ["eDP-1", "HDMI-1"])
        self.assertEqual(outputs[0]["modes"]["1920x1080"], ["60.01", "48.00"])
        self.assertEqual((outputs[1]["x"], outputs[1]["rotation"], outputs[1]["best"]),
                         (1920, "left", ("1280x720", "60.00")))
        self.assertEqual(Devices.layout(outputs), "extend")

    def test_arranging_displays(self):
        run = Tools(**{"xrandr __current": LAPTOP})
        devices = self.devices(run)
        devices.handle({"action": "display", "id": "eDP-1", "size": "1280x720"})
        self.assertEqual(devices.error, "")
        change = next(call for call in run.calls if len(call) > 2)
        self.assertEqual(" ".join(change),
                         "xrandr --output eDP-1 --mode 1280x720 --rotate normal --pos 0x0 --rate 60.00 "
                         "--output HDMI-1 --mode 1920x1080 --rotate left --pos 1280x0 --rate 60.00")
        for layout, expected in (("mirror", "--pos 0x0 --rate 60.00"), ("only:HDMI-1", "--output eDP-1 --off")):
            run.calls.clear()
            devices.handle({"action": "arrange", "layout": layout})
            self.assertIn(expected, " ".join(next(call for call in run.calls if len(call) > 2)))
        for bad in ({"id": "DP-1"}, {"id": "eDP-1", "size": "1x1"}, {"id": "eDP-1", "rotation": "--off"}, {}):
            run.calls.clear()
            devices.handle({"action": "display", **bad})
            self.assertTrue(devices.error)
            self.assertFalse([call for call in run.calls if len(call) > 2])

    def test_sound(self):
        sinks = parse_sound(SINKS)
        self.assertEqual(sinks["speakers"], {"name": "Built-in: Audio", "volume": 50, "muted": False})
        self.assertEqual(sinks["hdmi"], {"name": "HDMI", "volume": 100, "muted": True})
        run = Tools(**{"pactl list": SINKS})
        devices = self.devices(run)
        devices.handle({"action": "sound_device", "kind": "output", "device": "hdmi"})
        self.assertIn(("pactl", "set-default-sink", "hdmi"), run.calls)
        devices.handle({"action": "sound_device", "kind": "output", "device": "gone"})
        self.assertIn("no longer connected", devices.error)
        self.assertIsNone(self.devices(lambda *args: None).sound())

    def test_layouts(self):
        layouts, variants = parse_layouts(RULES)
        self.assertEqual(layouts, {"us": "English (US)", "de": "German"})
        self.assertEqual(variants["de"], {"nodeadkeys": "German (no dead keys)"})

    def test_queue_keeps_latest_slider_position(self):
        commands = []
        for value in (1, 2, 3):
            queue(commands, {"action": "volume", "value": value})
            queue(commands, {"action": "repeat", "delay": value})
        queue(commands, {"action": "repeat", "rate": 9})
        queue(commands, {"action": "speed", "id": "a", "value": 1})
        queue(commands, {"action": "speed", "id": "b", "value": 1})
        self.assertEqual([c.get("value", c.get("delay")) for c in commands], [3, 3, None, 1, 1])

    def test_unusable_saved_settings(self):
        path = self.folder / "ember/devices.json"
        path.parent.mkdir()
        for text in ("", "[]", '{"displays": 3, "pointers": [], "keyboard": {"layout": "zz"}, "repeat": {"on": 1}, '
                               '"zoom": "big", "night": null}',
                     '{"displays": {"eDP-1+HDMI-1": {"eDP-1": {"size": "9x9"}}}}'):
            path.write_text(text)
            run = Tools(**{"xrandr __query": LAPTOP})
            self.assertEqual(self.devices(run).restore(), [])
            self.assertFalse([call for call in run.calls if len(call) > 2])


@unittest.skipUnless(all(map(shutil.which, ("Xephyr", "xinput", "xrandr", "setxkbmap", "xset"))) and
                     os.environ.get("DISPLAY"), "needs Xephyr on an X display")
class ServerTest(unittest.TestCase):
    """Runs the helper against a nested X server."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        display = f":{100 + os.getpid() % 10000}"
        server = subprocess.Popen(["Xephyr", display, "-screen", "1366x768", "-resizeable", "-noreset"],
                                  stderr=subprocess.DEVNULL)
        self.addCleanup(server.wait)
        self.addCleanup(server.terminate)
        self.env = {**os.environ, "DISPLAY": display, "XDG_CONFIG_HOME": str(self.folder)}
        for _ in range(50):
            if subprocess.run(["xset", "q"], env=self.env, capture_output=True).returncode == 0:
                break
            time.sleep(.1)
        for prop, kind, value in (("libinput Accel Speed", "float", "0"),
                                  ("libinput Natural Scrolling Enabled", "int", "0")):
            size = ["--type=float"] if kind == "float" else ["--type=int", "--format=8"]
            self.run_tool("xinput", "set-prop", *size, "Xephyr virtual mouse", prop, value)
        self.start()

    def start(self):
        self.helper = subprocess.Popen([sys.executable, ember_devices.__file__, str(self.folder)], env=self.env)
        self.addCleanup(self.helper.wait)
        self.addCleanup(self.helper.terminate)

    def run_tool(self, *args):
        return subprocess.run(args, env=self.env, check=True, text=True, stdout=subprocess.PIPE).stdout

    def send(self, **command):
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
            for _ in range(50):
                try:
                    channel.sendto(json.dumps(command).encode(), str(self.folder / "device"))
                    return
                except OSError:
                    time.sleep(.1)
        self.fail("The helper did not start")

    def wait(self, check, seconds=8):
        state = None
        for _ in range(seconds * 5):
            self.send(action="watch")
            time.sleep(.2)
            try:
                state = json.loads((self.folder / "devices").read_text())
            except OSError:
                continue
            if check(state):
                return state
        self.fail(f"Unexpected state: {state}")

    def saved(self):
        return json.loads((self.folder / "ember/devices.json").read_text())

    def test_display(self):
        state = self.wait(lambda s: s["displays"])
        display = state["displays"][0]
        self.assertEqual((display["size"], display["rates"], state["layout"]), ("1366x768", [], ""))
        self.send(action="display", id=display["id"], size="1024x768")
        self.wait(lambda s: s["displays"][0]["size"] == "1024x768" and s["confirm"])
        self.send(action="revert")
        self.wait(lambda s: s["displays"][0]["size"] == "1366x768" and s["confirm"] is None)
        self.assertFalse((self.folder / "ember/devices.json").exists())
        self.send(action="display", id=display["id"], size="800x600")
        self.wait(lambda s: s["displays"][0]["size"] == "800x600")
        self.wait(lambda s: s["displays"][0]["size"] == "1366x768", ember_devices.CONFIRM_SECONDS + 5)
        self.send(action="display", id=display["id"], size="1024x768")
        self.wait(lambda s: s["confirm"])
        self.send(action="keep")
        self.wait(lambda s: s["confirm"] is None)
        self.assertEqual(self.saved()["displays"][display["id"]][display["id"]]["size"], "1024x768")

    def test_inputs_are_restored(self):
        state = self.wait(lambda s: s["pointers"])
        self.assertEqual((state["pointers"][0]["speed"], [t["key"] for t in state["pointers"][0]["toggles"]]),
                         (50, ["natural"]))
        mouse = state["pointers"][0]["id"]
        self.send(action="speed", id=mouse, key="speed", value=75)
        self.send(action="pointer", id=mouse, key="natural", value=True)
        self.send(action="layout", layout="de", variant="nodeadkeys")
        self.send(action="repeat", delay=300, rate=40)
        self.send(action="zoom", value=1.25)
        self.send(action="night", on=True, warmth=.7)
        state = self.wait(lambda s: s["keyboard"]["xkb"] == "de(nodeadkeys)" and
                          s["keyboard"]["repeat"] == {"on": True, "delay": 300, "rate": 40})
        self.assertEqual((state["pointers"][0]["speed"], state["pointers"][0]["toggles"][0]["on"]), (75, True))
        self.run_tool("setxkbmap", "-layout", "us", "-variant", "")
        self.run_tool("xinput", "set-prop", mouse, "libinput Accel Speed", "0")
        self.run_tool("xset", "r", "rate", "660", "25")
        switches = self.run_tool(sys.executable, ember_devices.__file__, "restore").splitlines()
        self.assertEqual(switches, ["--ember-zoom=1.25", "--ember-keyboard=de(nodeadkeys)",
                                    "--ember-key-repeat=1,300,25", "--ember-night-light=1,0.7"])
        self.assertIn("0.500000", self.run_tool("xinput", "list-props", mouse))
        self.assertIn("nodeadkeys", self.run_tool("setxkbmap", "-query"))


if __name__ == "__main__":
    unittest.main()

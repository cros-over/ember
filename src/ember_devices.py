import json
import os
import re
import select
import socket
import subprocess
import sys
import time
from pathlib import Path

RULES = Path("/usr/share/X11/xkb/rules/evdev.lst")
WATCH_SECONDS = 4
IDLE_SECONDS = 10
CONFIRM_SECONDS = 15
ROTATIONS = ("normal", "left", "inverted", "right")
SLIDERS = ("brightness", "volume", "gain", "speed", "repeat")
SPEED = "libinput Accel Speed"
PROFILE = "libinput Accel Profile Enabled"
TOGGLES = {
    "acceleration": (PROFILE, "Acceleration", "Faster movements move the pointer farther"),
    "natural": ("libinput Natural Scrolling Enabled", "Reverse scrolling", ""),
    "left": ("libinput Left Handed Enabled", "Swap left and right buttons", ""),
    "tap": ("libinput Tapping Enabled", "Tap to click", ""),
    "drag": ("libinput Tapping Drag Enabled", "Tap and drag",
             "Tap, then touch and hold to move an item"),
    "typing": ("libinput Disable While Typing Enabled", "Ignore touches while typing", ""),
}


def tool(*args):
    try:
        return subprocess.run(args, env=dict(os.environ, LC_ALL="C"), text=True, check=True, timeout=15,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def parse_displays(text):
    """Returns the X screen size and its connected or active outputs."""
    size = re.search(r"current (\d+) x (\d+)", text)
    outputs = []
    for line in text.splitlines():
        head = re.match(r"(\S+) (connected|disconnected|unknown connection)(?: primary)?(?: (\d+)x(\d+)\+(\d+)\+(\d+))?"
                        r"(?: (left|inverted|right))? ?\(", line)
        if head:
            name, state, width, _, x, y, rotation = head.groups()
            outputs.append({"id": name, "connected": state != "disconnected", "on": width is not None,
                            "x": int(x or 0), "y": int(y or 0), "rotation": rotation or "normal",
                            "size": "", "rate": "", "best": None, "modes": {}})
        elif outputs and (mode := re.match(r"\s+(\d+x\d+)\s+(\d.*)", line)):
            output = outputs[-1]
            rates = output["modes"].setdefault(mode[1], [])
            for rate, flags in re.findall(r"(\d+\.\d+)([*+ ]*)", mode[2]):
                if rate not in rates:
                    rates.append(rate)
                if "*" in flags:
                    output.update(size=mode[1], rate=rate)
                if "+" in flags and not output["best"]:
                    output["best"] = (mode[1], rate)
    outputs = [o for o in outputs if o["on"] or o["connected"] and o["modes"]]
    for output in outputs:
        size_name = next(iter(output["modes"]), "")
        output["best"] = output["best"] or (size_name, next(iter(output["modes"].get(size_name, [])), ""))
        output["on"] = output["on"] and bool(output["size"])
    return (int(size[1]), int(size[2])) if size else None, outputs


def display_name(name):
    if re.match(r"(eDP|LVDS|DSI)", name):
        return "Built-in display"
    return "Display" if name in ("default", "screen") else f"External display ({name})"


def parse_sound(text):
    """Maps PulseAudio device names to their properties."""
    devices = {}
    for block in re.split(r"^(?:Sink|Source) #\d+$", text, flags=re.MULTILINE)[1:]:
        fields = dict(re.findall(r"^\t(Name|Description|Mute|Volume): *(.*)$", block, re.MULTILINE))
        levels = [int(level) for level in re.findall(r"(\d+)%", fields.get("Volume", ""))]
        if levels and not fields["Name"].endswith(".monitor"):
            devices[fields["Name"]] = {"name": fields.get("Description", fields["Name"])[:100],
                                       "volume": min(max(levels), 100), "muted": fields.get("Mute") == "yes"}
    return devices


def parse_layouts(text):
    """Returns layout names, and variant names keyed by layout."""
    layouts, variants, section = {}, {}, ""
    for line in text.splitlines():
        if line.startswith("!"):
            section = line[1:].strip()
        elif section == "layout" and len(parts := line.split(None, 1)) == 2:
            layouts[parts[0]] = parts[1]
        elif section == "variant" and (match := re.match(r"\s*(\S+)\s+([^\s:]+): (.+)", line)):
            variants.setdefault(match[2], {})[match[1]] = match[3]
    layouts.pop("custom", None)
    return layouts, variants


class Devices:
    """The host's devices, and the choices to restore at the next login."""

    def __init__(self, run=tool, config=None, rules=RULES):
        self.run = run
        self.path = config or Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "ember/devices.json"
        self.saved = {}
        try:
            saved = json.loads(self.path.read_text())
            self.saved = saved if isinstance(saved, dict) else {}
        except (OSError, ValueError):
            pass
        try:
            self.layouts, self.variants = parse_layouts(rules.read_text())
        except OSError:
            self.layouts, self.variants = {}, {}
        self.error = ""
        self.previous = None  # The display plan to return to, until the new one is confirmed.
        self.deadline = 0
        self.screen = None
        self.window = None
        self.inputs = None
        self.outputs = None
        self.properties = {}

    def save(self, key, value):
        self.saved[key] = value
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.saved))
        temporary.replace(self.path)

    def section(self, key):
        value = self.saved.get(key)
        return value if isinstance(value, dict) else {}

    def do(self, *args):
        if self.run(*args) is None:
            raise ValueError("Linux did not accept this change.")

    # Displays

    def displays(self, probe=False):
        return parse_displays(self.run("xrandr", "--query" if probe else "--current") or "")

    @staticmethod
    def plan(outputs):
        return {o["id"]: {k: o[k] for k in ("size", "rate", "rotation", "x", "y")} for o in outputs if o["on"]}

    @staticmethod
    def key(outputs):
        return "+".join(sorted(o["id"] for o in outputs if o["connected"]))

    @staticmethod
    def spread(plan):
        x = 0
        for item in sorted(plan.values(), key=lambda item: item["x"]):
            width, height = map(int, item["size"].split("x"))
            item.update(x=x, y=0)
            x += height if item["rotation"] in ("left", "right") else width

    @staticmethod
    def layout(outputs):
        on = [o for o in outputs if o["on"]]
        if len(outputs) < 2 or not on:
            return ""
        if len(on) == 1:
            return f"only:{on[0]['id']}"
        return "mirror" if len({(o["x"], o["y"]) for o in on}) == 1 else "extend"

    def apply(self, plan, outputs):
        args = ["xrandr"]
        for output in outputs:
            args += ["--output", output["id"]]
            item = plan.get(output["id"])
            if not item:
                args.append("--off")
                continue
            args += ["--mode", item["size"], "--rotate", item["rotation"], "--pos", f"{item['x']}x{item['y']}"]
            if float(item["rate"]):
                args += ["--rate", item["rate"]]
        self.do(*args)
        self.fit()

    def fit(self):
        """Keeps the desktop's window the size of the X screen."""
        size, _ = self.displays()
        if size and self.screen and size != self.screen:
            if not self.window:
                bounds = "%dx%d+0+0" % self.screen
                for line in (self.run("xwininfo", "-root", "-children") or "").splitlines():
                    fields = line.split()
                    if len(fields) > 1 and fields[-2] == bounds:
                        self.window = fields[0]
                        break
            if self.window:
                self.run("xdotool", "windowsize", self.window, *map(str, size))
        self.screen = size or self.screen

    def valid_plan(self, plan, outputs):
        modes = {o["id"]: o["modes"] for o in outputs if o["connected"]}
        try:
            return bool(plan) and all(
                item["rate"] in modes[name][item["size"]] and item["rotation"] in ROTATIONS
                and isinstance(item["x"], int) and isinstance(item["y"], int) for name, item in plan.items())
        except (AttributeError, KeyError, TypeError):
            return False

    def change_displays(self, plan, outputs):
        if not self.valid_plan(plan, outputs):
            raise ValueError("This display does not support that setting.")
        previous = self.previous or self.plan(outputs)
        try:
            self.apply(plan, outputs)
        except ValueError:
            self.apply(previous, outputs)
            raise
        self.previous = previous
        self.deadline = time.monotonic() + CONFIRM_SECONDS

    def do_display(self, command):
        _, outputs = self.displays()
        output = next((o for o in outputs if o["id"] == command["id"] and o["on"]), None)
        if not output:
            raise ValueError("This display is no longer connected.")
        arrangement = self.layout(outputs)
        size = command.get("size", output["size"])
        rates = output["modes"].get(size) or [""]
        rate = command.get("rate", output["rate"] if output["rate"] in rates else rates[0])
        plan = self.plan(outputs)
        plan[output["id"]].update(size=size, rate=rate, rotation=command.get("rotation", output["rotation"]))
        if not self.valid_plan(plan, outputs):
            raise ValueError("This display does not support that setting.")
        if arrangement == "extend":
            self.spread(plan)
        self.change_displays(plan, outputs)

    def do_arrange(self, command):
        _, outputs = self.displays()
        outputs = [o for o in outputs if o["connected"]]
        layout = command["layout"]
        plan = {}
        for output in outputs:
            size, rate = (output["size"], output["rate"]) if output["on"] else output["best"]
            plan[output["id"]] = {"size": size, "rate": rate, "x": output["x"] if output["on"] else 1 << 16,
                                  "y": 0, "rotation": output["rotation"]}
        if layout == "extend":
            self.spread(plan)
        elif layout == "mirror":
            common = set.intersection(*(set(o["modes"]) for o in outputs))
            if not common:
                raise ValueError("These displays have no resolution in common.")
            size = max(common, key=area)
            for output in outputs:
                plan[output["id"]] = {"size": size, "rate": output["modes"][size][0], "x": 0, "y": 0,
                                      "rotation": "normal"}
        else:
            name = layout.removeprefix("only:")
            plan = {name: {**plan[name], "x": 0}} if name in plan else {}
        _, everything = self.displays()
        self.change_displays(plan, everything)

    def do_keep(self, _command):
        if self.previous:
            self.previous = None
            _, outputs = self.displays()
            self.save("displays", {**self.section("displays"), self.key(outputs): self.plan(outputs)})

    def do_revert(self, _command):
        if self.previous:
            plan, self.previous = self.previous, None
            self.apply(plan, self.displays()[1])

    def restore_displays(self, outputs):
        plan = self.section("displays").get(self.key(outputs))
        if not self.valid_plan(plan, outputs):
            if any(o["on"] and o["connected"] for o in outputs):
                return
            output = next((o for o in outputs if o["connected"]), None)
            if not output:
                return
            size, rate = output["best"]
            plan = {output["id"]: {"size": size, "rate": rate, "rotation": "normal", "x": 0, "y": 0}}
        if plan != self.plan(outputs):
            self.apply(plan, outputs)

    # Sound and brightness

    def sound(self):
        sinks = self.run("pactl", "list", "sinks")
        if sinks is None:
            return None
        sinks, sources = parse_sound(sinks), parse_sound(self.run("pactl", "list", "sources") or "")
        result = {}
        for kind, devices in (("sink", sinks), ("source", sources)):
            current = (self.run("pactl", f"get-default-{kind}") or "").strip()
            result[kind] = {"devices": [{"id": name, "name": d["name"]} for name, d in devices.items()],
                            "current": current if current in devices else "",
                            **{k: devices.get(current, {}).get(k, 0) for k in ("volume", "muted")}}
        return {"output": result["sink"], "input": result["source"]}

    def do_sound_device(self, command):
        kind = {"output": "sink", "input": "source"}[command["kind"]]
        if command["device"] not in parse_sound(self.run("pactl", "list", f"{kind}s") or ""):
            raise ValueError("This sound device is no longer connected.")
        self.do("pactl", f"set-default-{kind}", command["device"])

    def do_volume(self, command):
        self.do("pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{percent(command)}%")
        self.do("pactl", "set-sink-mute", "@DEFAULT_SINK@", "0" if percent(command) else "1")

    def do_gain(self, command):
        self.do("pactl", "set-source-volume", "@DEFAULT_SOURCE@", f"{percent(command)}%")

    def do_mute(self, command):
        kind = {"output": "sink", "input": "source"}[command["kind"]]
        self.do("pactl", f"set-{kind}-mute", f"@DEFAULT_{kind.upper()}@", "1" if command["on"] else "0")

    def brightness(self):
        match = re.search(r",(\d+)%", self.run("brightnessctl", "-c", "backlight", "-m") or "")
        return min(int(match[1]), 100) if match else None

    def do_brightness(self, command):
        self.do("brightnessctl", "-c", "backlight", "set", f"{max(percent(command), 5)}%")

    # Pointers

    def input_ids(self):
        found = re.findall(r"^\W*(\S.*?)\s+id=(\d+)\s+\[slave\s+(pointer|keyboard)",
                           self.run("xinput", "list") or "", re.MULTILINE)
        return [(name, number, kind) for name, number, kind in found if "XTEST" not in name]

    def pointers(self):
        """Groups libinput pointers by name, because one mouse can register several times."""
        result = {}
        for name, number, kind in self.inputs or []:
            if kind != "pointer":
                continue
            if number not in self.properties:
                self.properties[number] = dict(re.findall(
                    r"^\t(.+?) \(\d+\):\t(.*)$", self.run("xinput", "list-props", number) or "", re.MULTILINE))
            properties = self.properties[number]
            if SPEED in properties:
                item = result.setdefault(name, {"ids": [], "properties": {}})
                item["ids"].append(number)
                item["properties"].update(properties)
        return result

    def describe_pointers(self):
        result = []
        for name, item in self.pointers().items():
            properties = item["properties"]
            result.append({
                "id": name, "touchpad": TOGGLES["tap"][0] in properties,
                "speed": round(float(properties[SPEED]) * 50 + 50),
                "toggles": [{"key": key, "label": label, "description": description,
                             "on": properties[prop].startswith("1")}
                            for key, (prop, label, description) in TOGGLES.items() if prop in properties]})
        return sorted(result, key=lambda item: (item["touchpad"], item["id"]))

    def set_pointer(self, name, key, value):
        item = self.pointers().get(name)
        if not item:
            raise ValueError("This device is no longer connected.")
        for number in item["ids"]:
            properties = self.properties[number]
            prop = SPEED if key == "speed" else TOGGLES[key][0]
            if prop not in properties:
                continue
            if key == "speed":
                values = [f"{(min(max(int(value), 0), 100) - 50) / 50:.2f}"]
            elif key == "acceleration":
                values = ["1", "0", "0"] if value else ["0", "1", "0"]
                values = values[:len(properties[prop].split(","))]
            else:
                values = ["1" if value else "0"]
            self.do("xinput", "set-prop", number, prop, *values)
            del self.properties[number]

    def do_pointer(self, command):
        name, key, value = command["id"], command["key"], command["value"]
        if key not in TOGGLES and key != "speed":
            raise ValueError("Unknown setting.")
        self.set_pointer(name, key, value)
        saved = self.section("pointers")
        known = saved.get(name) if isinstance(saved.get(name), dict) else {}
        self.save("pointers", {**saved, name: {**known, key: value}})

    do_speed = do_pointer

    def restore_inputs(self):
        for name, choices in self.section("pointers").items():
            if name in self.pointers() and isinstance(choices, dict):
                for key, value in choices.items():
                    if key in TOGGLES or key == "speed":
                        self.attempt(self.set_pointer, name, key, value)
        keyboard = self.section("keyboard")
        if self.known_layout(keyboard.get("layout"), keyboard.get("variant")):
            self.attempt(self.set_layout, keyboard["layout"], keyboard["variant"])
        if repeat := self.section("repeat"):
            self.attempt(self.set_repeat, repeat)

    @staticmethod
    def attempt(action, *args):
        try:
            action(*args)
        except (KeyError, TypeError, ValueError) as error:
            print(f"Ember device setting not restored: {error}", file=sys.stderr)

    # Keyboard

    def known_layout(self, layout, variant):
        return layout in self.layouts and (variant == "" or variant in self.variants.get(layout, {}))

    def set_layout(self, layout, variant):
        self.do("setxkbmap", "-layout", layout, "-variant", variant)

    def set_repeat(self, repeat):
        delay, rate = int(repeat["delay"]), int(repeat["rate"])
        if not 100 <= delay <= 2000 or not 1 <= rate <= 100:
            raise ValueError("Unsupported repeat rate.")
        self.do("xset", "r", "rate", str(delay), str(rate))
        self.do("xset", "r", "on" if repeat["on"] else "off")

    def keyboard(self):
        fields = dict(re.findall(r"^(\w+): +(\S+)$", self.run("setxkbmap", "-query") or "", re.MULTILINE))
        layout = fields.get("layout", "").split(",")[0]
        variant = fields.get("variant", "").split(",")[0]
        known = self.known_layout(layout, variant)
        text = self.run("xset", "q") or ""
        repeat = re.search(r"auto repeat delay:\s+(\d+)\s+repeat rate:\s+(\d+)", text)
        return {
            "layout": layout, "variant": variant,
            # The name Ash passes to Linux applications.
            "xkb": (f"{layout}({variant})" if variant else layout) if known else "",
            "repeat": {"on": bool(re.search(r"auto repeat:\s+on", text)),
                       "delay": int(repeat[1]), "rate": max(int(repeat[2]), 1)} if repeat else None}

    def do_layout(self, command):
        layout, variant = command["layout"], command.get("variant", "")
        if not self.known_layout(layout, variant):
            raise ValueError("Unknown keyboard layout.")
        self.set_layout(layout, variant)
        self.save("keyboard", {"layout": layout, "variant": variant})

    def do_repeat(self, command):
        repeat = {**(self.keyboard()["repeat"] or {}),
                  **{k: command[k] for k in ("on", "delay", "rate") if k in command}}
        self.set_repeat(repeat)
        self.save("repeat", repeat)

    # Choices that Ash applies itself

    def do_zoom(self, command):
        self.save("zoom", min(max(float(command["value"]), 0.25), 5))

    def do_night(self, command):
        self.save("night", {"on": bool(command["on"]), "warmth": min(max(float(command["warmth"]), 0), 1)})

    def state(self):
        _, outputs = self.displays()
        keyboard = self.keyboard()
        left = max(0, round(self.deadline - time.monotonic())) if self.previous else None
        return {
            "displays": [{
                "id": o["id"], "name": display_name(o["id"]), "on": o["on"], "size": o["size"],
                "sizes": sorted(o["modes"], key=area, reverse=True), "rate": o["rate"],
                "rates": [rate for rate in o["modes"].get(o["size"], []) if float(rate)],
                "rotation": o["rotation"]} for o in outputs],
            "layout": self.layout(outputs), "confirm": left, "brightness": self.brightness(),
            "sound": self.sound(), "pointers": self.describe_pointers(),
            "keyboard": {**keyboard, "layouts": [{"id": k, "name": v} for k, v in
                                                 sorted(self.layouts.items(), key=lambda item: item[1])],
                         "variants": [{"id": k, "name": v} for k, v in
                                      self.variants.get(keyboard["layout"], {}).items()]},
            "error": self.error}

    def handle(self, command):
        action = getattr(self, f"do_{command.get('action')}", None)
        if not action:
            return
        try:
            action(command)
            self.error = ""
        except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
            self.error = str(error) if type(error) in (OSError, ValueError) else "This setting is not valid."

    def tick(self):
        if self.previous and time.monotonic() >= self.deadline:
            self.attempt(self.do_revert, {})
        inputs = self.input_ids()
        if inputs != self.inputs:
            first = self.inputs is None
            self.inputs, self.properties = inputs, {}
            if not first:
                self.restore_inputs()
        size, outputs = self.displays()
        key = self.key(outputs)
        if self.outputs not in (None, key):
            self.previous = None
            self.attempt(self.restore_displays, outputs)
        self.outputs = key
        if self.screen is None:
            self.screen = size
        elif size != self.screen:
            self.fit()

    def restore(self):
        """Applies the saved choices and returns the ones Ash needs at startup."""
        self.attempt(self.restore_displays, self.displays(probe=True)[1])
        self.inputs = self.input_ids()
        self.restore_inputs()
        zoom, night, keyboard = self.saved.get("zoom"), self.section("night"), self.keyboard()
        result = []
        if isinstance(zoom, (int, float)) and 0.25 <= zoom <= 5:
            result.append(f"--ember-zoom={zoom}")
        if keyboard["xkb"]:
            result.append(f"--ember-keyboard={keyboard['xkb']}")
        if repeat := keyboard["repeat"]:
            result.append(f"--ember-key-repeat={int(repeat['on'])},{repeat['delay']},{1000 // repeat['rate']}")
        if night:
            result.append(f"--ember-night-light={int(bool(night.get('on')))},{night.get('warmth', 0.5)}")
        return result


def area(size):
    width, height = map(int, size.split("x"))
    return width * height, width


def percent(command):
    return min(max(int(command["value"]), 0), 100)


def queue(commands, command):
    """Adds a command, keeping only the latest position of a dragged slider."""
    if command.get("action") in SLIDERS:
        def target(item):
            return [item.get(k) for k in ("action", "id", "key")] + sorted(item)
        commands[:] = [c for c in commands if target(c) != target(command)]
    commands.append(command)


def serve(directory):
    devices = Devices()
    published = None
    watched = 0
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
        channel.bind(str(directory / "device"))
        while True:
            devices.tick()
            if time.monotonic() < watched:
                state = json.dumps(devices.state())
                if state != published:
                    temporary = directory / "devices.tmp"
                    temporary.write_text(state)
                    temporary.replace(directory / "devices")
                    published = state
            select.select([channel], [], [], 1 if devices.previous else IDLE_SECONDS)
            commands = []
            for _ in range(64):
                try:
                    command = json.loads(channel.recv(4096, socket.MSG_DONTWAIT))
                except BlockingIOError:
                    break
                except ValueError:
                    continue
                if isinstance(command, dict):
                    queue(commands, command)
            for command in commands:
                if command.get("action") == "watch":
                    watched = time.monotonic() + WATCH_SECONDS
                else:
                    devices.handle(command)


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "restore":
        for switch in Devices().restore():
            print(switch)
    else:
        serve(Path(sys.argv[1]))

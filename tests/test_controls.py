import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ember_controls import change, queue, save_profile, status


class Host:
    def __init__(self, **replies):
        self.replies = {
            "pactl get-sink-volume": "Volume: 35%",
            "pactl get-sink-mute": "Mute: no",
            "pactl get-default-source": "alsa_input.internal",
            "pactl get-source-mute": "Mute: yes",
            "brightnessctl -c": "intel,backlight,60,60%,100",
            "busctl --system": "PID=1",
            "bluetoothctl show": "Powered: yes",
            "bluetoothctl devices": "Device FF:FF Test Headset",
            "nmcli device": "wifi:connected:Cafe: Upstairs\nethernet:unavailable:",
            "nmcli signal": "*:62\n :90",
            "nmcli radio": "enabled",
        }
        self.replies.update({k.replace("_", " "): v for k, v in replies.items()})
        self.calls = []

    def __call__(self, *args):
        self.calls.append(" ".join(args))
        if args[0] == "nmcli" and args[1] == "-t":
            return self.replies["nmcli signal" if "IN-USE,SIGNAL" in args else "nmcli device"]
        return self.replies.get(" ".join(args[:2]), "")


class ControlTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_status(self):
        state = status(Host(), self.root)
        for key, value in dict(volume=35, muted=False, mic=False, input="Muted", brightness=60,
                               network="Wi-Fi", connection="Cafe: Upstairs", connected=True,
                               wired=False, signal=62, bluetooth=True, adapter="Test Headset").items():
            self.assertEqual(state[key], value, key)

    def test_ethernet(self):
        state = status(Host(**{"nmcli device": "ethernet:connected:Wired\nwifi:disconnected:"}), self.root)
        self.assertTrue(state["wired"] and state["connected"])
        self.assertNotIn("signal", state)

    def test_missing_hardware(self):
        state = status(lambda *_: None, self.root)
        for key in ("volume", "mic", "brightness", "bluetooth", "connected"):
            self.assertNotIn(key, state)

    def test_monitor_is_not_a_microphone(self):
        host = Host(**{"pactl get-default-source": "alsa_output.internal.monitor"})
        self.assertNotIn("mic", status(host, self.root))

    def test_bluetooth_without_service(self):
        host = Host(**{"busctl --system": None})
        self.assertNotIn("bluetooth", status(host, self.root))
        self.assertFalse(change("bluetooth", host))
        self.assertFalse(any(call.startswith("bluetoothctl") for call in host.calls))

    def test_change(self):
        for action, expected in [
            ("volume:40", "pactl set-sink-mute @DEFAULT_SINK@ 0"),
            ("volume:0", "pactl set-sink-mute @DEFAULT_SINK@ 1"),
            ("brightness:0", "brightnessctl -c backlight set 5%"),
            ("mic", "pactl set-source-mute @DEFAULT_SOURCE@ toggle"),
            ("wifi", "nmcli radio wifi off"),
            ("bluetooth", "bluetoothctl power off"),
        ]:
            host = Host()
            self.assertTrue(change(action, host), action)
            self.assertEqual(host.calls[-1], expected)
        for action in ("volume:101", "volume:-1", "brightness:1;id", "unknown", ""):
            host = Host()
            self.assertFalse(change(action, host), action)
            self.assertEqual(host.calls, [])

    def test_profile(self):
        with patch.dict("os.environ", XDG_CONFIG_HOME=str(self.root), XDG_CACHE_HOME=str(self.root)):
            images = self.root / "ember/avatars"
            images.mkdir(parents=True)
            (images / "84.png").touch()
            used = []
            self.assertEqual(save_profile("profile:7:84:0: Zo\u00eb:\n B ", used.append), {"id": "7", "error": ""})
            state = status(Host(), self.root)
            self.assertEqual((state["name"], state["avatar"]), ("Zo\u00eb: B", 84))
            self.assertEqual([a["index"] for a in state["avatars"]], [84])
            self.assertEqual(used, [])
            save_profile("profile:8:84:1:Zo\u00eb", used.append)
            self.assertEqual(used, [images / "84.png"])
            for command in ("profile:9:84:0: ", "profile:9:85:0:Zo\u00eb", "profile:9:9999:0:Zo\u00eb"):
                self.assertTrue(save_profile(command)["error"], command)
            self.assertEqual(save_profile("profile:x:84:0:Zo\u00eb"), {})
            self.assertEqual(status(Host(), self.root)["name"], "Zo\u00eb")

    def test_queue(self):
        commands = []
        for command in ("volume:10", "mic", "volume:20", "mic", "refresh", "brightness:5"):
            queue(commands, command)
        self.assertEqual(commands, ["mic", "volume:20", "mic", "brightness:5"])


if __name__ == "__main__":
    unittest.main()

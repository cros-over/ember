"""Runs ember_connections against python-dbusmock's NetworkManager and BlueZ on a private bus.

Needs python3-dbusmock. Never talks to the host's system bus.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

try:
    import dbus
    import dbusmock
except ImportError:
    raise unittest.SkipTest("python3-dbusmock is not installed")

from ember_connections import security

NM = "org.freedesktop.NetworkManager"
HEADSET = "/org/bluez/hci0/dev_11_22_33_44_55_66"


class SecurityTest(unittest.TestCase):
    def test_kinds(self):
        for point, kind in (({}, "none"), ({"Flags": 1}, "wep"), ({"Flags": 1, "RsnFlags": 0x188}, "psk"),
                            ({"RsnFlags": 0x588}, "psk"), ({"RsnFlags": 0x488}, "sae"),
                            ({"RsnFlags": 0x288}, "enterprise"), ({"RsnFlags": 0x888}, "owe")):
            self.assertEqual(security(point), kind)


class ConnectionsTest(dbusmock.DBusTestCase):
    @classmethod
    def setUpClass(cls):
        cls.start_system_bus()
        cls.bus = cls.get_dbus(system_bus=True)

    def setUp(self):
        self.servers = []
        self.nm = self.mock("networkmanager")
        self.bluez = self.mock("bluez5")
        self.wifi = self.nm.AddWiFiDevice("radio", "wlan0", 30)
        for name, ssid, strength, flags in (("a", "Cedar", 82, 0x100), ("b", "Cafe", 40, 0), ("c", "Cedar", 20, 0x100)):
            self.nm.AddAccessPoint(self.wifi, name, ssid, f"00:23:F8:7E:12:B{name}", 2, 2425, 5400, strength, flags)
        self.bluez.AddAdapter("hci0", "laptop")
        self.bluez.AddDevice("hci0", "11:22:33:44:55:66", "Headset")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        helper = Path(sys.modules["ember_connections"].__file__)
        self.helper = subprocess.Popen([sys.executable, str(helper), str(self.root)])
        self.addCleanup(self.stop, self.helper)
        self.channel = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.addCleanup(self.channel.close)
        self.wait(lambda: (self.root / "connect").exists())
        self.count = 0
        self.page = "network"
        self.wait(lambda: self.state()["bluetooth"]["available"] and self.state()["network"]["networks"])

    def mock(self, template):
        server, proxy = self.spawn_server_template(template, {}, stdout=subprocess.DEVNULL)
        self.addCleanup(self.stop, server)
        return proxy

    @staticmethod
    def stop(process):
        process.terminate()
        process.wait()

    def send(self, **command):
        self.channel.sendto(json.dumps(command).encode(), str(self.root / "connect"))

    def state(self):
        self.send(action="watch", page=self.page)
        try:
            return json.loads((self.root / "connections").read_text())
        except FileNotFoundError:
            return {"network": {"networks": []}, "bluetooth": {"available": False}, "results": {}, "prompt": None}

    def wait(self, check):
        for _ in range(100):
            value = check()
            if value:
                return value
            time.sleep(.05)
        self.fail(f"Timed out. {(self.root / 'connections').read_text()}")

    def request(self, action, **args):
        self.count += 1
        request = str(self.count)
        self.send(action=action, id=request, **args)
        self.wait(lambda: request in self.state()["results"])
        return self.state()["results"][request]

    def network(self, name):
        return next((n for n in self.state()["network"]["networks"] if n["name"] == name), None)

    def device(self):
        return next((d for d in self.state()["bluetooth"]["devices"] if d["id"] == HEADSET), None)

    def settings(self):
        manager = dbus.Interface(self.bus.get_object(NM, "/org/freedesktop/NetworkManager/Settings"), NM + ".Settings")
        return [dbus.Interface(self.bus.get_object(NM, path), NM + ".Settings.Connection").GetSettings()
                for path in manager.ListConnections()]

    def test_join_and_forget(self):
        self.assertEqual([(n["name"], n["level"], n["security"], n["known"])
                          for n in self.state()["network"]["networks"]],
                         [("Cedar", 3, "psk", False), ("Cafe", 2, "none", False)])
        cedar = self.network("Cedar")["id"]
        self.assertIn("8 to 63", self.request("join", network=cedar, password="short"))
        self.assertEqual(self.settings(), [])
        self.assertEqual(self.request("join", network=cedar, password="correct horse"), "")
        saved = self.settings()
        self.assertEqual(len(saved), 1)
        self.assertEqual(bytes(saved[0]["802-11-wireless"]["ssid"]), b"Cedar")
        self.assertEqual(saved[0]["802-11-wireless-security"]["key-mgmt"], "wpa-psk")
        self.wait(lambda: self.network("Cedar")["state"] == "connected" and self.network("Cedar")["known"])
        self.assertEqual(self.request("forget_network", network=cedar), "")
        self.wait(lambda: not self.network("Cedar")["known"])
        self.assertEqual(self.settings(), [])

    def test_wrong_password_is_not_saved(self):
        manager = self.bus.get_object(NM, "/org/freedesktop/NetworkManager")
        dbus.Interface(manager, dbusmock.MOCK_IFACE).AddMethod(NM, "AddAndActivateConnection", "a{sa{sv}}oo", "oo",
                          "ret = (dbus.ObjectPath('/made/up'), dbus.ObjectPath('/made/active'))")
        self.nm.AddObject("/made/up", NM + ".Settings.Connection", dbus.Dictionary({}, signature="sv"), [("Delete", "", "", "")])
        made = self.bus.get_object(NM, "/made/up")
        self.count += 1
        request = str(self.count)
        self.send(action="join", id=request, network=self.network("Cedar")["id"], password="wrong password")
        time.sleep(.5)
        dbus.Interface(self.bus.get_object(NM, self.wifi), dbusmock.MOCK_IFACE).EmitSignal(
            NM + ".Device", "StateChanged", "uuu", [dbus.UInt32(120), dbus.UInt32(60), dbus.UInt32(7)])
        self.wait(lambda: request in self.state()["results"])
        self.assertEqual(self.state()["results"][request], "password:Check the password and try again.")
        calls = dbus.Interface(made, dbusmock.MOCK_IFACE).GetCalls()
        self.assertEqual([str(call[1]) for call in calls], ["Delete"])

    def test_radio_and_missing_services(self):
        self.assertTrue(self.state()["network"]["wifi"])
        self.assertEqual(self.request("wifi", on=False), "")
        self.wait(lambda: self.state()["network"]["wifi"] is False)
        self.assertEqual(self.request("bluetooth", on=False), "")
        self.wait(lambda: not self.state()["bluetooth"]["powered"])
        self.assertTrue(self.request("pair", device="/org/bluez/hci0/dev_none"))
        for bad in (b"", b"[]", b"{}", b'{"action": "missing"}', b'{"action": 3}', b"\xff"):
            self.channel.sendto(bad, str(self.root / "connect"))
        self.stop(self.helper_owner(NM))
        self.wait(lambda: not self.state()["network"]["available"])
        self.assertIsNone(self.helper.poll())

    def helper_owner(self, name):
        pid = self.bus.get_object("org.freedesktop.DBus", "/").GetConnectionUnixProcessID(name)
        return next(p for p in self.servers_running() if p.pid == pid)

    def servers_running(self):
        return [cleanup[1][0] for cleanup in self._cleanups if cleanup[0] == self.stop]

    def test_bluetooth(self):
        self.page = "bluetooth"
        adapter = self.bus.get_object("org.bluez", "/org/bluez/hci0")
        discovering = lambda: adapter.Get("org.bluez.Adapter1", "Discovering", dbus_interface=dbus.PROPERTIES_IFACE)
        self.wait(lambda: self.state() and discovering())
        # The template announces these changes without storing them.
        device = dbus.Interface(self.bus.get_object("org.bluez", HEADSET), dbusmock.MOCK_IFACE)
        for name, value in (("Connect", True), ("Disconnect", False)):
            device.AddMethod("org.bluez.Device1", name, "", "",
                             f"import dbus; self.UpdateProperties('org.bluez.Device1', {{'Connected': dbus.Boolean({value})}})")
        self.assertEqual((self.device()["paired"], self.device()["icon"]), (False, "phone"))
        self.assertEqual(self.request("pair", device=HEADSET), "")
        self.wait(lambda: self.device()["paired"] and self.device()["connected"])
        self.assertEqual(self.request("disconnect", device=HEADSET), "")
        self.wait(lambda: not self.device()["connected"])
        self.assertEqual(self.request("connect", device=HEADSET), "")
        self.wait(lambda: self.device()["connected"])
        self.assertEqual(self.request("forget_device", device=HEADSET), "")
        self.wait(lambda: self.device() is None)
        self.page = "network"
        self.state()
        self.wait(lambda: not discovering())

    def test_no_system_bus(self):
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run([sys.executable, self.helper.args[1], folder], check=True, timeout=10, capture_output=True,
                           env={**os.environ, "DBUS_SYSTEM_BUS_ADDRESS": "unix:path=/nonexistent"})
            state = json.loads((Path(folder) / "connections").read_text())
        self.assertFalse(state["network"]["available"] or state["bluetooth"]["available"])

    def test_pairing_prompts(self):
        self.page = "bluetooth"
        self.bluez.AddMethod("org.test", "Ask", "ssu", "", """
import dbus
emit = self.EmitSignal
agent = dbus.Interface(self.connection.get_object(args[0], '/org/ember/agent'), 'org.bluez.Agent1')
extra = [args[2]] if args[1] == 'RequestConfirmation' else []
getattr(agent, args[1])(dbus.ObjectPath('%s'), *extra,
    reply_handler=lambda *v, emit=emit: emit('org.test', 'Answer', 's', [str(v)]),
    error_handler=lambda e, emit=emit: emit('org.test', 'Answer', 's', [e.get_dbus_name()]))
""" % HEADSET)
        self.state()
        time.sleep(.5)
        pid = self.helper.pid
        daemon = self.bus.get_object("org.freedesktop.DBus", "/")
        name = next(n for n in daemon.ListNames() if n.startswith(":")
                    and daemon.GetConnectionUnixProcessID(n) == pid)
        log = subprocess.Popen(["busctl", "--address=" + os.environ["DBUS_SYSTEM_BUS_ADDRESS"], "monitor",
                                "--match=interface='org.test',member='Answer'"], stdout=subprocess.PIPE, text=True)
        self.addCleanup(log.stdout.close)
        self.addCleanup(self.stop, log)
        time.sleep(.5)
        ask = dbus.Interface(self.bus.get_object("org.bluez", "/"), "org.test").Ask

        def answered():
            for line in log.stdout:
                if "STRING" in line:
                    return line

        ask(name, "RequestConfirmation", dbus.UInt32(42))
        prompt = self.wait(lambda: self.state()["prompt"])
        self.assertEqual((prompt["kind"], prompt["code"], prompt["name"]), ("confirm", "000042", "Headset"))
        self.assertEqual(self.request("answer", prompt=prompt["id"], accept=True), "")
        self.assertIn("()", answered())
        ask(name, "RequestPasskey", dbus.UInt32(0))
        prompt = self.wait(lambda: self.state()["prompt"])
        self.assertIn("6 digits", self.request("answer", prompt=prompt["id"], accept=True, code="x"))
        self.assertEqual(self.request("answer", prompt=prompt["id"], accept=True, code="001234"), "")
        self.assertIn("1234", answered())
        ask(name, "RequestConfirmation", dbus.UInt32(1))
        prompt = self.wait(lambda: self.state()["prompt"])
        self.request("answer", prompt=prompt["id"], accept=False)
        self.assertIn("Rejected", answered())
        with self.assertRaises(dbus.DBusException):
            dbus.Interface(self.bus.get_object(name, "/org/ember/agent"), "org.bluez.Agent1").RequestAuthorization(
                dbus.ObjectPath(HEADSET))
        self.assertIsNone(self.state()["prompt"])


if __name__ == "__main__":
    unittest.main()

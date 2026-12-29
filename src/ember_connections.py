import json
import os
import re
import socket
import sys
import time
from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

NM = "org.freedesktop.NetworkManager"
NM_PATH = "/org/freedesktop/NetworkManager"
WIFI = "802-11-wireless"
BLUEZ = "org.bluez"
AGENT_PATH = "/org/ember/agent"
AGENT = Gio.DBusNodeInfo.new_for_xml("""<node><interface name="org.bluez.Agent1">
<method name="Release"/><method name="Cancel"/>
<method name="RequestPinCode"><arg type="o" direction="in"/><arg type="s" direction="out"/></method>
<method name="DisplayPinCode"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
<method name="RequestPasskey"><arg type="o" direction="in"/><arg type="u" direction="out"/></method>
<method name="DisplayPasskey"><arg type="o" direction="in"/><arg type="u" direction="in"/>
<arg type="q" direction="in"/></method>
<method name="RequestConfirmation"><arg type="o" direction="in"/><arg type="u" direction="in"/></method>
<method name="RequestAuthorization"><arg type="o" direction="in"/></method>
<method name="AuthorizeService"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
</interface></node>""").interfaces[0]
WATCH_SECONDS = 6
SCAN_SECONDS = 15
JOIN_SECONDS = 60
PAIR_SECONDS = 120
FAILURES = {5: "Connected, but the network did not provide an address.",
            7: "Check the password and try again.",
            53: "The network is out of range."}
ERRORS = {
    "AuthenticationCanceled": "Pairing was canceled.",
    "AuthenticationFailed": "Pairing failed. Check the code and try again.",
    "AuthenticationRejected": "The device refused to pair.",
    "AuthenticationTimeout": "The device did not answer in time.",
    "ConnectionAttemptFailed": "Could not reach the device. Make sure it is on and nearby.",
    "PermissionDenied": "Your Linux account is not allowed to change this.",
    "AccessDenied": "Your Linux account is not allowed to change this.",
    "NoReply": "The device did not answer in time.",
    "Timeout": "The device did not answer in time.",
}


def security(point):
    flags = point.get("WpaFlags", 0) | point.get("RsnFlags", 0)
    if flags & 0x100:
        return "psk"
    if flags & 0x400:
        return "sae"
    if flags & 0x2200:
        return "enterprise"
    if flags & 0x800:
        return "owe"
    return "wep" if point.get("Flags", 0) & 1 and not flags else "none"


def wifi_settings(ssid, kind, password, hidden):
    result = {"connection": {"id": GLib.Variant("s", ssid.decode("utf-8", "replace")),
                             "type": GLib.Variant("s", WIFI)},
              WIFI: {"ssid": GLib.Variant("ay", ssid)}}
    if hidden:
        result[WIFI]["hidden"] = GLib.Variant("b", True)
    if kind in ("psk", "sae", "owe"):
        secure = {"key-mgmt": GLib.Variant("s", {"psk": "wpa-psk"}.get(kind, kind))}
        if kind != "owe":
            secure["psk"] = GLib.Variant("s", password)
        result[WIFI + "-security"] = secure
    return result


def with_password(settings, password):
    """Copies an a{sa{sv}} variant, replacing its Wi-Fi password."""
    result = {}
    for i in range(settings.n_children()):
        section = settings.get_child_value(i)
        values = section.get_child_value(1)
        items = (values.get_child_value(j) for j in range(values.n_children()))
        result[section.get_child_value(0).get_string()] = {
            item.get_child_value(0).get_string(): item.get_child_value(1).get_variant() for item in items}
    secure = result.setdefault(WIFI + "-security", {})
    secure["psk"] = GLib.Variant("s", password)
    secure["psk-flags"] = GLib.Variant("u", 0)
    return result


def explain(error):
    name = (Gio.DBusError.get_remote_error(error) or "").rpartition(".")[2]
    if name in ERRORS:
        return ERRORS[name]
    if error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.TIMED_OUT):
        return ERRORS["Timeout"]
    Gio.DBusError.strip_remote_error(error)
    return error.message or "Linux could not complete the request."


class Connections:
    """Publishes and changes the host's networks and Bluetooth devices.

    Runs on GLib's default main context. Does nothing until Settings asks,
    and stops scanning and pairing when Settings goes away.
    """

    def __init__(self, directory, bus):
        self.directory, self.bus = directory, bus
        self.objects = {NM: None, BLUEZ: None}
        self.owners = {}
        self.saved = {}  # Settings path to its unpacked settings, or None while loading.
        self.page = ""
        self.seen = self.scanned = 0
        self.discovering = self.agent = 0
        self.queued = False
        self.results = {}
        self.busy = {}
        self.join = None
        self.prompt = self.invocation = None
        self.prompts = 0
        for service in (NM, BLUEZ):
            bus.signal_subscribe(service, None, None, None, None, Gio.DBusSignalFlags.NONE, self.signal)
            Gio.bus_watch_name_on_connection(
                bus, service, Gio.BusNameWatcherFlags.NONE,
                lambda _, name, owner: self.owner(name, owner), lambda _, name: self.owner(name, None))
        self.channel = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_NONBLOCK)
        self.channel.bind(str(directory / "connect"))
        GLib.io_add_watch(self.channel.fileno(), GLib.PRIORITY_DEFAULT, GLib.IO_IN, self.receive)
        GLib.timeout_add_seconds(2, self.tick)

    @property
    def watched(self):
        return time.monotonic() - self.seen < WATCH_SECONDS if self.seen else False

    def call(self, service, path, interface, method, args=None, done=None, timeout=25):
        def finish(bus, answer):
            try:
                value, error = bus.call_finish(answer), None
            except GLib.Error as problem:
                value, error = None, problem
            if done:
                done(value, error)

        self.bus.call(service, path, interface, method, args, None,
                      Gio.DBusCallFlags.NO_AUTO_START, timeout * 1000, None, finish)

    def set(self, service, path, interface, name, value, done=None):
        self.call(service, path, "org.freedesktop.DBus.Properties", "Set",
                  GLib.Variant("(ssv)", (interface, name, value)), done)

    def owner(self, service, owner):
        self.owners[service] = owner
        if not owner:
            self.objects[service] = None
            if service == NM:
                self.saved.clear()
            else:
                self.discovering = self.agent = 0
                self.close_prompt()
        self.refresh()

    def signal(self, _bus, _sender, path, interface, name, args):
        if interface == NM + ".Device" and name == "StateChanged" and self.join:
            state, _, reason = args.unpack()
            if path == self.join["device"]:
                if state == 100:
                    self.joined("")
                elif state == 120:
                    self.joined(FAILURES.get(reason, "Could not connect. Try again."), reason == 7)
        elif interface == NM + ".Settings.Connection" and name == "Updated":
            self.saved.pop(path, None)
        self.refresh()

    def refresh(self):
        if self.queued or not (self.watched or self.join):
            return
        self.queued = True
        GLib.timeout_add(250, self.fetch)

    def fetch(self):
        self.queued = False
        for service, path in ((NM, "/org/freedesktop"), (BLUEZ, "/")):
            if self.owners.get(service):
                self.call(service, path, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects",
                          done=lambda value, error, service=service: self.fetched(service, value))
        self.publish()
        return GLib.SOURCE_REMOVE

    def fetched(self, service, value):
        if not self.owners.get(service):
            return
        self.objects[service] = value.unpack()[0] if value else None
        if service == NM:
            current = {path for path, item in (self.objects[NM] or {}).items()
                       if NM + ".Settings.Connection" in item}
            self.saved = {path: item for path, item in self.saved.items() if path in current}
            for path in current - self.saved.keys():
                self.saved[path] = None
                self.call(NM, path, NM + ".Settings.Connection", "GetSettings",
                          done=lambda value, error, path=path: self.loaded(path, value))
            if self.join and any(n["id"] == self.join["ssid"] and n["state"] == "connected"
                                 for n in self.networks()["networks"]):
                self.joined("")
        self.publish()

    def loaded(self, path, value):
        if path in self.saved:
            self.saved[path] = value.unpack()[0] if value else {}
        self.publish()

    def ssid(self, connection):
        return bytes((self.saved.get(connection) or {}).get(WIFI, {}).get("ssid", ()))

    def devices(self, kind):
        return {path: {**item[NM + ".Device"], **item.get(NM + ".Device.Wireless", {}),
                       **item.get(NM + ".Device.Wired", {})}
                for path, item in sorted((self.objects[NM] or {}).items())
                if item.get(NM + ".Device", {}).get("DeviceType") == kind
                and item[NM + ".Device"].get("State", 0) > 10}

    def link(self, device):
        """Returns the state and IPv4 address of a network device."""
        state = device.get("State", 0)
        config = self.objects[NM].get(device.get("Ip4Config", "/"), {}).get(NM + ".IP4Config", {})
        address = next((a.get("address", "") for a in config.get("AddressData", ())), "")
        return ("connected" if state == 100 else "connecting" if 40 <= state < 100 else ""), address

    def networks(self):
        objects = self.objects[NM]
        if objects is None:
            return {"available": False, "wifi": None, "networks": [], "wired": []}
        found = {}
        known = {self.ssid(path) for path in self.saved} - {b""}
        radios = self.devices(2)
        for path, device in radios.items():
            state, address = self.link(device)
            active = objects.get(device.get("ActiveConnection", "/"), {}).get(NM + ".Connection.Active", {})
            current = self.ssid(active.get("Connection"))
            for point_path in device.get("AccessPoints", ()):
                point = objects.get(point_path, {}).get(NM + ".AccessPoint")
                ssid = bytes(point["Ssid"]) if point else b""
                if not ssid.strip(b"\0"):
                    continue
                old = found.get(ssid)
                if old and (old["state"] or old["raw"] >= point["Strength"]):
                    continue
                found[ssid] = {
                    "id": ssid.hex(), "name": ssid.decode("utf-8", "replace"), "raw": point["Strength"],
                    "level": min(4, (point["Strength"] + 12) // 25), "security": security(point),
                    "known": ssid in known, "device": path, "point": point_path, "state": "", "address": ""}
            if state and current:
                item = found.setdefault(current, {
                    "id": current.hex(), "name": current.decode("utf-8", "replace"), "raw": 0,
                    "level": 0, "security": "none", "known": True, "point": "/"})
                item.update(state=state, address=address, device=path)
        order = {"connected": 0, "connecting": 1, "": 2}
        networks = sorted(found.values(), key=lambda n: (
            order[n["state"]], not n["known"], -n["level"], n["name"].casefold(), n["id"]))
        wired = []
        for path, device in self.devices(1).items():
            state, address = self.link(device)
            wired.append({"id": path, "name": device.get("Interface", ""), "state": state,
                          "address": address, "plugged": device.get("State", 0) > 20})
        manager = objects.get(NM_PATH, {}).get(NM, {})
        return {"available": True, "networks": networks, "wired": wired,
                "wifi": manager.get("WirelessEnabled", False) if radios else None,
                "blocked": not manager.get("WirelessHardwareEnabled", True)}

    def adapter(self):
        adapters = sorted((not item[BLUEZ + ".Adapter1"].get("Powered"), path)
                          for path, item in (self.objects[BLUEZ] or {}).items() if BLUEZ + ".Adapter1" in item)
        return adapters[0][1] if adapters else None

    def bluetooth(self):
        adapter = self.adapter()
        if not adapter:
            return {"available": False, "powered": False, "devices": []}
        powered = self.objects[BLUEZ][adapter][BLUEZ + ".Adapter1"].get("Powered", False)
        devices = []
        for path, item in self.objects[BLUEZ].items():
            device = item.get(BLUEZ + ".Device1")
            if not device or device.get("Adapter") != adapter:
                continue
            paired = device.get("Paired", False)
            if not paired and path not in self.busy and not ("RSSI" in device and device.get("Name")):
                continue
            devices.append({
                "id": path, "name": device.get("Alias") or device.get("Address", ""), "paired": paired,
                "icon": device.get("Icon", ""), "connected": device.get("Connected", False),
                "busy": self.busy.get(path, ""),
                "battery": item.get(BLUEZ + ".Battery1", {}).get("Percentage", -1)})
        devices.sort(key=lambda d: (not d["connected"], d["name"].casefold(), d["id"]))
        return {"available": True, "powered": powered, "devices": devices}

    def publish(self):
        network = self.networks()
        for item in network["networks"]:
            del item["raw"], item["device"], item["point"]
        state = {"network": network, "bluetooth": self.bluetooth(), "prompt": self.prompt,
                 "results": self.results}
        path = self.directory / "connections.tmp"
        path.write_text(json.dumps(state))
        path.replace(self.directory / "connections")

    def finish(self, request, error=""):
        self.results[request] = error
        while len(self.results) > 16:
            del self.results[next(iter(self.results))]
        self.publish()
        self.refresh()

    def reply(self, request):
        return lambda value, error: self.finish(request, explain(error) if error else "")

    def receive(self, *_):
        for _ in range(32):
            try:
                data = self.channel.recv(4096)
            except BlockingIOError:
                break
            try:
                command = json.loads(data)
                action, request = command["action"], str(command.get("id", ""))
                handler = getattr(self, "do_" + action)
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            try:
                handler(request, command)
            except (ValueError, KeyError, TypeError, GLib.Error) as error:
                self.finish(request, str(error) if type(error) is ValueError else "That is no longer available.")
        return GLib.SOURCE_CONTINUE

    def tick(self):
        if not self.watched:
            self.page = ""
        self.scan()
        if self.join and time.monotonic() > self.join["deadline"]:
            self.joined("The network did not answer in time.")
        return GLib.SOURCE_CONTINUE

    def scan(self):
        if self.page == "network" and time.monotonic() - self.scanned > SCAN_SECONDS:
            for path in self.devices(2):
                self.scanned = time.monotonic()
                self.call(NM, path, NM + ".Device.Wireless", "RequestScan", GLib.Variant("(a{sv})", ({},)))
        adapter = self.adapter()
        powered = adapter and self.objects[BLUEZ][adapter][BLUEZ + ".Adapter1"].get("Powered")
        wanted = self.page == "bluetooth" and powered
        if wanted and not self.discovering:
            self.discovering = adapter
            self.call(BLUEZ, adapter, BLUEZ + ".Adapter1", "SetDiscoveryFilter",
                      GLib.Variant("(a{sv})", ({"Transport": GLib.Variant("s", "auto")},)))
            self.call(BLUEZ, adapter, BLUEZ + ".Adapter1", "StartDiscovery", done=self.discovery_started)
        elif self.discovering and not wanted:
            if powered:
                self.call(BLUEZ, self.discovering, BLUEZ + ".Adapter1", "StopDiscovery")
            self.discovering = 0
        if self.page == "bluetooth" and adapter and not self.agent:
            self.agent = self.bus.register_object(AGENT_PATH, AGENT, self.ask, None, None)
            self.call(BLUEZ, "/org/bluez", BLUEZ + ".AgentManager1", "RegisterAgent",
                      GLib.Variant("(os)", (AGENT_PATH, "KeyboardDisplay")))
            self.call(BLUEZ, "/org/bluez", BLUEZ + ".AgentManager1", "RequestDefaultAgent",
                      GLib.Variant("(o)", (AGENT_PATH,)))
        elif self.agent and not self.watched:
            self.close_prompt()
            self.call(BLUEZ, "/org/bluez", BLUEZ + ".AgentManager1", "UnregisterAgent",
                      GLib.Variant("(o)", (AGENT_PATH,)))
            self.bus.unregister_object(self.agent)
            self.agent = 0

    def discovery_started(self, value, error):
        if error:
            self.discovering = 0

    def do_watch(self, request, command):
        fresh = not self.watched
        self.seen = time.monotonic()
        page = command.get("page")
        if page != self.page:
            self.page = page
            self.scan()
        if fresh:
            self.refresh()

    def do_wifi(self, request, command):
        self.set(NM, NM_PATH, NM, "WirelessEnabled", GLib.Variant("b", bool(command["on"])), self.reply(request))

    def do_join(self, request, command):
        """Joins the network with the hex-encoded SSID `network`, or a hidden one called `name`."""
        password, hidden = command.get("password", ""), "name" in command
        ssid = command["name"].encode() if hidden else bytes.fromhex(command["network"])
        if not 1 <= len(ssid) <= 32:
            raise ValueError("Enter a network name of up to 32 characters.")
        found = next((n for n in self.networks()["networks"] if n["id"] == ssid.hex()), None)
        kind = found["security"] if found else command.get("security", "none")
        saved = next((path for path in self.saved if self.ssid(path) == ssid), None)
        device = found["device"] if found else next(iter(self.devices(2)), None)
        point = found["point"] if found else "/"
        if not device:
            raise ValueError("No Wi-Fi adapter was found.")
        if not saved and kind in ("enterprise", "wep"):
            raise ValueError("Use Advanced connections to set up this kind of network.")
        if (password or not saved) and kind == "psk" and not re.fullmatch(
                r"[ -~]{8,63}|[0-9a-fA-F]{64}", password):
            raise ValueError("Enter a password of 8 to 63 characters.")
        if not saved and kind == "sae" and not password:
            raise ValueError("Enter the network's password.")
        if self.join:
            self.joined("Another connection was started.")
        self.join = join = {"request": request, "ssid": ssid.hex(), "device": device, "created": None, "failed": False,
                            "deadline": time.monotonic() + JOIN_SECONDS}

        def started(value, error):
            if value and not saved:
                join["created"] = value.unpack()[0]
            if join["failed"]:
                self.discard(join)
            elif error and self.join is join:
                self.joined(explain(error))
            self.refresh()

        def activate(value=None, error=None):
            if error:
                started(None, error)
                return
            self.call(NM, NM_PATH, NM, "ActivateConnection",
                      GLib.Variant("(ooo)", (saved, device, point)), started)

        def update(value, error):
            if error:
                started(None, error)
                return
            self.call(NM, saved, NM + ".Settings.Connection", "Update", GLib.Variant(
                "(a{sa{sv}})", (with_password(value.get_child_value(0), password),)), activate)

        if saved and password:
            self.call(NM, saved, NM + ".Settings.Connection", "GetSettings", done=update)
        elif saved:
            activate()
        else:
            self.call(NM, NM_PATH, NM, "AddAndActivateConnection", GLib.Variant(
                "(a{sa{sv}}oo)", (wifi_settings(ssid, kind, password, hidden), device, point)), started)

    def discard(self, join):
        if join["created"]:
            self.call(NM, join["created"], NM + ".Settings.Connection", "Delete")

    def joined(self, error, password=False):
        join, self.join = self.join, None
        if error:
            join["failed"] = True
            self.discard(join)
        self.finish(join["request"], ("password:" if password else "") + error)

    def do_cancel_join(self, request, command):
        if self.join:
            device = self.join["device"]
            self.joined("The connection was canceled.")
            self.call(NM, device, NM + ".Device", "Disconnect")
        self.finish(request)

    def do_leave(self, request, command):
        if self.join:
            self.joined("The connection was canceled.")
        path = command["device"] if "device" in command else next(
            n["device"] for n in self.networks()["networks"] if n["id"] == command["network"] and n["state"])
        self.call(NM, path, NM + ".Device", "Disconnect", done=self.reply(request))

    def do_plug(self, request, command):
        self.call(NM, NM_PATH, NM, "ActivateConnection",
                  GLib.Variant("(ooo)", ("/", command["device"], "/")), self.reply(request))

    def do_forget_network(self, request, command):
        paths = [path for path in self.saved if self.ssid(path).hex() == command["network"]]
        if not paths:
            raise ValueError("This network is not saved.")
        for path in paths[1:]:
            self.call(NM, path, NM + ".Settings.Connection", "Delete")
        self.call(NM, paths[0], NM + ".Settings.Connection", "Delete", done=self.reply(request))

    def do_bluetooth(self, request, command):
        def done(value, error):
            message = explain(error) if error else ""
            if error and command["on"]:
                message = "Bluetooth could not be turned on. Check for a hardware switch or airplane mode."
            self.finish(request, message)

        self.set(BLUEZ, self.adapter(), BLUEZ + ".Adapter1", "Powered",
                 GLib.Variant("b", bool(command["on"])), done)

    def device(self, command):
        path = command["device"]
        if BLUEZ + ".Device1" not in (self.objects[BLUEZ] or {}).get(path, {}):
            raise KeyError(path)
        return path

    def run(self, request, path, state, method, timeout, done=None):
        """Calls a slow device method, marking the device as busy meanwhile."""
        def finished(value, error):
            self.busy.pop(path, None)
            self.finish(request, explain(error) if error else "")

        self.busy[path] = state
        self.call(BLUEZ, path, BLUEZ + ".Device1", method, done=done or finished, timeout=timeout)
        self.publish()

    def do_pair(self, request, command):
        path = self.device(command)
        if path in self.busy:
            raise ValueError("This device is already busy.")

        def paired(value, error):
            self.close_prompt()
            if error:
                self.busy.pop(path, None)
                self.finish(request, explain(error))
                return
            self.set(BLUEZ, path, BLUEZ + ".Device1", "Trusted", GLib.Variant("b", True))
            self.run(request, path, "connecting", "Connect", 40, connected)

        def connected(value, error):
            self.busy.pop(path, None)
            self.finish(request)

        self.run(request, path, "pairing", "Pair", PAIR_SECONDS, paired)

    def do_connect(self, request, command):
        self.run(request, self.device(command), "connecting", "Connect", 40)

    def do_disconnect(self, request, command):
        self.run(request, self.device(command), "disconnecting", "Disconnect", 25)

    def do_forget_device(self, request, command):
        path = self.device(command)
        self.call(BLUEZ, self.objects[BLUEZ][path][BLUEZ + ".Device1"]["Adapter"], BLUEZ + ".Adapter1",
                  "RemoveDevice", GLib.Variant("(o)", (path,)), self.reply(request))

    def ask(self, _bus, sender, _path, _interface, method, args, invocation):
        if sender != self.owners.get(BLUEZ):
            invocation.return_dbus_error(BLUEZ + ".Error.Rejected", "Unexpected sender")
            return
        args = args.unpack()
        self.close_prompt()
        kind = {"RequestPinCode": "pin", "RequestPasskey": "passkey", "RequestConfirmation": "confirm",
                "RequestAuthorization": "authorize", "AuthorizeService": "authorize",
                "DisplayPinCode": "display", "DisplayPasskey": "display"}.get(method)
        if kind:
            device = (self.objects[BLUEZ] or {}).get(args[0], {}).get(BLUEZ + ".Device1", {})
            code = args[1] if len(args) > 1 and method != "AuthorizeService" else ""
            self.prompts += 1
            self.prompt = {"id": self.prompts, "kind": kind, "device": args[0],
                           "name": device.get("Alias", "Bluetooth device"),
                           "code": f"{code:06d}" if isinstance(code, int) else code}
        if kind and kind != "display":
            self.invocation = invocation
        else:
            invocation.return_value(None)
        self.publish()

    def close_prompt(self, value=None):
        invocation, self.invocation, prompt, self.prompt = self.invocation, None, self.prompt, None
        if invocation and value is None:
            invocation.return_dbus_error(BLUEZ + ".Error.Rejected", "Rejected by the user")
        elif invocation:
            invocation.return_value(value)
        if prompt:
            self.publish()

    def do_answer(self, request, command):
        prompt = self.prompt
        if not prompt or prompt["id"] != command["prompt"]:
            raise KeyError("prompt")
        value = None
        if command["accept"]:
            code = command.get("code", "")
            if prompt["kind"] == "passkey":
                if not re.fullmatch(r"\d{1,6}", code):
                    raise ValueError("Enter the code of up to 6 digits.")
                value = GLib.Variant("(u)", (int(code),))
            elif prompt["kind"] == "pin":
                if not 1 <= len(code.encode()) <= 16:
                    raise ValueError("Enter a PIN of up to 16 characters.")
                value = GLib.Variant("(s)", (code,))
            else:
                value = GLib.Variant("()", ())
        elif prompt["kind"] == "display":
            self.call(BLUEZ, prompt["device"], BLUEZ + ".Device1", "CancelPairing")
        self.close_prompt(value)
        self.finish(request)


def serve(directory):
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
    except GLib.Error as error:
        print(f"Ember connections unavailable: {error.message}", file=sys.stderr)
        (directory / "connections").write_text(json.dumps({
            "network": {"available": False, "wifi": None, "networks": [], "wired": []},
            "bluetooth": {"available": False, "powered": False, "devices": []},
            "prompt": None, "results": {}}))
        return
    bus.set_exit_on_close(False)
    Connections(directory, bus)
    GLib.MainLoop().run()


if __name__ == "__main__":
    os.umask(0o077)
    serve(Path(sys.argv[1]))

"""Serves a pretend NetworkManager and BlueZ for tests/desktop.sh. Needs python3-dbusmock."""
import os
import signal

import dbus
import dbusmock

assert os.environ["DBUS_SYSTEM_BUS_ADDRESS"] == os.environ["EMBER_TEST_BUS"]
PHONE = "/org/bluez/hci0/dev_AA_BB_CC_00_00_01"
spawn = dbusmock.DBusTestCase.spawn_server_template
_, nm = spawn("networkmanager", {})
wifi = nm.AddWiFiDevice("radio", "wlan0", 30)
nm.AddEthernetDevice("wired", "eth0", 20)
for name, ssid, strength, flags in (("a", "Cedar Wireless", 90, 0x100), ("b", "Corner Cafe", 60, 0),
                                    ("c", "Neighbor 5G", 35, 0x400), ("d", "Campus", 45, 0x200)):
    nm.AddAccessPoint(wifi, name, ssid, f"00:23:F8:7E:12:B{name}", 2, 2425, 5400, strength, flags)

_, bluez = spawn("bluez5", {})
bus = dbusmock.DBusTestCase.get_dbus(system_bus=True)
bluez.AddAdapter("hci0", "laptop")
bluez.AddDevice("hci0", "AA:BB:CC:00:00:01", "Pixel")
bluez.AddDevice("hci0", "AA:BB:CC:00:00:02", "Desk Headset")
bluez.PairDevice("hci0", "AA:BB:CC:00:00:02")
for number in (1, 2):
    device = dbus.Interface(bus.get_object("org.bluez", f"{PHONE[:-1]}{number}"), dbusmock.MOCK_IFACE)
    for name, value in (("Connect", True), ("Disconnect", False)):
        device.AddMethod("org.bluez.Device1", name, "", "", "import dbus; "
                         f"self.UpdateProperties('org.bluez.Device1', {{'Connected': dbus.Boolean({value})}})")
dbus.Interface(bus.get_object("org.bluez", PHONE), dbusmock.MOCK_IFACE).AddMethod(
    "org.bluez.Device1", "Pair", "", "", """
import dbus
for name in self.connection.list_names():
    if not name.startswith(':') or name == self.connection.get_unique_name():
        continue
    try:
        self.connection.get_object(name, '/org/ember/agent', introspect=False).RequestConfirmation(
            dbus.ObjectPath('%s'), dbus.UInt32(48213), dbus_interface='org.bluez.Agent1', timeout=30)
        break
    except dbus.DBusException as error:
        if 'Rejected' in error.get_dbus_name():
            raise
else:
    raise dbus.DBusException('no agent', name='org.bluez.Error.AuthenticationFailed')
self.PairDevice('hci0', 'AA:BB:CC:00:00:01')
""" % PHONE)
print("ready", flush=True)
signal.pause()

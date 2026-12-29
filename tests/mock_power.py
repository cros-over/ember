"""Records power requests for tests/greeter.sh instead of acting on them."""
import os
import sys
from pathlib import Path

from gi.repository import Gio, GLib

assert os.environ["DBUS_SYSTEM_BUS_ADDRESS"] == os.environ["EMBER_TEST_BUS"]
NODE = Gio.DBusNodeInfo.new_for_xml("""
<node><interface name="org.freedesktop.login1.Manager">
<method name="PowerOff"><arg type="b" direction="in"/></method>
<method name="CanPowerOff"><arg type="s" direction="out"/></method>
</interface></node>""")


def call(bus, sender, path, interface, method, parameters, invocation):
    if method == "PowerOff":
        Path(sys.argv[1]).write_text(method)
        invocation.return_value(None)
    else:
        invocation.return_value(GLib.Variant("(s)", ("yes",)))


def ready(bus, name):
    bus.register_object("/org/freedesktop/login1", NODE.interfaces[0], call, None, None)


Gio.bus_own_name(Gio.BusType.SYSTEM, "org.freedesktop.login1", Gio.BusNameOwnerFlags.NONE, ready, None, None)
GLib.MainLoop().run()

#!/usr/bin/env python3
"""A stand-in xdg-desktop-portal FileChooser for the input-nwdirectory test.

On Linux, NW.js shows file dialogs through the desktop portal
(org.freedesktop.portal.FileChooser on the D-Bus session bus). There is no real
user to pick a folder in CI, so this answers every open or save dialog at once
with the paths given on the command line, as if the user picked them. Run it on
a private bus under dbus-run-session; it prints that bus's address once it is
up. Needs PyGObject (apt install python3-gi).

Usage: dbus-run-session -- python3 file_chooser_portal.py PATH...
"""

import json  # Emit one machine-readable line per dialog, for debugging.
import os  # Read the bus address this process was started on.
import pathlib  # Turn picked paths into file:// URIs the portal API returns.
import sys  # Take the paths to "pick" from argv and set the exit code.

from gi.repository import Gio, GLib  # GLib main loop and D-Bus bindings.

# The well-known object path every desktop portal interface lives under.
OBJECT = "/org/freedesktop/portal/desktop"

# Describe just the two FileChooser methods NW.js calls, so Gio can dispatch them.
INTERFACE = Gio.DBusNodeInfo.new_for_xml(
    """
<node>
  <interface name="org.freedesktop.portal.FileChooser">
    <method name="OpenFile">
      <arg type="s" name="parent_window" direction="in"/>
      <arg type="s" name="title" direction="in"/>
      <arg type="a{sv}" name="options" direction="in"/>
      <arg type="o" name="handle" direction="out"/>
    </method>
    <method name="SaveFile">
      <arg type="s" name="parent_window" direction="in"/>
      <arg type="s" name="title" direction="in"/>
      <arg type="a{sv}" name="options" direction="in"/>
      <arg type="o" name="handle" direction="out"/>
    </method>
    <property name="version" type="u" access="read"/>
  </interface>
</node>
"""
).interfaces[0]  # new_for_xml wraps it in a node; take the single interface.


def main(paths):
    # The portal returns picks as file:// URIs, so resolve and convert each path.
    uris = [pathlib.Path(p).resolve().as_uri() for p in paths]

    # Called for every OpenFile/SaveFile dialog NW.js opens.
    def open_file(conn, sender, path, interface, method, params, invocation):
        # The result is delivered on a Request object named after the caller and its token.
        caller = sender.lstrip(":").replace(".", "_")
        # Unpack the call to read the dialog's title and its handle_token option.
        _, title, options = params.unpack()
        # The token ties the Response signal below to this specific call.
        token = options["handle_token"]
        # Log the dialog so a failing run shows what was asked.
        print(json.dumps({"method": method, "title": title}), flush=True)
        # The object path the caller watches for its Response signal.
        handle = f"{OBJECT}/request/{caller}/{token}"
        # Answer the method call immediately with that handle.
        invocation.return_value(GLib.Variant("(o)", (handle,)))
        # Then emit Response code 0 (success) carrying the picked URIs.
        conn.emit_signal(
            sender, handle, "org.freedesktop.portal.Request", "Response",
            GLib.Variant("(ua{sv})", (0, {"uris": GLib.Variant("as", uris)})),
        )

    # Connect to the private session bus dbus-run-session created for us.
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    # Serve the FileChooser interface, routing method calls to open_file.
    bus.register_object(
        OBJECT, INTERFACE, open_file, lambda *_: GLib.Variant("u", 4), None
    )
    # Run until the portal name is lost, so NW.js can keep calling it.
    loop = GLib.MainLoop()
    # Claim the portal's well-known name so NW.js finds this stand-in.
    Gio.bus_own_name_on_connection(
        bus, "org.freedesktop.portal.Desktop", Gio.BusNameOwnerFlags.NONE,
        # Once the name is ours, tell the test which bus to point NW.js at.
        lambda *_: print(os.environ["DBUS_SESSION_BUS_ADDRESS"], flush=True),
        # If the name is lost, stop so the process exits.
        lambda *_: loop.quit(),
    )
    # Block here answering dialogs until the loop quits.
    loop.run()
    # Reached only if the name was lost or never acquired, which is a failure.
    return 1


if __name__ == "__main__":
    # Every argument is a path to hand back as a pick.
    sys.exit(main(sys.argv[1:]))

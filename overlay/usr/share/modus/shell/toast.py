"""Notifications: toasts, plus the org.freedesktop.Notifications service for installed apps."""
from gi.repository import Gio, GLib, Gtk, Gtk4LayerShell as LS

from core import clear, hbox, label, vbox, button
from dock import layer

XML = """<node><interface name="org.freedesktop.Notifications">
<method name="Notify"><arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/>
<arg type="s" direction="in"/><arg type="as" direction="in"/><arg type="a{sv}" direction="in"/><arg type="i" direction="in"/><arg type="u" direction="out"/></method>
<method name="CloseNotification"><arg type="u" direction="in"/></method>
<method name="GetCapabilities"><arg type="as" direction="out"/></method>
<method name="GetServerInformation"><arg type="s" direction="out"/><arg type="s" direction="out"/><arg type="s" direction="out"/><arg type="s" direction="out"/></method>
<signal name="NotificationClosed"><arg type="u"/><arg type="u"/></signal><signal name="ActionInvoked"><arg type="u"/><arg type="s"/></signal>
</interface></node>"""


class Toasts:
    def __init__(self, shell):
        self.shell, self.n = shell, 0
        self.win = layer(shell, "modus-toasts", LS.Layer.OVERLAY, (LS.Edge.TOP, LS.Edge.RIGHT))
        self.box = vbox(width_request=360)
        self.win.set_child(self.box)
        Gio.bus_own_name(Gio.BusType.SESSION, "org.freedesktop.Notifications", Gio.BusNameOwnerFlags.REPLACE, self.on_bus, None, None)

    def on_bus(self, con, name):
        info = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
        try:
            con.register_object("/org/freedesktop/Notifications", info, self.method, None, None)
        except (GLib.Error, TypeError):
            pass

    def method(self, con, sender, path, iface, meth, params, inv):
        if meth == "Notify":
            a = params.unpack()
            inv.return_value(GLib.Variant("(u)", (self.show(a[3], a[4]),)))
        elif meth == "GetCapabilities":
            inv.return_value(GLib.Variant("(as)", (["body"],)))
        elif meth == "GetServerInformation":
            inv.return_value(GLib.Variant("(ssss)", ("Modus", "ModusOS", "1", "1.2")))
        else:
            inv.return_value(None)

    def show(self, title, body="", action=None, secs=6):
        self.n += 1
        t = vbox(label(title, "strong", wrap=True, width=36), spacing=3, cls=["toast"])
        if body:
            t.append(label(body[:300], "soft", "small", wrap=True, width=40))
        if action:
            t.append(hbox(button(action[0], lambda: (action[1](), self.drop(t)), "chip"), margin_top=8))
        self.box.append(t)
        self.win.set_visible(True)
        GLib.timeout_add(30, lambda: (t.add_css_class("in"), False)[1])
        GLib.timeout_add_seconds(secs, lambda: (self.drop(t), False)[1])
        return self.n

    def clear(self):
        clear(self.box)
        self.win.set_visible(False)

    def drop(self, t):
        if t.get_parent() is None:
            return
        t.remove_css_class("in")

        def rm():
            if t.get_parent():
                self.box.remove(t)
            if not self.box.get_first_child():
                self.win.set_visible(False)
            return False
        GLib.timeout_add(320, rm)

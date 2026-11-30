#!/usr/bin/python3 -I
"""Sign-in screen for installed systems (greetd greeter, runs as _greetd inside cage)."""
import json
import os
import pwd
import socket
import struct
import sys
import time

sys.path.insert(0, "/usr/share/modus/shell")
sys.dont_write_bytecode = True
import gi
for n, v in (("Gtk", "4.0"), ("Gtk4LayerShell", "1.0"), ("GdkPixbuf", "2.0")):
    gi.require_version(n, v)
from gi.repository import Gdk, GLib, Gtk  # noqa: E402
from core import bg, button, hbox, label, vbox  # noqa: E402
from light import Light  # noqa: E402
from sky import paint  # noqa: E402


class Greetd:
    def __init__(self):
        self.s = socket.socket(socket.AF_UNIX)
        self.s.connect(os.environ["GREETD_SOCK"])

    def call(self, **m):
        b = json.dumps(m).encode()
        self.s.sendall(struct.pack("=I", len(b)) + b)
        n = struct.unpack("=I", self.s.recv(4, socket.MSG_WAITALL))[0]
        return json.loads(self.s.recv(n, socket.MSG_WAITALL))


def login(user, pw):
    g = Greetd()
    r = g.call(type="create_session", username=user)
    while r["type"] == "auth_message":
        kind = r["auth_message_type"]
        r = g.call(type="post_auth_message_response", response=pw if kind in ("secret", "visible") else None)
    if r["type"] != "success":
        g.call(type="cancel_session")
        return {"error": "That password did not match" if r.get("error_type") == "auth_error" else r.get("description", "Could not sign in")}
    r = g.call(type="start_session", cmd=["modus-session"], env=[])
    return {"ok": True} if r["type"] == "success" else {"error": r.get("description", "Could not start the desktop")}


class Greeter(Gtk.Application):
    def do_activate(self):
        css = Gtk.CssProvider()
        css.load_from_path("/usr/share/modus/shell/theme.css")
        dyn = Gtk.CssProvider()
        dyn.load_from_string(":root { --accent: #ffd39a; }")
        for p in (css, dyn):
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), p, 800)
        Gtk.Settings.get_default().set_property("gtk-icon-theme-name", "Adwaita")
        users = [u for u in pwd.getpwall() if 1000 <= u.pw_uid < 60000 and u.pw_shell.endswith("sh")]
        w = Gtk.ApplicationWindow(application=self, css_classes=["welcome"])
        over = Gtk.Overlay()
        area = Gtk.DrawingArea(hexpand=True, vexpand=True)
        area.set_draw_func(lambda a, cr, ww, h: paint(cr, ww, h, time.localtime().tm_hour + time.localtime().tm_min / 60))
        over.set_child(area)
        self.light = Light(180)
        self.clock = label(time.strftime("%H:%M"), "h2", xalign=.5)
        GLib.timeout_add_seconds(5, lambda: (self.clock.set_text(time.strftime("%H:%M")), True)[1])
        names = [(u.pw_gecos.split(",")[0] or u.pw_name) for u in users]
        self.users, self.sel = users, 0
        who = label(names[0] if names else "No account", "h1", xalign=.5)
        self.pw = Gtk.PasswordEntry(placeholder_text="Password", show_peek_icon=True, width_request=320)
        self.pw.connect("activate", lambda *_: self.go())
        self.msg = label("", "err", xalign=.5, visible=False)
        col = vbox(self.light, who, hbox(self.pw, button("Sign in", self.go, "go"), spacing=8, halign=Gtk.Align.CENTER, margin_top=14), self.msg,
                   spacing=10, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        if len(users) > 1:
            d = Gtk.DropDown.new_from_strings(names)

            def pick(*_):
                self.sel = d.get_selected()
                who.set_text(names[self.sel])
            d.connect("notify::selected", pick)
            d.set_halign(Gtk.Align.CENTER)
            col.append(d)
        over.add_overlay(col)
        self.clock.set_valign(Gtk.Align.START)
        self.clock.set_margin_top(28)
        over.add_overlay(self.clock)
        over.add_overlay(hbox(button("Restart", lambda: os.system("systemctl reboot"), "quiet"), button("Shut down", lambda: os.system("systemctl poweroff"), "quiet"),
                              spacing=8, halign=Gtk.Align.END, valign=Gtk.Align.END, margin_end=24, margin_bottom=22))
        w.set_child(over)
        w.present()
        w.fullscreen()
        self.pw.grab_focus()

    def go(self):
        if not self.users:
            return
        self.light.set_state("thinking")
        self.msg.set_visible(False)
        pw = self.pw.get_text()

        def done(r):
            if r.get("ok"):
                self.quit()
            else:
                self.light.set_state("error")
                GLib.timeout_add(900, lambda: (self.light.set_state("idle"), False)[1])
                self.msg.set_text(r.get("error", ""))
                self.msg.set_visible(True)
                self.pw.set_text("")
                self.pw.grab_focus()
        bg(lambda: login(self.users[self.sel].pw_name, pw), done)


Greeter(application_id="os.modus.greeter").run([])

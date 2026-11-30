"""Install ModusOS to a disk (live session only). The work happens in modusd after a human approves."""
import json
import re

from gi.repository import GLib, Gtk

from core import bg, broker, button, clear, hbox, label, load_config, run_cmd, scrolled, vbox
from light import Light


class Installer:
    def __init__(self, shell):
        self.shell, self.disk, self.busy = shell, None, False
        w = self.win = Gtk.ApplicationWindow(application=shell, title="Install ModusOS", default_width=720, default_height=660, css_classes=["modus"])
        w.set_titlebar(Gtk.HeaderBar(title_widget=label("")))
        w.set_hide_on_close(True)
        w.connect("close-request", lambda *_: self.busy)
        self.box = vbox(spacing=14, cls=["page"])
        w.set_child(scrolled(self.box))

    def show(self):
        if not self.busy:
            self.form()
        self.win.present()

    def form(self, err=None):
        clear(self.box)
        self.box.append(label("Install ModusOS", "h1"))
        self.box.append(label("Pick a disk. Everything on it will be erased.", "lead", wrap=True))
        self.disks = vbox(spacing=8)
        self.box.append(self.disks)
        g = Gtk.Grid(column_spacing=12, row_spacing=10, margin_top=10)
        self.f = {}
        for i, (k, t, pw) in enumerate((("fullname", "Your name", 0), ("username", "Username", 0), ("password", "Password", 1),
                                        ("confirm", "Password again", 1), ("hostname", "Computer name", 0))):
            e = Gtk.PasswordEntry(show_peek_icon=True, hexpand=True) if pw else Gtk.Entry(hexpand=True)
            lb = label(t, "soft")
            lb.set_mnemonic_widget(e)
            g.attach(lb, 0, i, 1, 1)
            g.attach(e, 1, i, 1, 1)
            self.f[k] = e
        self.f["hostname"].set_text("modus")
        self.f["fullname"].connect("changed", lambda e: self.f["username"].set_text(re.sub(r"[^a-z0-9]", "", e.get_text().split(" ")[0].lower())[:20]))
        self.box.append(g)
        self.auto = Gtk.CheckButton(label="Sign in to this computer without a password at startup")
        self.box.append(self.auto)
        self.err = label(err or "", "err", wrap=True)
        self.box.append(self.err)
        self.box.append(hbox(button("Erase disk and install", self.go, "go"), halign=Gtk.Align.END))
        bg(self.find, self.fill)

    def find(self):
        _, out = run_cmd("lsblk", "-J", "-b", "-o", "PATH,SIZE,MODEL,TYPE,RO,TRAN,MOUNTPOINTS")
        res = []
        for d in json.loads(out)["blockdevices"]:
            kids = [d] + d.get("children", [])
            used = any("/run/live" in (m or "") for k in kids for m in k.get("mountpoints") or [])
            if d["type"] == "disk" and not d["ro"] and int(d["size"]) > 8e9 and not used and not d["path"].startswith(("/dev/zram", "/dev/fd", "/dev/ram")):
                res.append(d)
        return res

    def fill(self, disks):
        clear(self.disks)
        if not isinstance(disks, list) or not disks:
            self.disks.append(label("No disk of at least 8 GB was found.", "err"))
            return
        group = []
        for d in disks:
            b = Gtk.Button(css_classes=["option"], child=hbox(Gtk.Image(icon_name="drive-harddisk-symbolic"), vbox(
                label((d.get("model") or "Disk").strip(), "strong"), label("%s, %.0f GB" % (d["path"], int(d["size"]) / 1e9), "soft", "small"), spacing=2), spacing=16))

            def pick(_b, d=d, b=b):
                self.disk = d["path"]
                for o in group:
                    o.remove_css_class("on")
                b.add_css_class("on")
            b.connect("clicked", pick)
            group.append(b)
            self.disks.append(b)
        if len(disks) == 1:
            group[0].emit("clicked")

    def go(self):
        v = {k: e.get_text().strip() if k not in ("password", "confirm") else e.get_text() for k, e in self.f.items()}
        if not self.disk:
            return self.err.set_text("Pick a disk first")
        if v["password"] != v.pop("confirm"):
            return self.err.set_text("The passwords do not match")
        self.err.set_text("")
        self.started = False

        def each(m):
            if "progress" in m:
                if not self.started:
                    self.started = self.busy = True
                    self.progress()
                self.bar.set_fraction(m["progress"] / 100)
                self.msg.set_text(m["message"])

        def done(r):
            self.busy = False
            if r.get("ok"):
                clear(self.box)
                self.box.append(label("ModusOS is installed", "h1"))
                self.box.append(label("Remove the installation media and restart.", "lead"))
                self.box.append(hbox(button("Restart now", lambda: run_cmd("systemctl", "reboot"), "go"), margin_top=14))
            elif self.started:
                self.form(r.get("error"))
            else:
                self.err.set_text(r.get("error", "Installation failed"))
        broker(done, each, op="install", disk=self.disk, autologin=self.auto.get_active(), keyboard=load_config()["keyboard"], **v)

    def progress(self):
        clear(self.box)
        light = Light(150)
        light.set_state("thinking")
        self.bar = Gtk.ProgressBar(margin_top=12)
        self.msg = label("", "soft")
        for x in (light, label("Installing", "h1"), label("This takes a few minutes. Keep the computer on.", "lead"), self.bar, self.msg):
            self.box.append(x)

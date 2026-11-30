"""Top strip (clock, status) and the bottom dock with the light at its center."""
import glob
import time

from gi.repository import Gio, GLib, Gtk, Gtk4LayerShell as LS

import net
from core import bg, button, hbox, label, load_config, clear, run_cmd, vbox
from light import Light


def layer(shell, name, lay, edges, zone=0, kb=LS.KeyboardMode.NONE):
    w = Gtk.ApplicationWindow(application=shell, css_classes=["layer"])
    LS.init_for_window(w)
    LS.set_namespace(w, name)
    LS.set_layer(w, lay)
    for e in edges:
        LS.set_anchor(w, e, True)
    LS.set_exclusive_zone(w, zone)
    LS.set_keyboard_mode(w, kb)
    return w


def battery():
    for p in glob.glob("/sys/class/power_supply/*/"):
        try:
            if open(p + "type").read().strip() == "Battery" and open(p + "scope").read().strip() == "Device":
                continue
        except OSError:
            pass
        try:
            if open(p + "type").read().strip() != "Battery":
                continue
            cap = int(open(p + "capacity").read())
            ch = open(p + "status").read().strip() in ("Charging", "Full", "Not charging")
            return cap, ch
        except (OSError, ValueError):
            continue
    return None


class Strip:
    def __init__(self, shell):
        self.shell = shell
        self.win = layer(shell, "modus-strip", LS.Layer.TOP, (LS.Edge.TOP, LS.Edge.LEFT, LS.Edge.RIGHT), 34, LS.KeyboardMode.ON_DEMAND)
        self.clock = label()
        self.task = label("", ellipsize=3, width=70, xalign=.5)
        self.level = label("")
        self.net = Gtk.Image(icon_name="network-offline-symbolic")
        self.bat = label()
        nb = Gtk.Button(child=self.net, tooltip_text="Network")
        nb.connect("clicked", lambda *_: shell.panel("settings"))
        st = button("Settings", shell.settings, icon="emblem-system-symbolic")
        pw = Gtk.MenuButton(icon_name="system-shutdown-symbolic", tooltip_text="Power", css_classes=["power"], popover=self.power_menu())
        pw.update_property([Gtk.AccessibleProperty.LABEL], ["Power"])
        ck = Gtk.Button(child=self.clock, tooltip_text="Activity")
        ck.connect("clicked", lambda *_: shell.panel("activity"))
        cb = Gtk.CenterBox(css_classes=["strip"])
        cb.set_start_widget(hbox(ck, spacing=4))
        cb.set_center_widget(self.task)
        cb.set_end_widget(hbox(self.bat, nb, st, pw, spacing=2))
        self.win.set_child(cb)
        self.tick()
        self.poll()
        GLib.timeout_add_seconds(5, self.tick)
        GLib.timeout_add_seconds(15, self.poll)

    def power_menu(self):
        pop = Gtk.Popover(has_arrow=False, halign=Gtk.Align.END, css_classes=["menu"])
        box = vbox(spacing=2, width_request=190)
        for icon, text, fn, cls in (("system-lock-screen-symbolic", "Lock", self.shell.lock, ()),
                                    ("system-reboot-symbolic", "Restart", lambda: run_cmd("systemctl", "reboot"), ()),
                                    ("system-shutdown-symbolic", "Shut down", self.shell.poweroff, ("danger",))):
            b = Gtk.Button(child=hbox(Gtk.Image(icon_name=icon), label(text), spacing=12), css_classes=["quiet", *cls])
            b.connect("clicked", lambda _b, fn=fn: (pop.popdown(), fn()))
            box.append(b)
        pop.set_child(box)
        pop.connect("show", lambda *_: self.shell.toasts.clear())
        return pop

    def tick(self):
        c = load_config()
        self.clock.set_text(time.strftime(c["date"] + "   " + c["clock"]))
        b = battery()
        self.bat.set_text("%d%%%s  " % (b[0], "+" if b[1] else "") if b else "")
        return True

    def poll(self):
        bg(net.state, lambda s: isinstance(s, dict) and "kind" in s and (
            self.net.set_from_icon_name(net.icon(s)),
            self.net.get_parent().set_tooltip_text(s["name"] or "Not connected"),
            self.shell.set_online(bool(s["kind"]))))
        return True

    def set_task(self, text):
        self.task.set_text(text or "")


class Dock:
    def __init__(self, shell):
        self.shell = shell
        self.win = layer(shell, "modus-dock", LS.Layer.TOP, (LS.Edge.BOTTOM,), 74)
        self.light = Light(86)
        self.lb = Gtk.Button(child=self.light, css_classes=["light"], tooltip_text="Ask for anything (Super + Space)",
                             valign=Gtk.Align.END)
        self.lb.update_property([Gtk.AccessibleProperty.LABEL], ["Ask for anything"])
        self.lb.connect("clicked", lambda *_: shell.toggle_prompt())
        self.left, self.right = hbox(valign=Gtk.Align.CENTER, halign=Gtk.Align.END), hbox(valign=Gtk.Align.CENTER)
        box = Gtk.CenterBox(css_classes=["dock"])
        lw, rw = hbox(self.left), hbox(self.right)
        self.left.set_hexpand(True)
        box.set_start_widget(lw)
        box.set_center_widget(self.lb)
        box.set_end_widget(rw)
        sg = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        sg.add_widget(lw)
        sg.add_widget(rw)
        self.win.set_child(box)
        self.refresh()

    def refresh(self):
        bg(self.shell.wf.views, self.fill)

    def icon(self, info, fallback):
        img = Gtk.Image(pixel_size=28)
        g = info.get_icon() if info else None
        img.set_from_gicon(g) if g else img.set_from_icon_name(fallback)
        return img

    def fill(self, views):
        views = views if isinstance(views, list) else []
        clear(self.left)
        clear(self.right)
        running = {}
        for v in views:
            running.setdefault(str(v["app-id"]), []).append(v)
        for did in load_config()["pinned"]:
            try:
                info = Gio.DesktopAppInfo.new(did)
            except TypeError:
                info = None
            if not info:
                continue
            b = Gtk.Button(child=self.icon(info, "application-x-executable-symbolic"), css_classes=["app"], tooltip_text=info.get_display_name())
            b.connect("clicked", lambda _b, i=info, d=did: self.launch(i, running.get(d.removesuffix(".desktop"), [])))
            self.left.append(b)
        for aid, vs in running.items():
            for v in vs:
                try:
                    info = Gio.DesktopAppInfo.new(aid + ".desktop")
                except TypeError:
                    info = None
                chat = self.shell.prompt.get(aid.removeprefix("os.modus.chat.")) if aid.startswith("os.modus.chat.") else None
                if chat:
                    pic = Gtk.Overlay(child=Gtk.Image(icon_name="modus-chat", pixel_size=28))
                    if chat.busy():
                        pic.add_overlay(Gtk.Spinner(spinning=True, halign=Gtk.Align.END, valign=Gtk.Align.START))
                b = Gtk.Button(child=pic if chat else self.icon(info, "utilities-terminal-symbolic" if "modus" in aid else "application-x-executable-symbolic"),
                               css_classes=["app"], tooltip_text=v.get("title") or aid)
                if v.get("activated"):
                    b.add_css_class("focused")
                if v.get("minimized"):
                    b.add_css_class("min")
                b.connect("clicked", lambda _b, v=v: self.activate(v))
                self.right.append(b)

    def launch(self, info, vs):
        if vs:
            return self.activate(vs[0])
        self.shell.launch(info)

    def activate(self, v):
        wf = self.shell.wf

        def go():
            if v.get("minimized"):
                wf.call("wm-actions/set-minimized", {"view_id": v["id"], "state": False})
                wf.call("window-rules/focus-view", {"id": v["id"]})
            elif v.get("activated"):
                wf.call("wm-actions/set-minimized", {"view_id": v["id"], "state": True})
            else:
                wf.call("window-rules/focus-view", {"id": v["id"]})
        bg(go, lambda r: self.refresh())

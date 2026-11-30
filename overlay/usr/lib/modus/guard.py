#!/usr/bin/python3 -I
"""Approval dialog. Runs as _modusguard, spawned by modusd; reads the request on stdin, answers on stdout."""
import ctypes
import json
import sys
import time

ctypes.CDLL("libgtk4-layer-shell.so.0")
import gi  # noqa: E402
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell as LS, Pango  # noqa: E402

CSS = b"""
window { background: transparent; color: #e9edf6; font-family: "Instrument Sans", sans-serif; font-size: 15px; }
.scrim { background: rgba(10,16,32,.62); }
.card { background: #1d2842; border-radius: 22px; padding: 30px 32px 26px; border: 1px solid rgba(255,255,255,.08);
        box-shadow: 0 30px 80px rgba(4,8,20,.6); }
.card.critical { border-color: rgba(240,138,122,.55); }
.title { font-size: 24px; font-weight: 600; letter-spacing: -.4px; }
.sub { color: #a9b5cf; }
.said { color: #e9edf6; border-left: 3px solid #ffd39a; padding-left: 12px; }
.critical .said { border-color: #f08a7a; }
.cmd { background: #121a2e; border-radius: 12px; padding: 14px 16px; font-family: "JetBrains Mono", monospace; font-size: 13px; }
button { background: #2b3858; color: #e9edf6; border: none; border-radius: 12px; padding: 11px 20px; font-weight: 600; min-height: 22px; box-shadow: none; text-shadow: none; }
button:hover { background: #364669; } button:focus-visible { outline: 2px solid #ffd39a; outline-offset: 2px; }
button.go { background: #ffd39a; color: #1b2133; } button.go:hover { background: #ffdfb5; }
.critical button.go { background: #f08a7a; }
button.quiet { background: transparent; color: #a9b5cf; padding: 8px 12px; font-weight: 500; } button.quiet:hover { color: #e9edf6; }
entry { background: #121a2e; color: #e9edf6; border: 1px solid #364669; border-radius: 12px; padding: 10px 14px; min-height: 24px; box-shadow: none; }
entry:focus-within { border-color: #ffd39a; outline: none; }
.err { color: #f5a89b; }
progressbar trough, progressbar progress { min-height: 4px; border-radius: 2px; border: none; box-shadow: none; }
progressbar trough { background: #121a2e; } progressbar progress { background: #f08a7a; }
"""
TITLES = {"root": "Allow this change to your system?", "tool": "Allow this action?", "level": "Give the agent more freedom?",
          "restore": "Go back to this point in time?", "install": "Erase this disk and install ModusOS?",
          "kernel": "Change the kernel of this computer?"}
SUBS = {"kernel": "A snapshot is taken first and the current kernel stays installed, so you can switch back. Takes effect after a restart.",
        "restore": "System files return to how they were. Your personal files stay as they are. The computer restarts to finish.",
        "install": "Everything on the disk below is permanently deleted.",
        "level": "On Autopilot the agent installs software and manages services without asking. It still asks before anything riskier.",
        "tool": "The agent wants to do this with your account."}
GO = {"root": "Allow once", "tool": "Allow once", "level": "Change it", "restore": "Go back", "install": "Erase and install", "kernel": "Change kernel"}


class Guard(Gtk.Application):
    def __init__(self, info):
        super().__init__(application_id=None)
        self.info, self.born, self.answer = info, time.monotonic(), None

    def do_activate(self):
        i = self.info
        p = Gtk.CssProvider()
        p.load_from_data(CSS.decode(), -1)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), p, 900)
        w = self.win = Gtk.ApplicationWindow(application=self)
        LS.init_for_window(w)
        LS.set_namespace(w, "modus-guard")
        LS.set_layer(w, LS.Layer.OVERLAY)
        for e in (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT):
            LS.set_anchor(w, e, True)
        LS.set_exclusive_zone(w, -1)
        LS.set_keyboard_mode(w, LS.KeyboardMode.EXCLUSIVE)
        box = Gtk.Box(css_classes=["scrim"])
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                       hexpand=True, width_request=560, css_classes=["card"])
        crit = i.get("risk") == "critical"
        if crit:
            card.add_css_class("critical")
        self.lab(card, TITLES.get(i["kind"], "Allow this?"), "title")
        sub = SUBS.get(i["kind"])
        if i["kind"] == "root":
            sub = "Runs as administrator, with the kernel locked."
            if i.get("snapshot"):
                sub += " A snapshot is taken first, so you can undo it."
        if i["kind"] == "level" and i.get("command") == "balanced":
            sub = "On Balanced the agent works freely in your files and asks before changing the system."
        if sub:
            self.lab(card, sub, "sub")
        why = i.get("why")
        if why:
            self.lab(card, ("The agent says: " if i["kind"] == "root" else "") + why, "said")
        if i["kind"] != "level":
            c = Gtk.Label(label=i.get("command", "")[:6000], xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                          max_width_chars=64, valign=Gtk.Align.START)
            sc = Gtk.ScrolledWindow(css_classes=["cmd"], hscrollbar_policy=Gtk.PolicyType.NEVER, max_content_height=220,
                                    propagate_natural_height=True, child=c)
            card.append(sc)
        if i.get("error"):
            self.lab(card, i["error"], "err")
        self.entry = None
        if i.get("password"):
            self.entry = Gtk.PasswordEntry(placeholder_text="Your password", show_peek_icon=True)
            self.entry.connect("activate", lambda *_: self.done("once"))
            card.append(self.entry)
        row = Gtk.Box(spacing=10, margin_top=6, halign=Gtk.Align.END)
        if i.get("grantable"):
            b = Gtk.Button(label="Allow routine changes for 10 min", css_classes=["quiet"])
            b.connect("clicked", lambda *_: self.done("grant"))
            row.append(b)
        deny = Gtk.Button(label="Deny" if i["kind"] in ("root", "tool") else "Cancel")
        deny.connect("clicked", lambda *_: self.done("deny"))
        row.append(deny)
        go = Gtk.Button(css_classes=["go"])
        if i.get("hold"):
            go.set_label("Hold to " + GO[i["kind"]].lower())
            self.bar = Gtk.ProgressBar()
            self.held, self.timer = 0, None
            g = Gtk.GestureClick(propagation_phase=Gtk.PropagationPhase.CAPTURE)
            g.connect("pressed", lambda *_: self.hold(True))
            g.connect("released", lambda *_: self.hold(False))
            g.connect("cancel", lambda *_: self.hold(False))
            go.add_controller(g)
            card.append(self.bar)
        else:
            go.set_label(GO[i["kind"]])
            go.connect("clicked", lambda *_: self.done("once"))
        row.append(go)
        card.append(row)
        box.append(card)
        w.set_child(box)
        k = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        k.connect("key-pressed", lambda c, v, *_: (self.done("deny"), True)[1] if v == Gdk.KEY_Escape else False)
        w.add_controller(k)
        w.present()
        (self.entry or deny).grab_focus()

    def lab(self, box, text, cls):
        box.append(Gtk.Label(label=text, xalign=0, wrap=True, max_width_chars=58, css_classes=[cls]))

    def hold(self, on):
        if on and not self.timer:
            t0 = time.monotonic()

            def tick():
                f = (time.monotonic() - t0) / 1.6
                self.bar.set_fraction(min(1, f))
                if f >= 1:
                    self.timer = None
                    self.done("once")
                    return False
                return True
            self.timer = GLib.timeout_add(16, tick)
        elif not on and self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
            self.bar.set_fraction(0)

    def done(self, choice):
        # ignore anything in the first moments, so a keystroke meant for another window cannot approve
        if choice != "deny" and time.monotonic() - self.born < 0.7:
            return
        self.answer = {"choice": choice}
        if self.entry:
            self.answer["password"] = self.entry.get_text()
        self.quit()


app = Guard(json.load(sys.stdin))
app.run([])
print(json.dumps(app.answer or {"choice": "deny"}))

"""Welcome, network, engine, sign-in and a three-step tutorial. Also the gate: no account, no desktop."""
import json
import os
import time

from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell as LS

import net
from core import ENGINES, HOME, agent, bg, button, clear, hbox, key_controller, label, open_uri, vbox
from dock import layer
from light import Light
from panel import WifiList, layout_picker

DONE = HOME + "/.config/modus/onboarded.json"
NO_BROWSER = "Open the sign-in page again"


def onboarded():
    return os.path.exists(DONE)


class Welcome:
    def __init__(self, shell):
        self.shell, self.step, self.engine, self.login_url = shell, None, None, None
        w = self.win = layer(shell, "modus-welcome", LS.Layer.TOP, (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT), -1,
                             LS.KeyboardMode.ON_DEMAND)
        w.add_css_class("welcome")
        over = Gtk.Overlay()
        self.light = Light(230)
        self.page = vbox(spacing=16, halign=Gtk.Align.CENTER, valign=Gtk.Align.START)
        self.col = vbox(self.light, self.page, spacing=6, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        over.set_child(Gtk.ScrolledWindow(child=self.col, hscrollbar_policy=Gtk.PolicyType.NEVER, hexpand=True, vexpand=True))
        self.veil = Gtk.Box(css_classes=["veil"], can_target=False)
        over.add_overlay(self.veil)
        self.corner = hbox(spacing=10, halign=Gtk.Align.END, valign=Gtk.Align.END, margin_end=28, margin_bottom=24)
        over.add_overlay(self.corner)
        w.set_child(over)
        key_controller(w, self.key)
        self.tut = None

    # -------------------------------------------------------------- frame
    def start(self, first):
        self.win.present()
        GLib.timeout_add(250, lambda: (self.veil.add_css_class("gone"), False)[1])
        if first:
            GLib.timeout_add(500, lambda: (self.go("hello"), False)[1])
        else:
            GLib.timeout_add(300, lambda: (self.route(), False)[1])

    def close(self):
        self.step = None
        self.veil.remove_css_class("gone")

        def end():
            self.win.set_visible(False)
            self.shell.enter_desktop()
            return False
        GLib.timeout_add(900, end)

    def set_back(self, back):
        """Step behind normal windows while the sign-in browser is open."""
        LS.set_layer(self.win, LS.Layer.BOTTOM if back else LS.Layer.TOP)

    def go(self, step, *a):
        if step == self.step and step not in ("signin", "engine"):
            return
        self.step = step
        self.light.set_state("idle")
        clear(self.page)
        clear(self.corner)
        self.set_back(step == "browser")
        self.light.set_size_request(230, 230) if step in ("hello", "tut") else self.light.set_size_request(130, 130)
        getattr(self, "p_" + step)(*a)
        kids, c = [], self.page.get_first_child()
        while c:
            kids.append(c)
            c = c.get_next_sibling()
        for i, k in enumerate(kids):
            k.add_css_class("rise")
            GLib.timeout_add(60 + i * 90, lambda k=k: (k.add_css_class("in"), False)[1])

    def add(self, *ws):
        for x in ws:
            self.page.append(x)

    def title(self, t, sub=None, cls="h1"):
        self.add(label(t, cls, xalign=.5, wrap=True, justify=Gtk.Justification.CENTER))
        if sub:
            self.add(label(sub, "lead", xalign=.5, wrap=True, width=52, justify=Gtk.Justification.CENTER))

    def route(self):
        """Pick the next thing that is actually missing."""
        def got(online):
            if online is not True:
                return self.go("network")
            agent(self.routed, op="status", fresh=True)
        bg(net.online, got)

    def routed(self, st):
        if st.get("error") or not st.get("engine"):
            return self.go("engine")
        self.engine = st["engine"]
        if not st.get("installed"):
            return self.go("engine")
        if not st.get("logged_in"):
            return self.go("signin")
        self.signed_in()

    # -------------------------------------------------------------- pages
    def p_hello(self):
        self.title("Hello.", "This is ModusOS, a computer you change by asking.", "display")
        row = hbox(button("Get started", self.route, "go"), spacing=12, halign=Gtk.Align.CENTER, margin_top=18)
        if self.shell.live:
            row.append(button("Install on this computer", self.shell.install))
        self.add(row)
        self.corner.append(label("Keyboard", "soft", "small"))
        self.corner.append(layout_picker())

    def p_network(self):
        self.title("Connect to the internet", "The agent works online. Plug in a cable or choose a Wi-Fi network.")
        box = vbox(width_request=460, spacing=6, margin_top=8)
        self.add(box)

        def wifi(ok):
            if self.step != "network":
                return
            box.append(WifiList(self.route) if ok is True else label("No Wi-Fi adapter found. Connect a network cable to continue.", "soft", xalign=.5, wrap=True, width=44))
        bg(net.has_wifi, wifi)
        self.corner.append(button("Shut down", self.shell.poweroff, "quiet"))

        def poll():
            if self.step != "network":
                return False
            bg(net.online, lambda o: o is True and self.step == "network" and self.route())
            return True
        GLib.timeout_add_seconds(3, poll)

    def p_engine(self, err=None):
        self.title("Choose your agent", "It runs this computer with you. You can switch later in Settings.")
        row = vbox(spacing=10, width_request=480, margin_top=8)
        for e, d in (("claude", "By Anthropic. Use a Claude plan or an API key."), ("codex", "By OpenAI. Use a ChatGPT plan or an API key.")):
            b = Gtk.Button(css_classes=["option"], child=vbox(label(ENGINES[e], "h2"), label(d, "soft"), spacing=3))
            b.connect("clicked", lambda _b, e=e: self.pick(e))
            row.append(b)
        self.add(row)
        if err:
            self.add(label(err, "err", xalign=.5, wrap=True, width=52))
        self.corner.append(button("Shut down", self.shell.poweroff, "quiet"))

    def pick(self, e):
        self.engine = e
        self.go("download")
        agent(op="install", engine=e)

    def p_download(self):
        self.light.set_state("thinking")
        self.title("Getting " + ENGINES[self.engine], "The latest version, straight from its maker.")
        self.bar = Gtk.ProgressBar(width_request=380, margin_top=14, halign=Gtk.Align.CENTER)
        self.msg = label("", "soft", xalign=.5)
        self.add(self.bar, self.msg)

    def p_signin(self, err=None):
        e = self.engine
        self.title("Sign in to " + ENGINES[e])
        box = vbox(spacing=10, width_request=480, margin_top=8)
        opts = ([("plan", "Claude plan", "Pro, Max, Team or Enterprise"), ("console", "Anthropic Console", "Pay per use, signed in with your browser")]
                if e == "claude" else [("plan", "ChatGPT plan", "Plus, Pro, Business, Edu or Enterprise")]) + [("key", "API key", "Paste a key you already have")]
        for m, t, d in opts:
            b = Gtk.Button(css_classes=["option"], child=vbox(label(t, "strong"), label(d, "soft", "small"), spacing=2))
            b.connect("clicked", lambda _b, m=m: self.login(m))
            box.append(b)
        self.add(box)
        self.keyrow = hbox(spacing=8, width_request=480)
        self.keyrow.set_visible(False)
        self.keyent = Gtk.PasswordEntry(placeholder_text="Paste your API key", show_peek_icon=True, hexpand=True)
        self.keyent.connect("activate", lambda *_: self.send_key())
        self.keyrow.append(self.keyent)
        self.keyrow.append(button("Sign in", self.send_key, "go"))
        self.msg = label(err or "", *(["err"] if err else []), xalign=.5, wrap=True, width=56)
        self.add(self.keyrow, self.msg)
        self.corner.append(button("Use a different agent", lambda: self.go("engine"), "quiet"))
        self.corner.append(button("Shut down", self.shell.poweroff, "quiet"))

    def login(self, m):
        if m == "key":
            self.keyrow.set_visible(True)
            self.keyent.grab_focus()
            return
        self.login_url = None
        self.go("browser")
        agent(lambda r: r.get("error") and self.go("signin", r["error"]), op="login", engine=self.engine, method=m)

    def send_key(self):
        self.msg.remove_css_class("err")
        self.msg.set_text("Checking the key")
        self.light.set_state("thinking")

        def done(r):
            self.light.set_state("idle")
            if r.get("error"):
                self.msg.add_css_class("err")
                self.msg.set_text(r["error"])
            else:
                self.keyent.set_text("")
                self.signed_in()
        agent(done, op="login", engine=self.engine, method="key", key=self.keyent.get_text())

    def p_browser(self):
        self.light.set_state("thinking")
        self.title("Finish signing in", "Use the browser window that just opened. This page continues by itself.")
        self.code = label("", "display", xalign=.5)
        self.code.set_selectable(True)
        self.code.set_visible(False)
        self.again = button(NO_BROWSER, lambda: self.login_url and open_uri(self.login_url))
        self.again.set_halign(Gtk.Align.CENTER)
        ent = Gtk.Entry(placeholder_text="Paste the code, if the page shows one", hexpand=True)
        send = lambda: agent(lambda r: r.get("error") and self.go("signin", r["error"]), op="login-code", code=ent.get_text())
        ent.connect("activate", lambda *_: send())
        self.add(self.code, hbox(ent, button("Continue", send), spacing=8, width_request=440, margin_top=8, halign=Gtk.Align.CENTER), self.again)
        self.corner.append(button("Back", self.cancel_login, "quiet"))

    def cancel_login(self):
        agent(op="login-cancel")
        self.shell.close_browser()
        self.go("signin")

    def signed_in(self):
        if self.step in ("tut", None):
            return
        if onboarded():
            return self.close()
        self.go("tut", 0)

    # -------------------------------------------------------------- tutorial
    def p_tut(self, n=0):
        self.tut = n
        if n == 0:
            self.title("You're in.", "Ask for anything, from anywhere. Try it now.")
            self.add(hbox(label("Super", "key"), label("Space", "key"), spacing=10, halign=Gtk.Align.CENTER, margin_top=14))
            self.add(label("Super is the key with the Windows or Command logo.", "soft", xalign=.5))
        elif n == 1:
            self.light.set_state("thinking")
            self.title("The light is your agent", "It glows while it works. Ask it to install apps, fix things, or redesign this desktop while you watch.")
            self.add(hbox(*[label(x, "key") for x in ("Install Firefox", "Make it feel like autumn")], spacing=10, halign=Gtk.Align.CENTER, margin_top=14))
        else:
            self.title("You stay in control", "It asks before changing the system, and Activity can undo what it did. The panel has a full terminal.")
            self.add(hbox(label("Super", "key"), label("Enter", "key"), spacing=10, halign=Gtk.Align.CENTER, margin_top=14))
        row = hbox(spacing=12, halign=Gtk.Align.CENTER, margin_top=14)
        if n < 2:
            row.append(button("Skip", self.finish, "quiet"))
        row.append(button("Next" if n < 2 else "Start using Modus", lambda: self.next(), "go"))
        self.add(row)

    def next(self):
        if self.tut >= 2:
            return self.finish()
        self.step = None
        self.go("tut", self.tut + 1)

    def finish(self):
        os.makedirs(os.path.dirname(DONE), exist_ok=True)
        with open(DONE, "w") as f:
            json.dump({"time": time.time()}, f)
        self.close()

    def on_prompt_key(self):
        """Super+Space during the tutorial counts as completing the first step."""
        if self.step == "tut" and self.tut == 0:
            self.next()

    def on_panel_key(self):
        if self.step == "tut" and self.tut == 2:
            self.finish()

    def key(self, v, st):
        if v == Gdk.KEY_Right and self.step == "tut":
            self.next()
            return True
        return False

    # -------------------------------------------------------------- events from the agent service
    def on_event(self, m):
        t = m.get("type")
        if t == "install" and self.step == "download":
            if m.get("error"):
                self.go("engine", m["error"])
            elif m.get("done"):
                agent(self.routed, op="status", fresh=True)
            else:
                self.bar.set_fraction(m.get("progress", 0) / 100)
                self.msg.set_text(m.get("message", ""))
        elif t == "login" and self.step == "browser":
            if m.get("error"):
                self.go("signin", m["error"])
            elif m.get("url"):
                self.login_url = m["url"]
                if m.get("code"):
                    self.code.set_text(m["code"])
                    self.code.set_visible(True)
        elif t == "status" and m.get("logged_in") and self.step in ("browser", "signin"):
            self.shell.close_browser()
            self.signed_in()

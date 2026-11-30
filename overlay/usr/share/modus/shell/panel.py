"""Central panel: interactive terminal, activity and undo, apps, settings."""
import os
import subprocess

from gi.repository import Gdk, Gio, GLib, Gtk, Pango, Vte

import net
from sysinfo import SystemView
from core import (ENGINES, HOME, UI, agent, ago, bg, broker, button, clear, hbox, key_controller, label, load_config, run_cmd,
                  save_config, scrolled, set_markdown, vbox)

TABS = (("terminal", "Terminal"), ("activity", "Activity"), ("apps", "Apps"), ("settings", "Settings"))
ACCENTS = ("#ffd39a", "#a8d8ff", "#b8e6b0", "#f5b5c8", "#d8c2ff")
LEVELS = (("careful", "Careful", "Asks before every change, even in your own files."),
          ("balanced", "Balanced", "Works freely in your files. Asks before changing the system."),
          ("autopilot", "Autopilot", "Installs software and manages services without asking. Still asks for anything riskier."))
LAYOUTS = (("us", "English (US)"), ("gb", "English (UK)"), ("es", "Spanish"), ("latam", "Spanish (Latin America)"), ("pt", "Portuguese"),
           ("br", "Portuguese (Brazil)"), ("fr", "French"), ("de", "German"), ("it", "Italian"), ("ch", "Swiss"), ("dk", "Danish"),
           ("no", "Norwegian"), ("se", "Swedish"), ("fi", "Finnish"), ("pl", "Polish"), ("tr", "Turkish"), ("ru", "Russian"),
           ("ua", "Ukrainian"), ("jp", "Japanese"), ("us(dvorak)", "Dvorak"), ("us(colemak)", "Colemak"))


def set_keyboard(layout):
    import re
    save_config(keyboard=layout)
    m = re.match(r"(\w+)(?:\((\w+)\))?", layout)
    p = UI + "/wayfire.ini"
    s = open(p).read()
    s = re.sub(r"(?m)^xkb_layout\s*=.*$", "xkb_layout = " + m.group(1), s)
    s = re.sub(r"(?m)^xkb_variant\s*=.*$", "xkb_variant = " + (m.group(2) or ""), s)
    with open(p, "w") as f:
        f.write(s)


def layout_picker(on=None):
    d = Gtk.DropDown.new_from_strings([n for _, n in LAYOUTS])
    cur = load_config()["keyboard"]
    d.set_selected(next((i for i, (k, _) in enumerate(LAYOUTS) if k == cur), 0))
    d.connect("notify::selected", lambda *_: set_keyboard(LAYOUTS[d.get_selected()][0]))
    d.update_property([Gtk.AccessibleProperty.LABEL], ["Keyboard layout"])
    return d


class Terminal(Gtk.Box):
    def __init__(self, shell, n=1):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.shell, self.alive, self.engine, self.n = shell, False, None, n
        self.vte = Vte.Terminal(hexpand=True, vexpand=True, css_classes=["term"])
        self.vte.set_font(Pango.FontDescription("JetBrains Mono 11"))
        self.vte.set_scrollback_lines(10000)
        self.vte.set_cursor_blink_mode(Vte.CursorBlinkMode.OFF)
        self.vte.set_allow_hyperlink(True)
        self.vte.set_mouse_autohide(True)
        self.vte.connect("child-exited", self.exited)
        key_controller(self.vte, self.key)
        try:
            rx = Vte.Regex.new_for_match(r"https?://[^\s<>\"'\x1b]+", -1, 0x00000400)
            self.vte.match_add_regex(rx, 0)
        except GLib.Error:
            pass
        g = Gtk.GestureClick(button=1)
        g.connect("released", self.click)
        self.vte.add_controller(g)
        self.append(self.vte)
        self.restart_row = hbox(label("The session ended.", "soft", hexpand=True), button("Start again", self.start, "go"), spacing=12,
                                margin_start=24, margin_end=24, margin_bottom=18, margin_top=6)
        self.restart_row.set_visible(False)
        self.append(self.restart_row)
        self.colors()

    def colors(self):
        light = load_config()["scheme"] == "dawn"

        def c(h):
            r = Gdk.RGBA()
            r.parse(h)
            return r
        pal = ["#2a3555", "#f08a7a", "#a8d8b0", "#ffd39a", "#8fb8f0", "#d0b0f0", "#90d8d8", "#d8deea",
               "#56648c", "#ffa898", "#c0ecc6", "#ffe2b8", "#b0d0ff", "#e4ccff", "#b0ecec", "#ffffff"]
        if light:
            pal = ["#1b2438", "#b8402f", "#2d7a46", "#8f6200", "#2a5fb0", "#7a44a8", "#1f7a80", "#6b7690",
                   "#4a5570", "#c4503f", "#358a50", "#a87400", "#3a70c4", "#8a54b8", "#2a8a90", "#1b2438"]
        self.vte.set_colors(c("#1b2438" if light else "#e9edf6"), c("#f4f6fa" if light else "#1c2641"), [c(x) for x in pal])

    def key(self, v, st):
        cs = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
        if st & cs == cs and v in (Gdk.KEY_C, Gdk.KEY_c):
            self.vte.copy_clipboard_format(Vte.Format.TEXT)
            return True
        if st & cs == cs and v in (Gdk.KEY_V, Gdk.KEY_v):
            self.vte.paste_clipboard()
            return True
        return False

    def click(self, g, n, x, y):
        if not g.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK:
            return
        u = self.vte.check_hyperlink_at(x, y) or (self.vte.check_match_at(x, y) or (None,))[0]
        if u:
            self.shell.open_link(u)

    def ensure(self):
        e = self.shell.status.get("engine")
        if not self.alive or e != self.engine:
            self.start()
        self.vte.grab_focus()

    def start(self):
        e = self.engine = self.shell.status.get("engine") or "claude"
        self.restart_row.set_visible(False)
        self.vte.reset(True, True)
        env = [k + "=" + v for k, v in os.environ.items() if k not in ("TMUX",)] + ["COLORTERM=truecolor", "BROWSER=modus-browser"]
        argv = ["tmux", "-L", "modus", "-f", "/usr/share/modus/tmux.conf", "new-session", "-A", "-s", e if self.n == 1 else "%s-%d" % (e, self.n), e]
        self.alive = True
        self.vte.spawn_async(Vte.PtyFlags.DEFAULT, HOME, argv, env, GLib.SpawnFlags.SEARCH_PATH, None, None, -1, None, None, None)

    def exited(self, *_):
        self.alive = False
        self.restart_row.set_visible(True)


class Terminals(Gtk.Box):
    """Several interactive sessions side by side, one tab each."""

    def __init__(self, shell):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.shell, self.all = shell, []
        self.stack = Gtk.Stack(hexpand=True, vexpand=True)
        self.tabs = hbox(spacing=4, cls=["termtabs"])
        self.append(self.tabs)
        self.append(self.stack)
        self.add_session()

    def add_session(self):
        n = next(i for i in range(1, 99) if i not in [t.n for t in self.all])
        t = Terminal(self.shell, n)
        self.all.append(t)
        self.stack.add_named(t, str(n))
        self.pick(t)
        return t

    def pick(self, t):
        self.cur = t
        self.stack.set_visible_child(t)
        clear(self.tabs)
        for x in self.all:
            b = hbox(button("Session %d" % x.n, lambda x=x: (self.pick(x), x.ensure()), *(["on"] if x is t else [])))
            if x is t and len(self.all) > 1:
                b.append(button("Close", lambda x=x: self.close(x), "icon", icon="window-close-symbolic", tip="End this session"))
            self.tabs.append(b)
        self.tabs.append(button("New session", lambda: self.add_session().ensure(), "icon", icon="list-add-symbolic", tip="New session"))

    def close(self, t):
        if t.engine:
            run_cmd("tmux", "-L", "modus", "kill-session", "-t", "=" + (t.engine if t.n == 1 else "%s-%d" % (t.engine, t.n)))
        self.all.remove(t)
        self.stack.remove(t)
        self.pick(self.all[0])
        self.all[0].ensure()

    def ensure(self):
        self.cur.ensure()

    def colors(self):
        for t in self.all:
            t.colors()


class Panel:
    def __init__(self, shell):
        self.shell = shell
        w = self.win = Gtk.ApplicationWindow(application=shell, title="Modus", default_width=1080, default_height=640, css_classes=["modus"])
        w.set_hide_on_close(True)
        w.set_icon_name("modus")
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=160, hexpand=True, vexpand=True)
        self.term = Terminals(shell)
        self.act, self.apps, self.sets = vbox(spacing=10, cls=["page"]), vbox(spacing=20, cls=["page"]), vbox(spacing=26, cls=["page"])
        self.stack.add_named(self.term, "terminal")
        self.stack.add_named(scrolled(self.act), "activity")
        self.stack.add_named(scrolled(self.apps), "apps")
        self.stack.add_named(scrolled(self.sets), "settings")
        self.rail = vbox(spacing=4, cls=["rail"])
        self.tabs = {}
        for k, n in TABS:
            b = button(n, lambda k=k: self.go(k))
            b.get_child().set_xalign(0)
            self.tabs[k] = b
            self.rail.append(b)
        self.rail.append(Gtk.Box(vexpand=True))
        self.rail.append(button("Ask for anything", lambda: shell.prompt.show(), "quiet"))
        hb = Gtk.HeaderBar(title_widget=label(""))
        right = vbox(hb, self.stack, hexpand=True)
        w.set_titlebar(Gtk.Box(visible=False))
        w.set_child(hbox(self.rail, right))
        self.cur = "terminal"
        key_controller(w, self.key)

    def key(self, v, st):
        if st & Gdk.ModifierType.ALT_MASK and Gdk.KEY_1 <= v <= Gdk.KEY_4:
            self.go(TABS[v - Gdk.KEY_1][0])
            return True
        return False

    def toggle(self, tab=None):
        if self.win.is_visible() and self.win.is_active() and (not tab or tab == self.cur):
            self.win.set_visible(False)
            return
        self.go(tab or self.cur)
        self.win.present()

    def go(self, tab):
        if tab not in self.tabs:
            tab = "terminal"
        self.cur = tab
        for k, b in self.tabs.items():
            (b.add_css_class if k == tab else b.remove_css_class)("on")
        self.stack.set_visible_child_name(tab)
        getattr(self, "fill_" + tab)()

    def refresh(self):
        if self.win.is_visible() and self.cur != "terminal":
            getattr(self, "fill_" + self.cur)()

    def fill_terminal(self):
        self.term.ensure()

    # ------------------------------------------------------------------ activity
    def fill_activity(self):
        agent(lambda r: broker(lambda s: self.show_activity(r.get("tasks") or [], s.get("snapshots") or []), op="snapshots"), op="history")

    def show_activity(self, tasks, snaps):
        clear(self.act)
        self.act.append(label("Activity", "h1", margin_bottom=8))
        bytask = {s["task"]: s for s in snaps if s.get("task")}
        for r in self.shell.running.values():
            self.act.append(hbox(Gtk.Spinner(spinning=True), label(r["prompt"], hexpand=True, ellipsize=3),
                                 button("Open", lambda r=r: self.shell.prompt.open(r["conv"])),
                                 button("Stop", lambda r=r: agent(op="cancel", id=r["id"]), "danger"), spacing=12, cls=["entry-row"]))
        if not tasks:
            self.act.append(label("Nothing yet. Everything you ask for appears here, with a way to undo it.", "lead", wrap=True))
        for t in reversed(tasks):
            mark = {"done": "", "failed": "Failed", "cancelled": "Stopped"}.get(t["state"], "")
            if t["undone"]:
                mark = "Undone"
            head = hbox(vbox(label(t["prompt"], "strong", wrap=True, width=70),
                             label(ago(t["time"]) + (", " + mark.lower() if mark else ""), "soft", "small"), spacing=2, hexpand=True), spacing=10)
            snap = bytask.get(t["id"])
            if t.get("conv"):
                head.append(button("Continue", lambda c=t["conv"]: self.shell.prompt.open(c), "quiet", valign=Gtk.Align.CENTER))
            if t.get("ui_changed") and not t["undone"]:
                head.append(button("Undo", lambda i=t["id"]: agent(self.after_undo, op="undo", id=i), valign=Gtk.Align.CENTER))
            elif snap:
                head.append(button("Go back to before this", lambda i=snap["id"]: self.restore(i), valign=Gtk.Align.CENTER))
            body = vbox(spacing=4, margin_top=10)
            for s in t.get("steps") or []:
                body.append(label(s.get("title", ""), "step", s.get("status", ""), ellipsize=3, tooltip_text=s.get("detail") or None))
            if t.get("error"):
                body.append(label(t["error"], "err", wrap=True))
            if t.get("text"):
                a = label("", wrap=True, width=84, margin_top=6)
                a.set_selectable(True)
                set_markdown(a, t["text"])
                body.append(a)
            rev = Gtk.Revealer(child=body, transition_duration=200)
            row = vbox(head, rev, cls=["entry-row"])
            g = Gtk.GestureClick()
            g.connect("released", lambda *_a, rv=rev: rv.set_reveal_child(not rv.get_reveal_child()))
            head.add_controller(g)
            self.act.append(row)
        if snaps:
            self.act.append(label("System snapshots", "h2", margin_top=22))
            self.act.append(label("Going back restores the system as it was. Your files in Home stay as they are.", "soft", wrap=True))
            for s in reversed(snaps):
                self.act.append(hbox(vbox(label(s["label"], ellipsize=3), label(ago(s["time"]), "soft", "small"), hexpand=True),
                                     button("Go back", lambda i=s["id"]: self.restore(i), valign=Gtk.Align.CENTER), spacing=10, cls=["entry-row"]))

    def after_undo(self, r):
        self.shell.toasts.show(r.get("error") or "Undone", r.get("undone", ""))
        self.fill_activity()

    def restore(self, i):
        def done(r):
            if r.get("ok"):
                self.shell.toasts.show("Ready to go back", "Restart to finish.", ("Restart now", lambda: run_cmd("systemctl", "reboot")), 60)
            else:
                self.shell.toasts.show("Nothing changed", r.get("error", ""))
        broker(done, op="restore", id=i)

    # ------------------------------------------------------------------ apps
    def fill_apps(self):
        clear(self.apps)
        self.apps.append(label("Apps", "h1"))
        infos = sorted((a for a in Gio.AppInfo.get_all() if a.should_show()), key=lambda a: a.get_display_name().lower())
        fl = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=6, min_children_per_line=3, column_spacing=6, row_spacing=6,
                         homogeneous=True)
        for a in infos:
            img = Gtk.Image(pixel_size=48)
            img.set_from_gicon(a.get_icon()) if a.get_icon() else img.set_from_icon_name("application-x-executable-symbolic")
            b = Gtk.Button(child=vbox(img, label(a.get_display_name(), xalign=.5, ellipsize=3, width=14), spacing=8), css_classes=["tile"],
                           tooltip_text=a.get_description() or a.get_display_name())
            b.connect("clicked", lambda _b, a=a: self.shell.launch(a))
            m = Gtk.GestureClick(button=3)
            m.connect("pressed", lambda *_x, a=a, b=b: self.app_menu(a, b))
            b.add_controller(m)
            fl.append(b)
        self.apps.append(fl)
        self.apps.append(label("Modus starts almost empty on purpose. Name what you need and the agent installs it.", "lead", wrap=True))
        row = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=8, row_spacing=8, max_children_per_line=4)
        for i in ("Install Firefox", "I need to edit documents and spreadsheets", "Set up sound and a music player", "Install VS Code", "Find me a photo editor"):
            row.append(button(i, lambda i=i: self.shell.prompt.new(i), "chip"))
        self.apps.append(row)

    def app_menu(self, a, b):
        pins = load_config()["pinned"]
        on = a.get_id() in pins

        def flip():
            save_config(pinned=[p for p in pins if p != a.get_id()] if on else pins + [a.get_id()])
            pop.popdown()
        box = vbox(button("Remove from dock" if on else "Keep in dock", flip, "quiet"))
        if not (a.get_id() or "").startswith("modus-"):
            box.append(button("Ask to uninstall", lambda: (pop.popdown(), self.shell.prompt.new("Uninstall " + a.get_display_name())), "quiet", "danger"))
        pop = Gtk.Popover(child=box)
        pop.set_parent(b)
        pop.popup()

    # ------------------------------------------------------------------ settings
    def section(self, title, *rows, note=None):
        b = vbox(label(title, "h2"), spacing=8)
        if note:
            b.append(label(note, "soft", wrap=True, width=80))
        for r in rows:
            b.append(r)
        self.sets.append(b)
        return b

    def row(self, title, sub, *ends):
        r = hbox(vbox(label(title, "strong"), *([label(sub, "soft", "small", wrap=True, width=64)] if sub else []), spacing=2, hexpand=True,
                      valign=Gtk.Align.CENTER), spacing=10, cls=["entry-row"])
        for e in ends:
            e.set_valign(Gtk.Align.CENTER)
            r.append(e)
        return r

    def fill_settings(self):
        broker(self.show_settings, op="status")

    def show_settings(self, safety):
        adj = self.sets.get_parent().get_vadjustment() if isinstance(self.sets.get_parent(), Gtk.Viewport) else None
        pos = adj.get_value() if adj else 0
        clear(self.sets)
        s, cfg = self.shell.status, load_config()
        self.sets.append(label("Settings", "h1"))
        who = {"claude.ai": "Claude plan", "oauth_token": "Claude plan", "api_key": "API key", "api_key_helper": "API key", "chatgpt": "ChatGPT plan"}.get(s.get("method"), "Signed in")
        other = "codex" if s.get("engine") == "claude" else "claude"
        self.section("Agent", self.row(ENGINES.get(s.get("engine"), "Not set up"), ", ".join(x for x in (who, s.get("account")) if x),
                                       button("Switch to " + ENGINES[other], lambda: self.switch(other)), button("Sign out", self.sign_out, "danger")))
        lv = vbox(spacing=8)
        for k, n, d in LEVELS:
            b = Gtk.Button(child=vbox(label(n, "strong"), label(d, "soft", "small", wrap=True, width=80), spacing=2), css_classes=["option"] + (["on"] if safety.get("level") == k else []))
            b.connect("clicked", lambda _b, k=k: broker(self.level_done, op="set-level", level=k))
            lv.append(b)
        sec = self.section("How much it can do alone", lv, note="On every level the kernel, boot files, raw disks and Modus's safety system are out of the agent's reach, and account changes need your password.")
        if safety.get("granted"):
            sec.append(self.row("Routine changes are allowed for now", "Ends in %d min" % (safety["granted"] // 60 + 1),
                                button("End now", lambda: broker(lambda r: self.fill_settings(), op="revoke"))))
        self.sysview = SystemView()
        self.section("This computer", self.sysview)
        self.netbox = vbox(spacing=8)
        self.section("Network", self.netbox)
        self.fill_net()
        sw = hbox(spacing=6)
        for a in ACCENTS:
            b = Gtk.Button(css_classes=["swatch"] + (["on"] if cfg["accent"] == a else []), tooltip_text="Accent " + a)
            p = Gtk.CssProvider()
            p.load_from_string("button { background: %s; }" % a)
            b.get_style_context().add_provider(p, 950)
            b.connect("clicked", lambda _b, a=a: (save_config(accent=a), GLib.timeout_add(250, lambda: (self.fill_settings(), False)[1])))
            sw.append(b)
        skies = ["auto", "dawn", "day", "dusk", "night"]
        sd = Gtk.DropDown.new_from_strings(["Follows the time", "Dawn", "Day", "Dusk", "Night"])
        sd.set_selected(skies.index(cfg["sky"]) if cfg["sky"] in skies else 0)
        sd.connect("notify::selected", lambda *_: save_config(sky=skies[sd.get_selected()]))
        th = Gtk.DropDown.new_from_strings(["Dusk", "Dawn"])
        th.set_selected(1 if cfg["scheme"] == "dawn" else 0)
        th.connect("notify::selected", lambda *_: save_config(scheme=["dusk", "dawn"][th.get_selected()]))
        ts = Gtk.DropDown.new_from_strings(["Small", "Normal", "Large", "Larger"])
        sizes = [.9, 1.0, 1.15, 1.3]
        ts.set_selected(min(range(4), key=lambda i: abs(sizes[i] - cfg["text_scale"])))
        ts.connect("notify::selected", lambda *_: save_config(text_scale=sizes[ts.get_selected()]))
        an = Gtk.Switch(active=cfg["animations"])
        an.connect("notify::active", lambda *_: save_config(animations=an.get_active()))
        self.section("Look", self.row("Sky", None, sd), self.row("Windows", None, th), self.row("Accent", None, sw), self.row("Text size", None, ts),
                     self.row("Animations", None, an), note="For anything else, just ask. The whole desktop lives in ~/.modus and changes as you watch.")
        self.section("Keyboard", self.row("Layout", None, layout_picker()))
        if self.shell.live:
            self.section("Install", self.row("Modus is running without being installed", "Changes are lost when you restart.", button("Install", self.shell.install, "go")))
        self.section("Power", self.row("Session", None, button("Lock", self.shell.lock), button("Sleep", lambda: run_cmd("systemctl", "suspend")),
                                       button("Restart", lambda: run_cmd("systemctl", "reboot")), button("Shut down", lambda: run_cmd("systemctl", "poweroff"), "danger")))
        self.kbox = vbox(spacing=8)
        self.section("Kernel", self.kbox, note="Debian's signed kernel, unmodified. The agent cannot touch it. Updates happen only when you press the button or type modus kernel update in a terminal.")
        self.kernel_row({"running": os.uname().release})
        broker(self.kernel_row, op="kernel-status")
        self.section("About", self.row("ModusOS 1.0", "Based on Debian 13"))
        if adj:
            GLib.idle_add(lambda: (adj.set_value(pos), False)[1])

    def kernel_row(self, st):
        clear(self.kbox)
        if st.get("error"):
            self.kbox.append(self.row("Kernel " + os.uname().release, st["error"], button("Check for updates", self.kernel_check)))
            return
        if st.get("live"):
            self.kbox.append(self.row("Kernel " + st["running"], "Install ModusOS to be able to update it."))
            return
        if st.get("restart"):
            self.kbox.append(self.row("Kernel %s is ready" % st["default"], "Running %s until you restart." % st["running"],
                                      button("Restart", lambda: run_cmd("systemctl", "reboot"), "go")))
        elif st.get("update"):
            self.kbox.append(self.row("Kernel %s" % st["running"], "Update available: %s" % st["candidate"], button("Update kernel", self.kernel_update, "go")))
        else:
            self.kbox.append(self.row("Kernel %s" % st["running"], "Up to date" if st.get("checked") else None, button("Check for updates", self.kernel_check)))
        for v in st.get("installed") or []:
            if v != st.get("default"):
                self.kbox.append(self.row("Kernel " + v, "Also installed", button("Start with this one", lambda v=v: broker(self.kernel_done, op="kernel-use", version=v))))

    def kernel_wait(self, text):
        clear(self.kbox)
        self.kmsg, self.kbar = label(text), Gtk.ProgressBar(hexpand=True, valign=Gtk.Align.CENTER)
        self.kbox.append(vbox(hbox(Gtk.Spinner(spinning=True), self.kmsg, spacing=12), self.kbar, spacing=10, cls=["entry-row"]))

    def kernel_check(self):
        self.kernel_wait("Checking for updates")
        self.kbar.set_visible(False)
        broker(lambda r: self.kernel_row(dict(r, checked=True)), op="kernel-check")

    def kernel_update(self):
        self.kernel_wait("Waiting for your approval")

        def each(m):
            if "progress" in m:
                self.kmsg.set_text(m["message"])
                self.kbar.set_fraction(m["progress"] / 100)
        broker(self.kernel_done, each, op="kernel-update")

    def kernel_done(self, r):
        if r.get("error"):
            self.shell.toasts.show("Kernel not changed", r["error"])
        broker(self.kernel_row, op="kernel-status")

    def level_done(self, r):
        if r.get("error"):
            self.shell.toasts.show("Nothing changed", r["error"])
        self.fill_settings()

    def switch(self, e):
        agent(op="use", engine=e)
        self.win.set_visible(False)

    def sign_out(self):
        self.win.set_visible(False)
        agent(op="logout")

    def fill_net(self):
        box = self.netbox
        bg(lambda: (net.state(), net.has_wifi()), lambda r: isinstance(r, tuple) and self.show_net(box, *r))

    def show_net(self, box, st, wifi):
        clear(box)
        if st["kind"]:
            box.append(self.row(st["name"], "Connected by " + ("Wi-Fi" if st["kind"] == "wifi" else "cable")))
        else:
            box.append(self.row("Not connected", "Plug in a cable" + (" or pick a Wi-Fi network." if wifi else ".")))
        if wifi:
            b = button("Show Wi-Fi networks", lambda: (box.remove(b), box.append(WifiList(lambda: self.fill_net()))))
            b.set_halign(Gtk.Align.START)
            box.append(b)


class WifiList(Gtk.Box):
    def __init__(self, done):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.done, self.sel = done, None
        self.scan()

    def scan(self):
        clear(self)
        self.append(hbox(Gtk.Spinner(spinning=True), label("Looking for networks", "soft"), spacing=10))
        bg(net.scan, self.fill)

    def fill(self, nets):
        clear(self)
        if not isinstance(nets, list) or not nets:
            self.append(hbox(label("No Wi-Fi networks found", "soft", hexpand=True), button("Look again", self.scan), spacing=10))
            return
        for n in nets[:9]:
            row = vbox(cls=["option-wrap"])
            b = Gtk.Button(css_classes=["option"], child=hbox(
                Gtk.Image(icon_name=net.icon({"kind": "wifi", "signal": n["signal"]})), label(n["ssid"], "strong", hexpand=True, ellipsize=3),
                label("Connected" if n["active"] else "" if n["secure"] else "Open", "soft"), spacing=14))
            b.connect("clicked", lambda _b, n=n, row=row: self.pick(n, row))
            row.append(b)
            self.append(row)

    def pick(self, n, row):
        if n["active"]:
            return
        if self.sel:
            p = self.sel.get_parent()
            if p:
                p.remove(self.sel)
        msg = label("", "err", wrap=True)

        def go(pw=None):
            msg.set_text("Connecting")
            msg.remove_css_class("err")

            def res(r):
                if r.get("ok"):
                    self.done()
                else:
                    msg.add_css_class("err")
                    msg.set_text(r.get("error", "Could not connect"))
            bg(lambda: net.connect(n["ssid"], pw), res)
        self.sel = vbox(spacing=8, margin_top=8, margin_bottom=8)
        if n["secure"]:
            e = Gtk.PasswordEntry(placeholder_text="Password for " + n["ssid"], show_peek_icon=True, hexpand=True)
            e.connect("activate", lambda *_: go(e.get_text()))
            self.sel.append(hbox(e, button("Connect", lambda: go(e.get_text()), "go"), spacing=8))
            GLib.idle_add(lambda: (e.grab_focus(), False)[1])
        else:
            go()
        self.sel.append(msg)
        row.append(self.sel)

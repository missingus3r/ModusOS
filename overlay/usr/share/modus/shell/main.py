"""modus-shell: the desktop. Lives in ~/.modus/shell; save a file and it reloads."""
import ctypes
import os
import sys

ctypes.CDLL("libgtk4-layer-shell.so.0")      # must load before libwayland-client
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gi  # noqa: E402
for n, v in (("Gtk", "4.0"), ("Gdk", "4.0"), ("GdkWayland", "4.0"), ("Gtk4LayerShell", "1.0"), ("Vte", "3.91"), ("GdkPixbuf", "2.0")):
    gi.require_version(n, v)

import ast  # noqa: E402
import glob  # noqa: E402
import json  # noqa: E402
import socket  # noqa: E402
import subprocess  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

from gi.repository import Gdk, GdkWayland, Gio, GLib, Gtk  # noqa: E402,F401

import core  # noqa: E402
from core import UI, AgentLink, Wayfire, agent, broker, load_config, run_cmd  # noqa: E402
from dock import Dock, Strip  # noqa: E402
from installer import Installer  # noqa: E402
from onboard import Welcome, onboarded  # noqa: E402
from panel import Panel  # noqa: E402
from prompt import Chats  # noqa: E402
from sky import Sky  # noqa: E402
from toast import Toasts  # noqa: E402

RELOAD = 42


class Shell(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="os.modus.shell", flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.status, self.running, self.live, self.desktop, self.code = {}, {}, os.path.isdir("/run/live/medium"), False, 0
        self.ready = False

    # ------------------------------------------------------------------ start
    def do_activate(self):
        if self.ready:
            return
        self.hold()
        self.css, self.dyn = Gtk.CssProvider(), Gtk.CssProvider()
        self.css.connect("parsing-error", self.css_error)
        d = Gdk.Display.get_default()
        Gtk.StyleContext.add_provider_for_display(d, self.css, 800)
        Gtk.StyleContext.add_provider_for_display(d, self.dyn, 801)
        self.load_css()
        self.apply_config()
        self.wf = Wayfire(self.on_windows)
        self.sky = Sky(self)
        self.toasts = Toasts(self)
        self.prompt = Chats(self)
        self.panel_ = Panel(self)
        self.welcome = Welcome(self)
        self.strip = self.dock = None
        self.installer = None
        self.ready = True
        self.serve()
        self.watch()
        AgentLink(self.on_agent)
        for m in json.loads(os.environ.pop("MODUS_SHELL_MESSAGES", "[]")):
            self.toasts.show(*m)

    def boot(self, st):
        """First status from the agent service decides: desktop or welcome."""
        self.status = st
        if st.get("logged_in") and onboarded():
            self.enter_desktop()
        else:
            self.welcome.start(first=not st.get("engine"))

    def enter_desktop(self):
        if self.desktop:
            return
        self.desktop = True
        self.strip, self.dock = Strip(self), Dock(self)
        self.strip.win.present()
        self.dock.win.present()
        self.sky.load_widgets()
        GLib.timeout_add(350, lambda: (self.light(), self.prompt.restore(list(self.running.values())), False)[-1])

    def leave_desktop(self):
        self.desktop = False
        self.prompt.close_all()
        self.panel_.win.set_visible(False)
        for w in (self.strip, self.dock):
            if w:
                w.win.destroy()
        self.strip = self.dock = None
        self.welcome.start(first=False)

    # ------------------------------------------------------------------ agent events
    def on_agent(self, m):
        t = m.get("type")
        if t == "status":
            first = not self.status
            was = self.status.get("logged_in")
            self.status = m
            if first:
                self.boot(m)
            elif was and not m.get("logged_in") and self.desktop:
                self.leave_desktop()
            for k in m.get("tasks") or []:
                self.running[k["id"]] = k
            self.panel_.refresh()
        elif t == "task":
            k = m["task"]
            if k["state"] == "running":
                self.running[k["id"]] = k
            elif self.running.pop(k["id"], None):
                if not self.prompt.watching(k.get("conv")):
                    self.finished(k)
                self.panel_.refresh()
            self.prompt.on_task(k)
            self.light()
            if self.dock:
                self.dock.refresh()
        elif t == "step" and self.strip:
            if m.get("status") == "running" and len(self.running) < 2:
                self.strip.set_task(m.get("title"))
            self.prompt.on_event(m)
        elif t in ("text", "step", "note"):
            self.prompt.on_event(m)
        elif t == "history":
            self.panel_.refresh()
        self.welcome.on_event(m)

    def finished(self, k):
        if k["state"] == "cancelled":
            return
        body = (k.get("error") if k["state"] == "failed" else k.get("text")) or ""
        first = next((x for x in body.strip().split("\n\n")[-1].splitlines() if x.strip()), "").replace("**", "").replace("`", "")
        self.toasts.show("Could not finish" if k["state"] == "failed" else "Done", first[:160], ("Show", lambda: self.prompt.open(k["conv"])), 9)

    def light(self):
        if self.dock:
            self.dock.light.set_state("thinking" if self.running else "idle" if getattr(self, "online", True) else "offline")
            if len(self.running) != 1:
                self.strip.set_task("%d requests running" % len(self.running) if self.running else "")

    def set_online(self, on):
        self.online = on
        self.light()

    def on_windows(self):
        if self.dock:
            self.dock.refresh()

    # ------------------------------------------------------------------ actions
    def toggle_prompt(self):
        if not self.desktop:
            self.welcome.on_prompt_key()
            return
        self.prompt.toggle()

    def panel(self, tab=None):
        if not self.desktop:
            self.welcome.on_panel_key()
            return
        self.panel_.toggle(tab)

    def launch(self, info):
        try:
            info.launch([], Gdk.Display.get_default().get_app_launch_context())
        except GLib.Error as e:
            self.toasts.show("Could not open " + info.get_display_name(), e.message)

    def open_link(self, uri):
        try:
            Gio.AppInfo.launch_default_for_uri(uri, None)
        except GLib.Error:
            core.open_uri(uri)

    def close_browser(self):
        def go():
            for v in self.wf.views():
                if v.get("app-id") == "modus-browser":
                    self.wf.call("window-rules/close-view", {"id": v["id"]})
        core.bg(go)

    def install(self):
        if not self.installer:
            self.installer = Installer(self)
        if not self.desktop:
            self.welcome.set_back(True)
            self.installer.win.connect("hide", lambda *_: self.welcome.set_back(self.welcome.step == "browser"))
        self.installer.show()

    def lock(self):
        subprocess.Popen(["modus-lock"], start_new_session=True)

    def settings(self):
        self.panel("settings")

    def poweroff(self):
        run_cmd("systemctl", "poweroff")

    # ------------------------------------------------------------------ appearance
    def load_css(self):
        for p in (UI + "/theme.css", core.HERE + "/theme.css"):
            if os.path.exists(p):
                self.css.load_from_path(p)
                return

    def css_error(self, prov, section, err):
        print("theme.css:%d: %s" % (section.get_start_location().lines + 1, err.message), file=sys.stderr, flush=True)

    def apply_config(self):
        c = load_config()
        acc = c["accent"] if isinstance(c["accent"], str) and c["accent"].startswith("#") else core.DEFAULTS["accent"]
        dark = c["scheme"] != "dawn"
        extra = "" if dark else ("--ink:#dfe5ee;--panel:#f4f6fa;--raise:#e2e8f2;--raise2:#cfd8e6;--text:#1b2438;--soft:#586580;"
                                 "--line:rgba(20,30,60,.12);--coral:#c4503f;--leaf:#2d7a46;")
        self.dyn.load_from_string(":root { --accent: %s; %s }" % (acc, extra))
        s = Gtk.Settings.get_default()
        s.set_property("gtk-enable-animations", bool(c["animations"]))
        s.set_property("gtk-application-prefer-dark-theme", dark)
        s.set_property("gtk-xft-dpi", int(96 * 1024 * float(c["text_scale"] or 1)))
        s.set_property("gtk-icon-theme-name", "Adwaita")

    # ------------------------------------------------------------------ live reload
    def watch(self):
        self.mons, self.pend = [], {}
        for d in (UI, UI + "/shell", UI + "/widgets"):
            if os.path.isdir(d):
                m = Gio.File.new_for_path(d).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
                m.connect("changed", self.changed)
                self.mons.append(m)

    def changed(self, mon, f, other, ev):
        for p in filter(None, (f.get_path(), other.get_path() if other else None)):
            kind = None
            if p == UI + "/theme.css":
                kind = "css"
            elif p == UI + "/config.json":
                kind = "config"
            elif p.startswith(UI + "/widgets/") and p.endswith(".py"):
                kind = "widgets"
            elif p.startswith(UI + "/shell/") and p.endswith(".py"):
                kind = "shell"
            if kind:
                if kind in self.pend:
                    GLib.source_remove(self.pend[kind])
                self.pend[kind] = GLib.timeout_add(1200 if kind == "shell" else 120, self.reload, kind)

    def reload(self, kind):
        self.pend.pop(kind, None)
        if kind == "css":
            self.load_css()
        elif kind == "config":
            self.apply_config()
            self.sky.refresh()
            self.panel_.term.colors()
            if self.desktop:
                self.strip.tick()
                self.dock.refresh()
                self.sky.load_widgets()
        elif kind == "widgets":
            if self.desktop:
                self.sky.load_widgets()
        else:
            self.restart()
        return False

    def restart(self):
        for p in glob.glob(UI + "/shell/*.py"):
            try:
                ast.parse(open(p).read(), p)
            except SyntaxError as e:
                self.toasts.show("The desktop kept its old code", "%s, line %s: %s" % (os.path.basename(p), e.lineno, e.msg))
                return "%s line %s: %s" % (os.path.basename(p), e.lineno, e.msg)
        self.code = RELOAD
        GLib.idle_add(self.quit)
        return None

    # ------------------------------------------------------------------ control socket (modus CLI, keybindings)
    def serve(self):
        os.makedirs(os.path.dirname(core.SHELL), mode=0o700, exist_ok=True)
        try:
            os.unlink(core.SHELL)
        except FileNotFoundError:
            pass
        s = socket.socket(socket.AF_UNIX)
        s.bind(core.SHELL)
        os.chmod(core.SHELL, 0o600)
        s.listen(16)

        def one(c):
            with c:
                try:
                    q = json.loads(c.makefile().readline())
                    ev, box = threading.Event(), {}

                    def run():
                        try:
                            box["r"] = self.command(q.get("op"), q.get("args") or [])
                        except Exception as e:  # noqa: BLE001  report to the caller
                            box["r"] = {"error": str(e)}
                        ev.set()
                        return False
                    GLib.idle_add(run)
                    ev.wait(10)
                    r = box.get("r") or {"ok": True}
                    c.sendall(json.dumps(r).encode() + b"\n")
                except (OSError, ValueError):
                    pass

        def loop():
            while True:
                c, _ = s.accept()
                threading.Thread(target=one, args=(c,), daemon=True).start()
        threading.Thread(target=loop, daemon=True).start()

    def command(self, op, a):
        if op == "prompt":
            self.toggle_prompt() if not a else self.desktop and self.prompt.new(" ".join(a))
        elif op == "panel":
            self.panel(a[0] if a else None)
        elif op == "lock":
            self.lock()
        elif op == "notify":
            self.toasts.show(a[0] if a else "Modus", a[1] if len(a) > 1 else "")
        elif op == "reload":
            e = self.restart()
            return {"error": e} if e else {"ok": True}
        elif op == "open":
            if not self.desktop:
                return {"error": "Sign in first"}
            t = a[0]
            if "://" in t or t.startswith("mailto:"):
                self.open_link(t)
            elif os.path.exists(t):
                Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(t).get_uri(), None)
            else:
                i = next((x for x in Gio.AppInfo.get_all() if t.lower() in ((x.get_id() or "").lower(), (x.get_id() or "").lower().removesuffix(".desktop"),
                                                                             x.get_display_name().lower())), None)
                if not i:
                    return {"error": "There is no app called " + t}
                self.launch(i)
        elif op == "windows":
            return {"windows": [{k: v.get(k) for k in ("id", "title", "app-id", "activated", "minimized", "fullscreen", "geometry", "pid")} for v in self.wf.views()]}
        elif op == "window":
            i = int(a[1])
            calls = {"focus": ("window-rules/focus-view", {"id": i}), "close": ("window-rules/close-view", {"id": i}),
                     "minimize": ("wm-actions/set-minimized", {"view_id": i, "state": True}),
                     "maximize": ("grid/slot_c", {"view_id": i}), "fullscreen": ("wm-actions/set-fullscreen", {"view_id": i, "state": True})}
            if a[0] not in calls:
                return {"error": "Use focus, close, minimize, maximize or fullscreen"}
            core.bg(lambda: self.wf.call(*calls[a[0]]))
        elif op == "screenshot":
            p = a[0] if a else os.path.expanduser(time.strftime("~/Pictures/Screenshot %Y-%m-%d %H.%M.%S.png"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            core.bg(lambda: run_cmd("grim", p), lambda r: None if a else self.toasts.show("Screenshot saved", p.replace(core.HOME, "~")))
            return {"file": p}
        else:
            return {"error": "Unknown command"}
        return {"ok": True}


if __name__ == "__main__":
    app = Shell()
    app.run([])
    os._exit(app.code)

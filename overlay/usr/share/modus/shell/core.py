"""Shared plumbing for the shell: paths, config, agent and broker clients, Wayfire IPC, helpers."""
import html
import json
import os
import re
import socket
import struct
import subprocess
import threading

from gi.repository import Gdk, GLib, Gtk, Gio

HOME = os.path.expanduser("~")
UI = HOME + "/.modus"
HERE = os.path.dirname(os.path.abspath(__file__))
RT = os.environ.get("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid())
AGENT, BROKER, SHELL = RT + "/modus/agent.sock", "/run/modus/broker.sock", RT + "/modus/shell.sock"
DEFAULTS = {"accent": "#ffd39a", "scheme": "dusk", "sky": "auto", "wallpaper": None, "text_scale": 1.0, "clock": "%H:%M",
            "date": "%A %-d %B", "pinned": ["modus-browser.desktop"], "animations": True, "keyboard": "us", "model": None}
ENGINES = {"claude": "Claude Code", "codex": "Codex"}


def load_config():
    c = dict(DEFAULTS)
    try:
        c.update(json.load(open(UI + "/config.json")))
    except (OSError, ValueError):
        pass
    return c


def save_config(**kw):
    c = load_config()
    c.update(kw)
    os.makedirs(UI, exist_ok=True)
    with open(UI + "/config.json.tmp", "w") as f:
        json.dump(c, f, indent=2)
        f.write("\n")
    os.replace(UI + "/config.json.tmp", UI + "/config.json")


def bg(fn, done=None):
    """Run fn in a thread, hand the result to done on the main loop."""
    def work():
        try:
            r = fn()
        except Exception as e:  # noqa: BLE001  surfaced to the caller as an error value
            r = {"error": str(e)}
        if done:
            GLib.idle_add(lambda: (done(r), False)[1])
    threading.Thread(target=work, daemon=True).start()


def request(path, req, done=None, each=None):
    def work():
        s = socket.socket(socket.AF_UNIX)
        try:
            s.connect(path)
        except OSError:
            return {"error": "That service is not running"}
        with s:
            s.sendall(json.dumps(req).encode() + b"\n")
            f, last = s.makefile("rb"), {}
            for line in f:
                last = json.loads(line)
                if each:
                    GLib.idle_add(lambda m=last: (each(m), False)[1])
                else:
                    break
            return last
    bg(work, done)


def agent(done=None, **req):
    request(AGENT, req, done)


def broker(done=None, each=None, **req):
    request(BROKER, req, done, each)


class AgentLink:
    """Persistent subscription to modus-agentd with automatic reconnect."""

    def __init__(self, on_event):
        self.on_event = on_event
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        import time
        while True:
            try:
                s = socket.socket(socket.AF_UNIX)
                s.connect(AGENT)
                s.sendall(b'{"op":"subscribe"}\n')
                for line in s.makefile("rb"):
                    m = json.loads(line)
                    GLib.idle_add(lambda m=m: (self.on_event(m), False)[1])
            except (OSError, ValueError):
                pass
            time.sleep(.5)


class Wayfire:
    """Minimal client for Wayfire's JSON IPC."""

    def __init__(self, on_change=None):
        self.path = os.environ.get("WAYFIRE_SOCKET")
        self.lock = threading.Lock()
        self.sock = None
        if self.path and on_change:
            threading.Thread(target=self.watch, args=(on_change,), daemon=True).start()

    def _send(self, s, method, data=None):
        b = json.dumps({"method": method, "data": data or {}}).encode()
        s.sendall(struct.pack("<I", len(b)) + b)

    def _recv(self, s):
        def n(k):
            buf = b""
            while len(buf) < k:
                c = s.recv(k - len(buf))
                if not c:
                    raise OSError("closed")
                buf += c
            return buf
        return json.loads(n(struct.unpack("<I", n(4))[0]))

    def call(self, method, data=None):
        if not self.path:
            return {"error": "no compositor"}
        with self.lock:
            try:
                if not self.sock:
                    self.sock = socket.socket(socket.AF_UNIX)
                    self.sock.settimeout(2)
                    self.sock.connect(self.path)
                self._send(self.sock, method, data)
                return self._recv(self.sock)
            except (OSError, ValueError) as e:
                self.sock = None
                return {"error": str(e)}

    def views(self):
        r = self.call("window-rules/list-views")
        return [v for v in r if v.get("role") == "toplevel" and v.get("mapped", True) and v.get("app-id") not in ("", "nil", None)
                ] if isinstance(r, list) else []

    def watch(self, on_change):
        import time
        while True:
            try:
                s = socket.socket(socket.AF_UNIX)
                s.connect(self.path)
                self._send(s, "window-rules/events/watch", {})
                while True:
                    m = self._recv(s)
                    if str(m.get("event", "")).startswith("view-") and m.get("event") != "view-geometry-changed":
                        GLib.idle_add(lambda: (on_change(), False)[1])
            except (OSError, ValueError):
                time.sleep(1)


# ------------------------------------------------------------------ widget helpers
def label(text="", *cls, wrap=False, xalign=0.0, width=None, **kw):
    w = Gtk.Label(label=text, xalign=xalign, wrap=wrap, css_classes=list(cls), **kw)
    if width:
        w.set_max_width_chars(width)
    return w


def vbox(*kids, spacing=0, cls=(), **kw):
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing, css_classes=list(cls), **kw)
    for k in kids:
        b.append(k)
    return b


def hbox(*kids, spacing=0, cls=(), **kw):
    b = Gtk.Box(spacing=spacing, css_classes=list(cls), **kw)
    for k in kids:
        b.append(k)
    return b


def button(text, on, *cls, icon=None, tip=None, **kw):
    b = Gtk.Button(css_classes=list(cls), **kw)
    if icon:
        b.set_child(Gtk.Image(icon_name=icon))
    else:
        b.set_label(text)
    if tip or icon:
        b.set_tooltip_text(tip or text)
        b.update_property([Gtk.AccessibleProperty.LABEL], [tip or text])
    b.connect("clicked", lambda *_: on())
    return b


def clear(box):
    while (c := box.get_first_child()):
        box.remove(c)


def scrolled(child, **kw):
    return Gtk.ScrolledWindow(child=child, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, **kw)


def markdown(src):
    """Small, safe Markdown -> Pango markup."""
    out, code, fence = [], [], False

    def inline(s):
        s = html.escape(s, quote=False)
        keep = []

        def stash(m):
            keep.append("<tt>%s</tt>" % m.group(1))
            return "\x00%d\x00" % (len(keep) - 1)
        s = re.sub(r"`([^`]+)`", stash, s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<i>\1</i>", s)
        s = re.sub(r"\[([^\]]+)\]\((https?://[^\s)\"]+)\)", r'<a href="\2">\1</a>', s)
        return re.sub("\x00(\\d+)\x00", lambda m: keep[int(m.group(1))], s)
    for line in src.strip("\n").split("\n"):
        if line.strip().startswith("```"):
            if fence:
                out.append("<tt>%s</tt>" % html.escape("\n".join(code), quote=False))
                code = []
            fence = not fence
            continue
        if fence:
            code.append(line)
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        if m:
            out.append("<b>%s</b>" % inline(m.group(2)))
        elif re.match(r"^\s*[-*]\s+", line):
            out.append(re.sub(r"^(\s*)[-*]\s+(.*)", lambda m: m.group(1) + "• " + inline(m.group(2)), line))
        else:
            out.append(inline(line))
    if code:
        out.append("<tt>%s</tt>" % html.escape("\n".join(code), quote=False))
    return "\n".join(out)


def set_markdown(lab, src):
    from gi.repository import Pango
    m = markdown(src)
    try:
        Pango.parse_markup(m, -1, "\0")
        lab.set_markup(m)
    except GLib.Error:
        lab.set_text(src)


def run_cmd(*argv, timeout=30):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def open_uri(uri):
    subprocess.Popen(["modus-browser", uri], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


def key_controller(widget, fn, phase=Gtk.PropagationPhase.CAPTURE):
    k = Gtk.EventControllerKey(propagation_phase=phase)
    k.connect("key-pressed", lambda c, v, code, st: bool(fn(v, st)))
    widget.add_controller(k)


def ago(t):
    import time
    d = time.time() - t
    if d < 60:
        return "just now"
    if d < 3600:
        return "%d min ago" % (d // 60)
    if d < 86400:
        return time.strftime("Today %H:%M" if time.localtime(t).tm_yday == time.localtime().tm_yday else "Yesterday %H:%M", time.localtime(t))
    return time.strftime("%-d %b %H:%M", time.localtime(t))

"""Requests to the agent. Each one is a normal window with its own conversation; many can work at once."""
import json
import uuid

from gi.repository import Gdk, GLib, Gtk

from core import RT, agent, bg, button, clear, hbox, key_controller, label, set_markdown, vbox

IDEAS = ["Install Firefox", "Make the sky always dusk", "Add a weather widget", "Set my time zone"]


class TaskView(Gtk.Box):
    def __init__(self, shell, t):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.shell, self.id, self.steps, self.pending = shell, t["id"], {}, False
        you = label(t["prompt"], "you", wrap=True, width=52, halign=Gtk.Align.END)
        you.set_selectable(True)
        self.append(you)
        self.stepbox = vbox(spacing=1)
        self.more = label("", "soft", "small")
        self.more.set_visible(False)
        self.append(self.more)
        self.append(self.stepbox)
        self.answer = label("", "answer", wrap=True, width=60)
        self.answer.set_selectable(True)
        self.answer.connect("activate-link", lambda l, u: (shell.open_link(u), True)[1])
        self.answer.set_visible(False)
        self.append(self.answer)
        self.note = label("", "soft", "small", wrap=True)
        self.note.set_visible(False)
        self.append(self.note)
        self.foot = hbox(spacing=8)
        self.append(self.foot)
        self.text = ""
        self.update(t)

    def update(self, t):
        self.t = t
        for s in t.get("steps") or []:
            self.step(s)
        if t.get("text"):
            self.text = t["text"]
            self.flush()
        clear(self.foot)
        st = t["state"]
        self.note.set_visible(False)
        if st == "queued":
            self.say("Waiting its turn")
        elif st == "running" and not self.text and not self.steps:
            self.say("Thinking")
        elif st == "failed":
            self.say(t.get("error") or "Something went wrong", True)
        elif st == "cancelled":
            self.say("Stopped")
        if st in ("done", "failed", "cancelled") and t.get("ui_changed") and not t.get("undone"):
            self.foot.append(button("Undo desktop change", lambda: agent(self.undone, op="undo", id=self.id), "chip"))

    def undone(self, r):
        clear(self.foot)
        self.say(r.get("error") or "Undone", bool(r.get("error")))

    def say(self, text, err=False):
        self.note.set_text(text)
        self.note.set_visible(True)
        (self.note.add_css_class if err else self.note.remove_css_class)("err")

    def add_text(self, d):
        self.text += d
        self.note.set_visible(False)
        if not self.pending:
            self.pending = True
            GLib.timeout_add(45, self.flush)

    def flush(self):
        self.pending = False
        set_markdown(self.answer, self.text.strip())
        self.answer.set_visible(bool(self.text.strip()))
        return False

    def step(self, s):
        st = s.get("status", "running")
        row = self.steps.get(s["id"])
        if not row:
            lab = label(s.get("title", ""), ellipsize=3, width=70)
            row = hbox(spacing=10, cls=["step"])
            row.lab = lab
            row.append(Gtk.Image())
            row.append(lab)
            self.steps[s["id"]] = row
            self.stepbox.append(row)
            self.note.set_visible(False)
            rows = list(self.steps.values())
            for r in rows[:-5]:
                r.set_visible(False)
            if len(rows) > 5:
                self.more.set_text("%d earlier steps" % (len(rows) - 5))
                self.more.set_visible(True)
        for c in ("running", "done", "failed"):
            (row.add_css_class if c == st else row.remove_css_class)(c)
        if s.get("title"):
            row.lab.set_text(s["title"])
        row.set_tooltip_text(s.get("detail") or None)
        old = row.get_first_child()
        if st == "running" and not isinstance(old, Gtk.Spinner):
            row.remove(old)
            row.prepend(Gtk.Spinner(spinning=True))
        elif st != "running":
            row.remove(old)
            row.prepend(Gtk.Image(icon_name="object-select-symbolic" if st == "done" else "dialog-warning-symbolic", pixel_size=14))


W, COMPACT, TALL = 640, 148, 470
CHATS = RT + "/modus/chats.json"


class Chat:
    """One conversation in its own window. Several can work at the same time."""

    def __init__(self, mgr, conv=None, slot=0):
        self.mgr, self.shell, self.conv, self.slot, self.views = mgr, mgr.shell, conv or uuid.uuid4().hex[:10], slot, {}
        self.tall = False
        w = self.win = Gtk.ApplicationWindow(application=self.shell, title="New request", default_width=W, css_classes=["chat"])
        w.set_icon_name("modus-chat")
        w.connect_after("map", lambda *_: GLib.idle_add(self.identify))     # GTK writes its own id first
        w.connect("close-request", self.closed)
        self.title = label("New request", "soft", "small", ellipsize=3, hexpand=True)
        head = hbox(self.title, button("Another request", self.mgr.new, "icon", icon="list-add-symbolic", tip="Start another request (Super + Space)"),
                    button("Minimize", w.minimize, "icon", icon="window-minimize-symbolic", tip="Minimize"),
                    button("Close", w.close, "icon", icon="window-close-symbolic", tip="Close. A running request keeps working"), spacing=0, cls=["chathead"])
        w.set_titlebar(Gtk.WindowHandle(child=head))
        self.log = vbox(spacing=22, cls=["log"])
        self.scroll = Gtk.ScrolledWindow(child=self.log, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.scroll.set_visible(False)
        adj = self.scroll.get_vadjustment()
        self.follow = True
        adj.connect("value-changed", lambda a: setattr(self, "follow", a.get_value() + a.get_page_size() > a.get_upper() - 60))
        adj.connect("changed", lambda a: self.follow and GLib.timeout_add(40, lambda: (a.set_value(a.get_upper()), False)[1]))
        self.entry = Gtk.Entry(css_classes=["ask"], hexpand=True, placeholder_text="What should this computer do?")
        self.entry.connect("activate", lambda *_: self.submit())
        self.stop = button("Stop", lambda: agent(op="cancel", conv=self.conv), "icon", icon="media-playback-stop-symbolic", tip="Stop this request")
        self.stop.set_visible(False)
        self.send = button("Send", self.submit, "icon", "go", icon="go-up-symbolic", tip="Send")
        self.ideas = hbox(spacing=8, margin_start=20, margin_end=20, margin_bottom=16, margin_top=2)
        for i in IDEAS:
            self.ideas.append(button(i, lambda i=i: (self.entry.set_text(i), self.entry.grab_focus(), self.entry.set_position(-1)), "chip"))
        w.set_child(vbox(self.scroll, hbox(self.entry, self.stop, self.send, spacing=6, cls=["bar"]), self.ideas))
        key_controller(w, self.key)
        self.hist, self.hpos = [], 0

    # -------------------------------------------------------------- window
    @property
    def app_id(self):
        return "os.modus.chat." + self.conv

    def identify(self):
        """Give this window its own id, so the dock and the compositor can tell conversations apart."""
        s = self.win.get_surface()
        if s and hasattr(s, "set_application_id"):
            s.set_application_id(self.app_id)
        return False

    def show(self, text=None):
        if text:
            self.entry.set_text(text)
        new = not self.win.get_mapped()
        self.win.present()
        self.entry.grab_focus()
        self.entry.set_position(-1)
        self.place(60) if new else self.focus()

    def focus(self):
        bg(lambda: [self.shell.wf.call("window-rules/focus-view", {"id": v["id"]}) for v in self.mine()])

    def mine(self):
        return [v for v in self.shell.wf.views() if v.get("app-id") == self.app_id]

    def place(self, delay=0, tries=12):
        """Sit above the dock; a conversation grows upwards from there. Later moves by the person are respected."""
        self.ticket = ticket = getattr(self, "ticket", 0) + 1 if tries == 12 else self.ticket

        def go():
            v = self.mine()
            if not v:
                return True
            g = self.win.get_display().get_monitors().get_item(0).get_geometry()
            h = min(TALL, g.height - 180) if self.tall else COMPACT
            off = 38 * self.slot
            geo = {"x": max(0, min(g.x + (g.width - W) // 2 + off, g.width - W)), "y": max(44, g.y + g.height - 96 - h - off), "width": W, "height": h}
            self.shell.wf.call("window-rules/configure-view", {"id": v[0]["id"], "geometry": geo})
            return False

        def again(r):
            if r is True and tries > 0 and ticket == self.ticket:
                self.place(60, tries - 1)
        GLib.timeout_add(max(1, delay), lambda: (bg(go, again), False)[1])

    def grow(self):
        if not self.tall:
            self.tall = True
            self.win.set_default_size(W, TALL)
            self.ideas.set_visible(False)
            self.scroll.set_visible(True)
            self.place()

    def closed(self, *_):
        self.mgr.forget(self)
        return False

    def empty(self):
        return not self.views

    def busy(self):
        return any(v.t["state"] in ("queued", "running") for v in self.views.values())

    def key(self, v, st):
        if v == Gdk.KEY_Escape:
            self.win.close() if self.empty() else self.win.minimize()
            return True
        if v == Gdk.KEY_Up and self.hist and (self.hpos < len(self.hist) or not self.entry.get_text().strip()):
            self.hpos = max(0, self.hpos - 1)
            self.entry.set_text(self.hist[self.hpos])
            self.entry.set_position(-1)
            return True
        return False

    # -------------------------------------------------------------- conversation
    def submit(self):
        text = self.entry.get_text().strip()
        if not text:
            return
        self.entry.set_text("")
        self.hist.append(text)
        self.hpos = len(self.hist)
        self.follow = True

        def sent(r):
            if r.get("error"):
                self.shell.toasts.show("Not sent", r["error"])
                self.entry.set_text(text)
        agent(sent, op="ask", prompt=text, conv=self.conv)

    def load(self):
        def got(r):
            for t in r.get("tasks") or []:
                self.on_task(t)
            if self.empty():             # nothing was kept of it
                self.win.close()
        agent(got, op="history", conv=self.conv)

    def on_task(self, t):
        v = self.views.get(t["id"])
        if v:
            v.update(t)
        else:
            v = self.views[t["id"]] = TaskView(self.shell, t)
            # history arrives after live tasks; keep them in order of time
            before = [x for x in self.views.values() if x is not v and x.t["time"] < t["time"]]
            self.log.insert_child_after(v, max(before, key=lambda x: x.t["time"]) if before else None)
            first = min(self.views.values(), key=lambda x: x.t["time"]).t["prompt"]
            self.title.set_text(first)
            self.win.set_title(first[:80])
            self.grow()
        self.stop.set_visible(self.busy())
        self.mgr.save()


class Chats:
    """Keeps track of the open conversations."""

    def __init__(self, shell):
        self.shell, self.all, self.convs = shell, [], {}

    def new(self, text=None, conv=None):
        used = {c.slot for c in self.all}
        c = Chat(self, conv, next(i for i in range(40) if i not in used) % 7)
        self.all.append(c)
        c.show(text)
        return c

    def get(self, conv):
        return next((c for c in self.all if c.conv == conv), None)

    def show(self, text=None):
        """Focus an unused window if there is one, otherwise open another."""
        c = next((c for c in self.all if c.empty()), None)
        c.show(text) if c else self.new(text)

    def toggle(self):
        c = next((c for c in self.all if c.empty() and c.win.is_active()), None)
        c.win.close() if c else self.show()

    def open(self, conv):
        c = self.get(conv)
        if c:
            return c.show()
        self.new(conv=conv).load()

    def forget(self, c):
        if c in self.all:
            self.all.remove(c)
        self.save()

    def close_all(self):
        for c in list(self.all):
            c.win.close()

    def save(self):
        try:
            with open(CHATS, "w") as f:
                json.dump([c.conv for c in self.all if not c.empty()], f)
        except OSError:
            pass

    def restore(self, running):
        """After the shell restarts, bring back the conversations that were open."""
        try:
            convs = json.load(open(CHATS))
        except (OSError, ValueError):
            convs = []
        for conv in convs:
            if not self.get(conv):
                self.open(conv)
        for t in running:
            self.on_task(t)

    def on_task(self, t):
        self.convs[t["id"]] = t.get("conv")
        c = self.get(t.get("conv"))
        if c:
            c.on_task(t)

    def on_event(self, m):
        c = self.get(self.convs.get(m.get("task")))
        v = c and c.views.get(m.get("task"))
        if v:
            if m["type"] == "text":
                v.add_text(m["delta"])
            elif m["type"] == "step":
                v.step(m)
            elif m["type"] == "note":
                v.say(m["text"])

    def watching(self, conv):
        c = self.get(conv)
        return bool(c and c.win.is_active())

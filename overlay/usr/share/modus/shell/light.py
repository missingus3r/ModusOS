"""One living light that stands for the agent. Everything else stays still."""
import math
import os
import time

import cairo
from gi.repository import GLib, Gtk

from core import load_config

SOFT = "MODUS_SOFTWARE" in os.environ     # no GPU: fewer frames
COLORS = {"idle": None, "thinking": None, "error": (.94, .54, .48), "offline": (.55, .62, .76)}


def rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


class Light(Gtk.DrawingArea):
    """states: idle (slow breath), thinking (motes orbit and leave trails), error, offline."""

    def __init__(self, size=96, scale=1.0):
        super().__init__(width_request=size, height_request=size)
        self.size, self.state, self.energy, self.k = size, "idle", 0.0, scale
        self.col = list(rgb(load_config()["accent"]))
        self.t0 = self.last = time.monotonic()
        self.phase = 0.0
        self.set_draw_func(self.draw)
        self.src = None
        self.connect("map", lambda *_: self.start())
        self.connect("unmap", lambda *_: self.stop())

    def start(self):
        if not self.src:
            self.src = GLib.timeout_add((90 if SOFT else 45) if self.state != "thinking" else (33 if SOFT else 16), self.tick)

    def stop(self):
        if self.src:
            GLib.source_remove(self.src)
            self.src = None

    def set_state(self, s):
        if s != self.state:
            self.state = s
            if self.src:
                self.stop()
                self.start()

    def tick(self):
        now = time.monotonic()
        dt, self.last = min(.1, now - self.last), now
        target = 1.0 if self.state == "thinking" else 0.0
        self.energy += (target - self.energy) * min(1, dt * 4)
        self.phase += dt * (.9 + 2.4 * self.energy)
        want = COLORS.get(self.state) or rgb(load_accent())
        for i in range(3):
            self.col[i] += (want[i] - self.col[i]) * min(1, dt * 5)
        self.queue_draw()
        return True

    def draw(self, area, cr, w, h):
        cx, cy, r = w / 2, h / 2, min(w, h) / 2
        a = not Gtk.Settings.get_default().get_property("gtk-enable-animations")
        p = 0 if a else self.phase
        breath = .5 + .5 * math.sin(p * 1.5)
        cy += math.sin(p * .8) * r * .04
        c = self.col
        glow = cairo.RadialGradient(cx, cy, 0, cx, cy, r * .98)
        glow.add_color_stop_rgba(0, *c, .40 + .12 * breath + .12 * self.energy)
        glow.add_color_stop_rgba(.35, *c, .15 + .05 * breath)
        glow.add_color_stop_rgba(1, *c, 0)
        cr.set_source(glow)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_ADD)
        for i in range(3 if self.energy > .04 else 0):
            base = p * (1.1 + i * .23) + i * 2.094
            rad = r * (.30 + .10 * math.sin(p * .7 + i * 2)) * (.35 + .65 * self.energy)
            for j in range(10):
                q = base - j * .09
                x = cx + math.cos(q) * rad * (1 + .25 * math.sin(q * .5 + i))
                y = cy + math.sin(q) * rad * (.62 + .2 * math.cos(q + i))
                s = r * (.075 - j * .006) * (.6 + .4 * self.energy)
                al = (.75 if j == 0 else .30 * (1 - j / 10)) * (.25 + .75 * self.energy)
                g = cairo.RadialGradient(x, y, 0, x, y, max(.5, s * 2.2))
                g.add_color_stop_rgba(0, 1, .96, .88, al)
                g.add_color_stop_rgba(1, *c, 0)
                cr.set_source(g)
                cr.arc(x, y, max(.5, s * 2.2), 0, 7)
                cr.fill()
        core = r * (.19 + .02 * breath + .02 * self.energy)
        g = cairo.RadialGradient(cx - core * .15, cy - core * .2, 0, cx, cy, core * 1.5)
        g.add_color_stop_rgba(0, 1, .99, .96, 1)
        g.add_color_stop_rgba(.5, *(.5 + x * .5 for x in c), .95)
        g.add_color_stop_rgba(1, *c, 0)
        cr.set_source(g)
        cr.arc(cx, cy, core * 1.5, 0, 7)
        cr.fill()


_acc = [0, "#ffd39a"]


def load_accent():
    now = time.monotonic()
    if now - _acc[0] > 2:
        _acc[:] = [now, load_config()["accent"]]
    return _acc[1]

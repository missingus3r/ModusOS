"""Desktop background. The sky follows the clock; widgets from ~/.modus/widgets live on it."""
import glob
import importlib.util
import math
import os
import random
import time
import traceback

import cairo
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Gtk4LayerShell as LS

from core import UI, load_config, label
from light import rgb

HOURS = [(0, "#0a1028", "#141d3e", "#2a3560"), (5, "#18204a", "#48436f", "#a9748a"), (6.5, "#4a6ea6", "#b5a9c2", "#f4c3a0"),
         (9, "#4f88c2", "#92b8da", "#d9e4ea"), (13, "#4a86c5", "#8db8dc", "#dbe8ee"), (17, "#5a80b6", "#b3aec4", "#f0c9a4"),
         (19, "#2b3770", "#785c8e", "#ec9f80"), (20.5, "#161f48", "#363466", "#7a5878"), (22, "#0d1430", "#1a2348", "#333a66"),
         (24, "#0a1028", "#141d3e", "#2a3560")]
NAMED = {"night": 1, "dawn": 6.3, "day": 12, "dusk": 19.2}


def mix(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def sky_colors(h):
    for (h0, *c0), (h1, *c1) in zip(HOURS, HOURS[1:]):
        if h0 <= h <= h1:
            t = (h - h0) / (h1 - h0)
            return [mix(rgb(x), rgb(y), t) for x, y in zip(c0, c1)]
    return [rgb(x) for x in HOURS[0][1:]]


def hour_now(cfg):
    s = cfg.get("sky", "auto")
    if s in NAMED:
        return NAMED[s]
    t = time.localtime()
    return t.tm_hour + t.tm_min / 60


def paint(cr, w, h, hour):
    top, mid, hor = sky_colors(hour)
    g = cairo.LinearGradient(0, 0, 0, h)
    g.add_color_stop_rgb(0, *top)
    g.add_color_stop_rgb(.52, *mid)
    g.add_color_stop_rgb(.82, *hor)
    g.add_color_stop_rgb(1, *hor)
    cr.set_source(g)
    cr.paint()
    rnd = random.Random(7)
    night = max(0, 1 - sum(top) / .9)
    if night > .05:
        for _ in range(140):
            x, y, s = rnd.random() * w, rnd.random() ** 1.6 * h * .6, rnd.random()
            cr.set_source_rgba(1, 1, 1, night * (.12 + .6 * s ** 3))
            cr.arc(x, y, .4 + s * .9, 0, 7)
            cr.fill()
    # three banks of mist-covered hills
    for i, (base, amp, f) in enumerate(((.74, .050, 1.7), (.82, .045, 2.6), (.90, .040, 3.9))):
        col = mix(mix(hor, mid, .35 + i * .2), mix(top, (0, 0, 0), .35), .18 + i * .26)
        pts = []
        for k in range(0, 101):
            x = k / 100
            y = base + amp * (math.sin(x * f * 2.1 + i * 1.9) * .6 + math.sin(x * f * 4.7 + i * 4.1) * .28 + math.sin(x * f * 11 + i) * .07)
            pts.append((x * w, y * h))
        g = cairo.LinearGradient(0, (base - amp) * h, 0, (base + .16) * h)
        g.add_color_stop_rgb(0, *col)
        g.add_color_stop_rgb(1, *mix(col, hor, .38 - i * .08))
        cr.move_to(0, h)
        for p in pts:
            cr.line_to(*p)
        cr.line_to(w, h)
        cr.close_path()
        cr.set_source(g)
        cr.fill()


class Sky:
    SPOTS = {"top-left": (Gtk.Align.START, Gtk.Align.START), "top": (Gtk.Align.CENTER, Gtk.Align.START),
             "top-right": (Gtk.Align.END, Gtk.Align.START), "left": (Gtk.Align.START, Gtk.Align.CENTER),
             "center": (Gtk.Align.CENTER, Gtk.Align.CENTER), "right": (Gtk.Align.END, Gtk.Align.CENTER),
             "bottom-left": (Gtk.Align.START, Gtk.Align.END), "bottom": (Gtk.Align.CENTER, Gtk.Align.END),
             "bottom-right": (Gtk.Align.END, Gtk.Align.END)}

    def __init__(self, shell):
        self.shell = shell
        self.cache = None
        w = self.win = Gtk.ApplicationWindow(application=shell)
        LS.init_for_window(w)
        LS.set_namespace(w, "modus-sky")
        LS.set_layer(w, LS.Layer.BACKGROUND)
        for e in (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT):
            LS.set_anchor(w, e, True)
        LS.set_exclusive_zone(w, -1)
        LS.set_keyboard_mode(w, LS.KeyboardMode.NONE)
        self.over = Gtk.Overlay()
        self.area = Gtk.DrawingArea(hexpand=True, vexpand=True)
        self.area.set_draw_func(self.draw)
        self.over.set_child(self.area)
        self.boxes = {}
        for k, (ha, va) in self.SPOTS.items():
            b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, halign=ha, valign=va, margin_top=64, margin_bottom=110,
                        margin_start=40, margin_end=40)
            self.boxes[k] = b
            self.over.add_overlay(b)
        w.set_child(self.over)
        GLib.timeout_add_seconds(120, self.refresh)
        w.present()

    def refresh(self):
        self.cache = None
        self.area.queue_draw()
        return True

    def draw(self, area, cr, w, h):
        cfg = load_config()
        key = (w, h, round(hour_now(cfg), 1), cfg.get("wallpaper"))
        if not self.cache or self.cache[0] != key:
            s = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
            c = cairo.Context(s)
            ok = False
            wp = cfg.get("wallpaper")
            if wp:
                try:
                    pb = GdkPixbuf.Pixbuf.new_from_file(os.path.expanduser(wp))
                    k = max(w / pb.get_width(), h / pb.get_height())
                    c.scale(k, k)
                    Gdk.cairo_set_source_pixbuf(c, pb, (w / k - pb.get_width()) / 2, (h / k - pb.get_height()) / 2)
                    c.paint()
                    ok = True
                except GLib.Error:
                    pass
            if not ok:
                paint(c, w, h, hour_now(cfg))
            self.cache = (key, s)
        cr.set_source_surface(self.cache[1], 0, 0)
        cr.paint()

    def load_widgets(self):
        for b in self.boxes.values():
            while (c := b.get_first_child()):
                b.remove(c)
        for path in sorted(glob.glob(UI + "/widgets/*.py")):
            name = os.path.basename(path)[:-3]
            if name.startswith("_"):
                continue
            try:
                spec = importlib.util.spec_from_file_location("modus_widget_%s_%d" % (name, time.monotonic_ns()), path)
                m = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(m)
                child = m.build(self.shell)
            except Exception:  # noqa: BLE001  a broken widget must not break the desktop
                child = label("%s could not load:\n%s" % (name, traceback.format_exc().strip().splitlines()[-1]), "widget-error", wrap=True, width=36)
                m = None
            self.boxes.get(getattr(m, "position", "top-right"), self.boxes["top-right"]).append(child)

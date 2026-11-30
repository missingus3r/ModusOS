"""Draws the boot splash sprites."""
import cairo, sys, math
d = sys.argv[1]
def glow(n, size, stops):
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size); c = cairo.Context(s)
    g = cairo.RadialGradient(size/2, size/2, 0, size/2, size/2, size/2)
    for o, *col in stops: g.add_color_stop_rgba(o, *col)
    c.set_source(g); c.paint(); s.write_to_png(f"{d}/{n}.png")
glow("glow", 260, [(0,1,.83,.6,.5),(.35,1,.83,.6,.16),(1,1,.83,.6,0)])
glow("core", 84, [(0,1,.99,.96,1),(.28,1,.95,.86,1),(.55,1,.85,.63,.45),(1,1,.83,.6,0)])
glow("mote", 26, [(0,1,.97,.9,.9),(.4,1,.85,.63,.35),(1,1,.83,.6,0)])

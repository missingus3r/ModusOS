"""What this computer is and how busy it is. Reads /proc and /sys directly; nothing runs unless Settings is open."""
import glob
import os
import re
import time

from gi.repository import Gdk, GLib, Gtk

from core import bg, hbox, label, run_cmd, vbox


def read(p, d=""):
    try:
        with open(p) as f:
            return f.read().strip()
    except OSError:
        return d


def size(b):
    for u in ("B", "KB", "MB", "GB"):
        if b < 1000:
            return "%d %s" % (b, u) if u in ("B", "KB", "MB") else "%.1f GB" % b
        b /= 1000
    return "%.2f TB" % b


def cpu_times():
    f = [int(x) for x in read("/proc/stat").splitlines()[0].split()[1:9]]
    return sum(f), f[3] + f[4]


def memory():
    m = {k: int(v) * 1024 for k, v in re.findall(r"(\w+):\s+(\d+) kB", read("/proc/meminfo"))}
    return m["MemTotal"] - m["MemAvailable"], m["MemTotal"], m["SwapTotal"] - m["SwapFree"], m["SwapTotal"]


def disks():
    """Mounted drives a person cares about, the system first. -> [(name, used, total)]"""
    out, seen = [], set()
    for line in read("/proc/mounts").splitlines():
        dev, mp, fs = line.split()[:3]
        mp = mp.replace("\\040", " ")
        if mp == "/" and fs == "overlay":
            name = "Live session (in memory)"
        elif not dev.startswith("/dev/") or dev.startswith("/dev/loop") or mp.startswith(("/boot", "/run/live", "/.snapshots", "/snap")) or dev in seen:
            continue
        else:
            name = "Disk" if mp == "/" else os.path.basename(mp) or mp
        try:
            s = os.statvfs(mp)
        except OSError:
            continue
        seen.add(dev)
        total = s.f_blocks * s.f_frsize
        if total:
            out.append((name, total - s.f_bavail * s.f_frsize, total, mp == "/"))
    return [x[:3] for x in sorted(out, key=lambda x: not x[3])]


def temperature():
    best = None
    for h in glob.glob("/sys/class/hwmon/hwmon*"):
        if read(h + "/name") in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz"):
            for t in glob.glob(h + "/temp*_input"):
                v = int(read(t, "0") or 0) / 1000
                if 0 < v < 130:
                    best = max(best or 0, v)
    return best


def gpu():
    names = []
    for d in sorted(glob.glob("/sys/class/drm/card[0-9]/device")):
        drv = os.path.basename(os.path.realpath(d + "/driver"))
        vendor = {"0x8086": "Intel", "0x1002": "AMD", "0x10de": "NVIDIA", "0x1af4": "Virtual", "0x1234": "Virtual", "0x15ad": "VMware"}.get(read(d + "/vendor"), "")
        if drv == "virtio_gpu" or drv == "virtio_pci":
            vendor = "Virtual"
        names.append(("%s (%s)" % (vendor, drv)) if vendor else drv)
    return ", ".join(names) + (", drawing in software" if "MODUS_SOFTWARE" in os.environ else "")


def uptime():
    s = float(read("/proc/uptime", "0").split()[0])
    d, h, m = int(s // 86400), int(s % 86400 // 3600), int(s % 3600 // 60)
    return ", ".join(x for x in ("%d days" % d if d > 1 else "1 day" if d else "", "%d h" % h if h else "", "%d min" % m) if x)


def busiest(n=4):
    """Programs using most memory, children of the same name added up."""
    use = {}
    page = os.sysconf("SC_PAGE_SIZE")
    for p in glob.glob("/proc/[0-9]*"):
        st = read(p + "/statm").split()
        if len(st) > 2 and int(st[1]):
            name = read(p + "/comm")
            cmd = read(p + "/cmdline").replace("\0", " ")
            name = "Desktop" if "shell/main.py" in cmd else "Browser" if "modus-browser" in cmd or name.startswith("WebKit") else "Agent service" if "agentd.py" in cmd else name
            use[name] = use.get(name, 0) + (int(st[1]) - int(st[2])) * page
    return sorted(use.items(), key=lambda kv: -kv[1])[:n]


def facts():
    info = read("/proc/cpuinfo")
    m = re.search(r"model name\s*:\s*(.+)", info)
    model = re.sub(r"\((R|TM)\)|CPU|@.*|\d+th Gen|Processor", "", m.group(1) if m else "Unknown").split()
    cores = len(set(re.findall(r"core id\s*:\s*(\d+)", info))) or os.cpu_count()
    ip = re.search(r"\bsrc (\S+)", run_cmd("ip", "-4", "route", "get", "1.1.1.1")[1])
    mon = Gdk.Display.get_default().get_monitors().get_item(0)
    g, k = mon.get_geometry(), mon.get_scale()
    _, mem, _, _ = memory()
    return [("Processor", "%s, %d cores, %d threads" % (" ".join(model), cores, os.cpu_count())), ("Memory", size(mem)), ("Graphics", gpu()),
            ("Screen", "%d × %d, %.0f Hz" % (g.width * k, g.height * k, mon.get_refresh_rate() / 1000)),
            ("Computer name", os.uname().nodename), ("Network address", ip.group(1) if ip else "Not connected")]


class Meter(Gtk.Grid):
    """One measure: name, bar, value. Single hue; turns coral and says so when nearly full."""

    def __init__(self, name, warn=None):
        super().__init__(column_spacing=16, row_spacing=7, css_classes=["entry-row"])
        self.warn = warn
        self.name = label(name, "strong", hexpand=True, ellipsize=3)
        self.value = label("", "soft", xalign=1)
        self.bar = Gtk.ProgressBar(hexpand=True, css_classes=["meter"])
        self.attach(self.name, 0, 0, 1, 1)
        self.attach(self.value, 1, 0, 1, 1)
        self.attach(self.bar, 0, 1, 2, 1)

    def set(self, frac, text):
        frac = max(0, min(1, frac))
        hot = self.warn is not None and frac >= self.warn
        self.bar.set_fraction(frac)
        self.value.set_text(text + (", nearly full" if hot else ""))
        (self.add_css_class if hot else self.remove_css_class)("hot")


class SystemView(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.cpu, self.mem = Meter("Processor"), Meter("Memory", .92)
        self.disks = vbox(spacing=8)
        self.meters = {}
        for w in (self.cpu, self.mem, self.disks):
            self.append(w)
        self.facts = Gtk.Grid(column_spacing=28, row_spacing=9, css_classes=["entry-row"])
        self.append(self.facts)
        self.live, self.n = {}, 0
        bg(facts, self.fill)
        self.prev = cpu_times()
        self.src = None
        self.connect("map", lambda *_: self.start())
        self.connect("unmap", lambda *_: self.stop())

    def start(self):
        if not self.src:
            self.tick()
            self.src = GLib.timeout_add(1500, self.tick)

    def stop(self):
        if self.src:
            GLib.source_remove(self.src)
            self.src = None

    def fact(self, k, v=""):
        val = label(v, hexpand=True, wrap=True, width=52)
        val.set_selectable(True)
        self.facts.attach(label(k, "soft"), 0, self.n, 1, 1)
        self.facts.attach(val, 1, self.n, 1, 1)
        self.n += 1
        return val

    def fill(self, rows):
        for k, v in rows if isinstance(rows, list) else []:
            self.fact(k, v)
        for k in ("Running for", "Temperature", "Most memory"):
            self.live[k] = self.fact(k)
        self.slow()

    def slow(self):
        if self.live:
            t = temperature()
            self.live["Running for"].set_text(uptime())
            self.live["Temperature"].set_text("%.0f °C" % t if t else "No sensor")
            bg(busiest, lambda r: isinstance(r, list) and self.live["Most memory"].set_text(", ".join("%s %s" % (n, size(b)) for n, b in r)))

    def tick(self):
        now = cpu_times()
        dt, di = now[0] - self.prev[0], now[1] - self.prev[1]
        if dt > 0:
            f = 1 - di / dt
            self.cpu.set(f, "%d%%" % round(f * 100))
            self.prev = now
        used, total, su, st = memory()
        self.mem.set(used / total, "%s of %s" % (size(used), size(total)) + (", %s swapped" % size(su) if su > 1 << 20 else ""))
        rows = disks()
        for name, u, t in rows:
            if name not in self.meters:
                self.meters[name] = Meter(name, .9)
                self.disks.append(self.meters[name])
            self.meters[name].set(u / t, "%s free of %s" % (size(t - u), size(t)))
        for gone in set(self.meters) - {r[0] for r in rows}:
            self.disks.remove(self.meters.pop(gone))
        if int(time.monotonic()) % 6 < 2:
            self.slow()
        return True

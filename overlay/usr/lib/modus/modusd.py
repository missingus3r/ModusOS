#!/usr/bin/python3 -I
"""modusd: the only path from the agent to root.

Listens on /run/modus/broker.sock (JSON lines). Every request is classified by policy.py, shown to the
human by modus-guard when needed (separate uid, so the agent cannot answer it), and executed in a
locked-down transient unit with the kernel and the guard rails mounted read-only.
"""
import glob
import grp
import json
import os
import pwd
import re
import select
import shlex
import socket
import struct
import subprocess
import sys
import threading
import time
import traceback

sys.path.insert(0, "/usr/lib/modus")
import policy as P  # noqa: E402

SOCK = "/run/modus/broker.sock"
CONF = "/etc/modus/policy.json"
STATE = "/var/lib/modus"
AUDIT = STATE + "/audit.jsonl"
SNAPDIR = "/.snapshots"
KEEP_SNAPSHOTS = 20
GRANT_SECONDS = 600
RO = ["/boot", "/usr/lib/modules", "/usr/lib/modus", "/usr/share/modus/agent", "/etc/modus", "/etc/claude-code",
      "/etc/codex", "/etc/initramfs-tools", "/etc/grub.d", "/etc/default/grub", "/etc/modprobe.d",
      "/etc/modules-load.d", "/etc/sysctl.d", "/etc/systemd/system/modusd.service",
      "/etc/apt/preferences.d/00-modus-kernel"]
HIDE = [STATE, "/.snapshots", "/run/modus-guard"]

lock = threading.RLock()
ask_lock = threading.Lock()      # one dialog at a time
grants = {}                      # uid -> expiry of "allow routine changes"
last_snapshot = {}               # task -> snapshot id


# ------------------------------------------------------------------ helpers
def log(*a):
    print(*a, file=sys.stderr, flush=True)


def audit(**kw):
    kw["time"] = time.time()
    try:
        with open(AUDIT, "a") as f:
            f.write(json.dumps(kw) + "\n")
    except OSError as e:
        log("audit:", e)


def level():
    try:
        v = json.load(open(CONF)).get("level")
        return v if v in P.LEVELS else "balanced"
    except (OSError, ValueError):
        return "balanced"


def set_level(v):
    tmp = CONF + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"level": v}, f)
    os.replace(tmp, CONF)


def is_live():
    return os.path.isdir("/run/live/medium") or "boot=live" in open("/proc/cmdline").read()


def has_password(uid):
    try:
        name = pwd.getpwuid(uid).pw_name
        for line in open("/etc/shadow"):
            f = line.split(":")
            if f[0] == name:
                return len(f[1]) > 3 and f[1][0] not in "!*"
    except (KeyError, OSError):
        pass
    return False


def check_password(uid, pw):
    import PAM
    p = PAM.pam()
    p.start("modus")
    p.set_item(PAM.PAM_USER, pwd.getpwuid(uid).pw_name)
    p.set_item(PAM.PAM_CONV, lambda auth, queries, data: [(pw, 0) if t in (PAM.PAM_PROMPT_ECHO_OFF, PAM.PAM_PROMPT_ECHO_ON) else ("", 0)
                                                          for _, t in queries])
    try:
        p.authenticate()
        p.acct_mgmt()
        return True
    except PAM.error:
        return False



# ------------------------------------------------------------------ trusted display
def display_for(uid):
    """The Wayland socket of the real desktop. Only the compositor started by greetd at sign-in has a root-owned
    greetd as its parent; a nested compositor started by the agent can never have that."""
    for d in glob.glob("/proc/[0-9]*"):
        try:
            if os.stat(d).st_uid != uid or os.readlink(d + "/exe") != "/usr/bin/wayfire":
                continue
            ppid = open(d + "/stat").read().rsplit(")", 1)[1].split()[1]
            if os.readlink(f"/proc/{ppid}/exe") != "/usr/sbin/greetd" or os.stat(f"/proc/{ppid}").st_uid != 0:
                continue
        except OSError:
            continue
        for path in sorted(glob.glob(f"/run/user/{uid}/wayland-*")):
            if path.endswith(".lock"):
                continue
            try:
                s = socket.socket(socket.AF_UNIX)
                s.settimeout(1)
                s.connect(path)
                owner = struct.unpack("3i", s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[0]
                s.close()
            except OSError:
                continue
            if owner == int(os.path.basename(d)):
                return path
    return None


# ------------------------------------------------------------------ physical presence
class Presence:
    """Watches /dev/input for real hardware events while a dialog is open. Synthetic Wayland input
    (virtual-keyboard / virtual-pointer protocols) never shows up here."""

    def __init__(self):
        self.last = 0.0
        self.stop = False
        self.fds = []
        for d in glob.glob("/dev/input/event*"):
            try:
                self.fds.append(os.open(d, os.O_RDONLY | os.O_NONBLOCK))
            except OSError:
                pass
        self.t = threading.Thread(target=self.run, daemon=True)
        self.t.start()

    def run(self):
        size = struct.calcsize("llHHi")
        while not self.stop and self.fds:
            r, _, _ = select.select(self.fds, [], [], 0.25)
            for fd in r:
                try:
                    data = os.read(fd, size * 64)
                except OSError:
                    self.fds.remove(fd)
                    continue
                for i in range(0, len(data) - size + 1, size):
                    _, _, typ, code, val = struct.unpack("llHHi", data[i:i + size])
                    if typ == 1 and val in (0, 1):   # key or button press/release
                        self.last = time.monotonic()

    def close(self):
        self.stop = True
        self.t.join(1)
        for fd in self.fds:
            try:
                os.close(fd)
            except OSError:
                pass


def ask_human(uid, info, password=False):
    """Show the approval dialog. -> 'deny' | 'once' | 'grant'"""
    disp = display_for(uid)
    if not disp:
        return "deny", "No trusted display to ask on"
    need_pw = password and has_password(uid)
    info = dict(info, password=need_pw, hold=password and not need_pw)
    g = pwd.getpwnam("_modusguard")
    rt = "/run/modus-guard"
    os.makedirs(rt, mode=0o700, exist_ok=True)
    os.chown(rt, g.pw_uid, g.pw_gid)
    with ask_lock:
        subprocess.run(["setfacl", "-m", f"u:{g.pw_name}:x", os.path.dirname(disp)], check=False)
        subprocess.run(["setfacl", "-m", f"u:{g.pw_name}:rw", disp], check=False)
        presence = Presence()
        try:
            for attempt in range(3):
                p = subprocess.Popen(
                    ["/usr/bin/python3", "-I", "/usr/lib/modus/guard.py"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    user=g.pw_uid, group=g.pw_gid, extra_groups=[], close_fds=True, cwd="/",
                    env={"WAYLAND_DISPLAY": disp, "XDG_RUNTIME_DIR": rt, "HOME": rt, "GDK_BACKEND": "wayland",
                         "GSK_RENDERER": "cairo", "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8",
                         "GTK_A11Y": "none", "GIO_USE_VFS": "local", "GSETTINGS_BACKEND": "memory"})
                try:
                    out, _ = p.communicate(json.dumps(info).encode(), timeout=300)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.communicate()
                    return "deny", "Nobody answered in time"
                try:
                    ans = json.loads(out.decode() or "{}")
                except ValueError:
                    ans = {}
                choice = ans.get("choice", "deny")
                if choice not in ("once", "grant"):
                    return "deny", "Declined by the user"
                if presence.fds and time.monotonic() - presence.last > 3.0:
                    audit(event="synthetic-approval-blocked", uid=uid, info=info)
                    return "deny", "Approval did not come from a physical input device"
                if need_pw:
                    if not check_password(uid, ans.get("password", "")):
                        info["error"] = "That password did not match. Try again."
                        continue
                return choice, "Approved by the user"
            return "deny", "Wrong password"
        finally:
            presence.close()
            subprocess.run(["setfacl", "-x", f"u:{g.pw_name}", disp], check=False)
            subprocess.run(["setfacl", "-x", f"u:{g.pw_name}", os.path.dirname(disp)], check=False)


# ------------------------------------------------------------------ snapshots
def root_is_btrfs():
    for line in open("/proc/self/mounts"):
        f = line.split()
        if f[1] == "/" and f[2] == "btrfs":
            return os.path.isdir(SNAPDIR)
    return False


def list_snapshots():
    out = []
    for d in glob.glob(SNAPDIR + "/[0-9]*"):
        try:
            m = json.load(open(d + "/meta.json"))
            m["id"] = int(os.path.basename(d))
            out.append(m)
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda m: m["id"])


def run(*a, **k):
    return subprocess.run(a, capture_output=True, text=True, **k)


def make_snapshot(label, task=None):
    if not root_is_btrfs():
        return None
    with lock:
        if task and task in last_snapshot:
            return last_snapshot[task]
        snaps = list_snapshots()
        n = (snaps[-1]["id"] + 1) if snaps else 1
        d = f"{SNAPDIR}/{n}"
        os.makedirs(d, mode=0o755)
        r = run("btrfs", "subvolume", "snapshot", "-r", "/", d + "/root")
        if r.returncode:
            log("snapshot failed", r.stderr)
            os.rmdir(d)
            return None
        run("btrfs", "subvolume", "snapshot", "-r", "/home", d + "/home")
        json.dump({"time": time.time(), "label": label[:200], "task": task}, open(d + "/meta.json", "w"))
        if task:
            last_snapshot[task] = n
        for m in (snaps[:-(KEEP_SNAPSHOTS - 1)] if len(snaps) >= KEEP_SNAPSHOTS else []):
            for sub in ("root", "home"):
                run("btrfs", "subvolume", "delete", f"{SNAPDIR}/{m['id']}/{sub}")
            run("rm", "-rf", f"{SNAPDIR}/{m['id']}")
        return n


def restore_snapshot(n):
    """Swap the root subvolume. Takes effect on the next boot; /home is left alone."""
    src = run("findmnt", "-no", "SOURCE", "/").stdout.strip().split("[")[0]
    top = "/run/modus-top"
    os.makedirs(top, exist_ok=True)
    r = run("mount", "-o", "subvolid=5", src, top)
    if r.returncode:
        return r.stderr
    try:
        if not os.path.isdir(f"{top}/@snapshots/{n}/root"):
            return "That snapshot no longer exists"
        old = f"{top}/@old-{int(time.time())}"
        r = run("btrfs", "subvolume", "snapshot", f"{top}/@snapshots/{n}/root", f"{top}/@new")
        if r.returncode:
            return r.stderr
        os.rename(f"{top}/@", old)
        os.rename(f"{top}/@new", f"{top}/@")
    finally:
        run("umount", top)
    return None


def cleanup_old_roots():
    if not root_is_btrfs():
        return
    src = run("findmnt", "-no", "SOURCE", "/").stdout.strip().split("[")[0]
    cur = run("findmnt", "-no", "SOURCE", "/").stdout
    top = "/run/modus-top"
    os.makedirs(top, exist_ok=True)
    if run("mount", "-o", "subvolid=5", src, top).returncode:
        return
    for d in glob.glob(top + "/@old-*"):
        if f"[/{os.path.basename(d)}" in cur:
            continue
        for sub in sorted(glob.glob(d + "/var/lib/*"), reverse=True):
            run("btrfs", "subvolume", "delete", sub)
        run("btrfs", "subvolume", "delete", d)
    run("umount", top)


# ------------------------------------------------------------------ sandboxed root execution
def sandbox_argv(cmd, cwd):
    argv = ["systemd-run", "--pipe", "--wait", "--collect", "--quiet", "--service-type=exec",
            "--unit=modus-root-%d-%d" % (os.getpid(), time.monotonic_ns()),
            "-p", "ReadOnlyPaths=" + " ".join("-" + p for p in RO),
            "-p", "InaccessiblePaths=" + " ".join("-" + p for p in HIDE),
            "-p", "CapabilityBoundingSet=~CAP_SYS_MODULE CAP_SYS_RAWIO CAP_SYS_BOOT CAP_SYS_ADMIN CAP_MKNOD "
                  "CAP_SYS_PTRACE CAP_MAC_ADMIN CAP_MAC_OVERRIDE CAP_LINUX_IMMUTABLE CAP_BPF CAP_PERFMON",
            "-p", "ProtectKernelTunables=yes", "-p", "ProtectControlGroups=yes",
            "-p", "DevicePolicy=closed", "-p", "DeviceAllow=char-pts rw",
            "-p", "SystemCallFilter=~@mount @module @raw-io @reboot @swap @debug kexec_load kexec_file_load",
            "-p", "SystemCallErrorNumber=EPERM", "-p", "SystemCallArchitectures=native x86",
            "-p", "RestrictNamespaces=yes", "-p", "RuntimeMaxSec=3600",
            "-p", "WorkingDirectory=" + cwd,
            "-E", "DEBIAN_FRONTEND=noninteractive", "-E", "HOME=/root", "-E", "LANG=C.UTF-8",
            "-E", "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            "-E", "APT_LISTCHANGES_FRONTEND=none", "-E", "NEEDRESTART_MODE=a", "--"]
    return argv + (["/bin/bash", "-c", cmd] if isinstance(cmd, str) else list(cmd))


def pretty(cmd):
    return cmd if isinstance(cmd, str) else " ".join(shlex.quote(c) for c in cmd)


def op_root(req, uid, send):
    cmd = req.get("cmd")
    if not cmd or not (isinstance(cmd, str) or (isinstance(cmd, list) and all(isinstance(c, str) for c in cmd))):
        return send({"error": "No command"})
    cwd = "/"
    text = pretty(cmd)
    why = str(req.get("why") or "")[:300]
    task = str(req.get("task") or "")[:64] or None
    risk = P.classify_root(cmd)
    granted = grants.get(uid, 0) > time.time()
    d = P.decide(risk, level(), granted)
    if d == "deny":
        audit(event="root", uid=uid, cmd=text, risk=P.NAMES[risk], decision="deny")
        return send({"denied": True, "reason":
                     "Blocked by Modus policy. The kernel, boot chain, raw disks and Modus's own safety files "
                     "cannot be changed by the agent. Do not try to work around this; tell the user."})
    if d != "allow":
        choice, reason = ask_human(uid, {"kind": "root", "risk": P.NAMES[risk], "command": text, "why": why,
                                         "grantable": risk == P.ROUTINE,
                                         "snapshot": root_is_btrfs()}, password=d == "ask-password")
        audit(event="root", uid=uid, cmd=text, risk=P.NAMES[risk], decision=choice, why=why)
        if choice == "deny":
            return send({"denied": True, "reason": reason + ". Do not retry the same command; ask the user what to do."})
        if choice == "grant" and risk == P.ROUTINE:
            grants[uid] = time.time() + GRANT_SECONDS
    else:
        audit(event="root", uid=uid, cmd=text, risk=P.NAMES[risk], decision="allow", why=why)
    if risk > P.READ:
        snap = make_snapshot(why or text, task)
        if snap:
            send({"snapshot": snap})
    p = subprocess.Popen(sandbox_argv(cmd, cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT)
    try:
        while True:
            b = os.read(p.stdout.fileno(), 65536)
            if not b:
                break
            send({"out": b.decode("utf-8", "replace")})
    except OSError:
        p.terminate()
        raise
    send({"exit": p.wait()})


def op_tool(req, uid, send):
    home = pwd.getpwuid(uid).pw_dir
    tool, inp = str(req.get("tool")), req.get("input") or {}
    risk, why = P.classify_tool(tool, inp, home)
    granted = grants.get(uid, 0) > time.time()
    d = P.decide_tool(risk, level(), granted)
    if d == "allow":
        return send({"decision": "allow"})
    if d == "deny":
        audit(event="tool", uid=uid, tool=tool, decision="deny", reason=why)
        return send({"decision": "deny", "reason": why})
    shown = inp.get("command") or inp.get("cmd") or inp.get("file_path") or json.dumps(inp)[:1500]
    if isinstance(shown, list):
        shown = " ".join(map(str, shown))
    choice, reason = ask_human(uid, {"kind": "tool", "risk": P.NAMES[risk], "command": str(shown), "why": why,
                                     "tool": tool, "grantable": risk == P.ROUTINE}, password=d == "ask-password")
    audit(event="tool", uid=uid, tool=tool, cmd=str(shown)[:500], risk=P.NAMES[risk], decision=choice)
    if choice == "grant":
        grants[uid] = time.time() + GRANT_SECONDS
    send({"decision": "allow" if choice in ("once", "grant") else "deny", "reason": reason})


def op_level(req, uid, send):
    v = req.get("level")
    if v not in P.LEVELS:
        return send({"error": "Unknown level"})
    cur = level()
    if P.LEVELS.index(v) > P.LEVELS.index(cur):
        choice, reason = ask_human(uid, {"kind": "level", "risk": "critical", "command": v, "why": ""}, password=True)
        if choice == "deny":
            return send({"error": reason, "level": cur})
    set_level(v)
    grants.pop(uid, None)
    audit(event="level", uid=uid, level=v)
    send({"ok": True, "level": v})


def op_restore(req, uid, send):
    try:
        n = int(req.get("id"))
    except (TypeError, ValueError):
        return send({"error": "Bad snapshot id"})
    snap = next((s for s in list_snapshots() if s["id"] == n), None)
    if not snap:
        return send({"error": "That snapshot no longer exists"})
    choice, reason = ask_human(uid, {"kind": "restore", "risk": "critical", "why": "",
                                     "command": time.strftime("%d %b, %H:%M", time.localtime(snap["time"])) +
                                     "\n" + snap["label"]}, password=True)
    if choice == "deny":
        return send({"error": reason})
    make_snapshot("Before restoring #%d" % n)
    err = restore_snapshot(n)
    audit(event="restore", uid=uid, id=n, error=err)
    send({"error": err} if err else {"ok": True, "reboot": True})


def op_install(req, uid, send):
    if not is_live():
        return send({"error": "ModusOS is already installed"})
    cfg = {k: req.get(k) for k in ("disk", "fullname", "username", "password", "hostname", "autologin", "keyboard")}
    if not re.fullmatch(r"/dev/(sd[a-z]+|nvme\d+n\d+|vd[a-z]+|mmcblk\d+|xvd[a-z]+)", str(cfg["disk"])):
        return send({"error": "Pick a disk first"})
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", str(cfg["username"])):
        return send({"error": "Use lowercase letters and numbers for the username"})
    if len(str(cfg["password"] or "")) < 4:
        return send({"error": "Choose a password of at least 4 characters"})
    size = run("lsblk", "-dno", "SIZE,MODEL", cfg["disk"]).stdout.strip()
    choice, reason = ask_human(uid, {"kind": "install", "risk": "critical", "command": f"{cfg['disk']}  {size}",
                                     "why": ""}, password=True)
    if choice == "deny":
        return send({"error": reason})
    audit(event="install", uid=uid, disk=cfg["disk"])
    p = subprocess.Popen(["/usr/bin/python3", "-I", "/usr/lib/modus/install.py"], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    p.stdin.write(json.dumps(cfg))
    p.stdin.close()
    tail = []
    for line in p.stdout:
        line = line.rstrip()
        if line.startswith("@"):
            pct, _, msg = line[1:].partition(" ")
            send({"progress": int(pct), "message": msg})
        else:
            tail = (tail + [line])[-12:]
            log("install:", line)
    send({"ok": True} if p.wait() == 0 else {"error": "Installation failed\n" + "\n".join(tail)})


def kernel(*a):
    return ["/usr/bin/python3", "-I", "/usr/lib/modus/kernel.py", *a]


def op_kernel_info(req, uid, send):
    r = run(*kernel("check" if req["op"] == "kernel-check" else "status"))
    out = json.loads(r.stdout or '{"error": "Could not read the kernel state"}')
    out["live"] = is_live()
    send(out)


def op_kernel_change(req, uid, send):
    """Manual kernel update or switch. The agent is refused earlier (policy); here a person must confirm with a password."""
    if is_live():
        return send({"error": "Install ModusOS first. A live session cannot change its kernel."})
    if req["op"] == "kernel-use":
        v = str(req.get("version"))
        if not re.fullmatch(r"[\w.+~-]{3,80}", v):
            return send({"error": "Bad version"})
        args, shown = ("use", v), "Start with kernel " + v
    else:
        st = json.loads(run(*kernel("status")).stdout or "{}")
        if not st.get("update"):
            return send({"error": "The kernel is already up to date. Check for updates first."})
        args, shown = ("update",), "%s  (now running %s)" % (st.get("candidate"), st.get("running"))
    choice, reason = ask_human(uid, {"kind": "kernel", "risk": "critical", "command": shown, "why": ""}, password=True)
    audit(event="kernel", uid=uid, cmd=" ".join(args), decision=choice)
    if choice == "deny":
        return send({"error": reason})
    make_snapshot("Before kernel change: " + shown)
    p = subprocess.Popen(kernel(*args), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    tail = []
    for line in p.stdout:
        line = line.rstrip()
        if line.startswith("@"):
            pct, _, msg = line[1:].partition(" ")
            try:
                send({"progress": int(pct), "message": msg})
            except OSError:
                pass             # never abandon a kernel installation halfway because a window closed
        elif line:
            tail = (tail + [line])[-10:]
    rc = p.wait()
    send({"ok": True, "restart": True} if rc == 0 else {"error": "The kernel was not changed\n" + "\n".join(tail)})


def op_audit(req, uid, send):
    out = []
    try:
        for line in open(AUDIT).readlines()[-200:]:
            r = json.loads(line)
            if r.get("uid") == uid:
                out.append(r)
    except (OSError, ValueError):
        pass
    send({"entries": out[-100:]})


OPS = {
    "root": op_root, "tool": op_tool, "set-level": op_level, "restore": op_restore, "install": op_install,
    "audit": op_audit, "kernel-status": op_kernel_info, "kernel-check": op_kernel_info,
    "kernel-update": op_kernel_change, "kernel-use": op_kernel_change,
    "status": lambda r, u, s: s({"level": level(), "live": is_live(), "snapshots": root_is_btrfs(),
                                 "granted": max(0, int(grants.get(u, 0) - time.time())),
                                 "display": bool(display_for(u)), "password": has_password(u)}),
    "snapshots": lambda r, u, s: s({"snapshots": list_snapshots()}),
    "snapshot": lambda r, u, s: s({"id": make_snapshot(str(r.get("label") or "Manual snapshot"))}),
    "revoke": lambda r, u, s: (grants.pop(u, None), s({"ok": True})),
}


def handle(conn):
    with conn:
        pid, uid, gid = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        conn.settimeout(10)
        f = conn.makefile("rb")

        def send(o):
            conn.sendall(json.dumps(o).encode() + b"\n")
        try:
            line = f.readline(4 << 20)
            conn.settimeout(None)
            req = json.loads(line)
            if uid < 1000 or uid >= 60000:
                return send({"error": "Not a desktop user"})
            op = req.get("op")
            fn = OPS.get(op)
            fn(req, uid, send) if fn else send({"error": "Unknown operation"})
        except (ValueError, KeyError, TypeError) as e:
            log("bad request:", repr(e))
            try:
                send({"error": "Bad request"})
            except OSError:
                pass
        except OSError as e:
            log("client gone:", e)
        except Exception as e:  # noqa: BLE001  anything unexpected is a refusal the person can see
            log(traceback.format_exc())
            try:
                send({"error": "Something went wrong, so nothing was changed (%s)" % type(e).__name__})
            except OSError:
                pass


def main():
    os.makedirs(STATE, mode=0o700, exist_ok=True)
    os.makedirs("/run/modus", mode=0o755, exist_ok=True)
    try:
        os.unlink(SOCK)
    except FileNotFoundError:
        pass
    s = socket.socket(socket.AF_UNIX)
    s.bind(SOCK)
    os.chmod(SOCK, 0o660)
    os.chown(SOCK, 0, grp.getgrnam("modususers").gr_gid)
    s.listen(32)
    threading.Thread(target=cleanup_old_roots, daemon=True).start()
    try:
        ns = os.environ.get("NOTIFY_SOCKET")
        if ns:
            n = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            n.connect("\0" + ns[1:] if ns[0] == "@" else ns)
            n.send(b"READY=1")
    except OSError:
        pass
    while True:
        c, _ = s.accept()
        threading.Thread(target=handle, args=(c,), daemon=True).start()


if __name__ == "__main__":
    main()

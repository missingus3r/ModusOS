#!/usr/bin/python3 -I
"""Manual kernel updates. Only modusd runs this, only after the person confirms with their password.
  kernel.py status            JSON
  kernel.py check             refresh the package index, then JSON
  kernel.py update            install Debian's signed kernel; '@<percent> <message>' progress
  kernel.py use <version>     boot this installed kernel by default
"""
import glob
import json
import os
import re
import subprocess
import sys

EMPTY = "/run/modus/empty"
os.makedirs(EMPTY, exist_ok=True)
APT = ["-o", "Dir::Etc::PreferencesParts=" + EMPTY, "-o", "Dir::Etc::Preferences=/dev/null", "-o", "Dpkg::Use-Pty=0"]
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "DEBIAN_FRONTEND": "noninteractive", "HOME": "/root"}


def run(*a, check=False):
    r = subprocess.run(a, capture_output=True, text=True, env=ENV)
    if check and r.returncode:
        print((r.stdout + r.stderr)[-1500:], flush=True)
        sys.exit(1)
    return r.stdout.strip()


def say(p, m):
    print("@%d %s" % (p, m), flush=True)


def installed():
    vs = [os.path.basename(p)[8:] for p in glob.glob("/boot/vmlinuz-*")]
    return sorted(vs, key=lambda v: [int(x) if x.isdigit() else 0 for x in re.split(r"[^0-9]+", v)])


def default():
    m = re.search(r"saved_entry=.*gnulinux-(.+?)-advanced-", run("grub-editenv", "/boot/grub/grubenv", "list"))
    vs = installed()
    return m.group(1) if m and m.group(1) in vs else (vs[-1] if vs else "")


def status():
    pol = run("apt-cache", *APT, "policy", "linux-image-amd64")
    inst = re.search(r"Installed: (\S+)", pol)
    cand = re.search(r"Candidate: (\S+)", pol)
    inst, cand = inst and inst.group(1), cand and cand.group(1)
    newer = bool(cand and inst and cand != "(none)" and
                 subprocess.run(["dpkg", "--compare-versions", cand, "gt", inst], env=ENV).returncode == 0)
    run_ = os.uname().release
    vs = installed()
    return {"running": run_, "installed": vs, "default": default(), "package": inst, "candidate": cand, "update": newer,
            "restart": bool(vs) and default() != run_}


def check():
    r = subprocess.run(["apt-get", *APT, "update"], capture_output=True, text=True, env=ENV)
    if r.returncode or "Failed to fetch" in r.stderr:
        return {"error": "Could not reach the Debian servers. Check the connection and try again."}
    return status()


def held():
    out = run("dpkg-query", "-W", "-f", "${Package} ${Status}\n", "linux-image-*", "grub-*", "shim-*")
    return [x.split()[0] for x in out.splitlines() if x.endswith(" installed")]


def update():
    say(3, "Checking for updates")
    run("apt-get", *APT, "update", check=True)
    if not status()["update"]:
        say(100, "The kernel is already up to date")
        return
    run_ = os.uname().release
    say(10, "Downloading the kernel")
    run("apt-get", *APT, "install", "-y", "--download-only", "--no-install-recommends", "--allow-change-held-packages", "linux-image-amd64", check=True)
    say(50, "Installing the kernel")
    try:
        run("apt-get", *APT, "install", "-y", "--no-install-recommends", "--allow-change-held-packages", "linux-image-amd64", check=True)
    finally:
        run("apt-mark", "hold", *held())
    say(80, "Preparing startup")
    vs = installed()
    new = vs[-1]
    if not os.path.exists("/boot/initrd.img-" + new) or os.path.getsize("/boot/initrd.img-" + new) < 1 << 20:
        run("mkinitramfs", "-o", "/boot/initrd.img-" + new, new, check=True)
    # keep the new kernel and the one that is running now; drop anything older
    for v in vs:
        if v not in (new, run_):
            run("apt-get", *APT, "purge", "-y", "--allow-change-held-packages", "linux-image-" + v)
    run("grub-editenv", "/boot/grub/grubenv", "unset", "saved_entry")
    run("grub-mkconfig", "-o", "/boot/grub/grub.cfg", check=True)
    run("sync")
    say(100, "Kernel %s is installed" % new)


def use(v):
    if v not in installed():
        print("That kernel is not installed")
        sys.exit(1)
    cfg = open("/boot/grub/grub.cfg").read()
    sub = re.search(r"submenu .*?'(gnulinux-advanced-[^']+)'", cfg)
    ent = re.search(r"'(gnulinux-%s-advanced-[^']+)'" % re.escape(v), cfg)
    if not ent:
        print("That kernel is not in the startup menu")
        sys.exit(1)
    run("grub-editenv", "/boot/grub/grubenv", "set", "saved_entry=" + (sub.group(1) + ">" if sub else "") + ent.group(1), check=True)
    say(100, "Kernel %s starts next time" % v)


a = sys.argv[1:]
if a[:1] == ["status"]:
    print(json.dumps(status()))
elif a[:1] == ["check"]:
    print(json.dumps(check()))
elif a[:1] == ["update"]:
    update()
elif a[:1] == ["use"] and len(a) == 2:
    use(a[1])
else:
    sys.exit(2)

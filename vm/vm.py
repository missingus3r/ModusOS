#!/usr/bin/env python3
"""Test VM driver: boots the ISO or a disk under QEMU/KVM and drives it over QMP and a serial root shell.
  vm.py start [--iso F] [--disk F] [--uefi] [--direct] [--net none] [--gl]
  vm.py shot FILE | key KEYS... | type TEXT | click X Y | sh CMD | stop"""
import json, os, shutil, socket, subprocess, sys, time, re
HERE = os.path.dirname(os.path.abspath(__file__)); OUT = os.path.join(HERE, "../out")
RUN = os.environ.get("MODUS_VM_RUN", os.path.expanduser("~/.cache/modusos-vm")); os.makedirs(RUN, exist_ok=True)
QMP, SER = RUN + "/qmp", RUN + "/ser"
W, H = 1280, 800


def qmp(*cmds):
    s = socket.socket(socket.AF_UNIX); s.connect(QMP); f = s.makefile("rw")
    f.readline(); res = []
    for c, a in (("qmp_capabilities", None),) + cmds:
        f.write(json.dumps({"execute": c, **({"arguments": a} if a else {})}) + "\n"); f.flush()
        while True:
            r = json.loads(f.readline())
            if "return" in r or "error" in r: break
        if "error" in r: print(r["error"], file=sys.stderr)
        res.append(r)
    return res[1:]


def start(a):
    iso = a[a.index("--iso") + 1] if "--iso" in a else None
    disk = a[a.index("--disk") + 1] if "--disk" in a else None
    cmd = ["qemu-system-x86_64", "-enable-kvm", "-cpu", "host,model-id=Virtual CPU", "-smp", "4", "-m", "4096", "-machine", "q35", "-display", "none",
           "-qmp", f"unix:{QMP},server,nowait", "-serial", f"unix:{SER},server,nowait", "-device", "virtio-keyboard-pci", "-device", "virtio-tablet-pci",
           "-vga", "none", "-device", f"virtio-vga,xres={W},yres={H}", "-daemonize", "-pidfile", RUN + "/pid"]
    if "--gl" in a:
        i = cmd.index("-display"); cmd[i + 1] = "egl-headless"
        cmd[cmd.index(f"virtio-vga,xres={W},yres={H}")] = f"virtio-vga-gl,xres={W},yres={H}"
    if "--net" not in a: cmd += ["-nic", "user,model=virtio-net-pci"]
    else: cmd += ["-nic", "none"]
    if "--direct" in a or "--share" in a:
        cmd += ["-virtfs", f"local,path={HERE}/..,mount_tag=dev,security_model=none,readonly=on"]
    if iso: cmd += ["-drive", f"file={iso},media=cdrom,readonly=on"]
    if disk: cmd += ["-drive", f"file={disk},if=virtio"]
    if "--uefi" in a:
        v = RUN + "/vars.fd"
        if not os.path.exists(v): subprocess.run(["cp", "/usr/share/OVMF/OVMF_VARS_4M.ms.fd" if "--sb" in a else "/usr/share/OVMF/OVMF_VARS_4M.fd", v])
        code = "/usr/share/OVMF/OVMF_CODE_4M.ms.fd" if "--sb" in a else "/usr/share/OVMF/OVMF_CODE_4M.fd"
        cmd += ["-drive", f"if=pflash,format=raw,readonly=on,file={code}", "-drive", f"if=pflash,format=raw,file={v}"]
        if "--sb" in a: cmd += ["-machine", "q35,smm=on", "-global", "driver=cfi.pflash01,property=secure,value=on"]
    if "--direct" in a:
        cmd += ["-kernel", OUT + "/vmlinuz", "-initrd", OUT + "/initrd", "-append",
                "boot=live components live-media-path=/live quiet splash loglevel=3 vt.global_cursor_default=0 systemd.debug_shell=ttyS0 " + (a[a.index("--append") + 1] if "--append" in a else "")]
    subprocess.run(cmd, check=True)


def shot(path):
    qmp(("screendump", {"filename": RUN + "/s.png", "format": "png"}))
    shutil.move(RUN + "/s.png", path)


def keys(ks):
    for k in ks:
        qmp(("send-key", {"keys": [{"type": "qcode", "data": x} for x in k.split("-")], "hold-time": 40})); time.sleep(.08)


M = {" ": "spc", "-": "minus", "=": "equal", "/": "slash", ".": "dot", ",": "comma", "'": "apostrophe", ";": "semicolon", "\n": "ret", "\\": "backslash", "[": "bracket_left", "]": "bracket_right", "`": "grave_accent"}
S = {"!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6", "&": "7", "*": "8", "(": "9", ")": "0", "_": "minus", "+": "equal", ":": "semicolon", '"': "apostrophe", "?": "slash", "<": "comma", ">": "dot", "|": "backslash", "~": "grave_accent"}


def typ(t):
    for c in t:
        keys(["shift-" + S[c] if c in S else "shift-" + c.lower() if c.isupper() else M.get(c, c)])


def click(x, y, hold=.06, button="left"):
    pos = [{"type": "abs", "data": {"axis": "x", "value": int(x * 32767 / W)}}, {"type": "abs", "data": {"axis": "y", "value": int(y * 32767 / H)}}]
    pre = [{"type": "abs", "data": {"axis": "x", "value": int((x + 9) * 32767 / W)}}, {"type": "abs", "data": {"axis": "y", "value": int((y + 9) * 32767 / H)}}]
    qmp(("input-send-event", {"events": pre})); time.sleep(.1)
    qmp(("input-send-event", {"events": pos})); time.sleep(.25)
    qmp(("input-send-event", {"events": [{"type": "btn", "data": {"button": button, "down": True}}]})); time.sleep(hold)
    qmp(("input-send-event", {"events": [{"type": "btn", "data": {"button": button, "down": False}}]}))


def sh(cmd, timeout=60):
    s = socket.socket(socket.AF_UNIX); s.connect(SER); s.settimeout(1)
    s.sendall(b"\x03\n"); time.sleep(.2)
    try:
        while s.recv(65536): pass
    except TimeoutError: pass
    tag = "E%d" % (time.time() * 1000 % 1e9)
    s.sendall(("stty -echo cols 400; { %s\n} 2>&1 </dev/null; echo %s''X$?\n" % (cmd, tag)).encode())
    buf, t0 = "", time.time()
    while time.time() - t0 < timeout:
        try: buf += s.recv(65536).decode("utf-8", "replace")
        except TimeoutError: continue
        m = re.search(tag + r"X(\d+)", buf)
        if m:
            out = buf[:m.start()].replace("\r", "")
            return re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07", "", out), int(m.group(1))
    return buf + "\n[timeout]", 1


if __name__ == "__main__":
    c, a = sys.argv[1], sys.argv[2:]
    if c == "start": start(a)
    elif c == "shot": shot(a[0])
    elif c == "key": keys(a)
    elif c == "type": typ(" ".join(a))
    elif c == "click": click(float(a[0]), float(a[1]), float(a[2]) if len(a) > 2 else .06)
    elif c == "sh": o, r = sh(" ".join(a), 300); print(o.strip()); sys.exit(r)
    elif c == "stop":
        try: qmp(("quit", None))
        except OSError as e: print(e)


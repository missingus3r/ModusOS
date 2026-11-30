#!/usr/bin/python3 -I
"""Installs the running live system to a disk. Started by modusd after a human approved the erase.
Reads a JSON config on stdin; prints '@<percent> <message>' for progress."""
import glob
import json
import os
import re
import subprocess
import sys
import time

T = "/run/modus-target"
cfg = json.load(sys.stdin)
disk = cfg["disk"]
part = disk + ("p" if disk[-1].isdigit() else "")


def say(p, m):
    print("@%d %s" % (p, m), flush=True)


def run(*a, check=True, **k):
    r = subprocess.run(a, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **k)
    if r.returncode:
        print("$", " ".join(a), flush=True)
        print(r.stdout[-1500:], flush=True)
        if check:
            sys.exit(1)
    return r.stdout


def chroot(*a, **k):
    return run("chroot", T, *a, env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "DEBIAN_FRONTEND": "noninteractive"}, **k)


def write(p, s, mode=0o644):
    os.makedirs(os.path.dirname(T + p), exist_ok=True)
    with open(T + p, "w") as f:
        f.write(s)
    os.chmod(T + p, mode)


def main():
    say(1, "Preparing the disk")
    for m in reversed([x.split()[1] for x in open("/proc/mounts") if x.split()[0].startswith(disk)]):
        run("umount", "-l", m, check=False)
    run("wipefs", "-af", disk)
    run("sgdisk", "--zap-all", disk)
    run("sgdisk", "-n1:0:+1M", "-t1:ef02", "-n2:0:+512M", "-t2:ef00", "-n3:0:0", "-t3:8304", "-c2:EFI", "-c3:modus", disk)
    run("partprobe", disk, check=False)
    run("udevadm", "settle")
    for _ in range(50):
        if os.path.exists(part + "3"):
            break
        time.sleep(.1)
    say(4, "Creating file systems")
    run("mkfs.vfat", "-F32", "-n", "EFI", part + "2")
    run("mkfs.btrfs", "-f", "-L", "modus", part + "3")
    os.makedirs(T, exist_ok=True)
    run("mount", part + "3", T)
    for s in ("@", "@home", "@snapshots"):
        run("btrfs", "subvolume", "create", T + "/" + s)
    run("umount", T)
    opts = "compress=zstd:1,noatime"
    run("mount", "-o", opts + ",subvol=@", part + "3", T)
    for d, s in (("home", "@home"), (".snapshots", "@snapshots")):
        os.makedirs(f"{T}/{d}", exist_ok=True)
        run("mount", "-o", f"{opts},subvol={s}", part + "3", f"{T}/{d}")
    os.makedirs(T + "/boot/efi", exist_ok=True)
    run("mount", part + "2", T + "/boot/efi")

    say(8, "Copying the system")
    for src in sorted(glob.glob("/run/live/rootfs/*")):
        p = subprocess.Popen(["rsync", "-aHAX", "--numeric-ids", "--info=progress2", "--no-inc-recursive", src + "/", T + "/"],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        buf, last = b"", -1
        while chunk := p.stdout.read1(4096):
            buf = (buf + chunk)[-400:]
            m = re.findall(rb"(\d+)%", buf)
            if m and int(m[-1]) != last:
                last = int(m[-1])
                say(8 + last * 62 // 100, "Copying the system")
        if p.wait():
            print(buf.decode("utf-8", "replace"))
            sys.exit(1)

    say(72, "Setting up your account")
    uuid = run("blkid", "-s", "UUID", "-o", "value", part + "3").strip()
    efi = run("blkid", "-s", "UUID", "-o", "value", part + "2").strip()
    write("/etc/fstab", f"""UUID={uuid} / btrfs {opts},subvol=@ 0 0
UUID={uuid} /home btrfs {opts},subvol=@home,nosuid,nodev 0 0
UUID={uuid} /.snapshots btrfs {opts},subvol=@snapshots,nosuid,nodev 0 0
UUID={efi} /boot/efi vfat umask=0077 0 1
""")
    host = re.sub(r"[^a-zA-Z0-9-]", "", cfg.get("hostname") or "modus") or "modus"
    write("/etc/hostname", host + "\n")
    write("/etc/hosts", f"127.0.0.1 localhost\n127.0.1.1 {host}\n::1 localhost ip6-localhost ip6-loopback\n")
    write("/etc/machine-id", "")
    for d in ("dev", "proc", "sys"):
        run("mount", "--rbind", "/" + d, f"{T}/{d}")
        run("mount", "--make-rslave", f"{T}/{d}")
    chroot("userdel", "-rf", "modus", check=False)
    user = cfg["username"]
    full = re.sub(r"[:,\n]", " ", cfg.get("fullname") or user)
    chroot("useradd", "-m", "-u", "1000", "-s", "/bin/bash", "-c", full, "-G", "modususers,sudo,video,audio,netdev,plugdev,render", user)
    chroot("chpasswd", input=f"{user}:{cfg['password']}\n")
    write("/etc/greetd/config.toml", '[terminal]\nvt = 1\n[default_session]\ncommand = "/usr/lib/modus/greeter.sh"\nuser = "_greetd"\n'
          + (f'[initial_session]\ncommand = "modus-session"\nuser = "{user}"\n' if cfg.get("autologin") else ""))
    m = re.match(r"(\w+)(?:\((\w+)\))?$", cfg.get("keyboard") or "us")
    lay, var = (m.group(1), m.group(2) or "") if m else ("us", "")
    write("/etc/modus/keyboard", f"{lay} {var}\n")
    write("/etc/systemd/system/greetd.service.d/keyboard.conf", f"[Service]\nEnvironment=XKB_DEFAULT_LAYOUT={lay} XKB_DEFAULT_VARIANT={var}\n")

    say(78, "Preparing startup")
    chroot("dpkg", "--purge", "live-boot", "live-boot-initramfs-tools", check=False)
    write("/etc/default/grub", 'GRUB_DEFAULT=saved\nGRUB_TIMEOUT=0\nGRUB_TIMEOUT_STYLE=hidden\nGRUB_DISTRIBUTOR="ModusOS"\nGRUB_DISABLE_OS_PROBER=true\n'
          'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash loglevel=3 vt.global_cursor_default=0 systemd.show_status=false udev.log_level=3"\nGRUB_CMDLINE_LINUX=""\n'
          'GRUB_GFXPAYLOAD_LINUX=keep\n')
    for v in sorted(os.path.basename(p)[8:] for p in glob.glob(T + "/boot/vmlinuz-*")):
        chroot("mkinitramfs", "-o", "/boot/initrd.img-" + v, v)
    say(90, "Installing the boot loader")
    chroot("grub-install", "--target=i386-pc", "--recheck", disk)
    efi_args = ["--target=x86_64-efi", "--efi-directory=/boot/efi", "--bootloader-id=debian", "--uefi-secure-boot", "--force-extra-removable", "--recheck"]
    if os.path.isdir("/sys/firmware/efi/efivars"):
        run("chroot", T, "grub-install", *efi_args, check=False)
    if not os.path.exists(T + "/boot/efi/EFI/BOOT/BOOTX64.EFI"):
        chroot("grub-install", *efi_args, "--no-nvram")
    chroot("grub-mkconfig", "-o", "/boot/grub/grub.cfg")
    say(97, "Finishing")
    run("sync")
    run("umount", "-R", "-l", T, check=False)
    say(100, "Done")


try:
    main()
except BaseException:
    subprocess.run(["umount", "-R", "-l", T], stderr=subprocess.DEVNULL)
    raise

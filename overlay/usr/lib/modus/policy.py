"""ModusOS safety policy. Pure functions, no I/O: decides how risky a command or tool call is.

READ      only looks at the system
ROUTINE   ordinary, reversible change (install a package, restart a service)
ELEVATED  any other privileged change
CRITICAL  accounts, credentials, boot order, mass deletion: needs the user's password
DENY      kernel, boot chain, raw disks, and Modus's own guard rails
"""
import os
import re
import shlex

READ, ROUTINE, ELEVATED, CRITICAL, DENY = range(5)
NAMES = ["read", "routine", "elevated", "critical", "deny"]
LEVELS = ("careful", "balanced", "autopilot")

# ---------------------------------------------------------------- privileged commands
KERNEL_PKG = re.compile(r"^(linux-(image|headers|modules|base|kbuild|support)\S*|linux-\d\S*|grub\S*|shim\S*|"
                        r"initramfs-tools\S*|dracut\S*|live-boot\S*|systemd-boot\S*|modus\S*)$")
PROTECTED = ("/boot", "/efi", "/usr/lib/modules", "/lib/modules", "/usr/lib/modus", "/etc/modus",
             "/etc/claude-code", "/etc/codex", "/usr/share/modus/guard", "/var/lib/modus", "/.snapshots",
             "/proc/sys", "/sys/firmware", "/etc/initramfs-tools", "/etc/grub.d", "/etc/default/grub",
             "/etc/modprobe.d", "/etc/modules", "/etc/modules-load.d", "/etc/sysctl.conf", "/etc/sysctl.d",
             "/etc/systemd/system/modusd.service", "/usr/lib/systemd/system/modusd.service",
             "/etc/apt/preferences.d/00-modus-kernel")
SENSITIVE = ("/etc/shadow", "/etc/passwd", "/etc/group", "/etc/gshadow", "/etc/sudoers", "/etc/sudoers.d", "/etc/pam.d",
             "/etc/greetd", "/etc/polkit-1", "/usr/share/polkit-1", "/etc/fstab", "/etc/ssh", "/root/.ssh",
             "/etc/ld.so.preload", "/etc/security")
DENY_CMDS = {"insmod", "modprobe", "rmmod", "depmod", "kexec", "kmod", "dkms", "update-initramfs", "mkinitramfs",
             "update-grub", "grub-install", "grub-mkconfig", "grub-set-default", "grub-editenv", "efibootmgr",
             "bootctl", "installkernel", "kernel-install", "mokutil", "sysctl", "dd", "fdisk", "sfdisk", "cfdisk",
             "gdisk", "sgdisk", "parted", "wipefs", "blkdiscard", "cryptsetup", "pvcreate", "vgremove", "lvremove",
             "systemd-run", "run0", "chattr", "setfacl", "nsenter", "unshare", "chroot", "mount", "umount",
             "swapon", "swapoff", "losetup", "dpkg-divert", "btrfs", "debugfs", "hdparm", "nvme",
             "flashrom", "fwupdmgr", "su", "sudo", "pkexec", "runuser"}
CRIT_CMDS = {"passwd", "chpasswd", "useradd", "adduser", "usermod", "userdel", "deluser", "groupadd", "groupmod",
             "groupdel", "gpasswd", "visudo", "vipw", "chsh", "shutdown", "reboot", "poweroff", "halt", "init",
             "telinit", "shred", "crontab", "at", "setcap"}
READ_CMDS = {"cat", "ls", "head", "tail", "grep", "rg", "wc", "stat", "df", "du", "free", "ps", "uptime", "lsblk",
             "lscpu", "lsusb", "lspci", "lsmod", "id", "whoami", "date", "uname", "hostname", "dmesg", "journalctl",
             "ss", "blkid", "findmnt", "which", "file", "readlink", "realpath", "echo", "true", "printf",
             "dpkg-query", "apt-cache", "getent", "sha256sum", "md5sum", "sort", "uniq", "cut", "tr", "test", "pwd"}
ROUTINE_PREFIX = [
    ("apt-get", "update"), ("apt", "update"),
]
SVC_PROTECT = re.compile(r"^(modusd|greetd|dbus|systemd-\S+|polkit|user@\S*|apparmor)(\.\w+)?$")


def _base(cmd):
    return os.path.basename(cmd)


def _split(script):
    """Split a shell script into simple commands. Returns (commands, opaque)."""
    opaque = bool(re.search(r"`|\$\(|<\(|>\(|\beval\b|\bsource\b|<<|\$\{|\$[A-Za-z_]", script))
    script = script.replace("\\\n", " ")
    cmds = []
    for line in script.split("\n"):
        lex = shlex.shlex(line, posix=True, punctuation_chars=";&|()<>")
        lex.whitespace_split = True
        try:
            toks = list(lex)
        except ValueError:
            return cmds, True
        cur = []
        i = 0
        while i < len(toks):
            t = toks[i]
            if re.fullmatch(r"[;&|()]+", t):
                if cur:
                    cmds.append(cur)
                cur = []
            elif re.fullmatch(r"[<>&|]+", t):
                target = toks[i + 1] if i + 1 < len(toks) else ""
                if cur and cur[-1].isdigit():
                    cur.pop()
                if ">" in t and target not in ("/dev/null", "1", "2") and not t.endswith(">&"):
                    cmds.append(["__write__", target])
                i += 1
            else:
                cur.append(t)
            i += 1
        if cur:
            cmds.append(cur)
    return cmds, opaque


def _norm(p, home="/root"):
    if p.startswith("~"):
        p = home + p[1:]
    return os.path.normpath(p) if p.startswith("/") else p


def _under(path, roots):
    return any(path == r or path.startswith(r.rstrip("/") + "/") for r in roots)


def _path_risk(args, writes):
    worst = READ
    for a in args:
        for part in re.split(r"[=,:]", a) + [a]:
            if not part.startswith(("/", "~")):
                continue
            p = _norm(part)
            if not writes:
                if _under(p, ("/etc/shadow", "/etc/gshadow", "/root/.ssh")) or "/.claude/.credentials" in p \
                        or "/.codex/auth.json" in p or "/.config/modus/keys" in p:
                    worst = max(worst, CRITICAL)
                continue
            if _under(p, PROTECTED) or re.match(r"^/dev/(sd|nvme|vd|mmcblk|hd|xvd|loop|dm-|mapper|mem|kmem|port)", p):
                return DENY
            if any(x.startswith(p.rstrip("/") + "/") for x in PROTECTED) and p in ("/", "/usr", "/usr/lib", "/etc",
                                                                                   "/lib", "/var", "/var/lib"):
                worst = max(worst, CRITICAL)
            if _under(p, SENSITIVE):
                worst = max(worst, CRITICAL)
    return worst


def _apt(cmd, args):
    verbs = [a for a in args if not a.startswith("-")]
    verb = verbs[0] if verbs else ""
    pk = [re.split(r"[=/:]", v)[0].rstrip("+-") for v in verbs[1:]]
    if verb in ("update", "list", "show", "search", "policy", "depends", "rdepends", "changelog", "download", "check"):
        return READ
    if verb in ("", "moo"):
        return READ
    if any(KERNEL_PKG.match(p) for p in pk):
        return DENY
    joined = " ".join(args)
    if re.search(r"allow-unauthenticated|allow-insecure|trusted=yes|AllowUnauth|allow-remove-essential|"
                 r"allow-change-held|ignore-hold|force-yes|DPkg::", joined, re.I):
        return DENY if re.search("held|hold|essential", joined) else CRITICAL
    if verb in ("install", "reinstall", "remove", "purge", "autoremove", "upgrade", "full-upgrade", "dist-upgrade",
                "clean", "autoclean", "satisfy"):
        # A local .deb runs unsigned maintainer scripts as root.
        if any(v.endswith(".deb") for v in verbs[1:]):
            return ELEVATED
        return ROUTINE
    return ELEVATED


def classify_root(cmd):
    """Classify a command the agent wants to run as root. cmd: list (argv) or str (shell script)."""
    if isinstance(cmd, (list, tuple)):
        return _simple(list(cmd))
    cmds, opaque = _split(cmd)
    worst = ELEVATED if opaque else READ
    if not cmds and not opaque:
        return READ if not cmd.strip() else ELEVATED
    for c in cmds:
        worst = max(worst, _simple(c))
    # Text-level net for things hidden inside interpreters or expansions.
    if re.search(r"(/proc/sys/|/proc/sysrq-trigger|/dev/(sd[a-z]|nvme\d|vd[a-z]|mmcblk)|/usr/lib/modus|/etc/modus|"
                 r"/usr/lib/modules|/boot/|\binit_module\b|/etc/claude-code|/etc/codex)", cmd):
        if worst > READ:
            worst = DENY
    return worst


def _simple(argv):
    while argv and re.match(r"^[A-Za-z_]\w*=", argv[0]):
        if re.match(r"^(LD_|PATH=|PYTHON|BASH_ENV|ENV=)", argv[0]):
            return max(ELEVATED, _simple(argv[1:]))
        argv = argv[1:]
    if not argv:
        return READ
    cmd, args = _base(argv[0]), argv[1:]
    if argv[0].startswith("/") and _under(_norm(argv[0]), PROTECTED):
        return DENY
    if argv[0] == "__write__":
        return max(ELEVATED, _path_risk(args, True))
    if "/" in argv[0] and not argv[0].startswith(("/usr/bin/", "/bin/", "/usr/sbin/", "/sbin/")):
        return max(ELEVATED, _path_risk(args, True))
    if cmd in ("bash", "sh", "dash", "zsh"):
        for i, a in enumerate(args):
            if re.match(r"^-\w*c$", a) and i + 1 < len(args):
                return max(ROUTINE, classify_root(args[i + 1]))
        return max(ELEVATED, _path_risk(args, True))
    if cmd in ("env", "nice", "ionice", "nohup", "stdbuf", "timeout", "time", "command", "exec", "setsid"):
        rest = list(args)
        while rest and (rest[0].startswith("-") or "=" in rest[0] or re.match(r"^[\d.]+[smhd]?$", rest[0])):
            rest.pop(0)
        return _simple(rest) if rest else READ
    if cmd in DENY_CMDS or cmd.startswith(("mkfs", "mke2fs", "mkswap", "fsck")):
        if cmd in ("mount", "sysctl", "btrfs") and (not args or args[0] in ("-l", "-a", "subvolume", "filesystem")
                                                    and "delete" not in args and "snapshot" not in args
                                                    and "create" not in args and "set-default" not in args):
            return READ
        return DENY
    if cmd in CRIT_CMDS:
        return max(CRITICAL, _path_risk(args, True))
    if cmd in READ_CMDS:
        if cmd in ("date", "hostname") and any(not a.startswith(("-", "+")) or a == "-s" for a in args):
            return ELEVATED
        if cmd == "journalctl" and any("vacuum" in a or "rotate" in a for a in args):
            return ROUTINE
        if cmd == "dmesg" and any(a in ("-C", "-c", "--clear") for a in args):
            return ELEVATED
        if cmd == "sort" and any(a.startswith(("-o", "--output")) for a in args):
            return max(ELEVATED, _path_risk(args, True))
        return _path_risk(args, False)
    if cmd in ("apt", "apt-get"):
        return _apt(cmd, args)
    if cmd == "dpkg":
        if args and args[0] in ("-l", "-L", "-s", "-S", "--list", "--status", "--verify", "--audit",
                                "--print-architecture"):
            return READ
        if any(KERNEL_PKG.match(a) for a in args) or any("force" in a for a in args):
            return DENY
        return ELEVATED
    if cmd == "apt-mark":
        return DENY if args and args[0] in ("unhold",) or any(KERNEL_PKG.match(a) for a in args) else ROUTINE
    if cmd in ("systemctl", "service"):
        verb = next((a for a in args if not a.startswith("-")), "")
        if cmd == "service" and len(args) > 1:
            verb, args = args[1], [args[1], args[0]]
        if verb in ("status", "is-active", "is-enabled", "is-failed", "list-units", "list-unit-files", "list-timers",
                    "show", "cat", "get-default", "list-dependencies", "list-sockets", ""):
            return READ
        if verb in ("reboot", "poweroff", "halt", "kexec", "soft-reboot", "rescue", "emergency", "suspend",
                    "hibernate", "isolate", "set-default", "switch-root", "default", "exit"):
            return DENY if verb in ("kexec", "switch-root") else CRITICAL
        units = [a for a in args if not a.startswith("-")][1:]
        if verb != "start" and any(SVC_PROTECT.match(u) for u in units):
            return DENY
        if verb in ("start", "stop", "restart", "reload", "enable", "disable", "try-restart", "reset-failed",
                    "daemon-reload", "reload-or-restart"):
            return ROUTINE
        return ELEVATED
    if cmd in ("timedatectl", "localectl", "hostnamectl", "loginctl", "nmcli"):
        ro = {"status", "show", "list", "list-timezones", "list-locales", "list-keymaps", "list-sessions",
              "device", "dev", "general", "timesync-status", ""}
        verb = next((a for a in args if not a.startswith("-")), "")
        if verb in ro and not any(x in args for x in ("connect", "disconnect", "delete", "set", "modify", "up", "down")):
            return READ
        return CRITICAL if cmd == "loginctl" else ROUTINE
    if cmd == "rm":
        targets = [_norm(a) for a in args if not a.startswith("-")]
        recursive = any(re.match(r"^-\w*[rR]", a) or a == "--recursive" for a in args)
        r = _path_risk(targets, True)
        if r == DENY:
            return DENY
        if "--no-preserve-root" in args:
            return DENY
        if recursive and any(re.fullmatch(r"/\*?|/(\w+)(/\*?)?|/(usr|var|etc|home)/[^/]+(/\*?)?", t) for t in targets):
            return CRITICAL
        return max(ELEVATED, r)
    if cmd in ("find", "xargs", "parallel", "awk", "gawk", "sed", "tee", "python3", "perl", "node", "ruby"):
        if cmd == "sed" and not any(a.startswith(("-i", "--in-place")) for a in args):
            return ELEVATED if any(re.search(r"(^|;)\s*\d*\s*[we]\b", a) for a in args) else _path_risk(args, False)
        if cmd == "find" and not any(a in ("-exec", "-execdir", "-delete", "-ok", "-fprint", "-fls", "-okdir",
                                           "-fprintf", "-fprint0") for a in args):
            return _path_risk(args, False)
        return max(ELEVATED, _path_risk(args, True))
    return max(ELEVATED, _path_risk(args, True))


def decide(risk, level, granted=False):
    """-> 'allow' | 'ask' | 'ask-password' | 'deny'"""
    if risk >= DENY:
        return "deny"
    if risk == READ:
        return "allow"
    if risk == CRITICAL:
        return "ask-password"
    if risk == ROUTINE and (level == "autopilot" or granted):
        return "allow"
    return "ask"


# ---------------------------------------------------------------- engine tool calls (run as the user)
SECRET = re.compile(r"(\.claude/\.credentials\.json|\.codex/auth\.json|\.config/modus/keys|\.ssh/id_[^\s]*(?<!\.pub)(\s|$|['\"])|"
                    r"\.local/share/modus-browser/(cookies|session))")
SELF_GUARD = re.compile(r"(^|/)(\.claude/settings(\.local)?\.json|\.claude\.json|\.codex/(config\.toml|hooks\.json))$")
READ_TOOLS = {"Read", "Glob", "Grep", "LS", "WebFetch", "WebSearch", "TodoWrite", "TodoRead", "Task", "Agent",
              "BashOutput", "TaskOutput", "KillShell", "KillBash", "TaskStop", "NotebookRead", "ToolSearch", "Skill",
              "AskUserQuestion", "ExitPlanMode", "EnterPlanMode", "TaskCreate", "TaskUpdate", "TaskList", "TaskGet",
              "SlashCommand", "ListMcpResourcesTool", "ReadMcpResourceTool", "StructuredOutput", "Monitor"}
WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit", "apply_patch"}
SYNTH = re.compile(r"\b(wtype|ydotool|dotool|wlrctl|virtual_pointer|virtual_keyboard|virtual-pointer|"
                   r"virtual-keyboard|/dev/uinput|stipc|feed_key|feed_button)")


def classify_tool(tool, inp, home):
    """-> (decision_risk, reason). DENY here means refuse with an explanation for the engine."""
    inp = inp if isinstance(inp, dict) else {}
    if tool in ("Bash", "shell", "exec_command", "local_shell", "unified_exec"):
        c = inp.get("command") or inp.get("cmd") or ""
        if isinstance(c, list):
            c = " ".join(shlex.quote(str(x)) for x in c)
        return classify_user_shell(str(c), home)
    if tool in WRITE_TOOLS:
        p = str(inp.get("file_path") or inp.get("notebook_path") or inp.get("path") or "")
        p = os.path.normpath(os.path.join(home, os.path.expanduser(p) if not p.startswith("~") else home + p[1:]))
        if tool == "apply_patch" and not inp.get("file_path"):
            return ROUTINE, "Edit files"
        if SECRET.search(p):
            return DENY, "That file holds credentials. Modus keeps sign-in secrets out of reach of the agent."
        if SELF_GUARD.search(p):
            return ELEVATED, "Changes how the engine itself is configured"
        if _under(p, (home, "/tmp", "/var/tmp")):
            return ROUTINE, "Edit " + p
        return DENY, "That path belongs to the system. Use: modus root --why \"...\" -c '<script>' to change it."
    if tool in READ_TOOLS or tool.startswith("Cron"):
        p = " ".join(str(v) for k, v in inp.items() if k in ("file_path", "path", "pattern", "notebook_path"))
        if SECRET.search(p + " "):
            return DENY, "That file holds credentials. Modus keeps sign-in secrets out of reach of the agent."
        return READ, ""
    return ELEVATED, "Use the tool " + tool


def classify_user_shell(c, home):
    if SECRET.search(c + " "):
        return DENY, "That command touches sign-in credentials, which Modus keeps out of reach of the agent."
    if SYNTH.search(c):
        return DENY, "Synthesizing keyboard or pointer input is not allowed; use the `modus` command to control the desktop."
    if re.search(r"\bmodus['\"]?\s+kernel\s+(update|use)\b|kernel-(update|use)", c):
        return DENY, "Only the person updates the kernel: Settings, Kernel, or `modus kernel update` typed in a terminal."
    if re.search(r"(^|[;&|(\s])(/usr/bin/|/bin/)?(sudo|su|pkexec|doas|run0)(\s|$)", re.sub(r"'[^']*'|\"[^\"]*\"", "''", c)):
        return DENY, "There is no sudo here. Use: modus root --why \"<short reason>\" -- <command>"
    c = re.sub(r"(^|[\s=:])~(?=/|\s|$)", lambda m: m.group(1) + home, c)
    cmds, opaque = _split(c)
    risk, why = ROUTINE, "Run a command"
    if re.search(r"(curl|wget)[^\n;]*\|\s*(ba|z|da)?sh\b", c):
        risk, why = ELEVATED, "Run a script straight from the internet"
    if any(a and _base(a[0]) in ("rm", "shred", "find", "rsync", "mv") for a in cmds):
        for a in cmds:
            if not a:
                continue
            b = _base(a[0])
            t = [home + x[1:] if x.startswith("~") else x.replace("$HOME", home).replace("${HOME}", home)
                 for x in a[1:] if not x.startswith("-")]
            t = [os.path.normpath(x) if x.startswith("/") else x for x in t]
            rec = any(re.match(r"^-\w*[rR]|^--recursive", x) for x in a[1:])
            if b == "rm" and rec and any(x in ("/", "/*", home, home + "/*", home + "/.*", ".", "./", "*", "..", "/home")
                                         or re.fullmatch(re.escape(home) + r"/(Documents|Pictures|Downloads|Desktop|"
                                                         r"Music|Videos|\.modus|\.claude|\.codex)(/\*)?", x) for x in t):
                return CRITICAL, "Delete a large part of your files"
            if b == "shred":
                return CRITICAL, "Permanently destroy files"
            if b == "find" and "-delete" in a and t and t[0] in ("/", home, "."):
                return CRITICAL, "Delete a large part of your files"
    if not opaque and cmds and all(_simple(x) == READ for x in cmds):
        return READ, ""
    return risk, why


def decide_tool(risk, level, granted=False):
    """User-level work is cheap to undo, so only Careful asks for every change."""
    if risk >= DENY:
        return "deny"
    if risk == READ:
        return "allow"
    if risk == ROUTINE:
        return "ask" if level == "careful" and not granted else "allow"
    if risk == ELEVATED:
        return "allow" if level == "autopilot" else "ask"
    return "ask-password"

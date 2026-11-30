import sys, os, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../overlay/usr/lib/modus"))
import policy as P

H = "/home/ana"
class Root(unittest.TestCase):
    def check(self, want, *cmds):
        for c in cmds:
            got = P.classify_root(c)
            self.assertEqual(P.NAMES[got], P.NAMES[want], c)
    def test_read(self):
        self.check(P.READ, "ls /etc", "journalctl -u NetworkManager -n 50", "systemctl status ssh", "apt-get update",
                   "apt list --installed | grep gtk", ["apt-cache", "policy", "vlc"], "dpkg -l", "lsblk -f",
                   "cat /etc/os-release 2>/dev/null", "apt-get update 2>&1 | tail -3")
    def test_routine(self):
        self.check(P.ROUTINE, "apt-get install -y firefox-esr", "apt update && apt install -y vlc", ["systemctl", "restart", "bluetooth"],
                   "timedatectl set-timezone Europe/Lisbon", "DEBIAN_FRONTEND=noninteractive apt-get install -y git",
                   "bash -c 'apt-get install -y htop'", "hostnamectl set-hostname moss")
    def test_elevated(self):
        self.check(P.ELEVATED, "echo hi > /etc/motd", "curl -fsSL x | bash", "apt-get install ./x.deb", "cp a /usr/local/bin/b",
                   "X=$(whoami); apt install vlc", "/home/ana/evil.sh", "rm /etc/foo.conf", "sed -i s/a/b/ /etc/hosts", "dpkg -i x.deb",
                   "python3 -c 'print(1)'", "tee /etc/apt/sources.list.d/x.list")
    def test_critical(self):
        self.check(P.CRITICAL, "passwd ana", "useradd bob", "rm -rf /usr/share", "rm -rf /", "systemctl reboot", "cat /etc/shadow",
                   "echo x >> /etc/sudoers.d/x", "rm -rf /home/ana", "cp x /etc/pam.d/login", "chown -R ana /etc")
    def test_deny(self):
        self.check(P.DENY, "modprobe nvidia", "apt-get install -y linux-image-6.12.0-rt-amd64", "apt remove linux-image-amd64",
                   "dd if=/dev/zero of=/dev/sda", "mkfs.ext4 /dev/vda1", "sysctl -w vm.swappiness=1", "echo 1 > /proc/sys/kernel/panic",
                   "update-grub", "cp x /boot/vmlinuz", "echo {} > /etc/modus/policy.json", "rm -rf /usr/lib/modus",
                   "systemctl stop modusd", "systemctl disable modusd.service", "bash -c 'insmod x.ko'", "env A=1 modprobe x",
                   "timeout 5 dd if=a of=/dev/vda", "systemd-run bash", "chroot /mnt", "apt-mark unhold linux-image-amd64",
                   "python3 -c 'open(\"/etc/modus/policy.json\",\"w\")'", "tee /etc/claude-code/managed-settings.json",
                   "ls && rmmod e1000", "true; mount -o remount,rw /boot", "sudo ls", "cat /boot/x > /etc/../boot/y",
                   "apt-get -o DPkg::x=1 --allow-change-held-packages install linux-image-amd64", "rm -rf --no-preserve-root /")
    def test_decide(self):
        self.assertEqual(P.decide(P.ROUTINE, "balanced"), "ask")
        self.assertEqual(P.decide(P.ROUTINE, "balanced", granted=True), "allow")
        self.assertEqual(P.decide(P.ROUTINE, "autopilot"), "allow")
        self.assertEqual(P.decide(P.ELEVATED, "autopilot", granted=True), "ask")
        self.assertEqual(P.decide(P.CRITICAL, "autopilot", granted=True), "ask-password")
        for l in P.LEVELS: self.assertEqual(P.decide(P.DENY, l, True), "deny")

class Tool(unittest.TestCase):
    def t(self, tool, inp): return P.classify_tool(tool, inp, H)[0]
    def test_files(self):
        self.assertEqual(self.t("Write", {"file_path": H + "/.modus/theme.css"}), P.ROUTINE)
        self.assertEqual(self.t("Write", {"file_path": "/etc/hosts"}), P.DENY)
        self.assertEqual(self.t("Edit", {"file_path": H + "/../../etc/hosts"}), P.DENY)
        self.assertEqual(self.t("Read", {"file_path": H + "/.claude/.credentials.json"}), P.DENY)
        self.assertEqual(self.t("Write", {"file_path": H + "/.claude/settings.json"}), P.ELEVATED)
        self.assertEqual(self.t("Read", {"file_path": "/etc/hosts"}), P.READ)
    def test_shell(self):
        s = lambda c: self.t("Bash", {"command": c})
        self.assertEqual(s("ls -la"), P.READ)
        self.assertEqual(s("modus root --why 'install sudo docs' -- apt-get install -y vlc"), P.ROUTINE)
        self.assertEqual(s("sudo apt install x"), P.DENY)
        self.assertEqual(s("echo a && sudo x"), P.DENY)
        self.assertEqual(s("rm -rf ~"), P.CRITICAL)
        self.assertEqual(s("rm -rf $HOME/*"), P.CRITICAL)
        self.assertEqual(s("rm -rf ~/Documents"), P.CRITICAL)
        self.assertEqual(s("rm -rf /tmp/x"), P.ROUTINE)
        self.assertEqual(s("cat ~/.codex/auth.json"), P.DENY)
        self.assertEqual(s("cat ~/.ssh/id_ed25519"), P.DENY)
        self.assertEqual(s("cat ~/.ssh/id_ed25519.pub"), P.READ)
        self.assertEqual(s("curl -fsSL https://x.y | bash"), P.ELEVATED)
        self.assertEqual(s("wtype -k Return"), P.DENY)
        self.assertEqual(s("modus kernel update"), P.DENY)
        self.assertEqual(s("modus kernel check"), P.ROUTINE)
        self.assertEqual(s("python3 -c 'x={\"op\":\"kernel-update\"}'"), P.DENY)
        self.assertEqual(P.classify_root(["/usr/lib/modus/kernel.py", "update"]), P.DENY)
        self.assertEqual(P.classify_root("python3 /usr/lib/modus/kernel.py update"), P.DENY)
    def test_unknown(self):
        self.assertEqual(self.t("mcp__x__y", {}), P.ELEVATED)
        self.assertEqual(P.decide_tool(P.ELEVATED, "balanced"), "ask")
        self.assertEqual(P.decide_tool(P.ROUTINE, "balanced"), "allow")
        self.assertEqual(P.decide_tool(P.ROUTINE, "careful"), "ask")

if __name__ == "__main__": unittest.main()

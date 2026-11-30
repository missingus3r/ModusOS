#!/bin/bash
# Runs against the unpacked root ($1) inside the rootless namespace.
set -e
R="$1"; export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8
c() { chroot "$R" "$@"; }
c groupadd -f -r modususers; c groupadd -f -r render; c groupadd -f netdev; c groupadd -f plugdev
c id _modusguard >/dev/null 2>&1 || c useradd -r -M -d /nonexistent -s /usr/sbin/nologin _modusguard
c id modus >/dev/null 2>&1 || c useradd -m -u 1000 -s /bin/bash -c "Modus" -G modususers,video,audio,netdev,plugdev,render modus
c passwd -d modus >/dev/null
echo modus > "$R/etc/hostname"; printf '127.0.0.1 localhost\n127.0.1.1 modus\n::1 localhost\n' > "$R/etc/hosts"
: > "$R/etc/machine-id"; rm -f "$R/var/lib/dbus/machine-id"
echo 'LANG=C.UTF-8' > "$R/etc/default/locale"
sed -i 's/^PRETTY_NAME=.*/PRETTY_NAME="ModusOS 1.0 (Debian 13)"/' "$R/usr/lib/os-release"
printf 'ModusOS 1.0 \\n \\l\n\n' > "$R/etc/issue"; : > "$R/etc/motd"
cat > "$R/etc/apt/sources.list" <<S
deb http://deb.debian.org/debian trixie main contrib non-free non-free-firmware
deb http://deb.debian.org/debian trixie-updates main contrib non-free non-free-firmware
deb http://security.debian.org/debian-security trixie-security main contrib non-free non-free-firmware
S
sed -i 's#^deb #deb [signed-by=/usr/share/keyrings/debian-archive-keyring.gpg] #' "$R/etc/apt/sources.list"
printf 'APT::Install-Recommends "true";\nAcquire::Languages "none";\nDPkg::Lock::Timeout "300";\n' > "$R/etc/apt/apt.conf.d/90modus"
# greetd: live session signs in by itself
cat >> "$R/etc/greetd/config.toml" <<S
[initial_session]
command = "modus-session"
user = "modus"
S
c systemctl enable modusd.service greetd.service NetworkManager.service systemd-timesyncd.service
c systemctl set-default graphical.target
c systemctl mask NetworkManager-wait-online.service apt-daily.timer apt-daily-upgrade.timer e2scrub_all.timer dpkg-db-backup.timer fstrim.timer getty@tty1.service plymouth-quit-wait.service systemd-networkd.service >/dev/null 2>&1 || true
rm -f "$R"/etc/resolv.conf; ln -s /run/NetworkManager/resolv.conf "$R/etc/resolv.conf" 
mkdir -p "$R/etc/systemd/system/greetd.service.d"
cat > "$R/etc/systemd/system/greetd.service.d/modus.conf" <<S
[Unit]
After=plymouth-quit.service modusd.service
Wants=modusd.service
Conflicts=getty@tty1.service
S
c plymouth-set-default-theme modus
mkdir -p "$R/etc/plymouth"; printf '[Daemon]\nTheme=modus\nShowDelay=0\nDeviceTimeout=5\n' > "$R/etc/plymouth/plymouthd.conf"
echo FRAMEBUFFER=y > "$R/etc/initramfs-tools/conf.d/splash"
echo COMPRESS=zstd > "$R/etc/initramfs-tools/conf.d/compress"
for v in $(ls "$R/boot" | sed -n 's/^vmlinuz-//p'); do c mkinitramfs -o "/boot/initrd.img-$v" "$v"; done
# the kernel is not part of what the agent may change
sed -i 's/^update_initramfs=.*/update_initramfs=no/' "$R/etc/initramfs-tools/update-initramfs.conf"
c sh -c 'dpkg-query -W -f "\${Package} \${Status}\n" "linux-image-*" "grub-*" "shim-*" | awk "/ installed\$/{print \$1}" | xargs apt-mark hold' >/dev/null
# BIOS boot image for the ISO (needs the matching grub)
mkdir -p "$R/tmp/iso"
c grub-mkimage -O i386-pc -o /tmp/iso/core.img -p /boot/grub biosdisk iso9660 part_gpt part_msdos normal configfile linux search search_label search_fs_file all_video gfxterm echo test ls
cat "$R/usr/lib/grub/i386-pc/cdboot.img" "$R/tmp/iso/core.img" > "$R/tmp/iso/eltorito.img"
cp "$R/usr/lib/grub/i386-pc/boot_hybrid.img" "$R/usr/lib/shim/shimx64.efi.signed" "$R/usr/lib/shim/mmx64.efi.signed" "$R/tmp/iso/"
cp "$R/usr/lib/grub/x86_64-efi-signed/gcdx64.efi.signed" "$R/tmp/iso/"
cp "$R"/boot/vmlinuz-* "$R/tmp/iso/vmlinuz"; cp "$R"/boot/initrd.img-* "$R/tmp/iso/initrd"
cp "$R/usr/share/modus/shell"/theme.css /dev/null
chroot "$R" update-desktop-database -q || true; chroot "$R" gtk-update-icon-cache -q /usr/share/icons/hicolor || true; c fc-cache -f
chmod 750 "$R/etc/sudoers.d"; chmod 440 "$R/etc/sudoers.d/modus"; c chown -R root:root /usr/lib/modus /usr/share/modus /etc/modus /etc/claude-code /etc/codex /etc/sudoers.d
rm -rf "$R"/var/cache/apt/*.bin "$R"/var/cache/apt/archives/*.deb "$R"/var/lib/apt/lists/* "$R"/var/log/*.log "$R"/var/log/apt "$R"/usr/share/man/* "$R"/var/cache/man
find "$R/usr" -name __pycache__ -path '*modus*' -exec rm -rf {} +

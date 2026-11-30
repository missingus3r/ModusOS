#!/bin/bash
# base.tar + overlay -> out/modusos.iso   (rootless)
set -euo pipefail
cd "$(dirname "$0")/.."
VER=1.0; W=$(mktemp -d /var/tmp/modus.XXXX); trap 'mmdebstrap --unshare-helper rm -rf --one-file-system "$W/root"; rm -rf --one-file-system "$W"' EXIT
chmod -R u+rwX,go+rX,go-w overlay; chmod 440 overlay/etc/sudoers.d/modus
python3 build/plymouth.py overlay/usr/share/plymouth/themes/modus
tar -C overlay --owner=0 --group=0 --exclude=__pycache__ -cf "$W/overlay.tar" .
mkdir -p "$W/iso"
mkdir -p "$W/cd/live" "$W/cd/boot/grub/i386-pc" "$W/cd/.disk" "$W/cd/EFI/BOOT"
chmod 777 "$W" "$W/iso" "$W/cd/live"
mmdebstrap --unshare-helper bash build/stage.sh "$W"
[ -s "$W/iso/vmlinuz" ] || { echo "customize failed"; exit 1; }
cp "$W/iso/vmlinuz" "$W/iso/initrd" "$W/cd/live/"
echo "ModusOS $VER" > "$W/cd/.disk/info"; touch "$W/cd/.disk/modus"
cp build/grub.cfg "$W/cd/boot/grub/grub.cfg"; cp "$W/iso/eltorito.img" "$W/cd/boot/grub/"
truncate -s 8M "$W/cd/boot/grub/efi.img"; mkfs.vfat -n MODUSEFI "$W/cd/boot/grub/efi.img" >/dev/null
E="$W/cd/boot/grub/efi.img"
mmd -i "$E" ::/EFI ::/EFI/BOOT ::/EFI/debian ::/boot ::/boot/grub
mcopy -i "$E" "$W/iso/shimx64.efi.signed" ::/EFI/BOOT/BOOTX64.EFI
mcopy -i "$E" "$W/iso/gcdx64.efi.signed" ::/EFI/BOOT/grubx64.efi
mcopy -i "$E" "$W/iso/mmx64.efi.signed" ::/EFI/BOOT/mmx64.efi
printf 'search --no-floppy --set=root --file /.disk/modus\nset prefix=($root)/boot/grub\nconfigfile $prefix/grub.cfg\n' > "$W/stub.cfg"
for d in EFI/BOOT EFI/debian boot/grub; do mcopy -i "$E" "$W/stub.cfg" "::/$d/grub.cfg"; done
xorriso -as mkisofs -quiet -iso-level 3 -V MODUSOS -r -J -joliet-long -partition_offset 16 \
  --grub2-mbr "$W/iso/boot_hybrid.img" --mbr-force-bootable -append_partition 2 0xEF "$E" -appended_part_as_gpt \
  -c boot.catalog -b boot/grub/eltorito.img -no-emul-boot -boot-load-size 4 -boot-info-table --grub2-boot-info \
  -eltorito-alt-boot -e '--interval:appended_partition_2:all::' -no-emul-boot -o "out/modusos-$VER.iso" "$W/cd"
cp "$W/iso/vmlinuz" "$W/iso/initrd" out/
( cd out && sha256sum "modusos-$VER.iso" > "modusos-$VER.iso.sha256" ); ls -lh out/*.iso

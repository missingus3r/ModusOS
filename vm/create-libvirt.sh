#!/bin/bash
# Creates (or recreates the media of) the "ModusOS" VM in virt-manager. No sudo needed (libvirt group).
set -e
cd "$(dirname "$0")/.."; V="virsh -c qemu:///system"; ISO=out/modusos-1.0.iso
$V vol-delete --pool default modusos-1.0.iso >/dev/null 2>&1 || true      # sizes change between builds
$V vol-create-as default modusos-1.0.iso "$(stat -c %s $ISO)" --format raw >/dev/null
$V vol-upload --pool default modusos-1.0.iso $ISO
media() { $V change-media ModusOS sda "$($V vol-path --pool default modusos-1.0.iso)" --config --insert --force >/dev/null 2>&1 || $V change-media ModusOS sda "$($V vol-path --pool default modusos-1.0.iso)" --config --update >/dev/null; }
if $V dominfo ModusOS >/dev/null 2>&1; then media; echo "VM ModusOS already exists; only its ISO was refreshed"; exit 0; fi
virt-install --connect qemu:///system --name ModusOS --memory 4096 --vcpus 4 --cpu host-passthrough --osinfo debian13 \
  --boot uefi,firmware.feature0.name=secure-boot,firmware.feature0.enabled=yes \
  --disk pool=default,size=30,bus=virtio,format=qcow2 --cdrom "$($V vol-path --pool default modusos-1.0.iso)" \
  --network network=default,model=virtio --video "${VIDEO:-virtio,accel3d=yes}" --graphics "${GFX:-spice,gl.enable=yes,listen=none}" \
  --input tablet,bus=virtio --input keyboard,bus=virtio --sound none --noautoconsole --wait 0
$V destroy ModusOS >/dev/null 2>&1 || true
virt-xml --connect qemu:///system ModusOS --edit --boot hd,cdrom >/dev/null   # empty disk: starts from the ISO; installed: from disk
media

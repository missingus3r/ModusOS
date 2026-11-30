#!/bin/bash
# Runs inside `mmdebstrap --unshare-helper` (fake root). $1 = work dir
set -e
W="$1"; R="$W/root"; mkdir -p "$R"
tar -C "$R" --numeric-owner --xattrs --xattrs-include='*' --exclude='./dev/*' -xf out/base.tar
tar -C "$R" --numeric-owner --overwrite -xf "$W/overlay.tar"
mount --rbind /dev "$R/dev"; mount --make-rslave "$R/dev"; mount -t proc proc "$R/proc" 2>/dev/null || mount --rbind /proc "$R/proc"
bash build/customize.sh "$R"
umount -l "$R/proc" "$R/dev"
cp -r "$R/tmp/iso/." "$W/iso/"; rm -rf "$R/tmp/iso"
chmod 1777 "$R/tmp"
mksquashfs "$R" "$W/cd/live/filesystem.squashfs" -comp "${COMP:-zstd}" ${COMPARGS:--Xcompression-level 19} -b 1M -no-progress -quiet 
chmod -R a+rX "$W"/iso/* "$W"/cd/live/*
du -sh "$R" 2>/dev/null | cut -f1

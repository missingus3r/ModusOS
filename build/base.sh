#!/bin/bash
# Builds the base root filesystem (rootless, user namespaces). Output: out/base.tar
set -euo pipefail
cd "$(dirname "$0")/.."
PK=$(grep -v '^#' build/packages.list | tr -s ' \n' ',' | sed 's/^,//;s/,$//')
mmdebstrap --mode=unshare --variant=minbase --architectures=amd64 \
  --components=main,contrib,non-free,non-free-firmware \
  --aptopt='Apt::Install-Recommends "false"' \
  --dpkgopt='path-exclude=/usr/share/man/*' \
  --dpkgopt='path-exclude=/usr/share/doc/*' --dpkgopt='path-include=/usr/share/doc/*/copyright' \
  --dpkgopt='path-exclude=/usr/share/locale/*' --dpkgopt='path-include=/usr/share/locale/locale.alias' \
  --include="$PK" \
  --customize-hook='rm -f "$1"/etc/dpkg/dpkg.cfg.d/99mmdebstrap; sed -i "s,keyring.pgp,keyring.pgp,;" "$1"/etc/apt/sources.list' \
  trixie out/base.tar \
  "deb [signed-by=/usr/share/keyrings/debian-archive-keyring.pgp] http://deb.debian.org/debian trixie main contrib non-free non-free-firmware" \
  "deb [signed-by=/usr/share/keyrings/debian-archive-keyring.pgp] http://deb.debian.org/debian trixie-updates main contrib non-free non-free-firmware" \
  "deb [signed-by=/usr/share/keyrings/debian-archive-keyring.pgp] http://security.debian.org/debian-security trixie-security main contrib non-free non-free-firmware"
ls -lh out/base.tar

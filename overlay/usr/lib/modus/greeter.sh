#!/bin/bash
# Sign-in screen
. /usr/lib/modus/gpu.sh
[ -n "$MODUS_SOFTWARE" ] && export WLR_RENDERER=pixman
systemd-detect-virt -q --vm && export WLR_NO_HARDWARE_CURSORS=1
exec cage -s -d -- /usr/bin/python3 -I /usr/lib/modus/greeter.py

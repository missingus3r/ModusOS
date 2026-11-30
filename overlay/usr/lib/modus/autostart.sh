#!/bin/bash
# Runs inside the compositor: shares the session environment, starts the desktop.
mkdir -p -m 700 "$XDG_RUNTIME_DIR/modus"
python3 -I - <<'P'
import json, os
k = ("WAYLAND_DISPLAY", "DISPLAY", "WAYFIRE_SOCKET", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "XDG_SESSION_ID", "XAUTHORITY", "GSK_RENDERER", "MODUS_SOFTWARE", "GTK_A11Y")
p = os.environ["XDG_RUNTIME_DIR"] + "/modus/session-env.json"
json.dump({x: os.environ[x] for x in k if x in os.environ}, open(p, "w"))
P
systemctl --user import-environment WAYLAND_DISPLAY DISPLAY WAYFIRE_SOCKET XDG_CURRENT_DESKTOP XDG_SESSION_TYPE PATH GSK_RENDERER 2>/dev/null
dbus-update-activation-environment --systemd WAYLAND_DISPLAY DISPLAY XDG_CURRENT_DESKTOP GSK_RENDERER 2>/dev/null
systemctl --user restart modus-agentd.service
exec /usr/bin/python3 -I /usr/lib/modus/supervise.py

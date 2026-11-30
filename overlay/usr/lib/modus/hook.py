#!/usr/bin/python3 -I
"""PreToolUse hook for Claude Code and Codex: asks modusd. Fails closed."""
import json
import socket
import sys


def out(decision, reason=""):
    engine = sys.argv[1] if len(sys.argv) > 1 else "claude"
    if decision == "deny" or engine == "claude":
        h = {"hookEventName": "PreToolUse", "permissionDecision": decision}
        if reason:
            h["permissionDecisionReason"] = reason
        print(json.dumps({"hookSpecificOutput": h}))
    sys.exit(0)


try:
    ev = json.load(sys.stdin)
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(590)
    s.connect("/run/modus/broker.sock")
    s.sendall(json.dumps({"op": "tool", "tool": ev.get("tool_name"), "input": ev.get("tool_input") or {}}).encode() + b"\n")
    r = json.loads(s.makefile().readline())
    d = r.get("decision")
    if d not in ("allow", "deny"):
        raise ValueError(r.get("error", "no decision"))
except Exception as e:
    print(f"Modus could not check this action ({e}); it was blocked.", file=sys.stderr)
    sys.exit(2)
out(d, r.get("reason", ""))

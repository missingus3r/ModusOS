#!/usr/bin/python3 -I
"""Keeps the shell alive. Rolls ~/.modus back to the last good state if an edit makes it crash."""
import json
import os
import subprocess
import sys
import time

UI = os.path.expanduser("~/.modus")
SAFE = "/usr/share/modus/shell/main.py"
RELOAD, WINDOW, LIMIT = 42, 60, 3


def git(*a):
    r = subprocess.run(["git", "-C", UI, "-c", "user.name=Modus", "-c", "user.email=modus@localhost", *a], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def on_disk_is_running(since):
    """True when the shell code on disk is the code this process started with."""
    try:
        return all(os.path.getmtime(os.path.join(UI, "shell", f)) < since for f in os.listdir(UI + "/shell") if f.endswith(".py"))
    except OSError:
        return False


def mark_good():
    if os.path.exists(os.environ["XDG_RUNTIME_DIR"] + "/modus/busy"):
        return                       # the agent service owns the repository while requests run
    git("add", "-A")
    git("commit", "-q", "-m", "working desktop")
    git("tag", "-f", "good")


def rollback():
    git("add", "-A")
    git("commit", "-q", "-m", "broken desktop, kept for reference")
    return git("read-tree", "-u", "--reset", "good") is not None and git("commit", "-q", "--allow-empty", "-m", "rolled back to last working desktop") is not None


def main():
    crashes, msgs, safe, rolled, reloaded = [], [], False, False, False
    log = open(os.path.expanduser("~/.local/state/modus/shell.log"), "a", buffering=1)
    while True:
        target = SAFE if safe or not os.path.exists(UI + "/shell/main.py") else UI + "/shell/main.py"
        t0 = time.time()
        # MODUS_SHELL_MESSAGES is how we tell the person what happened
        p = subprocess.Popen(["/usr/bin/python3", target], stdout=log, stderr=log,
                             env=dict(os.environ, MODUS_SHELL_MESSAGES=json.dumps(msgs)))
        msgs = []
        nxt = t0 + 20
        while p.poll() is None:
            time.sleep(.1)
            if not safe and time.time() > nxt:
                nxt = time.time() + 20
                if on_disk_is_running(t0):
                    mark_good()
        rc = p.returncode
        if rc == RELOAD:
            reloaded = True
            continue
        if rc == 0 or rc in (-15, -2):
            if not os.path.exists(os.environ["XDG_RUNTIME_DIR"] + "/" + os.environ.get("WAYLAND_DISPLAY", "")):
                return
        crashes = [c for c in crashes if time.time() - c < WINDOW] + [time.time()]
        log.write("shell exited with %s\n" % rc)
        fast = time.time() - t0 < 15
        if (reloaded and fast and not rolled) or (len(crashes) >= LIMIT and not rolled):
            rolled, reloaded = True, False
            if rollback():
                msgs = [["Desktop restored", "The last change made the desktop crash, so it was rolled back."]]
            else:
                safe = True
            crashes = []
        elif len(crashes) >= LIMIT:
            safe = True
            msgs = [["Safe mode", "Your desktop files keep crashing. This is the built-in desktop; ask the agent to repair ~/.modus/shell."]]
            crashes = []
        elif time.time() - t0 > WINDOW:
            rolled = False
        time.sleep(.3)


main()

"""Network helpers on top of nmcli."""
import re

from core import run_cmd


def _split(line):
    return [x.replace("\\:", ":") for x in re.split(r"(?<!\\):", line)]


def online():
    rc, out = run_cmd("nmcli", "-t", "-f", "CONNECTIVITY", "general", "status", timeout=8)
    return out.strip() in ("full", "unknown") and rc == 0 and has_route()


def has_route():
    rc, out = run_cmd("ip", "route", "show", "default")
    if out.strip():
        return True
    return bool(run_cmd("ip", "-6", "route", "show", "default")[1].strip())


def state():
    """-> {'kind': 'wifi'|'ethernet'|None, 'name', 'signal'}"""
    _, out = run_cmd("nmcli", "-t", "-f", "TYPE,STATE,CONNECTION", "device")
    for line in out.splitlines():
        f = _split(line)
        if len(f) >= 3 and f[1].startswith("connected") and f[0] in ("wifi", "ethernet") and "externally" not in f[1]:
            sig = 100
            if f[0] == "wifi":
                _, o = run_cmd("nmcli", "-t", "-f", "IN-USE,SIGNAL", "device", "wifi", "list", "--rescan", "no")
                for x in o.splitlines():
                    if x.startswith("*:"):
                        sig = int(x[2:] or 0)
            return {"kind": f[0], "name": f[2], "signal": sig}
    return {"kind": None, "name": "", "signal": 0}


def has_wifi():
    return any(_split(x)[0] == "wifi" for x in run_cmd("nmcli", "-t", "-f", "TYPE", "device")[1].splitlines())


def scan(rescan=True):
    _, out = run_cmd("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan", "yes" if rescan else "no", timeout=25)
    seen = {}
    for line in out.splitlines():
        f = _split(line)
        if len(f) < 4 or not f[1]:
            continue
        n = {"ssid": f[1], "signal": int(f[2] or 0), "secure": f[3] not in ("", "--"), "active": f[0] == "*"}
        if f[1] not in seen or n["active"] or n["signal"] > seen[f[1]]["signal"] and not seen[f[1]]["active"]:
            seen[f[1]] = n
    return sorted(seen.values(), key=lambda n: (not n["active"], -n["signal"]))


def connect(ssid, password=None):
    rc, out = run_cmd("nmcli", "--wait", "30", "device", "wifi", "connect", ssid, *(["password", password] if password else []), timeout=45)
    if rc:
        run_cmd("nmcli", "connection", "delete", "id", ssid)
        if "ecrets" in out or "assword" in out or "802-11" in out:
            return {"error": "That password did not work"}
        return {"error": "Could not connect to " + ssid}
    return {"ok": True}


def icon(st):
    if st["kind"] == "ethernet":
        return "network-wired-symbolic"
    if st["kind"] == "wifi":
        s = st["signal"]
        return "network-wireless-signal-%s-symbolic" % ("excellent" if s > 75 else "good" if s > 50 else "ok" if s > 25 else "weak")
    return "network-offline-symbolic"

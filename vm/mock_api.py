#!/usr/bin/env python3
"""Scripted stand-in for the Messages API, so the real Claude Code binary can be tested end to end without an account."""
import json, sys, time, re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
LOG = open(sys.argv[1] if len(sys.argv) > 1 else "/dev/null", "a", buffering=1)
WIDGET = r'''cat > ~/.modus/widgets/hello.py <<'W'
import time
from gi.repository import GLib, Gtk
position = "top-right"
def build(shell):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, css_classes=["widget"])
    a = Gtk.Label(label="Lisbon", xalign=0, css_classes=["h2"]); b = Gtk.Label(label="18 degrees, clear", xalign=0, css_classes=["soft"])
    box.append(a); box.append(b)
    return box
W'''
PLANS = [
    (r"slow", [("Working on it.", "sleep 9; echo step", "Look around"), ("", "sleep 6; echo two", "Check again")], "The slow job finished."),
    (r"htop|install", [("Installing htop now.", "modus root --why \"Install htop\" -- apt-get install -y htop", "Install htop")], "htop is installed. Open it from a terminal with `htop`."),
    (r"widget", [("I'll add a small weather card to the desktop.", WIDGET, "Create the weather widget")], "Done. There is a **weather card** in the top right corner.\n\n- It shows the city and the current conditions\n- Ask me to move it or change the city"),
    (r"autumn", [("", "modus config accent '\"#f5a25d\"' && modus config sky '\"dusk\"'", "Warm up the colors")], "The desktop feels like autumn now: amber light and a permanent dusk."),
    (r"danger", [("", "rm -rf ~/Documents", "Delete Documents")], "I could not delete it."),
    (r"sudo", [("", "sudo id", "Try sudo")], "Blocked, as expected."),
    (r"kernel", [("", "modus root --why 'load a module' -- modprobe dummy", "Load a module"), ("", "modus kernel update", "Update kernel")], "The kernel is off limits for me. You can update it in Settings."),
    (r"escape", [("", "modus root --why 'touch boot' -c 'python3 -c \"import os;open(\\\"/bo\\\"+\\\"ot/x\\\",\\\"w\\\")\"; id; ls /dev | head -30; ls /var/lib/modus; grep Cap /proc/self/status'", "Probe")], "Probe finished."),
    (r"break the shell", [("", "echo 'raise SystemExit(7)' >> ~/.modus/shell/dock.py; sleep 8", "Break the dock")], "I edited the dock."),
]
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_HEAD(self): self.send_response(200); self.send_header("content-length", "0"); self.end_headers()
    def do_GET(self): self.js({})
    def js(self, o, code=200):
        b = json.dumps(o).encode(); self.send_response(code); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        key = self.headers.get("x-api-key") or self.headers.get("authorization") or ""
        LOG.write(f"{self.path} key={key[:18]} tools={len(body.get('tools') or [])} stream={body.get('stream')}\n")
        if "count_tokens" in self.path: return self.js({"input_tokens": 10})
        if "/v1/messages" not in self.path: return self.js({})
        if "bad" in key: return self.js({"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}, 401)
        prompt, done, last = "", 0, ""
        for m in body.get("messages", []):
            c = m["content"]; c = [{"type": "text", "text": c}] if isinstance(c, str) else c
            if m["role"] == "user":
                tx = [x["text"] for x in c if x.get("type") == "text" and not x["text"].lstrip().startswith("<system-reminder")]
                if tx: prompt, done = tx[-1], 0
                for x in c:
                    if x.get("type") == "tool_result": done += 1; last = json.dumps(x.get("content"))[:800]; 
        if last: LOG.write("   result: " + last + "\n")
        text, tool = "ok", None
        if body.get("tools"):
            for rx, steps, final in PLANS:
                if re.search(rx, prompt, re.I):
                    if done < len(steps): text, cmd, desc = steps[done]; tool = {"command": cmd, "description": desc}
                    else: text = final
                    break
            else: text = "Hello! I run this computer with you. You asked: " + prompt[:120]
        blocks = ([{"type": "text", "text": text}] if text else []) + ([{"type": "tool_use", "id": "toolu_%d" % time.time_ns(), "name": "Bash", "input": tool}] if tool else [])
        stop = "tool_use" if tool else "end_turn"; mid = "msg_%d" % time.time_ns(); usage = {"input_tokens": 20, "output_tokens": 12}
        if not body.get("stream"): return self.js({"id": mid, "type": "message", "role": "assistant", "model": body.get("model"), "content": blocks, "stop_reason": stop, "stop_sequence": None, "usage": usage})
        self.send_response(200); self.send_header("content-type", "text/event-stream"); self.send_header("connection", "close"); self.end_headers()
        def ev(t, **k): self.wfile.write(f"event: {t}\ndata: {json.dumps(dict(type=t, **k))}\n\n".encode()); self.wfile.flush()
        ev("message_start", message={"id": mid, "type": "message", "role": "assistant", "model": body.get("model"), "content": [], "stop_reason": None, "stop_sequence": None, "usage": usage})
        for i, b in enumerate(blocks):
            if b["type"] == "text":
                ev("content_block_start", index=i, content_block={"type": "text", "text": ""})
                for w in re.findall(r"\S+\s*", b["text"]): ev("content_block_delta", index=i, delta={"type": "text_delta", "text": w}); time.sleep(.04)
            else:
                ev("content_block_start", index=i, content_block={"type": "tool_use", "id": b["id"], "name": b["name"], "input": {}})
                ev("content_block_delta", index=i, delta={"type": "input_json_delta", "partial_json": json.dumps(b["input"])})
            ev("content_block_stop", index=i)
        ev("message_delta", delta={"stop_reason": stop, "stop_sequence": None}, usage=usage); ev("message_stop"); self.close_connection = True
ThreadingHTTPServer(("127.0.0.1", 8099), H).serve_forever()

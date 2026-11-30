#!/usr/bin/python3 -I
"""modus-agentd: runs the engine (Claude Code or Codex) for the desktop.

User service. Keeps tasks alive while the shell restarts, normalizes both engines' event streams,
records history and commits ~/.modus before and after each task so any desktop change can be undone.
"""
import asyncio
import glob
import hashlib
import json
import os
import re
import shutil
import signal
import sys
import tarfile
import time
import urllib.request
import uuid

HOME = os.path.expanduser("~")
RT = os.environ.get("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid())
SOCK = RT + "/modus/agent.sock"
CONF = HOME + "/.config/modus"
STATE = HOME + "/.local/state/modus"
UI = HOME + "/.modus"
TASKS = STATE + "/tasks.jsonl"
BIN = HOME + "/.local/bin"
GUIDE = "/usr/share/modus/agent/GUIDE.md"
MAX_PARALLEL = 6
BUSY = RT + "/modus/busy"         # present while tasks run; the supervisor leaves git alone then
ENGINES = {"claude": "Claude Code", "codex": "Codex"}
os.environ["PATH"] = BIN + ":" + os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")
EXTRA_ENV = {}


def jload(p, d):
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return d


def jsave(p, o, mode=0o600):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as f:
        json.dump(o, f, indent=1)
    os.replace(p + ".tmp", p)


def env_now(**kw):
    """Session environment (WAYLAND_DISPLAY etc. arrive after we start)."""
    e = dict(os.environ)
    e.update(EXTRA_ENV)
    e.update(jload(RT + "/modus/session-env.json", {}))
    e.update(kw)
    return e


# ------------------------------------------------------------------ event normalization (pure, unit-tested)
def step_title(tool, inp):
    inp = inp if isinstance(inp, dict) else {}
    f = str(inp.get("file_path") or inp.get("notebook_path") or inp.get("path") or "")
    short = f.replace(HOME, "~")
    if tool == "Bash":
        c = str(inp.get("command", ""))
        m = re.search(r"modus root .*?--why (\"([^\"]+)\"|'([^']+)')", c)
        return (inp.get("description") or (m and (m.group(2) or m.group(3))) or c.split("\n")[0])[:120]
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        return ("Write " if tool == "Write" else "Edit ") + short
    if tool == "Read":
        return "Read " + short
    if tool in ("Grep", "Glob"):
        return "Search for " + str(inp.get("pattern", ""))[:80]
    if tool == "WebSearch":
        return "Search the web: " + str(inp.get("query", ""))[:80]
    if tool == "WebFetch":
        return "Open " + str(inp.get("url", ""))[:90]
    if tool in ("Task", "Agent"):
        return str(inp.get("description") or "Work on a subtask")
    if tool == "TodoWrite":
        return "Update the plan"
    return tool


class ClaudeParser:
    def __init__(self):
        self.session = None
        self.streamed = False
        self.text = ""

    def feed(self, o):
        out = []
        t = o.get("type")
        if o.get("session_id") and t in ("system", "result", "assistant"):
            self.session = o["session_id"]
        if o.get("parent_tool_use_id"):
            return out
        if t == "stream_event":
            e = o.get("event") or {}
            if e.get("type") == "content_block_start" and (e.get("content_block") or {}).get("type") == "text":
                if self.text and not self.text.endswith("\n\n"):
                    self.text += "\n\n"
                    out.append({"type": "text", "delta": "\n\n"})
            d = e.get("delta") or {}
            if d.get("type") == "text_delta":
                self.streamed = True
                self.text += d.get("text", "")
                out.append({"type": "text", "delta": d.get("text", "")})
        elif t == "assistant":
            for c in (o.get("message") or {}).get("content") or []:
                if c.get("type") == "tool_use":
                    inp = c.get("input") or {}
                    out.append({"type": "step", "id": c.get("id"), "tool": c.get("name"), "status": "running",
                                "title": step_title(c.get("name"), inp),
                                "detail": str(inp.get("command") or inp.get("file_path") or "")[:2000]})
                elif c.get("type") == "text" and not self.streamed and c.get("text"):
                    self.text += c["text"] + "\n\n"
                    out.append({"type": "text", "delta": c["text"] + "\n\n"})
        elif t == "user":
            cont = (o.get("message") or {}).get("content")
            for c in cont if isinstance(cont, list) else []:
                if c.get("type") == "tool_result":
                    x = c.get("content")
                    if isinstance(x, list):
                        x = "\n".join(str(y.get("text", "")) for y in x if isinstance(y, dict))
                    out.append({"type": "step", "id": c.get("tool_use_id"),
                                "status": "failed" if c.get("is_error") else "done", "output": str(x or "")[-2000:]})
        elif t == "system" and o.get("subtype") == "api_retry":
            out.append({"type": "note", "text": "Waiting for the service (attempt %s)" % o.get("attempt")})
        elif t == "result":
            err = bool(o.get("is_error")) or str(o.get("subtype", "success")) != "success"
            res = o.get("result") or ""
            out.append({"type": "result", "text": self.text.strip() or res, "cost": o.get("total_cost_usd"),
                        "error": (res or str(o.get("subtype", "")).replace("_", " ") or "The request failed") if err else None})
        return out


class CodexParser:
    def __init__(self):
        self.session = None
        self.text = ""

    def feed(self, o):
        out = []
        t = str(o.get("type", ""))
        if t == "thread.started":
            self.session = o.get("thread_id")
        elif t.startswith("item."):
            it = o.get("item") or {}
            k = it.get("type")
            done = t == "item.completed"
            st = "running" if not done else ("failed" if it.get("status") in ("failed", "declined") else "done")
            if k == "agent_message" and done:
                self.text += it.get("text", "") + "\n\n"
                out.append({"type": "text", "delta": it.get("text", "") + "\n\n"})
            elif k == "command_execution":
                c = str(it.get("command", ""))
                m = re.match(r"^\S*(?:ba)?sh -l?c (['\"]?)(.*)\1$", c, re.S)
                c = m.group(2) if m else c
                out.append({"type": "step", "id": it.get("id"), "tool": "Bash", "status": st, "title": step_title("Bash", {"command": c}),
                            "detail": c[:2000], "output": str(it.get("aggregated_output") or "")[-2000:]})
            elif k == "file_change":
                ch = [str(c.get("path", "")).replace(HOME, "~") for c in it.get("changes") or [] if isinstance(c, dict)]
                out.append({"type": "step", "id": it.get("id"), "tool": "Edit", "status": st,
                            "title": "Edit " + (", ".join(ch) or "files"), "detail": ""})
            elif k == "web_search":
                out.append({"type": "step", "id": it.get("id"), "tool": "WebSearch", "status": st,
                            "title": "Search the web: " + str(it.get("query", "")), "detail": ""})
            elif k == "mcp_tool_call":
                out.append({"type": "step", "id": it.get("id"), "tool": "mcp", "status": st, "title": str(it.get("tool", "Tool")), "detail": ""})
            elif k == "error" and done:
                out.append({"type": "note", "text": str(it.get("message", ""))})
        elif t == "turn.completed":
            out.append({"type": "result", "text": self.text.strip(), "cost": None, "error": None})
        elif t in ("turn.failed", "error"):
            e = o.get("error") or {}
            msg = (e.get("message") if isinstance(e, dict) else str(e)) or o.get("message") or "The request failed"
            if t == "turn.failed":
                out.append({"type": "result", "text": self.text.strip(), "cost": None, "error": msg})
            else:
                out.append({"type": "note", "text": msg})
        return out


def build_argv(engine, session, model=None):
    if engine == "claude":
        a = ["claude", "-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages"]
        if model:
            a += ["--model", model]
        return a + (["--resume", session] if session else [])
    a = ["codex", "exec", "--json", "--skip-git-repo-check", "--sandbox", "workspace-write", "-C", HOME,
         "-c", "sandbox_workspace_write.network_access=true", "-c", 'approval_policy="never"']
    if model:
        a += ["-m", model]
    return a + (["resume", session, "-"] if session else ["-"])


# ------------------------------------------------------------------ git-backed desktop
def git(*a):
    import subprocess
    r = subprocess.run(["git", "-C", UI, "-c", "user.name=Modus", "-c", "user.email=modus@localhost", "-c", "commit.gpgsign=false", *a],
                       capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def ui_commit(msg):
    """Commit whatever changed in ~/.modus. Returns the new commit, or None when nothing changed."""
    if not os.path.isdir(UI + "/.git"):
        git("init", "-q", "-b", "main")
    for _ in range(20):
        if git("add", "-A") is not None:
            break
        time.sleep(.1)               # the supervisor is tagging a good state
    if not git("status", "--porcelain"):
        return None
    return git("rev-parse", "HEAD") if git("commit", "-q", "-m", msg[:120]) is not None else None


def ui_revert(commits):
    """Take back exactly these commits, newest first, leaving everyone else's work alone."""
    for c in reversed(commits):
        if git("revert", "--no-commit", c) is None:
            git("revert", "--abort")
            git("reset", "-q", "--hard")
            return False
    return True


class Agent:
    def __init__(self):
        self.subs = set()
        self.queue = []
        self.running = {}            # task id -> task; one per conversation, several at once
        self.procs = {}
        self.git = asyncio.Lock()
        self.login_proc = None
        self.login_fd = None
        self.installing = False
        self.conf = jload(CONF + "/engine.json", {})
        self.auth = {}
        self.convs = jload(STATE + "/conversations.json", {})   # conversation -> {engine: session id, "time": t}

    # -------------------------------------------------------------- plumbing
    def emit(self, o):
        for w in list(self.subs):
            try:
                w.write(json.dumps(o).encode() + b"\n")
            except (OSError, RuntimeError):
                self.subs.discard(w)

    def engine(self):
        return self.conf.get("engine")

    def save_conf(self):
        jsave(CONF + "/engine.json", self.conf)

    async def sh(self, *argv, timeout=30, **env):
        try:
            p = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                     stderr=asyncio.subprocess.STDOUT, env=env_now(**env), cwd=HOME)
            out, _ = await asyncio.wait_for(p.communicate(), timeout)
            return p.returncode, out.decode("utf-8", "replace")
        except asyncio.TimeoutError:
            p.kill()
            return 124, ""
        except OSError as e:
            return 127, str(e)

    async def check_auth(self, engine=None):
        e = engine or self.engine()
        if not e:
            return {"installed": False, "logged_in": False}
        if not shutil.which(e, path=env_now()["PATH"]):
            r = {"installed": False, "logged_in": False}
        elif e == "claude":
            rc, out = await self.sh("claude", "auth", "status", "--json")
            m = re.search(r"\{.*\}", out, re.S)
            d = {}
            if m:
                try:
                    d = json.loads(m.group(0))
                except ValueError:
                    pass
            r = {"installed": True, "logged_in": rc == 0 and d.get("loggedIn", True), "method": d.get("authMethod"),
                 "account": d.get("email") or "", "plan": d.get("subscriptionType") or ""}
        else:
            rc, out = await self.sh("codex", "login", "status")
            r = {"installed": True, "logged_in": rc == 0, "method": "api_key" if "api key" in out.lower() else "chatgpt",
                 "account": "", "plan": ""}
        self.auth[e] = r
        return r

    async def status(self, fresh=False):
        e = self.engine()
        if e and (fresh or e not in self.auth or not self.auth[e].get("logged_in")):
            await self.check_auth()
        a = self.auth.get(e, {})
        return {"type": "status", "engine": e, "engine_name": ENGINES.get(e), "installed": a.get("installed", False),
                "logged_in": a.get("logged_in", False), "method": a.get("method"), "account": a.get("account"), "plan": a.get("plan"),
                "tasks": [self.public(t) for t in self.running.values()], "queued": len(self.queue), "installing": self.installing}

    @staticmethod
    def public(t):
        return {k: t.get(k) for k in ("id", "prompt", "state", "time", "text", "steps", "error", "cost", "engine",
                                      "conv", "commits", "ui_changed", "undone", "duration", "note")}

    # -------------------------------------------------------------- tasks
    async def ask(self, prompt, conv=None):
        prompt = prompt.strip()
        if not prompt:
            return {"error": "Type a request first"}
        st = await self.status()
        if not st["logged_in"]:
            return {"error": "Sign in to %s first" % (st["engine_name"] or "Claude Code or Codex")}
        conv = conv if isinstance(conv, str) and re.fullmatch(r"[0-9a-f]{6,32}", conv) else uuid.uuid4().hex[:10]
        t = {"id": uuid.uuid4().hex[:12], "conv": conv, "prompt": prompt, "state": "queued", "time": time.time(), "text": "", "steps": [],
             "engine": self.engine(), "commits": []}
        self.queue.append(t)
        self.emit({"type": "task", "task": self.public(t)})
        self.pump()
        return {"id": t["id"], "conv": conv}

    def pump(self):
        """Start everything that can start: one task per conversation, MAX_PARALLEL in total."""
        for t in list(self.queue):
            if len(self.running) >= MAX_PARALLEL:
                break
            if any(r["conv"] == t["conv"] for r in self.running.values()):
                continue
            self.queue.remove(t)
            self.running[t["id"]] = t
            asyncio.create_task(self.work(t))

    async def work(self, t):
        try:
            open(BUSY, "w").close()
            await self.run_task(t)
        except Exception as e:  # noqa: BLE001  a failed task must never take the service down
            t.update(state="failed", error=str(e))
        self.running.pop(t["id"], None)
        if not self.running:
            try:
                os.unlink(BUSY)
            except OSError:
                pass
        t["duration"] = time.time() - t["started"] if t.get("started") else 0
        os.makedirs(STATE, exist_ok=True)
        with open(TASKS, "a") as f:
            f.write(json.dumps(self.public(t)) + "\n")
        self.emit({"type": "task", "task": self.public(t)})
        self.pump()

    async def commit(self, t, msg):
        async with self.git:
            c = await asyncio.to_thread(ui_commit, msg)
        if c:
            t["commits"].append(c)

    async def run_task(self, t):
        e = t["engine"]
        t["state"], t["started"] = "running", time.time()
        if len(self.running) == 1:       # with others at work, pending edits are theirs
            async with self.git:
                await asyncio.to_thread(ui_commit, "before: " + t["prompt"])
        self.emit({"type": "task", "task": self.public(t)})
        conv = self.convs.setdefault(t["conv"], {})
        sid = conv.get(e)
        model = jload(UI + "/config.json", {}).get("model")
        ok = await self.run_engine(t, e, sid, model)
        if not ok and sid and t.get("retry_fresh"):
            t.update(text="", steps=[], error=None)
            await self.run_engine(t, e, None, model)
        await self.commit(t, t["prompt"])
        t["ui_changed"] = bool(t["commits"])
        if t["state"] == "running":
            t["state"] = "failed" if t.get("error") else "done"

    async def run_engine(self, t, e, sid, model):
        parser = ClaudeParser() if e == "claude" else CodexParser()
        env = {"MODUS_TASK": t["id"], "BROWSER": "modus-browser"}
        self.procs[t["id"]] = p = await asyncio.create_subprocess_exec(
            *build_argv(e, sid, model), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, env=env_now(**env), cwd=HOME, limit=64 << 20, start_new_session=True)
        p.stdin.write(t["prompt"].encode())
        await p.stdin.drain()
        p.stdin.close()
        errtail = []

        async def stderr():
            async for line in p.stderr:
                errtail.append(line.decode("utf-8", "replace").strip())
                del errtail[:-8]
        er = asyncio.create_task(stderr())
        got = False
        async for line in p.stdout:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            for ev in parser.feed(o):
                if ev["type"] == "text":
                    t["text"] += ev["delta"]
                elif ev["type"] == "step":
                    cur = next((x for x in t["steps"] if x["id"] == ev["id"]), None)
                    if cur:
                        cur.update({k: v for k, v in ev.items() if v not in (None, "") and k != "type"})
                        ev = dict(cur, type="step")
                    elif "title" in ev:
                        t["steps"].append({k: v for k, v in ev.items() if k != "type"})
                    else:
                        continue
                    if ev.get("status") in ("done", "failed") and ev.get("tool") not in ("Read", "Grep", "Glob", "WebSearch", "WebFetch"):
                        await self.commit(t, t["prompt"])     # as each step ends, so parallel tasks stay separable
                elif ev["type"] == "note":
                    t["note"] = ev["text"]
                elif ev["type"] == "result":
                    got = True
                    t["text"] = ev["text"] or t["text"]
                    t["cost"], t["error"] = ev["cost"], ev["error"]
                    continue
                self.emit(dict(ev, task=t["id"]))
        rc = await p.wait()
        await er
        self.procs.pop(t["id"], None)
        for x in t["steps"]:
            if x.get("status") == "running":
                x["status"] = "failed" if t["state"] == "cancelled" else "done"
        if parser.session:
            self.convs.setdefault(t["conv"], {}).update({e: parser.session, "time": time.time()})
            self.convs = dict(sorted(self.convs.items(), key=lambda kv: kv[1].get("time", time.time()))[-80:])
            jsave(STATE + "/conversations.json", self.convs)
        if t["state"] == "cancelled":
            return True
        if not got and rc:
            t["error"] = "\n".join(x for x in errtail if x) or "%s stopped unexpectedly (code %s)" % (ENGINES[e], rc)
        if t.get("error"):
            low = t["error"].lower()
            t["retry_fresh"] = "no conversation found" in low or "session" in low and "not found" in low
            if re.search(r"authenticat|log ?in|api key|401|unauthorized|expired", low):
                self.auth.pop(e, None)
                self.emit(await self.status(fresh=True))
            return False
        return True

    def cancel(self, tid=None, conv=None):
        """Stop one task, one conversation, or everything."""
        hit = lambda t: (not tid and not conv) or t["id"] == tid or (conv and t["conv"] == conv)
        for t in [q for q in self.queue if hit(q)]:
            self.queue.remove(t)
            t["state"] = "cancelled"
            self.emit({"type": "task", "task": self.public(t)})
        for t in [r for r in self.running.values() if hit(r)]:
            t["state"] = "cancelled"
            p = self.procs.get(t["id"])
            if p:
                def sig(s, pid=p.pid):
                    try:
                        os.killpg(pid, s)
                    except OSError:
                        pass
                sig(signal.SIGINT)
                asyncio.get_running_loop().call_later(4, lambda i=t["id"], p=p, sig=sig: self.procs.get(i) is p and sig(signal.SIGKILL))
        return {"ok": True}

    def history(self, n=60, conv=None):
        try:
            rows = [json.loads(x) for x in open(TASKS).readlines()]
        except (OSError, ValueError):
            rows = []
        if conv:
            rows = [r for r in rows if r.get("conv") == conv]
        rows = rows[-n:]
        undone = set(jload(STATE + "/undone.json", []))
        for r in rows:
            r["undone"] = r["id"] in undone
        return rows

    async def undo(self, tid=None):
        rows = [r for r in self.history(400) if r.get("commits") and not r["undone"]]
        r = next((x for x in rows if x["id"] == tid), None) if tid else (rows[-1] if rows else None)
        if not r:
            return {"error": "There is no desktop change to undo"}
        if self.running:
            return {"error": "Wait until the running requests finish, then undo"}

        def work():
            ui_commit("before undo")
            if not ui_revert(r["commits"]):
                return False
            git("commit", "-q", "--allow-empty", "-m", ("undo: " + r["prompt"])[:120])
            return True
        async with self.git:
            if not await asyncio.to_thread(work):
                return {"error": "Later changes touch the same thing. Undo those first."}
        jsave(STATE + "/undone.json", jload(STATE + "/undone.json", []) + [r["id"]])
        self.emit({"type": "history"})
        return {"ok": True, "undone": r["prompt"]}

    # -------------------------------------------------------------- engine setup
    async def install(self, e):
        if self.installing:
            return
        self.installing = True
        try:
            await (self.install_claude() if e == "claude" else self.install_codex())
            self.prepare(e)
            self.conf["engine"] = e
            self.save_conf()
            await self.check_auth(e)
            self.emit({"type": "install", "engine": e, "done": True, "progress": 100})
        except Exception as ex:  # noqa: BLE001
            self.emit({"type": "install", "engine": e, "error": str(ex) or "Download failed"})
        finally:
            self.installing = False
            self.emit(await self.status())

    def progress(self, e, pct, msg):
        self.emit({"type": "install", "engine": e, "progress": pct, "message": msg})

    async def install_claude(self):
        """Anthropic's official native installer (verifies the binary checksum itself)."""
        if shutil.which("claude", path=env_now()["PATH"]):
            return
        e = "claude"
        self.progress(e, 2, "Contacting downloads.claude.ai")
        tmp = RT + "/modus/claude-install.sh"
        rc, out = await self.sh("curl", "-fsSL", "--proto", "=https", "--retry", "3", "-o", tmp, "https://claude.ai/install.sh", timeout=120)
        if rc:
            raise RuntimeError("Could not reach claude.ai. Check the connection and try again.")
        p = await asyncio.create_subprocess_exec("bash", tmp, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.STDOUT, env=env_now(), cwd=HOME)
        outp = asyncio.create_task(p.stdout.read())
        while p.returncode is None:
            size = sum(os.path.getsize(f) for f in glob.glob(HOME + "/.claude/downloads/*") if os.path.isfile(f))
            self.progress(e, min(88, 4 + size / 2.9e6), "Downloading Claude Code")
            try:
                await asyncio.wait_for(asyncio.shield(p.wait()), 0.4)
            except asyncio.TimeoutError:
                pass
        out = (await outp).decode("utf-8", "replace")
        if p.returncode or not shutil.which("claude", path=env_now()["PATH"]):
            raise RuntimeError("Installation failed\n" + "\n".join(out.strip().splitlines()[-4:]))
        self.progress(e, 95, "Finishing")

    async def install_codex(self):
        """Official GitHub release, verified against the published SHA-256 digest."""
        if shutil.which("codex", path=env_now()["PATH"]):
            return
        e, name = "codex", "codex-x86_64-unknown-linux-musl.tar.gz"
        self.progress(e, 2, "Contacting github.com")
        tmp = RT + "/modus/" + name

        def work():
            req = urllib.request.Request("https://api.github.com/repos/openai/codex/releases/latest", headers={"User-Agent": "modus"})
            rel = json.load(urllib.request.urlopen(req, timeout=30))
            asset = next(a for a in rel["assets"] if a["name"] == name)
            digest = (asset.get("digest") or "").removeprefix("sha256:")
            if len(digest) != 64:
                raise RuntimeError("The release has no checksum, so it was not installed")
            h, n, last = hashlib.sha256(), 0, 0
            with urllib.request.urlopen(asset["browser_download_url"], timeout=60) as r, open(tmp, "wb") as f:
                while chunk := r.read(1 << 18):
                    f.write(chunk)
                    h.update(chunk)
                    n += len(chunk)
                    if time.time() - last > .3:
                        last = time.time()
                        loop.call_soon_threadsafe(self.progress, e, 4 + 84 * n / asset["size"], "Downloading Codex")
            if h.hexdigest() != digest:
                raise RuntimeError("The download did not match its checksum, so it was not installed")
            os.makedirs(BIN, exist_ok=True)
            with tarfile.open(tmp) as tf:
                m = next(m for m in tf.getmembers() if m.isfile() and os.path.basename(m.name).startswith("codex"))
                with tf.extractfile(m) as src, open(BIN + "/codex.new", "wb") as dst:
                    shutil.copyfileobj(src, dst)
            os.chmod(BIN + "/codex.new", 0o755)
            os.replace(BIN + "/codex.new", BIN + "/codex")
            os.unlink(tmp)
        loop = asyncio.get_running_loop()
        try:
            await asyncio.to_thread(work)
        except (OSError, StopIteration) as ex:
            raise RuntimeError("Could not download Codex. Check the connection and try again.") from ex

    def prepare(self, e):
        """First-run preferences, so the interactive terminal opens straight into a working session."""
        if e == "claude":
            p = HOME + "/.claude.json"
            d = jload(p, {})
            d["hasCompletedOnboarding"] = True
            d.setdefault("projects", {}).setdefault(HOME, {})["hasTrustDialogAccepted"] = True
            jsave(p, d)
        else:
            os.makedirs(HOME + "/.codex", exist_ok=True)
            p = HOME + "/.codex/AGENTS.md"
            if not os.path.exists(p) and os.path.exists(GUIDE):
                shutil.copy(GUIDE, p)
            c = HOME + "/.codex/config.toml"
            if not os.path.exists(c):
                with open(c, "w") as f:
                    f.write('sandbox_mode = "workspace-write"\napproval_policy = "on-request"\ncli_auth_credentials_store = "file"\n\n'
                            '[sandbox_workspace_write]\nnetwork_access = true\n\n[projects."%s"]\ntrust_level = "trusted"\n' % HOME)

    async def login(self, e, method, key=None):
        self.conf["engine"] = e
        self.conf["method"] = method
        self.save_conf()
        self.prepare(e)
        self.login_stop()
        if method == "key":
            key = (key or "").strip()
            if not key:
                return {"error": "Paste your API key first"}
            return await self.login_key(e, key)
        argv = {"claude": ["claude", "auth", "login", "--console" if method == "console" else "--claudeai"],
                "codex": ["codex", "login"] + (["--device-auth"] if method == "device" else [])}[e]
        asyncio.create_task(self.login_run(e, argv))
        return {"ok": True}

    async def login_key(self, e, key):
        if e == "claude":
            # a real one-word request is the only way to know the key works; nothing is stored until it does
            rc, out = await self.sh("claude", "-p", "--output-format", "json", "--max-turns", "1", "Reply with: ok", timeout=60,
                                    ANTHROPIC_API_KEY=key, CLAUDE_CODE_MAX_RETRIES="1")
            m = re.search(r"\{.*\}", out, re.S)
            res = {}
            try:
                res = json.loads(m.group(0)) if m else {}
            except ValueError:
                pass
            if rc or res.get("is_error"):
                return {"error": "That key was not accepted. " + (str(res.get("result") or "") or out.strip()[-160:] or "No answer from the service.")}
            os.makedirs(CONF + "/keys", mode=0o700, exist_ok=True)
            fd = os.open(CONF + "/keys/claude", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(key)
            p = HOME + "/.claude/settings.json"
            d = jload(p, {})
            d["apiKeyHelper"] = "/usr/lib/modus/apikey.sh claude"
            jsave(p, d)
        else:
            p = await asyncio.create_subprocess_exec("codex", "login", "--with-api-key", stdin=asyncio.subprocess.PIPE,
                                                     stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, env=env_now())
            out, _ = await p.communicate(key.encode() + b"\n")
            if p.returncode:
                return {"error": "That key was not accepted. " + out.decode("utf-8", "replace").strip()[-200:]}
        self.emit(await self.status(fresh=True))
        return {"ok": True, "logged_in": True}

    def forget_key(self):
        try:
            os.unlink(CONF + "/keys/claude")
        except OSError:
            pass
        p = HOME + "/.claude/settings.json"
        d = jload(p, {})
        if d.pop("apiKeyHelper", None):
            jsave(p, d)

    async def login_run(self, e, argv):
        """Runs the engine's own sign-in under a terminal; it opens the browser and waits for the callback."""
        import pty
        self.forget_key() if e == "claude" else None
        pid, fd = pty.fork()
        if pid == 0:
            env = env_now(BROWSER="/usr/bin/modus-browser", TERM="xterm-256color", COLUMNS="2000")
            os.chdir(HOME)
            try:
                os.execvpe(argv[0], argv, env)
            finally:
                os._exit(127)
        import fcntl
        import struct
        import termios
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 2000, 0, 0))
        self.login_proc, self.login_fd = pid, fd
        buf, sent = "", None
        loop = asyncio.get_running_loop()
        while True:
            try:
                data = await loop.run_in_executor(None, os.read, fd, 4096)
            except OSError:
                break
            if not data:
                break
            buf = (buf + data.decode("utf-8", "replace"))[-40000:]
            clean = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)|\r", "", buf)
            m = re.search(r"https://[^\s\x1b]+", clean)
            code = re.search(r"\b[A-Z0-9]{4}-[A-Z0-9]{4,5}\b", clean)
            cur = (m.group(0) if m else None, code.group(0) if code else None)
            if m and cur != sent:
                sent = cur
                self.emit({"type": "login", "url": cur[0], "code": cur[1]})
        try:
            _, st = os.waitpid(pid, 0)
            rc = os.waitstatus_to_exitcode(st)
        except ChildProcessError:
            rc = 1
        if self.login_proc != pid:
            return
        self.login_proc = self.login_fd = None
        os.close(fd)
        st = await self.status(fresh=True)
        clean = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\r", "", buf).strip()
        if st["logged_in"]:
            self.emit({"type": "login", "done": True})
        else:
            self.emit({"type": "login", "error": "Sign-in did not finish. " + (clean.splitlines()[-1][:160] if rc and clean else "")})
        self.emit(st)

    def login_stop(self):
        if self.login_proc:
            try:
                os.kill(self.login_proc, signal.SIGTERM)
            except OSError:
                pass
            self.login_proc = None

    def login_code(self, code):
        if self.login_fd is None:
            return {"error": "Start the sign-in again"}
        os.write(self.login_fd, code.strip().encode() + b"\r")
        return {"ok": True}

    async def logout(self):
        e = self.engine()
        if e == "claude":
            self.forget_key()
            await self.sh("claude", "auth", "logout")
        elif e == "codex":
            await self.sh("codex", "logout")
        self.auth.pop(e, None)
        st = await self.status(fresh=True)
        self.emit(st)
        return {"ok": True}

    # -------------------------------------------------------------- server
    async def client(self, r, w):
        try:
            while line := await r.readline():
                try:
                    q = json.loads(line)
                except ValueError:
                    break
                op = q.get("op")
                if op == "subscribe":
                    self.subs.add(w)
                    res = await self.status()
                elif op == "status":
                    res = await self.status(fresh=q.get("fresh", False))
                elif op == "ask":
                    res = await self.ask(str(q.get("prompt", "")), q.get("conv"))
                elif op == "cancel":
                    res = self.cancel(q.get("id"), q.get("conv"))
                elif op == "history":
                    res = {"type": "history-list", "tasks": await asyncio.to_thread(self.history, 60, q.get("conv"))}
                elif op == "undo":
                    res = await self.undo(q.get("id"))
                elif op == "install":
                    if q.get("engine") in ENGINES:
                        asyncio.create_task(self.install(q["engine"]))
                    res = {"ok": True}
                elif op == "use":
                    if q.get("engine") in ENGINES:
                        self.conf["engine"] = q["engine"]
                        self.save_conf()
                    res = await self.status(fresh=True)
                    self.emit(res)
                elif op == "login":
                    res = await self.login(q.get("engine"), q.get("method"), q.get("key")) if q.get("engine") in ENGINES else {"error": "Pick an engine"}
                elif op == "login-code":
                    res = self.login_code(str(q.get("code", "")))
                elif op == "login-cancel":
                    self.login_stop()
                    res = {"ok": True}
                elif op == "logout":
                    res = await self.logout()
                else:
                    res = {"error": "Unknown operation"}
                if "rid" in q:
                    res = dict(res, rid=q["rid"])
                w.write(json.dumps(res).encode() + b"\n")
                await w.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            self.subs.discard(w)
            w.close()

    async def main(self):
        os.makedirs(os.path.dirname(SOCK), mode=0o700, exist_ok=True)
        os.makedirs(STATE, exist_ok=True)
        if os.path.exists(BUSY):
            os.unlink(BUSY)
        try:
            os.unlink(SOCK)
        except FileNotFoundError:
            pass
        if self.engine() in ENGINES:
            self.prepare(self.engine())
        srv = await asyncio.start_unix_server(self.client, SOCK, limit=16 << 20)
        os.chmod(SOCK, 0o600)
        async with srv:
            await srv.serve_forever()


if __name__ == "__main__":
    asyncio.run(Agent().main())

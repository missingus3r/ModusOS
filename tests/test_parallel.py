"""Several conversations at once: scheduling, separable undo, cancel. Uses a fake engine and a real git repository."""
import asyncio, json, os, sys, tempfile, unittest
H = tempfile.mkdtemp(); os.environ["HOME"] = H; os.environ["XDG_RUNTIME_DIR"] = H + "/rt"; os.makedirs(H + "/rt/modus"); os.makedirs(H + "/.modus"); os.makedirs(H + "/.local/bin")
open(H + "/.modus/a.txt", "w").write("a\n"); open(H + "/.modus/b.txt", "w").write("b\n")
with open(H + "/.local/bin/claude", "w") as f:
    f.write('''#!/usr/bin/env python3
import sys, json, time, os
if "auth" in sys.argv: print(json.dumps({"loggedIn": True})); sys.exit()
p = sys.stdin.read(); out = lambda o: print(json.dumps(o), flush=True)
sid = sys.argv[sys.argv.index("--resume") + 1] if "--resume" in sys.argv else "s-" + str(os.getpid())
out({"type": "system", "subtype": "init", "session_id": sid})
for w in p.split(";"):
    v = w.split()
    if v[0] == "sleep": time.sleep(float(v[1])); continue
    i = "t%d" % time.time_ns()
    out({"type": "assistant", "session_id": sid, "message": {"content": [{"type": "tool_use", "id": i, "name": "Bash", "input": {"command": w}}]}})
    open(os.path.expanduser("~/.modus/" + v[1]), "a").write(v[2] + chr(10))
    out({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": i, "content": "ok"}]}}); time.sleep(.5)
out({"type": "result", "subtype": "success", "is_error": False, "result": "done " + sid, "session_id": sid})
''')
os.chmod(H + "/.local/bin/claude", 0o755)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../overlay/usr/lib/modus"))
import agentd as A
rd = lambda f: open(H + "/.modus/" + f).read()

class T(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        for f in ("a", "b"): open(f"{H}/.modus/{f}.txt", "w").write(f + "\n")
        A.ui_commit("base"); self.g = A.Agent(); self.g.conf = {"engine": "claude"}
    async def drain(self):
        while self.g.running or self.g.queue: await asyncio.sleep(.05)
    async def test_parallel_and_separate_undo(self):
        t0 = asyncio.get_event_loop().time()
        a = await self.g.ask("w a.txt A;sleep 1"); await asyncio.sleep(.25); b = await self.g.ask("sleep 0.2;w b.txt B;sleep .5")
        await asyncio.sleep(.3); self.assertEqual(len(self.g.running), 2)
        self.assertNotEqual(a["conv"], b["conv"])
        await self.drain(); self.assertLess(asyncio.get_event_loop().time() - t0, 2.6)
        rows = {r["id"]: r for r in self.g.history()}
        self.assertEqual((len(rows[a["id"]]["commits"]), len(rows[b["id"]]["commits"])), (1, 1))
        r = await self.g.undo(a["id"]); self.assertTrue(r.get("ok"), r)
        self.assertEqual((rd("a.txt"), rd("b.txt")), ("a\n", "b\nB\n"))
        self.assertFalse(os.path.exists(A.BUSY))
    async def test_same_conversation_queues_and_resumes(self):
        a = await self.g.ask("sleep .4"); b = await self.g.ask("sleep .1", a["conv"])
        await asyncio.sleep(.1); self.assertEqual((len(self.g.running), len(self.g.queue)), (1, 1))
        await self.drain(); t = {r["id"]: r for r in self.g.history()}
        self.assertEqual(t[a["id"]]["text"], t[b["id"]]["text"])     # same engine session
    async def test_cancel_one_conversation(self):
        a = await self.g.ask("sleep 5"); b = await self.g.ask("sleep .6"); await asyncio.sleep(.4)
        self.g.cancel(conv=a["conv"]); await self.drain(); t = {r["id"]: r for r in self.g.history()}
        self.assertEqual((t[a["id"]]["state"], t[b["id"]]["state"]), ("cancelled", "done"))
    async def test_undo_conflict_is_refused(self):
        a = await self.g.ask("w a.txt ONE"); await self.drain(); b = await self.g.ask("w a.txt TWO"); await self.drain()
        r = await self.g.undo(a["id"]); self.assertIn("error", r); self.assertIn("TWO", rd("a.txt"))
        self.assertTrue((await self.g.undo(b["id"])).get("ok")); self.assertTrue((await self.g.undo(a["id"])).get("ok")); self.assertEqual(rd("a.txt"), "a\n")
    async def test_limit(self):
        for _ in range(8): await self.g.ask("sleep .8")
        await asyncio.sleep(.2); self.assertEqual((len(self.g.running), len(self.g.queue)), (A.MAX_PARALLEL, 2)); await self.drain()
unittest.main()

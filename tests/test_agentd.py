import sys, os, unittest, json
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../overlay/usr/lib/modus"))
import agentd as A

def feed(p, lines):
    out = []
    for l in lines: out += p.feed(l)
    return out

class Claude(unittest.TestCase):
    def test_flow(self):
        p = A.ClaudeParser()
        ev = feed(p, [
            {"type":"system","subtype":"init","session_id":"s1"},
            {"type":"stream_event","event":{"type":"content_block_start","content_block":{"type":"text"}},"session_id":"s1"},
            {"type":"stream_event","event":{"type":"content_block_delta","delta":{"type":"text_delta","text":"Hel"}}},
            {"type":"stream_event","event":{"type":"content_block_delta","delta":{"type":"text_delta","text":"lo"}}},
            {"type":"assistant","message":{"content":[{"type":"text","text":"Hello"},{"type":"tool_use","id":"t1","name":"Bash","input":{"command":"modus root --why 'Install VLC' -- apt-get install -y vlc"}}]},"session_id":"s1"},
            {"type":"user","message":{"content":[{"type":"tool_result","tool_use_id":"t1","content":[{"type":"text","text":"ok"}]}]}},
            {"type":"result","subtype":"success","is_error":False,"result":"Done","total_cost_usd":0.1,"session_id":"s1"}])
        self.assertEqual("".join(e["delta"] for e in ev if e["type"]=="text"), "Hello")
        steps=[e for e in ev if e["type"]=="step"]
        self.assertEqual(steps[0]["title"], "Install VLC"); self.assertEqual(steps[1]["status"], "done")
        self.assertEqual(ev[-1]["error"], None); self.assertEqual(p.session, "s1")
    def test_error(self):
        ev = feed(A.ClaudeParser(), [{"type":"result","subtype":"success","is_error":True,"result":"Invalid API key"}])
        self.assertEqual(ev[-1]["error"], "Invalid API key")
    def test_subagent_hidden(self):
        self.assertEqual(feed(A.ClaudeParser(), [{"type":"assistant","parent_tool_use_id":"x","message":{"content":[{"type":"text","text":"hi"}]}}]), [])

class Codex(unittest.TestCase):
    def test_flow(self):
        p = A.CodexParser()
        ev = feed(p, [{"type":"thread.started","thread_id":"th"},{"type":"turn.started"},
            {"type":"item.started","item":{"id":"i1","type":"command_execution","command":"bash -lc ls","status":"in_progress"}},
            {"type":"item.completed","item":{"id":"i1","type":"command_execution","command":"bash -lc ls","status":"completed"}},
            {"type":"item.completed","item":{"id":"i3","type":"agent_message","text":"Two files."}},
            {"type":"turn.completed","usage":{"input_tokens":1}}])
        self.assertEqual(p.session,"th"); self.assertEqual(ev[0]["title"],"ls"); self.assertEqual(ev[1]["status"],"done")
        self.assertEqual(ev[-1]["text"],"Two files.")
    def test_fail(self):
        self.assertEqual(feed(A.CodexParser(),[{"type":"turn.failed","error":{"message":"boom"}}])[-1]["error"],"boom")

class Argv(unittest.TestCase):
    def test_argv(self):
        self.assertEqual(A.build_argv("claude","abc")[-2:],["--resume","abc"])
        self.assertIn("-p", A.build_argv("claude",None))
        self.assertEqual(A.build_argv("codex",None)[:2],["codex","exec"])
        self.assertEqual(A.build_argv("codex","q")[-3:],["resume","q","-"])
        self.assertFalse(any("bypass" in x or "dangerous" in x for e in ("claude","codex") for x in A.build_argv(e,None)))
unittest.main()

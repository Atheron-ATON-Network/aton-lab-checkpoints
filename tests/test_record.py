"""record.py against fake aton_status answers (no network): it appends a NEW certified checkpoint once, refuses a wrong
chain or genesis, never goes backwards, and keeps latest.json equal to the last line."""
import io, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import record  # noqa: E402

G = "0x26ccba764189b6c3764f13671fd6824e13e5d34c3faac54e801c99746a4822f2"
def status(h, ci=None, chain=28667, gen=G, mode="verify", anchored=True):
    return {"network": "atheron-lab", "chainId": chain, "height": (ci or h * 3) + 10, "tipTime": "2026-12-07T19:20:17Z",
            "finality": "included", "finalityGenesis": gen,
            "finalized": {"height": h, "id": "0x" + ("%064x" % h), "epoch": 4, "chainIndex": ci or h * 3,
                          "blockTime": "2026-12-07T19:20:00Z", "lagS": 20, "anchored": anchored, "mode": mode}}

class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
    def run_with(self, s):
        out = io.StringIO()
        rc = record.run(self.d, lambda: s, now=lambda: "2026-12-07T19:21:00Z", out=out)
        return rc, out.getvalue()
    def lines(self):
        p = os.path.join(self.d, "checkpoints", "28667", "2026-12-07.jsonl")
        if not os.path.exists(p): return []
        with open(p) as fh: return [json.loads(l) for l in fh]
    def test_new_checkpoint_appended_once(self):
        self.assertEqual(self.run_with(status(100))[0], 0)
        self.assertEqual(self.run_with(status(100))[0], 0)
        self.assertEqual([r["height"] for r in self.lines()], [100])
        with open(os.path.join(self.d, "checkpoints", "28667", "latest.json")) as fh: latest = json.load(fh)
        self.assertEqual(latest, self.lines()[-1])
        self.assertEqual(latest["read_at"], "2026-12-07T19:21:00Z")
    def test_next_checkpoint_appended(self):
        self.run_with(status(100)); self.run_with(status(101))
        self.assertEqual([r["height"] for r in self.lines()], [100, 101])
    def test_wrong_chain_refused(self):
        rc, o = self.run_with(status(100, chain=28662))
        self.assertNotEqual(rc, 0); self.assertIn("STOP", o); self.assertEqual(self.lines(), [])
    def test_wrong_genesis_refused(self):
        rc, o = self.run_with(status(100, gen="0x" + "74" * 32))
        self.assertNotEqual(rc, 0); self.assertEqual(self.lines(), [])
    def test_never_backwards(self):
        self.run_with(status(100)); rc, o = self.run_with(status(99))
        self.assertEqual(rc, 0); self.assertIn("older", o); self.assertEqual([r["height"] for r in self.lines()], [100])
    def test_not_verify_or_not_anchored_refused(self):
        self.assertNotEqual(self.run_with(status(100, mode="shadow"))[0], 0)
        self.assertNotEqual(self.run_with(status(100, anchored=False))[0], 0)
        self.assertEqual(self.lines(), [])

if __name__ == "__main__":
    unittest.main()

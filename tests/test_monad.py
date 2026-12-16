"""record.py v7: the Monad leg (Shawn 12 Dec, the coordinator 15 Dec 19:09Z (C)): the same AtonAnchor contract on Monad
mainnet (chain 143), read from Monad itself exactly as Base is (two RPCs agree, idOf on the second); each anchor goes to
monad_anchors.jsonl and a receipts.jsonl line (monad_anchor_tx, monad_block, leg monad). Fakes only."""
import io, json, os, sys, tempfile, unittest
sys.path[:0] = [os.path.join(os.path.dirname(__file__), "..", "scripts"), os.path.dirname(os.path.abspath(__file__))]
import record  # noqa: E402
from test_every import Explorer, status  # noqa: E402
from test_base import Base, ADDR, DEPLOY, btx  # noqa: E402

class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.c = os.path.join(self.d, "checkpoints", "28667"); os.makedirs(self.c)
        record.NOTARY_FROM = record.BASE_FROM = record.BASE_ANCHOR = None
        record.MONAD_ANCHOR, record.MONAD_ANCHOR_FROM_BLOCK = ADDR, DEPLOY
        for f in ("latest.json", "cursor.json"):
            with open(os.path.join(self.c, f), "w") as fh: json.dump({"height": 110}, fh)
    def tearDown(self):
        record.MONAD_ANCHOR = record.MONAD_ANCHOR_FROM_BLOCK = None
    def go(self, monad):
        out, ex = io.StringIO(), Explorer(range(1, 111))
        rpcs = [monad, monad] if isinstance(monad, Base) else monad
        rc = record.run(self.d, lambda: status(110), now=lambda: "2026-12-15T20:00:00Z", out=out, page=ex.page, anchor=ex.anchor,
                        base=[], monad=rpcs)
        return rc, out.getvalue()
    def read(self, f):
        p = os.path.join(self.c, f)
        if not os.path.exists(p): return None
        with open(p) as fh: return [json.loads(l) for l in fh] if f.endswith(".jsonl") else json.load(fh)

    def test_a_monad_anchor_is_read_from_monad_and_lands_in_receipts(self):
        rc, o = self.go(Base([(DEPLOY + 3, 104), (DEPLOY + 9, 108)], DEPLOY + 50, chain="0x8f"))
        self.assertEqual(rc, 0, o)
        self.assertEqual([x["height"] for x in self.read("monad_anchors.jsonl") or []], [104, 108])
        r = [x for x in self.read("receipts.jsonl") or [] if x.get("leg") == "monad"]
        self.assertEqual([(x["height"], x["monad_anchor_tx"], x["monad_block"]) for x in r], [(104, btx(104), DEPLOY + 3), (108, btx(108), DEPLOY + 9)])
        self.assertEqual(self.read("monad_cursor.json"), {"block": DEPLOY + 50})

    def test_base_is_not_read_as_monad(self):
        b = Base([(DEPLOY + 3, 104)], DEPLOY + 50)  # chain 0x2105
        rc, o = self.go(b)
        self.assertEqual(rc, 0, o); self.assertIsNone(self.read("monad_anchors.jsonl")); self.assertIn("Monad", o)

    def test_one_hostile_monad_rpc_cannot_write_an_anchor(self):
        liar, honest = Base([(DEPLOY + 3, 104)], DEPLOY + 50, chain="0x8f"), Base([], DEPLOY + 50, chain="0x8f")
        rc, o = self.go([liar, honest])
        self.assertEqual(rc, 0, o); self.assertIsNone(self.read("monad_anchors.jsonl")); self.assertIn("DISPUTED", o)

    def test_anchors_json_sets_the_monad_leg_and_the_known_rpcs_carry_caps(self):
        record.MONAD_ANCHOR = record.MONAD_ANCHOR_FROM_BLOCK = None
        with open(os.path.join(self.d, "anchors.json"), "w") as fh: json.dump({"monad_anchor": ADDR, "monad_anchor_from_block": DEPLOY}, fh)
        self.go(Base([(DEPLOY + 3, 104)], DEPLOY + 50, chain="0x8f"))
        self.assertEqual((record.MONAD_ANCHOR, record.MONAD_ANCHOR_FROM_BLOCK), (ADDR, DEPLOY))
        caps = {r.url: r.span for r in record.monad_rpcs()}
        self.assertEqual(caps.get("https://rpc2.monad.xyz"), 10000); self.assertEqual(caps.get("https://rpc3.monad.xyz"), 1000)

    def test_no_monad_anchor_means_no_monad_call(self):
        record.MONAD_ANCHOR = None
        b = Base([(DEPLOY + 3, 104)], DEPLOY + 50, chain="0x8f")
        self.go(b)
        self.assertEqual(b.calls, [])

    def test_the_agreeing_pair_must_be_two_operators(self):
        # security-ops 20:02Z M1: every monad.xyz RPC is one operator, so their agreement is one party's word
        a, b = Base([(DEPLOY + 3, 104)], DEPLOY + 50, chain="0x8f"), Base([(DEPLOY + 3, 104)], DEPLOY + 50, chain="0x8f")
        a.url, b.url = "https://rpc2.monad.xyz", "https://rpc3.monad.xyz"
        rc, o = self.go([a, b])
        self.assertEqual(rc, 0, o); self.assertIsNone(self.read("monad_anchors.jsonl")); self.assertIn("one operator", o)
        c = Base([(DEPLOY + 3, 104)], DEPLOY + 50, chain="0x8f"); c.url = "https://infra.originstake.com/monad/evm"
        self.setUp(); rc, o = self.go([a, b, c])  # rpc3 is passed over for the other operator
        self.assertEqual([x["height"] for x in self.read("monad_anchors.jsonl") or []], [104])
        self.assertEqual(record.operator("https://base-rpc.publicnode.com"), "publicnode.com")
        self.assertEqual(record.operator("https://infra.originstake.com/monad/evm"), "originstake.com")

    def test_a_height_both_legs_anchor_must_agree(self):
        # security-ops 20:02Z M2 / security-ops-chain ANM3: the two legs compared; a mismatch shows no Monad anchor
        with open(os.path.join(self.c, "base_anchors.jsonl"), "w") as fh:
            fh.write(json.dumps({"height": 104, "base_checkpoint_id": "0x" + "11" * 32, "aton_notary_tx": "0x" + "22" * 32,
                                 "base_anchor_tx": "0x" + "33" * 32, "base_block": 7}) + "\n")
            from test_base import leaf, ntx
            fh.write(json.dumps({"height": 108, "base_checkpoint_id": leaf(108), "aton_notary_tx": ntx(108),
                                 "base_anchor_tx": "0x" + "44" * 32, "base_block": 8}) + "\n")
        rc, o = self.go(Base([(DEPLOY + 3, 104), (DEPLOY + 9, 108), (DEPLOY + 11, 109)], DEPLOY + 50, chain="0x8f"))
        self.assertEqual(rc, 0, o)
        r = {x["height"]: x for x in self.read("receipts.jsonl") or [] if x.get("leg") == "monad"}
        self.assertNotIn(104, r, "a mismatch shows no Monad anchor")
        self.assertEqual((r[108]["compared"], r[109]["compared"]), (True, False))
        f = [x for x in self.read("failures.jsonl") or [] if x.get("leg") == "compare"]
        self.assertEqual([x["height"] for x in f], [104])

if __name__ == "__main__":
    unittest.main()

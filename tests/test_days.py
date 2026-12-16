"""record.py v7.1 (the coordinator 16 Dec 16:40Z (A), Shawn: 'no Base tx ids in the github checkpoint files'): every
checkpoint line in the day files carries what covers it: base_anchor_tx + base_block + base_covered_by + base_link, the
Notary tx + notary_link, and the Monad fields ('not anchored yet' until the Monad leg runs); a receipt that lands later is
filled INTO its day-file line (receipts.jsonl stays the append-only log); latest.json names the newest anchor per leg."""
import io, json, os, sys, tempfile, unittest
sys.path[:0] = [os.path.join(os.path.dirname(__file__), "..", "scripts"), os.path.dirname(os.path.abspath(__file__))]
import record  # noqa: E402
from test_every import Explorer, status  # noqa: E402
from test_ranges import Ex, ROOT, TX, BLK  # noqa: E402

class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.c = os.path.join(self.d, "checkpoints", "28667"); os.makedirs(self.c)
        record.NOTARY_FROM = record.BASE_FROM = None
        record.BASE_ANCHOR, record.BASE_ANCHOR_FROM_BLOCK = "0x" + "ab" * 20, 1000
        for f, v in (("latest.json", {"height": 100}), ("cursor.json", {"height": 100}), ("base_cursor.json", {"block": 5000})):
            with open(os.path.join(self.c, f), "w") as fh: json.dump(v, fh)
        with open(os.path.join(self.c, "base_receipts.json"), "w") as fh: json.dump({"backfilled_at": "x", "count": 0}, fh)
        with open(os.path.join(self.c, "base_ranges.json"), "w") as fh: json.dump({"wait": [], "narrow_requeued": True}, fh)
    def tearDown(self):
        record.BASE_ANCHOR = record.BASE_ANCHOR_FROM_BLOCK = None
    def go(self, top, ex):
        out = io.StringIO()
        rc = record.run(self.d, lambda: status(top), now=lambda: "2026-12-16T17:00:00Z", out=out, page=ex.page, anchor=ex.anchor, base=[])
        return rc, out.getvalue()
    def rows(self):
        out = {}
        for f in sorted(os.listdir(self.c)):
            if f[:4].isdigit():
                with open(os.path.join(self.c, f)) as fh:
                    for l in fh: r = json.loads(l); out[r["height"]] = r
        return out
    def read(self, f):
        p = os.path.join(self.c, f)
        if not os.path.exists(p): return None
        with open(p) as fh: return [json.loads(l) for l in fh] if f.endswith(".jsonl") else json.load(fh)

    def test_a_new_line_carries_every_leg_field(self):
        self.go(103, Ex(range(1, 104), []))
        r = self.rows()[103]
        for k in ("base_anchor_tx", "base_block", "base_covered_by", "base_link", "notary_tx", "notary_link",
                  "monad_anchor_tx", "monad_block", "monad_covered_by", "monad_link"):
            self.assertIn(k, r, k)
        self.assertEqual(r["monad_anchor_tx"], "not anchored yet")

    def test_a_base_range_that_lands_later_is_filled_into_the_day_lines(self):
        self.go(110, Ex(range(1, 111), []))  # rows 101..110 recorded, no anchor yet
        self.assertEqual(self.rows()[105]["base_anchor_tx"], "not anchored yet")
        with open(os.path.join(self.c, "base_anchors.jsonl"), "w") as fh:
            for t in (100, 110): fh.write(json.dumps({"height": t, "base_anchor_tx": TX(t), "base_block": BLK(t), "base_checkpoint_id": ROOT(t)}) + "\n")
        with open(os.path.join(self.c, "base_ranges.json"), "w") as fh: json.dump({"wait": [100, 110], "narrow_requeued": True, "gaps_requeued": True}, fh)
        self.go(110, Ex(range(1, 111), [(91, 100), (101, 110)]))
        r = self.rows()
        self.assertEqual((r[105]["base_anchor_tx"], r[105]["base_block"], r[105]["base_covered_by"]), (TX(110), BLK(110), 110))
        self.assertEqual(r[105]["base_link"], "https://basescan.org/tx/" + TX(110))
        self.assertEqual(sum(1 for f in os.listdir(self.c) if f[:4].isdigit() for _ in open(os.path.join(self.c, f))), 10, "filled in place, no line added")
        L = self.read("latest.json")
        self.assertEqual((L["newest_base"]["height"], L["newest_base"]["tx"]), (110, TX(110)))
        self.assertEqual(L["newest_monad"], "not anchored yet")

    def test_the_existing_days_are_backfilled_once_from_receipts_jsonl(self):
        self.go(105, Ex(range(1, 106), []))
        with open(os.path.join(self.c, "receipts.jsonl"), "a") as fh:
            fh.write(json.dumps({"height": 102, "base_anchor_tx": TX(103), "base_block": BLK(103), "base_range": [101, 103], "leg": "base"}) + "\n")
            fh.write(json.dumps({"height": 104, "notary_tx": "0x" + "ab" * 32}) + "\n")
            fh.write(json.dumps({"height": 104, "base_anchor_tx": "not anchored yet", "base_block": "not anchored yet"}) + "\n")
        os.remove(os.path.join(self.c, "days_filled.json"))
        self.go(105, Ex(range(1, 106), []))
        r = self.rows()
        self.assertEqual((r[102]["base_anchor_tx"], r[102]["base_covered_by"]), (TX(103), 103))
        self.assertEqual(r[104]["notary_tx"], "0x" + "ab" * 32)
        self.assertEqual(r[104]["notary_link"], "https://explorer.aton-chain.com/lab/tx/0x" + "ab" * 32)
        self.assertEqual(r[104]["base_anchor_tx"], "not anchored yet")
        self.assertTrue(os.path.exists(os.path.join(self.c, "days_filled.json")))

    def test_the_monad_link_is_pinned_by_chain_id_not_the_environment(self):
        # security-ops 16:49Z L1/L2: a published link base cannot be steered by whoever runs it; Monad mainnet is chain 143
        self.assertEqual(record.TX_URL_BY_CHAIN[143], "https://monadscan.com/tx/")
        self.assertEqual(record.MONAD_TX_URL, record.TX_URL_BY_CHAIN[int(record.MONAD_CHAIN, 16)])
        import importlib
        os.environ["ATON_MONAD_TX_URL"] = "https://evil.example/tx/"
        try:
            r2 = importlib.reload(record)
            self.assertEqual(r2.MONAD_TX_URL, "https://monadscan.com/tx/")
        finally:
            os.environ.pop("ATON_MONAD_TX_URL", None); importlib.reload(record)

    def test_newest_gives_a_placeholder_alone(self):
        # security-ops 16:49Z: _newest must not glue a link base onto a placeholder
        with open(os.path.join(self.c, "monad_anchors.jsonl"), "w") as fh:
            fh.write(json.dumps({"height": 5, "monad_anchor_tx": "not anchored yet", "monad_block": "not anchored yet"}) + "\n")
        self.assertEqual(record._newest(self.c, "monad_anchors.jsonl", "monad_anchor_tx", "https://monadscan.com/tx/")["link"], "not anchored yet")

if __name__ == "__main__":
    unittest.main()

"""record.py v6.8: one Base anchor covers a range of checkpoints (Shawn 11 Dec 11:19Z (2)); the explorer's verified 'base'
object names the range, and each height in it gets a Base receipt, kept only if the explorer's tx, block and root equal
the anchor this repo read from Base itself, and a height inside the range names the same tx. Fakes only."""
import io, json, os, sys, tempfile, unittest
sys.path[:0] = [os.path.join(os.path.dirname(__file__), "..", "scripts"), os.path.dirname(os.path.abspath(__file__))]
import record  # noqa: E402
from test_every import Explorer, status  # noqa: E402

ROOT = lambda to: "0x%064x" % (to * 7 + 1)
TX = lambda to: "0x%064x" % (to * 11 + 3)
BLK = lambda to: 70000000 + to

class Ex(Explorer):
    """The explorer, with /anchor's 'base' object: ranges (from, to), each anchored on Base by one tx."""
    def __init__(self, have, ranges, lie=None, down=()):
        super().__init__(have, anchors={}); self.ranges, self.lie, self.down, self.asked = ranges, lie or {}, set(down), []
    def anchor(self, h):
        self.asked.append(h)
        if h in self.down: return {"status": "unread", "reason": "HTTP 500"}
        for f, t in self.ranges:
            if f <= h <= t:
                b = {"status": "verified", "from": f, "to": t, "tx": TX(t), "block": BLK(t), "base_root": ROOT(t), "reason": None}
                b.update(self.lie.get(h, {}))
                return {"height": h, "status": "not_anchored", "base": b}
        return {"height": h, "status": "not_anchored", "base": {"status": "not_anchored"}}

class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.c = os.path.join(self.d, "checkpoints", "28667"); os.makedirs(self.c)
        record.NOTARY_FROM = record.BASE_FROM = None
        record.BASE_ANCHOR, record.BASE_ANCHOR_FROM_BLOCK = "0x" + "ab" * 20, 1000
        for f, v in (("latest.json", {"height": 130}), ("cursor.json", {"height": 130}), ("base_cursor.json", {"block": 5000})):
            with open(os.path.join(self.c, f), "w") as fh: json.dump(v, fh)
        with open(os.path.join(self.c, "base_receipts.json"), "w") as fh: json.dump({"backfilled_at": "x", "count": 0}, fh)
    def tearDown(self):
        record.BASE_ANCHOR = record.BASE_ANCHOR_FROM_BLOCK = None
    def ledger(self, *tos):
        with open(os.path.join(self.c, "base_anchors.jsonl"), "a") as fh:
            for t in tos: fh.write(json.dumps({"height": t, "base_anchor_tx": TX(t), "base_block": BLK(t), "base_checkpoint_id": ROOT(t)}) + "\n")
    def go(self, ex):
        out = io.StringIO()
        rc = record.run(self.d, lambda: status(130), now=lambda: "2026-12-15T06:30:00Z", out=out, page=ex.page, anchor=ex.anchor, base=[])
        return rc, out.getvalue()
    def read(self, f):
        p = os.path.join(self.c, f)
        if not os.path.exists(p): return None
        with open(p) as fh: return [json.loads(l) for l in fh] if f.endswith(".jsonl") else json.load(fh)
    def base_receipts(self):
        return {r["height"]: (r["base_anchor_tx"], r["base_block"]) for r in (self.read("receipts.jsonl") or []) if r.get("leg") == "base"}

    def test_every_height_of_a_verified_range_gets_its_base_receipt(self):
        self.ledger(100, 110, 120)
        rc, o = self.go(Ex(range(1, 131), [(91, 100), (101, 110), (111, 120)]))
        self.assertEqual(rc, 0, o)
        got = self.base_receipts()
        self.assertEqual(sorted(got), [100] + list(range(101, 121)), "each height of both ranges; the first anchor its own height")
        self.assertEqual(got[105], (TX(110), BLK(110))); self.assertEqual(got[111], (TX(120), BLK(120)))
        self.assertEqual(self.read("base_ranges.json")["wait"], [])

    def test_an_explorer_range_that_does_not_match_base_is_a_failure_and_fills_nothing(self):
        self.ledger(100, 110, 120)
        rc, o = self.go(Ex(range(1, 131), [(91, 100), (101, 110), (111, 120)], lie={110: {"base_root": "0x" + "11" * 32}, 115: {"tx": "0x" + "22" * 32}}))
        self.assertEqual(rc, 0, o)
        self.assertEqual(sorted(self.base_receipts()), [100])
        f = self.read("failures.jsonl")
        self.assertIsNotNone(f, "no failure written")
        self.assertEqual(sorted((x["height"], x["leg"]) for x in f), [(110, "base"), (120, "base")])

    def test_an_unread_explorer_keeps_the_range_waiting(self):
        self.ledger(100, 110)
        self.go(Ex(range(1, 131), [(91, 100), (101, 110)], down={110}))
        self.assertEqual(sorted(self.base_receipts()), [100]); self.assertEqual(self.read("base_ranges.json")["wait"], [110])
        self.go(Ex(range(1, 131), [(91, 100), (101, 110)]))
        self.assertEqual(sorted(self.base_receipts()), list(range(100, 111)))

    def test_a_range_above_the_newest_recorded_height_waits(self):
        self.ledger(120, 140)
        self.go(Ex(range(1, 131), [(101, 120), (121, 140)]))
        self.assertEqual(sorted(self.base_receipts()), [120]); self.assertEqual(self.read("base_ranges.json")["wait"], [140])

    def test_at_most_RANGES_A_RUN_and_never_twice(self):
        record.RANGES_A_RUN = 2
        self.ledger(103, 106, 109)
        ex = Ex(range(1, 131), [(101, 103), (104, 106), (107, 109)])
        self.go(ex)
        self.assertEqual(sorted(self.base_receipts()), list(range(103, 107)))
        self.go(ex); self.go(ex)
        self.assertEqual(sorted(self.base_receipts()), list(range(103, 110)))
        hs = [r["height"] for r in self.read("receipts.jsonl") if r.get("leg") == "base"]
        self.assertEqual(len(hs), len(set(hs)), "never twice")
        record.RANGES_A_RUN = 20

    def test_a_range_start_the_ledger_does_not_confirm_fills_nothing(self):
        # the reviewer 06:50Z MED + security-ops P1: 'from' must be the previous Base anchor's height + 1, by the ledger
        # alone (Base-read data); an explorer saying the range starts lower writes no receipt for heights never covered
        self.ledger(100, 110)
        rc, o = self.go(Ex(range(1, 131), [(91, 100), (95, 110)]))
        self.assertEqual(rc, 0, o)
        self.assertEqual(sorted(self.base_receipts()), [100])
        self.assertEqual([(x["height"], x["leg"]) for x in self.read("failures.jsonl")], [(110, "base")])

    def test_the_range_is_inclusive_as_the_live_explorer_serves_it(self):
        # security-ops P2: the live explorer (15 Dec 06:2xZ) serves 115228 in [114961, 115228] and 115229 in
        # [115229, 115411]: inclusive, from = the previous anchor's height + 1
        self.ledger(115228, 115411)
        with open(os.path.join(self.c, "latest.json"), "w") as fh: json.dump({"height": 115500}, fh)
        with open(os.path.join(self.c, "cursor.json"), "w") as fh: json.dump({"height": 115500}, fh)
        out = io.StringIO(); ex = Ex(range(115400, 115501), [(114961, 115228), (115229, 115411)])
        record.run(self.d, lambda: status(115500), now=lambda: "2026-12-15T06:30:00Z", out=out, page=ex.page, anchor=ex.anchor, base=[])
        got = self.base_receipts()
        self.assertEqual(got[115229], (TX(115411), BLK(115411))); self.assertEqual(got[115228], (TX(115228), BLK(115228)))
        self.assertEqual(sorted(h for h in got if h > 115228), list(range(115229, 115412)))

    def test_a_narrower_range_fills_from_the_explorers_start_never_lower(self):
        # 16 Dec: early anchors' explorer ranges start ABOVE the ledger's start (the poster skipped heights); those are a
        # smaller claim, so [from, to] is filled; a start below the ledger's is still a failure (no over-claim)
        self.ledger(100, 110)
        rc, o = self.go(Ex(range(1, 131), [(91, 100), (105, 110)]))
        self.assertEqual(rc, 0, o)
        self.assertEqual(sorted(self.base_receipts()), [100] + list(range(105, 111)))
        self.assertIsNone(self.read("failures.jsonl"))

    def test_the_span_a_narrower_range_skips_is_written_down(self):
        # the reviewer 02:25Z LOW-CK1: heights from the ledger's start to the explorer's start - 1 get no receipt; write
        # each such span to base_gaps.jsonl so a wrong explorer 'from' can never hide a gap
        self.ledger(100, 110)
        self.go(Ex(range(1, 131), [(91, 100), (105, 110)]))
        g = self.read("base_gaps.jsonl")
        self.assertIsNotNone(g, "no base_gaps.jsonl")
        self.assertEqual([(x["from"], x["to"], x["anchor"]) for x in g], [(101, 104, 110)])

    def test_a_range_filled_before_v6_11_gets_its_gap_span_once(self):
        self.ledger(100, 110)
        with open(os.path.join(self.c, "base_ranges.json"), "w") as fh: json.dump({"wait": [], "narrow_requeued": True}, fh)
        with open(os.path.join(self.c, "failures.jsonl"), "w") as fh:
            fh.write(json.dumps({"height": 110, "leg": "base", "reason": "the explorer's Base range does not equal the anchor read from Base (start by the ledger 101): {}", "seen_at": "x"}) + "\n")
        with open(os.path.join(self.c, "receipts.jsonl"), "w") as fh:
            for h in range(105, 111): fh.write(json.dumps({"height": h, "base_anchor_tx": TX(110), "base_block": BLK(110), "leg": "base"}) + "\n")
        ex = Ex(range(1, 131), [(91, 100), (105, 110)])
        self.go(ex); self.go(ex)
        self.assertEqual([(x["from"], x["to"]) for x in self.read("base_gaps.jsonl") or []], [(101, 104)])
        self.assertEqual(sorted(self.base_receipts()), list(range(105, 111)), "no receipt twice")

    def test_the_ranges_refused_before_are_requeued_once(self):
        self.ledger(100, 110)
        with open(os.path.join(self.c, "base_ranges.json"), "w") as fh: json.dump({"wait": [], "updated_at": "x"}, fh)
        with open(os.path.join(self.c, "failures.jsonl"), "w") as fh:
            fh.write(json.dumps({"height": 110, "leg": "base", "reason": "the explorer's Base range does not equal the anchor read from Base (start by the ledger 101): {}", "seen_at": "x"}) + "\n")
        ex = Ex(range(1, 131), [(91, 100), (105, 110)])
        self.go(ex)
        self.assertEqual(sorted(self.base_receipts()), list(range(105, 111)))
        self.go(ex)  # once: not requeued again
        self.assertEqual(ex.asked.count(110), 1)

if __name__ == "__main__":
    unittest.main()

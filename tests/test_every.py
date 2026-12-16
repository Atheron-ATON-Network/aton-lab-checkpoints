"""record.py v2 (every checkpoint, both receipts) against fakes: no network."""
import io, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import record  # noqa: E402

G = "0x26ccba764189b6c3764f13671fd6824e13e5d34c3faac54e801c99746a4822f2"
def cid(h): return "0x%064x" % (h * 7919)
def status(h, chain=28667, gen=G, id_=None):
    return {"chainId": chain, "finalityGenesis": gen, "height": h * 3 + 10,
            "finalized": {"height": h, "id": id_ or cid(h), "epoch": 4, "chainIndex": h * 3, "blockTime": "2026-12-08T05:00:00Z",
                          "lagS": 20, "anchored": True, "mode": "verify"}}
def item(h, receipts=None):
    it = {"height": h, "id": cid(h), "epoch": 4, "recorded_block": h * 3, "recorded_time": 1796688000 + h, "signers": 4,
          "set_size": 5, "share_bp": 8000}
    it.update(receipts or {})
    return it

class Explorer:
    """Serves /v1/checkpoints?before=&limit= newest first, like the live API; 'have' are the heights it holds."""
    def __init__(self, have, receipts=None, anchors=None):
        self.have, self.receipts, self.calls = sorted(have), receipts or {}, 0
        self.anchors = anchors  # None: the endpoint does not exist yet (404); else height -> the /anchor answer
    def anchor(self, h):
        if self.anchors is None: return None
        return self.anchors.get(h, {"height": h, "status": "not_anchored", "reason": None, "notary_tx": None})
    def page(self, before, limit):
        self.calls += 1
        hs = [h for h in self.have if before is None or h < before][::-1][:limit]
        return [item(h, self.receipts.get(h)) for h in hs]

class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.c = os.path.join(self.d, "checkpoints", "28667")
        record.NOTARY_FROM = record.BASE_FROM = 0  # both legs live from the start, unless a test says otherwise
        record.BASE_ANCHOR = None  # v6's Base reader is tested in test_base.py
    def run_with(self, st, ex, pages=30):
        out = io.StringIO()
        rc = record.run(self.d, lambda: st, now=lambda: "2026-12-08T05:30:00Z", out=out, page=ex.page, max_pages=pages, anchor=ex.anchor)
        return rc, out.getvalue()
    def lines(self, name=None):
        rows = []
        for f in sorted(os.listdir(self.c)) if os.path.isdir(self.c) else []:
            if f.endswith(".jsonl") and f[:4].isdigit() and (name is None or f == name):
                with open(os.path.join(self.c, f)) as fh: rows += [json.loads(l) for l in fh]
        return rows
    def read(self, f):
        p = os.path.join(self.c, f)
        if not os.path.exists(p): return None
        with open(p) as fh: return [json.loads(l) for l in fh] if f.endswith(".jsonl") else json.load(fh)
    def seed(self, h):
        os.makedirs(self.c, exist_ok=True)
        with open(os.path.join(self.c, "latest.json"), "w") as fh: json.dump({"height": h, "id": cid(h)}, fh)

    def test_first_run_records_the_newest_only(self):
        rc, o = self.run_with(status(100), Explorer(range(1, 101)))
        self.assertEqual(rc, 0, o); self.assertEqual([r["height"] for r in self.lines()], [100])
    def test_every_checkpoint_since_the_last_in_order(self):
        self.seed(100)
        rc, o = self.run_with(status(350), Explorer(range(1, 351)))
        self.assertEqual(rc, 0, o); self.assertEqual([r["height"] for r in self.lines()], list(range(101, 351)))
        self.assertEqual(self.read("latest.json")["height"], 350)
    def test_page_cap_keeps_order_and_resumes(self):
        self.seed(100)
        self.run_with(status(350), Explorer(range(1, 351)), pages=1)
        self.assertEqual(self.read("latest.json")["height"], 200)
        self.run_with(status(350), Explorer(range(1, 351)), pages=30)
        self.assertEqual([r["height"] for r in self.lines()], list(range(101, 351)))
    def test_explorer_and_node_disagree_stops(self):
        self.seed(100)
        rc, o = self.run_with(status(150, id_="0x" + "ab" * 32), Explorer(range(1, 151)))
        self.assertNotEqual(rc, 0); self.assertIn("STOP", o); self.assertEqual(self.lines(), [])
    def test_a_gap_is_written_not_hidden(self):
        self.seed(100)
        rc, o = self.run_with(status(110), Explorer([h for h in range(1, 111) if h not in (104, 105)]))
        self.assertEqual(rc, 0, o)
        self.assertEqual([r["height"] for r in self.lines()], [101, 102, 103, 106, 107, 108, 109, 110])
        self.assertEqual(self.read("gaps.jsonl"), [{"from": 104, "to": 105, "seen_at": "2026-12-08T05:30:00Z"}])
    def test_receipts_inline_or_pending_then_back_filled(self):
        self.seed(100)
        r = {"notary_tx": "0x" + "11" * 32, "base_anchor_tx": "0x" + "22" * 32, "base_block": 39000001}
        self.run_with(status(103), Explorer(range(1, 104), receipts={101: r}))
        rows = {x["height"]: x for x in self.lines()}
        self.assertEqual(rows[101]["base_anchor_tx"], r["base_anchor_tx"]); self.assertEqual(rows[101]["notary_tx"], r["notary_tx"])
        self.assertEqual(rows[102]["base_anchor_tx"], "pending"); self.assertEqual(rows[103]["notary_tx"], "pending")
        self.assertEqual(self.read("pending.json"), [102, 103])
        self.run_with(status(103), Explorer(range(1, 104), receipts={101: r, 102: r, 103: {"notary_tx": r["notary_tx"]}}))
        self.assertEqual([x["height"] for x in self.read("receipts.jsonl")], [102])
        self.assertEqual(self.read("pending.json"), [103])
        self.assertEqual([x["height"] for x in self.lines()], [101, 102, 103], "history lines are never rewritten")
    def test_a_late_receipt_line_carries_no_placeholder(self):
        # 15 Dec: a late Notary fill wrote base_anchor_tx 'not anchored yet' for a height whose Base receipt was already
        # in receipts.jsonl; a receipt line now carries only what landed
        record.NOTARY_FROM, record.BASE_FROM = 101, None
        self.seed(100)
        self.run_with(status(101), Explorer(range(1, 102)))
        ex = Explorer(range(1, 102), anchors={101: {"height": 101, "status": "anchored", "notary_tx": "0x" + "ab" * 32, "anchored_at": 5}})
        self.run_with(status(101), ex)
        r = self.read("receipts.jsonl")
        self.assertIsNotNone(r, "no receipt line written")
        self.assertEqual([x["height"] for x in r], [101])
        self.assertNotIn("base_anchor_tx", r[0]); self.assertNotIn("base_block", r[0])
        self.assertEqual(r[0]["notary_tx"], "0x" + "ab" * 32)

    def test_wrong_chain_or_genesis_still_refused(self):
        self.assertNotEqual(self.run_with(status(100, chain=28662), Explorer(range(1, 101)))[0], 0)
        self.assertNotEqual(self.run_with(status(100, gen="0x" + "74" * 32), Explorer(range(1, 101)))[0], 0)
        self.assertEqual(self.lines(), [])

    def test_back_fill_reads_at_most_its_page_budget_oldest_first(self):
        self.seed(100)
        self.run_with(status(1100), Explorer(range(1, 1101)))
        self.assertEqual(len(self.read("pending.json")), 1000)
        r = {"notary_tx": "0x" + "11" * 32, "base_anchor_tx": "0x" + "22" * 32, "base_block": 1}
        ex = Explorer(range(1, 1101), receipts={h: r for h in range(101, 1101)})
        record.BACKFILL_PAGES = 2
        try: self.run_with(status(1100), ex)
        finally: record.BACKFILL_PAGES = 10
        self.assertEqual([x["height"] for x in self.read("receipts.jsonl")], list(range(101, 301)))
        self.assertEqual(self.read("pending.json"), list(range(301, 1101)))
        self.assertLessEqual(ex.calls, 3)
    def test_a_250_height_hole_is_one_gap_and_the_run_moves_past_it(self):
        self.seed(100)
        rc, o = self.run_with(status(400), Explorer([h for h in range(1, 401) if not 101 <= h <= 350]))
        self.assertEqual(rc, 0, o)
        self.assertEqual([r["height"] for r in self.lines()], list(range(351, 401)))
        self.assertEqual(self.read("gaps.jsonl"), [{"from": 101, "to": 350, "seen_at": "2026-12-08T05:30:00Z"}])
        self.assertEqual(self.read("cursor.json")["height"], 400)
        rc, o = self.run_with(status(400), Explorer([h for h in range(1, 401) if not 101 <= h <= 350]))
        self.assertEqual(len(self.read("gaps.jsonl")), 1, "a rerun writes the hole once")
    def test_a_hole_at_the_end_of_the_list_advances_the_cursor(self):
        self.seed(100)
        self.run_with(status(300), Explorer([h for h in range(1, 301) if h <= 150 or h > 300] + [300]))
        self.assertEqual(self.read("gaps.jsonl")[0], {"from": 151, "to": 299, "seen_at": "2026-12-08T05:30:00Z"})
        self.assertEqual(self.read("cursor.json")["height"], 300)
    def test_the_explorer_behind_the_node_is_waited_for_not_a_gap(self):
        self.seed(100)
        self.run_with(status(500), Explorer(range(1, 201)))
        self.assertEqual([r["height"] for r in self.lines()], list(range(101, 201)))
        self.assertIsNone(self.read("gaps.jsonl"))
        self.assertEqual(self.read("cursor.json")["height"], 200)
    def test_a_malformed_receipt_stops_the_run(self):
        self.seed(100)
        for bad in ({"notary_tx": "0x1234"}, {"base_anchor_tx": "0x" + "zz" * 32}, {"base_block": "39000001"}, {"base_block": 0}):
            rc, o = self.run_with(status(101), Explorer(range(1, 102), receipts={101: bad}))
            self.assertNotEqual(rc, 0, bad); self.assertIn("STOP", o)
        self.assertEqual(self.lines(), [])
    def test_before_a_leg_starts_its_receipt_is_not_anchored_yet_and_not_pending(self):
        record.NOTARY_FROM, record.BASE_FROM = None, 102
        self.seed(100)
        self.run_with(status(103), Explorer(range(1, 104)))
        rows = {x["height"]: x for x in self.lines()}
        self.assertEqual(rows[101]["base_anchor_tx"], "not anchored yet"); self.assertEqual(rows[101]["notary_tx"], "not anchored yet")
        self.assertEqual(rows[102]["base_anchor_tx"], "pending"); self.assertEqual(rows[102]["notary_tx"], "not anchored yet")
        self.assertEqual(self.read("pending.json"), [102, 103])
    # chain-explorer #68: the per-height /v1/checkpoints/<h>/anchor, the notary proof verified by the explorer
    def test_an_anchored_checkpoint_gets_its_verified_notary_tx(self):
        self.seed(100)
        tx = "0x" + "ab" * 32
        self.run_with(status(102), Explorer(range(1, 103), anchors={101: {"height": 101, "status": "anchored", "notary_tx": tx, "anchored_at": 1796750000}}))
        rows = {x["height"]: x for x in self.lines()}
        self.assertEqual(rows[101]["notary_tx"], tx); self.assertEqual(rows[101]["notary_anchored_at"], 1796750000)
        self.assertEqual(rows[102]["notary_tx"], "pending")
    def test_a_proof_that_does_not_verify_stays_pending_and_is_logged(self):
        record.NOTARY_FROM = None  # even before the leg's start is pinned: a proof exists, so it is tracked
        self.seed(100)
        self.run_with(status(101), Explorer(range(1, 102), anchors={101: {"height": 101, "status": "does_not_verify", "reason": "another block", "notary_tx": "0x" + "ab" * 32}}))
        r = self.lines()[0]
        self.assertEqual(r["notary_tx"], "pending", "never written for good on one read")
        self.assertEqual([(x["height"], x["leg"], x["reason"]) for x in self.read("failures.jsonl")], [(101, "notary", "another block")])
        self.assertEqual(self.read("pending.json"), [101])
    def test_does_not_verify_then_anchored_ends_anchored_with_one_failure_line(self):
        record.BASE_FROM = None  # only the notary leg is live
        self.seed(100)
        dnv = {101: {"height": 101, "status": "does_not_verify", "reason": "index lag", "notary_tx": None}}
        self.run_with(status(101), Explorer(range(1, 102), anchors=dnv))
        tx = "0x" + "ef" * 32
        self.run_with(status(101), Explorer(range(1, 102), anchors={101: {"height": 101, "status": "anchored", "notary_tx": tx, "anchored_at": 2}}))
        self.assertEqual([(x["height"], x["notary_tx"]) for x in self.read("receipts.jsonl")], [(101, tx)])
        self.assertEqual(len(self.read("failures.jsonl")), 1)
        # v7.1 (the coordinator 16 Dec 16:40Z (A)): the day-file line is now FILLED IN PLACE when the receipt lands;
        # receipts.jsonl stays the append-only log (and git keeps the earlier line)
        self.assertEqual(self.lines()[0]["notary_tx"], "0x" + "ef" * 32, "the landed receipt is folded into the day line")
    def test_does_not_verify_past_48_hours_is_written_final(self):
        record.BASE_FROM = None
        self.seed(100)
        dnv = {101: {"height": 101, "status": "does_not_verify", "reason": "posted by someone else", "notary_tx": None}}
        self.run_with(status(101), Explorer(range(1, 102), anchors=dnv))
        later = io.StringIO()
        record.run(self.d, lambda: status(101), now=lambda: "2026-12-12T00:00:00Z", out=later, page=Explorer(range(1, 102), anchors=dnv).page,
                   anchor=Explorer(range(1, 102), anchors=dnv).anchor)
        fin = self.read("receipts.jsonl")
        self.assertEqual([(x["height"], x["notary_tx"], x.get("final")) for x in fin], [(101, "does not verify: posted by someone else", True)])
        self.assertEqual(self.read("pending.json"), [])
    def test_a_429_is_retried_once_and_any_other_failure_leaves_the_height_pending(self):
        import urllib.error
        calls, slept = [], []
        def fake_get(url, body=None):
            calls.append(url)
            if len(calls) == 1: raise urllib.error.HTTPError(url, 429, "busy", {"Retry-After": "2"}, None)
            return {"height": 101, "status": "anchored", "notary_tx": "0x" + "12" * 32, "anchored_at": 3}
        old = record._get; record._get = fake_get
        try:
            a = record.anchor(101, sleep=slept.append)
            self.assertEqual((a["status"], slept), ("anchored", [2]))
            record._get = lambda url, body=None: (_ for _ in ()).throw(urllib.error.HTTPError(url, 502, "bad", {}, None))
            self.assertEqual(record.anchor(102, sleep=slept.append)["status"], "unread")
        finally:
            record._get = old
        self.seed(100)
        ex = Explorer(range(1, 102)); ex.anchor = lambda h: {"status": "unread", "reason": "HTTP 502"}
        rc, o = self.run_with(status(101), ex)
        self.assertEqual(rc, 0, o); self.assertEqual(self.lines()[0]["notary_tx"], "pending"); self.assertEqual(self.read("pending.json"), [101])
    def test_an_anchored_answer_records_what_the_explorer_did_not_check(self):
        self.seed(100)
        self.run_with(status(101), Explorer(range(1, 102), anchors={101: {"height": 101, "status": "anchored", "notary_tx": "0x" + "ab" * 32, "anchored_at": 1, "not_checked": "the certificate hash"}}))
        self.assertEqual(self.lines()[0]["notary_not_checked"], "the certificate hash")
    def test_no_anchor_endpoint_yet_keeps_the_list_behaviour(self):
        self.seed(100)
        self.run_with(status(101), Explorer(range(1, 102)))
        self.assertEqual(self.lines()[0]["notary_tx"], "pending")
    def test_a_malformed_anchored_tx_stops_the_run(self):
        self.seed(100)
        rc, o = self.run_with(status(101), Explorer(range(1, 102), anchors={101: {"height": 101, "status": "anchored", "notary_tx": "0x12"}}))
        self.assertNotEqual(rc, 0); self.assertIn("STOP", o); self.assertEqual(self.lines(), [])
    def test_a_pending_checkpoint_is_filled_from_the_anchor_endpoint(self):
        record.BASE_FROM = None  # only the notary leg is live
        self.seed(100)
        self.run_with(status(101), Explorer(range(1, 102), anchors={}))
        self.assertEqual(self.read("pending.json"), [101])
        tx = "0x" + "cd" * 32
        self.run_with(status(101), Explorer(range(1, 102), anchors={101: {"height": 101, "status": "anchored", "notary_tx": tx, "anchored_at": 1}}))
        self.assertEqual([(x["height"], x["notary_tx"]) for x in self.read("receipts.jsonl")], [(101, tx)])
        self.assertEqual(self.read("pending.json"), [])
    # the explorer's index holes (read live 8 Dec: 55964..55997, 57844..57883): re-read for 48 h, filled heights recorded late
    def test_a_hole_the_explorer_re_indexes_is_recorded_late_and_closes(self):
        self.seed(100)
        holes = [h for h in range(1, 121) if not 104 <= h <= 110]
        self.run_with(status(120), Explorer(holes))
        self.assertEqual(self.read("open_gaps.json"), [{"from": 104, "to": 110, "seen_at": "2026-12-08T05:30:00Z"}])
        self.run_with(status(120), Explorer(range(1, 121)))
        late = [x for x in self.lines() if x.get("late")]
        self.assertEqual([x["height"] for x in late], list(range(104, 111)))
        self.assertEqual(self.read("open_gaps.json"), [])
    def test_a_partly_re_indexed_hole_keeps_its_remainder_open(self):
        self.seed(100)
        self.run_with(status(120), Explorer([h for h in range(1, 121) if not 104 <= h <= 110]))
        self.run_with(status(120), Explorer([h for h in range(1, 121) if not 107 <= h <= 110]))
        self.assertEqual([x["height"] for x in self.lines() if x.get("late")], [104, 105, 106])
        self.assertEqual(self.read("open_gaps.json"), [{"from": 107, "to": 110, "seen_at": "2026-12-08T05:30:00Z"}])
    def test_an_open_gap_is_dropped_after_48_hours(self):
        self.seed(100)
        self.run_with(status(120), Explorer([h for h in range(1, 121) if not 104 <= h <= 110]))
        out = io.StringIO(); ex = Explorer(range(1, 121))
        record.run(self.d, lambda: status(120), now=lambda: "2026-12-12T00:00:00Z", out=out, page=ex.page, anchor=ex.anchor)
        self.assertEqual(self.read("open_gaps.json"), [])
        self.assertEqual([x for x in self.lines() if x.get("late")], [], "past the window: not re-read")
    def test_the_first_v5_run_seeds_open_gaps_from_recent_gaps_jsonl(self):
        self.seed(100)
        with open(os.path.join(self.c, "gaps.jsonl"), "w") as fh:
            fh.write(json.dumps({"from": 60, "to": 62, "seen_at": "2026-12-08T04:00:00Z"}) + "\n")
            fh.write(json.dumps({"from": 10, "to": 12, "seen_at": "2026-12-01T00:00:00Z"}) + "\n")
        self.run_with(status(100), Explorer(range(1, 101)))
        self.assertEqual([x["height"] for x in self.lines() if x.get("late")], [60, 61, 62])
        self.assertEqual(self.read("open_gaps.json"), [])
        self.run_with(status(100), Explorer(range(1, 101)))
        self.assertEqual([x["height"] for x in self.lines() if x.get("late")], [60, 61, 62], "a rerun records them once")
    def test_not_verify_or_not_anchored_refused(self):
        for k, v in (("mode", "shadow"), ("anchored", False)):
            st = status(100); st["finalized"][k] = v
            self.assertNotEqual(self.run_with(st, Explorer(range(1, 101)))[0], 0)
        self.assertEqual(self.lines(), [])

if __name__ == "__main__":
    unittest.main()

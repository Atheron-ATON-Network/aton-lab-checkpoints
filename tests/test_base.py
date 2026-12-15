"""record.py v6: the Base leg read from Base itself (AtonAnchor's Anchored events + idOf), against fakes: no network."""
import io, json, os, sys, tempfile, unittest
sys.path[:0] = [os.path.join(os.path.dirname(__file__), "..", "scripts"), os.path.dirname(os.path.abspath(__file__))]
import record  # noqa: E402
from test_every import Explorer, status  # noqa: E402

ADDR = "0x" + "ab" * 20
DEPLOY = 1000
def leaf(h): return "0x%064x" % (h * 104729 + 1)
def ntx(h): return "0x%064x" % (h * 31 + 5)
def btx(h): return "0x%064x" % (h * 17 + 3)

class Base:
    """A Base JSON-RPC: 'events' is a list of (block, height); idOf answers what the contract stores."""
    def __init__(self, events, finalized, chain="0x2105", id_of=None, down=False):
        self.events, self.finalized, self.chain, self.down = events, finalized, chain, down
        self.id_of = {h: leaf(h) for _, h in events} if id_of is None else id_of
        self.calls = []
    def log(self, b, h, addr=ADDR, data=None):
        return {"address": addr, "topics": [record.ANCHORED_TOPIC, "0x%064x" % h, leaf(h)], "data": data or ntx(h),
                "blockNumber": hex(b), "transactionHash": btx(h), "logIndex": "0x0", "removed": False}
    def __call__(self, method, params):
        self.calls.append(method)
        if self.down: raise record.BaseUnread("URLError")
        if method == "eth_chainId": return self.chain
        if method == "eth_getBlockByNumber":
            assert params[0] == "finalized"; return {"number": hex(self.finalized)}
        if method == "eth_getLogs":
            q = params[0]; lo, hi = int(q["fromBlock"], 16), int(q["toBlock"], 16)
            assert q["address"] == ADDR and q["topics"] == [record.ANCHORED_TOPIC] and hi - lo < getattr(self, "span", record.BASE_SPAN)
            return [self.log(b, h) for b, h in self.events if lo <= b <= hi]
        if method == "eth_call":
            assert params[0]["to"] == ADDR and params[0]["data"][:10] == record.ID_OF and params[1] == "finalized"
            return self.id_of.get(int(params[0]["data"][10:], 16), "0x" + "00" * 32)
        raise AssertionError(method)

class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.c = os.path.join(self.d, "checkpoints", "28667")
        record.NOTARY_FROM, record.BASE_FROM = None, 101
        record.BASE_ANCHOR, record.BASE_ANCHOR_FROM_BLOCK, record.BASE_CALLS, record.BASE_EVENTS = ADDR, DEPLOY, 25, 400
        os.makedirs(self.c); self.seed(100)
    def seed(self, h):
        with open(os.path.join(self.c, "latest.json"), "w") as fh: json.dump({"height": h}, fh)
        with open(os.path.join(self.c, "cursor.json"), "w") as fh: json.dump({"height": h}, fh)
    def go(self, top, base, at="2026-12-10T21:00:00Z", anchors=None):
        out = io.StringIO(); ex = Explorer(range(1, top + 1), anchors=anchors)
        rpcs = [base, base] if isinstance(base, Base) else base  # two RPCs must agree; an honest pair unless a test says so
        rc = record.run(self.d, lambda: status(top), now=lambda: at, out=out, page=ex.page, anchor=ex.anchor, base=rpcs)
        return rc, out.getvalue()
    def read(self, f):
        p = os.path.join(self.c, f)
        if not os.path.exists(p): return None
        with open(p) as fh: return [json.loads(l) for l in fh] if f.endswith(".jsonl") else json.load(fh)
    def rows(self):
        out = []
        for f in sorted(os.listdir(self.c)):
            if f[:4].isdigit():
                with open(os.path.join(self.c, f)) as fh: out += [json.loads(l) for l in fh]
        return out

    def test_base_events_fill_the_rows_and_the_base_ledger(self):
        b = Base([(DEPLOY + 10 + h, h) for h in range(101, 106)], DEPLOY + 500)
        rc, o = self.go(105, b)
        self.assertEqual(rc, 0, o)
        self.assertEqual([(r["height"], r["base_anchor_tx"], r["base_block"]) for r in self.rows()],
                         [(h, btx(h), DEPLOY + 10 + h) for h in range(101, 106)])
        led = self.read("base_anchors.jsonl")
        self.assertEqual([(x["height"], x["base_checkpoint_id"], x["aton_notary_tx"], x["base_anchor_tx"]) for x in led],
                         [(h, leaf(h), ntx(h), btx(h)) for h in range(101, 106)])
        self.assertEqual(self.read("base_cursor.json"), {"block": DEPLOY + 500})
        self.assertIn("5 Base anchor(s)", o)

    def test_backfill_from_the_deploy_block_in_windows_and_never_twice(self):
        fin = DEPLOY + 3 * record.BASE_SPAN + 5
        b = Base([(DEPLOY, 101), (DEPLOY + record.BASE_SPAN, 102), (fin, 103)], fin)
        self.go(103, b)
        self.assertEqual(b.calls.count("eth_getLogs"), 10)  # 4 windows from each of the two, + each one's probe
        self.assertEqual([x["height"] for x in self.read("base_anchors.jsonl")], [101, 102, 103])
        b2 = Base(b.events, fin); self.go(103, b2)
        self.assertEqual(b2.calls.count("eth_getLogs"), 2)  # the probes only
        self.assertEqual(len(self.read("base_anchors.jsonl")), 3)

    def test_the_call_cap_stops_and_the_next_run_resumes(self):
        record.BASE_CALLS = 2
        fin = DEPLOY + 5 * record.BASE_SPAN
        b = Base([(DEPLOY + 1, 101), (fin, 102)], fin)
        self.go(102, b)
        self.assertEqual(self.read("base_cursor.json"), {"block": DEPLOY + 2 * record.BASE_SPAN - 1})
        self.assertEqual([x["height"] for x in self.read("base_anchors.jsonl")], [101])
        record.BASE_CALLS = 25; self.go(102, Base(b.events, fin))
        self.assertEqual([x["height"] for x in self.read("base_anchors.jsonl")], [101, 102])
        self.assertEqual([x["height"] for x in self.read("receipts.jsonl")], [102])  # 102's row was pending, now filled

    def test_the_event_cap_ends_the_run_at_a_window_edge(self):
        record.BASE_EVENTS = 2
        b = Base([(DEPLOY + 1, 101), (DEPLOY + 2, 102), (DEPLOY + record.BASE_SPAN, 103)], DEPLOY + 3 * record.BASE_SPAN)
        self.go(103, b)
        self.assertEqual([x["height"] for x in self.read("base_anchors.jsonl")], [101, 102])
        self.assertEqual(self.read("base_cursor.json"), {"block": DEPLOY + record.BASE_SPAN - 1})
        record.BASE_EVENTS = 400

    def test_an_event_idOf_does_not_confirm_is_a_failure_never_anchored(self):
        b = Base([(DEPLOY + 1, 101), (DEPLOY + 2, 102)], DEPLOY + 9, id_of={101: leaf(101), 102: "0x" + "11" * 32})
        rc, o = self.go(102, b)
        self.assertEqual(rc, 0, o)
        self.assertEqual({r["height"]: r["base_anchor_tx"] for r in self.rows()}, {101: btx(101), 102: "pending"})
        f = self.read("failures.jsonl")
        self.assertEqual([(x["height"], x["leg"], x["base_anchor_tx"]) for x in f], [(102, "base", btx(102))])
        self.assertEqual([x["height"] for x in self.read("base_anchors.jsonl")], [101])

    def test_unreadable_base_keeps_its_cursor_and_the_notary_leg_goes_on(self):
        rc, o = self.go(102, Base([], DEPLOY, down=True))
        self.assertEqual(rc, 0, o)
        self.assertEqual([r["base_anchor_tx"] for r in self.rows()], ["pending", "pending"])
        self.assertIsNone(self.read("base_cursor.json")); self.assertIn("Base unread", o)

    def test_another_chain_is_not_read_as_base(self):
        b = Base([(DEPLOY + 1, 101)], DEPLOY + 9, chain="0x1")
        rc, o = self.go(101, b)
        self.assertEqual(rc, 0, o); self.assertNotIn("eth_getLogs", b.calls)
        self.assertIsNone(self.read("base_cursor.json")); self.assertIn("not Base", o)

    def test_an_event_before_its_checkpoint_is_recorded_is_joined_later(self):
        b = Base([(DEPLOY + 1, 101), (DEPLOY + 2, 104)], DEPLOY + 9)
        self.go(102, b)
        self.go(104, Base(b.events, DEPLOY + 20))
        self.assertEqual({r["height"]: r["base_anchor_tx"] for r in self.rows()},
                         {101: btx(101), 102: "pending", 103: "pending", 104: btx(104)})

    def test_base_known_while_notary_pending_lands_in_receipts_with_the_notary_tx(self):
        record.NOTARY_FROM = 101
        b = Base([(DEPLOY + 1, 101)], DEPLOY + 9)
        self.go(101, b)
        self.assertEqual(self.rows()[0]["notary_tx"], "pending"); self.assertEqual(self.rows()[0]["base_anchor_tx"], btx(101))
        self.go(101, Base(b.events, DEPLOY + 20), anchors={101: {"status": "anchored", "notary_tx": ntx(101), "anchored_at": 5}})
        r = self.read("receipts.jsonl")
        self.assertEqual([(x["height"], x["notary_tx"], x["base_anchor_tx"], x["base_block"]) for x in r],
                         [(101, ntx(101), btx(101), DEPLOY + 1)])
        self.assertEqual(self.read("base_known.json"), {})

    def test_one_hostile_rpc_cannot_write_a_base_anchor(self):
        # the reviewer 16:15Z MEDIUM: A serves a false event AND confirms it by its own idOf; B (honest) has no such event
        liar, honest = Base([(DEPLOY + 1, 101)], DEPLOY + 9), Base([], DEPLOY + 9)
        rc, o = self.go(101, [liar, honest])
        self.assertEqual(rc, 0, o); self.assertIn("DISPUTED", o)
        self.assertIsNone(self.read("base_anchors.jsonl")); self.assertIsNone(self.read("base_cursor.json"))
        self.assertEqual(self.rows()[0]["base_anchor_tx"], "pending")
        # the same lie with the liar second: still disputed, whichever order the RPCs answer in
        self.setUp(); rc, o = self.go(101, [honest, liar]); self.assertIn("DISPUTED", o)
        self.assertIsNone(self.read("base_anchors.jsonl"))

    def test_idOf_is_checked_on_the_other_rpc_not_the_one_the_logs_came_from(self):
        a = Base([(DEPLOY + 1, 101)], DEPLOY + 9)
        b = Base([(DEPLOY + 1, 101)], DEPLOY + 9, id_of={101: "0x" + "22" * 32})
        self.go(101, [a, b])
        self.assertIsNone(self.read("base_anchors.jsonl"))
        self.assertEqual([x["leg"] for x in self.read("failures.jsonl")], ["base"])
        self.assertNotIn("eth_call", a.calls); self.assertIn("eth_call", b.calls)

    def test_only_one_rpc_answering_reads_nothing(self):
        b = Base([(DEPLOY + 1, 101)], DEPLOY + 9)
        rc, o = self.go(101, [b, Base([], DEPLOY + 9, down=True)])
        self.assertEqual(rc, 0, o); self.assertIn("fewer than two", o); self.assertIsNone(self.read("base_anchors.jsonl"))
        self.assertIsNone(self.read("base_cursor.json"))

    def test_an_rpc_that_refuses_eth_getLogs_is_passed_over(self):
        class NoLogs(Base):
            def __call__(self, m, p):
                if m == "eth_getLogs": raise record.BaseUnread("429")
                return Base.__call__(self, m, p)
        good = Base([(DEPLOY + 1, 101)], DEPLOY + 9)
        rc, o = self.go(101, [NoLogs([], DEPLOY + 9), good, good])
        self.assertEqual([x["height"] for x in self.read("base_anchors.jsonl")], [101])

    def test_the_finalized_block_is_the_lower_of_the_two(self):
        self.go(101, [Base([(DEPLOY + 1, 101)], DEPLOY + 900), Base([(DEPLOY + 1, 101)], DEPLOY + 50)])
        self.assertEqual(self.read("base_cursor.json"), {"block": DEPLOY + 50})

    def test_a_base_anchor_for_an_already_recorded_height_lands_in_receipts(self):
        # 14 Dec: rows are recorded before the Base poster anchors them, and with no base_from they are not pending, so
        # the Base tx must reach receipts.jsonl directly (row 105209 read 'not anchored yet' with its anchor on Base)
        record.BASE_FROM = None
        self.go(103, Base([], DEPLOY + 5))
        self.go(104, Base([(DEPLOY + 7, 102)], DEPLOY + 9))
        self.assertIsNotNone(self.read("receipts.jsonl"), "no base receipt written for 102")
        self.assertEqual([(x["height"], x["base_anchor_tx"], x["base_block"], x["leg"]) for x in self.read("receipts.jsonl")],
                         [(102, btx(102), DEPLOY + 7, "base")])
        self.assertEqual({r["height"]: r["base_anchor_tx"] for r in self.rows()}[104], "not anchored yet")

    def test_the_base_anchors_already_read_are_backfilled_into_receipts_once(self):
        record.BASE_FROM = None
        self.go(105, Base([(DEPLOY + 7, 102)], DEPLOY + 9))  # 102 recorded in this run: its row carries it, no receipt
        self.assertTrue(os.path.exists(os.path.join(self.c, "base_receipts.json")), "no base_receipts.json mark written")
        os.remove(os.path.join(self.c, "base_receipts.json"))  # a repo from before this change
        with open(os.path.join(self.c, "base_anchors.jsonl"), "a") as fh:
            fh.write(json.dumps({"height": 103, "base_anchor_tx": btx(103), "base_block": DEPLOY + 8}) + "\n")
            fh.write(json.dumps({"height": 900, "base_anchor_tx": btx(900), "base_block": DEPLOY + 8}) + "\n")
        self.go(105, Base([(DEPLOY + 7, 102)], DEPLOY + 20))
        self.go(105, Base([(DEPLOY + 7, 102)], DEPLOY + 30))
        self.assertEqual([(x["height"], x["base_anchor_tx"]) for x in self.read("receipts.jsonl")],
                         [(102, btx(102)), (103, btx(103))])  # once each; 900 is not recorded yet, left to its row

    def test_a_backfill_cut_short_never_writes_a_base_receipt_twice(self):
        # renders-2 10:18Z LOW: a run killed after the backfill's receipts but before its mark reruns the backfill
        record.BASE_FROM = None
        self.go(105, Base([], DEPLOY + 5))
        self.assertTrue(os.path.exists(os.path.join(self.c, "base_receipts.json")), "no base_receipts.json mark written")
        os.remove(os.path.join(self.c, "base_receipts.json"))
        with open(os.path.join(self.c, "base_anchors.jsonl"), "a") as fh:
            fh.write(json.dumps({"height": 103, "base_anchor_tx": btx(103), "base_block": DEPLOY + 8}) + "\n")
        with open(os.path.join(self.c, "receipts.jsonl"), "a") as fh:
            fh.write(json.dumps({"height": 103, "base_anchor_tx": btx(103), "base_block": DEPLOY + 8, "leg": "base"}) + "\n")
        self.go(105, Base([], DEPLOY + 20))
        self.assertEqual([x["height"] for x in self.read("receipts.jsonl")], [103])

    def test_a_126k_block_backlog_is_read_in_one_run_by_two_wide_rpcs(self):
        # the coordinator 15 Dec (Shawn P0): the scan sat ~126k Base blocks behind at 100-block windows (drpc's cap); two RPCs
        # that serve wide ranges (publicnode 10,000, BlockPI 5,000) read a window of the smaller, never skipping a block
        record.BASE_CALLS = 60  # the shipped value (setUp narrows it for the older tests)
        fin = DEPLOY + 126000
        a, b = Base([(DEPLOY + 7, 101), (DEPLOY + 60000, 102), (fin - 3, 103)], fin), Base([(DEPLOY + 7, 101), (DEPLOY + 60000, 102), (fin - 3, 103)], fin)
        a.span, b.span = 10000, 5000
        rc, o = self.go(103, [a, b])
        self.assertEqual(rc, 0, o)
        self.assertEqual(self.read("base_cursor.json")["block"], fin, "the whole backlog in one run")
        self.assertEqual([x["height"] for x in self.read("base_anchors.jsonl")], [101, 102, 103])
        self.assertEqual(a.calls.count("eth_getLogs"), 1 + -(-126001 // 5000), "windows of the smaller span, plus the probe")

    def test_a_narrow_rpc_in_the_pair_keeps_its_own_cap(self):
        a, b = Base([(DEPLOY + 1, 101)], DEPLOY + 900), Base([(DEPLOY + 1, 101)], DEPLOY + 900)
        a.span = 10000  # b has no span: the narrow default, so every window stays within it
        rc, o = self.go(101, [a, b])
        self.assertEqual(rc, 0, o); self.assertEqual(self.read("base_cursor.json")["block"], DEPLOY + 900)

    def test_the_known_wide_rpcs_carry_their_caps(self):
        caps = {u: getattr(r, "span", None) for u, r in zip(record.BASE_RPCS, record.base_rpcs())}
        self.assertEqual(caps.get("https://base-rpc.publicnode.com"), 10000)
        self.assertEqual(caps.get("https://base.public.blockpi.network/v1/rpc/public"), 5000)
        self.assertEqual(caps.get("https://base.drpc.org"), record.BASE_SPAN)
        self.assertEqual(record.BASE_RPCS[:2], ["https://base-rpc.publicnode.com", "https://base.public.blockpi.network/v1/rpc/public"])

    def test_no_contract_address_means_no_base_call(self):
        record.BASE_ANCHOR = None
        b = Base([(DEPLOY + 1, 101)], DEPLOY + 9)
        rc, o = self.go(101, b)
        self.assertEqual(rc, 0, o); self.assertEqual(b.calls, [])
        self.assertEqual(self.rows()[0]["base_anchor_tx"], "pending")

    def test_a_malformed_or_foreign_log_is_never_recorded(self):
        b = Base([(DEPLOY + 1, 101)], DEPLOY + 9)
        b.log = lambda blk, h, _l=b.log: _l(blk, h, data="0x12")
        rc, o = self.go(101, b)
        self.assertEqual(rc, 0, o); self.assertIsNone(self.read("base_anchors.jsonl"))
        self.assertEqual([x["leg"] for x in self.read("failures.jsonl")], ["base"])
        b = Base([(DEPLOY + 1, 101)], DEPLOY + 9); b.log = lambda blk, h, _l=b.log: _l(blk, h, addr="0x" + "cd" * 20)
        self.setUp(); self.go(101, b); self.assertIsNone(self.read("base_anchors.jsonl"))

if __name__ == "__main__":
    unittest.main()

"""record.py v6.6: the third receipt, AtonAnchorReceipt's Receipted events on 28667, each kept only if it matches the
Base anchor this repo already read from Base itself (height, Base tx, Base block, checkpoint id). Fakes only."""
import io, json, os, sys, tempfile, unittest
sys.path[:0] = [os.path.join(os.path.dirname(__file__), "..", "scripts"), os.path.dirname(os.path.abspath(__file__))]
import record  # noqa: E402
from test_every import Explorer, status  # noqa: E402

CONTRACT = "0x" + "cd" * 20
POSTER = "0x586258499d94c2a278382f02da6ad2e3950b70f9"
def leaf(h): return "0x%064x" % (h * 104729 + 1)
def btx(h): return "0x%064x" % (h * 17 + 3)
def rtx(h): return "0x%064x" % (h * 13 + 7)

class Lab:
    """The 28667 logs route: events are (block, height[, overrides])."""
    def __init__(self, events, head, down=False):
        self.events, self.head, self.down, self.calls = events, head, down, []
    def log(self, b, h, poster=POSTER, base_tx=None, base_block=None, cid=None):
        data = "0x" + (cid or leaf(h))[2:] + "%064x" % (base_block or 9000 + h)
        return {"address": CONTRACT, "topics": [record.RECEIPTED_TOPIC, "0x%064x" % h, base_tx or btx(h), "0x" + "0" * 24 + poster[2:]],
                "data": data, "blockNumber": hex(b), "transactionHash": rtx(h), "logIndex": "0x0", "removed": False}
    def __call__(self, method, params):
        self.calls.append(method)
        if self.down: raise record.BaseUnread("URLError")
        if method == "eth_blockNumber": return hex(self.head)
        if method == "eth_getLogs":
            q = params[0]; lo, hi = int(q["fromBlock"], 16), int(q["toBlock"], 16)
            assert q["address"] == CONTRACT and q["topics"] == [record.RECEIPTED_TOPIC]
            return [self.log(b, h, **o) for b, h, *rest in self.events for o in [rest[0] if rest else {}] if lo <= b <= hi]
        raise AssertionError(method)

class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.c = os.path.join(self.d, "checkpoints", "28667"); os.makedirs(self.c)
        record.NOTARY_FROM = record.BASE_FROM = record.BASE_ANCHOR = None
        record.RECEIPT_CONTRACT, record.RECEIPT_POSTER, record.RECEIPT_FROM_BLOCK = CONTRACT, POSTER, 100
        with open(os.path.join(self.c, "latest.json"), "w") as fh: json.dump({"height": 110}, fh)
        with open(os.path.join(self.c, "cursor.json"), "w") as fh: json.dump({"height": 110}, fh)
        with open(os.path.join(self.c, "base_anchors.jsonl"), "w") as fh:
            for h in (103, 106):
                fh.write(json.dumps({"height": h, "base_anchor_tx": btx(h), "base_block": 9000 + h, "base_checkpoint_id": leaf(h)}) + "\n")
    def tearDown(self):
        record.RECEIPT_CONTRACT = record.RECEIPT_POSTER = record.RECEIPT_FROM_BLOCK = None
    def go(self, lab):
        out = io.StringIO(); ex = Explorer(range(1, 111))
        rc = record.run(self.d, lambda: status(110), now=lambda: "2026-12-14T17:00:00Z", out=out, page=ex.page,
                        anchor=ex.anchor, base=[], lab_logs=lab)
        return rc, out.getvalue()
    def read(self, f):
        p = os.path.join(self.c, f)
        if not os.path.exists(p): return None
        with open(p) as fh: return [json.loads(l) for l in fh] if f.endswith(".jsonl") else json.load(fh)

    def test_a_receipt_matching_its_base_anchor_is_recorded(self):
        rc, o = self.go(Lab([(150, 103), (160, 106)], 200))
        self.assertEqual(rc, 0, o)
        r = self.read("receipts.jsonl")
        self.assertIsNotNone(r, "no receipt written")
        self.assertEqual([(x["height"], x["aton_receipt_tx"], x["aton_receipt_block"], x["leg"]) for x in r],
                         [(103, rtx(103), 150, "receipt"), (106, rtx(106), 160, "receipt")])
        self.assertEqual([x["height"] for x in self.read("aton_receipts.jsonl")], [103, 106])
        self.assertEqual(self.read("receipt_cursor.json"), {"block": 200 - record.RECEIPT_CONF})

    def test_a_receipt_that_does_not_match_base_is_a_failure_never_recorded(self):
        rc, o = self.go(Lab([(150, 103, {"base_tx": "0x" + "ee" * 32}), (151, 106, {"base_block": 1}),
                             (152, 106, {"cid": "0x" + "11" * 32}), (153, 106, {"poster": "0x" + "99" * 20})], 200))
        self.assertEqual(rc, 0, o)
        self.assertIsNone(self.read("receipts.jsonl"))
        f = self.read("failures.jsonl")
        self.assertIsNotNone(f, "no failure written")
        self.assertEqual([(x["height"], x["leg"]) for x in f], [(103, "receipt"), (106, "receipt"), (106, "receipt"), (106, "receipt")])

    def test_a_receipt_before_its_base_anchor_is_read_waits_at_its_block(self):
        self.go(Lab([(150, 103), (155, 109), (160, 106)], 200))  # 109 has no Base anchor read yet
        self.assertEqual([x["height"] for x in self.read("receipts.jsonl")], [103])
        self.assertEqual(self.read("receipt_cursor.json"), {"block": 154})
        with open(os.path.join(self.c, "base_anchors.jsonl"), "a") as fh:
            fh.write(json.dumps({"height": 109, "base_anchor_tx": btx(109), "base_block": 9109, "base_checkpoint_id": leaf(109)}) + "\n")
        self.go(Lab([(150, 103), (155, 109), (160, 106)], 200))
        self.assertEqual([x["height"] for x in self.read("receipts.jsonl")], [103, 109, 106])

    def test_unreadable_lab_logs_keep_the_cursor_and_the_run_goes_on(self):
        rc, o = self.go(Lab([], 200, down=True))
        self.assertEqual(rc, 0, o); self.assertIn("receipts unread", o)
        self.assertIsNone(self.read("receipt_cursor.json"))

    def test_no_receipt_contract_means_no_call(self):
        record.RECEIPT_CONTRACT = None
        lab = Lab([(150, 103)], 200)
        self.go(lab)
        self.assertEqual(lab.calls, [])

    def test_anchors_json_sets_the_receipt_leg(self):
        record.RECEIPT_CONTRACT = record.RECEIPT_POSTER = record.RECEIPT_FROM_BLOCK = None
        with open(os.path.join(self.d, "anchors.json"), "w") as fh:
            json.dump({"receipt_contract": CONTRACT, "receipt_poster": POSTER.upper().replace("0X", "0x"), "receipt_from_block": 100}, fh)
        self.go(Lab([(150, 103)], 200))
        self.assertEqual((record.RECEIPT_CONTRACT, record.RECEIPT_POSTER, record.RECEIPT_FROM_BLOCK), (CONTRACT, POSTER, 100))
        self.assertEqual([x["height"] for x in self.read("receipts.jsonl")], [103])

if __name__ == "__main__":
    unittest.main()

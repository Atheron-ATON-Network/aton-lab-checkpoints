"""record.py v6.2: the legs' settings from anchors.json, committed in the repo, when no repo variable sets them."""
import io, json, os, sys, tempfile, unittest
sys.path[:0] = [os.path.join(os.path.dirname(__file__), "..", "scripts"), os.path.dirname(os.path.abspath(__file__))]
import record  # noqa: E402
from test_every import Explorer, status  # noqa: E402

ENVS = ("ATON_NOTARY_FROM", "ATON_BASE_FROM", "ATON_BASE_ANCHOR", "ATON_BASE_ANCHOR_FROM_BLOCK")
GOOD = {"notary_from": 68116, "base_from": 69000, "base_anchor": "0x" + "Ab" * 20, "base_anchor_from_block": 39000000}

class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.c = os.path.join(self.d, "checkpoints", "28667")
        self.env = {k: os.environ.pop(k) for k in ENVS if k in os.environ}
        record.NOTARY_FROM = record.BASE_FROM = record.BASE_ANCHOR = record.BASE_ANCHOR_FROM_BLOCK = None
    def tearDown(self):
        for k in ENVS: os.environ.pop(k, None)
        os.environ.update(self.env)
        record.NOTARY_FROM = record.BASE_FROM = record.BASE_ANCHOR = record.BASE_ANCHOR_FROM_BLOCK = None
    def go(self, cfg):
        if cfg is not None:
            with open(os.path.join(self.d, "anchors.json"), "w") as fh: fh.write(cfg if isinstance(cfg, str) else json.dumps(cfg))
        out, ex = io.StringIO(), Explorer(range(1, 101))
        rc = record.run(self.d, lambda: status(100), now=lambda: "2026-12-10T09:30:00Z", out=out, page=ex.page,
                        anchor=ex.anchor, base=[])
        return rc, out.getvalue()

    def test_the_file_sets_all_four(self):
        rc, o = self.go(GOOD)
        self.assertEqual(rc, 0, o)
        self.assertEqual((record.NOTARY_FROM, record.BASE_FROM, record.BASE_ANCHOR, record.BASE_ANCHOR_FROM_BLOCK),
                         (68116, 69000, "0x" + "ab" * 20, 39000000))

    def test_a_repo_variable_wins_over_the_file(self):
        os.environ["ATON_NOTARY_FROM"] = "70000"; record.NOTARY_FROM = 70000
        self.go(GOOD)
        self.assertEqual(record.NOTARY_FROM, 70000); self.assertEqual(record.BASE_FROM, 69000)

    def test_a_partial_file_sets_only_what_it_names(self):
        self.go({"notary_from": 68116})
        self.assertEqual((record.NOTARY_FROM, record.BASE_ANCHOR), (68116, None))

    def test_no_file_changes_nothing(self):
        record.NOTARY_FROM = 5
        rc, o = self.go(None)
        self.assertEqual(rc, 0, o); self.assertEqual(record.NOTARY_FROM, 5)

    def test_a_malformed_file_stops_the_run_and_writes_nothing(self):
        for bad in ("{", {"notary_from": "68116"}, {"notary_from": 0}, {"notary_from": True}, {"base_anchor": "0x12"},
                    {"base_anchor": "0x" + "zz" * 20}, {"base_anchor_from_block": -1}, {"nottary_from": 1}, [1]):
            self.setUp()
            rc, o = self.go(bad)
            self.assertEqual(rc, 5, (bad, o)); self.assertIn("anchors.json", o)
            self.assertFalse(os.path.exists(self.c), bad)

if __name__ == "__main__":
    unittest.main()

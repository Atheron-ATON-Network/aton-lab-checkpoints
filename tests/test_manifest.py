"""manifest.py: the bootstrap manifest built from the publisher's package list and this repo's checkpoint lines. No network."""
import io, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import manifest  # noqa: E402

H = lambda c: c * 64
CID = "bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi"
def pkg(h, **kw):
    p = {"height": h, "kind": "full", "sha256": H("a"), "bytes": 4096, "cid": CID, "handoff_sha256": H("b"), "handoff_cid": CID,
         "checkpoint": {"height": h // 3, "id": "0x" + H("c"), "state_root": "0x" + H("d"), "epoch": 4}}
    p.update(kw); return p

class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.c = os.path.join(self.d, "checkpoints", "28667"); os.makedirs(self.c)
        self.pk = os.path.join(self.d, "packages.jsonl")
    def lines(self, rows, f="2026-12-08.jsonl"):
        with open(os.path.join(self.c, f), "a") as fh:
            for r in rows: fh.write(json.dumps(r) + "\n")
    def packages(self, rows):
        with open(self.pk, "w") as fh:
            for r in rows: fh.write(json.dumps(r) + "\n")
    def run_it(self):
        out = io.StringIO(); rc = manifest.run(self.d, self.pk, now=lambda: "2026-12-08T09:00:00Z", out=out)
        return rc, out.getvalue()
    def man(self):
        with open(os.path.join(self.d, "manifests", "28667", "bootstrap.json")) as fh: return json.load(fh)

    def test_newest_first_with_both_receipts_joined_by_checkpoint_height(self):
        self.lines([{"height": 300, "id": "0x" + H("c"), "notary_tx": "0x" + H("1"), "base_anchor_tx": "0x" + H("2"), "base_block": 7},
                    {"height": 600, "id": "0x" + H("c"), "notary_tx": "pending", "base_anchor_tx": "pending", "base_block": "pending"}])
        self.packages([pkg(900), pkg(1800, kind="delta", base_height=900)])
        rc, o = self.run_it(); self.assertEqual(rc, 0, o)
        m = self.man()
        self.assertEqual([p["height"] for p in m["packages"]], [1800, 900])
        self.assertEqual(m["packages"][1]["checkpoint"]["base_anchor_tx"], "0x" + H("2"))
        self.assertEqual(m["packages"][1]["checkpoint"]["notary_tx"], "0x" + H("1"))
        self.assertEqual(m["packages"][0]["checkpoint"]["base_anchor_tx"], "pending")
        self.assertEqual(m["chainId"], 28667); self.assertEqual(m["generated_at"], "2026-12-08T09:00:00Z")
        self.assertTrue(os.path.exists(os.path.join(self.d, "manifests", "28667", "1800.json")))
    def test_base_and_aton_receipts_that_landed_later_flip_the_manifest(self):
        # 14 Dec: the coordinator's 'the bootstrap manifest flips to the real receipts as they land': a row recorded
        # 'not anchored yet', then receipts.jsonl's leg base and leg receipt lines
        self.lines([{"height": 300, "id": "0x" + H("c"), "notary_tx": "0x" + H("1"), "base_anchor_tx": "not anchored yet", "base_block": "not anchored yet"}])
        self.lines([{"height": 300, "base_anchor_tx": "0x" + H("2"), "base_block": 7, "leg": "base"},
                    {"height": 300, "aton_receipt_tx": "0x" + H("3"), "aton_receipt_block": 9, "leg": "receipt"}], f="receipts.jsonl")
        self.packages([pkg(900)]); rc, o = self.run_it(); self.assertEqual(rc, 0, o)
        c = self.man()["packages"][0]["checkpoint"]
        self.assertEqual((c["notary_tx"], c["base_anchor_tx"], c["base_block"], c.get("aton_receipt_tx")), ("0x" + H("1"), "0x" + H("2"), 7, "0x" + H("3")))
    def test_no_aton_receipt_yet_reads_pending(self):
        self.lines([{"height": 300, "id": "0x" + H("c"), "notary_tx": "0x" + H("1"), "base_anchor_tx": "0x" + H("2"), "base_block": 7}])
        self.packages([pkg(900)]); self.run_it()
        self.assertEqual(self.man()["packages"][0]["checkpoint"].get("aton_receipt_tx"), "pending")
    def test_a_later_placeholder_never_replaces_a_real_receipt(self):
        # 15 Dec: a late Notary fill line for 116283 carried base_anchor_tx 'not anchored yet' AFTER its Base range receipt
        self.lines([{"height": 300, "id": "0x" + H("c"), "notary_tx": "pending", "base_anchor_tx": "not anchored yet", "base_block": "not anchored yet"}])
        self.lines([{"height": 300, "base_anchor_tx": "0x" + H("2"), "base_block": 7, "leg": "base"},
                    {"height": 300, "notary_tx": "0x" + H("1"), "base_anchor_tx": "not anchored yet", "base_block": "not anchored yet"}], f="receipts.jsonl")
        self.packages([pkg(900)]); rc, o = self.run_it(); self.assertEqual(rc, 0, o)
        c = self.man()["packages"][0]["checkpoint"]
        self.assertEqual((c["notary_tx"], c["base_anchor_tx"], c["base_block"]), ("0x" + H("1"), "0x" + H("2"), 7))
    def test_a_checkpoint_not_recorded_yet_reads_pending_and_says_so(self):
        self.packages([pkg(900)]); self.run_it()
        self.assertEqual(self.man()["packages"][0]["checkpoint"]["notary_tx"], "pending")
        self.assertEqual(self.man()["packages"][0]["checkpoint"]["record"], "not in this repo")
    def test_a_recorded_checkpoint_says_this_repo(self):
        self.lines([{"height": 300, "id": "0x" + H("c"), "notary_tx": "pending", "base_anchor_tx": "pending", "base_block": "pending"}])
        self.packages([pkg(900)]); self.run_it()
        self.assertEqual(self.man()["packages"][0]["checkpoint"]["record"], "this repo")
    def test_the_recorded_id_must_equal_the_package_checkpoint_id(self):
        self.lines([{"height": 300, "id": "0x" + H("e"), "notary_tx": "pending", "base_anchor_tx": "pending", "base_block": "pending"}])
        self.packages([pkg(900)])
        rc, o = self.run_it(); self.assertNotEqual(rc, 0); self.assertIn("STOP", o)
        self.assertFalse(os.path.exists(os.path.join(self.d, "manifests")))
    def test_malformed_packages_refused(self):
        nox = {"height": 300, "id": H("c") + "00", "state_root": "0x" + H("d"), "epoch": 4}
        for bad in (dict(sha256="xyz"), dict(cid="not-a-cid"), dict(kind="other"), dict(bytes=0), dict(kind="delta"), dict(checkpoint=nox)):
            self.packages([pkg(900, **bad)])
            rc, o = self.run_it(); self.assertNotEqual(rc, 0, bad); self.assertIn("STOP", o)
        self.assertFalse(os.path.exists(os.path.join(self.d, "manifests")))
    def test_heights_must_rise_and_a_delta_names_a_listed_base(self):
        self.packages([pkg(900), pkg(900)]); self.assertNotEqual(self.run_it()[0], 0)
        self.packages([pkg(900), pkg(1800, kind="delta", base_height=1200)]); self.assertNotEqual(self.run_it()[0], 0)
    def test_no_packages_yet_writes_an_empty_manifest(self):
        self.packages([]); rc, o = self.run_it(); self.assertEqual(rc, 0, o)
        self.assertEqual(self.man()["packages"], []); self.assertIn("no package", o)

if __name__ == "__main__":
    unittest.main()

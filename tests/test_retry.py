"""record.py v6.4: a 5xx or a dropped connection is retried 3 times with backoff (the coordinator 15:12Z: one 502 from the
RPC failed the 15:06Z run); a 4xx is never retried. No network: urlopen is a fake."""
import io, json, os, sys, unittest, urllib.error
sys.path[:0] = [os.path.join(os.path.dirname(__file__), "..", "scripts")]
import record  # noqa: E402

class Answer(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): self.close()

def http(code):
    return urllib.error.HTTPError("https://x", code, "x", {}, io.BytesIO(b""))

class T(unittest.TestCase):
    def setUp(self):
        self.slept, self.calls, self.real = [], 0, record.urllib.request.urlopen
        record.SLEEP = self.slept.append
    def tearDown(self):
        record.urllib.request.urlopen = self.real
    def serve(self, *outcomes):
        seq = list(outcomes)
        def urlopen(req, timeout=None):
            self.calls += 1
            o = seq.pop(0)
            if isinstance(o, Exception): raise o
            return Answer(json.dumps(o).encode())
        record.urllib.request.urlopen = urlopen

    def test_a_502_then_an_answer_is_read(self):
        self.serve(http(502), http(503), {"ok": 1})
        self.assertEqual(record._get("https://x"), {"ok": 1})
        self.assertEqual((self.calls, self.slept), (3, [2, 4]))

    def test_four_5xx_in_a_row_raise_after_three_retries(self):
        self.serve(http(502), http(502), http(500), http(504))
        with self.assertRaises(urllib.error.HTTPError) as c: record._get("https://x")
        self.assertEqual((c.exception.code, self.calls, self.slept), (504, 4, [2, 4, 8]))

    def test_a_4xx_is_not_retried(self):
        self.serve(http(404))
        with self.assertRaises(urllib.error.HTTPError): record._get("https://x")
        self.assertEqual((self.calls, self.slept), (1, []))

    def test_a_dropped_connection_is_retried(self):
        self.serve(urllib.error.URLError("reset"), TimeoutError(), {"ok": 2})
        self.assertEqual(record._get("https://x"), {"ok": 2})
        self.assertEqual(self.slept, [2, 4])

if __name__ == "__main__":
    unittest.main()

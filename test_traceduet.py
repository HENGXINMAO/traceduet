import itertools
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import traceduet as td


def doc(*spans):
    return {"data": {"spans": spans and list(spans) or []}}


def call(i=1, parent=None, start=0, end=10, name="agent", kind="AGENT", error=False):
    return dict(span_id=str(i), trace_id="sample", parent_span_id=str(parent) if parent else None,
                start_time_unix_nano=start, end_time_unix_nano=end, name=name,
                attributes={"mlflow.spanType": json.dumps(kind)},
                status={"code": "STATUS_CODE_ERROR" if error else "STATUS_CODE_OK"})


class Accounting(unittest.TestCase):
    def test_real_sdk_serializations(self):
        result = td.compare(td.read(td.HERE / "before.json"), td.read(td.HERE / "after.json"),
                            names=True)
        self.assertEqual(result["parts"], {"own": 0, "outside": 0, "overlap": 245 * td.NS})
        self.assertEqual(result["delta"], 245 * td.NS)
        impacts = [r["label"] for r in result["rows"] if r["contribution"]]
        self.assertEqual(impacts, ["gather"])
        for key in ("span_id", "trace_id", "INPUT_SENTINEL", "OUTPUT_SENTINEL", "attributes"):
            self.assertNotIn(key, json.dumps(result))

    def test_all_triples_on_short_grid(self):
        # Integer tick oracle, independent of the sorted interval sweep.
        ranges = list(itertools.combinations_with_replacement(range(7), 2))
        for spans in itertools.product(ranges, repeat=3):
            hits = [sum(a <= t < b for a, b in spans) for t in range(6)]
            expected = (hits[1:5].count(0), sum(max(0, n - 1) for n in hits[1:5]),
                        hits[0] + hits[5])
            self.assertEqual(td.partition(1, 5, spans), expected)

    def test_nested_overhangs_balance(self):
        old = doc(call(), call(2, 1, 3, 11), call(3, 2, 1, 12), call(4, 1, 4, 9))
        new = doc(call(end=11), call(3, 1, 14, 19))
        result = td.compare(old, new)
        self.assertEqual(result["totals"]["before"]["outside"], 4)
        self.assertEqual(result["totals"]["after"]["outside"], 5)
        self.assertEqual(sum(r["contribution"] for r in result["rows"]), 1)
        self.assertEqual(sum(result["parts"].values()), 1)

    def test_large_epoch_keeps_single_ns(self):
        epoch = 1700000000000000001
        result = td.compare(doc(call(start=str(epoch), end=str(epoch + 1))),
                            doc(call(start=epoch, end=epoch + 2)))
        self.assertEqual(result["delta"], 1)

    def test_swapping_sides_negates_attribution(self):
        a = doc(call(), call(2, 1, 0, 6), call(3, 1, 2, 9))
        b = doc(call(end=15), call(2, 1, 3, 7), call(4, 1, 6, 16))
        forward, reverse = td.compare(a, b), td.compare(b, a)
        for name, effect in forward["parts"].items():
            self.assertEqual(effect, -reverse["parts"][name])


class Matching(unittest.TestCase):
    def test_siblings_sorted_by_start_then_input_order(self):
        a = doc(call(2, 1, 5, 9), call(), call(3, 1, 2, 4))
        b = doc(call(8, 7, 1, 3), call(7), call(9, 7, 1, 6, error=True))
        rows = td.compare(a, b)["rows"]
        self.assertEqual([r["ordinal"] for r in rows], [1, 1, 2])
        self.assertEqual([r["delta"] for r in rows], [0, 0, 1])
        self.assertTrue(rows[2]["new_error"])

    def test_distinct_parents_prevent_false_match(self):
        a = doc(call(), call(2, 1, name="A"), call(3, 2, name="same"))
        b = doc(call(), call(2, 1, name="B"), call(3, 2, name="same", error=True))
        result = td.compare(a, b)
        self.assertEqual([r["change"] for r in result["rows"]],
                         ["paired", "removed", "removed", "added", "added"])
        self.assertEqual(result["new_errors"], 1)
        self.assertEqual(result["delta"], 0)

    def test_changed_kind_and_zero_duration(self):
        result = td.compare(doc(call(kind="TOOL", end=0)), doc(call(kind="LLM", end=0)))
        self.assertEqual([r["change"] for r in result["rows"]], ["removed", "added"])
        self.assertEqual(result["delta"], 0)

    def test_invalid_inputs(self):
        bad_cases = [
            {}, doc(), doc(call(), call()), doc(call(), call(2)), doc(call(2, 1)),
            doc(call(), call(2, 3), call(3, 2)), doc(call(), call(2, 1) | {"trace_id": "other"}),
            doc(call(start=5, end=4)), doc(call(start=False)), doc(call(start=1.5)),
            doc(call(end=None)), doc(call(name="")), doc(call() | {"attributes": []}),
            doc(call(), *(call(i, i - 1) for i in range(2, 68))),
        ]
        for data in bad_cases:
            with self.subTest(data=str(data)[:50]), self.assertRaises(ValueError):
                td.tree(data)

    def test_privacy_and_script_escaping(self):
        hostile = "</script><script>alert(1)</script>"
        trace = doc(call(name=hostile, kind="HIDDEN_VALUE"))
        report = td.compare(trace, trace)
        self.assertNotIn("alert(1)", td.render(report))
        self.assertNotIn("HIDDEN_VALUE", json.dumps(report))
        named = td.render(td.compare(trace, trace, names=True))
        self.assertNotIn(hostile, named)
        self.assertIn(r"\u003c/script>", named)
        self.assertNotIn("innerHTML", named)


class Command(unittest.TestCase):
    def invoke(self, *args):
        return subprocess.run([sys.executable, "-I", "-B", str(td.HERE / "traceduet.py"), *args],
                              encoding="utf8", capture_output=True)

    def test_exact_threshold_and_exclusive_output(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "report.html"
            p = self.invoke("--demo", "--max-delta-ms", "244", "--html", str(out))
            self.assertEqual(p.returncode, 2)
            self.assertEqual(json.loads(p.stdout)["failed_gates"], ["latency"])
            before = out.read_bytes()
            self.assertEqual(self.invoke("--demo", "--html", str(out)).returncode, 1)
            self.assertEqual(out.read_bytes(), before)
            self.assertEqual(self.invoke("--demo", "--max-delta-ms", "245").returncode, 0)

    def test_new_error_gate_masks_names(self):
        with tempfile.TemporaryDirectory() as temp:
            a, b = Path(temp) / "first", Path(temp) / "second"
            for path, failed in ((a, False), (b, True)):
                path.write_text(json.dumps(doc(call(name="secret", error=failed))), "utf8")
            p = self.invoke(a, b, "--fail-new-errors")
            self.assertEqual(p.returncode, 2)
            self.assertEqual(json.loads(p.stdout)["failed_gates"], ["new_errors"])
            self.assertNotIn("secret", p.stdout)
            self.assertEqual(self.invoke(b, b, "--fail-new-errors").returncode, 0)
            self.assertEqual(self.invoke(a, b).returncode, 0)


if __name__ == "__main__":
    unittest.main()

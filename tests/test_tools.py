import argparse
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "benchmark")]
import analyze_dependencies as deps
from compare import compare
from run import engine_pair, generate, summary, SHAPES, METRICS
from summarize_trace import summarize


class DependencyTools(unittest.TestCase):
    def test_literals_and_computed_load(self):
        src = """
        # preload("unused.gd")
        const EXAMPLE = "load('ignore.gd')"
        const DOC = '''preload("ignore.gd")'''
        const LIB = preload(
            "../lib.gd")
        func load(_p):pass
        func test():
            ResourceLoader.load("res://item.gd", "Script")
            load("res://" + section)
            custom.load("unused.gd")
            load("uid://123")
            load("res://data.tres")
        """
        self.assertEqual(list(deps.references(deps.lex(src), "ui/page.gd", {})), [
            ("preload", "lib.gd"), ("load", "item.gd"), ("dynamic-load", None),
            ("uid-load", "uid://123"), ("asset-load", "res://data.tres"),
        ])

    def test_exclusive_branches_and_classes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sources = {
                "index.gd": 'extends Owner\nconst A = preload("right.gd")\nvar v: Guess\n',
                "left.gd": 'class_name Owner\nextends "common.gd"\n',
                "right.gd": 'extends "common.gd"\nconst Z = preload("unknown.gd")\n',
                "common.gd": 'extends RefCounted\n',
                "unused.gd": 'class_name Guess\nextends RefCounted\n',
                ".godot/ignore.gd": "class_name Guess\n",
            }
            for name, text in sources.items():
                path = root / name
                path.parent.mkdir(exist_ok=True)
                path.write_text(text, encoding="utf-8")
            rows, sizes = deps.index(root, ["."])
            result = deps.analyze(rows, sizes, ["index.gd", "left.gd"], include_classes=False)
            data = result["entries"]["index.gd"]
            self.assertEqual(result["shared"], ["common.gd", "left.gd"])
            self.assertEqual(data["count"], 4)
            self.assertEqual(data["max_depth_nodes"], 3)
            self.assertEqual(data["repeated_edges"], 1)
            self.assertEqual(data["missing"], [("right.gd", "unknown.gd")])
            self.assertEqual([c["exclusive"] for c in data["branches"]], [1, 1])
            self.assertEqual(deps.analyze(rows, sizes, ["index.gd"])["entries"]["index.gd"]["count"], 5)

    def test_cycles_and_redundant_branch(self):
        rows = {"a": [("preload", "b"), ("preload", "c")],
                "b": [("preload", "c")], "c": [("preload", "b")]}
        data = deps.analyze(rows, dict.fromkeys(rows, 1), ["a"])["entries"]["a"]
        self.assertEqual(data["cycles"], [["b", "c"]])
        self.assertEqual(data["max_depth_nodes"], 2)
        self.assertEqual([b["exclusive"] for b in data["branches"]], [0, 0])

    def test_deep_chain(self):
        graph = {i: {i + 1} for i in range(3000)}
        graph[3000] = {3000}
        self.assertEqual(deps.components(graph, set(graph)), ([[3000]], 3001))


class TraceTools(unittest.TestCase):
    def test_totals_and_privacy(self):
        result = summarize(["noise secret\n",
                            "GDSCRIPT_LOAD\t7\tres://secret.gd\tfull=1,3,7\tcompile=2,4,4\n",
                            "GDSCRIPT_LOAD\t2\tother-secret\tfull=1,2,2\tfull_hit=1,0,0\n"])
        self.assertEqual((result["roots"], result["total_us"], result["longest_us"]), (2, 9, 7))
        self.assertEqual(result["stages"]["full"], {"calls": 2, "self_us": 5, "inclusive_us": 9})
        self.assertNotIn("secret", json.dumps(result))

    def test_rejects_damaged_trace_without_printing_paths(self):
        for field in ["", "full=1,2,1", "full=1,0,1", "extra=1,1,1", "full=1,1,1\tfull=1,0,0"]:
            with self.assertRaises(ValueError) as error:
                summarize(["GDSCRIPT_LOAD\t1\tsecret\t" + field])
            self.assertNotIn("secret", str(error.exception))
        with self.assertRaises(ValueError):
            summarize(["no trace"])


class BenchTools(unittest.TestCase):
    def test_generation(self):
        with tempfile.TemporaryDirectory() as folder:
            for shape in SHAPES:
                project = Path(folder) / shape
                size = generate(project, 5, shape, 3)
                rows, sizes = deps.index(project, ["."])
                stats = deps.analyze(rows, sizes, ["bundle.gd"])["entries"]["bundle.gd"]
                self.assertEqual(stats["count"], 6 + int(shape in ("diamond", "inheritance")))
                self.assertEqual(stats["source_bytes"], sum(size.values()))
                self.assertFalse(stats["missing"])

    def test_labels(self):
        self.assertEqual(engine_pair("stock=" + sys.executable)[0], "stock")
        for label in ("", "nul", ".", "../x", "a/b", "x:y", "x ", "-arg", "=SUM"):
            with self.assertRaises(argparse.ArgumentTypeError):
                engine_pair(label + "=" + sys.executable)

    def test_stats(self):
        rows = []
        for engine, times in (("stock", [4, 6, 200]), ("both", [2, 3, 100])):
            for i, time in enumerate(times):
                row = dict.fromkeys(METRICS, "N/A")
                row.update(engine=engine, format="source", strategy="group", count=10,
                           shape="diamond", cold_us=time, iteration=i + 1)
                rows.append(row)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "summary.csv"
            summary(rows, path)
            with path.open(encoding="utf-8", newline="") as stream:
                first = next(csv.DictReader(stream))
            self.assertEqual(first["cold_us_median"], "3")
            self.assertEqual(first["static_peak_median"], "N/A")
        self.assertEqual(list(compare(rows, "stock", "both"))[0][1:], (3, 6, 3, 50.0))
        for invalid in (rows[:-1], rows + rows, []):
            with self.assertRaises(ValueError):
                list(compare(invalid, "stock", "both"))

    def test_published_cells(self):
        with (ROOT / "docs" / "samples.csv").open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 720)
        for name in ("cache", "both"):
            cells = list(compare(rows, "stock", name))
            self.assertEqual(len(cells), 48)
            self.assertTrue(all(n == 5 for _, n, *_ in cells))


if __name__ == "__main__":
    unittest.main()

import importlib.util
import json
from pathlib import Path
from statistics import median
import struct
import unittest

spec = importlib.util.spec_from_file_location("cache_cases", Path(__file__).resolve().parents[1] / "compat/gl_cache/run.py")
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)


class CacheChecks(unittest.TestCase):
    def test_published_sample(self):
        docs = Path(__file__).resolve().parents[1] / "docs"
        rows = json.loads((docs / "gl-samples.json").read_text(encoding="utf8"))
        self.assertEqual(len(rows), 14)
        for phase, caption in (("cold", "Empty"), ("warm", "Reused")):
            for mode, engine in (("stock", "Upstream"), ("on", "Writer enabled")):
                trials = [row for row in rows if row[phase]["mode"] == mode]
                self.assertEqual(sorted(row["run"] for row in trials), list(range(1, 8)))
                values = [row[phase] for row in trials]
                self.assertTrue(all(v["cache_files"] == 20 for v in values))
                draw = median(max(v["draw_ms"]) for v in values)
                setup = median(max(v["setup_draw_ms"]) for v in values)
                elapsed = median(v["elapsed_ms"] for v in values)
                line = f"| {caption} | {engine} | {draw:.3f} | {setup:.3f} | {elapsed:.2f} |"
                self.assertIn(line, (docs / "gl-cache.md").read_text(encoding="utf8"))

    def test_specializations_and_empty_entries(self):
        head = b"GLSC" + struct.pack("<III", 3, 1, 2)
        blob = head + struct.pack("<QII", 12, 5, 41) + b"abcde" + struct.pack("<QI", 3, 0)
        self.assertEqual(driver.read_layout(blob), [[(3, None, 0), (12, 41, 5)]])

    def test_rejects_broken_containers(self):
        head = b"GLSC" + struct.pack("<III", 3, 1, 1)
        valid = head + struct.pack("<QII", 0, 1, 2) + b"x"
        for data in (valid[1:], valid[:-1], valid + b"x", valid[:4] + b"\x01" + valid[5:], head):
            with self.assertRaises((ValueError, struct.error)):
                driver.read_layout(data)

    def test_color_and_frame_checks(self):
        image = {"draw_us": 1, "pixels": ["0b2535ff"]}
        driver.check_pixels([image], 1, 1, 1)
        with self.assertRaises(ValueError):
            driver.check_pixels([image], 2, 1, 1)
        with self.assertRaises(ValueError):
            driver.check_pixels([], 1, 1, 1)
        with self.assertRaises(ValueError):
            driver.check_pixels([dict(image, pixels=["ffffffff"])], 1, 1, 1)

import contextlib
import csv
import importlib.util
import io
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import suavizar_curva as curve

ROOT = Path(__file__).resolve().parents[1]


class SeriesTests(unittest.TestCase):
    def cli(self, *args):
        messages = io.StringIO()
        with contextlib.redirect_stderr(messages):
            curve.run(curve.parser().parse_args([str(x) for x in args]))
        return messages.getvalue()

    def test_linear_nearest_and_window_match_demo_fixture(self):
        data = [(0, 100), (10, 160), (15, 110)]
        self.assertEqual([p[1] for p in curve.resample(data, 5)], [100, 100, 160, 110])
        grid = curve.resample(data, 5, True)
        self.assertEqual([p[1] for p in grid], [100, 130, 160, 110])
        self.assertEqual(curve.moving_average(grid, 3), [115, 130, 400/3, 135])
        with self.assertRaises(ValueError):
            curve.moving_average(grid, 2)

    def test_gap_blocks_values_and_averages(self):
        points = [(0, 100), (1, 110), (12, 10), (13, 30)]
        grid = curve.resample(points, 2, True, 2)
        self.assertEqual([p[1] for p in grid], [100, None, None, None, None, None, 10])
        self.assertEqual(curve.moving_average(grid, 15), [100, None, None, None, None, None, 10])
        coarse = curve.resample(points, 12, True, 2)
        self.assertEqual(curve.moving_average(coarse, 3), [100, 10])

    def test_intervals_and_size_limits(self):
        self.assertEqual(curve.interval_us("60.0s"), 60_000_000)
        self.assertEqual(curve.interval_us("5min"), 300_000_000)
        self.assertEqual(curve.interval_us("1h"), 3_600_000_000)
        for text in ("0", "nope", "0.00000001s"):
            with self.assertRaises(ValueError):
                curve.interval_us(text)
        with self.assertRaises(ValueError):
            curve.resample([(0, 1), (1_000_000, 2)], 1)

    def test_date_parsers(self):
        self.assertEqual(curve.parse_date("01/03/2000 08:00:00,123001").microsecond, 123001)
        self.assertEqual(curve.parse_date("61,5", "excel", ","), datetime(1900, 3, 1, 12))
        self.assertEqual(curve.parse_date("2000/03/01", "%Y/%m/%d"), datetime(2000, 3, 1))
        for value in ("31/02/2000", "2000-03-01T08:00:00.1234567", "45000"):
            with self.assertRaises(ValueError):
                curve.parse_date(value)

    def test_csv_defaults_and_excel(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "output.csv"
            self.cli(ROOT/"examples/synthetic.csv", out, "--y-column", "power_W", "--interval", "5min", "--interp", "--window", 3, "--excel", "--precision", 1)
            data = out.read_text(encoding="utf-8-sig")
            self.assertTrue(out.read_bytes().startswith(b"\xef\xbb\xbf"))
            self.assertIn("2000-01-01 08:05:00;130000,0;130000,0", data)

    def test_quoted_locale_csv_and_duplicate_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp, out = (Path(tmp)/name for name in ("in.csv","out.csv"))
            inp.write_text('date;watts;note\n01/01/2000;1,25;"test;A\nand B"\n01/01/2000;5,25;last\n02/01/2000;-3,0;last\n03/01/2000;;empty\n', encoding="utf-8")
            args = [inp, out, "--input-decimal", ",", "--input-delimiter", ";", "--y-column", "watts", "--interval", "1d", "--window", 1]
            self.assertIn("1 sem valor · 1 duplicados", self.cli(*args))
            with out.open() as f:
                values = list(csv.DictReader(f, delimiter=";"))
            self.assertEqual([r["watts_original"] for r in values], ["5.25", "-3.0"])
            self.cli(*args, "--duplicate-policy", "first")
            self.assertIn("1.25", out.read_text())
            with self.assertRaises(ValueError):
                self.cli(*args, "--duplicate-policy", "error")

    def test_json_envelope_numbers_gaps_and_timezone(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp, out = (Path(tmp)/name for name in ("in.json","out.json"))
            inp.write_text('{"samples":[{"t":"2000-01-01T05:00:00.000001-03:00","v":100},{"t":"2000-01-01T08:00:00.000004Z","v":160}],"note":"synthetic"}')
            self.cli(inp, out, "--y-column", "v", "--interval", "0.000001s", "--max-gap", "0.000002s", "--interp")
            result = json.loads(out.read_text())
            self.assertEqual([r["v_original"] for r in result["samples"]], [100, None, None, 160])
            self.assertEqual(result["samples"][2]["t"], "2000-01-01 08:00:00.000003Z")
            self.assertEqual(result["note"], "synthetic")

    def test_json_list_mixed_zone_and_nonfinite(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp, out = (Path(tmp)/name for name in ("in.json","out.json"))
            inp.write_text('[{"t":"2000-01-01T05:00:00-03:00","v":100},{"t":"2000-01-01T08:05:00","v":160}]')
            args = [inp, out, "--y-column", "v", "--interval", "5m"]
            with self.assertRaisesRegex(ValueError, "mistura"):
                self.cli(*args)
            self.cli(*args, "--timezone", "Z")
            self.assertEqual(len(json.loads(out.read_text())), 2)
            for invalid in ("NaN", "Infinity", "1e999"):
                inp.write_text('[{"t":"2000-01-01","v":' + invalid + '}]')
                with self.assertRaises(ValueError):
                    self.cli(*args)

    def test_invalid_csv_headers_columns_and_file_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp, out = (Path(tmp)/name for name in ("in.csv","out.csv"))
            args = [inp, out, "--input-delimiter", ",", "--y-column", "v", "--interval", 60]
            for invalid in ("", "t,t\n", "t,v\n2000-01-01\n", "t,p\n2000-01-01,100\n", "t,v\n2000-01-01,inf\n", "t,v\n2000-01-01,5\n"):
                inp.write_text(invalid)
                with self.assertRaises(ValueError):
                    self.cli(*args)
            with self.assertRaises(ValueError):
                self.cli(inp, out.with_suffix(".json"), "--y-column", "v", "--interval", 60)

    def test_unselected_trailing_column_can_be_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp, out = (Path(tmp)/name for name in ("in.csv","out.csv"))
            inp.write_text("t;v;unused\n2000-01-01;100\n2000-01-02;110\n")
            msg = self.cli(inp, out, "--y-column", "v", "--interval", "1d", "--input-delimiter", ";")
            self.assertIn("2 registros sem campos finais", msg)

    def test_history_fixture(self):
        # Match the old implementation's math on a shareable synthetic fixture.
        spec = importlib.util.spec_from_file_location("historical", ROOT/"history/suavizar_curva_original.py")
        historical = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(historical)
        with (ROOT/"examples/synthetic.csv").open() as f:
            rows = list(csv.DictReader(f))
        old = historical.process_rows_time_based(rows, "timestamp", "power_W", 300, True, 3)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/"out.csv"
            self.cli(ROOT/"examples/synthetic.csv", out, "--y-column", "power_W", "--interval", "5min", "--interp", "--window", 3)
            with out.open() as f:
                new = list(csv.DictReader(f))
            self.assertEqual([float(r["power_W_suavizado"]) for r in new], [r["power_W_suavizado"] for r in old])


if __name__ == "__main__":
    unittest.main()

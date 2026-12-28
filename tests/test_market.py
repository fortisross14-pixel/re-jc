import io
import json
import math
import re
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import analysis  # noqa: E402
import listings  # noqa: E402
import refresh  # noqa: E402

MONTHS = analysis.month_range("2016-07", "2026-11")


class Response(io.BytesIO):
    def __init__(self, data, status=200, headers=None):
        super().__init__(data)
        self.status, self.headers = status, headers or {}


class Download(unittest.TestCase):
    def test_pieces_lose_and_repeat_nothing(self):
        body = b"month_date_yyyymm,postal_code,v\n" + b"".join(
            b"2026%02d,%05d,%d\n" % (m, z, m * z) for m in range(1, 13) for z in range(7000, 7400))
        row = re.compile(refresh.key("07302|07030").encode())
        want = [line for line in body.split(b"\n") if row.fullmatch(line)]

        def serve(url, first=None, last=None, method="GET"):
            if method == "HEAD":
                return Response(b"", headers={"Accept-Ranges": "bytes", "Content-Length": str(len(body))})
            return Response(body[first : last + 1], 206) if first is not None else Response(body)

        for size in (997, 1024, 5003, 10**9):  # boundaries land in many places
            with mock.patch.object(refresh, "request", serve), mock.patch.object(refresh, "PIECE", size), \
                    ThreadPoolExecutor(4) as pool:
                text, count = refresh.fetch_rows("x", refresh.key("07302|07030"), pool)
            self.assertEqual(count, 24)
            self.assertEqual(text.encode().split(b"\n")[1:-1], want)

    def test_zillow_rows(self):
        cases = {
            "zhvi_zip": ('61148,1,07302,zip,NJ,NJ,Jersey City,"New York, NY",Hudson County,1.0', '1,1,10001,zip,NY,NY,New York,"New York, NY",New York County,1.0'),
            "zhvi_county": ('1,2,Hudson County,county,NJ,NJ,"New York, NY",34,017,1.0', '1,2,Essex County,county,NJ,NJ,"New York, NY",34,013,1.0'),
            "zhvi_metro": ('394913,1,"New York, NY",msa,NY,1.0', '753899,2,"Los Angeles, CA",msa,CA,1.0'),
        }
        for name, (yes, no) in cases.items():
            row = re.compile(refresh.SOURCES[name][1])
            self.assertTrue(row.fullmatch(yes), name)
            self.assertFalse(row.fullmatch(no), name)

    def test_newest_date(self):
        self.assertEqual(refresh.latest("a,postal\n202610,1\n202611,1\n"), "2026-11-01")
        self.assertEqual(refresh.latest("RegionID,2026-10-31,2026-11-30\n1,2,3\n"), "2026-11-30")


class ListingFeed(unittest.TestCase):
    def row(self, i, price, **more):
        return {"id": f"id{i}", "addressLine1": f"{i} Test St", "zipCode": "07310", "price": price, "squareFootage": 1000,
                "listedDate": "2026-12-01T00:00:00.000Z", "hoa": {"fee": 700}, "listingAgent": {"name": "Someone", "phone": "555"}, **more}

    def run_feed(self, path, day, answer):
        with mock.patch.dict("os.environ", {"RENTCAST_API_KEY": "secret-key"}), mock.patch.object(listings, "LISTING_CITIES", ["Jersey City"]):
            return listings.update(path, day, answer)

    def test_prices_are_logged_and_sold_homes_leave(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "listings.json"
            self.run_feed(path, "2026-12-01", lambda p, k: [self.row(1, 900000), self.row(2, 500000)])
            note = self.run_feed(path, "2026-12-08", lambda p, k: [self.row(1, 850000)])
            page = listings.for_page(folder)
            self.assertEqual([x["log"] for x in page["items"]], [[["2026-12-01", 900000], ["2026-12-08", 850000]]])
            self.assertIn("2 calls", note)
            self.assertNotIn("Someone", path.read_text())

    def test_a_failure_removes_nothing_and_hides_the_key(self):
        def broken(params, key):
            raise OSError(key)

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "listings.json"
            self.run_feed(path, "2026-12-01", lambda p, k: [self.row(1, 900000)])
            note = self.run_feed(path, "2026-12-08", broken)
            self.assertEqual(len(listings.for_page(folder)["items"]), 1)
            self.assertNotIn("secret-key", note)

    def test_free_allowance_is_never_passed(self):
        asked = []
        full = [self.row(i, 500000) for i in range(listings.PAGE)]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "listings.json"
            for day in ("2026-12-01", "2026-12-08"):
                self.run_feed(path, day, lambda p, k: asked.append(1) or full)
        self.assertEqual(len(asked), listings.MONTHLY_CAP)


class Model(unittest.TestCase):
    def test_season_is_recovered(self):
        wave = {m: 0.1 * math.sin(m / 12 * 2 * math.pi) for m in range(1, 13)}
        series = [i * 0.002 + wave[int(m[5:])] for i, m in enumerate(MONTHS)]
        found = analysis.season(series, MONTHS)
        for m in wave:
            self.assertAlmostEqual(found[m], wave[m], places=2)

    def test_backtest_only_looks_backward(self):
        y = [math.sin(i / 9) + i / 50 for i in range(80)]
        for f in analysis.METHODS.values():
            changed = y[:51] + [99] * 29
            self.assertEqual(f(y, 50, 12), f(changed, 50, 12))

    def test_steady_growth_picks_a_trend_method(self):
        a = {"id": "x", "thin": False, "s": {"zhvi": [500000 * 1.004**i for i in range(125)]}}
        report = analysis.add_forecasts([a], MONTHS)
        self.assertEqual(report["zhvi"]["method"], "the long-run drift")
        self.assertAlmostEqual(a["fc"]["zhvi"]["mid"][-1] / a["fc"]["zhvi"]["base"], 1.004**12, places=6)

    def test_restarted_series_is_cut(self):
        self.assertEqual(analysis.after_break([100, 101, None, None, 130, 131]), [None] * 4 + [130, 131])
        self.assertEqual(analysis.after_break([100, None, 101, 102]), [100, None, 101, 102])

    def test_rolling_and_labels(self):
        self.assertEqual(analysis.rolling([1, 2, 3, None], 3), [None, None, 2, 2.5])
        self.assertEqual([analysis.label(v) for v in (0, 35, 50, 64.9, 100)],
                         ["Buyer's market", "Leans buyer", "Balanced", "Leans seller", "Seller's market"])


class Built(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = analysis.build(ROOT / "data", {"sources": {}})
        cls.by = {a["id"]: a for a in cls.data["areas"]}

    def test_series_line_up(self):
        n = len(self.data["months"])
        for a in self.data["areas"]:
            for k, s in a["s"].items():
                self.assertEqual(len(s), n, (a["id"], k))
        json.dumps(self.data, allow_nan=False)

    def test_city_total_adds_up(self):
        parts = [self.by[z]["s"]["active"][-1] for z in self.data["jc"]]
        self.assertAlmostEqual(self.by["jc"]["s"]["active"][-1], sum(parts), delta=0.5)

    def test_early_pending_counts_are_dropped(self):
        cut = self.data["months"].index(analysis.PENDING_FROM)
        for a in self.data["areas"]:
            self.assertTrue(all(v is None for v in a["s"].get("pend", [])[:cut]))

    def test_newport_has_full_history(self):
        a = self.by["07310"]
        self.assertGreaterEqual(sum(v is not None for v in a["s"][a["main"]]), 120)
        self.assertIn(a["main"], a["fc"])

    def test_scores_and_forecasts_are_sane(self):
        for a in self.data["areas"]:
            self.assertTrue(all(v is None or 0 <= v <= 100 for v in a.get("score", [])))
            for f in a.get("fc", {}).values():
                self.assertTrue(all(l < m < h for l, m, h in zip(f["low"], f["mid"], f["high"])))
                spread = [h / l for l, h in zip(f["low"], f["high"])]
                self.assertTrue(all(b >= a * 0.9999 for a, b in zip(spread, spread[1:])))


if __name__ == "__main__":
    unittest.main()

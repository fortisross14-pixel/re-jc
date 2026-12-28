#!/usr/bin/env python3
"""Download the latest market data and rebuild index.html.

    python3 refresh.py            download, then rebuild
    python3 refresh.py --offline  rebuild from the saved data only
    python3 refresh.py --only mortgage zhvi_zip   download just these

Standard library only. The national files are large (up to 850 MB), so they are
streamed in parallel pieces and only the local rows are kept, in data/raw/.
If a source fails, its last good file stays in place and the page says so.
"""
import argparse
import csv
import datetime as dt
import io
import json
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import analysis
import listings
from areas import COUNTY_FIPS, METRO_CBSA, NEIGHBORHOOD_CITIES, ZIPS

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
STATUS = ROOT / "data" / "status.json"

RDC = "https://econdata.s3-us-west-2.amazonaws.com/Reports/"
ZIL = "https://files.zillowstatic.com/research/public_csvs/"
TIER = "uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=MORTGAGE30US"
TIGER = (
    "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/"
    "PUMA_TAD_TAZ_UGA_ZCTA/MapServer/1/query?where=ZCTA5+IN+("
    + ",".join(f"%27{z}%27" for z in ZIPS)
    + ")&outFields=ZCTA5&f=geojson&outSR=4326&geometryPrecision=5&maxAllowableOffset=0.0002"
)

zip_alt = "|".join("0?" + z[1:] for z in ZIPS)


def key(alternatives):
    """Rows of a Realtor.com file: month first, then the area code."""
    return rf'"?\d{{6}}"?,"?(?:{alternatives})"?,[^\n]*'


COUNTY_ROW = r"[^\n]*,Hudson County[,\r][^\n]*"
US_NY_ROW = r'\d+,\d+,(?:United States|"New York, NY"),[^\n]*'
CITY_ALT = "|".join(NEIGHBORHOOD_CITIES)

# name: (url, pattern that a wanted row matches, group on the page)
SOURCES = {
    "rdc_zip": (RDC + "Core/RDC_Inventory_Core_Metrics_Zip_History.csv", key(zip_alt), "realtor"),
    "rdc_county": (RDC + "Core/RDC_Inventory_Core_Metrics_County_History.csv", key(COUNTY_FIPS), "realtor"),
    "rdc_metro": (RDC + "Core/RDC_Inventory_Core_Metrics_Metro_History.csv", key(METRO_CBSA), "realtor"),
    "rdc_us": (RDC + "Core/RDC_Inventory_Core_Metrics_Country_History.csv", r'"?\d{6}[^\n]*', "realtor"),
    "hot_zip": (RDC + "Hotness/RDC_Inventory_Hotness_Metrics_Zip_History.csv", key(zip_alt), "realtor"),
    "hot_county": (RDC + "Hotness/RDC_Inventory_Hotness_Metrics_County_History.csv", key(COUNTY_FIPS), "realtor"),
    "hot_metro": (RDC + "Hotness/RDC_Inventory_Hotness_Metrics_Metro_History.csv", key(METRO_CBSA), "realtor"),
    "mortgage": (FRED, r"\d{4}-\d\d-\d\d,[^\n]*", "fred"),
    "zhvi_zip": (ZIL + "zhvi/Zip_zhvi_" + TIER, COUNTY_ROW, "zillow"),
    "zhvi_hood": (ZIL + "zhvi/Neighborhood_zhvi_" + TIER, COUNTY_ROW, "zillow"),
    "zhvi_city": (ZIL + "zhvi/City_zhvi_" + TIER, COUNTY_ROW, "zillow"),
    "zhvi_county": (ZIL + "zhvi/County_zhvi_" + TIER, r"\d+,\d+,Hudson County,[^\n]*,NJ,[^\n]*", "zillow"),
    "zhvi_metro": (ZIL + "zhvi/Metro_zhvi_" + TIER, US_NY_ROW, "zillow"),
    "zori_zip": (ZIL + "zori/Zip_zori_uc_sfrcondomfr_sm_month.csv", COUNTY_ROW, "zillow"),
    "zori_city": (ZIL + "zori/City_zori_uc_sfrcondomfr_sm_month.csv", COUNTY_ROW, "zillow"),
    "zori_county": (ZIL + "zori/County_zori_uc_sfrcondomfr_sm_month.csv", r"\d+,\d+,Hudson County,[^\n]*,NJ,[^\n]*", "zillow"),
    "zhvf_zip": (ZIL + "zhvf_growth/Zip_zhvf_growth_" + TIER, COUNTY_ROW, "zillow"),
}

for beds in (1, 2):  # values by size; these stay unbroken where the all-homes series does not
    for level in ("zip", "city", "county", "metro"):
        url, pattern, group = SOURCES[f"zhvi_{level}"]
        SOURCES[f"bed{beds}_{level}"] = (url.replace("_zhvi_uc_", f"_zhvi_bdrmcnt_{beds}_uc_"), pattern, group)

BLOCK = 1 << 20
PIECE = 48 << 20  # one ranged request


def request(url, first=None, last=None, method="GET"):
    head = {}  # FRED drops requests that carry an unfamiliar User-Agent, so keep Python's own
    if first is not None:
        head["Range"] = f"bytes={first}-{last}"
    return urllib.request.urlopen(urllib.request.Request(url, headers=head, method=method), timeout=30)


def scan(stream, row):
    """Return (text before the first newline, wanted rows, text after the last)."""
    head, rows, carry = None, [], b""
    while block := stream.read(BLOCK):
        carry += block
        if head is None:
            cut = carry.find(b"\n")
            if cut < 0:
                continue
            head, carry = carry[: cut + 1], carry[cut + 1 :]
        cut = carry.rfind(b"\n") + 1
        rows += row.findall(carry, 0, cut)
        carry = carry[cut:]
    if head is None:
        return carry, [], b""
    return head, rows, carry


def with_retry(work, tries=3):
    for n in range(tries):
        try:
            return work()
        except Exception as err:
            if getattr(err, "code", None) in (400, 403, 404) or n == tries - 1:
                raise
            time.sleep(2**n)


def fetch_rows(url, pattern, pool):
    """Download url, keeping its header line and the rows that match pattern."""
    row = re.compile(rb"^" + pattern.encode() + rb"$", re.M)

    def size():
        with request(url, method="HEAD") as r:
            ranged = r.headers.get("Accept-Ranges") == "bytes"
            return int(r.headers.get("Content-Length") or 0) if ranged else 0

    try:
        total = with_retry(size)
    except Exception:
        total = 0  # some servers refuse HEAD; the plain download decides

    def piece(first, last):
        def work():
            with request(url, first, last) as r:
                if first is not None and r.status != 206:
                    raise IOError("server ignored the byte range")
                return scan(r, row)

        return with_retry(work)

    if total > PIECE:
        starts = range(0, total, PIECE)
        parts = list(pool.map(lambda s: piece(s, min(s + PIECE, total) - 1), starts))
    else:
        parts = [piece(None, None)]

    header, out, seam = parts[0][0], [], b""
    for n, (head, rows, tail) in enumerate(parts):
        if n:  # a line cut in two by the piece boundary
            for line in (seam + head).splitlines():
                out += row.findall(line)
        out += rows
        seam = tail
    out += row.findall(seam)
    lines = [header.strip(b"\r\n")] + [r.strip(b"\r") for r in out]
    return b"\n".join(lines).decode("utf-8-sig") + "\n", len(out)


def latest(text):
    """Newest date in an extract: from its rows, or its columns (Zillow)."""
    rows = list(csv.reader(io.StringIO(text)))
    across = [c for c in rows[0] if re.fullmatch(r"\d{4}-\d\d-\d\d", c)]
    if across:
        return max(across)
    found = [r[0] for r in rows[1:] if re.fullmatch(r"\d{6}|\d{4}-\d\d-\d\d", r[0])]
    return max(d if "-" in d else f"{d[:4]}-{d[4:]}-01" for d in found)


def update(name, pool):
    url, pattern, group = SOURCES[name]
    path = RAW / f"{name}.csv"
    try:
        text, count = fetch_rows(url, pattern, pool)
        if not count:
            raise ValueError("no local rows found; the file format may have changed")
        newest = latest(text)
        if path.exists():
            saved = path.read_text()
            if newest < latest(saved):
                raise ValueError("downloaded file is older than the saved one")
            if count < 0.8 * (len(saved.splitlines()) - 1):
                raise ValueError("downloaded file has far fewer local rows than the saved one")
        path.write_text(text)
        print(f"  ok    {name:12} {count:5} rows, to {newest}")
        return name, {"ok": True, "group": group, "newest": newest}
    except Exception as err:
        kept = "kept the saved copy" if path.exists() else "nothing saved yet"
        print(f"  FAIL  {name:12} {err} ({kept})")
        return name, {"ok": False, "group": group, "error": str(err),
                      "newest": latest(path.read_text()) if path.exists() else None}


def update_shapes():
    """ZIP outlines change once a decade, so they are downloaded only once."""
    path = ROOT / "data" / "zips.geojson"
    if path.exists():
        return
    try:
        with with_retry(lambda: request(TIGER)) as r:
            shapes = json.load(r)
        if len(shapes["features"]) < len(ZIPS) - 2:
            raise ValueError(f"only {len(shapes['features'])} outlines")
        path.write_text(json.dumps(shapes, separators=(",", ":")))
        print(f"  ok    map outlines ({len(shapes['features'])})")
    except Exception as err:
        print(f"  FAIL  map outlines: {err} (a tile map is used instead)")


def main():
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("--offline", action="store_true", help="rebuild from the saved data only")
    args.add_argument("--only", metavar="NAME", nargs="+", choices=SOURCES, help="download just these sources")
    args = args.parse_args()
    offline = args.offline
    RAW.mkdir(parents=True, exist_ok=True)

    status = json.loads(STATUS.read_text()) if STATUS.exists() else {"sources": {}}
    if not offline:
        print("Downloading")
        with ThreadPoolExecutor(8) as pieces, ThreadPoolExecutor(4) as files:
            done = dict(files.map(lambda n: update(n, pieces), args.only or SOURCES))
        update_shapes()
        if not args.only:
            print("  " + listings.update(ROOT / "data" / "listings.json"))
        status = {"checked": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"), "sources": {**status["sources"], **done}}
        STATUS.write_text(json.dumps(status, indent=1) + "\n")

    if not (RAW / "rdc_zip.csv").exists():
        sys.exit("No listing data saved, so there is nothing to build.")
    data = analysis.build(ROOT / "data", status)
    data["listings"] = listings.for_page(ROOT / "data")
    text = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    page = (ROOT / "page" / "template.html").read_text().replace("/*LISTINGS_JS*/", (ROOT / "page" / "listings.js").read_text()).replace("/*DATA*/null", text)
    (ROOT / "index.html").write_text(page)
    print(f"Built index.html ({len(page) // 1024} KB), listings to {data['months'][-1]}")
    if not offline and not all(done[n]["ok"] for n in ("rdc_zip", "rdc_county") if n in done):
        sys.exit("Core listing data did not refresh; the page was built from the saved copy.")


if __name__ == "__main__":
    main()

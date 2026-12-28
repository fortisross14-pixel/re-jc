"""Turn the saved extracts into everything the page shows.

Order of work: read series -> combine areas -> market score -> forecast -> notes.
Every series is a list aligned with one shared list of months, None where missing.
"""
import bisect
import csv
import datetime as dt
import json
import math
from pathlib import Path
from statistics import mean, median

from areas import JERSEY_CITY, NEIGHBORHOOD_CITIES, ZIPS

START = "2016-07"
PENDING_FROM = "2024-01"  # earlier pending counts are visibly incomplete at the source
HORIZON = 12
THIN = 15  # fewer active listings than this makes monthly figures unreliable
BANDS = [(35, "Buyer's market"), (45, "Leans buyer"), (55, "Balanced"), (65, "Leans seller"), (101, "Seller's market")]

RDC_FIELDS = {
    "price": "median_listing_price",
    "ppsf": "median_listing_price_per_square_foot",
    "active": "active_listing_count",
    "new": "new_listing_count",
    "dom": "median_days_on_market",
    "cut": "price_reduced_share",
    "pend": "pending_listing_count",
}


# ---------- reading ----------

def month_range(first, last):
    y, m = map(int, first.split("-"))
    out = []
    while (now := f"{y}-{m:02d}") <= last:
        out.append(now)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def add_months(month, n):
    y, m = map(int, month.split("-"))
    y, m = divmod(y * 12 + m - 1 + n, 12)
    return f"{y}-{m + 1:02d}"


def rows_of(raw, name):
    path = raw / f"{name}.csv"
    if not path.exists():
        return []
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def number(text):
    try:
        value = float(text)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def month_of(row):
    return f"{row['month_date_yyyymm'][:4]}-{row['month_date_yyyymm'][4:]}"


def wide(row):
    """Zillow keeps one row per place and one column per month."""
    return {c[:7]: number(v) for c, v in row.items() if c and len(c) == 10 and c[4] == "-" and number(v) is not None}


# ---------- small series tools ----------

def rolling(series, n):
    """Trailing mean over n months; needs at least two thirds of them."""
    out = []
    for i in range(len(series)):
        have = [v for v in series[max(0, i - n + 1) : i + 1] if v is not None]
        out.append(mean(have) if i >= n - 1 and len(have) * 3 >= n * 2 else None)
    return out


def last(series):
    return next((v for v in reversed(series) if v is not None), None)


def back(series, n):
    """Value n months before the newest one that exists."""
    end = next((i for i in range(len(series) - 1, -1, -1) if series[i] is not None), None)
    return None if end is None or end < n else series[end - n]


def change(series, n):
    now, then = last(series), back(series, n)
    return now / then - 1 if now and then else None


def after_break(series):
    """Drop history before a gap that the series jumps across.

    Zillow sometimes stops publishing a place and restarts at another level.
    A change measured across that is a change of method, not of price.
    """
    out, seen = list(series), None
    for i, v in enumerate(series):
        if v is None:
            continue
        if seen is not None and i - seen > 1 and abs(math.log(v / series[seen])) > 0.02 * (i - seen):
            out[:i] = [None] * i
        seen = i
    return out


MAIN = ("zhvi", "bed2", "bed1", "trend")
SIZES = {"zhvi": "home", "bed2": "two-bedroom home", "bed1": "one-bedroom home"}


def main_measure(s):
    """The first price measure that is current and long enough to compare."""
    for k in MAIN:
        line = s.get(k, [])
        if last(line[-3:]) is not None and sum(v is not None for v in line) > 24:
            return k
    return next((k for k in MAIN if last(s.get(k, [])) is not None), "trend")


def season(series, months):
    """Typical gap between each calendar month and the year around it."""
    gaps = {m: [] for m in range(1, 13)}
    for i in range(6, len(series) - 6):
        window = series[i - 6 : i + 7]
        if None in window:
            continue
        around = (sum(window[1:-1]) + (window[0] + window[-1]) / 2) / 12
        gaps[int(months[i][5:])].append(series[i] - around)
    if min(map(len, gaps.values())) < 3:
        return {m: 0.0 for m in gaps}
    typical = {m: median(g) for m, g in gaps.items()}
    level = mean(typical.values())
    return {m: v - level for m, v in typical.items()}


def deseason(series, months):
    s = season(series, months)
    return [None if v is None else v - s[int(m[5:])] for v, m in zip(series, months)]


def logs(series):
    return [math.log(v) if v and v > 0 else None for v in series]


# ---------- market score ----------

def signals(area, months):
    """The four signals, seasonally adjusted and smoothed. Higher favours sellers."""
    s = area["s"]
    fresh = rolling(s["new"], 3)
    stock = [a / n if a is not None and n else None for a, n in zip(s["active"], fresh)]
    area["s"]["supply"] = stock
    raw = {
        "dom": [None if v is None else -v for v in logs(s["dom"])],
        "cut": [None if v is None else -v for v in s["cut"]],
        "supply": [None if v is None else -v for v in logs(stock)],
        "demand": s["demand"],
    }
    return {k: rolling(deseason(v, months), 3) for k, v in raw.items()}


def label(score):
    return next(name for top, name in BANDS if score < top)


def add_scores(areas, months):
    found = {a["id"]: signals(a, months) for a in areas if "active" in a["s"] and a["id"] not in ("metro", "us")}
    pool = {}
    for k in ("dom", "cut", "supply", "demand"):
        pool[k] = sorted(
            v for a in areas if a["kind"] == "zip" and not a["thin"] for v in found[a["id"]][k] if v is not None
        )
    for a in areas:
        if a["id"] not in found:
            continue
        parts = {
            k: [None if v is None or not pool[k] else 100 * (bisect.bisect_left(pool[k], v) + bisect.bisect_right(pool[k], v)) / 2 / len(pool[k]) for v in series]
            for k, series in found[a["id"]].items()
        }
        a["score"] = [mean(have) if len(have := [p[i] for p in parts.values() if p[i] is not None]) >= 3 else None
                      for i in range(len(months))]
        a["parts"] = {k: p[-1] for k, p in parts.items()}


# ---------- forecast ----------

def growth(y, i, n):
    n = min(n, i)
    return (y[i] - y[i - n]) / n


def fade(h, keep=0.9):
    """Total months of trend left in h months when it fades 10% a month."""
    return keep * (1 - keep**h) / (1 - keep)


METHODS = {
    "no change": lambda y, i, h: y[i],
    "the last year's trend, fading out": lambda y, i, h: y[i] + growth(y, i, 12) * fade(h),
    "the last six months' trend, fading out": lambda y, i, h: y[i] + growth(y, i, 6) * fade(h),
    "the long-run drift": lambda y, i, h: y[i] + growth(y, i, i) * h,
    "a blend of the last year's trend and the long-run drift":
        lambda y, i, h: y[i] + (growth(y, i, 12) * fade(h) + growth(y, i, i) * h) / 2,
}
WARMUP = 36


def misses(y, method):
    """Replay a method at every past month: absolute log error by horizon."""
    f = METHODS[method]
    return {h: [abs(f(y, i, h) - y[i + h]) for i in range(WARMUP, len(y) - h)] for h in range(1, HORIZON + 1)}


def quantile(values, q):
    v = sorted(values)
    at = q * (len(v) - 1)
    lo = int(at)
    return v[lo] + (v[min(lo + 1, len(v) - 1)] - v[lo]) * (at - lo)


def add_forecasts(areas, months):
    """Pick one method per price measure, for all areas together, then project."""
    report = {}
    for metric in ("zhvi", "bed2", "bed1", "ppsf"):
        lines = {}
        for a in areas:
            series = a["s"].get(metric)
            if not series:
                continue
            y = logs(series)
            shape = {m: 0.0 for m in range(1, 13)}
            if metric == "ppsf":  # Zillow's index is already smoothed and adjusted
                shape = season(y, months)
                y = rolling(deseason(y, months), 3)
            first = next((i for i, v in enumerate(y) if v is not None), len(y))
            end = max((i for i, v in enumerate(y) if v is not None), default=-1)
            y = y[first : end + 1]
            if None in y or len(y) < WARMUP + HORIZON + 24:
                continue
            lines[a["id"]] = (a, y, shape, months[end])
        judged = [v for v in lines.values() if not v[0]["thin"]]
        if not judged:
            continue
        tests = {m: {v[0]["id"]: misses(v[1], m) for v in lines.values()} for m in METHODS}

        def size(method):
            return mean(mean(tests[method][v[0]["id"]][h]) for v in judged for h in range(3, HORIZON + 1))

        best = min(METHODS, key=size)
        shown = "trend" if metric == "ppsf" else metric  # the page draws the smoothed line
        report[shown] = {"method": best, "gain": 1 - size(best) / size("no change")}
        for key, (a, y, shape, start) in lines.items():
            mid, wide_by = [], 0
            low, high = [], []
            for h in range(1, HORIZON + 1):
                wide_by = max(wide_by, quantile(tests[best][key][h], 0.8))
                centre = METHODS[best](y, len(y) - 1, h)
                mid.append(math.exp(centre))
                low.append(math.exp(centre - wide_by))
                high.append(math.exp(centre + wide_by))
            a.setdefault("fc", {})[shown] = {"from": start, "base": math.exp(y[-1]), "mid": mid, "low": low, "high": high,
                       "typical": math.exp(mean(tests[best][key][HORIZON])) - 1}
    return report


# ---------- written notes ----------

NAMES = "January February March April May June July August September October November December".split()


def pct(x, digits=0):
    return f"{abs(x) * 100:.{digits}f}%"


def moved(x, up="up", down="down", flat=0.01):
    if abs(x) < flat:
        return "about the same as"
    return f"{up if x > 0 else down} {pct(x, 1 if abs(x) < 0.1 else 0)} from"


def listed(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def spoken(month):
    return f"{NAMES[int(month[5:]) - 1]} {month[:4]}"


def signed(x):
    n = round(x * 100)
    return f"{n:+d}%" if n else "0%"


def whole(x):
    return math.floor(round(x, 1) + 0.5)  # round halves up, as the page does


def money(x):
    return f"${x:,.0f}"


def payment(price, rate):
    r = rate / 1200
    return 0.8 * price * r / (1 - (1 + r) ** -360)


def typical_for_month(series, months):
    """Average of the same calendar month in earlier years."""
    same = [v for v, m in zip(series[:-1], months[:-1]) if m[5:] == months[-1][5:] and v is not None]
    return mean(same) if len(same) >= 4 else None


def write_notes(a, months, rates, us, report):
    s, out = a["s"], []
    score = last(a.get("score", []))
    if score is not None:
        year = back(a["score"], 12)
        text = f"The market score is {whole(score)} out of 100: {label(score).lower()}."
        if year is not None:
            d = score - year
            text += (" That is little changed from a year ago." if abs(d) < 4 else
                     f" A year ago it was {whole(year)}, so conditions have moved toward {'sellers' if d > 0 else 'buyers'}.")
        sellers = {"dom": "homes sell quickly", "cut": "price cuts are rare", "supply": "stock is tight", "demand": "listings draw many views"}
        buyers = {"dom": "homes take longer to sell", "cut": "price cuts are common", "supply": "stock is plentiful", "demand": "listings draw few views"}
        strong = [sellers[k] for k, v in a["parts"].items() if v is not None and v >= 60]
        weak = [buyers[k] for k, v in a["parts"].items() if v is not None and v <= 40]
        if strong:
            text += f" Helping sellers: {listed(strong)}."
        if weak:
            text += f" Helping buyers: {listed(weak)}."
        out.append(["Who has the upper hand", text])

    lines = []
    if last(s.get("zhvi", [])) is not None:
        y = change(s["zhvi"], 12)
        if y is not None:
            lines.append(f"Zillow puts the typical home at {money(last(s['zhvi']))}, {moved(y)} a year ago.")
        elif "old_zhvi" in s:
            start = next(i for i, v in enumerate(s["zhvi"]) if v is not None)
            end = max(i for i in range(start) if s["old_zhvi"][i] is not None)
            jump = s["zhvi"][start] / s["old_zhvi"][end] - 1
            lines.append(f"Zillow's figure for all homes, {money(last(s['zhvi']))}, stopped after {spoken(months[end])} and restarted in "
                         f"{spoken(months[start])} {pct(jump)} {'higher' if jump > 0 else 'lower'}. That is a break in the data, not a price move, so use the figures by size.")
    sizes = [f"{n} homes at {money(last(s[k]))}, {moved(change(s[k], 12))} a year ago"
             for k, n in (("bed1", "one-bedroom"), ("bed2", "two-bedroom")) if change(s.get(k, []), 12) is not None]
    if sizes:
        lines.append(f"By size, Zillow has {' and '.join(sizes)}.")
    if last(s.get("ppsf", [])) is not None:
        y = change(s["trend"], 12)
        lines.append(f"Sellers are asking {money(last(s['trend']))} per square foot (three-month average, seasonally adjusted), {moved(y)} a year ago.")
    basis = a["main"] if a["main"] in SIZES else "price"
    price = last(s.get(basis, []))
    if price and last(rates) and back(rates, 12):
        old = back(s[basis], 12)
        now = payment(price, last(rates))
        if old:
            was = payment(old, back(rates, 12))
            what = f"Zillow's typical {SIZES[basis]} value" if basis in SIZES else "the median asking price"
            lines.append(f"On {what} of {money(price)}, with 20% down at {NAMES[int(months[-1][5:]) - 1]}'s {last(rates):.2f}% rate, "
                         f"loan payments would be about {money(now)} a month, against {money(was)} a year earlier. Taxes and fees are extra.")
    if last(s.get("zori", [])) is not None and (y := change(s["zori"], 12)) is not None:
        lines.append(f"Rents average {money(last(s['zori']))} a month, {moved(y)} a year ago.")
    if lines:
        out.append(["Prices", " ".join(lines)])

    if "active" in s:
        n, y, usual = s["active"][-1], change(s["active"], 12), typical_for_month(s["active"], months)
        lines = [f"{n:,.0f} homes were for sale in {NAMES[int(months[-1][5:]) - 1]}, {moved(y)} a year earlier."]
        if usual:
            d = n / usual - 1
            lines.append("That is close to normal for the month." if abs(d) < 0.08 else
                         f"That is {pct(d)} {'more' if d > 0 else 'fewer'} than this month's average since 2016.")
        f = change(rolling(s["new"], 3), 12)
        if f is not None and y is not None:
            if y > 0.05 and f < 0.03:
                lines.append("New listings have not grown, which suggests stock is building because buyers are slower to act.")
            elif y > 0.05:
                lines.append(f"New listings over three months are up {pct(f)}, so more owners are choosing to sell.")
            elif y < -0.05 and f < -0.03:
                lines.append(f"New listings over three months are down {pct(f)}, so fewer owners are choosing to sell.")
        out.append(["Homes for sale", " ".join(lines)])

        d, y = s["dom"][-1], back(s["dom"], 12)
        lines = [f"The typical listing has been up for {d:.0f} days, against {y:.0f} a year earlier"
                 + (f" and {us['s']['dom'][-1]:.0f} nationally." if a["id"] != "us" else ".")]
        c, y = s["cut"][-1], back(s["cut"], 12)
        lines.append(f"{c * 100:.0f}% of listings took a price cut in the month; a year earlier it was {y * 100:.0f}%.")
        p, y = s["pend"][-1], back(s["pend"], 12)
        if p is not None and y:
            lines.append(f"{p:,.0f} homes were under contract, {moved(p / y - 1)} a year earlier."
                         + (" Counts this small swing a lot." if min(p, y) < 15 else ""))
        out.append(["Speed and bargaining", " ".join(lines)])

        shape = season(logs(s["dom"]), months)
        if any(shape.values()) and not a["thin"]:
            fast, slow = min(shape, key=shape.get), max(shape, key=shape.get)
            out.append(["Time of year", f"Listings here are usually freshest in {NAMES[fast - 1]} and have sat longest by "
                        f"{NAMES[slow - 1]}. Sellers tend to do best listing toward the first, and buyers tend to have more room near the second."])

    if a["main"] in a.get("fc", {}):
        f, r = a["fc"][a["main"]], report[a["main"]]
        what = f"{SIZES[a['main']]} values" if a["main"] in SIZES else "asking prices per square foot"
        mid, low, high = (f[k][-1] / f["base"] - 1 for k in ("mid", "low", "high"))
        way = "roughly flat" if abs(mid) < 0.01 else f"{'up' if mid > 0 else 'down'} about {pct(mid, 1)}"
        text = (f"The central estimate has {what} {way} over the next 12 months. The likely range runs from "
                f"{signed(low)} to {signed(high)}. In past tests here, the one-year estimate missed by {pct(f['typical'], 1)} on average.")
        if r["method"] == "no change":
            text += " No trend-following method did better than assuming no change, so that is what this uses."
        if low < 0 < high:
            text += " The range includes both a rise and a fall, so don't plan around the direction."
        if a.get("zf"):
            text += f" Zillow's own 12-month forecast{' for all homes' if a['main'] != 'zhvi' else ''} is {a['zf'][-1][1]:+.1f}%."
        out.append(["Next 12 months", text])
    elif a.get("zf"):
        out.append(["Next 12 months", f"Zillow forecasts {a['zf'][-1][1]:+.1f}% for home values here. The price history is too short to test an estimate of our own."])

    if score is not None:
        if score < 45:
            text = "Buyers can afford to compare, negotiate and ask for repairs or credits. Sellers should price to the latest contracts nearby, since overpriced homes are sitting."
        elif score <= 55:
            text = "Neither side has a clear edge. Well-priced homes should still move, while ambitious prices invite negotiation."
        else:
            text = "Buyers should have financing ready and expect competition for good homes. Sellers can hold firm, but the price still has to be credible."
        out.append(["What it means", text])
    if a["thin"]:
        out.insert(0, ["Small sample", "Few homes are listed here at a time, so one or two sales can swing these figures. Read the direction, not the exact numbers."])
    return out


# ---------- putting it together ----------

def combine(parts, months):
    """Add several ZIPs up. Medians become averages weighted by active listings."""
    out = {}
    for k in ("active", "new", "pend"):
        out[k] = [sum(v) if None not in (v := [p["s"][k][i] for p in parts]) else None for i in range(len(months))]
    for k in ("price", "ppsf", "dom", "cut", "demand"):
        out[k] = []
        for i in range(len(months)):
            have = [(p["s"][k][i], p["s"]["active"][i]) for p in parts if p["s"][k][i] is not None and p["s"]["active"][i]]
            out[k].append(sum(v * w for v, w in have) / sum(w for _, w in have) if have else None)
    return out


def build(folder, status):
    raw = Path(folder) / "raw"
    core = {n: rows_of(raw, n) for n in ("rdc_zip", "rdc_county", "rdc_metro", "rdc_us")}
    zillow = {n: rows_of(raw, n) for n in ("zhvi_zip", "zhvi_hood", "zhvi_city", "zhvi_county", "zhvi_metro",
                                            *(f"bed{b}_{l}" for b in (1, 2) for l in ("zip", "city", "county", "metro")),
                                            "zori_zip", "zori_city", "zori_county", "zhvf_zip")}
    newest = max(month_of(r) for r in core["rdc_zip"])
    months = month_range(START, newest)
    at = {m: i for i, m in enumerate(months)}

    def listing(core_rows, hot_rows):
        s = {k: [None] * len(months) for k in [*RDC_FIELDS, "demand"]}
        for r in core_rows:
            if (i := at.get(month_of(r))) is not None:
                for k, column in RDC_FIELDS.items():
                    s[k][i] = number(r[column])
        for r in hot_rows:
            if (i := at.get(month_of(r))) is not None:
                s["demand"][i] = number(r["demand_score"])
        s["pend"] = [v if m >= PENDING_FROM else None for v, m in zip(s["pend"], months)]
        return s

    def place(name, test, field):
        """Zillow values for the one row that passes the test, on our months."""
        for r in zillow[name]:
            if test(r):
                values = wide(r)
                line = [values.get(m) for m in months]
                if all(v is None for v in line):
                    return {}
                kept = after_break(line)
                # The part before a break is still drawn, but never compared or forecast from.
                return {field: kept} | ({"old_" + field: line} if kept != line and field == "zhvi" else {})
        return {}

    hot = {n: rows_of(raw, n) for n in ("hot_zip", "hot_county", "hot_metro")}
    areas = []

    def add(id, name, kind, s, **more):
        active = [v for v in s.get("active", [])[-12:] if v is not None]
        areas.append({"id": id, "name": name, "kind": kind, "s": s, "thin": bool(active) and mean(active) < THIN, **more})
        return areas[-1]

    for z, name in ZIPS.items():
        mine = [r for r in core["rdc_zip"] if r["postal_code"].zfill(5) == z]
        if not mine:
            continue
        s = listing(mine, [r for r in hot["hot_zip"] if r["postal_code"].zfill(5) == z])
        for source, field in (("zhvi_zip", "zhvi"), ("bed1_zip", "bed1"), ("bed2_zip", "bed2"), ("zori_zip", "zori")):
            s |= place(source, lambda r: r["RegionName"].zfill(5) == z, field)
        a = add(z, name, "zip", s)
        for r in zillow["zhvf_zip"]:
            if r["RegionName"].zfill(5) == z and wide(r):
                a["zf"] = sorted(wide(r).items())

    city = [a for a in areas if a["id"] in JERSEY_CITY]
    s = combine(city, months)
    for source, field in (("zhvi_city", "zhvi"), ("bed1_city", "bed1"), ("bed2_city", "bed2"), ("zori_city", "zori")):
        s |= place(source, lambda r: r["RegionName"] == "Jersey City", field)
    add("jc", "Jersey City (all)", "group", s)

    s = listing(core["rdc_county"], hot["hot_county"])
    for source, field in (("zhvi_county", "zhvi"), ("bed1_county", "bed1"), ("bed2_county", "bed2"), ("zori_county", "zori")):
        s |= place(source, lambda r: True, field)
    add("hudson", "Hudson County", "group", s)
    s = listing(core["rdc_metro"], hot["hot_metro"])
    for field in ("zhvi", "bed1", "bed2"):
        s |= place(field + "_metro", lambda r: r["RegionName"] == "New York, NY", field)
    add("metro", "New York metro", "group", s)
    s = listing(core["rdc_us"], [])
    for field in ("zhvi", "bed1", "bed2"):
        s |= place(field + "_metro", lambda r: r["RegionName"] == "United States", field)
    us = add("us", "United States", "group", s)

    for r in zillow["zhvi_hood"]:
        if r["City"] in NEIGHBORHOOD_CITIES:
            line = after_break([wide(r).get(m) for m in months])
            if last(line[-3:]) is not None:
                add("n" + r["RegionID"], f"{r['RegionName']} ({'JC' if r['City'] == 'Jersey City' else r['City']})", "hood", {"zhvi": line})

    weekly = {}
    for r in rows_of(raw, "mortgage"):
        day, value = list(r.values())[:2]
        if number(value) is not None:
            weekly.setdefault(day[:7], []).append(number(value))
    rates = [mean(weekly[m]) if m in weekly else None for m in months]

    for a in areas:
        if "ppsf" in a["s"]:  # the line the page draws: seasonally adjusted, three-month average
            line = rolling(deseason(logs(a["s"]["ppsf"]), months), 3)
            a["s"]["trend"] = [None if v is None else math.exp(v) for v in line]
        a["main"] = main_measure(a["s"])
    add_scores(areas, months)
    report = add_forecasts(areas, months)
    for a in areas:
        a["notes"] = write_notes(a, months, rates, us, report)
        if "score" in a:
            a["label"] = label(last(a["score"]))
        a["s"].pop("ppsf", None)
        a["s"].pop("demand", None)
        a["s"] = {k: [None if v is None else float(f"{v:.5g}") if k not in ("price", "zhvi", "old_zhvi", "bed1", "bed2") else round(v) for v in line]
                  for k, line in a["s"].items()}
        if "score" in a:
            a["score"] = [None if v is None else round(v, 1) for v in a["score"]]
            a["parts"] = {k: None if v is None else round(v) for k, v in a["parts"].items()}
        for f in a.get("fc", {}).values():
            for k in ("mid", "low", "high"):
                f[k] = [float(f"{v:.5g}") for v in f[k]]
            f["base"], f["typical"] = float(f"{f['base']:.5g}"), round(f["typical"], 4)

    shapes = Path(folder) / "zips.geojson"
    outlines = {}
    if shapes.exists():
        for f in json.loads(shapes.read_text())["features"]:
            g = f["geometry"]
            polygons = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
            outlines[f["properties"]["ZCTA5"]] = [ring for p in polygons for ring in p]
    return {
        "built": dt.date.today().isoformat(), "checked": status.get("checked"), "months": months,
        "rate": [None if v is None else round(v, 2) for v in rates],
        "rateNow": next(([d, number(v)] for d, v in reversed([list(r.values())[:2] for r in rows_of(raw, "mortgage")]) if number(v)), None),
        "areas": areas, "jc": JERSEY_CITY, "report": report, "shapes": outlines, "sources": status["sources"],
    }

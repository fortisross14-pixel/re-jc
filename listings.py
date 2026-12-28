"""Homes for sale from RentCast, a licensed listings API.

Needs an API key in the RENTCAST_API_KEY environment variable; without one this
does nothing. The free plan allows 50 calls a month and charges for more, so
calls are counted in data/listings.json and stop at MONTHLY_CAP.

Every price seen is logged with its date. That log is what price drops are
measured from, so it grows more useful with each refresh.
"""
import csv
import datetime as dt
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path

from areas import LISTING_CITIES, ZIPS

API = "https://api.rentcast.io/v1/listings/sale"
MONTHLY_CAP = 45
PAGE = 500
KEEP_GONE_DAYS = 60
SKIP_TYPES = {"Land"}


def load(path):
    return json.loads(path.read_text()) if path.exists() else {"updated": None, "calls": {}, "items": {}}


def ask(params, key):
    url = API + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers={"X-Api-Key": key, "Accept": "application/json"}), timeout=60) as r:
        return json.load(r)


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None


def tidy(row):
    """Keep only what the page uses. Agent names and contacts are left out on purpose."""
    zipcode, price = str(row.get("zipCode") or ""), number(row.get("price"))
    if zipcode not in ZIPS or not price or row.get("propertyType") in SKIP_TYPES:
        return None
    street = " ".join(str(row.get(k) or "") for k in ("addressLine1", "addressLine2")).strip()
    fee = row.get("hoa").get("fee") if isinstance(row.get("hoa"), dict) else None
    return {
        "a": street or str(row.get("formattedAddress") or ""), "z": zipcode, "p": price,
        "s": number(row.get("squareFootage")), "b": row.get("bedrooms"), "h": row.get("bathrooms"),
        "f": number(fee), "y": number(row.get("yearBuilt")), "t": row.get("propertyType"),
        "l": str(row.get("listedDate") or "")[:10] or None,
    }


def past_prices(row):
    """Earlier times this home was put up for sale, with the price then."""
    out = []
    history = row.get("history")
    for day, event in (history.items() if isinstance(history, dict) else ()):
        if isinstance(event, dict) and event.get("event") == "Sale Listing" and number(event.get("price")) and re.fullmatch(r"\d{4}-\d\d-\d\d", day):
            out.append([day, event["price"]])
    return sorted(out)


def record(store, row, city, today):
    item = tidy(row)
    if not item or not row.get("id"):
        return None
    old = store["items"].get(row["id"], {})
    log = old.get("log") or [e for e in past_prices(row) if e[0] < today]
    if not log or log[-1][1] != item["p"]:
        log = log + [[today, item["p"]]]
    store["items"][row["id"]] = {**item, "q": city, "seen": today, "log": log}
    return row["id"]


def update(path, today=None, ask=ask):
    """Fetch what the month's allowance permits. Returns a line saying what happened."""
    key = os.environ.get("RENTCAST_API_KEY", "").strip()
    if not key:
        return "skip  listings: no RENTCAST_API_KEY set"
    today = today or dt.date.today().isoformat()
    month, store, notes = today[:7], load(path), []
    store["calls"] = {month: store["calls"].get(month, 0)}
    for city in LISTING_CITIES:
        found, offset, complete = set(), 0, False
        while store["calls"][month] < MONTHLY_CAP:
            store["calls"][month] += 1
            try:
                rows = ask({"city": city, "state": "NJ", "status": "Active", "limit": PAGE, "offset": offset}, key)
            except Exception as err:  # keep the saved listings; never print the key
                notes.append(f"{city} failed ({type(err).__name__} {getattr(err, 'code', '')})".replace(" )", ")"))
                break
            if not isinstance(rows, list):
                notes.append(f"{city}: unexpected answer")
                break
            found |= {i for r in rows if isinstance(r, dict) and (i := record(store, r, city, today))}
            if len(rows) < PAGE:
                complete = True
                break
            offset += PAGE
        else:
            notes.append(f"{city} stopped at the monthly limit of {MONTHLY_CAP} calls")
        if complete and found:  # only a full answer can show that a home is off the market
            for i, item in store["items"].items():
                if item["q"] == city and i not in found:
                    item.setdefault("gone", today)
            store["updated"] = today
    oldest = (dt.date.fromisoformat(today) - dt.timedelta(days=KEEP_GONE_DAYS)).isoformat()
    store["items"] = {i: v for i, v in store["items"].items() if v.get("gone", today) >= oldest}
    path.write_text(json.dumps(store, indent=0, sort_keys=True) + "\n")
    count = sum("gone" not in v for v in store["items"].values())
    return f"{'FAIL' if notes else 'ok'}  listings: {count} homes for sale, {store['calls'][month]} calls this month" + "".join("; " + n for n in notes)


def leads(path):
    """The hand-kept starter list in data/leads.csv: a few homes worth a look."""
    if not path.exists():
        return []
    with open(path, newline="") as f:
        return [{"a": r["address"], "z": r["zip"], "p": r["price"], "s": r["sqft"], "b": r["beds"], "h": r["baths"],
                 "was": r["was"], "found": r["found"]} for r in csv.DictReader(f)]


def for_page(folder):
    folder = Path(folder)
    store = load(folder / "listings.json")
    keep = "azpsbhfytl"
    return {"updated": store["updated"], "leads": leads(folder / "leads.csv"), "items": [
        {**{k: v[k] for k in keep if v.get(k) is not None}, "log": v["log"], "seen": v["seen"]}
        for v in store["items"].values() if "gone" not in v]}

# Hudson market watch

Is it a buyer's or a seller's market in Jersey City, Hoboken and the rest of
Hudson County, and which way is it going? Open `index.html` to see.

## Refresh the data

    python3 refresh.py

Needs Python 3.10 or newer and nothing else. It downloads the latest public files,
keeps the local rows in `data/raw/`, and rebuilds `index.html`. If a source is
down, its last good copy stays in use and the page says so.

- `python3 refresh.py --offline` rebuilds without downloading.
- `python3 refresh.py --only mortgage` downloads just one source.

## Automatic refresh

`.github/workflows/refresh.yml` runs the same command every Tuesday, or whenever you
press **Actions > Refresh market data > Run workflow**. It must be on the default
branch. To get a web address, set **Settings > Pages > Source** to **GitHub Actions**.

## Listings

The page compares each home with its area: price per square foot, size of the price
cut, days listed and monthly cost. Homes come from three places.

- **Live feed (optional).** Get a free API key at <https://www.rentcast.io/api>, then
  add it on GitHub under **Settings > Secrets and variables > Actions** as
  `RENTCAST_API_KEY`. Each refresh then loads homes for sale in Jersey City, Hoboken
  and Weehawken and logs every price, so cuts show up over time. The free plan covers
  50 calls a month; the code stops at 45. These listings appear on the public page, so
  read RentCast's terms before turning it on.
- **Your own.** Load a CSV or type one in, on the page. It stays in your browser.
- **Starter list.** `data/leads.csv`, found by web search and unverified. Each home
  leaves the page 45 days after its `found` date.

## Files

| File | Job |
|---|---|
| `areas.py` | Which places are covered |
| `refresh.py` | Download and build |
| `analysis.py` | Market score, forecast, written notes |
| `listings.py`, `page/listings.js` | Fetch homes for sale; compare them with the market |
| `page/template.html` | The page; edit this, not `index.html` |
| `DESIGN.md` | How it works and why |

Tests: `python3 -m unittest discover tests` and `node --test tests/listings.test.js`

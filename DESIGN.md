# Hudson market watch: design

A refreshable page that answers, for any part of Jersey City, Hoboken and the
rest of Hudson County: is this a buyer's or a seller's market, which way is it
moving, and where is it probably going?

## How it fits together

    public data files --> refresh.py --> data/raw/*.csv --> analysis.py --> index.html
                          (download,     (small local      (score,         (one file, opens
                           keep only      extracts, in      forecast,       anywhere)
                           local rows)    git)              backtest)

- **Refresh** is one command, `python3 refresh.py`, with no packages to install.
  A GitHub Action runs the same command weekly, or on demand from a button.
- A failed or stale download never destroys good data: the last good extract is
  kept, and the page shows how old each source is.
- Files are downloaded from publishers' research pages. Listing sites are not
  scraped: that breaks often and is against their terms.

## Sources

| Source | Gives | Level | Updated |
|---|---|---|---|
| Realtor.com research | asking price, $/sq ft, stock, new listings, days on market, price cuts, pending, demand | ZIP, county, metro, US, from Jul 2016 | monthly |
| Zillow Research | home value index (all homes, one- and two-bedroom), rent index, Zillow's own forecast | ZIP, neighborhood, city, county, metro | monthly |
| Freddie Mac via FRED | 30-year mortgage rate | US | weekly |

Redfin has closed-sale data, but its public files currently refuse anonymous
downloads, so **the page has no closed-sale prices or counts**.

## Market score, 0 (buyer's) to 100 (seller's)

Four signals, equally weighted. Each is adjusted for time of year, averaged over
three months, then ranked against every month in every local ZIP since 2016.

| Signal | Points to sellers when |
|---|---|
| Days on market | low |
| Share of listings with a price cut | low |
| Stock: active listings per new listing a month | low |
| Realtor.com demand score (views per listing vs US) | high |

So 50 means "typical for this area over ten years", not a national benchmark.
Under 35 buyer's, 35-45 leans buyer, 45-55 balanced, 55-65 leans seller, over 65 seller's.

Pending sales are shown but not scored: the published counts before 2024 are
visibly incomplete, and scoring them would create a false jump.

## Forecast

12 months ahead with an 80% range. Several simple methods (no change, recent trend
fading out, long-run drift, a blend) are each replayed at every past month and
compared with what then happened. The most accurate across all areas is used, and
the range is the size of that area's own past misses. Zillow's forecast is shown
beside it when available. It cannot foresee shocks such as a rate move.

Lean cautious on it: the history includes the 2020-22 boom, and Zillow revises old
values, so replayed misses look smaller than live ones would have been. If a
Zillow series stops and restarts at a new level (Newport did in 2026), the older
part is drawn with a visible gap but never compared or forecast from. Such an area
uses Zillow's two-bedroom series as its main price instead.

## Page

1. Headline verdict, clickable map coloured by score, key figures.
2. One control row: areas to compare (up to four) and time range.
3. Price and forecast; monthly price change; stock; new listings; days on market;
   price cuts; pending; score over time.
4. Written analysis for the chosen area, generated from its numbers.
5. Sortable table of every area. Method, sources and data dates.

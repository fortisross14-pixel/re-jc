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

## Files

| File | Job |
|---|---|
| `areas.py` | Which places are covered |
| `refresh.py` | Download and build |
| `analysis.py` | Market score, forecast, written notes |
| `page/template.html` | The page; edit this, not `index.html` |
| `DESIGN.md` | How it works and why |

Tests: `python3 -m unittest discover tests`

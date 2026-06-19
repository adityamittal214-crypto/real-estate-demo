# rental-tracker

**🌐 Live demo:** https://adityamittal214-crypto.github.io/real-estate-demo/
(a read-only static snapshot of the dashboard — Raipur figures are illustrative
demo data, San Francisco figures are real Craigslist listings)

A terminal tool for tracking rental markets over time. It scrapes Craigslist
apartment/housing listings for the cities or zip codes you care about, stores
them in a local SQLite database, deduplicates across runs, and gives you rent
statistics and week-over-week trends.

```
tracker add "San Francisco"
tracker scrape
tracker stats "San Francisco"
tracker trend "San Francisco"
tracker listings "San Francisco" --beds 2 --max-price 4000
```

## Install

Requires Python 3.9+.

```bash
cd rental-tracker
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

This installs the `tracker` command. All data is stored in `~/.rental-tracker/`
(`rental.db`).

## Commands

| Command | What it does |
| --- | --- |
| `tracker add <city or zip>` | Start tracking a market. Common cities map to their Craigslist region automatically; otherwise pass `--site <subdomain>` (e.g. `--site sfbay`). |
| `tracker scrape [market]` | Scrape fresh listings for all tracked markets, or just one. |
| `tracker stats <market>` | Median / avg rent and $/sqft, broken down by studio / 1BR / 2BR / 3BR+. |
| `tracker trend <market>` | Median rent week over week, with an ASCII chart. `--beds N` to focus one size. |
| `tracker listings <market>` | Recent listings as a table. Filters: `--beds`, `--max-price`, `--min-sqft`, `--limit`. |
| `tracker export <market>` | Export all stored listings to CSV (`-o path.csv`). |
| `tracker markets` | List tracked markets and their stored listing counts. |
| `tracker remove <market>` | Stop tracking and delete a market's listings. |

### Examples

```bash
# Track by zip code within a 10-mile radius
tracker add 94110 --site sfbay --distance 10

# Track with a keyword filter
tracker add "Oakland" --query "in-law"

# Scrape but skip detail pages (faster; no beds/baths/sqft)
tracker scrape --no-details

# Only enrich the first 30 new listings per market with detail pages
tracker scrape --limit 30
```

## How scraping works

- The search results page gives title, price, neighborhood, and URL for every
  listing (hundreds per run).
- To get **bedrooms / bathrooms / sqft**, the tool then fetches each *new*
  listing's detail page. Already-seen listings are skipped, so repeat runs are
  cheap and polite.
- Requests use a descriptive User-Agent and random delays
  (`~1.5–4s`) between detail-page fetches.

Because detail fetching is the slow part, use `--limit` during testing and let
it run unbounded for real collection. `--no-details` skips detail pages
entirely if you only need prices.

## Collecting data over time

The `trend` command needs multiple weeks of history, which means scraping
periodically. The simplest approach is cron:

```cron
# Scrape every day at 7am
0 7 * * * /path/to/rental-tracker/.venv/bin/tracker scrape >> ~/.rental-tracker/scrape.log 2>&1
```

Listings are deduplicated by Craigslist posting id per market, so running often
is safe — each listing is counted once, on the day it was first seen.

## Caveats

- **Craigslist markup changes.** The parser handles the current static-results
  format and an older fallback, but Craigslist can change its HTML at any time.
  If a scrape returns 0 results, the selectors in `scraper.py` likely need
  updating.
- **Not every listing reports sqft or beds.** Those fields are blank when the
  poster didn't include them; stats are computed only over listings that do.
- **Be a good citizen.** Keep the delays in place and don't scrape more often
  than you need. This tool is for personal market research.

## Project layout

```
rental_tracker/
  config.py     paths, polite-scraping settings, city -> CL site mapping
  db.py         SQLite schema + market/listing queries (dedup via INSERT OR IGNORE)
  scraper.py    requests + BeautifulSoup; search-page + detail-page parsing
  analysis.py   bedroom-bucket stats, weekly trend, ASCII chart
  cli.py        click commands with rich tables
tests/
  test_parsing.py   offline parser + analysis tests
```

## Tests

```bash
.venv/bin/python -m unittest discover -s tests
```

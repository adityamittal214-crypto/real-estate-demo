"""A small Flask dashboard for browsing tracked rental markets in the browser.

Reads the same ~/.rental-tracker/rental.db that the CLI writes, so any data
collected via `tracker scrape` shows up here immediately.

Run with:  python -m rental_tracker.web   (honours PORT, default 8765)
"""
from __future__ import annotations

import html
import os
from typing import Optional

from flask import Flask, request

from . import analysis, db

app = Flask(__name__)


# --- small rendering helpers ----------------------------------------------

def _money(v: Optional[float], cur: str = "$") -> str:
    return f"{cur}{v:,.0f}" if v is not None else "—"


def _esc(s) -> str:
    return html.escape(str(s)) if s is not None else "—"


def trend_svg(points: list[dict], cur: str = "$", width: int = 720, height: int = 220) -> str:
    """Server-rendered SVG line chart of weekly median rent (no JS/CDN)."""
    if not points:
        return '<p class="empty">Not enough history yet — scrape across multiple weeks to build a trend.</p>'
    pad = 40
    values = [p["median"] for p in points]
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1
    n = len(points)
    inner_w = width - 2 * pad
    inner_h = height - 2 * pad

    def x(i: int) -> float:
        return pad + (inner_w * (i / (n - 1))) if n > 1 else width / 2

    def y(v: float) -> float:
        return pad + inner_h * (1 - (v - lo) / span)

    pts = [(x(i), y(v)) for i, v in enumerate(values)]
    poly = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)

    dots = "".join(
        f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4" fill="#4f9dff">'
        f'<title>{p["week"].strftime("%Y-%m-%d")}: {_money(p["median"], cur)}</title></circle>'
        for (px, py), p in zip(pts, points)
    )
    labels = "".join(
        f'<text x="{px:.1f}" y="{height - 12}" class="axis" text-anchor="middle">'
        f'{p["week"].strftime("%m/%d")}</text>'
        for (px, _), p in zip(pts, points)
    )
    line = (
        f'<polyline fill="none" stroke="#4f9dff" stroke-width="2" points="{poly}"/>'
        if n > 1 else ""
    )
    return f"""
    <svg viewBox="0 0 {width} {height}" class="chart">
      <text x="{pad}" y="{pad - 14}" class="axis">{_money(hi, cur)}</text>
      <text x="{pad}" y="{height - pad + 4}" class="axis">{_money(lo, cur)}</text>
      <line x1="{pad}" y1="{pad}" x2="{pad}" y2="{height - pad}" class="grid"/>
      <line x1="{pad}" y1="{height - pad}" x2="{width - pad}" y2="{height - pad}" class="grid"/>
      {line}{dots}{labels}
    </svg>
    """


PAGE = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Rental Tracker</title>
<style>
  :root {{ color-scheme: dark; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font: 15px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
         background: #0e1116; color: #e6edf3; }}
  header {{ padding: 20px 28px; border-bottom: 1px solid #222a35; display: flex;
           align-items: center; gap: 20px; flex-wrap: wrap; }}
  h1 {{ font-size: 18px; margin: 0; }}
  h1 span {{ color: #4f9dff; }}
  main {{ padding: 24px 28px; max-width: 1100px; margin: 0 auto; }}
  section {{ margin-bottom: 32px; }}
  h2 {{ font-size: 14px; text-transform: uppercase; letter-spacing: .06em;
        color: #8b97a7; margin: 0 0 12px; }}
  select, input {{ background: #161b22; color: #e6edf3; border: 1px solid #2a323d;
                   border-radius: 7px; padding: 7px 10px; font-size: 14px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
  th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid #1b222c; }}
  th {{ color: #8b97a7; font-weight: 600; }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  tr.total td {{ font-weight: 700; border-top: 2px solid #2a323d; }}
  .cards {{ display: flex; gap: 14px; flex-wrap: wrap; }}
  .card {{ background: #161b22; border: 1px solid #222a35; border-radius: 10px;
           padding: 14px 18px; min-width: 130px; }}
  .card .k {{ color: #8b97a7; font-size: 12px; text-transform: uppercase; }}
  .card .v {{ font-size: 22px; font-weight: 700; margin-top: 4px; }}
  .chart {{ width: 100%; height: auto; background: #11161d; border-radius: 10px;
            border: 1px solid #222a35; }}
  .axis {{ fill: #8b97a7; font-size: 11px; }}
  .grid {{ stroke: #2a323d; stroke-width: 1; }}
  .empty {{ color: #8b97a7; }}
  .filters {{ display: flex; gap: 10px; flex-wrap: wrap; align-items: end; margin-bottom: 14px; }}
  .filters label {{ display: flex; flex-direction: column; font-size: 12px; color: #8b97a7; gap: 4px; }}
  a {{ color: #4f9dff; text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  button {{ background: #4f9dff; color: #07101f; border: 0; border-radius: 7px;
            padding: 8px 14px; font-weight: 600; cursor: pointer; }}
</style></head>
<body>
<header>
  <h1>🏠 Rental <span>Tracker</span></h1>
  <form method="get" style="display:flex; gap:10px; align-items:center;">
    <select name="market" onchange="this.form.submit()">{market_options}</select>
    <noscript><button type="submit">Go</button></noscript>
  </form>
</header>
<main>{body}</main>
</body></html>"""


def _market_options(selected: Optional[str]) -> str:
    opts = []
    for m in db.list_markets():
        sel = " selected" if m["name"] == selected else ""
        opts.append(f'<option value="{_esc(m["name"])}"{sel}>{_esc(m["name"])}</option>')
    return "".join(opts) or '<option>(no markets — run `tracker add`)</option>'


@app.route("/")
def index():
    db.init_db()
    markets = db.list_markets()
    selected = request.args.get("market") or (markets[0]["name"] if markets else None)

    if not selected:
        body = ('<section><h2>No markets tracked</h2><p class="empty">'
                'Add one from the terminal: <code>tracker add "San Francisco"</code>, '
                'then <code>tracker scrape</code>.</p></section>')
        return PAGE.format(market_options=_market_options(None), body=body)

    market = db.get_market(selected)
    if not market:
        body = f'<section><p class="empty">Unknown market: {_esc(selected)}</p></section>'
        return PAGE.format(market_options=_market_options(None), body=body)

    # Filters for the listings table.
    beds = request.args.get("beds", type=int)
    max_price = request.args.get("max_price", type=int)
    min_sqft = request.args.get("min_sqft", type=int)

    cur = market["currency"] or "$"
    all_rows = db.get_listings(market["id"])
    stats = analysis.bucket_stats(all_rows)
    summary = next(s for s in stats if s["label"] == "All")
    points = analysis.weekly_trend(all_rows)
    filtered = db.get_listings(
        market["id"], beds=beds, max_price=max_price, min_sqft=min_sqft, limit=100
    )

    body = "".join([
        _summary_cards(summary, cur),
        _stats_section(stats, cur),
        _trend_section(points, cur),
        _listings_section(filtered, beds, max_price, min_sqft, selected, cur),
    ])
    return PAGE.format(market_options=_market_options(selected), body=body)


def _summary_cards(s: dict, cur: str) -> str:
    cards = [
        ("Listings", str(s["count"])),
        ("Median rent", _money(s["median"], cur)),
        ("Avg rent", _money(s["mean"], cur)),
        (f"{cur}/sqft", f"{cur}{s['price_per_sqft']:.2f}" if s["price_per_sqft"] else "—"),
        ("Range", f"{_money(s['min'], cur)} – {_money(s['max'], cur)}"),
    ]
    inner = "".join(
        f'<div class="card"><div class="k">{k}</div><div class="v">{v}</div></div>'
        for k, v in cards
    )
    return f'<section><div class="cards">{inner}</div></section>'


def _stats_section(stats: list[dict], cur: str) -> str:
    rows = ""
    for s in stats:
        cls = ' class="total"' if s["label"] == "All" else ""
        ppsf = f"{cur}{s['price_per_sqft']:.2f}" if s["price_per_sqft"] else "—"
        rows += (
            f'<tr{cls}><td>{s["label"]}</td><td class="num">{s["count"]}</td>'
            f'<td class="num">{_money(s["median"], cur)}</td>'
            f'<td class="num">{_money(s["mean"], cur)}</td>'
            f'<td class="num">{_money(s["min"], cur)}</td>'
            f'<td class="num">{_money(s["max"], cur)}</td>'
            f'<td class="num">{ppsf}</td></tr>'
        )
    return f"""<section><h2>Rent by bedroom count</h2>
      <table><thead><tr><th>Type</th><th class="num">Count</th>
      <th class="num">Median</th><th class="num">Avg</th><th class="num">Min</th>
      <th class="num">Max</th><th class="num">{cur}/sqft</th></tr></thead>
      <tbody>{rows}</tbody></table></section>"""


def _trend_section(points: list[dict], cur: str) -> str:
    return f'<section><h2>Median rent over time</h2>{trend_svg(points, cur)}</section>'


def _listings_section(rows, beds, max_price, min_sqft, market: str, cur: str) -> str:
    def val(v):
        return "" if v is None else v
    filters = f"""<form method="get" class="filters">
      <input type="hidden" name="market" value="{_esc(market)}">
      <label>Beds<input type="number" name="beds" value="{val(beds)}" min="0" placeholder="any"></label>
      <label>Max price<input type="number" name="max_price" value="{val(max_price)}" placeholder="any"></label>
      <label>Min sqft<input type="number" name="min_sqft" value="{val(min_sqft)}" placeholder="any"></label>
      <button type="submit">Filter</button>
    </form>"""

    if not rows:
        return f'<section><h2>Listings</h2>{filters}<p class="empty">No matching listings.</p></section>'

    trs = ""
    for r in rows:
        beds_str = "studio" if r["bedrooms"] == 0 else (r["bedrooms"] if r["bedrooms"] is not None else "—")
        title = _esc(r["title"])
        if r["url"]:
            title = f'<a href="{_esc(r["url"])}" target="_blank" rel="noopener">{title}</a>'
        trs += (
            f'<tr><td>{_esc(r["date_scraped"])}</td>'
            f'<td class="num">{_money(r["price"], cur)}</td>'
            f'<td class="num">{beds_str}</td>'
            f'<td class="num">{(r["bathrooms"] or "—")}</td>'
            f'<td class="num">{(r["sqft"] or "—")}</td>'
            f'<td>{_esc(r["neighborhood"])}</td><td>{title}</td></tr>'
        )
    return f"""<section><h2>Listings ({len(rows)})</h2>{filters}
      <table><thead><tr><th>Date</th><th class="num">Price</th><th class="num">Beds</th>
      <th class="num">Bath</th><th class="num">Sqft</th><th>Neighborhood</th><th>Title</th></tr></thead>
      <tbody>{trs}</tbody></table></section>"""


def main() -> None:
    port = int(os.environ.get("PORT", "8765"))
    db.init_db()
    app.run(host="127.0.0.1", port=port, debug=False)


if __name__ == "__main__":
    main()

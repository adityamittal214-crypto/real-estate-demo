"""Render the dashboard to a self-contained static site (for GitHub Pages).

Because the dashboard is read-only, every market can be pre-rendered to a plain
HTML file with no backend. Market switching is a normal link/dropdown, and the
listings filters run client-side in JavaScript — so the result is hostable on
any static host (GitHub Pages, Netlify, S3, …).

Run:  .venv/bin/python -m rental_tracker.static_export [output_dir]
      (defaults to ./site)
"""
from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path

from . import analysis, db
from .web import (
    PAGE, _esc, _money, _stats_section, _summary_cards, _trend_section,
)


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "market"


def _market_dropdown(current: str, markets) -> str:
    """A dropdown that navigates between the static per-market pages."""
    opts = []
    for m in markets:
        sel = " selected" if m["name"] == current else ""
        opts.append(f'<option value="{slug(m["name"])}.html"{sel}>{_esc(m["name"])}</option>')
    return (
        '<select onchange="if(this.value)location.href=this.value;">'
        + "".join(opts)
        + "</select>"
    )


def _listings_static(rows, cur: str) -> str:
    """Listings table with client-side JS filters (no server round-trip)."""
    controls = """
    <div class="filters">
      <label>Beds<input type="number" id="f-beds" min="0" placeholder="any"></label>
      <label>Max price<input type="number" id="f-price" placeholder="any"></label>
      <label>Min sqft<input type="number" id="f-sqft" placeholder="any"></label>
      <button type="button" onclick="clearFilters()">Reset</button>
      <span id="f-count" class="empty"></span>
    </div>"""

    trs = ""
    for r in rows:
        beds = r["bedrooms"] if r["bedrooms"] is not None else ""
        beds_str = "studio" if r["bedrooms"] == 0 else (r["bedrooms"] if r["bedrooms"] is not None else "—")
        title = _esc(r["title"])
        if r["url"]:
            title = f'<a href="{_esc(r["url"])}" target="_blank" rel="noopener">{title}</a>'
        trs += (
            f'<tr data-beds="{beds}" data-price="{r["price"] or ""}" data-sqft="{r["sqft"] or ""}">'
            f'<td>{_esc(r["date_scraped"])}</td>'
            f'<td class="num">{_money(r["price"], cur)}</td>'
            f'<td class="num">{beds_str}</td>'
            f'<td class="num">{(r["bathrooms"] or "—")}</td>'
            f'<td class="num">{(r["sqft"] or "—")}</td>'
            f'<td>{_esc(r["neighborhood"])}</td><td>{title}</td></tr>'
        )

    script = """
    <script>
    function applyFilters(){
      var b=document.getElementById('f-beds').value;
      var p=document.getElementById('f-price').value;
      var s=document.getElementById('f-sqft').value;
      var shown=0, rows=document.querySelectorAll('#listings-body tr');
      rows.forEach(function(tr){
        var ok=true;
        if(b!==''&&tr.dataset.beds!==b) ok=false;
        if(p!==''&&(tr.dataset.price===''||+tr.dataset.price>+p)) ok=false;
        if(s!==''&&(tr.dataset.sqft===''||+tr.dataset.sqft<+s)) ok=false;
        tr.style.display=ok?'':'none'; if(ok)shown++;
      });
      document.getElementById('f-count').textContent=shown+' of '+rows.length+' shown';
    }
    function clearFilters(){['f-beds','f-price','f-sqft'].forEach(function(i){document.getElementById(i).value='';});applyFilters();}
    ['f-beds','f-price','f-sqft'].forEach(function(i){document.getElementById(i).addEventListener('input',applyFilters);});
    applyFilters();
    </script>"""

    return f"""<section><h2>Listings ({len(rows)})</h2>{controls}
      <table><thead><tr><th>Date</th><th class="num">Price</th><th class="num">Beds</th>
      <th class="num">Bath</th><th class="num">Sqft</th><th>Neighborhood</th><th>Title</th></tr></thead>
      <tbody id="listings-body">{trs}</tbody></table></section>{script}"""


def render_market(market, markets) -> str:
    cur = market["currency"] or "$"
    rows = db.get_listings(market["id"])
    stats = analysis.bucket_stats(rows)
    summary = next(s for s in stats if s["label"] == "All")
    points = analysis.weekly_trend(rows)
    note = (
        '<p class="empty" style="margin:-8px 0 20px">Snapshot generated '
        f'{date.today().isoformat()} · {len(rows)} listings · read-only view.</p>'
    )
    body = note + "".join([
        _summary_cards(summary, cur),
        _stats_section(stats, cur),
        _trend_section(points, cur),
        _listings_static(rows, cur),
    ])
    return PAGE.format(market_options=_market_dropdown(market["name"], markets), body=body)


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("site")
    out.mkdir(parents=True, exist_ok=True)
    db.init_db()
    markets = db.list_markets()
    if not markets:
        print("No markets to export. Add and scrape one first.")
        return

    for m in markets:
        (out / f"{slug(m['name'])}.html").write_text(render_market(m, markets), encoding="utf-8")

    # index.html redirects to the first market's page.
    first = slug(markets[0]["name"])
    (out / "index.html").write_text(
        f'<!doctype html><meta charset="utf-8">'
        f'<meta http-equiv="refresh" content="0; url={first}.html">'
        f'<a href="{first}.html">View rental tracker</a>',
        encoding="utf-8",
    )
    # Tell GitHub Pages not to run Jekyll on these files.
    (out / ".nojekyll").write_text("", encoding="utf-8")

    names = ", ".join(m["name"] for m in markets)
    print(f"Exported {len(markets)} market page(s) to {out}/ : {names}")


if __name__ == "__main__":
    main()

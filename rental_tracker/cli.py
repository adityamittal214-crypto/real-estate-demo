"""Click-based command line interface for the rental tracker."""
from __future__ import annotations

import csv
import sqlite3
import sys
from pathlib import Path
from typing import Optional

import click
from rich.console import Console
from rich.table import Table

from . import analysis, config, db
from .scraper import Scraper

console = Console()


def _fmt_money(v: Optional[float], cur: str = "$") -> str:
    return f"{cur}{v:,.0f}" if v is not None else "—"


def _require_market(name: str) -> sqlite3.Row:
    market = db.get_market(name)
    if not market:
        console.print(
            f"[red]No tracked market matches '{name}'.[/red] "
            "Add it first with [bold]tracker add[/bold], or run "
            "[bold]tracker markets[/bold] to list tracked markets."
        )
        sys.exit(1)
    return market


@click.group()
@click.version_option(package_name="rental-tracker", prog_name="tracker")
def cli() -> None:
    """Track and analyze Craigslist rental markets over time."""
    db.init_db()


# --- add / markets / remove ------------------------------------------------

@cli.command()
@click.argument("market")
@click.option("--site", help="Craigslist subdomain (e.g. sfbay). Inferred if omitted.")
@click.option("--query", help="Optional search keywords (e.g. 'in-law').")
@click.option("--distance", type=int, default=5, show_default=True,
              help="Search radius in miles (only used for zip codes).")
def add(market: str, site: Optional[str], query: Optional[str], distance: int) -> None:
    """Start tracking a new market (city, region, or zip code)."""
    postal = market if config.is_zip(market) else None
    resolved_site = site or config.resolve_site(market)
    if not resolved_site:
        console.print(
            f"[red]Could not infer a Craigslist site for '{market}'.[/red]\n"
            "Pass one explicitly, e.g. [bold]--site sfbay[/bold]."
        )
        sys.exit(1)

    if db.get_market(market):
        console.print(f"[yellow]'{market}' is already tracked.[/yellow]")
        return

    try:
        db.add_market(
            name=market,
            site=resolved_site,
            query=query,
            postal=postal,
            search_distance=distance if postal else None,
        )
    except sqlite3.IntegrityError:
        console.print(f"[yellow]'{market}' is already tracked.[/yellow]")
        return

    detail = f"site=[cyan]{resolved_site}[/cyan]"
    if postal:
        detail += f", zip={postal} within {distance}mi"
    if query:
        detail += f", query='{query}'"
    console.print(f"[green]✓ Now tracking[/green] '{market}' ({detail}).")
    console.print("Run [bold]tracker scrape[/bold] to collect listings.")


@cli.command()
def markets() -> None:
    """List all tracked markets."""
    rows = db.list_markets()
    if not rows:
        console.print("No markets tracked yet. Add one with [bold]tracker add[/bold].")
        return
    table = Table(title="Tracked markets")
    table.add_column("Market", style="bold")
    table.add_column("Site", style="cyan")
    table.add_column("Zip")
    table.add_column("Query")
    table.add_column("Listings", justify="right")
    for m in rows:
        count = len(db.get_listings(m["id"]))
        table.add_row(
            m["name"], m["site"], m["postal"] or "—",
            m["query"] or "—", str(count),
        )
    console.print(table)


@cli.command()
@click.argument("market")
@click.confirmation_option(prompt="Delete this market and all its listings?")
def remove(market: str) -> None:
    """Stop tracking a market and delete its stored listings."""
    if db.remove_market(market):
        console.print(f"[green]✓ Removed[/green] '{market}'.")
    else:
        console.print(f"[yellow]No market named '{market}'.[/yellow]")


# --- scrape ----------------------------------------------------------------

@cli.command()
@click.argument("market", required=False)
@click.option("--no-details", is_flag=True,
              help="Skip per-listing detail pages (faster, no beds/baths/sqft).")
@click.option("--limit", type=int, default=None,
              help="Max listings to enrich with detail pages per market.")
def scrape(market: Optional[str], no_details: bool, limit: Optional[int]) -> None:
    """Scrape fresh listings for all tracked markets (or just MARKET)."""
    targets = [_require_market(market)] if market else db.list_markets()
    if not targets:
        console.print("No markets to scrape. Add one with [bold]tracker add[/bold].")
        return

    scraper = Scraper()
    grand_total = 0
    for m in targets:
        console.print(f"\n[bold]Scraping {m['name']}[/bold] ([cyan]{m['site']}[/cyan])…")
        found = scraper.fetch_search(
            site=m["site"],
            query=m["query"],
            postal=m["postal"],
            search_distance=m["search_distance"],
        )
        console.print(f"  found {len(found)} result(s) on the search page")

        # Only enrich listings we haven't already stored, to be polite.
        known = db.existing_cl_ids(m["id"])
        fresh = [l for l in found if l.cl_id not in known]
        console.print(f"  {len(fresh)} new since last run")

        if not no_details and fresh:
            to_enrich = fresh[:limit] if limit else fresh
            with console.status(f"  fetching details for {len(to_enrich)}…"):
                for listing in to_enrich:
                    scraper.enrich(listing)

        inserted = db.upsert_listings(m["id"], [l.as_dict() for l in found])
        grand_total += inserted
        console.print(f"  [green]stored {inserted} new listing(s)[/green]")

    console.print(f"\n[bold green]Done. {grand_total} new listing(s) total.[/bold green]")


# --- stats -----------------------------------------------------------------

@cli.command()
@click.argument("market")
def stats(market: str) -> None:
    """Show rent statistics broken down by bedroom count."""
    m = _require_market(market)
    cur = m["currency"] or "$"
    listings = db.get_listings(m["id"])
    if not listings:
        console.print(f"No listings stored for '{market}'. Run [bold]tracker scrape[/bold].")
        return

    table = Table(title=f"Rent statistics — {m['name']} ({len(listings)} listings)")
    table.add_column("Type", style="bold")
    table.add_column("Count", justify="right")
    table.add_column("Median", justify="right", style="green")
    table.add_column("Avg", justify="right")
    table.add_column("Min", justify="right")
    table.add_column("Max", justify="right")
    table.add_column(f"{cur}/sqft", justify="right", style="cyan")

    for s in analysis.bucket_stats(listings):
        style = "bold" if s["label"] == "All" else None
        ppsf = f"{cur}{s['price_per_sqft']:.2f}" if s["price_per_sqft"] else "—"
        table.add_row(
            s["label"], str(s["count"]),
            _fmt_money(s["median"], cur), _fmt_money(s["mean"], cur),
            _fmt_money(s["min"], cur), _fmt_money(s["max"], cur), ppsf,
            style=style,
        )
    console.print(table)


# --- trend -----------------------------------------------------------------

@cli.command()
@click.argument("market")
@click.option("--beds", type=int, default=None,
              help="Limit the trend to a specific bedroom count (0 = studio).")
def trend(market: str, beds: Optional[int]) -> None:
    """Show how median rent has changed week over week."""
    m = _require_market(market)
    cur = m["currency"] or "$"
    listings = db.get_listings(m["id"])
    points = analysis.weekly_trend(listings, beds=beds)
    if not points:
        console.print(
            f"Not enough data for a trend in '{market}'. "
            "Scrape across multiple weeks to build history."
        )
        return

    suffix = f" ({beds}BR)" if beds is not None else ""
    table = Table(title=f"Weekly median rent — {m['name']}{suffix}")
    table.add_column("Week of", style="bold")
    table.add_column("Listings", justify="right")
    table.add_column("Median", justify="right", style="green")
    table.add_column("Δ vs prev", justify="right")
    for p in points:
        if p["change"] is None:
            delta = "—"
        else:
            arrow = "▲" if p["change"] > 0 else ("▼" if p["change"] < 0 else "•")
            color = "red" if p["change"] > 0 else "green"
            delta = f"[{color}]{arrow} {_fmt_money(abs(p['change']), cur)} ({p['pct']:+.1f}%)[/{color}]"
        table.add_row(
            p["week"].strftime("%Y-%m-%d"), str(p["count"]),
            _fmt_money(p["median"], cur), delta,
        )
    console.print(table)

    if len(points) >= 2:
        console.print("\n[dim]Median rent over time:[/dim]")
        console.print(analysis.ascii_chart(points))


# --- listings --------------------------------------------------------------

@cli.command()
@click.argument("market")
@click.option("--beds", type=int, default=None, help="Filter by bedroom count.")
@click.option("--max-price", type=int, default=None, help="Maximum price.")
@click.option("--min-sqft", type=int, default=None, help="Minimum square footage.")
@click.option("--limit", type=int, default=25, show_default=True, help="Rows to show.")
def listings(
    market: str, beds: Optional[int], max_price: Optional[int],
    min_sqft: Optional[int], limit: int,
) -> None:
    """Show recent listings in a table, with optional filters."""
    m = _require_market(market)
    cur = m["currency"] or "$"
    rows = db.get_listings(
        m["id"], beds=beds, max_price=max_price, min_sqft=min_sqft, limit=limit
    )
    if not rows:
        console.print(f"No matching listings for '{market}'.")
        return

    table = Table(title=f"Listings — {m['name']}")
    # The short columns are no_wrap so they never collapse on narrow terminals;
    # Title is the single flexible column that absorbs any width squeeze.
    table.add_column("Date", style="dim", no_wrap=True)
    table.add_column("Price", justify="right", style="green", no_wrap=True)
    table.add_column("Beds", justify="right", no_wrap=True)
    table.add_column("Bath", justify="right", no_wrap=True)
    table.add_column("Sqft", justify="right", no_wrap=True)
    table.add_column("Neighborhood", no_wrap=True, overflow="ellipsis")
    table.add_column("Title", overflow="ellipsis")
    for r in rows:
        beds_str = "studio" if r["bedrooms"] == 0 else (
            str(r["bedrooms"]) if r["bedrooms"] is not None else "—"
        )
        title = (r["title"] or "")[:50]
        table.add_row(
            r["date_scraped"], _fmt_money(r["price"], cur), beds_str,
            f"{r['bathrooms']:g}" if r["bathrooms"] else "—",
            str(r["sqft"]) if r["sqft"] else "—",
            (r["neighborhood"] or "—")[:22], title,
        )
    console.print(table)


# --- export ----------------------------------------------------------------

@cli.command()
@click.argument("market")
@click.option("--output", "-o", type=click.Path(), default=None,
              help="Output CSV path (defaults to <market>.csv in cwd).")
def export(market: str, output: Optional[str]) -> None:
    """Export all stored listings for a market to CSV."""
    m = _require_market(market)
    rows = db.get_listings(m["id"])
    if not rows:
        console.print(f"No listings to export for '{market}'.")
        return

    out_path = Path(output) if output else Path(f"{market.replace(' ', '_')}.csv")
    fields = [
        "cl_id", "title", "price", "bedrooms", "bathrooms",
        "sqft", "neighborhood", "url", "date_scraped",
    ]
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: r[k] for k in fields})
    console.print(f"[green]✓ Exported {len(rows)} listing(s)[/green] to {out_path}")


if __name__ == "__main__":
    cli()

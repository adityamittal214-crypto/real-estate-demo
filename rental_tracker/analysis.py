"""Aggregate statistics and trend computations over stored listings."""
from __future__ import annotations

import sqlite3
import statistics
from collections import defaultdict
from datetime import date, datetime
from typing import Optional

# Bedroom buckets used for the stats breakdown.
BUCKETS = [
    ("Studio", lambda b: b == 0),
    ("1BR", lambda b: b == 1),
    ("2BR", lambda b: b == 2),
    ("3BR+", lambda b: b is not None and b >= 3),
]


def _median(values: list[float]) -> Optional[float]:
    return statistics.median(values) if values else None


def _mean(values: list[float]) -> Optional[float]:
    return statistics.mean(values) if values else None


def bucket_stats(listings: list[sqlite3.Row]) -> list[dict]:
    """Compute median/avg rent and price-per-sqft per bedroom bucket.

    Also appends an "All" row covering every priced listing.
    """
    results = []
    for label, match in BUCKETS:
        rows = [r for r in listings if match(r["bedrooms"])]
        results.append(_summarize(label, rows))
    results.append(_summarize("All", list(listings)))
    return results


def _summarize(label: str, rows: list[sqlite3.Row]) -> dict:
    prices = [r["price"] for r in rows if r["price"]]
    ppsf = [
        r["price"] / r["sqft"]
        for r in rows
        if r["price"] and r["sqft"] and r["sqft"] > 0
    ]
    return {
        "label": label,
        "count": len(rows),
        "median": _median(prices),
        "mean": _mean(prices),
        "min": min(prices) if prices else None,
        "max": max(prices) if prices else None,
        "price_per_sqft": _mean(ppsf),
    }


def _week_start(iso_date: str) -> date:
    """Return the Monday of the week containing the given ISO date string."""
    d = datetime.fromisoformat(iso_date).date()
    return date.fromordinal(d.toordinal() - d.weekday())


def weekly_trend(
    listings: list[sqlite3.Row], beds: Optional[int] = None
) -> list[dict]:
    """Median rent grouped by ISO week (Monday), oldest first.

    If ``beds`` is given, only listings with that bedroom count are included.
    """
    by_week: dict[date, list[int]] = defaultdict(list)
    for r in listings:
        if not r["price"]:
            continue
        if beds is not None and r["bedrooms"] != beds:
            continue
        by_week[_week_start(r["date_scraped"])].append(r["price"])

    out = []
    prev_median = None
    for wk in sorted(by_week):
        prices = by_week[wk]
        med = statistics.median(prices)
        change = None if prev_median is None else med - prev_median
        pct = (
            None
            if prev_median in (None, 0)
            else (med - prev_median) / prev_median * 100
        )
        out.append(
            {
                "week": wk,
                "count": len(prices),
                "median": med,
                "change": change,
                "pct": pct,
            }
        )
        prev_median = med
    return out


def ascii_chart(points: list[dict], width: int = 40, height: int = 8) -> str:
    """Render a simple ASCII bar/line chart of weekly medians."""
    values = [p["median"] for p in points]
    if not values:
        return "(no data)"
    lo, hi = min(values), max(values)
    span = hi - lo or 1
    # Each column is as wide as its "MM/DD" label so bars sit under their date.
    col_w = 6
    lines = []
    # Build from top row down so taller bars appear higher.
    for level in range(height, 0, -1):
        threshold = lo + span * (level / height)
        row = "".join(
            ("█" if v >= threshold else " ").center(col_w) for v in values
        )
        # y-axis label at top and bottom only
        if level == height:
            label = f"{hi:>7,.0f} "
        elif level == 1:
            label = f"{lo:>7,.0f} "
        else:
            label = " " * 8
        lines.append(label + row)
    # x-axis: week start month/day, each centered in its column
    axis = " " * 8 + "".join(
        p["week"].strftime("%m/%d").center(col_w) for p in points
    )
    return "\n".join(lines) + "\n" + axis

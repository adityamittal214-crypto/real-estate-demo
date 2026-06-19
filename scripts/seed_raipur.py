"""Seed the database with realistic *demo* rental data for Raipur, Chhattisgarh.

Craigslist has no coverage in Raipur and Indian portals block simple scraping,
so this generates plausible sample listings (in ₹, with real Raipur localities)
purely to demonstrate the dashboard. It is NOT real market data.

Run:  .venv/bin/python scripts/seed_raipur.py
"""
from __future__ import annotations

import random
from datetime import date, timedelta

from rental_tracker import db

MARKET = "Raipur"

# (locality, price tier multiplier)
LOCALITIES = [
    ("Shankar Nagar", 1.30), ("Civil Lines", 1.30), ("Telibandha", 1.25),
    ("VIP Road", 1.25), ("Avanti Vihar", 1.20), ("Devendra Nagar", 1.05),
    ("New Rajendra Nagar", 1.05), ("Samta Colony", 1.00), ("Pandri", 0.95),
    ("Amlidih", 0.95), ("Byron Bazar", 0.90), ("Mowa", 0.85),
    ("Kachna", 0.85), ("Saddu", 0.80), ("Tatibandh", 0.78),
]

# bedrooms -> (base monthly rent INR, sqft range, bath choices)
PROFILE = {
    0: (6000, (320, 500), [1]),
    1: (9000, (500, 750), [1]),
    2: (15000, (800, 1200), [2]),
    3: (24000, (1300, 1900), [2, 3]),
}
BED_WEIGHTS = [(0, 0.06), (1, 0.30), (2, 0.40), (3, 0.24)]

FURNISH = ["Fully furnished", "Semi-furnished", "Unfurnished", "Newly built",
           "Spacious", "Well-ventilated", "Family-friendly"]


def _weighted_bed(rng: random.Random) -> int:
    r = rng.random()
    cum = 0.0
    for bed, w in BED_WEIGHTS:
        cum += w
        if r <= cum:
            return bed
    return 2


def generate(rng: random.Random) -> list[dict]:
    today = date.today()
    listings: list[dict] = []
    counter = 1
    # Six weekly snapshots, oldest first, with a gentle upward rent trend.
    for week_idx in range(6):
        snapshot = today - timedelta(days=(5 - week_idx) * 7)
        trend = 1 + 0.018 * week_idx  # ~1.8% rent creep per week
        for _ in range(rng.randint(7, 10)):
            beds = _weighted_bed(rng)
            base, (lo_ft, hi_ft), bath_choices = PROFILE[beds]
            locality, tier = rng.choice(LOCALITIES)
            noise = rng.uniform(0.85, 1.15)
            price = round(base * tier * trend * noise / 500) * 500
            sqft = rng.randint(lo_ft, hi_ft)
            baths = rng.choice(bath_choices)
            kind = "Studio" if beds == 0 else f"{beds} BHK"
            title = f"{rng.choice(FURNISH)} {kind} in {locality}, Raipur"
            listings.append({
                "cl_id": f"demo-rp-{counter:04d}",
                "title": title,
                "price": price,
                "bedrooms": beds,
                "bathrooms": float(baths),
                "sqft": sqft,
                "neighborhood": locality,
                "url": None,
                "date_scraped": snapshot.isoformat(),
            })
            counter += 1
    return listings


def main() -> None:
    rng = random.Random(42)  # reproducible
    db.init_db()

    # Reset any prior demo market so re-running is idempotent.
    if db.get_market(MARKET):
        db.remove_market(MARKET)
    market_id = db.add_market(
        name=MARKET, site="demo", query=None, postal=None,
        search_distance=None, currency="₹",
    )

    rows = generate(rng)
    inserted = db.upsert_listings(market_id, rows)
    print(f"Seeded '{MARKET}' with {inserted} demo listings "
          f"across 6 weekly snapshots (currency ₹).")


if __name__ == "__main__":
    main()

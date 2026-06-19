"""Configuration, paths, and the city -> Craigslist site mapping."""
from __future__ import annotations

import os
from pathlib import Path

# All persistent state lives here.
DATA_DIR = Path(os.path.expanduser("~/.rental-tracker"))
DB_PATH = DATA_DIR / "rental.db"

# Polite scraping defaults.
USER_AGENT = (
    "rental-tracker/0.1 (personal rental research; "
    "https://github.com/yourname/rental-tracker)"
)
# Random delay (seconds) inserted between HTTP requests.
MIN_DELAY = 1.5
MAX_DELAY = 4.0
REQUEST_TIMEOUT = 20

# A small mapping of common cities to their Craigslist subdomain ("site").
# Craigslist organizes listings by regional subdomain, e.g. sfbay.craigslist.org.
# This is intentionally not exhaustive — unknown inputs fall back to being
# treated as a raw subdomain, or the user can pass --site explicitly.
CITY_SITES = {
    "san francisco": "sfbay",
    "sf": "sfbay",
    "bay area": "sfbay",
    "oakland": "sfbay",
    "san jose": "sfbay",
    "south bay": "sfbay",
    "new york": "newyork",
    "nyc": "newyork",
    "brooklyn": "newyork",
    "los angeles": "losangeles",
    "la": "losangeles",
    "san diego": "sandiego",
    "sacramento": "sacramento",
    "seattle": "seattle",
    "portland": "portland",
    "chicago": "chicago",
    "boston": "boston",
    "austin": "austin",
    "dallas": "dallas",
    "houston": "houston",
    "denver": "denver",
    "atlanta": "atlanta",
    "miami": "miami",
    "washington dc": "washingtondc",
    "dc": "washingtondc",
    "philadelphia": "philadelphia",
    "philly": "philadelphia",
    "phoenix": "phoenix",
    "las vegas": "lasvegas",
    "minneapolis": "minneapolis",
}


def ensure_data_dir() -> Path:
    """Create the data directory if it does not yet exist."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR


def resolve_site(market: str) -> str | None:
    """Resolve a user-entered city/region to a Craigslist subdomain.

    Returns the subdomain string, or None if it can't be determined (e.g. a
    bare zip code, which needs a site supplied separately).
    """
    key = market.strip().lower()
    if key in CITY_SITES:
        return CITY_SITES[key]
    # If the input looks like a single token with no spaces and isn't a zip,
    # assume the user passed a Craigslist subdomain directly (e.g. "sfbay").
    if key and " " not in key and not key.isdigit():
        return key
    return None


def is_zip(market: str) -> bool:
    """True if the market string looks like a US zip code."""
    m = market.strip()
    return m.isdigit() and len(m) == 5

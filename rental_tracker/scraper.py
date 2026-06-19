"""Craigslist apartments/housing scraper using requests + BeautifulSoup.

Craigslist serves a server-rendered "static" list of search results that does
not require JavaScript. We parse that list for the basics (title, price,
location, url) and then optionally fetch each posting's detail page to extract
bedrooms / bathrooms / sqft, which aren't present in the result list.
"""
from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urlencode

import requests
from bs4 import BeautifulSoup

from . import config


@dataclass
class Listing:
    cl_id: str
    title: Optional[str] = None
    price: Optional[int] = None
    bedrooms: Optional[int] = None
    bathrooms: Optional[float] = None
    sqft: Optional[int] = None
    neighborhood: Optional[str] = None
    url: Optional[str] = None

    def as_dict(self) -> dict:
        return self.__dict__


class Scraper:
    def __init__(self, session: Optional[requests.Session] = None, polite: bool = True):
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": config.USER_AGENT})
        self.polite = polite

    def _sleep(self) -> None:
        if self.polite:
            time.sleep(random.uniform(config.MIN_DELAY, config.MAX_DELAY))

    def _get(self, url: str, params: Optional[dict] = None) -> Optional[str]:
        try:
            resp = self.session.get(
                url, params=params, timeout=config.REQUEST_TIMEOUT
            )
            resp.raise_for_status()
            return resp.text
        except requests.RequestException as exc:
            print(f"  ! request failed for {url}: {exc}")
            return None

    # --- search results ----------------------------------------------------

    def search_url(self, site: str) -> str:
        return f"https://{site}.craigslist.org/search/apa"

    def fetch_search(
        self,
        site: str,
        query: Optional[str] = None,
        postal: Optional[str] = None,
        search_distance: Optional[int] = None,
    ) -> list[Listing]:
        """Fetch and parse the first page of apartment search results."""
        params: dict = {}
        if query:
            params["query"] = query
        if postal:
            params["postal"] = postal
            params["search_distance"] = search_distance or 5
        html = self._get(self.search_url(site), params=params or None)
        if not html:
            return []
        return self.parse_search(html, site)

    @staticmethod
    def parse_search(html: str, site: str) -> list[Listing]:
        """Parse Craigslist search HTML into Listing stubs.

        Handles both the current static-result markup and the older
        result-row markup so the parser degrades gracefully.
        """
        soup = BeautifulSoup(html, "lxml")
        listings: list[Listing] = []

        # Current format: <li class="cl-static-search-result">
        for li in soup.select("li.cl-static-search-result"):
            a = li.find("a", href=True)
            url = a["href"] if a else None
            cl_id = _id_from_url(url) if url else None
            if not cl_id:
                continue
            title_el = li.select_one(".title")
            price_el = li.select_one(".price")
            loc_el = li.select_one(".location")
            listings.append(
                Listing(
                    cl_id=cl_id,
                    title=(title_el.get_text(strip=True) if title_el else li.get("title")),
                    price=_parse_price(price_el.get_text() if price_el else None),
                    neighborhood=(loc_el.get_text(strip=True) if loc_el else None),
                    url=url,
                )
            )

        if listings:
            return listings

        # Older format fallback: <li class="result-row"> / <div class="result-row">
        for row in soup.select("li.result-row, .cl-search-result, .result-row"):
            a = row.find("a", href=True)
            url = a["href"] if a else None
            cl_id = row.get("data-pid") or (_id_from_url(url) if url else None)
            if not cl_id:
                continue
            title_el = row.select_one(".result-title, .titlestring, .title")
            price_el = row.select_one(".result-price, .price")
            hood_el = row.select_one(".result-hood, .location")
            listings.append(
                Listing(
                    cl_id=cl_id,
                    title=title_el.get_text(strip=True) if title_el else None,
                    price=_parse_price(price_el.get_text() if price_el else None),
                    neighborhood=(
                        hood_el.get_text(strip=True).strip("()") if hood_el else None
                    ),
                    url=url if url and url.startswith("http") else None,
                )
            )
        return listings

    # --- detail pages ------------------------------------------------------

    def enrich(self, listing: Listing) -> Listing:
        """Fetch a posting's detail page to fill in beds/baths/sqft."""
        if not listing.url:
            return listing
        self._sleep()
        html = self._get(listing.url)
        if not html:
            return listing
        self.parse_detail(html, listing)
        return listing

    @staticmethod
    def parse_detail(html: str, listing: Listing) -> Listing:
        """Extract beds/baths/sqft and refine price from a posting page."""
        soup = BeautifulSoup(html, "lxml")

        # The attribute bubbles hold "2BR / 1Ba" and "850ft2".
        text_blobs = []
        for span in soup.select(
            ".shared-line-bubble, .attrgroup span, .housing"
        ):
            text_blobs.append(span.get_text(" ", strip=True))
        blob = " ".join(text_blobs)

        beds = re.search(r"(\d+)\s*br", blob, re.I)
        if beds:
            listing.bedrooms = int(beds.group(1))
        elif re.search(r"studio", blob, re.I):
            listing.bedrooms = 0

        baths = re.search(r"(\d+(?:\.\d+)?)\s*ba", blob, re.I)
        if baths:
            listing.bathrooms = float(baths.group(1))

        # Craigslist renders square footage as "920ft²"; get_text() turns the
        # superscript into "920ft 2", so match "ft" optionally followed by a 2.
        sqft = re.search(r"(\d{3,5})\s*ft\s*2?\b", blob, re.I)
        if sqft:
            listing.sqft = int(sqft.group(1))

        if listing.price is None:
            price_el = soup.select_one(".price")
            if price_el:
                listing.price = _parse_price(price_el.get_text())

        if not listing.title:
            t = soup.select_one("#titletextonly")
            if t:
                listing.title = t.get_text(strip=True)

        return listing


# --- helpers ---------------------------------------------------------------

def _parse_price(text: Optional[str]) -> Optional[int]:
    if not text:
        return None
    m = re.search(r"\$\s*([\d,]+)", text)
    if not m:
        return None
    try:
        return int(m.group(1).replace(",", ""))
    except ValueError:
        return None


def _id_from_url(url: Optional[str]) -> Optional[str]:
    """Extract the numeric posting id from a Craigslist URL."""
    if not url:
        return None
    m = re.search(r"/(\d+)\.html", url)
    return m.group(1) if m else None

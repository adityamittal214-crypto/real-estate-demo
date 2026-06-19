"""Offline unit tests for parsing and analysis (no network required).

Run with:  .venv/bin/python -m pytest   (or plain python -m unittest)
"""
import unittest

from rental_tracker import analysis
from rental_tracker.scraper import Scraper, Listing, _parse_price, _id_from_url

SEARCH_HTML = """
<html><body>
<ul>
  <li class="cl-static-search-result" title="Nice 2BR">
    <a href="https://sfbay.craigslist.org/sfc/apa/d/foo/7942055835.html">
      <div class="title">Nice 2BR near park</div>
      <div class="details">
        <div class="price">$3,495</div>
        <div class="location">soma</div>
      </div>
    </a>
  </li>
  <li class="cl-static-search-result" title="Studio">
    <a href="https://sfbay.craigslist.org/eby/apa/d/bar/7942055836.html">
      <div class="title">Cozy studio</div>
      <div class="details">
        <div class="price">$1,800</div>
        <div class="location">oakland</div>
      </div>
    </a>
  </li>
</ul>
</body></html>
"""

DETAIL_HTML = """
<html><body>
<span class="shared-line-bubble">2BR / 1Ba</span>
<span class="shared-line-bubble">920ft<sup>2</sup></span>
<span class="price">$3,495</span>
</body></html>
"""


class ParsingTests(unittest.TestCase):
    def test_parse_search(self):
        rows = Scraper.parse_search(SEARCH_HTML, "sfbay")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].cl_id, "7942055835")
        self.assertEqual(rows[0].price, 3495)
        self.assertEqual(rows[0].neighborhood, "soma")
        self.assertEqual(rows[1].price, 1800)

    def test_parse_detail(self):
        listing = Listing(cl_id="123")
        Scraper.parse_detail(DETAIL_HTML, listing)
        self.assertEqual(listing.bedrooms, 2)
        self.assertEqual(listing.bathrooms, 1.0)
        self.assertEqual(listing.sqft, 920)
        self.assertEqual(listing.price, 3495)

    def test_price_and_id_helpers(self):
        self.assertEqual(_parse_price("$2,400/mo"), 2400)
        self.assertIsNone(_parse_price("call us"))
        self.assertEqual(_id_from_url("https://x.craigslist.org/a/7942055835.html"),
                         "7942055835")


class AnalysisTests(unittest.TestCase):
    def _rows(self):
        class R(dict):
            def __getitem__(self, k):
                return dict.get(self, k)
        data = [
            ("2026-05-04", 1, 2400), ("2026-05-04", 1, 2600),
            ("2026-05-11", 1, 2500), ("2026-05-11", 1, 2700),
            ("2026-05-11", 0, 1800),
        ]
        return [R(date_scraped=d, bedrooms=b, price=p, sqft=None) for d, b, p in data]

    def test_weekly_trend(self):
        pts = analysis.weekly_trend(self._rows(), beds=1)
        self.assertEqual(len(pts), 2)
        self.assertEqual(pts[0]["median"], 2500)
        self.assertEqual(pts[1]["median"], 2600)
        self.assertEqual(pts[1]["change"], 100)

    def test_bucket_stats(self):
        stats = {s["label"]: s for s in analysis.bucket_stats(self._rows())}
        self.assertEqual(stats["Studio"]["count"], 1)
        self.assertEqual(stats["1BR"]["count"], 4)
        self.assertEqual(stats["All"]["count"], 5)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import json
import unittest

from scraper.scrapers.ats.open_positions import parse_page
from scraper.scrapers.base import ScrapeError

POSITION = {
    "title": "Senior Android Platform Engineer | AOSP & Audio HAL (M/F/NB)",
    "openPositionMeta": {
        "advertisementUrl": "https://emp.jobylon.com/jobs/393331-etteplan-android/",
        "apiId": "393331",
        "type": "hybrid",
    },
    "openPositionLocations": {
        "nodes": [
            {"name": "Poland", "parent": None},
            {"name": "Gdansk", "parent": {"node": {"name": "Poland"}}},
        ]
    },
}


def page(data: object) -> str:
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'


class OpenPositionsTest(unittest.TestCase):
    def test_positions_anywhere_in_page_data(self) -> None:
        data = {"props": {"pageProps": {"blocks": [{"items": [POSITION, POSITION]}]}}}
        jobs = parse_page(page(data), "https://example.com/careers")
        self.assertEqual(len(jobs), 1)
        job = jobs[0]
        self.assertEqual(job.url, "https://emp.jobylon.com/jobs/393331-etteplan-android/")
        self.assertEqual(job.external_id, "393331")
        self.assertEqual(job.location, "Gdansk, Poland")

    def test_country_only_location(self) -> None:
        only_country = dict(POSITION, openPositionLocations={"nodes": [{"name": "Poland"}]})
        jobs = parse_page(page({"x": [only_country]}), "https://example.com/careers")
        self.assertEqual(jobs[0].location, "Poland")

    def test_page_without_positions_fails(self) -> None:
        with self.assertRaises(ScrapeError):
            parse_page(page({"props": {}}), "https://example.com/careers")
        with self.assertRaises(ScrapeError):
            parse_page("<html></html>", "https://example.com/careers")


if __name__ == "__main__":
    unittest.main()

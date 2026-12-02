from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from typing import Any
from unittest import mock

from scraper.scrapers import http_scraper

PAGE_ONE = """
<a href="/careers/job/101">Audio Engineer</a>
<a class="jscroll-next" href="/careers/jobs?next&rowFrom=10">next</a>
"""
PAGE_TWO = '<a href="/careers/job/102">Sound Designer</a>'


class ListingSessionTest(unittest.TestCase):
    def test_every_listing_page_shares_one_session(self) -> None:
        sessions: list[Any] = []

        def fake_fetch_page(
            url: str, settings: Any, timeout: Any = None, session: Any = None
        ) -> tuple[str, str]:
            sessions.append(session)
            return (PAGE_TWO if "rowFrom" in url else PAGE_ONE), url

        settings = SimpleNamespace(
            user_agent="test", per_company_timeout=60, request_timeout=5
        )
        scraper = http_scraper.HttpScraper(settings)
        company = SimpleNamespace(
            name="Example", careers_url="https://example.org/careers/jobs"
        )
        with mock.patch.object(http_scraper, "fetch_page", fake_fetch_page), mock.patch.object(
            http_scraper, "fetch_html", return_value=""
        ):
            jobs = asyncio.run(scraper.fetch_jobs(company))

        self.assertEqual(len(sessions), 2)
        self.assertIsNotNone(sessions[0])
        self.assertIs(sessions[0], sessions[1])
        self.assertEqual(sorted(job.title for job in jobs), ["Audio Engineer", "Sound Designer"])


if __name__ == "__main__":
    unittest.main()

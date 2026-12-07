from __future__ import annotations

import asyncio
import unittest
from datetime import date
from unittest import mock

from scraper.scrapers.ats.smartrecruiters import (
    SmartRecruitersScraper,
    _extract_detail_description,
    _format_location,
    _parse_list_item,
)


def make_company(url: str):
    from scraper.models import Company

    return Company(
        id=1,
        name="Test Co",
        slug="test-co",
        category="Audio Software",
        careers_url=url,
    )


LIST_ITEM = {
    "id": 744000056999494,
    "name": "Senior Audio Engineer",
    "releasedDate": "2026-08-01T17:29:16.500Z",
    "location": {"city": "Montréal", "region": "QC", "country": "ca"},
    "typeOfEmployment": {"label": "Full-time"},
    "ref": "https://careers.smartrecruiters.com/acme/744000056999494",
}

DETAIL_PAYLOAD = {
    "jobAd": {
        "sections": {
            "jobDescription": {"text": "<p>You will work on audio DSP.</p>"},
            "companyDescription": {"text": "<p>We are an audio company.</p>"},
            "qualifications": {"text": "<ul><li>C++ experience</li></ul>"},
        }
    }
}


class TestSmartRecruitersParser(unittest.TestCase):
    def test_parse_list_item(self) -> None:
        job = _parse_list_item(LIST_ITEM)
        assert job is not None
        self.assertEqual(job.title, "Senior Audio Engineer")
        self.assertEqual(job.external_id, "744000056999494")
        self.assertEqual(job.url, "https://careers.smartrecruiters.com/acme/744000056999494")
        self.assertEqual(job.location, "Montréal, QC, Canada")
        self.assertEqual(job.job_type, "full-time")
        self.assertEqual(job.posted_date, date(2026, 8, 1))

    def test_parse_list_item_missing_title(self) -> None:
        item = {"id": 1, "ref": "https://example.com"}
        self.assertIsNone(_parse_list_item(item))

    def test_format_location(self) -> None:
        self.assertEqual(_format_location("Remote"), "Remote")
        self.assertEqual(
            _format_location({"city": "Berlin", "country": "Germany"}),
            "Berlin, Germany",
        )
        self.assertEqual(_format_location({"city": "Berlin"}), "Berlin")
        self.assertEqual(_format_location({"country": "Germany"}), "Germany")
        self.assertIsNone(_format_location(None))
        self.assertIsNone(_format_location({}))

    def test_extract_detail_description(self) -> None:
        desc = _extract_detail_description(DETAIL_PAYLOAD)
        assert desc is not None
        self.assertIn("audio DSP", desc)
        self.assertIn("audio company", desc)
        self.assertIn("C++ experience", desc)

    def test_extract_detail_description_no_job_ad(self) -> None:
        self.assertIsNone(_extract_detail_description({"jobAd": None}))
        self.assertIsNone(_extract_detail_description({}))

    def test_extract_slug(self) -> None:
        self.assertEqual(
            SmartRecruitersScraper.extract_slug("https://careers.smartrecruiters.com/DONTNOD"),
            "DONTNOD",
        )
        self.assertIsNone(
            SmartRecruitersScraper.extract_slug("https://example.com/careers")
        )

    def test_can_handle(self) -> None:
        from scraper.config import load_settings

        scraper = SmartRecruitersScraper(load_settings())
        self.assertTrue(scraper.can_handle(make_company("https://careers.smartrecruiters.com/DONTNOD")))
        self.assertFalse(scraper.can_handle(make_company("https://jobs.lever.co/acme")))
        self.assertFalse(scraper.can_handle(make_company("")))


class TestPublicJobUrl(unittest.TestCase):
    def test_uses_public_host_not_the_api_self_link(self) -> None:
        item = dict(LIST_ITEM, company={"identifier": "Ramboll3", "name": "Ramboll"})
        job = _parse_list_item(item)
        assert job is not None
        self.assertEqual(
            job.url, "https://jobs.smartrecruiters.com/Ramboll3/744000056999494"
        )

    def test_falls_back_to_the_scraped_slug_when_company_is_missing(self) -> None:
        job = _parse_list_item(dict(LIST_ITEM), "Acme")
        assert job is not None
        self.assertEqual(
            job.url, "https://jobs.smartrecruiters.com/Acme/744000056999494"
        )

    def test_jobs_host_is_recognised(self) -> None:
        scraper = SmartRecruitersScraper.__new__(SmartRecruitersScraper)
        company = make_company("https://jobs.smartrecruiters.com/Ramboll3")
        self.assertTrue(SmartRecruitersScraper.can_handle(scraper, company))
        self.assertEqual(
            SmartRecruitersScraper.extract_slug(
                "https://jobs.smartrecruiters.com/Ramboll3/744000149419669-managing"
            ),
            "Ramboll3",
        )


if __name__ == "__main__":
    unittest.main()


class TestSearchQuery(unittest.TestCase):
    def _fetch_with(self, url: str) -> list[str]:
        from scraper.config import load_settings

        scraper = SmartRecruitersScraper(load_settings())
        requested: list[str] = []

        def fake_fetch_json(target: str, settings, timeout=None):
            requested.append(target)
            return {"content": [], "totalFound": 0}

        with mock.patch(
            "scraper.scrapers.ats.smartrecruiters.fetch_json", fake_fetch_json
        ):
            asyncio.run(scraper.fetch_jobs(make_company(url)))
        return requested

    def test_a_query_string_reaches_the_postings_api(self) -> None:
        requested = self._fetch_with(
            "https://jobs.smartrecruiters.com/BoschGroup?q=audio+sound"
        )
        self.assertEqual(len(requested), 1)
        self.assertIn("q=audio%20sound", requested[0])
        self.assertIn("/companies/BoschGroup/postings", requested[0])

    def test_a_quoted_phrase_survives_url_encoding(self) -> None:
        requested = self._fetch_with(
            'https://jobs.smartrecruiters.com/BoschGroup?q="signal processing"'
        )
        self.assertIn("q=%22signal%20processing%22", requested[0])

    def test_no_query_means_no_q_parameter(self) -> None:
        requested = self._fetch_with("https://jobs.smartrecruiters.com/BoschGroup")
        self.assertNotIn("q=", requested[0])

    def test_an_unrelated_parameter_is_not_treated_as_a_search(self) -> None:
        requested = self._fetch_with(
            "https://jobs.smartrecruiters.com/Ramboll3?trid=2d92f286"
        )
        self.assertNotIn("q=", requested[0])

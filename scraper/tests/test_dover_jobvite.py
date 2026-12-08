from __future__ import annotations

import asyncio
import unittest
from datetime import date
from unittest.mock import patch

from scraper.config import load_settings
from scraper.models import Company
from scraper.scrapers.ats.dover import MAX_PAGES as DOVER_MAX_PAGES
from scraper.scrapers.ats.dover import DoverScraper, parse_jobs
from scraper.scrapers.ats.jobvite import (
    JobviteScraper,
    apply_detail_html,
    parse_listing_page,
)
from scraper.scrapers.ats_discovery import discover
from scraper.scrapers.base import RawJob
from scraper.scrapers.pipeline import ScrapePipeline


def make_company(
    url: str,
    ats_type: str = "",
    ats_slug: str = "",
    audio_scope: str = "native",
) -> Company:
    return Company(
        id=1,
        name="Test Co",
        slug="test-co",
        category="Audio Software",
        careers_url=url,
        ats_type=ats_type or None,
        ats_slug=ats_slug or None,
        audio_scope=audio_scope,
    )


DOVER_PAGE_1 = {
    "count": 4,
    "next": "https://app.dover.com/api/v1/careers-page/64b57c81-9467-4ad2-9c8c-128f553157b5/jobs?page=2",
    "previous": None,
    "results": [
        {
            "id": "fde1d738-4d34-458f-a80a-76d413ab6d81",
            "title": "Senior Audio DSP Engineer",
            "locations": [
                {
                    "location_type": "IN_OFFICE",
                    "location_option": {
                        "display_name": "Toronto, ON",
                        "city": "Toronto",
                        "state": "Ontario",
                        "country": "CA",
                    },
                    "name": "",
                    "is_primary": False,
                },
                {
                    "location_type": "IN_OFFICE",
                    "location_option": {
                        "display_name": "Mountain View, CA",
                        "city": "Mountain View",
                        "state": "California",
                        "country": "US",
                    },
                    "name": "Mountain View, CA",
                    "is_primary": True,
                },
            ],
            "workplace_type": "ONSITE",
            "is_published": True,
            "is_sample": False,
        },
        {
            "id": "sample-id-1",
            "title": "Sample Role",
            "locations": [],
            "workplace_type": "ONSITE",
            "is_published": True,
            "is_sample": True,
        },
        {
            "id": "draft-id-2",
            "title": "Unpublished Draft Role",
            "locations": [],
            "workplace_type": "ONSITE",
            "is_published": False,
            "is_sample": False,
        },
    ],
}

DOVER_PAGE_2 = {
    "count": 4,
    "next": None,
    "previous": "https://app.dover.com/api/v1/careers-page/64b57c81-9467-4ad2-9c8c-128f553157b5/jobs",
    "results": [
        {
            "id": "remote-id-3",
            "title": "Speech Synthesis Researcher",
            "locations": [
                {
                    "location_type": "REMOTE",
                    "location_option": {
                        "display_name": "United States",
                        "city": "",
                        "state": "",
                        "country": "US",
                    },
                    "name": "Remote (US)",
                    "is_primary": True,
                }
            ],
            "workplace_type": "HYBRID",
            "is_published": True,
            "is_sample": False,
        },
        {
            "id": "remote-id-4",
            "title": "Voice AI Infrastructure Engineer",
            "locations": [],
            "workplace_type": "REMOTE",
            "is_published": True,
            "is_sample": False,
        },
    ],
}

JOBVITE_LISTING_HTML = """
<html><body>
<table class="jv-job-list">
  <tbody>
    <tr>
      <td class="jv-job-list-name">
        <a href="/capcomusa/job/oxRJAfwr">Senior Sound Designer</a>
      </td>
      <td class="jv-job-list-location">San Francisco, California</td>
    </tr>
    <tr>
      <td class="jv-job-list-name">
        <a href="/capcomusa/job/oxRJAfwr">Senior Sound Designer (Duplicate)</a>
      </td>
      <td class="jv-job-list-location">San Francisco, California</td>
    </tr>
    <tr>
      <td class="jv-job-list-name">
        <a href="/capcomusa/job/oqs6Afwi">Accounts Payable Specialist</a>
      </td>
      <td class="jv-job-list-location">San Francisco, California</td>
    </tr>
    <tr>
      <td class="jv-job-list-name">
        <a href="/job/abCD1234">Audio Systems Engineer</a>
      </td>
      <td class="jv-job-list-location">Los Angeles, CA</td>
    </tr>
  </tbody>
</table>
<a href="/capcomusa/jobs">All Jobs</a>
<a href="/capcomusa/job/oxRJAfwr/apply">Apply Now</a>
</body></html>
"""

JOBVITE_DETAIL_JSONLD = """
<html><body>
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "JobPosting",
  "title": "Senior Sound Designer",
  "description": "<p>Design interactive game audio and spatial mixes.</p>",
  "datePosted": "2026-11-15",
  "employmentType": "FULL_TIME",
  "jobLocationType": "TELECOMMUTE",
  "jobLocation": {
    "@type": "Place",
    "address": {
      "@type": "PostalAddress",
      "addressLocality": "San Francisco",
      "addressRegion": "CA",
      "addressCountry": "US"
    }
  },
  "baseSalary": {
    "@type": "MonetaryAmount",
    "currency": "USD",
    "value": {
      "@type": "QuantitativeValue",
      "minValue": 120000,
      "maxValue": 155000,
      "unitText": "YEAR"
    }
  }
}
</script>
</body></html>
"""

JOBVITE_DETAIL_HTML_FALLBACK = """
<html><body>
<p class="jv-job-detail-meta">
  Audio Engineering <span class="jv-inline-separator"></span>
  Full-Time <span class="jv-inline-separator"></span>
  Burbank, California
</p>
<div class="jv-job-detail-description">
  <p>Build real-time audio plugins and DSP pipelines.</p>
</div>
</body></html>
"""


class TestDoverScraper(unittest.TestCase):
    def setUp(self) -> None:
        self.scraper = DoverScraper(load_settings())

    def test_can_handle_and_extract_slug(self) -> None:
        uuid = "64b57c81-9467-4ad2-9c8c-128f553157b5"
        cases = [
            (f"https://app.dover.com/dover/careers/{uuid}", uuid),
            (f"https://app.dover.com/apply/{uuid}", uuid),
            ("https://app.dover.com/apply/resemble-ai", "resemble-ai"),
            (f"https://jobs.dover.com/careers/{uuid}", uuid),
            ("https://jobs.dover.com/apply/acme_audio/", "acme_audio"),
        ]
        for url, expected in cases:
            self.assertEqual(DoverScraper.extract_slug(url), expected)
            self.assertTrue(self.scraper.can_handle(make_company(url)))

        self.assertIsNone(DoverScraper.extract_slug("https://example.com/careers"))
        self.assertFalse(
            self.scraper.can_handle(make_company("https://jobs.lever.co/acme"))
        )
        self.assertFalse(self.scraper.can_handle(make_company("")))
        self.assertTrue(
            self.scraper.can_handle(
                make_company("https://resemble.ai/careers", ats_type="dover")
            )
        )

    def test_parse_jobs_filters_sample_unpublished_and_formats_locations(self) -> None:
        jobs = parse_jobs(DOVER_PAGE_1, "resemble-ai")
        self.assertEqual(len(jobs), 1)
        job = jobs[0]
        self.assertEqual(job.title, "Senior Audio DSP Engineer")
        self.assertEqual(job.external_id, "fde1d738-4d34-458f-a80a-76d413ab6d81")
        self.assertEqual(
            job.url,
            "https://app.dover.com/apply/resemble-ai/fde1d738-4d34-458f-a80a-76d413ab6d81",
        )
        self.assertEqual(job.location, "Mountain View, CA; Toronto, ON")
        self.assertFalse(job.remote_hint)

    def test_parse_jobs_remote_hints(self) -> None:
        jobs = parse_jobs(DOVER_PAGE_2, "resemble-ai")
        self.assertEqual(len(jobs), 2)
        self.assertTrue(jobs[0].remote_hint)
        self.assertEqual(jobs[0].location, "Remote (US)")
        self.assertTrue(jobs[1].remote_hint)
        self.assertIsNone(jobs[1].location)

    def test_parse_jobs_rejects_invalid_payload(self) -> None:
        with self.assertRaises(ValueError):
            parse_jobs([], "resemble-ai")
        with self.assertRaises(ValueError):
            parse_jobs({"results": "bad"}, "resemble-ai")

    def test_fetch_jobs_follows_pagination_and_uses_meta_slug(self) -> None:
        board_id = "64b57c81-9467-4ad2-9c8c-128f553157b5"
        company = make_company(f"https://app.dover.com/dover/careers/{board_id}")
        responses = {
            f"https://app.dover.com/api/v1/careers-page/{board_id}": {
                "id": board_id,
                "slug": "resemble-ai",
                "name": "Resemble AI",
            },
            f"https://app.dover.com/api/v1/careers-page/{board_id}/jobs": DOVER_PAGE_1,
            f"https://app.dover.com/api/v1/careers-page/{board_id}/jobs?page=2": DOVER_PAGE_2,
        }

        def fake_fetch_json(url: str, settings: object) -> object:
            return responses[url]

        with patch("scraper.scrapers.ats.dover.fetch_json", side_effect=fake_fetch_json):
            result = asyncio.run(self.scraper.scrape(company))

        self.assertTrue(result.success)
        self.assertFalse(result.partial)
        self.assertEqual(len(result.jobs), 3)
        self.assertTrue(
            all(
                job.url.startswith("https://app.dover.com/apply/resemble-ai/")
                for job in result.jobs
            )
        )

    def test_fetch_jobs_falls_back_to_board_id_when_meta_fails(self) -> None:
        board_id = "64b57c81-9467-4ad2-9c8c-128f553157b5"
        company = make_company(f"https://app.dover.com/dover/careers/{board_id}")

        def fake_fetch_json(url: str, settings: object) -> object:
            if url.endswith(f"/careers-page/{board_id}"):
                raise RuntimeError("meta 404")
            return DOVER_PAGE_2

        with patch("scraper.scrapers.ats.dover.fetch_json", side_effect=fake_fetch_json):
            result = asyncio.run(self.scraper.scrape(company))

        self.assertTrue(result.success)
        self.assertEqual(len(result.jobs), 2)
        self.assertEqual(
            result.jobs[0].url,
            f"https://app.dover.com/apply/{board_id}/remote-id-3",
        )

    def test_fetch_jobs_marks_partial_at_max_pages(self) -> None:
        board_id = "board-cap"
        company = make_company(f"https://app.dover.com/apply/{board_id}")
        page_num = {"n": 0}

        def fake_fetch_json(url: str, settings: object) -> object:
            if url.endswith(f"/careers-page/{board_id}"):
                return {"slug": "board-cap"}
            page_num["n"] += 1
            n = page_num["n"]
            return {
                "count": 100,
                "next": f"https://app.dover.com/api/v1/careers-page/{board_id}/jobs?page={n + 1}",
                "results": [
                    {
                        "id": f"job-{n}",
                        "title": f"Audio Engineer {n}",
                        "locations": [],
                        "workplace_type": "ONSITE",
                        "is_published": True,
                        "is_sample": False,
                    }
                ],
            }

        with patch("scraper.scrapers.ats.dover.fetch_json", side_effect=fake_fetch_json):
            result = asyncio.run(self.scraper.scrape(company))

        self.assertTrue(result.success)
        self.assertTrue(result.partial)
        self.assertEqual(len(result.jobs), DOVER_MAX_PAGES)


class TestJobviteScraper(unittest.TestCase):
    def setUp(self) -> None:
        self.scraper = JobviteScraper(load_settings())

    def test_can_handle_and_extract_slug(self) -> None:
        cases = [
            ("https://jobs.jobvite.com/capcomusa", "capcomusa"),
            ("https://jobs.jobvite.com/musictribe/jobs", "musictribe"),
            ("https://jobs.jobvite.com/careers/jacksonfamilywines", "jacksonfamilywines"),
        ]
        for url, expected in cases:
            self.assertEqual(JobviteScraper.extract_slug(url), expected)
            self.assertTrue(self.scraper.can_handle(make_company(url)))

        self.assertIsNone(JobviteScraper.extract_slug("https://jobs.jobvite.com/job/oxRJAfwr"))
        self.assertIsNone(JobviteScraper.extract_slug("https://jobs.jobvite.com/jobs"))
        self.assertFalse(
            self.scraper.can_handle(make_company("https://jobs.lever.co/acme"))
        )
        self.assertTrue(
            self.scraper.can_handle(
                make_company("https://example.com/careers", ats_type="jobvite")
            )
        )

    def test_parse_listing_page(self) -> None:
        jobs = parse_listing_page(JOBVITE_LISTING_HTML, "capcomusa")
        self.assertEqual(len(jobs), 3)
        self.assertEqual(
            [(j.external_id, j.title, j.location, j.url) for j in jobs],
            [
                (
                    "oxRJAfwr",
                    "Senior Sound Designer",
                    "San Francisco, California",
                    "https://jobs.jobvite.com/capcomusa/job/oxRJAfwr",
                ),
                (
                    "oqs6Afwi",
                    "Accounts Payable Specialist",
                    "San Francisco, California",
                    "https://jobs.jobvite.com/capcomusa/job/oqs6Afwi",
                ),
                (
                    "abCD1234",
                    "Audio Systems Engineer",
                    "Los Angeles, CA",
                    "https://jobs.jobvite.com/capcomusa/job/abCD1234",
                ),
            ],
        )

    def test_apply_detail_html_jsonld(self) -> None:
        job = RawJob(
            title="Senior Sound Designer",
            url="https://jobs.jobvite.com/capcomusa/job/oxRJAfwr",
            external_id="oxRJAfwr",
            location="San Francisco, California",
        )
        apply_detail_html(job, JOBVITE_DETAIL_JSONLD)
        self.assertIn("spatial mixes", job.description or "")
        self.assertEqual(job.posted_date, date(2026, 11, 15))
        self.assertEqual(job.job_type, "full-time")
        self.assertEqual(job.location, "San Francisco, CA, US")
        self.assertTrue(job.remote_hint)
        self.assertEqual(job.salary_min, 120000)
        self.assertEqual(job.salary_max, 155000)
        self.assertEqual(job.salary_currency, "USD")

    def test_apply_detail_html_fallback(self) -> None:
        job = RawJob(
            title="Audio Systems Engineer",
            url="https://jobs.jobvite.com/capcomusa/job/abCD1234",
            external_id="abCD1234",
            location=None,
        )
        apply_detail_html(job, JOBVITE_DETAIL_HTML_FALLBACK)
        self.assertIn("DSP pipelines", job.description or "")
        self.assertEqual(job.job_type, "full-time")
        self.assertEqual(job.location, "Burbank, California")

    def test_fetch_jobs_skips_non_audio_details_for_partial_scope(self) -> None:
        company = make_company(
            "https://jobs.jobvite.com/capcomusa", audio_scope="partial"
        )
        fetched_urls: list[str] = []

        def fake_fetch_html(url: str, settings: object) -> str:
            fetched_urls.append(url)
            if url == "https://jobs.jobvite.com/capcomusa":
                return JOBVITE_LISTING_HTML
            if url.endswith("/oxRJAfwr"):
                return JOBVITE_DETAIL_JSONLD
            if url.endswith("/abCD1234"):
                return JOBVITE_DETAIL_HTML_FALLBACK
            raise AssertionError(f"Unexpected detail fetch for non-audio job: {url}")

        with patch(
            "scraper.scrapers.ats.jobvite.fetch_html", side_effect=fake_fetch_html
        ):
            result = asyncio.run(self.scraper.scrape(company))

        self.assertTrue(result.success)
        self.assertEqual(len(result.jobs), 3)
        self.assertNotIn(
            "https://jobs.jobvite.com/capcomusa/job/oqs6Afwi", fetched_urls
        )
        by_id = {j.external_id: j for j in result.jobs}
        self.assertIn("spatial mixes", by_id["oxRJAfwr"].description or "")
        self.assertIn("DSP pipelines", by_id["abCD1234"].description or "")
        self.assertIsNone(by_id["oqs6Afwi"].description)

    def test_fetch_jobs_enriches_all_for_native_scope(self) -> None:
        company = make_company(
            "https://jobs.jobvite.com/capcomusa", audio_scope="native"
        )
        fetched_urls: list[str] = []

        def fake_fetch_html(url: str, settings: object) -> str:
            fetched_urls.append(url)
            if url == "https://jobs.jobvite.com/capcomusa":
                return JOBVITE_LISTING_HTML
            return JOBVITE_DETAIL_HTML_FALLBACK

        with patch(
            "scraper.scrapers.ats.jobvite.fetch_html", side_effect=fake_fetch_html
        ):
            result = asyncio.run(self.scraper.scrape(company))

        self.assertTrue(result.success)
        self.assertIn(
            "https://jobs.jobvite.com/capcomusa/job/oqs6Afwi", fetched_urls
        )


class TestRegistrationAndDiscovery(unittest.TestCase):
    def test_pipeline_registers_dover_and_jobvite(self) -> None:
        async def check() -> None:
            pipeline = ScrapePipeline(load_settings())
            self.assertIsInstance(pipeline._ats_map.get("dover"), DoverScraper)
            self.assertIsInstance(pipeline._ats_map.get("jobvite"), JobviteScraper)

        asyncio.run(check())

    def test_ats_discovery_finds_dover_and_jobvite(self) -> None:
        html = (
            '<a href="https://app.dover.com/dover/careers/64b57c81-9467-4ad2-9c8c-128f553157b5">D</a>'
            '<a href="https://jobs.jobvite.com/capcomusa">J</a>'
            '<a href="https://jobs.jobvite.com/job/oxRJAfwr">Skip</a>'
        )
        found = discover(html)
        self.assertIn(
            ("dover", "64b57c81-9467-4ad2-9c8c-128f553157b5"),
            found,
        )
        self.assertIn(("jobvite", "capcomusa"), found)
        self.assertNotIn(("jobvite", "job"), found)


if __name__ == "__main__":
    unittest.main()

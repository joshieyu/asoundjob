from __future__ import annotations

import asyncio
import json
import time
import unittest
from dataclasses import replace
from typing import Any, Optional
from unittest.mock import patch

from scraper.config import load_settings
from scraper.models import Company
from scraper.scrapers.ats import apple, eightfold, oracle, successfactors
from scraper.scrapers.ats.apple import AppleScraper
from scraper.scrapers.ats.eightfold import EightfoldScraper
from scraper.scrapers.ats.oracle import OracleScraper
from scraper.scrapers.ats.successfactors import SuccessFactorsScraper


def make_company(
    name: str,
    url: str,
    audio_scope: str = "partial",
    ats_type: Optional[str] = None,
    ats_slug: Optional[str] = None,
    priority: bool = False,
) -> Company:
    return Company(
        id=1,
        name=name,
        slug=name.lower().replace(" ", "-"),
        category="Consumer Electronics & Tech",
        careers_url=url,
        audio_scope=audio_scope,
        ats_type=ats_type,
        ats_slug=ats_slug,
        priority=priority,
    )


def wrap_apple_hydration(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload).replace('"', '\\"')
    return (
        '<html><script>window.__staticRouterHydrationData = JSON.parse("'
        + encoded
        + '");</script></html>'
    )


APPLE_DETAIL_HTML = wrap_apple_hydration(
    {
        "loaderData": {
            "jobDetails": {
                "jobsData": {
                    "jobSummary": "Full summary.",
                    "description": "Detailed role description.",
                    "responsibilities": "Own acoustics.",
                    "employmentType": "Standard",
                }
            }
        }
    }
)

SF_DETAIL_HTML = (
    '<html><body><span itemprop="description">'
    '<span class="jobdescription"><p>Full SuccessFactors detail.</p></span>'
    "</span></body></html>"
)

ORACLE_DETAIL_PAYLOAD = {
    "items": [
        {
            "ExternalDescriptionStr": "<p>Full Oracle detail description.</p>",
            "JobSchedule": "Full time",
        }
    ]
}

EIGHTFOLD_DETAIL_PAYLOAD = {
    "data": {"jobDescription": "<p>Full Eightfold detail description.</p>"}
}


class TestEightfoldTimeouts(unittest.TestCase):
    def setUp(self) -> None:
        self.scraper = EightfoldScraper(load_settings())
        self.url = "https://lockheedmartin.eightfold.ai/careers?query=acoustic"

    def _search_payload(self, titles: list[str], total: Optional[int] = None) -> dict[str, Any]:
        return {
            "data": {
                "positions": [
                    {
                        "id": 1000 + i,
                        "name": title,
                        "positionUrl": f"/careers/job/{1000 + i}",
                    }
                    for i, title in enumerate(titles)
                ],
                "count": total if total is not None else len(titles),
            }
        }

    def test_partial_scope_skips_non_audio_detail_fetches(self) -> None:
        titles = [
            "Senior Acoustic Engineer",
            "Account Executive",
            "Audio DSP Architect",
            "Human Resources Partner",
        ]
        detail_calls: list[str] = []

        def fake_fetch(url: str, settings: object) -> dict[str, Any]:
            if "position_details" in url:
                detail_calls.append(url)
                return EIGHTFOLD_DETAIL_PAYLOAD
            return self._search_payload(titles)

        company = make_company(
            "Lockheed Martin", self.url, audio_scope="partial", ats_type="eightfold"
        )
        with patch("scraper.scrapers.ats.eightfold.fetch_json", side_effect=fake_fetch):
            jobs = asyncio.run(self.scraper.fetch_jobs(company))

        self.assertEqual(len(jobs), 4)
        self.assertEqual(len(detail_calls), 2)
        by_title = {j.title: j for j in jobs}
        self.assertIn(
            "Full Eightfold detail", by_title["Senior Acoustic Engineer"].description or ""
        )
        self.assertIn("Full Eightfold detail", by_title["Audio DSP Architect"].description or "")
        self.assertIsNone(by_title["Account Executive"].description)
        self.assertIsNone(by_title["Human Resources Partner"].description)

    def test_native_scope_fetches_all_details_and_respects_cap(self) -> None:
        titles = [
            "Account Executive",
            "Senior Audio Engineer",
            "HR Coordinator",
            "DSP Firmware Engineer",
        ]
        detail_calls: list[str] = []

        def fake_fetch(url: str, settings: object) -> dict[str, Any]:
            if "position_details" in url:
                detail_calls.append(url)
                return EIGHTFOLD_DETAIL_PAYLOAD
            return self._search_payload(titles)

        company = make_company(
            "Dolby", self.url, audio_scope="native", ats_type="eightfold"
        )
        with patch("scraper.scrapers.ats.eightfold.fetch_json", side_effect=fake_fetch):
            jobs = asyncio.run(self.scraper.fetch_jobs(company))
        self.assertEqual(len(jobs), 4)
        self.assertEqual(len(detail_calls), 4)

        detail_calls.clear()
        with patch(
            "scraper.scrapers.ats.eightfold.fetch_json", side_effect=fake_fetch
        ), patch("scraper.scrapers.ats.eightfold.MAX_DETAIL_FETCHES", 2):
            capped_jobs = asyncio.run(self.scraper.fetch_jobs(company))
        self.assertEqual(len(capped_jobs), 4)
        self.assertEqual(len(detail_calls), 2)
        by_title = {j.title: j for j in capped_jobs}
        self.assertIsNotNone(by_title["Senior Audio Engineer"].description)
        self.assertIsNotNone(by_title["DSP Firmware Engineer"].description)
        self.assertIsNone(by_title["Account Executive"].description)

    def test_pagination_deadline_marks_partial_and_keeps_collected_jobs(self) -> None:
        settings = load_settings()
        budget = settings.per_company_timeout * eightfold.ENRICHMENT_BUDGET_FRACTION
        clock = {"now": 100.0}
        search_calls = 0

        def fake_fetch(url: str, s: object) -> dict[str, Any]:
            nonlocal search_calls
            if "position_details" in url:
                raise AssertionError("detail fetch should not run after pagination deadline")
            search_calls += 1
            clock["now"] += budget + 5.0
            return self._search_payload(["Audio Engineer 1", "Audio Engineer 2"], total=50)

        company = make_company(
            "Microsoft", self.url, audio_scope="partial", ats_type="eightfold"
        )
        with patch(
            "scraper.scrapers.ats.eightfold.fetch_json", side_effect=fake_fetch
        ), patch(
            "scraper.scrapers.ats.eightfold.monotonic", side_effect=lambda: clock["now"]
        ):
            result = asyncio.run(self.scraper.scrape(company))

        self.assertTrue(result.success)
        self.assertTrue(result.partial)
        self.assertEqual(search_calls, 1)
        self.assertEqual(len(result.jobs), 2)

    def test_detail_deadline_exits_cleanly_without_timeout_error(self) -> None:
        settings = replace(load_settings(), per_company_timeout=0.15)
        scraper = EightfoldScraper(settings)

        def fake_fetch(url: str, s: object) -> dict[str, Any]:
            if "position_details" in url:
                time.sleep(0.3)
                return EIGHTFOLD_DETAIL_PAYLOAD
            return self._search_payload(["Audio Engineer 1", "Audio Engineer 2"])

        company = make_company(
            "Northrop", self.url, audio_scope="partial", ats_type="eightfold"
        )
        with patch("scraper.scrapers.ats.eightfold.fetch_json", side_effect=fake_fetch):
            result = asyncio.run(scraper.scrape(company))

        self.assertTrue(result.success)
        self.assertFalse(result.partial)
        self.assertEqual(len(result.jobs), 2)


class TestOracleTimeouts(unittest.TestCase):
    def setUp(self) -> None:
        self.scraper = OracleScraper(load_settings())
        self.url = (
            "https://edbz.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX/jobs"
            "?keyword=audio"
        )

    def _search_payload(
        self, titles: list[str], total: Optional[int] = None, offset: int = 0
    ) -> dict[str, Any]:
        return {
            "items": [
                {
                    "TotalJobsCount": total if total is not None else len(titles),
                    "requisitionList": [
                        {
                            "Id": str(2000 + offset + i),
                            "Title": title,
                            "PrimaryLocation": "Dallas, TX, United States",
                            "PostedDate": "2026-11-11",
                            "ShortDescriptionStr": f"Short stub for {title}",
                        }
                        for i, title in enumerate(titles)
                    ],
                }
            ]
        }

    def test_partial_scope_skips_non_audio_detail_fetches(self) -> None:
        titles = [
            "Audio Amplifier Design Engineer",
            "Financial Analyst",
            "Acoustic Systems Engineer",
            "Supply Chain Planner",
        ]
        detail_calls: list[str] = []

        def fake_fetch(url: str, settings: object) -> dict[str, Any]:
            if "recruitingCEJobRequisitionDetails" in url:
                detail_calls.append(url)
                return ORACLE_DETAIL_PAYLOAD
            return self._search_payload(titles)

        company = make_company(
            "Texas Instruments", self.url, audio_scope="partial", ats_type="oracle"
        )
        with patch("scraper.scrapers.ats.oracle.fetch_json", side_effect=fake_fetch):
            jobs = asyncio.run(self.scraper.fetch_jobs(company))

        self.assertEqual(len(jobs), 4)
        self.assertEqual(len(detail_calls), 2)
        by_title = {j.title: j for j in jobs}
        self.assertIn(
            "Full Oracle detail", by_title["Audio Amplifier Design Engineer"].description or ""
        )
        self.assertIn(
            "Full Oracle detail", by_title["Acoustic Systems Engineer"].description or ""
        )
        self.assertEqual(
            by_title["Financial Analyst"].description, "Short stub for Financial Analyst"
        )
        self.assertEqual(
            by_title["Supply Chain Planner"].description, "Short stub for Supply Chain Planner"
        )

    def test_native_scope_fetches_all_details_and_prioritizes_audio_when_capped(self) -> None:
        titles = [
            "Office Manager",
            "Acoustic Engineer",
            "Sales Coordinator",
            "DSP Engineer",
        ]
        detail_calls: list[str] = []

        def fake_fetch(url: str, settings: object) -> dict[str, Any]:
            if "recruitingCEJobRequisitionDetails" in url:
                detail_calls.append(url)
                return ORACLE_DETAIL_PAYLOAD
            return self._search_payload(titles)

        company = make_company(
            "Native Audio Co", self.url, audio_scope="native", ats_type="oracle"
        )
        with patch("scraper.scrapers.ats.oracle.fetch_json", side_effect=fake_fetch):
            jobs = asyncio.run(self.scraper.fetch_jobs(company))
        self.assertEqual(len(jobs), 4)
        self.assertEqual(len(detail_calls), 4)

        detail_calls.clear()
        with patch(
            "scraper.scrapers.ats.oracle.fetch_json", side_effect=fake_fetch
        ), patch("scraper.scrapers.ats.oracle.MAX_DETAIL_FETCHES", 2):
            capped = asyncio.run(self.scraper.fetch_jobs(company))
        self.assertEqual(len(capped), 4)
        self.assertEqual(len(detail_calls), 2)
        by_title = {j.title: j for j in capped}
        self.assertIn("Full Oracle detail", by_title["Acoustic Engineer"].description or "")
        self.assertIn("Full Oracle detail", by_title["DSP Engineer"].description or "")
        self.assertEqual(by_title["Office Manager"].description, "Short stub for Office Manager")

    def test_pagination_deadline_marks_partial_and_skips_detail_fetches(self) -> None:
        settings = load_settings()
        budget = settings.per_company_timeout * oracle.ENRICHMENT_BUDGET_FRACTION
        clock = {"now": 500.0}
        list_calls = 0

        def fake_fetch(url: str, s: object) -> dict[str, Any]:
            nonlocal list_calls
            if "recruitingCEJobRequisitionDetails" in url:
                raise AssertionError("detail fetch should not run after budget expired")
            list_calls += 1
            clock["now"] += budget + 5.0
            return self._search_payload(["Audio Engineer 1", "Audio Engineer 2"], total=100)

        company = make_company("Corsair", self.url, audio_scope="partial", ats_type="oracle")
        with patch(
            "scraper.scrapers.ats.oracle.fetch_json", side_effect=fake_fetch
        ), patch(
            "scraper.scrapers.ats.oracle.monotonic", side_effect=lambda: clock["now"]
        ):
            result = asyncio.run(self.scraper.scrape(company))

        self.assertTrue(result.success)
        self.assertTrue(result.partial)
        self.assertEqual(list_calls, 1)
        self.assertEqual(len(result.jobs), 2)

    def test_detail_deadline_exits_cleanly_without_timeout_error(self) -> None:
        settings = replace(load_settings(), per_company_timeout=0.15)
        scraper = OracleScraper(settings)

        def fake_fetch(url: str, s: object) -> dict[str, Any]:
            if "recruitingCEJobRequisitionDetails" in url:
                time.sleep(0.3)
                return ORACLE_DETAIL_PAYLOAD
            return self._search_payload(["Audio Engineer 1", "DSP Engineer 2"])

        company = make_company(
            "Texas Instruments", self.url, audio_scope="partial", ats_type="oracle"
        )
        with patch("scraper.scrapers.ats.oracle.fetch_json", side_effect=fake_fetch):
            result = asyncio.run(scraper.scrape(company))

        self.assertTrue(result.success)
        self.assertFalse(result.partial)
        self.assertEqual(len(result.jobs), 2)


class TestSuccessFactorsTimeouts(unittest.TestCase):
    def setUp(self) -> None:
        self.scraper = SuccessFactorsScraper(load_settings())
        self.url = "https://careers.bv.com/search/?q=acoustics"

    def _listing_html(self, titles: list[str], offset: int = 0) -> str:
        anchors = "\n".join(
            f'<a class="jobTitle-link" href="/job/role-{offset + i}/{3000 + offset + i}/">'
            f"{title}</a>"
            for i, title in enumerate(titles)
        )
        return f"<html><body>{anchors}</body></html>"

    def test_partial_scope_skips_non_audio_detail_fetches(self) -> None:
        titles = [
            "Acoustic Consultant",
            "Civil Structural Engineer",
            "Noise and Vibration Specialist",
            "Project Accountant",
        ]
        detail_calls: list[str] = []

        def fake_fetch(url: str, settings: object) -> str:
            if "startrow=" in url:
                return self._listing_html(titles)
            detail_calls.append(url)
            return SF_DETAIL_HTML

        company = make_company(
            "Black & Veatch", self.url, audio_scope="partial", ats_type="successfactors"
        )
        with patch("scraper.scrapers.ats.successfactors.fetch_html", side_effect=fake_fetch):
            jobs = asyncio.run(self.scraper.fetch_jobs(company))

        self.assertEqual(len(jobs), 4)
        self.assertEqual(len(detail_calls), 2)
        by_title = {j.title: j for j in jobs}
        self.assertIn(
            "Full SuccessFactors detail", by_title["Acoustic Consultant"].description or ""
        )
        self.assertIn(
            "Full SuccessFactors detail",
            by_title["Noise and Vibration Specialist"].description or "",
        )
        self.assertIsNone(by_title["Civil Structural Engineer"].description)
        self.assertIsNone(by_title["Project Accountant"].description)

    def test_native_scope_fetches_all_details_and_respects_cap(self) -> None:
        titles = [
            "Operations Manager",
            "Hearing Aid DSP Engineer",
            "Finance Specialist",
            "Audio Firmware Engineer",
        ]
        detail_calls: list[str] = []

        def fake_fetch(url: str, settings: object) -> str:
            if "startrow=" in url:
                return self._listing_html(titles)
            detail_calls.append(url)
            return SF_DETAIL_HTML

        company = make_company(
            "Sonova", self.url, audio_scope="native", ats_type="successfactors"
        )
        with patch("scraper.scrapers.ats.successfactors.fetch_html", side_effect=fake_fetch):
            jobs = asyncio.run(self.scraper.fetch_jobs(company))
        self.assertEqual(len(jobs), 4)
        self.assertEqual(len(detail_calls), 4)

        detail_calls.clear()
        with patch(
            "scraper.scrapers.ats.successfactors.fetch_html", side_effect=fake_fetch
        ), patch("scraper.scrapers.ats.successfactors.MAX_DETAIL_FETCHES", 2):
            capped = asyncio.run(self.scraper.fetch_jobs(company))
        self.assertEqual(len(capped), 4)
        self.assertEqual(len(detail_calls), 2)
        by_title = {j.title: j for j in capped}
        self.assertIsNotNone(by_title["Hearing Aid DSP Engineer"].description)
        self.assertIsNotNone(by_title["Audio Firmware Engineer"].description)
        self.assertIsNone(by_title["Operations Manager"].description)

    def test_pagination_deadline_marks_partial_and_keeps_collected_jobs(self) -> None:
        settings = load_settings()
        budget = settings.per_company_timeout * successfactors.ENRICHMENT_BUDGET_FRACTION
        clock = {"now": 200.0}
        page_calls = 0

        def fake_fetch(url: str, s: object) -> str:
            nonlocal page_calls
            if "startrow=" not in url:
                raise AssertionError("detail fetch should not run after pagination deadline")
            page_calls += 1
            clock["now"] += budget + 5.0
            titles = [f"Audio Engineer {i}" for i in range(successfactors.PAGE_SIZE)]
            return self._listing_html(titles, offset=(page_calls - 1) * successfactors.PAGE_SIZE)

        company = make_company(
            "Sonova", self.url, audio_scope="native", ats_type="successfactors"
        )
        with patch(
            "scraper.scrapers.ats.successfactors.fetch_html", side_effect=fake_fetch
        ), patch(
            "scraper.scrapers.ats.successfactors.monotonic", side_effect=lambda: clock["now"]
        ):
            result = asyncio.run(self.scraper.scrape(company))

        self.assertTrue(result.success)
        self.assertTrue(result.partial)
        self.assertEqual(page_calls, 1)
        self.assertEqual(len(result.jobs), successfactors.PAGE_SIZE)

    def test_api_pagination_deadline_marks_partial_and_keeps_collected_jobs(self) -> None:
        settings = load_settings()
        budget = settings.per_company_timeout * successfactors.ENRICHMENT_BUDGET_FRACTION
        clock = {"now": 400.0}
        api_calls = 0
        widget_html = (
            '<html><head><script src="/platform/js/widgets/reactWidgetLoader.js"></script>'
            "</head><body>successfactors</body></html>"
        )

        def fake_post(url: str, body: dict[str, Any], s: object) -> dict[str, Any]:
            nonlocal api_calls
            api_calls += 1
            clock["now"] += budget + 5.0
            return {
                "jobSearchResult": [
                    {
                        "response": {
                            "id": f"800{api_calls}",
                            "unifiedStandardTitle": f"NVH Acoustic Engineer {api_calls}",
                            "unifiedUrlTitle": f"NVH-Acoustic-Engineer-{api_calls}",
                            "supportedLocales": ["en_US"],
                        }
                    }
                ],
                "totalJobs": 50,
            }

        def fake_fetch(url: str, s: object) -> str:
            if "startrow=" in url:
                return widget_html
            raise AssertionError("detail fetch should not run after API pagination deadline")

        company = make_company(
            "Sonova API", self.url, audio_scope="partial", ats_type="successfactors"
        )
        with patch(
            "scraper.scrapers.ats.successfactors.fetch_html", side_effect=fake_fetch
        ), patch(
            "scraper.scrapers.ats.successfactors.post_json", side_effect=fake_post
        ), patch(
            "scraper.scrapers.ats.successfactors.monotonic", side_effect=lambda: clock["now"]
        ):
            result = asyncio.run(self.scraper.scrape(company))

        self.assertTrue(result.success)
        self.assertTrue(result.partial)
        self.assertEqual(api_calls, 1)
        self.assertEqual(len(result.jobs), 1)

    def test_detail_deadline_exits_cleanly_without_timeout_error(self) -> None:
        settings = replace(load_settings(), per_company_timeout=0.15)
        scraper = SuccessFactorsScraper(settings)

        def fake_fetch(url: str, s: object) -> str:
            if "startrow=" in url:
                return self._listing_html(["Audio Engineer 1", "Acoustic Engineer 2"])
            time.sleep(0.3)
            return SF_DETAIL_HTML

        company = make_company(
            "Black & Veatch", self.url, audio_scope="partial", ats_type="successfactors"
        )
        with patch("scraper.scrapers.ats.successfactors.fetch_html", side_effect=fake_fetch):
            result = asyncio.run(scraper.scrape(company))

        self.assertTrue(result.success)
        self.assertFalse(result.partial)
        self.assertEqual(len(result.jobs), 2)


class TestAppleTimeouts(unittest.TestCase):
    def setUp(self) -> None:
        self.scraper = AppleScraper(load_settings())
        self.url = "https://jobs.apple.com/en-us/search?search=audio"

    def _search_html(
        self, titles: list[str], total: Optional[int] = None, page: int = 1
    ) -> str:
        return wrap_apple_hydration(
            {
                "loaderData": {
                    "search": {
                        "searchResults": [
                            {
                                "id": f"APP-{page}-{i}",
                                "postingTitle": title,
                                "jobSummary": f"Stub summary for {title}.",
                                "locations": [{"name": "Cupertino"}],
                                "postingDate": "Aug 25, 2026",
                                "team": {"teamName": "Hardware"},
                                "transformedPostingTitle": f"role-{page}-{i}",
                                "reqId": f"APP-{page}-{i}",
                            }
                            for i, title in enumerate(titles)
                        ],
                        "totalRecords": total if total is not None else len(titles),
                        "page": page,
                    }
                }
            }
        )

    def test_partial_scope_skips_non_audio_detail_fetches(self) -> None:
        titles = [
            "Audio DSP Systems Engineer",
            "Retail Specialist",
            "Acoustics Validation Engineer",
            "Program Manager - Operations",
        ]
        detail_calls: list[str] = []

        def fake_fetch(url: str, settings: object) -> str:
            if "/search?" in url:
                return self._search_html(titles)
            detail_calls.append(url)
            return APPLE_DETAIL_HTML

        company = make_company("Apple", self.url, audio_scope="partial", ats_type="apple")
        with patch("scraper.scrapers.ats.apple.fetch_html", side_effect=fake_fetch):
            jobs = asyncio.run(self.scraper.fetch_jobs(company))

        self.assertEqual(len(jobs), 4)
        self.assertEqual(len(detail_calls), 2)
        by_title = {j.title: j for j in jobs}
        self.assertIn(
            "<h3>Responsibilities</h3>", by_title["Audio DSP Systems Engineer"].description or ""
        )
        self.assertEqual(by_title["Audio DSP Systems Engineer"].job_type, "full-time")
        self.assertIn(
            "<h3>Responsibilities</h3>",
            by_title["Acoustics Validation Engineer"].description or "",
        )
        self.assertNotIn(
            "<h3>Responsibilities</h3>", by_title["Retail Specialist"].description or ""
        )
        self.assertIn(
            "Stub summary for Retail Specialist.",
            by_title["Retail Specialist"].description or "",
        )
        self.assertIsNone(by_title["Program Manager - Operations"].job_type)

    def test_native_scope_fetches_all_details_and_respects_cap(self) -> None:
        titles = [
            "Retail Specialist",
            "Audio Algorithm Engineer",
            "Operations Lead",
            "Microphone Transducer Engineer",
        ]
        detail_calls: list[str] = []

        def fake_fetch(url: str, settings: object) -> str:
            if "/search?" in url:
                return self._search_html(titles)
            detail_calls.append(url)
            return APPLE_DETAIL_HTML

        company = make_company("Apple Native", self.url, audio_scope="native", ats_type="apple")
        with patch("scraper.scrapers.ats.apple.fetch_html", side_effect=fake_fetch):
            jobs = asyncio.run(self.scraper.fetch_jobs(company))
        self.assertEqual(len(jobs), 4)
        self.assertEqual(len(detail_calls), 4)

        detail_calls.clear()
        with patch(
            "scraper.scrapers.ats.apple.fetch_html", side_effect=fake_fetch
        ), patch("scraper.scrapers.ats.apple.MAX_DETAIL_FETCHES", 2):
            capped = asyncio.run(self.scraper.fetch_jobs(company))
        self.assertEqual(len(capped), 4)
        self.assertEqual(len(detail_calls), 2)
        by_title = {j.title: j for j in capped}
        self.assertEqual(by_title["Audio Algorithm Engineer"].job_type, "full-time")
        self.assertEqual(by_title["Microphone Transducer Engineer"].job_type, "full-time")
        self.assertIsNone(by_title["Retail Specialist"].job_type)

    def test_pagination_deadline_marks_partial_and_keeps_collected_jobs(self) -> None:
        settings = load_settings()
        budget = settings.per_company_timeout * apple.ENRICHMENT_BUDGET_FRACTION
        clock = {"now": 300.0}
        page_calls = 0

        def fake_fetch(url: str, s: object) -> str:
            nonlocal page_calls
            if "/search?" not in url:
                raise AssertionError("detail fetch should not run after pagination deadline")
            page_calls += 1
            clock["now"] += budget + 5.0
            titles = [f"Audio Engineer {i}" for i in range(apple.PAGE_SIZE)]
            return self._search_html(titles, total=200, page=page_calls)

        company = make_company("Apple", self.url, audio_scope="partial", ats_type="apple")
        with patch(
            "scraper.scrapers.ats.apple.fetch_html", side_effect=fake_fetch
        ), patch(
            "scraper.scrapers.ats.apple.monotonic", side_effect=lambda: clock["now"]
        ):
            result = asyncio.run(self.scraper.scrape(company))

        self.assertTrue(result.success)
        self.assertTrue(result.partial)
        self.assertEqual(page_calls, 1)
        self.assertEqual(len(result.jobs), apple.PAGE_SIZE)

    def test_detail_deadline_exits_cleanly_without_timeout_error(self) -> None:
        settings = replace(load_settings(), per_company_timeout=0.15)
        scraper = AppleScraper(settings)

        def fake_fetch(url: str, s: object) -> str:
            if "/search?" in url:
                return self._search_html(["Audio Engineer 1", "Speaker Acoustic Engineer"])
            time.sleep(0.3)
            return APPLE_DETAIL_HTML

        company = make_company("Apple", self.url, audio_scope="partial", ats_type="apple")
        with patch("scraper.scrapers.ats.apple.fetch_html", side_effect=fake_fetch):
            result = asyncio.run(scraper.scrape(company))

        self.assertTrue(result.success)
        self.assertFalse(result.partial)
        self.assertEqual(len(result.jobs), 2)


if __name__ == "__main__":
    unittest.main()

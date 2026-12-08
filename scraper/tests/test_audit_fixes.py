from __future__ import annotations

import asyncio
import json
import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from scraper.config import load_settings
from scraper.countries import detect_country
from scraper.models import Company, Job
from scraper.normalizer import Normalizer, parse_salary
from scraper.scrapers.ats.apple import (
    _extract_hydration_data,
    _parse_search_page_meta,
)
from scraper.scrapers.ats.apple import (
    _format_location as apple_format_location,
)
from scraper.scrapers.ats.ashby import parse_jobs as parse_ashby_jobs
from scraper.scrapers.ats.awsm import AwsmScraper
from scraper.scrapers.ats.bamboohr import (
    apply_detail as apply_bamboohr_detail,
)
from scraper.scrapers.ats.bamboohr import (
    parse_list as parse_bamboohr_list,
)
from scraper.scrapers.ats.eightfold import EightfoldScraper
from scraper.scrapers.ats.greenhouse import (
    GreenhouseScraper,
    decode_content,
)
from scraper.scrapers.ats.greenhouse import (
    parse_board as parse_greenhouse_board,
)
from scraper.scrapers.ats.icims import IcimsScraper
from scraper.scrapers.ats.icims import parse_listing_page as parse_icims_listing
from scraper.scrapers.ats.lever import parse_postings as parse_lever_postings
from scraper.scrapers.ats.open_positions import position_location as open_pos_location
from scraper.scrapers.ats.pinpoint import parse_postings as parse_pinpoint_postings
from scraper.scrapers.ats.recruitee import parse_offers as parse_recruitee_offers
from scraper.scrapers.ats.rippling import (
    RipplingScraper,
)
from scraper.scrapers.ats.rippling import (
    apply_detail as apply_rippling_detail,
)
from scraper.scrapers.ats.rippling import (
    board_slug as rippling_board_slug,
)
from scraper.scrapers.ats.smartrecruiters import (
    _extract_detail_description as sr_extract_desc,
)
from scraper.scrapers.ats.smartrecruiters import (
    _parse_list_item as sr_parse_item,
)
from scraper.scrapers.ats.successfactors import SuccessFactorsScraper, _api_date
from scraper.scrapers.ats.taleo import TaleoScraper
from scraper.scrapers.ats.workable import (
    _extract_description as workable_extract_desc,
)
from scraper.scrapers.ats.workable import (
    parse_jobs_md,
)
from scraper.scrapers.ats.workday import (
    WorkdayScraper,
    _parse_relative_date,
)
from scraper.scrapers.ats.workday import (
    apply_detail as apply_workday_detail,
)
from scraper.scrapers.ats.wp_category import POST_FIELDS, WpCategoryScraper
from scraper.scrapers.ats_discovery import discover
from scraper.scrapers.base import BaseScraper, RawJob, ScrapeError
from scraper.scrapers.detail_enrichment import apply_structured_detail, microdata_location
from scraper.scrapers.fetch import FetchError, parse_date
from scraper.scrapers.link_extraction import extract_jsonld_jobs


class TestGreenhouseAuditFixes(unittest.TestCase):
    def test_html_not_corrupted_by_base64(self) -> None:
        raw_html = "&lt;p&gt;Work on spatial audio systems.&lt;/p&gt;"
        decoded = decode_content(raw_html)
        self.assertEqual(decoded, "<p>Work on spatial audio systems.</p>")
        self.assertNotIn("\ufffd", decoded or "")

        plain_html = "<p>Work on spatial audio systems.</p>"
        self.assertEqual(decode_content(plain_html), plain_html)

    def test_parse_board_rejects_malformed_payload(self) -> None:
        with self.assertRaises(ScrapeError):
            parse_greenhouse_board({"error": "rate limited"})

    def test_first_published_offices_and_metadata_job_type(self) -> None:
        payload = {
            "jobs": [
                {
                    "id": 42,
                    "title": "DSP Engineer",
                    "absolute_url": "https://boards.greenhouse.io/acme/jobs/42",
                    "first_published": "2026-09-01T10:00:00Z",
                    "updated_at": "2026-11-15T10:00:00Z",
                    "location": {"name": "Multiple Locations"},
                    "offices": [
                        {"name": "Boston", "location": "Boston, MA"},
                        {"name": "Berlin", "location": "Berlin, Germany"},
                    ],
                    "metadata": [{"name": "Employment Type", "value": "Full-time"}],
                }
            ]
        }
        job = parse_greenhouse_board(payload)[0]
        self.assertEqual(job.posted_date, date(2026, 9, 1))
        self.assertEqual(job.location, "Boston, MA; Berlin, Germany")
        self.assertEqual(job.job_type, "Full-time")
        self.assertEqual(
            GreenhouseScraper.extract_slug(
                "https://boards.greenhouse.io/embed/job_board?for=my-board"
            ),
            "my-board",
        )


class TestBaseScraperHtmlIsolation(unittest.TestCase):
    def test_concurrent_scrapes_keep_separate_last_html(self) -> None:
        class SlowScraper(BaseScraper):
            name = "slow"

            async def fetch_jobs(self, company: Company) -> list[RawJob]:
                self._last_html = f"<html>{company.slug}</html>"
                await asyncio.sleep(0.02 if company.slug == "first" else 0.005)
                raise ScrapeError("empty")

        scraper = SlowScraper(load_settings())
        c1 = Company(id=1, name="First", slug="first", category="Audio")
        c2 = Company(id=2, name="Second", slug="second", category="Audio")

        async def run_both():
            return await asyncio.gather(scraper.scrape(c1), scraper.scrape(c2))

        r1, r2 = asyncio.run(run_both())
        self.assertEqual(r1.html, "<html>first</html>")
        self.assertEqual(r2.html, "<html>second</html>")


class TestFetchParseDatePy39(unittest.TestCase):
    def test_compact_offset_and_fractional_seconds(self) -> None:
        self.assertEqual(parse_date("2026-06-16T16:04:26+0000"), date(2026, 6, 16))
        self.assertEqual(parse_date("2026-06-16T16:04:26.1234567Z"), date(2026, 6, 16))
        self.assertEqual(parse_date("2026-06-16T16:04:26.5Z"), date(2026, 6, 16))
        self.assertIsNone(parse_date(True))
        self.assertIsNone(parse_date(1e20))


class TestCountriesAuditFixes(unittest.TestCase):
    def test_new_south_wales_australia_does_not_collide_with_wales(self) -> None:
        self.assertEqual(detect_country("Sydney, New South Wales, Australia"), "AU")

    def test_canadian_province_code_beats_ca_state_code(self) -> None:
        self.assertEqual(detect_country("Waterloo, ON, CA"), "CA")
        self.assertEqual(detect_country("Burnaby, BC, CA"), "CA")
        self.assertEqual(detect_country("San Francisco, CA"), "US")

    def test_vancouver_wa_in_us_multi_city_list(self) -> None:
        self.assertEqual(
            detect_country("Fort Worth, TX; Vancouver, WA; Chicago, IL"), "US"
        )

    def test_added_audio_hub_cities_and_iceland(self) -> None:
        self.assertEqual(detect_country("Reykjavík"), "IS")
        self.assertEqual(detect_country("Uppsala"), "SE")
        self.assertEqual(detect_country("Erlangen"), "DE")
        self.assertEqual(detect_country("Villach"), "AT")
        self.assertEqual(detect_country("Pavia"), "IT")
        self.assertEqual(detect_country("Louvain-La-Neuve"), "BE")


class TestJsonLdAndDetailEnrichmentAuditFixes(unittest.TestCase):
    def test_jsonld_salary_remote_country_dict_and_identifier_dict(self) -> None:
        posting = {
            "@type": "JobPosting",
            "title": "Acoustic DSP Engineer",
            "url": "https://example.com/jobs/1",
            "identifier": {"@type": "PropertyValue", "name": "Acme", "value": "REQ-99"},
            "jobLocationType": "TELECOMMUTE",
            "applicantLocationRequirements": {"@type": "Country", "name": "US"},
            "baseSalary": {
                "@type": "MonetaryAmount",
                "currency": "USD",
                "value": {
                    "@type": "QuantitativeValue",
                    "minValue": 140000,
                    "maxValue": 180000,
                    "unitText": "YEAR",
                },
            },
        }
        html = f'<script type="application/ld+json">{json.dumps(posting)}</script>'
        job = extract_jsonld_jobs(html, "https://example.com/jobs/1")[0]
        self.assertEqual(job.external_id, "REQ-99")
        self.assertTrue(job.remote_hint)
        self.assertEqual(job.location, "US")
        self.assertEqual(
            (job.salary_min, job.salary_max, job.salary_currency),
            (140000, 180000, "USD"),
        )

        target = RawJob(title="Acoustic DSP Engineer", url="https://example.com/jobs/1")
        apply_structured_detail(target, html)
        self.assertTrue(target.remote_hint)
        self.assertEqual(
            (target.salary_min, target.salary_max, target.salary_currency),
            (140000, 180000, "USD"),
        )

    def test_ambiguous_country_code_expanded_in_jsonld_and_microdata(self) -> None:
        posting = {
            "@type": "JobPosting",
            "title": "Audio Engineer",
            "url": "https://example.com/jobs/2",
            "jobLocation": {
                "@type": "Place",
                "address": {
                    "addressLocality": "Eppingen",
                    "addressCountry": {"@type": "Country", "name": "DE"},
                },
            },
        }
        html = f'<script type="application/ld+json">{json.dumps(posting)}</script>'
        job = extract_jsonld_jobs(html, "https://example.com/jobs/2")[0]
        self.assertEqual(job.location, "Eppingen, Germany")
        self.assertEqual(detect_country(job.location), "DE")

        micro = (
            '<span itemprop="jobLocation" itemscope><span itemprop="address" itemscope>'
            '<meta itemprop="addressLocality" content="Eppingen">'
            '<meta itemprop="addressCountry" content="DE"></span></span>'
        )
        self.assertEqual(microdata_location(micro), "Eppingen, Germany")


class TestNormalizerSalaryAndHtmlFixes(unittest.TestCase):
    def test_salary_currencies_and_daily_noise_rejection(self) -> None:
        self.assertEqual(
            parse_salary("Compensation: CAD 110,000 - CAD 135,000"), (110000, 135000, "CAD")
        )
        self.assertEqual(
            parse_salary("Salary: 100,000 - $125,000"), (100000, 125000, "USD")
        )
        self.assertEqual(parse_salary("Base salary: EUR 75,000"), (75000, None, "EUR"))
        self.assertEqual(parse_salary("Day rate: $150 - $180 per day"), (None, None, None))
        self.assertEqual(parse_salary("Wellness stipend for $100 - $150"), (None, None, None))

    def test_html_description_detects_remote_and_job_type(self) -> None:
        padding = '<div class="careers-job-description-wrapper">' * 30 + "</div>" * 30
        raw = RawJob(
            title="Audio DSP Engineer",
            url="https://example.com/1",
            description=f"{padding}<p>Full-time position. This role is fully remote.</p>",
        )
        normalized = Normalizer(load_settings()).normalize(raw)
        self.assertEqual(normalized.job_type, "full-time")
        self.assertTrue(normalized.remote)


class TestAtsAuditFixes(unittest.TestCase):
    def test_workday_detail_fields_and_yesterday_date(self) -> None:
        self.assertEqual(_parse_relative_date("Posted Yesterday"), date.today() - timedelta(days=1))
        job = RawJob(title="Audio Engineer", url="https://co.wd1.myworkdayjobs.com/site/job/1")
        apply_workday_detail(
            job,
            {
                "jobPostingInfo": {
                    "jobDescription": "<p>DSP</p>",
                    "timeType": "Full time",
                    "startDate": "2026-10-15",
                    "remoteType": "Remote",
                }
            },
        )
        self.assertEqual(job.job_type, "full-time")
        self.assertEqual(job.posted_date, date(2026, 10, 15))
        self.assertTrue(job.remote_hint)
        self.assertEqual(
            WorkdayScraper.extract_slug("https://my-co.wd5.myworkdayjobs.com/en/Careers"),
            "my-co.wd5/Careers",
        )

    def test_workable_salary_validation_and_internal_hr(self) -> None:
        md = (
            "| Title | Department | Location | Type | Salary | Posted | Details |\n"
            "|-------|-----------|----------|------|--------|--------|---------|\n"
            "| DSP Eng | Eng | London, UK | Full-time | GBP 70,000–90,000 | 2026-10-01 "
            "| [View](https://apply.workable.com/acme/jobs/view/ABC1234.md) |\n"
        )
        job = parse_jobs_md(md, "acme")[0]
        self.assertEqual(
            (job.salary_min, job.salary_max, job.salary_currency),
            (70000, 90000, "GBP"),
        )
        with self.assertRaises(ScrapeError):
            parse_jobs_md("<html><body>Just a moment...</body></html>", "acme")
        detail = (
            "## Description\nPart 1\n---\nPart 2\n---\n"
            "Powered by [Workable](https://www.workable.com)\n"
        )
        desc = workable_extract_desc(detail)
        self.assertIn("Part 1", desc)
        self.assertIn("Part 2", desc)
        self.assertNotIn("Powered by", desc)

    def test_pinpoint_uses_published_at_not_deadline_and_reads_comp_and_country(self) -> None:
        payload = {
            "data": [
                {
                    "id": 7,
                    "title": "Acoustic Engineer",
                    "url": "https://naim.pinpointhq.com/postings/7",
                    "deadline_at": "2027-06-01",
                    "published_at": "2026-11-01T08:00:00Z",
                    "location": {"name": "Salisbury", "country": "United Kingdom"},
                    "compensation_minimum": 60000,
                    "compensation_maximum": 75000,
                    "compensation_currency": "GBP",
                    "compensation_frequency": "yearly",
                    "benefits_description": "<p>Pension</p>",
                    "workplace_type": "Remote",
                }
            ]
        }
        job = parse_pinpoint_postings(payload)[0]
        self.assertEqual(job.posted_date, date(2026, 11, 1))
        self.assertEqual(job.location, "Salisbury, United Kingdom")
        self.assertEqual(
            (job.salary_min, job.salary_max, job.salary_currency),
            (60000, 75000, "GBP"),
        )
        self.assertIn("Pension", job.description or "")
        self.assertTrue(job.remote_hint)

    def test_bamboohr_state_fallback_and_detail_fields(self) -> None:
        jobs = parse_bamboohr_list(
            {
                "result": [
                    {
                        "id": "10",
                        "jobOpeningName": "Acoustics Consultant",
                        "location": {"city": None, "state": None},
                        "atsLocation": {"city": "Lakewood", "state": "CO"},
                    }
                ]
            },
            "me",
        )
        self.assertEqual(jobs[0].location, "Lakewood, CO")
        apply_bamboohr_detail(
            jobs[0],
            {
                "result": {
                    "jobOpening": {
                        "description": "<p>Design room acoustics</p>",
                        "compensation": "$95,000 - $115,000",
                        "datePosted": "2026-11-05",
                        "employmentStatusLabel": "Full-Time",
                    }
                }
            },
        )
        self.assertEqual(jobs[0].posted_date, date(2026, 11, 5))
        self.assertEqual(jobs[0].job_type, "full-time")
        self.assertIn("$95,000 - $115,000", jobs[0].description or "")

    def test_lever_country_remote_and_salary_desc(self) -> None:
        jobs = parse_lever_postings(
            [
                {
                    "id": "1",
                    "text": "Analog IC Engineer",
                    "hostedUrl": "https://jobs.eu.lever.co/cirrus/1",
                    "country": "IT",
                    "workplaceType": "remote",
                    "categories": {"location": "Modena"},
                    "salaryDescription": "EUR 65,000 - 80,000",
                }
            ]
        )
        self.assertEqual(jobs[0].location, "Modena, IT")
        self.assertTrue(jobs[0].remote_hint)
        self.assertIn("EUR 65,000 - 80,000", jobs[0].description or "")

    def test_ashby_postal_address_remote_and_missing_key(self) -> None:
        jobs = parse_ashby_jobs(
            {
                "jobs": [
                    {
                        "id": "1",
                        "title": "Voice AI Engineer",
                        "jobUrl": "https://jobs.ashbyhq.com/hume/1",
                        "location": "Hume AI HQ",
                        "address": {
                            "postalAddress": {
                                "addressLocality": "New York",
                                "addressRegion": "NY",
                                "addressCountry": "USA",
                            }
                        },
                        "isRemote": True,
                    }
                ]
            }
        )
        self.assertEqual(jobs[0].location, "New York, NY, USA")
        self.assertTrue(jobs[0].remote_hint)
        with self.assertRaises(ValueError):
            parse_ashby_jobs({"error": "not found"})

    def test_smartrecruiters_additional_info_remote_and_country_expansion(self) -> None:
        job = sr_parse_item(
            {
                "id": "9",
                "name": "Acoustic Engineer",
                "location": {"city": "Renningen", "country": "de", "remote": True},
            },
            "bosch",
        )
        assert job is not None
        self.assertEqual(job.location, "Renningen, Germany")
        self.assertEqual(detect_country(job.location), "DE")
        self.assertTrue(job.remote_hint)
        desc = sr_extract_desc(
            {
                "jobAd": {
                    "sections": {
                        "jobDescription": {"text": "Work on MEMS"},
                        "additionalInformation": {"text": "Salary: $120,000 - $150,000"},
                    }
                }
            }
        )
        self.assertIn("$120,000 - $150,000", desc or "")

    def test_recruitee_combines_requirements_and_structured_salary(self) -> None:
        jobs = parse_recruitee_offers(
            {
                "offers": [
                    {
                        "id": 1,
                        "title": "DSP Engineer",
                        "careers_url": "https://co.recruitee.com/o/dsp",
                        "description": "<p>About role</p>",
                        "requirements": "<p>C++ and JUCE</p>",
                        "salary": {
                            "min": "70000",
                            "max": "90000",
                            "currency": "EUR",
                            "period": "yearly",
                        },
                    }
                ]
            }
        )
        self.assertIn("About role", jobs[0].description or "")
        self.assertIn("C++ and JUCE", jobs[0].description or "")
        self.assertEqual(
            (jobs[0].salary_min, jobs[0].salary_max, jobs[0].salary_currency),
            (70000, 90000, "EUR"),
        )

    def test_icims_relative_href_and_jsonld_job_type(self) -> None:
        html = '<a href="/jobs/1234/audio-engineer/job">Audio Engineer</a>'
        jobs = parse_icims_listing(html, "https://careers-co.icims.com")
        self.assertEqual(jobs[0].url, "https://careers-co.icims.com/jobs/1234/audio-engineer/job")

        detail_html = '<script type="application/ld+json">' + json.dumps(
            {
                "@type": "JobPosting",
                "title": "Audio Engineer",
                "url": jobs[0].url,
                "description": "Design audio gear",
                "employmentType": "FULL_TIME",
            }
        ) + "</script>"
        scraper = IcimsScraper(load_settings())
        with patch("scraper.scrapers.ats.icims.fetch_html", return_value=detail_html):
            asyncio.run(scraper._fetch_descriptions(jobs, deadline=1e12))
        self.assertEqual(jobs[0].job_type, "full-time")

    def test_apple_escaped_quotes_and_country_location(self) -> None:
        inner = json.dumps({"loaderData": {"search": {"searchResults": []}}})
        js_literal = json.dumps(inner + ' ')
        html = f"window.__staticRouterHydrationData = JSON.parse({js_literal});"
        self.assertIsNotNone(_extract_hydration_data(html))
        with self.assertRaises(ScrapeError):
            _parse_search_page_meta("<html><body>Blocked</body></html>")
        loc = apple_format_location(
            [
                {"name": "Cambridge", "countryName": "United Kingdom"},
                {"name": "Herzliya", "countryName": "Israel"},
            ]
        )
        self.assertEqual(loc, "Cambridge, United Kingdom; Herzliya")

    def test_successfactors_api_failure_raises_instead_of_empty_wipe(self) -> None:
        scraper = SuccessFactorsScraper(load_settings())
        company = Company(
            id=1,
            name="SF Co",
            slug="sf-co",
            category="Audio",
            careers_url="https://jobs.example.com/search/",
        )
        shell = "<html><script src='reactWidgetLoader.js'></script><div>successfactors</div></html>"
        with patch("scraper.scrapers.ats.successfactors.fetch_html", return_value=shell), patch(
            "scraper.scrapers.ats.successfactors.post_json",
            side_effect=FetchError("HTTP 500", 500),
        ):
            with self.assertRaises(ScrapeError):
                asyncio.run(scraper.fetch_jobs(company))
        self.assertEqual(_api_date("2026-11-01"), date(2026, 11, 1))

    def test_taleo_honours_api_page_size(self) -> None:
        scraper = TaleoScraper(load_settings())
        company = Company(
            id=1,
            name="Taleo Co",
            slug="taleo-co",
            category="Audio",
            careers_url="https://co.taleo.net/careersection/ex/jobsearch.ftl",
        )
        pages_called: list[int] = []

        def fake_search(host, portal, keyword, page_no):
            pages_called.append(page_no)
            return {
                "pagingData": {"totalCount": 15, "pageSize": 10},
                "requisitionList": [
                    {"contestNo": f"{page_no}-{i}", "column": [f"Role {page_no}-{i}"]}
                    for i in range(10 if page_no == 1 else 5)
                ],
            }

        with patch(
            "scraper.scrapers.ats.taleo.fetch_html", return_value="portal=123456"
        ), patch.object(scraper, "_search", side_effect=fake_search), patch.object(
            scraper, "_describe", return_value=None
        ):
            jobs = asyncio.run(scraper.fetch_jobs(company))
        self.assertEqual(pages_called, [1, 2])
        self.assertEqual(len(jobs), 15)

    def test_wp_exact_100_posts_stops_cleanly_on_page2_400(self) -> None:
        self.assertIn("class_list", POST_FIELDS)
        page1 = [
            {
                "id": i,
                "title": {"rendered": f"Role {i}"},
                "link": f"https://iaggroup.com/jobs/{i}/",
            }
            for i in range(100)
        ]

        def fake_fetch(url, settings):
            if "page=2" in url:
                raise FetchError("HTTP 400", 400)
            return page1

        company = Company(
            id=1,
            name="IAG",
            slug="iag",
            category="Audio",
            careers_url="https://iaggroup.com/jobs/",
            ats_type="awsm",
        )
        with patch("scraper.scrapers.ats.awsm.fetch_json", side_effect=fake_fetch):
            jobs = asyncio.run(AwsmScraper(load_settings()).fetch_jobs(company))
        self.assertEqual(len(jobs), 100)

        wp_company = Company(
            id=2,
            name="Interfacio",
            slug="interfacio",
            category="Audio",
            careers_url="https://interfacio.com/category/jobs/",
            ats_type="wp_category",
        )

        def fake_wp_fetch(url, settings):
            if "/categories?" in url:
                return [{"id": 5, "slug": "jobs"}]
            if "page=2" in url:
                raise FetchError("HTTP 400", 400)
            return page1

        with patch("scraper.scrapers.ats.wp_category.fetch_json", side_effect=fake_wp_fetch):
            wp_jobs = asyncio.run(WpCategoryScraper(load_settings()).fetch_jobs(wp_company))
        self.assertEqual(len(wp_jobs), 100)

    def test_open_positions_null_parent_node_does_not_crash(self) -> None:
        loc = open_pos_location(
            {
                "nodes": [
                    {"name": "Helsinki", "parent": {"node": {"name": "Finland"}}},
                    {"name": "Sweden", "parent": {"node": None}},
                ]
            }
        )
        self.assertEqual(loc, "Helsinki, Finland; Sweden")

    def test_rippling_lowercase_locale_and_pay_details(self) -> None:
        self.assertEqual(
            rippling_board_slug("https://ats.rippling.com/en-us/turtlebox/jobs"),
            "turtlebox",
        )
        self.assertEqual(
            RipplingScraper.extract_slug("https://ats.rippling.com/en-US/turtlebox/jobs"),
            "turtlebox",
        )
        job = RawJob(title="Audio Engineer", url="https://ats.rippling.com/t/1")
        apply_rippling_detail(
            job,
            {
                "description": {"role": "<p>Build speakers</p>"},
                "employmentType": {"label": "Full-time"},
                "payRangeDetails": [
                    {
                        "frequency": "YEARLY",
                        "rangeStart": 110000,
                        "rangeEnd": 140000,
                        "currency": "USD",
                    }
                ],
            },
        )
        self.assertEqual(job.job_type, "Full-time")
        self.assertEqual(
            (job.salary_min, job.salary_max, job.salary_currency),
            (110000, 140000, "USD"),
        )

    def test_eightfold_extract_slug_honours_domain_param(self) -> None:
        self.assertEqual(
            EightfoldScraper.extract_slug(
                "https://apply.slb.com/careers?domain=slb.com&query=transducer"
            ),
            "slb.com",
        )
        self.assertEqual(
            EightfoldScraper.extract_slug("https://lockheedmartin.eightfold.ai/careers"),
            "lockheedmartin.com",
        )

    def test_ats_discovery_covers_eu_lever_myworkdaysite_and_new_boards(self) -> None:
        html = (
            '<a href="https://jobs.eu.lever.co/cirrus">EU Lever</a>'
            '<a href="https://wd5.myworkdaysite.com/recruiting/acme/Careers">WD</a>'
            '<a href="https://neuraldsp.teamtailor.com/jobs">TT</a>'
            '<a href="https://holoplot.jobs.personio.de/">Personio</a>'
            '<a href="https://ats.rippling.com/en-us/turtlebox/jobs">Rippling</a>'
            '<a href="https://gradium.homerun.co/">Homerun</a>'
        )
        found = dict(discover(html, "https://example.com/careers"))
        self.assertEqual(found.get("lever"), "cirrus")
        self.assertEqual(found.get("workday"), "acme.wd5/Careers")
        self.assertEqual(found.get("teamtailor"), "neuraldsp")
        self.assertEqual(found.get("personio"), "holoplot")
        self.assertEqual(found.get("rippling"), "turtlebox")
        self.assertEqual(found.get("homerun"), "gradium")

    def test_keep_stored_descriptions_preserves_metadata_when_un_enriched(self) -> None:
        from scraper.main import keep_stored_descriptions

        stored_job = Job(
            company_id=1,
            title="Audio Engineer",
            url="https://example.com/1",
            external_id="1",
            description="Full description",
            location="Berlin, Germany",
            job_type="full-time",
            posted_date=date(2026, 10, 1),
            salary_min=80000,
            salary_max=100000,
            salary_currency="EUR",
            source="scraper",
        )
        fake_session = SimpleNamespace(
            execute=lambda stmt: SimpleNamespace(scalars=lambda: [stored_job])
        )
        incoming = [RawJob(title="Audio Engineer", url="https://example.com/1", external_id="1")]
        keep_stored_descriptions(fake_session, 1, incoming)
        self.assertEqual(incoming[0].description, "Full description")
        self.assertEqual(incoming[0].location, "Berlin, Germany")
        self.assertEqual(incoming[0].job_type, "full-time")
        self.assertEqual(incoming[0].posted_date, date(2026, 10, 1))
        self.assertEqual(
            (incoming[0].salary_min, incoming[0].salary_max, incoming[0].salary_currency),
            (80000, 100000, "EUR"),
        )


def _make_company(
    careers_url: str,
    ats_type: str | None = None,
    ats_slug: str | None = None,
    audio_scope: str = "native",
) -> Company:
    return Company(
        id=1,
        name="Test Audio Co",
        slug="test-audio-co",
        category="Audio Hardware",
        careers_url=careers_url,
        ats_type=ats_type,
        ats_slug=ats_slug,
        audio_scope=audio_scope,
        verified=True,
    )


class TestFollowUpAuditFixes(unittest.TestCase):
    def test_mark_partial_sets_partial_on_max_pages_cap(self) -> None:
        from scraper.scrapers.ats.ultipro import UltiproScraper

        company = _make_company(
            "https://recruiting2.ultipro.com/STA1003STARK/JobBoard/"
            "a1b2c3d4-e5f6-4789-9abc-def012345678/",
            ats_type="ultipro",
        )
        scraper = UltiproScraper(load_settings())

        def fake_post_json(url, payload, settings):
            skip = payload["opportunitySearch"]["Skip"]
            return {
                "opportunities": [
                    {
                        "Id": f"id-{skip}-{i}",
                        "Title": f"Audio Role {skip}-{i}",
                        "BriefDescription": "Short teaser",
                    }
                    for i in range(100)
                ],
                "totalCount": 5000,
            }

        with patch("scraper.scrapers.ats.ultipro.MAX_PAGES", 2), patch(
            "scraper.scrapers.ats.ultipro.post_json", side_effect=fake_post_json
        ), patch("scraper.scrapers.ats.ultipro.fetch_html", return_value="<html></html>"):
            result = asyncio.run(scraper.scrape(company))

        self.assertTrue(result.success)
        self.assertTrue(result.partial)
        self.assertFalse(result.salvaged)
        self.assertIn("MAX_PAGES=2", result.error or "")

    def test_workday_max_pages_marks_partial_and_forwards_url_facets(self) -> None:
        from scraper.scrapers.ats.workday import (
            AUDIO_TITLE_RE,
            WorkdayScraper,
            extract_facets,
        )

        facets = extract_facets(
            "https://sky.wd3.myworkdayjobs.com/en-US/sky_careers"
            "?locationCountry=2e8c5034deb045d49315417c347472ca"
            "&q=audio&utm_source=linkedin&source=careers"
        )
        self.assertEqual(
            facets, {"locationCountry": ["2e8c5034deb045d49315417c347472ca"]}
        )
        self.assertIsNotNone(AUDIO_TITLE_RE.search("Senior Research Engineer for Speech Analysis"))
        self.assertIsNotNone(AUDIO_TITLE_RE.search("Digital ASIC and Signal Processing Architect"))

        company = _make_company(
            "https://sky.wd3.myworkdayjobs.com/en-US/sky_careers"
            "?locationCountry=2e8c5034deb045d49315417c347472ca",
            ats_type="workday",
            ats_slug="sky.wd3/sky_careers",
        )
        scraper = WorkdayScraper(load_settings())
        captured_bodies: list[dict] = []

        def fake_post(url, body, settings):
            captured_bodies.append(body)
            offset = body["offset"]
            return {
                "total": 100,
                "jobPostings": [
                    {"title": f"Role {offset + i}", "externalPath": f"/job/{offset + i}"}
                    for i in range(20)
                ],
            }

        with patch("scraper.scrapers.ats.workday.MAX_PAGES", 2), patch(
            "scraper.scrapers.ats.workday._post_json", side_effect=fake_post
        ), patch("scraper.scrapers.ats.workday._fetch_detail", return_value={}):
            result = asyncio.run(scraper.scrape(company))

        self.assertTrue(result.success)
        self.assertTrue(result.partial)
        self.assertEqual(
            captured_bodies[0]["appliedFacets"],
            {"locationCountry": ["2e8c5034deb045d49315417c347472ca"]},
        )

    def test_pagination_max_pages_marks_partial(self) -> None:
        from scraper.scrapers.http_scraper import HttpScraper

        company = _make_company("https://example.com/careers")
        scraper = HttpScraper(load_settings())

        def fake_fetch_page(url, settings, headers=None, session=None):
            page_num = 1 if "page=2" not in url else 2
            html = (
                f'<a href="/jobs/{page_num}">Audio Engineer {page_num}</a>'
                f'<a rel="next" href="/careers?page={page_num + 1}">Next</a>'
            )
            return html, url

        with patch("scraper.scrapers.pagination.MAX_PAGES", 2), patch(
            "scraper.scrapers.http_scraper.fetch_page", side_effect=fake_fetch_page
        ), patch("scraper.scrapers.http_scraper.fetch_html", return_value="<html></html>"):
            result = asyncio.run(scraper.scrape(company))

        self.assertTrue(result.success)
        self.assertTrue(result.partial)
        self.assertIn("max_pages=2", result.error or "")

    def test_ultipro_opportunity_detail_extracts_description_salary_and_remote(self) -> None:
        from scraper.scrapers.ats.ultipro import (
            apply_opportunity_detail,
            extract_opportunity_detail,
        )

        detail_json = {
            "Description": "<p>Full acoustic design description " + ("x" * 900) + "</p>",
            "CompensationAnnualMinimum": 115000.0,
            "CompensationAnnualMaximum": 145000.0,
            "CompensationCurrencyCode": "USD",
            "JobLocationType": "Remote",
            "FullTime": True,
        }
        html_doc = (
            "<script>US.Opportunity.CandidateOpportunityDetail("
            + json.dumps(detail_json)
            + ");</script>"
        )
        extracted = extract_opportunity_detail(html_doc)
        self.assertIsNotNone(extracted)
        assert extracted is not None
        job = RawJob(
            title="Acoustic Engineer",
            url="https://recruiting2.ultipro.com/T/JobBoard/B/OpportunityDetail?opportunityId=1",
            description="Truncated teaser",
        )
        apply_opportunity_detail(job, extracted)
        self.assertGreater(len(job.description or ""), 900)
        self.assertEqual(
            (job.salary_min, job.salary_max, job.salary_currency),
            (115000, 145000, "USD"),
        )
        self.assertTrue(job.remote_hint)

        hourly_job = RawJob(title="Audio Tech", url="https://example.com/2")
        apply_opportunity_detail(
            hourly_job,
            {
                "CompensationHourlyMinimum": 35.0,
                "CompensationHourlyMaximum": 45.0,
                "CompensationCurrencyCode": "CAD",
            },
        )
        self.assertEqual(
            (hourly_job.salary_min, hourly_job.salary_max, hourly_job.salary_currency),
            (72800, 93600, "CAD"),
        )

    def test_successfactors_go_prefix_no_double_encode_and_fallback_desc(self) -> None:
        from scraper.scrapers.ats.successfactors import SuccessFactorsScraper, parse_api_jobs

        scraper = SuccessFactorsScraper(load_settings())
        self.assertTrue(
            scraper.can_handle(
                _make_company("https://careers-americas.hyundai.com/hatci/search/?q=audio")
            )
        )
        self.assertFalse(
            scraper.can_handle(_make_company("https://www.tesla.com/careers/search/"))
        )

        api_jobs = parse_api_jobs(
            {
                "jobSearchResult": [
                    {
                        "response": {
                            "id": "1095",
                            "unifiedStandardTitle": "Research Fellow (Acoustical engineering)",
                            "unifiedUrlTitle": "Research-Fellow-%28Acoustical-engineering%29-WX5",
                            "supportedLocales": ["en_GB"],
                        }
                    }
                ]
            },
            "https://careers.singaporetech.edu.sg",
        )
        self.assertIsNotNone(api_jobs)
        assert api_jobs is not None
        self.assertNotIn("%2528", api_jobs[0].url)
        self.assertIn("%28Acoustical-engineering%29", api_jobs[0].url)

        visited: list[str] = []

        def fake_fetch(url, settings):
            visited.append(url)
            if "/go/All-Jobs/7865610/" in url and "/25/" not in url:
                return (
                    '<table><tr><td><a class="jobTitle-link" href="/job/Audio-Eng/123/">'
                    "Audio Engineer</a></td></tr></table>"
                )
            body = "Detailed audio engineering role. " * 20
            return f"<html><body><main>{body}</main></body></html>"

        company = _make_company("https://careers.acer.com/go/All-Jobs/7865610/")
        with patch("scraper.scrapers.ats.successfactors.fetch_html", side_effect=fake_fetch):
            jobs = asyncio.run(scraper.fetch_jobs(company))
        self.assertEqual(visited[0], "https://careers.acer.com/go/All-Jobs/7865610/")
        self.assertEqual(len(jobs), 1)
        self.assertGreater(len(jobs[0].description or ""), 200)

    def test_playwright_html_body_and_browser_detail_fallbacks(self) -> None:
        from scraper.scrapers.http_scraper import extract_description
        from scraper.scrapers.playwright_scraper import PlaywrightScraper

        tiny_main_html = (
            "<html><body><main>Apply Now</main>"
            "<div>" + ("Acoustic design and DSP modeling responsibilities. " * 15) + "</div>"
            "</body></html>"
        )
        extracted = extract_description(tiny_main_html)
        self.assertIsNotNone(extracted)
        assert extracted is not None
        self.assertGreater(len(extracted), 200)
        self.assertIn("Acoustic design", extracted)

        http_job = RawJob(
            title="Acoustic Consultant",
            url="https://jobs.arup.com/jobs/acoustic-consultant-1",
        )
        js_job = RawJob(
            title="Audio Systems Researcher",
            url="https://www.metacareers.com/profile/job_details/999",
        )

        class FakeResp:
            def __init__(self, status: int) -> None:
                self.status = status

        class FakeDetailPage:
            def __init__(self) -> None:
                self.url = ""

            async def goto(self, url, wait_until=None, timeout=None):
                self.url = url
                return FakeResp(200)

            async def wait_for_timeout(self, ms):
                return None

            async def content(self):
                return (
                    '<script type="application/ld+json">'
                    '{"@type":"JobPosting","title":"Audio Systems Researcher",'
                    '"url":"https://www.metacareers.com/profile/job_details/999",'
                    '"description":"' + ("Meta audio research role details. " * 15) + '",'
                    '"jobLocation":{"@type":"Place","address":{"addressLocality":"Sunnyvale","addressRegion":"CA","addressCountry":"US"}}}'
                    "</script>"
                )

            async def close(self):
                return None

        class FakeCtx:
            async def add_init_script(self, s):
                return None

            async def new_page(self):
                return FakeDetailPage()

            async def close(self):
                return None

        class FakeB:
            async def new_context(self):
                return FakeCtx()

        def fake_fetch_html(url, settings):
            if "arup" in url:
                return (
                    "<html><body><main>"
                    + ("Deliver architectural acoustics consulting across Europe. " * 10)
                    + "</main></body></html>"
                )
            raise RuntimeError("HTTP 400")

        async def run() -> None:
            scraper = PlaywrightScraper(load_settings())
            scraper._browser = FakeB()
            await scraper._enrich_from_details(
                [http_job, js_job],
                "https://example.com/careers",
                deadline=9999999999.0,
            )

        with patch("scraper.scrapers.playwright_scraper.fetch_html", side_effect=fake_fetch_html):
            asyncio.run(run())

        self.assertGreater(len(http_job.description or ""), 200)
        self.assertIn("architectural acoustics", http_job.description or "")
        self.assertGreater(len(js_job.description or ""), 200)
        self.assertEqual(js_job.location, "Sunnyvale, CA, US")

    def test_playwright_browser_detail_aborts_after_consecutive_blocks(self) -> None:
        from scraper.scrapers.playwright_scraper import PlaywrightScraper

        goto_calls: list[str] = []

        class BlockedPage:
            async def goto(self, url, wait_until=None, timeout=None):
                goto_calls.append(url)
                return SimpleNamespace(status=403)

            async def wait_for_timeout(self, ms):
                return None

            async def content(self):
                return "<html>Blocked</html>"

            async def close(self):
                return None

        class BlockedCtx:
            async def add_init_script(self, s):
                return None

            async def new_page(self):
                return BlockedPage()

            async def close(self):
                return None

        class BlockedB:
            async def new_context(self):
                return BlockedCtx()

        jobs = [
            RawJob(title=f"Audio Role {i}", url=f"https://blocked.example/job/{i}")
            for i in range(10)
        ]

        async def run() -> None:
            scraper = PlaywrightScraper(load_settings())
            scraper._browser = BlockedB()
            await scraper._enrich_via_browser(jobs, deadline=9999999999.0)

        asyncio.run(run())
        self.assertLessEqual(len(goto_calls), 4)
        self.assertTrue(all(job.description is None for job in jobs))

    def test_pagination_repairs_curren_entity_in_next_href(self) -> None:
        from scraper.scrapers.pagination import find_next_page

        html = (
            '<a href="/phf03/ats/careers/v2/searchResults?next&rowFrom=10'
            '&act=null&sortColumn=null&sortOrder=null&currentTime=1796692528349">Next</a>'
        )
        nxt = find_next_page(
            html,
            "https://phf.tbe.taleo.net/phf03/ats/careers/v2/searchResults?org=CALTECH&cws=37",
        )
        self.assertIsNotNone(nxt)
        assert nxt is not None
        self.assertIn("&currentTime=1796692528349", nxt)
        self.assertNotIn("\u00a4", nxt)

    def test_extract_accordion_jobs_accepts_idless_job_details(self) -> None:
        from scraper.scrapers.link_extraction import extract_accordion_jobs

        html = (
            '<ul class="jobs"><li><details class="job">'
            '<summary><span class="jobs__title">'
            "Audio Products Field Applications Engineer</span>"
            '<span class="jobs__location">Shenzhen</span></summary>'
            '<div class="jobs__description">'
            + ("Design piezo-MEMS speakers and acoustic transducers. " * 10)
            + "</div></details></li></ul>"
        )
        jobs = extract_accordion_jobs(html, "https://xmems.com/careers/")
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].title, "Audio Products Field Applications Engineer")
        self.assertEqual(jobs[0].location, "Shenzhen")
        self.assertIn("#", jobs[0].url)

    def test_structural_title_skips_non_job_heading_wrapper(self) -> None:
        from scraper.scrapers.link_extraction import extract_jobs

        html = (
            '<div class="wpb_wrapper">'
            "<h2>Embedded C/C++ Engineer - Advanced Audio Electronics</h2>"
            '<div class="nectar-cta"><h6><span>'
            '<a href="/careers/embedded-c-engineer/">Find out more</a>'
            "</span></h6></div></div>"
        )
        jobs = extract_jobs(html, "https://en.antelopeaudio.com/careers/")
        self.assertEqual(len(jobs), 1)
        self.assertEqual(
            jobs[0].title, "Embedded C/C++ Engineer - Advanced Audio Electronics"
        )


if __name__ == "__main__":
    unittest.main()

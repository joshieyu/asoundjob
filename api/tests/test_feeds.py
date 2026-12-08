from __future__ import annotations

import inspect
import os
import unittest
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from api.config import STALE_AFTER_FAILURES
from api.main import app
from api.routers.feeds import jobs_rss
from scraper.models import Base, Company, Job


def make_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(engine)


def endpoint_defaults() -> dict:
    values = {}
    for name, param in inspect.signature(jobs_rss).parameters.items():
        if name == "db":
            continue
        default = param.default
        if default is inspect.Parameter.empty:
            continue
        values[name] = getattr(default, "default", default)
    return values


def call_rss(session: Session, **overrides):
    params = endpoint_defaults()
    params.update(overrides)
    return jobs_rss(db=session, **params)


def add_company(session: Session, name: str, **kwargs) -> Company:
    defaults = dict(
        slug=name.lower().replace(" ", "-").replace("&", "and"),
        category="Audio Software",
        verified=True,
        careers_url=f"https://{name.lower().replace(' ', '-')}.example/careers",
        source="auto",
        consecutive_failures=0,
    )
    defaults.update(kwargs)
    company = Company(name=name, **defaults)
    session.add(company)
    session.flush()
    return company


def add_job(session: Session, title: str, **kwargs) -> Job:
    defaults = dict(
        description="Build real-time audio systems and low-latency DSP pipelines.",
        url=f"https://example.com/{title.lower().replace(' ', '-')}",
        location="San Francisco, CA",
        country="US",
        remote=False,
        job_type="full-time",
        seniority="mid",
        is_active=True,
        is_audio_related=True,
        source="scraper",
        job_categories=["audio_dsp_embedded"],
        posted_date=date(2026, 12, 1),
    )
    defaults.update(kwargs)
    job = Job(title=title, **defaults)
    session.add(job)
    session.flush()
    return job


class TestJobsRssFeed(unittest.TestCase):
    def setUp(self) -> None:
        self.session = make_session()
        self.dolby = add_company(self.session, "Dolby & Labs")
        self.shure = add_company(self.session, "Shure")
        self.stale = add_company(
            self.session, "Stale Acoustics", consecutive_failures=STALE_AFTER_FAILURES
        )

        self.dsp_job = add_job(
            self.session,
            "Senior DSP & Audio Engineer",
            company_id=self.dolby.id,
            seniority="senior",
            job_type="full-time",
            remote=True,
            country="US",
            location="San Francisco, CA",
            salary_min=150000,
            salary_max=190000,
            salary_currency="USD",
            job_categories=["audio_dsp_embedded", "audio_software"],
            posted_date=date(2026, 12, 5),
            description=(
                "<p>Design <b>spatial audio</b> &amp; low-latency (&lt;5ms) filters "
                "for next-gen headphones.\x07</p><p>Strong C++ skills required.</p>"
            ),
        )
        self.live_job = add_job(
            self.session,
            "FOH Sound Intern",
            company_id=self.shure.id,
            seniority="internship",
            job_type="contract",
            remote=False,
            country="GB",
            location="London, UK",
            salary_min=40000,
            salary_max=50000,
            salary_currency="GBP",
            job_categories=["live_sound_events"],
            posted_date=date(2026, 12, 4),
            description="Support live sound & touring rigs across the UK.",
        )
        self.stale_job = add_job(
            self.session,
            "Hidden Stale Acoustic Role",
            company_id=self.stale.id,
            posted_date=date(2026, 12, 6),
        )
        self.stale_community_job = add_job(
            self.session,
            "Community Mix Engineer",
            company_id=self.stale.id,
            source="community",
            job_categories=["music_production_recording"],
            posted_date=date(2026, 12, 3),
        )
        self.inactive_job = add_job(
            self.session,
            "Closed Audio Role",
            company_id=self.shure.id,
            is_active=False,
            posted_date=date(2026, 12, 6),
        )
        self.unrelated_job = add_job(
            self.session,
            "Corporate Tax Accountant",
            company_id=self.dolby.id,
            is_audio_related=False,
            job_categories=[],
            posted_date=date(2026, 12, 6),
        )

    def tearDown(self) -> None:
        self.session.close()

    def test_valid_rss_structure_headers_and_links(self) -> None:
        with patch.dict(os.environ, {"SITE_URL": "https://asoundjob.com/"}):
            response = call_rss(self.session)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.media_type, "application/rss+xml; charset=utf-8")
        self.assertEqual(
            response.headers["content-type"], "application/rss+xml; charset=utf-8"
        )
        self.assertEqual(response.headers["cache-control"], "public, max-age=900")

        root = ET.fromstring(response.body)
        self.assertEqual(root.tag, "rss")
        self.assertEqual(root.attrib.get("version"), "2.0")

        channel = root.find("channel")
        self.assertIsNotNone(channel)
        assert channel is not None
        self.assertEqual(channel.findtext("title"), "ASoundJob — Audio Industry Jobs")
        self.assertEqual(channel.findtext("link"), "https://asoundjob.com/jobs")
        self.assertEqual(channel.findtext("language"), "en-us")
        self.assertTrue(channel.findtext("description"))
        last_build = channel.findtext("lastBuildDate")
        self.assertIsNotNone(last_build)
        assert last_build is not None
        self.assertIsInstance(parsedate_to_datetime(last_build), datetime)

        items = channel.findall("item")
        item_titles = [item.findtext("title") for item in items]
        self.assertEqual(
            item_titles,
            [
                "Senior DSP & Audio Engineer — Dolby & Labs",
                "FOH Sound Intern — Shure",
                "Community Mix Engineer — Stale Acoustics",
            ],
        )

        first = items[0]
        expected_url = f"https://asoundjob.com/jobs/{self.dsp_job.id}"
        self.assertEqual(first.findtext("link"), expected_url)
        guid = first.find("guid")
        self.assertIsNotNone(guid)
        assert guid is not None
        self.assertEqual(guid.text, expected_url)
        self.assertEqual(guid.attrib.get("isPermaLink"), "true")

        pub_date = first.findtext("pubDate")
        self.assertIsNotNone(pub_date)
        assert pub_date is not None
        parsed_pub = parsedate_to_datetime(pub_date)
        self.assertEqual(parsed_pub, datetime(2026, 12, 5, 0, 0, tzinfo=timezone.utc))

        desc = first.findtext("description") or ""
        self.assertIn("Dolby & Labs", desc)
        self.assertIn("San Francisco, CA (Remote)", desc)
        self.assertIn("$150,000–$190,000", desc)
        self.assertIn("Senior", desc)
        self.assertIn("spatial audio & low-latency (<5ms) filters", desc)
        self.assertNotIn("<p>", desc)
        self.assertNotIn("<b>", desc)
        self.assertNotIn("\x07", desc)

        categories = [el.text for el in first.findall("category")]
        self.assertEqual(
            categories,
            ["Audio DSP & Embedded Firmware", "Audio Software Engineering"],
        )

    def test_hides_stale_inactive_and_unrelated_by_default(self) -> None:
        response = call_rss(self.session)
        root = ET.fromstring(response.body)
        titles = [item.findtext("title") or "" for item in root.findall("./channel/item")]
        joined = " | ".join(titles)
        self.assertNotIn("Hidden Stale Acoustic Role", joined)
        self.assertNotIn("Closed Audio Role", joined)
        self.assertNotIn("Corporate Tax Accountant", joined)
        self.assertIn("Community Mix Engineer", joined)

    def test_include_unrelated_flag_reveals_non_audio_roles(self) -> None:
        response = call_rss(self.session, include_unrelated=True)
        root = ET.fromstring(response.body)
        titles = [item.findtext("title") or "" for item in root.findall("./channel/item")]
        self.assertIn("Corporate Tax Accountant — Dolby & Labs", titles)

    def test_filters_by_category_comma_and_repeated(self) -> None:
        comma_resp = call_rss(
            self.session,
            category=["live_sound_events,music_production_recording"],
        )
        comma_root = ET.fromstring(comma_resp.body)
        comma_titles = {
            item.findtext("title") for item in comma_root.findall("./channel/item")
        }
        self.assertEqual(
            comma_titles,
            {"FOH Sound Intern — Shure", "Community Mix Engineer — Stale Acoustics"},
        )

        repeated_resp = call_rss(
            self.session,
            category=["audio_dsp_embedded", "live_sound_events"],
        )
        repeated_root = ET.fromstring(repeated_resp.body)
        repeated_titles = {
            item.findtext("title") for item in repeated_root.findall("./channel/item")
        }
        self.assertEqual(
            repeated_titles,
            {"Senior DSP & Audio Engineer — Dolby & Labs", "FOH Sound Intern — Shure"},
        )
        channel_title = repeated_root.findtext("./channel/title") or ""
        self.assertIn("Audio DSP & Embedded Firmware", channel_title)
        self.assertIn("Live Sound & Event Production", channel_title)

    def test_filters_by_seniority_remote_country_company_location_salary_and_search(self) -> None:
        resp_remote = call_rss(self.session, remote=True)
        root_remote = ET.fromstring(resp_remote.body)
        self.assertEqual(
            [item.findtext("title") for item in root_remote.findall("./channel/item")],
            ["Senior DSP & Audio Engineer — Dolby & Labs"],
        )

        resp_seniority = call_rss(self.session, seniority=["internship"])
        root_seniority = ET.fromstring(resp_seniority.body)
        self.assertEqual(
            [item.findtext("title") for item in root_seniority.findall("./channel/item")],
            ["FOH Sound Intern — Shure"],
        )

        resp_country = call_rss(self.session, country="GB")
        root_country = ET.fromstring(resp_country.body)
        self.assertEqual(
            [item.findtext("title") for item in root_country.findall("./channel/item")],
            ["FOH Sound Intern — Shure"],
        )

        resp_company = call_rss(self.session, company="shure", location="London")
        root_company = ET.fromstring(resp_company.body)
        self.assertEqual(
            [item.findtext("title") for item in root_company.findall("./channel/item")],
            ["FOH Sound Intern — Shure"],
        )

        resp_salary = call_rss(self.session, salary_min=160000, salary_max=200000)
        root_salary = ET.fromstring(resp_salary.body)
        titles_salary = {
            item.findtext("title") for item in root_salary.findall("./channel/item")
        }
        self.assertIn("Senior DSP & Audio Engineer — Dolby & Labs", titles_salary)
        self.assertNotIn("FOH Sound Intern — Shure", titles_salary)

        resp_search = call_rss(self.session, search="touring")
        root_search = ET.fromstring(resp_search.body)
        self.assertEqual(
            [item.findtext("title") for item in root_search.findall("./channel/item")],
            ["FOH Sound Intern — Shure"],
        )

    def test_limit_caps_items_and_long_description_is_truncated(self) -> None:
        add_job(
            self.session,
            "Long Description Role",
            company_id=self.shure.id,
            posted_date=date(2026, 12, 7),
            description="Acoustic engineering " * 40,
        )
        response = call_rss(self.session, limit=1)
        root = ET.fromstring(response.body)
        items = root.findall("./channel/item")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].findtext("title"), "Long Description Role — Shure")
        desc = items[0].findtext("description") or ""
        snippet = desc.split("\n\n", 1)[1]
        self.assertLessEqual(len(snippet), 300)
        self.assertTrue(snippet.endswith("…"))

    def test_created_at_fallback_when_posted_date_missing(self) -> None:
        created = datetime(2026, 12, 6, 15, 30, 0, tzinfo=timezone.utc)
        add_job(
            self.session,
            "No Posted Date Role",
            company_id=self.shure.id,
            posted_date=None,
            created_at=created,
        )
        response = call_rss(self.session, search="No Posted Date Role")
        root = ET.fromstring(response.body)
        item = root.find("./channel/item")
        self.assertIsNotNone(item)
        assert item is not None
        parsed_pub = parsedate_to_datetime(item.findtext("pubDate") or "")
        self.assertEqual(parsed_pub, created)

    def test_rss_route_registered_before_job_id_route(self) -> None:
        paths = [getattr(route, "path", None) for route in app.routes]
        self.assertIn("/api/jobs/rss", paths)
        self.assertIn("/api/jobs/{job_id}", paths)
        self.assertLess(paths.index("/api/jobs/rss"), paths.index("/api/jobs/{job_id}"))


if __name__ == "__main__":
    unittest.main()

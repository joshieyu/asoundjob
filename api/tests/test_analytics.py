from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from api.routers.analytics import (
    admin_traffic,
    extract_referrer_host,
    is_bot_user_agent,
    make_visitor_hash,
    normalize_path,
    record_pageview,
)
from api.schemas import PageViewRequest
from scraper.models import Base, PageView


def make_request(ip: str = "203.0.113.10", ua: str = "Mozilla/5.0 Chrome/120.0"):
    return SimpleNamespace(
        headers={"user-agent": ua, "x-forwarded-for": ip},
        client=SimpleNamespace(host=ip),
    )


class TestAnalyticsHelpers(unittest.TestCase):
    def test_normalize_path_strips_query_and_ignores_admin(self) -> None:
        self.assertEqual(normalize_path("/jobs?q=dsp&page=2"), "/jobs")
        self.assertEqual(normalize_path("/jobs/"), "/jobs")
        self.assertEqual(normalize_path("/"), "/")
        self.assertIsNone(normalize_path("/admin"))
        self.assertIsNone(normalize_path("/admin/jobs"))
        self.assertIsNone(normalize_path("/api/jobs"))
        self.assertIsNone(normalize_path("relative"))

    def test_extract_referrer_host_strips_self_and_www(self) -> None:
        self.assertEqual(
            extract_referrer_host("https://www.reddit.com/r/DSP/comments/123"),
            "reddit.com",
        )
        self.assertEqual(
            extract_referrer_host("https://discord.com/channels/1/2"),
            "discord.com",
        )
        self.assertIsNone(extract_referrer_host("https://asoundjob.com/jobs"))
        self.assertIsNone(extract_referrer_host("https://www.asoundjob.com/"))
        self.assertIsNone(extract_referrer_host(""))
        self.assertIsNone(extract_referrer_host(None))

    def test_bot_detection_and_daily_hash_rotation(self) -> None:
        self.assertTrue(is_bot_user_agent(""))
        self.assertTrue(is_bot_user_agent("Googlebot/2.1 (+http://www.google.com/bot.html)"))
        self.assertTrue(is_bot_user_agent("curl/8.4.0"))
        self.assertFalse(is_bot_user_agent("Mozilla/5.0 (Macintosh; Intel Mac OS X) Safari/605.1"))

        day1 = datetime(2026, 12, 13, tzinfo=timezone.utc).date()
        day2 = day1 + timedelta(days=1)
        h1 = make_visitor_hash(day1, "198.51.100.5", "Mozilla/5.0")
        h2 = make_visitor_hash(day2, "198.51.100.5", "Mozilla/5.0")
        self.assertEqual(len(h1), 16)
        self.assertNotEqual(h1, h2)


class TestAnalyticsEndpoints(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine)

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()

    def test_record_pageview_filters_bots_and_admin_and_aggregates_traffic(self) -> None:
        bot_req = make_request(ua="Mozilla/5.0 (compatible; Bingbot/2.0)")
        record_pageview(PageViewRequest(path="/jobs"), bot_req, db=self.session)
        admin_req = make_request()
        record_pageview(PageViewRequest(path="/admin"), admin_req, db=self.session)
        self.assertEqual(self.session.execute(select(PageView)).scalars().all(), [])

        req1 = make_request(ip="203.0.113.1")
        req2 = make_request(ip="203.0.113.2")
        record_pageview(
            PageViewRequest(path="/jobs?category=audio_dsp_embedded", referrer="https://discord.com/channels/1"),
            req1,
            db=self.session,
        )
        record_pageview(
            PageViewRequest(path="/jobs/42", referrer="https://asoundjob.com/jobs"),
            req1,
            db=self.session,
        )
        record_pageview(
            PageViewRequest(path="/jobs", referrer="https://www.google.com/search?q=audio+jobs"),
            req2,
            db=self.session,
        )

        yesterday = datetime.now(timezone.utc).date() - timedelta(days=1)
        self.session.add(
            PageView(
                day=yesterday,
                path="/",
                referrer_host="linkedin.com",
                visitor_hash="prevdayvisitor01",
            )
        )
        self.session.commit()

        stats = admin_traffic(days=7, db=self.session, _="admin")
        self.assertEqual(stats.days, 7)
        self.assertEqual(len(stats.daily), 7)
        self.assertEqual(stats.today_views, 3)
        self.assertEqual(stats.today_visitors, 2)
        self.assertEqual(stats.period_views, 4)
        self.assertEqual(stats.period_visitors, 3)
        self.assertEqual(stats.top_pages[0].label, "/jobs")
        self.assertEqual(stats.top_pages[0].views, 2)
        self.assertEqual(stats.top_pages[0].visitors, 2)
        ref_map = {r.label: r.views for r in stats.top_referrers}
        self.assertEqual(ref_map["discord.com"], 1)
        self.assertEqual(ref_map["google.com"], 1)
        self.assertEqual(ref_map["linkedin.com"], 1)
        self.assertEqual(ref_map["Direct"], 1)

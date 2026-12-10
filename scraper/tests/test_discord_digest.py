from __future__ import annotations

import io
import json
import os
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import requests
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from scraper.discord_digest import (
    DISCORD_USERNAME,
    EARLY_CAREER_GROUP,
    INTERNSHIP_GROUP,
    MAX_DISCORD_EMBEDS,
    MAX_EMBED_DESCRIPTION,
    MAX_EMBED_TITLE,
    MAX_TOTAL_EMBED_CHARS,
    OTHER_CATEGORY_GROUP,
    build_discord_payload,
    load_category_names,
    payload_embed_chars,
    query_recent_jobs,
    run_digest,
)
from scraper.models import Base, Company, Job


def make_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(engine)


def add_company(session: Session, name: str, **kwargs) -> Company:
    defaults = dict(
        slug=name.lower().replace(" ", "-"),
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
        description="Audio engineering role.",
        url=f"https://example.com/{title.lower().replace(' ', '-')}",
        location="Boston, MA",
        country="US",
        remote=False,
        seniority="mid",
        is_active=True,
        is_audio_related=True,
        source="scraper",
        job_categories=["audio_dsp_embedded"],
    )
    defaults.update(kwargs)
    job = Job(title=title, **defaults)
    session.add(job)
    session.flush()
    return job


class TestDiscordDigestQueryAndGrouping(unittest.TestCase):
    def setUp(self) -> None:
        self.session = make_session()
        self.now = datetime(2026, 12, 7, 14, 0, 0, tzinfo=timezone.utc)
        self.bose = add_company(self.session, "Bose")
        self.stale = add_company(self.session, "Broken Audio Co", consecutive_failures=3)

        self.recent_intern = add_job(
            self.session,
            "Acoustic Research Intern",
            company_id=self.bose.id,
            seniority="internship",
            remote=True,
            salary_min=65000,
            salary_max=75000,
            salary_currency="USD",
            job_categories=["audio_research"],
            created_at=self.now - timedelta(hours=2),
        )
        self.recent_entry = add_job(
            self.session,
            "Junior DSP Engineer",
            company_id=self.bose.id,
            seniority="entry",
            job_categories=["audio_dsp_embedded"],
            created_at=self.now - timedelta(hours=3),
        )
        self.recent_senior = add_job(
            self.session,
            "Senior Embedded Audio Engineer",
            company_id=self.bose.id,
            seniority="senior",
            job_categories=["audio_dsp_embedded"],
            created_at=self.now - timedelta(hours=1),
        )
        self.recent_uncat = add_job(
            self.session,
            "Audio Generalist",
            company_id=self.bose.id,
            seniority="mid",
            job_categories=[],
            created_at=self.now - timedelta(hours=4),
        )
        self.old_job = add_job(
            self.session,
            "Old DSP Engineer",
            company_id=self.bose.id,
            seniority="senior",
            created_at=self.now - timedelta(hours=30),
        )
        self.inactive_job = add_job(
            self.session,
            "Inactive Audio Engineer",
            company_id=self.bose.id,
            is_active=False,
            created_at=self.now - timedelta(hours=1),
        )
        self.unrelated_job = add_job(
            self.session,
            "Facilities Manager",
            company_id=self.bose.id,
            is_audio_related=False,
            created_at=self.now - timedelta(hours=1),
        )
        self.stale_job = add_job(
            self.session,
            "Hidden Stale Audio Job",
            company_id=self.stale.id,
            created_at=self.now - timedelta(hours=1),
        )
        self.stale_community = add_job(
            self.session,
            "Community Live Sound Tech",
            company_id=self.stale.id,
            source="community",
            job_categories=["live_sound_events"],
            created_at=self.now - timedelta(hours=5),
        )
        self.stale_override = add_job(
            self.session,
            "Pinned Override Role",
            company_id=self.stale.id,
            is_active_override=True,
            job_categories=["audio_software"],
            created_at=self.now - timedelta(hours=6),
        )

    def tearDown(self) -> None:
        self.session.close()

    def test_query_window_and_listable_filtering(self) -> None:
        jobs = query_recent_jobs(self.session, hours=24, now=self.now)
        titles = {job.title for job in jobs}
        self.assertEqual(
            titles,
            {
                "Acoustic Research Intern",
                "Junior DSP Engineer",
                "Senior Embedded Audio Engineer",
                "Audio Generalist",
                "Community Live Sound Tech",
                "Pinned Override Role",
            },
        )
        self.assertNotIn("Old DSP Engineer", titles)
        self.assertNotIn("Inactive Audio Engineer", titles)
        self.assertNotIn("Facilities Manager", titles)
        self.assertNotIn("Hidden Stale Audio Job", titles)

    def test_early_career_only_filter(self) -> None:
        jobs = query_recent_jobs(
            self.session, hours=24, early_career_only=True, now=self.now
        )
        titles = [job.title for job in jobs]
        self.assertEqual(titles, ["Acoustic Research Intern", "Junior DSP Engineer"])

    def test_sqlite_server_default_created_at_included(self) -> None:
        fresh = add_job(self.session, "Server Default Timestamp Job", company_id=self.bose.id)
        jobs = query_recent_jobs(self.session, hours=24)
        self.assertIn(fresh.id, {job.id for job in jobs})

    def test_grouping_puts_early_career_first_and_uses_category_labels(self) -> None:
        jobs = query_recent_jobs(self.session, hours=24, now=self.now)
        category_names = load_category_names()
        payload = build_discord_payload(
            jobs,
            category_names=category_names,
            hours=24,
            max_jobs=20,
            base_url="https://asoundjob.com",
        )

        self.assertEqual(payload["username"], DISCORD_USERNAME)
        embeds = payload["embeds"]
        self.assertGreaterEqual(len(embeds), 4)
        self.assertTrue(embeds[0]["title"].startswith(INTERNSHIP_GROUP))
        self.assertIn("Acoustic Research Intern", embeds[0]["description"])
        self.assertIn(
            f"https://asoundjob.com/jobs/{self.recent_intern.id}",
            embeds[0]["description"],
        )
        self.assertIn("Bose", embeds[0]["description"])
        self.assertIn("Boston, MA (Remote)", embeds[0]["description"])
        self.assertIn("$65,000–$75,000", embeds[0]["description"])
        self.assertTrue(embeds[1]["title"].startswith(EARLY_CAREER_GROUP))
        self.assertIn("Junior DSP Engineer", embeds[1]["description"])

        embed_titles = [embed["title"] for embed in embeds]
        self.assertTrue(
            any("Audio DSP & Embedded Firmware" in title for title in embed_titles)
        )
        self.assertTrue(embed_titles[-1].startswith(OTHER_CATEGORY_GROUP))
        self.assertIn("https://asoundjob.com/jobs", embeds[-1]["footer"]["text"])

    def test_max_jobs_prioritizes_early_career_and_reports_total(self) -> None:
        jobs = query_recent_jobs(self.session, hours=24, now=self.now)
        payload = build_discord_payload(
            jobs,
            category_names=load_category_names(),
            hours=24,
            max_jobs=3,
            base_url="https://asoundjob.com",
        )
        embeds = payload["embeds"]
        self.assertTrue(embeds[0]["title"].startswith(INTERNSHIP_GROUP))
        self.assertIn("Acoustic Research Intern", embeds[0]["description"])
        self.assertTrue(embeds[1]["title"].startswith(EARLY_CAREER_GROUP))
        self.assertIn("Junior DSP Engineer", embeds[1]["description"])
        self.assertIn("Showing 3 of 6", embeds[-1]["footer"]["text"])

    def test_excludes_audiology_and_merges_sales_and_business(self) -> None:
        company_id = self.recent_intern.company_id
        audio_only = Job(
            company_id=company_id,
            title="Clinical Audiologist",
            url="https://example.com/audiologist",
            external_id="aud-1",
            seniority="mid",
            job_categories=["audiology_hearing"],
            is_audio_related=True,
            is_active=True,
            created_at=self.now - timedelta(hours=1),
        )
        sales_job = Job(
            company_id=company_id,
            title="Pro Audio Account Executive",
            url="https://example.com/sales-1",
            external_id="sales-1",
            seniority="mid",
            job_categories=["sales_marketing_cs"],
            is_audio_related=True,
            is_active=True,
            created_at=self.now - timedelta(hours=1),
        )
        biz_job = Job(
            company_id=company_id,
            title="Audio Supply Chain Manager",
            url="https://example.com/biz-1",
            external_id="biz-1",
            seniority="mid",
            job_categories=["business_operations"],
            is_audio_related=True,
            is_active=True,
            created_at=self.now - timedelta(hours=1),
        )
        sys_job = Job(
            company_id=company_id,
            title="Audio Systems Architect",
            url="https://example.com/sys-1",
            external_id="sys-1",
            seniority="mid",
            job_categories=["audio_systems"],
            is_audio_related=True,
            is_active=True,
            created_at=self.now - timedelta(hours=1),
        )
        trans_job = Job(
            company_id=company_id,
            title="Loudspeaker Transducer Engineer",
            url="https://example.com/trans-1",
            external_id="trans-1",
            seniority="mid",
            job_categories=["transducers"],
            is_audio_related=True,
            is_active=True,
            created_at=self.now - timedelta(hours=1),
        )
        self.session.add_all([audio_only, sales_job, biz_job, sys_job, trans_job])
        self.session.commit()

        jobs = query_recent_jobs(self.session, hours=24, now=self.now)
        payload = build_discord_payload(
            jobs,
            category_names=load_category_names(),
            hours=24,
            max_jobs=20,
            base_url="https://asoundjob.com",
        )
        all_text = "\n".join(e["title"] + "\n" + e["description"] for e in payload["embeds"])
        self.assertNotIn("Clinical Audiologist", all_text)
        self.assertNotIn("Audiology", all_text)
        self.assertNotIn("Transducer Engineering", all_text)
        merged = [
            e
            for e in payload["embeds"]
            if e["title"].startswith("Sales, Marketing & Business")
        ]
        self.assertEqual(len(merged), 1)
        self.assertIn("Pro Audio Account Executive", merged[0]["description"])
        self.assertIn("Audio Supply Chain Manager", merged[0]["description"])
        audio_sys = [
            e for e in payload["embeds"] if e["title"].startswith("Audio Systems")
        ]
        self.assertEqual(len(audio_sys), 1)
        self.assertIn("Audio Systems Architect", audio_sys[0]["description"])
        self.assertIn("Loudspeaker Transducer Engineer", audio_sys[0]["description"])

    def test_category_priority_and_round_robin_selection(self) -> None:
        company_id = self.recent_intern.company_id
        extra: list[Job] = []
        for idx in range(5):
            extra.append(
                Job(
                    company_id=company_id,
                    title=f"AI Voice Model Engineer {idx}",
                    url=f"https://example.com/aiml-{idx}",
                    external_id=f"aiml-{idx}",
                    seniority="mid",
                    job_categories=["audio_aiml"],
                    is_audio_related=True,
                    is_active=True,
                    created_at=self.now - timedelta(minutes=10 + idx),
                )
            )
        extra.append(
            Job(
                company_id=company_id,
                title="Electroacoustic Systems Engineer",
                url="https://example.com/multi-sys",
                external_id="multi-sys",
                seniority="senior",
                job_categories=["audio_dsp_embedded", "audio_systems", "transducers"],
                is_audio_related=True,
                is_active=True,
                created_at=self.now - timedelta(hours=12),
            )
        )
        self.session.add_all(extra)
        self.session.commit()

        jobs = query_recent_jobs(self.session, hours=24, now=self.now)
        payload = build_discord_payload(
            jobs,
            category_names=load_category_names(),
            hours=24,
            max_jobs=6,
            base_url="https://asoundjob.com",
        )
        audio_sys = [
            e for e in payload["embeds"] if e["title"].startswith("Audio Systems")
        ]
        self.assertEqual(len(audio_sys), 1)
        self.assertIn("Electroacoustic Systems Engineer", audio_sys[0]["description"])


class TestDiscordPayloadLimits(unittest.TestCase):
    def setUp(self) -> None:
        self.session = make_session()
        self.company = add_company(
            self.session,
            "Ultra Long International Electroacoustic Engineering Corporation",
        )
        self.now = datetime(2026, 12, 7, 14, 0, 0, tzinfo=timezone.utc)
        self.category_names = load_category_names()
        category_ids = list(self.category_names.keys())[:15]
        for idx in range(90):
            cat_id = category_ids[idx % len(category_ids)]
            seniority = "internship" if idx < 5 else "senior"
            add_job(
                self.session,
                f"[Lead] Audio DSP & Acoustics Role #{idx} " + ("Engineering " * 15),
                company_id=self.company.id,
                seniority=seniority,
                location="San Francisco, CA / London / Berlin / Tokyo " * 3,
                remote=True,
                salary_min=120000,
                salary_max=180000,
                salary_currency="USD",
                job_categories=[cat_id],
                created_at=self.now - timedelta(minutes=idx + 1),
            )

    def tearDown(self) -> None:
        self.session.close()

    def test_payload_strictly_respects_discord_limits(self) -> None:
        jobs = query_recent_jobs(self.session, hours=24, now=self.now)
        payload = build_discord_payload(
            jobs,
            category_names=self.category_names,
            hours=24,
            max_jobs=90,
            base_url="https://asoundjob.com",
        )
        embeds = payload["embeds"]
        self.assertGreater(len(embeds), 0)
        self.assertLessEqual(len(embeds), MAX_DISCORD_EMBEDS)
        for embed in embeds:
            self.assertLessEqual(len(embed["title"]), MAX_EMBED_TITLE)
            self.assertLessEqual(len(embed["description"]), MAX_EMBED_DESCRIPTION)
        self.assertLessEqual(payload_embed_chars(embeds), MAX_TOTAL_EMBED_CHARS)


class TestDiscordDigestExecution(unittest.TestCase):
    def setUp(self) -> None:
        self.session = make_session()
        self.now = datetime(2026, 12, 7, 14, 0, 0, tzinfo=timezone.utc)
        self.company = add_company(self.session, "Sennheiser")

    def tearDown(self) -> None:
        self.session.close()

    @patch("scraper.discord_digest.requests.post")
    def test_dry_run_prints_json_without_http(self, mock_post: MagicMock) -> None:
        add_job(
            self.session,
            "Transducer Intern",
            company_id=self.company.id,
            seniority="internship",
            created_at=self.now - timedelta(hours=1),
        )
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = run_digest(
                self.session,
                hours=24,
                dry_run=True,
                now=self.now,
                base_url="https://asoundjob.com",
            )
        self.assertEqual(code, 0)
        mock_post.assert_not_called()
        parsed = json.loads(buf.getvalue())
        self.assertEqual(parsed["username"], DISCORD_USERNAME)
        self.assertEqual(len(parsed["embeds"]), 1)
        self.assertIn("Transducer Intern", parsed["embeds"][0]["description"])

    @patch("scraper.discord_digest.requests.post")
    def test_empty_window_exits_cleanly_without_posting(self, mock_post: MagicMock) -> None:
        add_job(
            self.session,
            "Ancient Audio Role",
            company_id=self.company.id,
            created_at=self.now - timedelta(hours=72),
        )
        code = run_digest(
            self.session,
            hours=24,
            dry_run=False,
            webhook_url="https://discord.com/api/webhooks/123/abc",
            now=self.now,
        )
        self.assertEqual(code, 0)
        mock_post.assert_not_called()

    @patch("scraper.discord_digest.requests.post")
    def test_missing_webhook_url_exits_cleanly_without_posting(
        self, mock_post: MagicMock
    ) -> None:
        add_job(
            self.session,
            "Firmware Audio Engineer",
            company_id=self.company.id,
            created_at=self.now - timedelta(hours=1),
        )
        with patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": ""}, clear=False):
            code = run_digest(self.session, hours=24, dry_run=False, now=self.now)
        self.assertEqual(code, 0)
        mock_post.assert_not_called()

    @patch("scraper.discord_digest.requests.post")
    def test_posts_payload_to_webhook_and_raises_on_error(
        self, mock_post: MagicMock
    ) -> None:
        job = add_job(
            self.session,
            "Spatial Audio Engineer",
            company_id=self.company.id,
            job_categories=["audio_software"],
            created_at=self.now - timedelta(hours=1),
        )
        ok_resp = MagicMock()
        ok_resp.raise_for_status.return_value = None
        mock_post.return_value = ok_resp

        webhook = "https://discord.com/api/webhooks/123/secret"
        code = run_digest(
            self.session,
            hours=24,
            dry_run=False,
            webhook_url=webhook,
            now=self.now,
            base_url="https://asoundjob.com",
        )
        self.assertEqual(code, 0)
        mock_post.assert_called_once()
        args, kwargs = mock_post.call_args
        self.assertEqual(args[0], webhook)
        self.assertEqual(kwargs["timeout"], 15)
        self.assertEqual(kwargs["json"]["username"], DISCORD_USERNAME)
        self.assertIn(
            f"https://asoundjob.com/jobs/{job.id}",
            kwargs["json"]["embeds"][0]["description"],
        )

        fail_resp = MagicMock()
        fail_resp.raise_for_status.side_effect = requests.HTTPError("400 Bad Request")
        mock_post.return_value = fail_resp
        with self.assertRaises(requests.HTTPError):
            run_digest(
                self.session,
                hours=24,
                dry_run=False,
                webhook_url=webhook,
                now=self.now,
            )


if __name__ == "__main__":
    unittest.main()

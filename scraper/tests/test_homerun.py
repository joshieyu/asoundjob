from __future__ import annotations

import unittest
from datetime import date

from scraper.models import Company
from scraper.scrapers.ats.homerun import homerun_slug, parse_feed
from scraper.scrapers.base import ScrapeError

FEED = """<?xml version="1.0" encoding="UTF-8" ?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title type="text">Gradium</title>
  <id>https://gradium.homerun.co/</id>
  <entry>
    <title type="text">General applications</title>
    <link rel="alternate" type="text/html" href="https://gradium.homerun.co/general-applications/apply"></link>
    <id>job_general</id>
    <updated>2026-02-20 15:45:17</updated>
  </entry>
  <entry>
    <title type="text">Research Internship</title>
    <link rel="alternate" type="text/html" href="https://gradium.homerun.co/research-internship-w-m"></link>
    <id>job_5pNLVpibqVByhGryKir3</id>
    <summary type="html"><![CDATA[Short summary.]]></summary>
    <description type="html"><![CDATA[<p>Work on speech synthesis research.</p>]]></description>
    <location><name>Paris</name></location>
    <type><name>Internship</name></type>
    <updated>2026-10-28 10:43:17</updated>
  </entry>
</feed>
"""


def company(url: str) -> Company:
    return Company(id=1, name="Gradium", slug="gradium", careers_url=url)


class HomerunTest(unittest.TestCase):
    def test_parses_entries_and_skips_general_applications(self) -> None:
        jobs = parse_feed(FEED)
        self.assertEqual(len(jobs), 1)
        job = jobs[0]
        self.assertEqual(job.title, "Research Internship")
        self.assertEqual(job.url, "https://gradium.homerun.co/research-internship-w-m")
        self.assertEqual(job.external_id, "job_5pNLVpibqVByhGryKir3")
        self.assertEqual(job.location, "Paris")
        self.assertEqual(job.job_type, "Internship")
        self.assertEqual(job.posted_date, date(2026, 10, 28))
        self.assertIn("speech synthesis", job.description or "")

    def test_slug_from_board_url(self) -> None:
        self.assertEqual(homerun_slug(company("https://gradium.homerun.co/")), "gradium")
        self.assertIsNone(homerun_slug(company("https://gradium.ai/about/careers")))

    def test_rejects_entity_declarations(self) -> None:
        with self.assertRaises(ScrapeError):
            parse_feed('<!DOCTYPE x [<!ENTITY a "b">]><feed/>')


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import unittest
from datetime import date, datetime

from scraper.deduplicator import reconcile_company_jobs
from scraper.models import Job
from scraper.normalizer import NormalizedJob
from tests.test_deduplicator import make_company, make_session

URL = "https://careers.example.com/us/en/job/R29013/audio-engineer"


def posting(posted: date) -> NormalizedJob:
    return NormalizedJob(title="Audio Engineer", url=URL, external_id="R29013", posted_date=posted)


class SettledPostedDateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.session = make_session()
        self.company = make_company(self.session)
        reconcile_company_jobs(
            self.session, self.company, [posting(date(2026, 11, 23))], trust_empty=False
        )
        self.session.flush()
        self.row = self.session.query(Job).one()
        self.row.created_at = datetime(2026, 11, 24, 17, 17)
        self.session.flush()

    def tearDown(self) -> None:
        self.session.rollback()
        self.session.close()

    def rescrape(self, posted: date) -> date | None:
        reconcile_company_jobs(self.session, self.company, [posting(posted)], trust_empty=False)
        self.session.flush()
        return self.session.query(Job).one().posted_date

    def test_a_date_stamped_after_first_sighting_does_not_make_the_job_new(self) -> None:
        self.assertEqual(self.rescrape(date(2026, 12, 6)), date(2026, 11, 23))

    def test_an_earlier_real_date_still_replaces_the_stored_one(self) -> None:
        self.assertEqual(self.rescrape(date(2026, 8, 6)), date(2026, 8, 6))

    def test_a_late_date_with_no_earlier_one_falls_back_to_first_sighting(self) -> None:
        self.row.posted_date = None
        self.session.flush()
        self.assertEqual(self.rescrape(date(2026, 12, 6)), date(2026, 11, 24))


if __name__ == "__main__":
    unittest.main()

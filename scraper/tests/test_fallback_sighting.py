from __future__ import annotations

import unittest

from scraper.deduplicator import loose_url_identity, reconcile_company_jobs
from scraper.models import Job
from scraper.normalizer import NormalizedJob
from tests.test_deduplicator import make_company, make_session

WD = "https://stryker.wd1.myworkdayjobs.com"
ATS_URL = f"{WD}/StrykerCareers/job/Bengaluru-India/Staff-DSP-Engineer_R574476"
LINK_URL = f"{WD}/en-US/StrykerCareers/job/Bengaluru-India/Staff-DSP-Engineer_R574476?q=acoustic"


class FallbackSightingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.session = make_session()
        self.company = make_company(self.session)
        reconcile_company_jobs(
            self.session,
            self.company,
            [
                NormalizedJob(
                    title="Staff DSP Engineer",
                    url=ATS_URL,
                    external_id="R574476",
                    location="Bengaluru, India",
                    description="Full description",
                )
            ],
            trust_empty=True,
        )
        self.session.flush()

    def tearDown(self) -> None:
        self.session.close()

    def test_locale_and_query_do_not_change_identity(self) -> None:
        self.assertEqual(loose_url_identity(ATS_URL), loose_url_identity(LINK_URL))

    def test_link_sighting_keeps_the_ats_row(self) -> None:
        stats = reconcile_company_jobs(
            self.session,
            self.company,
            [NormalizedJob(title="Staff DSP Engineer", url=LINK_URL)],
            trust_empty=False,
            allow_deactivation=False,
        )
        self.session.flush()
        rows = self.session.query(Job).all()
        self.assertEqual(stats.inserted, 0)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].url, ATS_URL)
        self.assertEqual(rows[0].location, "Bengaluru, India")
        self.assertEqual(rows[0].description, "Full description")

    def test_link_sighting_counts_as_seen(self) -> None:
        stats = reconcile_company_jobs(
            self.session,
            self.company,
            [NormalizedJob(title="Staff DSP Engineer", url=LINK_URL)],
            trust_empty=True,
        )
        self.session.flush()
        self.assertEqual(stats.deactivated, 0)
        self.assertTrue(self.session.query(Job).one().is_active)

    def test_different_job_is_still_inserted(self) -> None:
        other = f"{WD}/en-US/StrykerCareers/job/San-Jose/Acoustic-Engineer_R575511"
        stats = reconcile_company_jobs(
            self.session,
            self.company,
            [NormalizedJob(title="Acoustic Engineer", url=other)],
            trust_empty=False,
            allow_deactivation=False,
        )
        self.assertEqual(stats.inserted, 1)


class RepeatedListingTest(unittest.TestCase):
    def test_same_job_twice_in_one_fetch_inserts_once(self) -> None:
        session = make_session()
        company = make_company(session)
        job = NormalizedJob(
            title="Assistant", url="https://ats.example.com/jobs/1", external_id="1"
        )
        stats = reconcile_company_jobs(session, company, [job, job], trust_empty=True)
        session.flush()
        self.assertEqual(stats.inserted, 1)
        self.assertEqual(session.query(Job).count(), 1)
        session.close()


if __name__ == "__main__":
    unittest.main()

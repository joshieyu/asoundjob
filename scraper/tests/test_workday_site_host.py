from __future__ import annotations

import unittest
from types import SimpleNamespace

from scraper.scrapers.ats.workday import (
    WorkdayScraper,
    _build_base,
    _parse_list_item,
)

SITE_URL = "https://wd1.myworkdaysite.com/en-US/recruiting/imeg/Imeg_Careers?q=acoustic"


class WorkdaySiteHostTest(unittest.TestCase):
    def test_site_host_url_is_a_workday_board(self) -> None:
        scraper = WorkdayScraper.__new__(WorkdayScraper)
        company = SimpleNamespace(careers_url=SITE_URL)
        self.assertTrue(scraper.can_handle(company))
        self.assertEqual(WorkdayScraper.extract_slug(SITE_URL), "imeg.wd1/Imeg_Careers")

    def test_site_host_api_base_and_job_url(self) -> None:
        base = _build_base(SITE_URL, "imeg.wd1")
        self.assertEqual(base, "https://wd1.myworkdaysite.com")
        job = _parse_list_item(
            {"title": "Acoustic Consultant Intern", "externalPath": "/job/Indianapolis-IN/X_R-1"},
            base,
            "Imeg_Careers",
            "imeg",
        )
        assert job is not None
        self.assertEqual(
            job.url,
            "https://wd1.myworkdaysite.com/recruiting/imeg/Imeg_Careers/job/Indianapolis-IN/X_R-1",
        )

    def test_jobs_host_job_url_is_unchanged(self) -> None:
        url = "https://acme.wd5.myworkdayjobs.com/Careers?q=audio"
        base = _build_base(url, "acme.wd5")
        job = _parse_list_item(
            {"title": "Audio Engineer", "externalPath": "/job/X_R-2"}, base, "Careers", "acme"
        )
        assert job is not None
        self.assertEqual(job.url, "https://acme.wd5.myworkdayjobs.com/Careers/job/X_R-2")


if __name__ == "__main__":
    unittest.main()

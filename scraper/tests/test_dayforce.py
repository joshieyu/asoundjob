from __future__ import annotations

import unittest

from scraper.scrapers.ats.dayforce import board_parts, posting_location, to_job


class DayforceTest(unittest.TestCase):
    def test_board_parts_from_portal_and_job_urls(self) -> None:
        self.assertEqual(
            board_parts("https://jobs.dayforcehcm.com/en-US/crestron/candidateportal"),
            ("crestron", "candidateportal", "en-US"),
        )
        self.assertEqual(
            board_parts(
                "https://jobs.dayforcehcm.com/en-US/crestron/candidateportal/jobs/4770?src=x"
            ),
            ("crestron", "candidateportal", "en-US"),
        )
        self.assertIsNone(board_parts("https://careers.crestron.com/"))

    def test_posting_becomes_job(self) -> None:
        job = to_job(
            {
                "jobPostingId": 4770,
                "jobTitle": " DSP  Engineer ",
                "jobDescription": "<p>Design audio&nbsp;DSP</p>\n<ul><li>C++</li></ul>",
                "postingStartTimestampUTC": "2026-10-27T05:00:00+00:00",
                "hasVirtualLocation": False,
                "postingLocations": [
                    {"cityName": "Rockleigh", "stateCode": "NJ", "isoCountryCode": "US"},
                    {"cityName": "Plano", "stateCode": "TX", "isoCountryCode": "US"},
                ],
            },
            "crestron",
            "candidateportal",
            "en-US",
        )
        assert job is not None
        self.assertEqual(job.title, "DSP Engineer")
        self.assertEqual(
            job.url, "https://jobs.dayforcehcm.com/en-US/crestron/candidateportal/jobs/4770"
        )
        self.assertEqual(job.external_id, "4770")
        self.assertEqual(job.location, "Rockleigh, NJ, US; Plano, TX, US")
        self.assertEqual(job.description, "Design audio DSP\nC++")
        self.assertEqual(str(job.posted_date), "2026-10-27")

    def test_posting_without_id_is_skipped(self) -> None:
        self.assertIsNone(to_job({"jobTitle": "DSP Engineer"}, "c", "b", "en-US"))
        self.assertIsNone(posting_location(None))


if __name__ == "__main__":
    unittest.main()

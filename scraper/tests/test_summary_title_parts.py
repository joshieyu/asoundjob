from __future__ import annotations

import unittest

from scraper.scrapers.link_extraction import extract_accordion_jobs

PAGE = """
<html><body><main>
<details class="ikcareers__job" id="job-job-firmware-engineer-it">
<summary class="ikcareers__job-summary">
<span class="ikcareers__job-title">Firmware Engineer</span>
<span class="ikcareers__job-city">Modena, Italy</span>
<span aria-hidden="true" class="ikcareers__job-chevron"></span>
</summary>
<div class="ikcareers__job-body"><p>We are looking for a full time Firmware Engineer to join
our team building embedded audio products.</p></div>
</details>
</main></body></html>
"""


class SummaryTitlePartsTest(unittest.TestCase):
    def test_title_and_city_come_from_their_own_spans(self) -> None:
        jobs = extract_accordion_jobs(PAGE, "https://ikmultimedia.com/en-us/pages/careers")
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].title, "Firmware Engineer")
        self.assertEqual(jobs[0].location, "Modena, Italy")


if __name__ == "__main__":
    unittest.main()

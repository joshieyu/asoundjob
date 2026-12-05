from __future__ import annotations

import unittest

from scraper.scrapers.link_extraction import extract_job_links

HTML = """<html><body><ul>
<li><a href="/job/harrisburg/acoustics-noise-consultant/37184/98789471360">
<h2>Acoustics/Noise Consultant</h2>
<span class="results-facet job-location">Harrisburg, Dauphin County, PA</span>
<span class="results-facet">2542</span>
</a></li>
<li><a href="/job/harrisburg/civil-engineer/37184/103077870224" data-job-id="103077870224">
<h2>Civil Engineer</h2>
<span class="results-facet job-location">Harrisburg, Dauphin County, PA</span>
</a></li>
</ul></body></html>"""


class TerraconTitlesTest(unittest.TestCase):
    def test_heading_is_the_title(self) -> None:
        jobs = extract_job_links(HTML, "https://careers.terracon.com/search-jobs/acoustic")
        titles = sorted(job.title for job in jobs)
        self.assertEqual(titles, ["Acoustics/Noise Consultant", "Civil Engineer"])


if __name__ == "__main__":
    unittest.main()

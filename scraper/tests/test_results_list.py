from __future__ import annotations

import unittest
from datetime import date

from scraper.scrapers.ats.results_list import (
    is_results_list_url,
    job_posting,
    page_url,
    parse_posted,
    parse_results,
)

JOBS_HTML = """<ol class="job-listings">
<li class="job-item" data-record-key="3f9d506e-daad-423f-aae1-90068a90148b">
<h3 class="job-title">Applied Acoustics Postdoc</h3>
<dl class="job-details">
<div class="job-detail city-state-column"><dt>City, State</dt>
<dd><span>Los Alamos, NM</span></dd></div>
</dl>
<a href="/search/jobdetails/applied-acoustics-postdoc/3f9d506e-daad-423f-aae1-90068a90148b"
class="view-details-link">View Details &amp; Apply</a>
</li></ol>"""

PAGINATION = """<ul class="pagination">
<li><a class="page-link" href="#" data-page="1">Previous</a></li>
<li><a class="page-link" href="https://lanl.jobs/search/searchresultslist?keyword=acoustic&amp;page=2"
data-page="2">Next</a></li></ul>"""


class ResultsListTest(unittest.TestCase):
    def test_parses_jobs_and_next_page(self) -> None:
        payload = {"jobsHtml": JOBS_HTML, "paginationHtml": PAGINATION, "hasResults": True}
        jobs, has_more = parse_results(payload, "https://lanl.jobs")
        self.assertTrue(has_more)
        self.assertEqual(len(jobs), 1)
        job = jobs[0]
        self.assertEqual(job.title, "Applied Acoustics Postdoc")
        self.assertEqual(job.location, "Los Alamos, NM")
        self.assertEqual(job.external_id, "3f9d506e-daad-423f-aae1-90068a90148b")
        self.assertTrue(job.url.startswith("https://lanl.jobs/search/jobdetails/"))

    def test_no_results(self) -> None:
        self.assertEqual(parse_results({"hasResults": False}, "https://lanl.jobs"), ([], False))

    def test_url_helpers(self) -> None:
        self.assertTrue(
            is_results_list_url("https://lanl.jobs/search/searchresultslist?keyword=acoustic")
        )
        self.assertFalse(is_results_list_url("https://lanl.jobs/search-jobs?keyword=acoustic"))
        self.assertEqual(
            page_url("https://lanl.jobs", "acoustic", 2),
            "https://lanl.jobs/search/searchresultslist?keyword=acoustic&page=2",
        )

    def test_detail_posting(self) -> None:
        html = (
            '<script type="application/ld&#x2B;json">{"@context":"http://schema.org",'
            '"@type":"JobPosting","datePosted":"10/19/2026","description":"<b>Do</b>"}'
            "</script>"
        )
        posting = job_posting(html)
        self.assertIsNotNone(posting)
        assert posting is not None
        self.assertEqual(parse_posted(posting["datePosted"]), date(2026, 10, 19))
        self.assertEqual(parse_posted("2026-10-19"), date(2026, 10, 19))
        self.assertIsNone(parse_posted("soon"))


if __name__ == "__main__":
    unittest.main()

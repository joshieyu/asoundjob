from __future__ import annotations

import unittest

from scraper.scrapers.link_extraction import extract_job_links

JOBVITE_LIST = """
<h3 class="h2">Information Technology</h3>
<table class="jv-job-list"><tbody>
<tr><td class="jv-job-list-name">
<a href="/jacksonfamilywines/job/oxRJAfwr">Audio Visual System Engineer</a>
</td><td class="jv-job-list-location">Santa Rosa, California</td></tr>
<tr><td class="jv-job-list-name">
<a href="/jacksonfamilywines/job/oqs6Afwi">Wine Order Admin Specialist</a>
</td><td class="jv-job-list-location">Santa Rosa, California</td></tr>
</tbody></table>
<a href="/jacksonfamilywines/jobs">All jobs</a>
"""


class JobviteLinkTest(unittest.TestCase):
    def test_letter_only_job_ids_are_jobs(self) -> None:
        jobs = extract_job_links(JOBVITE_LIST, "https://jobs.jobvite.com/jacksonfamilywines")
        titles = sorted(job.title for job in jobs)
        self.assertEqual(
            titles, ["Audio Visual System Engineer", "Wine Order Admin Specialist"]
        )


if __name__ == "__main__":
    unittest.main()

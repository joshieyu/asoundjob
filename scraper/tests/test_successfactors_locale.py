from __future__ import annotations

import unittest

from scraper.scrapers.ats.successfactors import page_locale


class SuccessFactorsLocaleTest(unittest.TestCase):
    def test_reads_locale_from_page_links(self) -> None:
        html = (
            '<a href="https://careers.singaporetech.edu.sg/services/rss/job/'
            '?locale=en_GB&amp;keywords=(acoustic)">RSS</a>'
        )
        self.assertEqual(page_locale(html), "en_GB")

    def test_defaults_to_us_english(self) -> None:
        self.assertEqual(page_locale("<html></html>"), "en_US")


if __name__ == "__main__":
    unittest.main()

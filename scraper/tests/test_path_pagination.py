from __future__ import annotations

import unittest

from scraper.scrapers.pagination import find_next_page

NAV = """<div class="pagination">&nbsp;<strong>{current}</strong>&nbsp;
<a href="https://vacancies.burohappold.com/jobs/search/-1/{nxt}">
<span class="sr-only">Page number</span>{nxt}</a>&nbsp;
<a href="https://vacancies.burohappold.com/jobs/search/-1/{nxt}">
<span class="sr-only">Next results page</span>&gt;</a>
<a href="https://vacancies.burohappold.com/about/2">About</a></div>"""


class PathPaginationTest(unittest.TestCase):
    def test_follows_from_listing_root(self) -> None:
        html = NAV.format(current=1, nxt=2)
        self.assertEqual(
            find_next_page(html, "https://vacancies.burohappold.com/jobs/"),
            "https://vacancies.burohappold.com/jobs/search/-1/2",
        )

    def test_follows_sibling_page_numbers(self) -> None:
        html = NAV.format(current=2, nxt=3)
        self.assertEqual(
            find_next_page(html, "https://vacancies.burohappold.com/jobs/search/-1/2"),
            "https://vacancies.burohappold.com/jobs/search/-1/3",
        )

    def test_ignores_unrelated_numbered_paths(self) -> None:
        html = '<a href="https://vacancies.burohappold.com/about/2">Next page</a>'
        self.assertIsNone(
            find_next_page(html, "https://vacancies.burohappold.com/jobs/search/-1/2")
        )


if __name__ == "__main__":
    unittest.main()

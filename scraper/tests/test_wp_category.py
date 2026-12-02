from __future__ import annotations

import unittest

from scraper.scrapers.ats.wp_category import (
    category_id_from,
    category_parts,
    posts_url,
)


class WpCategoryTests(unittest.TestCase):
    def test_category_parts_reads_origin_and_slug(self) -> None:
        self.assertEqual(
            category_parts("https://interfacio.com/category/jobs/"),
            ("https://interfacio.com", "jobs"),
        )

    def test_category_parts_takes_the_leaf_of_a_nested_category(self) -> None:
        self.assertEqual(
            category_parts("https://example.com/category/jobs/americas"),
            ("https://example.com", "americas"),
        )

    def test_category_parts_rejects_other_paths(self) -> None:
        self.assertIsNone(category_parts("https://interfacio.com/job-search/"))

    def test_category_id_matches_slug(self) -> None:
        payload = [{"id": 3, "slug": "jobs-archive"}, {"id": 10, "slug": "jobs"}]
        self.assertEqual(category_id_from(payload, "jobs"), 10)
        self.assertIsNone(category_id_from(payload, "news"))
        self.assertIsNone(category_id_from({"code": "rest_no_route"}, "jobs"))

    def test_posts_url_filters_by_category(self) -> None:
        url = posts_url("https://interfacio.com", 10, 2)
        self.assertTrue(url.startswith("https://interfacio.com/wp-json/wp/v2/posts?"))
        self.assertIn("categories=10", url)
        self.assertIn("page=2", url)


if __name__ == "__main__":
    unittest.main()

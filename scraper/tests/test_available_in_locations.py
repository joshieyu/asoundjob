from __future__ import annotations

import unittest

from scraper.normalizer import clean_location


class AvailableInLocationsTest(unittest.TestCase):
    def test_phenom_count_becomes_multiple_locations(self) -> None:
        self.assertEqual(
            clean_location("Available in 8 locations Available in 8 locations"),
            "Multiple locations",
        )
        self.assertEqual(clean_location("Available in 2 locations"), "Multiple locations")

    def test_markup_is_dropped(self) -> None:
        place = "Dorval, QC, CAN, H4S 1Y9"
        self.assertEqual(clean_location(place + "<br/>"), place)

    def test_real_location_is_kept(self) -> None:
        place = "Bengaluru, Karnataka, India"
        self.assertEqual(clean_location(place), place)


if __name__ == "__main__":
    unittest.main()

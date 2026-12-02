from __future__ import annotations

import unittest

from scraper.normalizer import score_relevance

AV_SALES = (
    "Drive sales of our audio, DSP, conferencing and AV control systems. "
    "Work with audio consultants and integrators on loudspeakers, microphones "
    "and audio processing for enterprise rooms. Audio experience required."
)


class PartialScopeSalesTest(unittest.TestCase):
    def test_sales_title_at_partial_company_stays_off(self) -> None:
        for title in (
            "Regional Director, Commercial AV Sales - Northwest",
            "Government Account Manager - U.S. Air Force",
            "Business Development Manager",
        ):
            with self.subTest(title=title):
                _, ok = score_relevance(title, AV_SALES, [], "partial", "Crestron")
                self.assertFalse(ok)

    def test_audio_titled_sales_role_at_partial_company_still_lists(self) -> None:
        _, ok = score_relevance(
            "Director of Sales - Home Audio", AV_SALES, [], "partial", "Sweetwater"
        )
        self.assertTrue(ok)

    def test_sales_title_at_native_company_is_unaffected(self) -> None:
        _, ok = score_relevance(
            "Regional Sales Manager", AV_SALES, [], "native", "Meyer Sound"
        )
        self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()

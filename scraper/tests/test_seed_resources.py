from __future__ import annotations

import unittest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from scraper.models import Base, CareerResource
from scraper.seed_resources import RESOURCES, estimate_read_time, seed_resources


def make_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


class TestSeedResources(unittest.TestCase):
    def setUp(self) -> None:
        self.session = make_session()

    def tearDown(self) -> None:
        self.session.rollback()
        self.session.close()

    def test_seeds_all_eight_guides_with_valid_fields(self) -> None:
        stats = seed_resources(self.session)
        self.assertEqual(stats, {"created": 8, "updated": 0, "unchanged": 0})

        rows = (
            self.session.execute(
                select(CareerResource).order_by(CareerResource.sort_order)
            )
            .scalars()
            .all()
        )
        self.assertEqual(len(rows), 8)
        self.assertEqual([r.sort_order for r in rows], list(range(1, 9)))

        expected_slugs = [
            "common-audio-engineering-interview-questions",
            "dsp-concepts-you-should-know",
            "acoustics-fundamentals-for-interviews",
            "live-sound-practical-assessments",
            "coding-for-audio-software-roles",
            "what-major-audio-companies-look-for",
            "audio-engineering-portfolio-prep",
            "salary-negotiation-audio-engineers",
        ]
        self.assertEqual([r.slug for r in rows], expected_slugs)

        interview_prep = [r for r in rows if r.category == "interview-prep"]
        career_guides = [r for r in rows if r.category == "career-guide"]
        self.assertEqual(len(interview_prep), 6)
        self.assertEqual(len(career_guides), 2)

        for row in rows:
            self.assertTrue(row.title.strip())
            self.assertIsNotNone(row.summary)
            self.assertTrue((row.summary or "").strip())
            self.assertTrue(row.body.strip())
            self.assertIn("## ", row.body)
            self.assertIsNotNone(row.read_time)
            self.assertGreater(row.read_time or 0, 0)
            self.assertTrue(row.published)

    def test_seeding_is_idempotent(self) -> None:
        first = seed_resources(self.session)
        second = seed_resources(self.session)
        self.assertEqual(first, {"created": 8, "updated": 0, "unchanged": 0})
        self.assertEqual(second, {"created": 0, "updated": 0, "unchanged": 8})

    def test_updates_only_changed_seeded_article(self) -> None:
        seed_resources(self.session)
        target = self.session.execute(
            select(CareerResource).where(
                CareerResource.slug == "dsp-concepts-you-should-know"
            )
        ).scalar_one()
        target.title = "Old DSP Title"
        target.published = False
        self.session.flush()

        stats = seed_resources(self.session)
        self.assertEqual(stats, {"created": 0, "updated": 1, "unchanged": 7})

        self.session.refresh(target)
        self.assertEqual(target.title, "DSP Concepts You Should Know")
        self.assertTrue(target.published)

    def test_preserves_admin_authored_custom_resources(self) -> None:
        custom = CareerResource(
            title="Custom Spatial Audio Notes",
            slug="custom-spatial-audio-notes",
            summary="Admin-written article.",
            body="## Custom heading\n\nCustom body text.",
            category="career-guide",
            sort_order=99,
            read_time=2,
            published=True,
        )
        self.session.add(custom)
        self.session.flush()

        stats = seed_resources(self.session)
        self.assertEqual(stats, {"created": 8, "updated": 0, "unchanged": 0})

        rows = self.session.execute(select(CareerResource)).scalars().all()
        self.assertEqual(len(rows), 9)
        kept = self.session.execute(
            select(CareerResource).where(
                CareerResource.slug == "custom-spatial-audio-notes"
            )
        ).scalar_one()
        self.assertEqual(kept.title, "Custom Spatial Audio Notes")
        self.assertEqual(kept.sort_order, 99)

    def test_estimate_read_time_has_minimum_of_one(self) -> None:
        self.assertEqual(estimate_read_time("short note"), 1)
        for seed in RESOURCES:
            self.assertGreaterEqual(estimate_read_time(seed.body), 2)


if __name__ == "__main__":
    unittest.main()

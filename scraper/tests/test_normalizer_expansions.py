from __future__ import annotations

import io
import unittest
from contextlib import contextmanager, redirect_stdout
from unittest import mock

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from scraper import backfill_relevance
from scraper.config import load_settings
from scraper.models import Base, Company, Job
from scraper.normalizer import (
    Normalizer,
    classify_categories,
    detect_seniority,
    infer_job_type,
    normalize_job_type,
)
from scraper.scrapers.base import RawJob


def _make_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


class TestCategoryExpansions(unittest.TestCase):
    def test_slash_av_and_audio_visual_variants(self) -> None:
        for title in (
            "A/V Production Technician",
            "A/V Tech",
            "A/V Technical Engineer",
            "Audio/Visual Technician",
            "Sports A/V Design Engineer",
        ):
            with self.subTest(title=title):
                cats = classify_categories(title, None)
                self.assertIn("av_systems_integration", cats)
        self.assertIn("live_sound_events", classify_categories("A/V Production Technician", None))
        self.assertIn("live_sound_events", classify_categories("A/V Tech", None))

    def test_signal_processing_and_asic_roles(self) -> None:
        self.assertIn(
            "audio_dsp_embedded",
            classify_categories("Senior Signal Processing and Algorithm Engineer", None),
        )
        self.assertIn(
            "audio_dsp_embedded",
            classify_categories("Signal processing intern", None),
        )
        self.assertIn(
            "audio_dsp_embedded",
            classify_categories(
                "Digital ASIC and Signal Processing Chip Architect/Systems Engineer",
                None,
            ),
        )
        self.assertIn(
            "audio_ee",
            classify_categories("Digital ASIC Engineer", None, "Audio Semiconductors"),
        )
        self.assertEqual(classify_categories("Digital ASIC Engineer", None, None), [])

    def test_immersive_audio_and_rerecording_mixing(self) -> None:
        cats = classify_categories("Immersive Audio Rerecording Mixing Specialist", None)
        self.assertIn("music_production_recording", cats)
        self.assertIn("sound_design", cats)

    def test_multilingual_acoustic_hearing_sonar_and_aavt(self) -> None:
        french = classify_categories("Ingénieur(e) Essais et Analyses Acoustiques", None)
        self.assertIn("audio_systems", french)
        self.assertIn("test_measurement_qa", french)

        german_thesis = classify_categories(
            "Masterarbeit im Bereich der akustischen Simulation", None
        )
        self.assertIn("audio_systems", german_thesis)

        sonar = classify_categories("Sonar Test Engineer", None)
        self.assertIn("audio_systems", sonar)
        self.assertIn("test_measurement_qa", sonar)

        aavt = classify_categories(
            "Graduate AAVT Consultant", None, "Acoustic Consulting & Engineering"
        )
        self.assertIn("acoustics_consulting", aavt)

        hearing = classify_categories(
            "Clinical Technical Specialist – Implantierbare Hörlösungen",
            None,
            "Hearing Aid & Hearing Tech",
        )
        self.assertIn("audiology_hearing", hearing)

    def test_aiml_and_research_roles(self) -> None:
        self.assertIn("audio_aiml", classify_categories("Data Scientist, Audio", None))
        self.assertIn("audio_aiml", classify_categories("Senior Data Scientist, Audio", None))
        self.assertEqual(classify_categories("Data Scientist", None), [])

        for company_category in ("AI/ML Audio", "Voice & Speech Technology"):
            with self.subTest(company_category=company_category):
                self.assertIn(
                    "audio_aiml",
                    classify_categories("Software Engineer - Applied AI", None, company_category),
                )
                self.assertIn(
                    "audio_research",
                    classify_categories("Research Engineer", None, company_category),
                )

    def test_voice_commercial_and_creator_roles(self) -> None:
        for title in (
            "Partner Development Manager, Voice",
            "Solutions Architect, Voice",
            "Forward-Deployed Engineer",
            "Community & Music Creator Assistant",
        ):
            with self.subTest(title=title):
                self.assertIn("sales_marketing_cs", classify_categories(title, None))

    def test_generic_audio_software_research_instrument_and_rotation_roles(self) -> None:
        self.assertEqual(classify_categories("Audio Engineer", None), ["audio_systems"])
        self.assertEqual(
            classify_categories("Software Performance Engineer, Audio & Media Technologies", None),
            ["audio_software"],
        )
        self.assertEqual(
            classify_categories(
                "Software Engineer Co-op",
                "Responsibilities: build embedded apps for our headphones and audio products.",
                "Headphones & Personal Audio",
            ),
            ["audio_software"],
        )
        self.assertEqual(
            classify_categories(
                "Principal Research Architect", None, "Headphones & Personal Audio"
            ),
            ["audio_research"],
        )
        self.assertEqual(
            classify_categories(
                "Senior Research Prototyping Engineer", None, "Headphones & Personal Audio"
            ),
            ["audio_research"],
        )
        self.assertIn(
            "music_technology",
            classify_categories("Musical Instrument Technician", None),
        )
        self.assertIn(
            "audio_systems",
            classify_categories("Applications Engineering Rotation", None, "Audio Semiconductors"),
        )


class TestInferJobType(unittest.TestCase):
    def test_existing_valid_values_are_preserved_and_normalized(self) -> None:
        self.assertEqual(infer_job_type("Audio Engineer", None, "full-time"), "full-time")
        self.assertEqual(infer_job_type("Audio Engineer", None, "Full Time"), "full-time")
        self.assertEqual(infer_job_type("Audio Engineer", None, "Part-Time"), "part-time")
        self.assertEqual(infer_job_type("Audio Engineer", None, "Contract"), "contract")
        self.assertEqual(infer_job_type("Audio Engineer", None, "Fixed-Term"), "temporary")
        self.assertEqual(
            infer_job_type("Audio Engineer", None, "Regular - Permanent"), "full-time"
        )
        self.assertEqual(infer_job_type("Audio Engineer", None, "Vollzeit"), "full-time")
        self.assertEqual(infer_job_type("Audio Engineer", None, "Teilzeit"), "part-time")
        self.assertEqual(normalize_job_type("Contract"), "contract")

    def test_never_emits_internship_as_job_type(self) -> None:
        self.assertIsNone(infer_job_type("Audio DSP Intern", None, "Internship"))
        self.assertIsNone(
            infer_job_type(
                "Summer Internship, Acoustics",
                "Join our acoustics team for a 12-week summer internship.",
                "internship",
            )
        )
        self.assertEqual(
            infer_job_type(
                "Audio Engineering Co-op",
                "Candidates must be available to work full-time (40 hours per week).",
                "internship",
            ),
            "full-time",
        )
        self.assertEqual(
            infer_job_type("Part-Time Acoustics Intern", None, "internship"),
            "part-time",
        )

    def test_title_cues(self) -> None:
        self.assertEqual(infer_job_type("Part-Time Audio Technician", None), "part-time")
        self.assertEqual(
            infer_job_type("Audio Engineer-PT- Echo Music Hall", None), "part-time"
        )
        self.assertEqual(infer_job_type("Contract Sound Designer", None), "contract")
        self.assertEqual(infer_job_type("Freelance Mixing Engineer", None), "contract")
        self.assertEqual(infer_job_type("Contingent Audio Engineer", None), "contract")
        self.assertEqual(infer_job_type("Temporary Audio Tech", None), "temporary")
        self.assertEqual(infer_job_type("Temp Guitar Packer", None), "temporary")
        self.assertEqual(
            infer_job_type("Fixed-Term Acoustic Consultant", None), "temporary"
        )
        self.assertEqual(
            infer_job_type("Product Manager UK (12-Month FTC)", None), "temporary"
        )
        self.assertEqual(infer_job_type("Full-Time Audio Engineer", None), "full-time")
        self.assertEqual(infer_job_type("Sound Engineer (FT)", None), "full-time")
        self.assertIsNone(infer_job_type("Contract Manager, Pro Audio", None))

    def test_description_structured_and_prose_cues(self) -> None:
        self.assertEqual(
            infer_job_type(
                "Acoustic Engineer",
                "Intro text. " * 120 + "\nEmployment Type: Full-time\nLocation: Austin, TX",
            ),
            "full-time",
        )
        self.assertEqual(
            infer_job_type(
                "Acoustic Engineer",
                "Job Family: Engineering\nWorker Type Reference: Regular - Permanent\nPay: Salary",
            ),
            "full-time",
        )
        self.assertEqual(
            infer_job_type(
                "Sound Engineer",
                "This is a part-time role supporting live concerts on weekends.",
            ),
            "part-time",
        )
        self.assertEqual(
            infer_job_type(
                "DSP Engineer",
                "This is a 6-month contract position working on audio firmware.",
            ),
            "contract",
        )
        self.assertEqual(
            infer_job_type(
                "Audio Production Engineer",
                "This fixed-term position is expected to be funded through August 2027.",
            ),
            "temporary",
        )
        self.assertEqual(
            infer_job_type(
                "Produktmanager Automotive-Audio",
                "Die wöchentliche Arbeitszeit beträgt 39 Stunden. "
                "Die Stelle kann auch in Teilzeit besetzt werden.",
            ),
            "full-time",
        )
        self.assertEqual(
            infer_job_type(
                "Audio Technician",
                "We need someone for 20 hours per week in our studio.",
            ),
            "part-time",
        )

    def test_description_avoids_eeo_and_benefits_false_positives(self) -> None:
        for description in (
            "We offer competitive rewards packages to full-time and part-time Associates "
            "working 24 or more hours a week.",
            "Full-time Employee Benefits: medical, dental, and vision insurance. "
            "Benefits do not apply to contingent/contract workers.",
            "We proudly offer the following benefits for our full-time employees: 401k match.",
            "Applicants must be a U.S. citizen or U.S. permanent resident.",
            "Equal Opportunity Employer. VEVRAA Federal contractor.",
            "This offer is contingent upon background verification.",
            "Must be enrolled full-time in an accredited undergraduate degree program.",
            "Coordinate acoustic test development at a contract manufacturer.",
            "Important for current university employees and contingent workers: apply internally.",
        ):
            with self.subTest(description=description):
                self.assertIsNone(infer_job_type("Audio Engineer", description))

    def test_normalizer_pipeline_wires_infer_job_type(self) -> None:
        normalizer = Normalizer(load_settings())
        raw = RawJob(
            title="Sound Designer (12-Month FTC)",
            url="https://example.com/jobs/42",
            external_id="42",
            location="London, UK",
            description="Design interactive soundscapes.",
            job_type="Internship",
        )
        normalized = normalizer.normalize(raw)
        self.assertEqual(normalized.job_type, "temporary")


class TestSeniorityExpansions(unittest.TestCase):
    def test_internship_and_entry_variants(self) -> None:
        for title in (
            "Signal processing intern",
            "Summer Internship - Audio",
            "Software Engineer Co-op",
            "Acoustics Coop",
            "Audio Engineering Apprentice",
            "Sound Design Apprenticeship",
            "Working Student Acoustics",
            "Master Thesis - Spatial Audio",
        ):
            with self.subTest(title=title):
                self.assertEqual(detect_seniority(title), "internship")

        for title in (
            "Graduate AAVT Consultant",
            "New Grad Audio Software Engineer",
            "New-Grad DSP Engineer",
            "Junior Audio Engineer",
            "Entry-Level Acoustic Consultant",
            "Early Career - Audio Systems Engineer",
        ):
            with self.subTest(title=title):
                self.assertEqual(detect_seniority(title), "entry")


class TestBackfillRelevanceMetadataRefresh(unittest.TestCase):
    def setUp(self) -> None:
        self.session = _make_session()
        self.company = Company(
            name="Bose",
            slug="bose",
            category="Headphones & Personal Audio",
            careers_url="https://example.com/careers",
            verified=True,
            source="auto",
            audio_scope="native",
        )
        self.session.add(self.company)
        self.session.flush()

    def tearDown(self) -> None:
        self.session.rollback()
        self.session.close()

    @contextmanager
    def _fake_scope(self):
        yield self.session
        self.session.flush()

    def test_backfill_refreshes_categories_seniority_and_job_type(self) -> None:
        job_null_type = Job(
            company_id=self.company.id,
            title="Software Engineer Co-op",
            description="Build audio software for headphones. This is a full-time position.",
            url="https://example.com/jobs/1",
            job_categories=[],
            seniority="mid",
            job_type=None,
            is_audio_related=True,
            is_active=True,
            external_id="1",
            source="scraper",
        )
        job_bad_type = Job(
            company_id=self.company.id,
            title="Signal processing intern",
            description="Work on audio DSP algorithms.",
            url="https://example.com/jobs/2",
            job_categories=[],
            seniority=None,
            job_type="internship",
            is_audio_related=True,
            is_active=True,
            external_id="2",
            source="scraper",
        )
        job_override = Job(
            company_id=self.company.id,
            title="Audio Engineer",
            description="Role Type: Full-time, permanent",
            url="https://example.com/jobs/3",
            job_categories=["sound_design"],
            categories_override=["sound_design"],
            seniority="mid",
            job_type="Full Time",
            is_audio_related=True,
            is_active=True,
            external_id="3",
            source="scraper",
        )
        self.session.add_all([job_null_type, job_bad_type, job_override])
        self.session.flush()

        buf = io.StringIO()
        with mock.patch.object(backfill_relevance, "session_scope", self._fake_scope):
            with redirect_stdout(buf):
                backfill_relevance.backfill(dry_run=False)

        output = buf.getvalue()
        self.assertIn("2 recategorized", output)
        self.assertIn("2 seniority changed", output)
        self.assertIn("3 job_type changed", output)

        self.session.expire_all()
        refreshed_1 = self.session.get(Job, job_null_type.id)
        refreshed_2 = self.session.get(Job, job_bad_type.id)
        refreshed_3 = self.session.get(Job, job_override.id)
        assert refreshed_1 is not None
        assert refreshed_2 is not None
        assert refreshed_3 is not None

        self.assertEqual(refreshed_1.job_categories, ["audio_software"])
        self.assertEqual(refreshed_1.seniority, "internship")
        self.assertEqual(refreshed_1.job_type, "full-time")

        self.assertEqual(refreshed_2.job_categories, ["audio_dsp_embedded"])
        self.assertEqual(refreshed_2.seniority, "internship")
        self.assertIsNone(refreshed_2.job_type)

        self.assertEqual(refreshed_3.job_categories, ["sound_design"])
        self.assertEqual(refreshed_3.job_type, "full-time")

    def test_backfill_dry_run_reports_counts_without_writing(self) -> None:
        job = Job(
            company_id=self.company.id,
            title="Graduate AAVT Consultant",
            description="This is a full-time role in acoustics.",
            url="https://example.com/jobs/10",
            job_categories=[],
            seniority="mid",
            job_type=None,
            is_audio_related=True,
            is_active=True,
            external_id="10",
            source="scraper",
        )
        self.session.add(job)
        self.session.commit()

        buf = io.StringIO()
        with mock.patch.object(backfill_relevance, "session_scope", self._fake_scope):
            with redirect_stdout(buf):
                backfill_relevance.backfill(dry_run=True)

        output = buf.getvalue()
        self.assertIn("1 recategorized", output)
        self.assertIn("1 seniority changed", output)
        self.assertIn("1 job_type changed", output)
        self.assertIn("dry run: no changes written", output)

        self.session.expire_all()
        refreshed = self.session.get(Job, job.id)
        assert refreshed is not None
        self.assertEqual(refreshed.job_categories, [])
        self.assertEqual(refreshed.seniority, "mid")
        self.assertIsNone(refreshed.job_type)


if __name__ == "__main__":
    unittest.main()

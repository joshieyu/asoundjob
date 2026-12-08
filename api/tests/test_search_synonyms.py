from __future__ import annotations

import inspect
import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.query import SEARCH_SYNONYM_GROUPS, expand_search_term, term_pattern
from api.routers.jobs import list_jobs
from api.routers.search import search_jobs
from scraper.models import Base, Company, Job


def make_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def make_company(session, name: str) -> Company:
    company = Company(
        name=name,
        slug=name.lower().replace(" ", "-"),
        category="Audio",
        verified=True,
    )
    session.add(company)
    session.flush()
    return company


def make_job(session, title: str, description: str, company=None) -> Job:
    job = Job(
        title=title,
        description=description,
        company=company,
        url=f"https://example.com/{title.lower().replace(' ', '-')}-{id(description)}",
        is_active=True,
        is_audio_related=True,
    )
    session.add(job)
    session.flush()
    return job


def endpoint_defaults() -> dict:
    values = {}
    for name, param in inspect.signature(list_jobs).parameters.items():
        if name == "db":
            continue
        default = param.default
        if default is inspect.Parameter.empty:
            continue
        values[name] = getattr(default, "default", default)
    return values


def call_list_jobs(session, **kwargs):
    params = endpoint_defaults()
    params.update(kwargs)
    return list_jobs(db=session, **params)


def titles(result) -> list[str]:
    return [job.title for job in result["items"]]


class TestExpandSearchTerm(unittest.TestCase):
    def test_acronym_expands_with_queried_term_first(self) -> None:
        expanded = expand_search_term("DSP")
        self.assertEqual(expanded[0], "dsp")
        self.assertIn("digital signal processing", expanded)

        foh = expand_search_term("foh")
        self.assertEqual(foh[0], "foh")
        self.assertIn("front of house", foh)
        self.assertIn("front-of-house", foh)

    def test_phrase_expands_bidirectionally(self) -> None:
        expanded = expand_search_term("  Digital   Signal Processing! ")
        self.assertEqual(expanded[0], "digital signal processing")
        self.assertIn("dsp", expanded)

        av = expand_search_term("audio-visual")
        self.assertEqual(av[0], "audio-visual")
        self.assertIn("av", av)
        self.assertIn("a/v", av)
        self.assertIn("audiovisual", av)

    def test_non_synonym_and_spatial_stay_narrow(self) -> None:
        self.assertEqual(expand_search_term("Mastering"), ("mastering",))
        self.assertEqual(expand_search_term("C++"), ("c++",))
        self.assertEqual(expand_search_term("spatial"), ("spatial",))

    def test_blank_returns_empty_tuple(self) -> None:
        self.assertEqual(expand_search_term("   "), ())
        self.assertEqual(expand_search_term("!!!"), ())

    def test_synonym_groups_are_disjoint_and_lowercase(self) -> None:
        seen: set[str] = set()
        for group in SEARCH_SYNONYM_GROUPS:
            self.assertGreaterEqual(len(group), 2)
            for term in group:
                self.assertEqual(term, term.lower())
                self.assertNotIn(term, seen)
                seen.add(term)

    def test_multi_word_term_pattern_uses_bounded_whitespace(self) -> None:
        pattern = term_pattern("front of house")
        self.assertIn(r"\s{1,3}", pattern)
        self.assertNotIn("+", pattern)
        self.assertNotIn("*", pattern)


class TestSynonymSearchMatching(unittest.TestCase):
    def setUp(self) -> None:
        self.session = make_session()
        self.other = make_company(self.session, "Acme Sound")

    def tearDown(self) -> None:
        self.session.close()

    def test_dsp_bidirectional(self) -> None:
        make_job(self.session, "DSP Engineer", "Embedded C++ firmware.", self.other)
        make_job(
            self.session,
            "Digital Signal Processing Engineer",
            "Filter design in MATLAB.",
            self.other,
        )
        make_job(self.session, "Mastering Engineer", "Analog mastering.", self.other)

        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="dsp"))),
            {"DSP Engineer", "Digital Signal Processing Engineer"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="digital signal processing"))),
            {"DSP Engineer", "Digital Signal Processing Engineer"},
        )

    def test_av_variants_and_word_boundary(self) -> None:
        make_job(self.session, "AV Systems Engineer", "Conference rooms.", self.other)
        make_job(self.session, "A/V Technician", "Corporate staging.", self.other)
        make_job(self.session, "Audiovisual Designer", "Room layouts.", self.other)
        make_job(self.session, "Audio-Visual Integrator", "Control systems.", self.other)
        make_job(self.session, "Audio Visual Lead", "Broadcast trucks.", self.other)
        make_job(
            self.session,
            "Audio/Visual Specialist",
            "Live installations.",
            self.other,
        )
        make_job(self.session, "Wave Editor", "Have great ears.", self.other)

        expected = {
            "AV Systems Engineer",
            "A/V Technician",
            "Audiovisual Designer",
            "Audio-Visual Integrator",
            "Audio Visual Lead",
            "Audio/Visual Specialist",
        }
        for query in ("av", "a/v", "audiovisual", "audio-visual", "audio visual"):
            with self.subTest(query=query):
                self.assertEqual(
                    set(titles(call_list_jobs(self.session, search=query))), expected
                )

    def test_foh_and_front_of_house_bidirectional(self) -> None:
        make_job(self.session, "FOH Engineer", "Touring arenas.", self.other)
        make_job(self.session, "Front of House Mixer", "Festival stages.", self.other)
        make_job(self.session, "Front-of-House Tech", "Theater runs.", self.other)

        expected = {"FOH Engineer", "Front of House Mixer", "Front-of-House Tech"}
        for query in ("foh", "front of house", "front-of-house"):
            with self.subTest(query=query):
                self.assertEqual(
                    set(titles(call_list_jobs(self.session, search=query))), expected
                )

    def test_anc_and_noise_cancellation_variants(self) -> None:
        make_job(self.session, "ANC Algorithm Engineer", "Headphone tuning.", self.other)
        make_job(
            self.session,
            "Active Noise Cancellation Lead",
            "Earbuds hardware.",
            self.other,
        )
        make_job(
            self.session,
            "Noise Cancelling Acoustics",
            "Consumer headphones.",
            self.other,
        )
        make_job(
            self.session,
            "Noise Canceling Systems",
            "Cabin tuning.",
            self.other,
        )
        make_job(self.session, "Audio Finance Analyst", "Enhance budgets.", self.other)

        expected = {
            "ANC Algorithm Engineer",
            "Active Noise Cancellation Lead",
            "Noise Cancelling Acoustics",
            "Noise Canceling Systems",
        }
        for query in (
            "anc",
            "active noise cancellation",
            "noise cancelling",
            "noise canceling",
        ):
            with self.subTest(query=query):
                self.assertEqual(
                    set(titles(call_list_jobs(self.session, search=query))), expected
                )

    def test_daw_nvh_mems_rf_bidirectional(self) -> None:
        make_job(self.session, "DAW Software Engineer", "Plugin host.", self.other)
        make_job(
            self.session,
            "Digital Audio Workstation Dev",
            "Timeline editing.",
            self.other,
        )
        make_job(self.session, "Dawn Shift Studio Tech", "Surface control.", self.other)
        make_job(self.session, "NVH Engineer", "Automotive cabin.", self.other)
        make_job(
            self.session,
            "Noise, Vibration & Harshness Lead",
            "Chassis damping.",
            self.other,
        )
        make_job(self.session, "MEMS Microphone Designer", "Silicon mics.", self.other)
        make_job(
            self.session,
            "Micro-Electro-Mechanical Engineer",
            "Wafer packaging.",
            self.other,
        )
        make_job(self.session, "RF Coordinator", "Wireless mic packs.", self.other)
        make_job(
            self.session,
            "Radio Frequency Engineer",
            "Antenna arrays.",
            self.other,
        )

        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="daw"))),
            {"DAW Software Engineer", "Digital Audio Workstation Dev"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="digital audio workstation"))),
            {"DAW Software Engineer", "Digital Audio Workstation Dev"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="nvh"))),
            {"NVH Engineer", "Noise, Vibration & Harshness Lead"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="noise, vibration"))),
            {"NVH Engineer", "Noise, Vibration & Harshness Lead"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="mems"))),
            {"MEMS Microphone Designer", "Micro-Electro-Mechanical Engineer"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="micro-electro-mechanical"))),
            {"MEMS Microphone Designer", "Micro-Electro-Mechanical Engineer"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="rf"))),
            {"RF Coordinator", "Radio Frequency Engineer"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="radio frequency"))),
            {"RF Coordinator", "Radio Frequency Engineer"},
        )

    def test_asr_tts_mir_hrtf_bidirectional(self) -> None:
        make_job(self.session, "ASR Scientist", "Voice models.", self.other)
        make_job(self.session, "Speech Recognition Engineer", "Acoustic models.", self.other)
        make_job(self.session, "TTS Researcher", "Neural voices.", self.other)
        make_job(self.session, "Text-to-Speech Engineer", "Low-latency synthesis.", self.other)
        make_job(self.session, "MIR Engineer", "Audio tagging.", self.other)
        make_job(
            self.session,
            "Music Information Retrieval Scientist",
            "Beat tracking.",
            self.other,
        )
        make_job(self.session, "HRTF Modeling Engineer", "Headphone rendering.", self.other)
        make_job(
            self.session,
            "Head-Related Transfer Function Dev",
            "Binaural playback.",
            self.other,
        )

        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="asr"))),
            {"ASR Scientist", "Speech Recognition Engineer"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="speech recognition"))),
            {"ASR Scientist", "Speech Recognition Engineer"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="tts"))),
            {"TTS Researcher", "Text-to-Speech Engineer"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="text to speech"))),
            {"TTS Researcher", "Text-to-Speech Engineer"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="mir"))),
            {"MIR Engineer", "Music Information Retrieval Scientist"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="music information retrieval"))),
            {"MIR Engineer", "Music Information Retrieval Scientist"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="hrtf"))),
            {"HRTF Modeling Engineer", "Head-Related Transfer Function Dev"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="head-related transfer"))),
            {"HRTF Modeling Engineer", "Head-Related Transfer Function Dev"},
        )

    def test_atmos_spatial_audio_narrow_and_no_atmosphere_false_positive(self) -> None:
        make_job(self.session, "Dolby Atmos Mixer", "Post production.", self.other)
        make_job(self.session, "Spatial Audio Engineer", "XR headphones.", self.other)
        make_job(self.session, "Immersive Audio Designer", "Theme parks.", self.other)
        make_job(
            self.session,
            "Studio Manager",
            "Friendly collaborative atmosphere.",
            self.other,
        )

        expected = {
            "Dolby Atmos Mixer",
            "Spatial Audio Engineer",
            "Immersive Audio Designer",
        }
        self.assertEqual(set(titles(call_list_jobs(self.session, search="atmos"))), expected)
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="spatial audio"))), expected
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="spatial"))),
            {"Spatial Audio Engineer"},
        )

    def test_acoustics_audiology_sfx_voip_iem(self) -> None:
        make_job(self.session, "Acoustic Engineer", "Speaker enclosures.", self.other)
        make_job(self.session, "Acoustical Consultant", "Concert halls.", self.other)
        make_job(self.session, "Clinical Audiologist", "Patient fittings.", self.other)
        make_job(self.session, "Hearing Aid Firmware Engineer", "BLE audio.", self.other)
        make_job(self.session, "SFX Designer", "Game combat.", self.other)
        make_job(self.session, "Sound Effects Editor", "Feature films.", self.other)
        make_job(self.session, "VoIP Audio Engineer", "Jitter buffers.", self.other)
        make_job(self.session, "Voice over IP Architect", "SIP media.", self.other)
        make_job(self.session, "IEM Hardware Designer", "Balanced armatures.", self.other)
        make_job(self.session, "In-Ear Monitor Technician", "Touring support.", self.other)

        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="acoustics"))),
            {"Acoustic Engineer", "Acoustical Consultant"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="audiology"))),
            {"Clinical Audiologist", "Hearing Aid Firmware Engineer"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="sfx"))),
            {"SFX Designer", "Sound Effects Editor"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="voip"))),
            {"VoIP Audio Engineer", "Voice over IP Architect"},
        )
        self.assertEqual(
            set(titles(call_list_jobs(self.session, search="iem"))),
            {"IEM Hardware Designer", "In-Ear Monitor Technician"},
        )

    def test_multi_term_query_combines_phrase_synonym_and_plain_terms(self) -> None:
        make_job(self.session, "Senior DSP Engineer", "Real-time audio.", self.other)
        make_job(self.session, "Junior DSP Engineer", "Real-time audio.", self.other)

        self.assertEqual(
            titles(call_list_jobs(self.session, search="senior digital signal processing")),
            ["Senior DSP Engineer"],
        )

    def test_non_synonym_search_unchanged(self) -> None:
        make_job(self.session, "Mastering Engineer", "Vinyl cutting in C++.", self.other)
        make_job(self.session, "DSP Engineer", "Filter design.", self.other)

        self.assertEqual(
            titles(call_list_jobs(self.session, search="mastering")),
            ["Mastering Engineer"],
        )
        self.assertEqual(
            titles(call_list_jobs(self.session, search="c++")),
            ["Mastering Engineer"],
        )
        self.assertEqual(call_list_jobs(self.session, search="zzzznope")["total"], 0)

    def test_search_endpoint_uses_synonym_expansion(self) -> None:
        make_job(
            self.session,
            "Digital Signal Processing Engineer",
            "Filter design.",
            self.other,
        )
        result = search_jobs(
            q="dsp",
            page=1,
            per_page=25,
            sort="newest",
            category=None,
            seniority=None,
            remote=None,
            include_unrelated=False,
            db=self.session,
        )
        self.assertEqual(titles(result), ["Digital Signal Processing Engineer"])


class TestSynonymSearchRanking(unittest.TestCase):
    def setUp(self) -> None:
        self.session = make_session()
        self.other = make_company(self.session, "Acme Sound")

    def tearDown(self) -> None:
        self.session.close()

    def test_exact_headline_ranks_before_synonym_headline_before_body(self) -> None:
        make_job(
            self.session,
            "Audio Software Engineer",
            "Build DSP pipelines and filters.",
            self.other,
        )
        make_job(
            self.session,
            "Digital Signal Processing Engineer",
            "Build audio pipelines.",
            self.other,
        )
        make_job(
            self.session,
            "DSP Engineer",
            "Build audio pipelines.",
            self.other,
        )

        self.assertEqual(
            titles(call_list_jobs(self.session, search="dsp")),
            [
                "DSP Engineer",
                "Digital Signal Processing Engineer",
                "Audio Software Engineer",
            ],
        )

    def test_phrase_exact_headline_ranks_before_acronym_headline_before_body(self) -> None:
        make_job(
            self.session,
            "Live Sound Tech",
            "Run FOH consoles at festivals.",
            self.other,
        )
        make_job(
            self.session,
            "FOH Engineer",
            "Touring audio.",
            self.other,
        )
        make_job(
            self.session,
            "Front of House Mixer",
            "Touring audio.",
            self.other,
        )

        self.assertEqual(
            titles(call_list_jobs(self.session, search="front of house")),
            [
                "Front of House Mixer",
                "FOH Engineer",
                "Live Sound Tech",
            ],
        )

    def test_company_name_synonym_ranks_as_headline(self) -> None:
        acoustics_co = make_company(self.session, "Acoustics Lab")
        make_job(
            self.session,
            "Project Manager",
            "Coordinate acoustical measurements.",
            self.other,
        )
        make_job(
            self.session,
            "Systems Engineer",
            "Hardware testing.",
            acoustics_co,
        )

        self.assertEqual(
            titles(call_list_jobs(self.session, search="acoustical")),
            ["Systems Engineer", "Project Manager"],
        )


if __name__ == "__main__":
    unittest.main()

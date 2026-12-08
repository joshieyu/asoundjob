from __future__ import annotations

import html
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Optional

from scraper.config import Settings
from scraper.countries import detect_country
from scraper.scrapers.base import RawJob
from scraper.text_location import location_from_text

logger = logging.getLogger(__name__)

CATEGORY_KEYWORDS: dict[str, dict[str, tuple[str, ...]]] = {
    "audio_ee": {
        "strong": (
            "analog design",
            "analog circuit",
            "pcb layout",
            "pcb design",
            "circuit design",
            "amplifier design",
            "electronics engineer",
            "schematic capture",
            "mixed-signal",
            "mixed signal",
            "power supply",
            "op-amp",
            "op amp",
            "signal integrity",
            "board bring-up",
            "pcba",
            "audio electronics",
            "audio circuit design",
            "audio pcb",
            "audio asic",
            "mixed-signal asic",
            "analog asic",
        ),
        "weak": (
            "electrical engineer",
            "hardware engineer",
            "asic",
            "ic design",
            "vlsi",
        ),
    },
    "transducers": {
        "strong": (
            "transducer",
            "transducer design",
            "transducer engineer",
            "transducer characterization",
            "loudspeaker",
            "loudspeaker design",
            "speaker design",
            "speaker engineer",
            "speaker driver",
            "headphone design",
            "headphone driver",
            "earbud driver",
            "earbud",
            "voice coil",
            "electroacoustic",
            "electroacoustic transducer",
            "driver design",
            "acoustic transducer",
            "acoustic chamber",
            "acoustic simulation",
            "acoustic modeling",
            "acoustic design",
            "klippel",
            "soundcheck",
            "audio precision",
            "lumped parameter",
            "finite element",
            "comsol",
            "diaphragm design",
            "magnet design",
            "moving coil",
            "studio monitor",
            "acoustic engineer",
            "acoustics engineer",
        ),
        "weak": (
            "tweeter",
            "woofer",
            "subwoofer",
            "diaphragm",
            "magnet assembly",
        ),
    },
    "microphones_recording": {
        "strong": (
            "microphone design",
            "microphone engineer",
            "microphone array",
            "mems microphone",
            "microphone system",
            "microphone/telephony",
            "wireless microphone",
            "microphone integration",
            "audio capture",
            "audio capture system",
            "beamforming",
            "mic array",
            "microphone characterization",
            "microphone calibration",
            "microphone testing",
            "condenser microphone",
            "dynamic microphone",
            "microphone capsule",
            "microphone",
        ),
        "weak": (
            "ingress protection",
        ),
    },
    "audio_software": {
        "strong": (
            "audio software engineer",
            "audio application",
            "audio applications",
            "media applications engineer",
            "music app",
            "music apps",
            "airplay",
            "audio framework",
            "core audio",
            "audio playback",
            "audio streaming",
            "audio software",
            "audio programmer",
            "audio developer",
            "audio engineer software",
            "audio sdk",
            "audio api",
            "audio engine",
            "juce",
            "daw",
            "audio plugin",
            "vst",
            "aax",
            "clap plugin",
            "audio middleware",
            "audio stack",
            "audio hal",
            "audio flinger",
            "audio driver",
            "audio & music apps",
            "bluetooth audio",
        ),
        "weak": (
            "audio pipeline",
            "real-time audio",
        ),
    },
    "music_technology": {
        "strong": (
            "synthesizer",
            "synth designer",
            "midi",
            "guitar pedal",
            "effects pedal",
            "virtual instrument",
            "drum machine",
            "music technology",
            "music electronics",
            "sampler instruments",
            "musical instrument",
            "musical instruments",
            "instrument technician",
            "guitar technician",
            "guitar tech",
            "luthier",
            "piano technician",
            "amp technician",
            "amplifier technician",
        ),
        "weak": (
            "synth",
            "sampler",
            "drum kit",
        ),
    },
    "audio_systems": {
        "strong": (
            "audio systems engineer",
            "audio system engineer",
            "audio system design",
            "system integration audio",
            "audio tuning",
            "acoustic tuning",
            "acoustic engineer",
            "tuning engineer",
            "audio subsystem",
            "audio subsystems",
            "acoustic system",
            "acoustic systems",
            "system-level audio",
            "audio integration",
            "acoustics engineer",
            "acoustic engineering",
            "acoustics engineering",
            "acoustics",
            "audio architecture",
            "audio system",
            "audio systems",
            "loudspeaker",
            "studio monitor",
            "audio architect",
            "program manager, audio",
            "program manager - audio",
            "program manager- audio",
            "sonar",
            "acoustique",
            "akustik",
            "akustisch",
            "akustische",
            "akustischen",
            "akustischer",
            "akustisches",
            "akustikingenieur",
            "acústica",
            "acústico",
            "acustica",
            "akoestisch",
            "akoestiek",
        ),
        "weak": (
            "systems engineering",
            "connected audio",
            "audio device",
            "audio technology",
            "audio product",
            "audio video",
            "audio engineer",
        ),
    },
    "test_measurement_qa": {
        "strong": (
            "audio test",
            "audio testing",
            "audio test engineer",
            "audio test plan",
            "audio test automation",
            "audio measurement",
            "audio metrology",
            "audio validation",
            "audio validation engineer",
            "audio verification",
            "audio qualification",
            "audio benchmark",
            "audio benchmarking",
            "audio quality engineer",
            "audio qa",
            "acoustic test",
            "acoustic testing",
            "acoustic measurement",
            "acoustical measurement",
            "acoustic validation",
            "acoustic characterization",
            "electroacoustic measurement",
            "electroacoustic test",
            "electroacoustic testing",
            "sound quality engineer",
            "anechoic chamber",
            "anechoic",
            "audio precision",
            "klippel",
            "real ear",
            "real-ear",
            "insertion gain",
            "ear simulator",
            "acoustic coupler",
            "acoustic calibrator",
            "acoustic test fixture",
            "measurement microphone",
            "head and torso simulator",
            "head-and-torso simulator",
            "acoustic instrumentation",
            "audio instrumentation",
        ),
        "weak": (
            "test engineer",
            "test engineering",
            "test automation",
            "test fixture",
            "test bench",
            "test equipment",
            "measurement engineer",
            "metrology",
            "calibration",
            "validation engineer",
            "verification engineer",
            "quality assurance",
            "quality engineer",
            "qa engineer",
            "reliability engineer",
            "reliability test",
            "production test",
            "device under test",
            "test protocol",
            "test report",
            "measurement bench",
            "measurement lab",
            "acoustic lab",
            "test lab",
            "design verification",
            "audio quality",
        ),
    },
    "automotive_audio": {
        "strong": (
            "automotive audio",
            "car audio",
            "vehicle audio",
            "cabin audio",
            "in-car audio",
            "automotive sound",
            "automotive acoustic",
        ),
        "weak": (
            "infotainment",
            "vehicle cabin",
        ),
    },
    "audio_dsp_embedded": {
        "strong": (
            "audio embedded",
            "audio firmware",
            "audio dsp",
            "audio codec",
            "audio sensor",
            "dsp",
            "digital signal processing",
            "filter design",
            "fft",
            "convolution",
            "audio algorithm",
            "spatial audio",
            "noise cancellation",
            "active noise cancelling",
            "echo cancellation",
            "sample rate conversion",
            "embedded linux",
            "dsp architecture",
            "audio sw",
            "alsa",
            "audio processing algorithm",
            "biquad",
            "agc",
            "drc",
            "noise suppression",
            "audio tuning algorithm",
            "dynamics processing",
            "loudspeaker protection",
            "signal processing engineer",
            "acoustic signal processing",
            "signal processing",
            "signal/image processing",
            "signal/image process",
        ),
        "weak": (
            "embedded system",
            "embedded software",
            "embedded firmware",
            "algorithm engineer",
            "codec",
            "rtos",
            "bsp",
            "kernel driver",
            "bare metal",
            "iir",
            "fir",
        ),
    },
    "audio_aiml": {
        "strong": (
            "speech recognition",
            "speech model",
            "multimodal language",
            "speech and audio",
            "speech & audio",
            "audio understanding",
            "speech processing",
            "source separation",
            "music information retrieval",
            "music version identification",
            "cover song identification",
            "audio representation",
            "music similarity",
            "generative audio",
            "generative music",
            "voice assistant",
            "computational audiology",
            "audio intelligence",
            "machine learned audio",
            "voice agent",
            "voice ai",
            "speech-to-text",
            "text-to-speech",
            "speech synthesis",
            "conversational ai",
            "speaker diarization",
            "wake word",
            "keyword spotting",
            "audio machine learning",
            "audio ml",
            "speech ai",
            "voice processing",
            "siri speech",
            "conversational speech",
            "computer vision & audio",
            "voice os",
            "audio generation",
            "music generation",
            "ai music",
            "multimodal ai",
            "audio-visual ai",
            "speech scientist",
            "speech understanding",
        ),
        "weak": (
            "machine learning",
            "deep learning",
            "neural network",
            "ml engineer",
            "applied scientist",
            "genai",
            "ai ml",
            "asr",
            "tts",
            "data scientist",
            "data science",
            "applied ai",
            "ai engineer",
            "ml scientist",
            "ai scientist",
            "llm",
            "llms",
            "foundation model",
        ),
    },
    "audio_research": {
        "strong": (
            "research acoustic",
            "acoustic research",
            "audio research",
            "novel acoustic",
            "acoustic architecture",
            "acoustic research engineer",
            "research scientist audio",
            "audio research engineer",
            "audio research scientist",
            "spatial audio research",
            "speech, vision and audio",
        ),
        "weak": (
            "research intern",
            "phd intern",
            "phd research intern",
            "research scientist intern",
            "research engineer",
            "research scientist",
            "member of technical staff",
            "research staff",
            "reality labs",
            "research hardware",
            "research platforms",
            "original research",
            "director of research",
            "applied scientist",
            "machine learning applied researcher",
        ),
    },
    "music_production_recording": {
        "strong": (
            "mixing engineer",
            "mastering engineer",
            "recording engineer",
            "studio engineer",
            "music producer",
            "pro tools",
            "ableton",
            "logic pro",
            "beat making",
            "track mixing",
            "audio producer",
            "audio post",
            "audio post-production",
            "post-production audio",
            "post production audio",
            "protools",
            "mastering",
            "location sound",
            "sound recordist",
            "dialogue editing",
            "audio/video producer",
            "audio production",
            "recording studio",
            "sound & voice",
            "podcast producer",
            "podcast production",
            "podcast editor",
            "rerecording mixing",
            "re-recording mixing",
            "rerecording mixer",
            "re-recording mixer",
            "dubbing mixer",
            "sound mixer",
            "audio mixer",
            "dialogue editor",
            "adr mixer",
            "post-production mixer",
            "post production mixer",
        ),
        "weak": (
            "music production",
            "studio session",
            "mixing",
            "post-production",
            "post production",
            "broadcast",
        ),
    },
    "live_sound_events": {
        "strong": (
            "live sound",
            "front of house",
            "foh engineer",
            "monitor engineer",
            "monitor mixer",
            "a/v technician",
            "a/v tech",
            "a/v production",
            "a/v production technician",
            "audio/visual technician",
            "av technician",
            "concert audio",
            "touring audio",
            "system tech",
            "event production",
            "audio technician",
            "sound engineer",
            "production audio",
            "broadcast audio",
            "live audio engineer",
            "stage audio",
            "house audio",
            "head audio",
            "front-of-house",
            "foh",
            "monitor mix",
            "live audio",
            "mixing console",
        ),
        "weak": (
            "rigging",
            "event av",
            "touring",
        ),
    },
    "av_systems_integration": {
        "strong": (
            "audiovisual",
            "audio visual",
            "audio/visual technician",
            "audio/visual tech",
            "audio/visual engineer",
            "audio/visual specialist",
            "audio/visual designer",
            "audio/visual design",
            "audio/visual system",
            "audio/visual systems",
            "audio/visual technology",
            "audio/visual integration",
            "audio/visual consultant",
            "audio/visual production",
            "audio/visual installer",
            "audio/video engineer",
            "audio/video technician",
            "audio/video specialist",
            "audio/video system",
            "audio/video systems",
            "audio-visual technology",
            "audio-visual design",
            "audio-visual system",
            "audio-visual technician",
            "audio-visual engineer",
            "audio-visual specialist",
            "audio-visual installer",
            "audio-visual consultant",
            "audio-visual integration",
            "audio-visual production",
            "audio video",
            "a/v technician",
            "a/v tech",
            "a/v technical",
            "a/v production",
            "a/v design",
            "a/v engineer",
            "a/v system",
            "a/v systems",
            "a/v integration",
            "a/v integrator",
            "a/v consultant",
            "a/v specialist",
            "a/v installer",
            "av tech",
            "av technical",
            "av specialist",
            "av installer",
            "audio consultant",
            "av consultant",
            "av design consultant",
            "av field engineer",
            "av/technology",
            "av systems",
            "av system",
            "av engineer",
            "av/it",
            "av design",
            "av integration",
            "av integrator",
            "av technician",
            "av production",
            "audio video engineer",
            "audio safety",
            "public address",
            "voice alarm",
            "sound mechanic",
            "sound reinforcement system",
            "control system programmer",
            "crestron",
            "q-sys",
            "dante",
        ),
        "weak": (
            "conferencing",
            "videoconferencing",
            "meeting room",
            "system integration",
        ),
    },
    "nvh": {
        "strong": (
            "nvh",
            "noise vibration",
            "noise and vibration",
            "noise & vibration",
            "vibration analysis",
            "harshness",
            "vibro-acoustic",
            "vibroacoustic",
            "shock and vibration",
            "experimental modal analysis",
            "modal testing",
        ),
        "weak": (
            "structural vibration",
        ),
    },
    "psychoacoustics_perception": {
        "strong": (
            "psychoacoustic",
            "listening test",
            "perceptual audio",
            "sound quality evaluation",
            "hrtf",
            "psycho-acoustic",
            "spatial sound",
            "auditory perception",
            "sound perception",
            "hearing scientist",
            "hearing science",
        ),
        "weak": (
            "auditory",
            "listening",
            "human perception",
            "hearing science",
            "subjective evaluation",
        ),
    },
    "game_audio_interactive": {
        "strong": (
            "game audio",
            "video game audio",
            "interactive audio",
            "adaptive audio",
            "wwise",
            "fmod",
            "xr audio",
            "vr audio",
            "ar audio",
            "dialogue implementation",
            "game sound design",
        ),
        "weak": (
            "interactive sound",
            "audio middleware games",
        ),
    },
    "sound_design": {
        "strong": (
            "sound designer",
            "sound design",
            "foley",
            "audio designer",
            "sound artist",
            "sound creator",
            "audio identity",
            "sonic branding",
            "sound effects",
            "soundscapes",
            "sound design engineer",
            "audio design",
            "immersive audio",
            "immersive sound",
        ),
        "weak": (
            "sonic",
            "audio branding",
        ),
    },
    "sales_marketing_cs": {
        "strong": (
            "partnerships manager",
            "customer success",
            "account executive",
            "brand strategy",
            "brand manager",
            "sales director",
            "product marketing",
            "demand generation",
            "go-to-market",
            "go to market",
            "channel partnerships",
            "creator program",
            "artist partnerships",
            "songwriting camp",
            "emerging creator",
            "editorial & curation",
            "director of sales",
            "sales",
            "marketing",
            "business development",
            "account manager",
            "key account",
            "growth manager",
            "gtm",
            "customer service",
            "partner development",
            "partner manager",
            "solutions architect",
            "forward-deployed",
            "forward deployed",
            "music creator",
            "creator assistant",
            "creator relations",
            "creator support",
            "community & music",
            "technical account manager",
        ),
        "weak": (),
    },
    "audiology_hearing": {
        "strong": (
            "audiologist",
            "audiology",
            "hearing instrument specialist",
            "hearing aid",
            "cochlear implant",
            "tinnitus",
            "audiometry",
            "hearing screening",
            "real ear measurement",
            "hearing care practitioner",
            "hearing care professional",
            "doctor of audiology",
            "hearing wellness",
            "hearing loss",
            "hearing evaluation",
            "hearing clinic",
            "audiological",
            "hörlösung",
            "hörlösungen",
            "hoerloesung",
            "hoerloesungen",
            "hörsystem",
            "hörsysteme",
            "hoersystem",
            "hoersysteme",
            "hörgerät",
            "hörgeräte",
            "hoergeraet",
            "hoergeraete",
            "hörakustik",
            "hörakustiker",
            "hörsystemakustiker",
            "cochlea-implantat",
            "cochlea implantat",
            "hörimplantat",
            "hörimplantate",
            "implantierbare hörlösung",
            "implantierbare hörlösungen",
            "audiologie",
            "audiologe",
            "audiologin",
            "audioprothésiste",
            "audioprotesista",
            "audionom",
            "audioloog",
            "hearing implant",
            "hearing solution",
            "hearing solutions",
            "hearing technology",
        ),
        "weak": (
            "patient care coordinator",
            "hearing care",
            "aud fitting",
            "hearing test",
            "ent practice",
            "audiology support",
        ),
    },
    "audio_product_mechanical": {
        "strong": (
            "mechanical design engineer",
            "product design epm",
            "product design producer",
            "audio product design",
            "audio pd engineer",
            "audio pd",
            "product design engineer - audio",
            "product design engineer, audio",
            "advanced manufacturing engineer - audio",
            "advanced manufacturing engineer, audio",
            "audio fit",
            "acoustic fit",
            "audio nvh",
            "acoustic enclosure design",
            "transducer packaging",
            "audio mechanical engineer",
            "mechanical engineer, audio",
            "npi engineer, audio",
            "audio npi",
            "audio new product introduction",
            "industrial design",
            "tool engineering",
            "shell designer",
        ),
        "weak": (
            "product design engineer",
            "mechanical engineer",
            "advanced manufacturing engineer",
            "new product introduction",
            "enclosure design",
            "housing design",
            "dfm",
            "tooling engineer",
        ),
    },
    "acoustics_consulting": {
        "strong": (
            "acoustic consultant",
            "acoustical consultant",
            "noise consultant",
            "building acoustics",
            "room acoustics",
            "architectural acoustics",
            "environmental acoustics",
            "noise control",
            "sound isolation",
            "reverberation control",
            "noise assessment",
            "acoustic consultancy",
            "acoustic design consultant",
            "noise and vibration consultant",
            "acoustics consultant",
            "consultant, acoustics",
            "consultant, acoustical",
            "consultant, acoustic",
            "acoustic analyst",
            "environmental noise",
            "noise mitigation",
            "acoustical specification",
            "noise and vibration assessment",
            "noise specialist",
            "traffic noise",
            "highway noise",
            "aavt",
            "raumakustik",
            "bauakustik",
            "schallschutz",
            "schallimmissionsschutz",
            "immissionsschutz",
            "acoustique du bâtiment",
        ),
        "weak": (
            "acoustic consulting",
            "noise study",
            "noise studies",
            "reverberation",
        ),
    },
}

ANCHORED_CATEGORIES = {
    "test_measurement_qa",
    "audio_software",
    "audio_dsp_embedded",
    "audio_aiml",
    "audio_research",
    "audio_ee",
    "audio_product_mechanical",
}

AUDIO_ANCHOR = re.compile(
    r"\b(audio\w*|acoustic\w*|sound\w*|speech\w*|voice\w*|hearing|loudspeaker\w*|"
    r"speaker\w*|microphone\w*|transducer\w*|headphone\w*|earbud\w*|music\w*|sonic\w*|"
    r"psychoacoustic\w*|dsp|sonar)\b",
    re.IGNORECASE,
)

GENDER_MARKER_PAREN_RE = re.compile(
    r"\(\s*[mwdfhxnb]{1,2}(?:\s*[/-]\s*[mwdfhxnb]{1,2}){1,2}\s*\)",
    re.IGNORECASE,
)

GENDER_MARKER_BARE_RE = re.compile(
    r"\b(?:H/F/NB|H/F|F/H|M/F)\b",
    re.IGNORECASE,
)

GENDER_MARKER_INFLECTION_RE = re.compile(
    r"[*:_](?:innen|in|r)\b",
    re.IGNORECASE,
)

DANGLING_SEPARATOR_LEAD_RE = re.compile(r"^[\-–—/:;,]+\s*")
DANGLING_SEPARATOR_TRAIL_RE = re.compile(r"\s*[\-–—/:;,]+$")


def strip_gender_markers(title: str) -> str:
    if not title:
        return title
    text = GENDER_MARKER_PAREN_RE.sub("", title)
    text = GENDER_MARKER_BARE_RE.sub("", text)
    text = GENDER_MARKER_INFLECTION_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = DANGLING_SEPARATOR_LEAD_RE.sub("", text)
    text = DANGLING_SEPARATOR_TRAIL_RE.sub("", text)
    return text.strip()


NON_ENGLISH_INTERN_TERMS = (
    r"werkstudent|praktikant|praktikanten|praktikum|praktika|ausbildung|"
    r"auszubildende|azubi|duales studium|masterand|bachelorand|diplomand|"
    r"abschlussarbeit|bachelorarbeit|masterarbeit|lehrling|trainee-programm|"
    r"stagiaire|alternance|alternant|alternante|apprenti|apprentie|"
    r"contrat de professionnalisation|becario|becaria|prácticas|estágio|"
    r"estagiário|tirocinio|tirocinante|stagiair|afstudeerder|praktikplats|"
    r"traineeprogram|lærling|laerling"
)

STAGE_INTERN_FRAGMENT = (
    r"^stage(?!\s+(?:manager|technician|hand|crew|director|designer|lighting))\b"
)

NON_ENGLISH_INTERN_RE_FRAGMENT = (
    rf"\b(?:{NON_ENGLISH_INTERN_TERMS})\b|{STAGE_INTERN_FRAGMENT}"
)

SENIORITY_PATTERNS: list[tuple[str, str]] = [
    (
        r"\b(?:intern(?:ship)?s?|co[-–—]?ops?|trainees?|apprentice(?:ship)?s?|"
        r"working students?|(?:master'?s?|bachelor'?s?|diploma)\s{1,3}thesis)\b",
        "internship",
    ),
    (NON_ENGLISH_INTERN_RE_FRAGMENT, "internship"),
    (r"\b(?:graduate|new[- ]?grad|grad)\b", "entry"),
    (r"\b(?:entry[- ]?level|early[- ]?career|junior|jr\.?)\b", "entry"),
    (
        r"\b(manager|director|vp\b|vice president|chief|head of|leiter|leitung|"
        r"geschäftsführer|abteilungsleiter|teamleiter|responsable|directeur|"
        r"directrice|chef d'équipe|jefe|direttore|chef de projet)",
        "manager",
    ),
    (r"\b(lead|principal|staff|distinguished|fellow)\b", "lead"),
    (r"\b(senior|snr\.?|sr\.?|leitender|erfahrener|sénior|señor)\b", "senior"),
]

VALID_JOB_TYPES = frozenset({"full-time", "part-time", "contract", "temporary"})

JOB_TYPE_PATTERNS: list[tuple[str, str]] = [
    (r"\bpart[- ]?time\b|\bteilzeit\b|\btemps partiel\b|\bdeltid\b|\bdeeltijd\b", "part-time"),
    (
        r"\bfull[- ]?time\b|\bvollzeit\b|\bunbefristet\b"
        r"|\btemps plein\b|\bheltid\b|\bvoltijd\b|\bcdi\b",
        "full-time",
    ),
    (
        r"^\s{0,3}contract\s{0,3}$"
        r"|\bcontract\s{1,3}(?:position|role|opportunity|job|employment|work|eng|assignment|engagement|basis|worker)\b"
        r"|\bcontractor\b|\bfreelance\b|\bcontingent\b(?!\s{1,3}(?:upon|on)\b)"
        r"|\bc2h\b|\bc2c\b|\bcorp[- ]to[- ]corp\b|\bw-?2\s{1,3}contract\b|\b1099\b",
        "contract",
    ),
    (
        r"\btemporary\b|\btemp[- ]to[- ]perm\b|\bfixed[- ]?term\b|\blimited[- ]?term\b"
        r"|\bseasonal\b|\bbefristet\b|\bcdd\b",
        "temporary",
    ),
    (
        r"\bpermanent\b(?!\s{1,3}residen)|\bregular\s{0,3}[-–—]\s{0,3}permanent\b",
        "full-time",
    ),
    (r"\bvolunteer\b", "volunteer"),
]

JOB_TYPE_TITLE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"\b(?:part[- ]?time|teilzeit|temps partiel|deltid|deeltijd)\b",
            re.IGNORECASE,
        ),
        "part-time",
    ),
    (
        re.compile(r"(?:^|[\s(\[/-])PT(?:$|[\s)\],/-])"),
        "part-time",
    ),
    (
        re.compile(
            r"\b(?:contract(?:or)?|freelance|contingent|c2h|c2c|corp[- ]to[- ]corp|1099)\b"
            r"(?!\s{1,3}(?:upon|on|manager|management|administrator|administration|"
            r"specialist|negotiator|analyst|lawyer|attorney|counsel|compliance)\b)",
            re.IGNORECASE,
        ),
        "contract",
    ),
    (
        re.compile(
            r"\b(?:temporary|temp|temp[- ]to[- ]perm|fixed[- ]?term|limited[- ]?term|"
            r"ftc|seasonal|maternity cover|parental cover|befristet|cdd)\b",
            re.IGNORECASE,
        ),
        "temporary",
    ),
    (
        re.compile(
            r"\b(?:full[- ]?time|vollzeit|unbefristet|temps plein|heltid|voltijd|cdi)\b",
            re.IGNORECASE,
        ),
        "full-time",
    ),
    (
        re.compile(r"(?:^|[\s(\[/-])FT(?:$|[\s)\],/-])"),
        "full-time",
    ),
]

JOB_TYPE_STRUCTURED_RE = re.compile(
    r"\b(?:employment|job|position|role|work|worker|contract|engagement)"
    r"\s{1,3}(?:type|status|classification|schedule|basis)"
    r"(?:\s{1,3}reference)?\s{0,3}[:\-–—]\s{0,3}([^\n]{1,60})",
    re.IGNORECASE,
)

JOB_TYPE_BOTH_RE = re.compile(
    r"\bfull[- ]?time\b.{0,20}\bpart[- ]?time\b|\bpart[- ]?time\b.{0,20}\bfull[- ]?time\b",
    re.IGNORECASE,
)

JOB_TYPE_DESC_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"\b(?:this is a|is a|seeking a|looking for a|hiring a|for a|as a|are)\s{1,3}"
            r"(?:[\w/-]{1,20}\s{1,3}){0,2}?part[- ]?time\b"
            r"|\bpart[- ]?time\s{1,3}(?:position|role|opportunity|job|employment|employee|"
            r"basis|hours|schedule|work|shift|status|staff|contract|engagement|assignment|"
            r"internship|co[-–—]?op)\b"
            r"|\b(?:teilzeit|temps partiel|deltid|deeltijd)\b",
            re.IGNORECASE,
        ),
        "part-time",
    ),
    (
        re.compile(
            r"\b(?:this is a|is a|for a|as a)\s{1,3}(?:[\w/-]{1,20}\s{1,3}){0,2}?"
            r"(?:contract|contractor|freelance|contingent)\s{1,3}"
            r"(?:position|role|opportunity|job|assignment|engagement|basis|work|worker)\b"
            r"|\b(?:contract|freelance|contingent)\s{1,3}"
            r"(?:position|role|opportunity|job|employment|assignment|engagement|duration|"
            r"basis|worker|work)\b"
            r"|\b(?:freelance\s{1,3}(?:engineer|designer|developer|specialist|technician|"
            r"producer|mixer)|w-?2\s{1,3}contract|corp[- ]to[- ]corp|c2c|c2h|"
            r"1099\s{1,3}contract)\b",
            re.IGNORECASE,
        ),
        "contract",
    ),
    (
        re.compile(
            r"\b(?:this is a|is a|for a|as a)\s{1,3}(?:[\w/-]{1,20}\s{1,3}){0,2}?"
            r"(?:temporary|fixed[- ]?term|limited[- ]?term|seasonal)\b"
            r"|\b(?:temporary|fixed[- ]?term|limited[- ]?term|seasonal)\s{1,3}"
            r"(?:position|role|opportunity|job|employment|contract|assignment|engagement|"
            r"basis|worker|employee|staff|cover)\b"
            r"|\b(?:temp[- ]to[- ]perm|maternity cover|parental cover|parental leave cover|"
            r"befristet|cdd)\b",
            re.IGNORECASE,
        ),
        "temporary",
    ),
    (
        re.compile(
            r"\b(?:this is a|is a|seeking a|looking for a|hiring a|for a|as a|are)\s{1,3}"
            r"(?:[\w/-]{1,20}\s{1,3}){0,2}?full[- ]?time\b"
            r"|\bfull[- ]?time\s{1,3}(?:position|role|opportunity|job|employment|employee|"
            r"basis|hours|schedule|work|in[- ]office|in the office|onsite|on[- ]site|"
            r"remote|hybrid|permanent|regular|salaried|exempt|non[- ]?exempt|staff|"
            r"contract|engagement|internship|co[-–—]?op)\b"
            r"|\b(?:work|working|available to work|expected to work|commit to)"
            r"\s{1,3}full[- ]?time\b"
            r"|\bpermanent\s{1,3}(?:position|role|opportunity|job|employment|employee|"
            r"contract|full[- ]?time|staff)\b"
            r"|\bregular\s{0,3}[-–—]\s{0,3}permanent\b|\bregular\s{1,3}full[- ]?time\b"
            r"|\b(?:vollzeit|unbefristet|temps plein|heltid|voltijd|cdi)\b",
            re.IGNORECASE,
        ),
        "full-time",
    ),
]

JOB_TYPE_HOURS_FULL_RE = re.compile(
    r"\b(?:3[5-9]|40)(?:[.,]5)?\s{0,3}(?:(?:[-–—]|\bto\b)\s{0,3}(?:40|45)\s{0,3})?"
    r"(?:(?:hours|hrs)\s{0,3}(?:per|/|a)\s{0,3}(?:week|wk)|stunden)\b",
    re.IGNORECASE,
)

JOB_TYPE_HOURS_PART_RE = re.compile(
    r"\b(?:1[0-9]|2[0-9])\s{0,3}(?:(?:[-–—]|\bto\b)\s{0,3}(?:2[0-9]|30)\s{0,3})?"
    r"(?:hours|hrs)\s{0,3}(?:per|/|a)\s{0,3}(?:week|wk)\b",
    re.IGNORECASE,
)

JOB_TYPE_STANDALONE_LINE_RE: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"(?:^|\n)\s{0,4}part[- ]?time(?:\s{0,3}[|•·\-–—,]\s{0,3}[^\n]{0,40})?\s{0,4}(?:$|\n)",
            re.IGNORECASE,
        ),
        "part-time",
    ),
    (
        re.compile(
            r"(?:^|\n)\s{0,4}(?:contract|contractor|freelance)"
            r"(?:\s{0,3}[|•·\-–—,]\s{0,3}[^\n]{0,40})?\s{0,4}(?:$|\n)",
            re.IGNORECASE,
        ),
        "contract",
    ),
    (
        re.compile(
            r"(?:^|\n)\s{0,4}(?:temporary|fixed[- ]?term|seasonal)"
            r"(?:\s{0,3}[|•·\-–—,]\s{0,3}[^\n]{0,40})?\s{0,4}(?:$|\n)",
            re.IGNORECASE,
        ),
        "temporary",
    ),
    (
        re.compile(
            r"(?:^|\n)\s{0,4}full[- ]?time(?:\s{0,3}[|•·\-–—,]\s{0,3}[^\n]{0,40})?\s{0,4}(?:$|\n)",
            re.IGNORECASE,
        ),
        "full-time",
    ),
]

JOB_TYPE_FALLBACK_DESC_RE: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bpart[- ]?time\b", re.IGNORECASE), "part-time"),
    (re.compile(r"\bfull[- ]?time\b", re.IGNORECASE), "full-time"),
]

JOB_TYPE_DISQUALIFYING_CONTEXT_RE = re.compile(
    r"\bfull[- ]?time\s{1,3}(?:and|or|/)\s{1,3}part[- ]?time\b"
    r"|\bpart[- ]?time\s{1,3}(?:and|or|/)\s{1,3}full[- ]?time\b"
    r"|\bfull[- ]?time\s{1,3}(?:student|students|undergraduate|graduate|"
    r"degree|program|study|enrollment)\b"
    r"|\benrolled\s{1,3}full[- ]?time\b"
    r"|\bfull[- ]?time\s{1,3}(?:employee\s{1,3})?benefits\b"
    r"|\bbenefits(?:\s{1,3}package)?\s{1,3}(?:for|to)\s{1,3}"
    r"(?:(?:our|eligible|all)\s{1,3})?full[- ]?time\b"
    r"|\beligible\s{1,3}full[- ]?time\b"
    r"|\boffered\s{1,3}to\s{1,3}(?:all\s{1,3})?(?:[\w-]{1,20}\s{1,3}){0,2}?full[- ]?time\b"
    r"|\bfor\s{1,3}all\s{1,3}(?:[\w-]{1,20}\s{1,3}){0,2}?full[- ]?time\b"
    r"|\brewards\s{1,3}packages\s{1,3}to\s{1,3}full[- ]?time\b"
    r"|\bbenefits\s{1,3}do\s{1,3}not\s{1,3}apply\b"
    r"|\bemployees\s{1,3}(?:and|or)\s{1,3}contingent\s{1,3}workers?\b"
    r"|\bemployee\s{1,3}or\s{1,3}contingent\s{1,3}worker\b"
    r"|\b(?:federal|government|defense|third[- ]?party|independent)\s{1,3}contractor\b"
    r"|\bvevraa\b|\baffirmative\s{1,3}action\b|\bequal\s{1,3}(?:employment\s{1,3})?opportunity\b"
    r"|\bcontract\s{1,3}manufactur\w*\b"
    r"|\bpermanent\s{1,3}residen\w*\b"
    r"|\bcontingent\s{1,3}(?:upon|on)\b"
    r"|\b(?:prior|previous|years?\s{1,3}of)\s{1,3}"
    r"(?:[\w-]{1,20}\s{1,3}){0,2}?(?:full|part)[- ]?time\b"
    r"|\bworking\s{1,3}\d{1,2}\s{1,3}or\s{1,3}more\s{1,3}hours\b"
    r"|\bauch\s{1,3}in\s{1,3}teilzeit\b|\bteilzeit\s{1,3}m[öo]glich\b"
    r"|\bin\s{1,3}teilzeit\s{1,3}besetzt\b",
    re.IGNORECASE,
)

REMOTE_PATTERNS = re.compile(
    r"\b(remote|work from home|wfh|work anywhere|distributed team|telecommut)",
    re.IGNORECASE,
)

REMOTE_NOUN = re.compile(
    r"\bremote[- ](?:desktop|control|sensing|monitoring|pilot|support|access)\b",
    re.IGNORECASE,
)

REMOTE_ROLE_DESCRIPTION = re.compile(
    r"\b(?:fully|100%|us|u\.s\.)[- ]?remote\b"
    r"|\bremote[- ](?:role|position|job|opportunity|based|first)\b"
    r"|\bremote (?:within|anywhere|in the us|in the u\.s)"
    r"|\b(?:location|based|work location)\s*:\s*remote\b"
    r"|(?<!site )(?<!person )\bor remote\b"
    r"|\bremote\s*(?:,|[-\u2013\u2014])\s*(?:united|us\b|usa\b)"
    r"|\b(?:role|position|job) (?:is|can be|will be) (?:a )?(?:fully )?remote\b"
    r"|\bopen to remote\b"
    r"|\btelecommut",
    re.IGNORECASE,
)

REMOTE_NEGATION = re.compile(r"\b(?:not|no|never|variety)\b", re.IGNORECASE)

AUDIO_TITLE_STRONG = re.compile(
    r"\b(audio|sound|acoustic(?:s|al)?|dsp|signal processing|transducer|loudspeaker|"
    r"microphone|hearing aid|audiolog\w*|audiologist|live sound|foh|"
    r"front of house|mixing|mastering|game audio|sound design|voice|speech|"
    r"sonar|a/v|audio-?visual)\b",
    re.IGNORECASE,
)

AUDIO_TITLE_WEAK = re.compile(
    r"\b(music\w*|midi|synth\w*|studio\w*|daw|vinyl|guitar\w*|drum\w*|hearing|"
    r"listening|psychoacoustic|speaker\w*|noise|vibration|nvh)\b",
    re.IGNORECASE,
)

AUDIO_TITLE_STRONG_INTL = re.compile(
    r"(?:akustik|akustisch|lautsprecher|tontechnik|tontechniker|tonstudio|"
    r"tonmeister|hörgerät|hoergeraet|hörsystem|hörakustik|hörlösung|hoerloesung|"
    r"hörimplantat|cochlea-?implantat|mikrofon|kopfhörer|"
    r"sprachverarbeitung|audiotechnik|beschallung|acoustique|acoustiqu|"
    r"haut-parleur|hautparleur|sonorisation|audioproth|acústic|acustic|"
    r"altavoz|altavoces|altoparlante|sonido|audición|akoestisch|luidspreker|"
    r"geluid|högtalare|ljudtekni|ljuddesign|ljudingenjör|højttaler|høyttaler|"
    r"lydtekni|lydingeniør|lyddesign|akustiikka|kaiutin|äänitekni|"
    r"(?<!ultra)schall)",
    re.IGNORECASE,
)

AUDIO_TITLE_WEAK_INTL = re.compile(
    r"(?:musik|musique|musica|música|geräusch|lärm|schwingung|buller|bruit|"
    r"ruido|rumore|vibración|vibrazione|psychoakustik|psykoakustik|luisteren|"
    r"hörtest)",
    re.IGNORECASE,
)

AUDIO_ANCHOR_INTL = AUDIO_TITLE_STRONG_INTL


def _anchor_hit(text: str) -> bool:
    return bool(AUDIO_ANCHOR.search(text) or AUDIO_ANCHOR_INTL.search(text))


AUDIO_DESC_STRONG = re.compile(
    r"\b(audio|acoustic(?:s|al)?|dsp|loudspeakers?|microphones?|transducers?|"
    r"audiolog\w*|audiologist|hearing aid|hearing instrument|hearing science|"
    r"beamforming|noise cancellation|echo cancellation|active noise|"
    r"spatial audio|spatial sound|psychoacoustic|hrtf|audio signal|"
    r"audio system|audio processing|audio quality|audio performance|"
    r"audio hardware|audio firmware|audio software|audio algorithm|"
    r"audio measurement|audio test|audio tuning|audio capture|"
    r"audio product|audio device|audio engineering|audio design|"
    r"juce|vst3?|aax|wasapi|core ?audio)\b",
    re.IGNORECASE,
)

AUDIO_DESC_WEAK = re.compile(
    r"\b(sound|voice|speech|hearing|listening|music\w*|recording studio|"
    r"studio monitor|studio engineer|mixing studio|mastering studio|"
    r"mixing|mastering|daw|noisy|noise|vibration|nvh|speakers?)\b",
    re.IGNORECASE,
)

TALENT_POOL_TITLE = re.compile(
    r"(?:is growing its .{1,60} team\b|"
    r"\btalent (?:pool|community|network)\b|"
    r"\bjoin our talent\b|"
    r"\b(?:speculative|unsolicited|spontaneous) application\b|"
    r"\b(?:open|general) applications?\b|"
    r"\bexpression of interest\b)",
    re.IGNORECASE,
)

CLINICAL_HEARING_TITLE = re.compile(
    r"\baudiologist\b|"
    r"\bdoctor of audiology\b|"
    r"\baudiology (?:extern|technician|assistant)\b|"
    r"\bhearing (?:(?:care|instrument|aid)s? )?(?:professional|specialist|practitioner|"
    r"trainee|dispenser|consultant|provider|advisor|technician|audiologist)\b|"
    r"\bhearing wellness advisor\b|"
    r"\bclinician\b|"
    r"\bpatient care (?:specialist|coordinator|representative|associate)\b|"
    r"\bcommunicative disorders assistant\b|"
    r"\bspeech (?:therapist|pathologist)\b|"
    r"audioproth[ée]siste|audioprotesista|audiolog[íi]a|audiologista|audionom|"
    r"h[öo]r\w{0,12}akustiker|audioloog",
    re.IGNORECASE,
)

CLINICAL_EXEMPT = re.compile(
    r"\b(?:research|scientist|engineer|engineering|dsp|signal|algorithm|firmware|"
    r"embedded|software|acoustic|acoustics|validation|verification|development|"
    r"design)\b",
    re.IGNORECASE,
)


def is_clinical_hearing_title(title: str) -> bool:
    return bool(CLINICAL_HEARING_TITLE.search(title)) and not CLINICAL_EXEMPT.search(
        title
    )

SHIFT_WORK_TITLE = re.compile(
    r"\b(?:1st|2nd|3rd|first|second|third|night|weekend)\s+shift\b", re.IGNORECASE
)

DSP_WORD = re.compile(r"\bdsp\b", re.IGNORECASE)


def is_shift_work_dsp_title(title: str) -> bool:
    if not SHIFT_WORK_TITLE.search(title) or not DSP_WORD.search(title):
        return False
    rest = DSP_WORD.sub(" ", title)
    return not any(
        pattern.search(rest)
        for pattern in (
            AUDIO_TITLE_STRONG,
            AUDIO_TITLE_STRONG_INTL,
            AUDIO_TITLE_WEAK,
            AUDIO_TITLE_WEAK_INTL,
        )
    )


NEGATIVE_SIGNALS = re.compile(
    r"(architect of record|interior design|building design|k-12 education|"
    r"higher education studio|entertainment release|linear channel)",
    re.IGNORECASE,
)

NEGATIVE_SIGNAL_PENALTY = 45

AUDIO_DOMAIN = (
    r"(?:audio|acoustic\w*|psychoacoustic\w*|microphones?|loudspeakers?|transducers?|"
    r"hearing aids?|speech enhancement|"
    r"(?:active )?noise cancell?ation|echo cancell?ation)\b"
)

AUDIO_REQUIREMENT = re.compile(
    r"\b(?:(?:experience|expertise|background|knowledge|proficiency|familiarity|"
    r"understanding)\s+(?:in|with|of|on|working (?:in|with|on))\s+"
    r"|\d+\+?\s*years?\s+(?:of\s+)?)"
    r"(?:(?!and\b|or\b)[\w/&+-]+ ){0,3}?" + AUDIO_DOMAIN,
    re.IGNORECASE,
)

AUDIO_REQUIREMENT_BONUS = 45

AUDIO_TEAM = re.compile(
    r"\b(?:lead|leading|join|joining|manage|managing|part of|member of)\s{1,3}"
    r"(?:(?:the|our|a|an)\s{1,3})?(?:[\w'’-]{1,30}\s{1,3}){0,3}?"
    + AUDIO_DOMAIN
    + r"(?:\s{1,3}[\w&/-]{1,20}){0,4}?\s{1,3}teams?\b",
    re.IGNORECASE,
)

INFOTAINMENT_TITLE = re.compile(r"\binfotainment\b", re.IGNORECASE)

NON_AUDIO_ACOUSTIC = re.compile(
    r"\b(?:scanning\s+)?acoustic\s+microscop\w*|\bc-?sam\b|"
    r"\b(?:video\s*/\s*audio|audio\s*/\s*video|audio and video|video and audio)"
    r"\s+conferenc\w*",
    re.IGNORECASE,
)

NON_AUDIO_TITLE_PHRASES = re.compile(
    r"\bvoice of (?:the )?customers?\b|"
    r"\bmusic (?:hall|box|center|centre|factory)\b|"
    r"\b(?:house|hall) of (?:music|blues)\b",
    re.IGNORECASE,
)

NON_AUDIO_DSP_CONTEXT = re.compile(
    r"\b(?:lidar|radar|rf|imaging|image|camera|vision|video|optical|wireless|"
    r"baseband|modem|5g|lte|motor|power)\b",
    re.IGNORECASE,
)

TITLE_DSP = re.compile(r"\bdsp\b", re.IGNORECASE)

TITLE_AUDIO_WORD = re.compile(
    r"\b(?:audio|sound|acoustic\w*|speech|voice|music\w*)\b", re.IGNORECASE
)

COMPANY_NAME_SPLIT = re.compile(r"[()/]")


def relevance_title(title: str) -> str:
    cleaned = NON_AUDIO_TITLE_PHRASES.sub(" ", title)
    if NON_AUDIO_DSP_CONTEXT.search(cleaned) and not TITLE_AUDIO_WORD.search(cleaned):
        cleaned = TITLE_DSP.sub(" ", cleaned)
    return cleaned


def strip_company_name(text: str, company_name: str | None) -> str:
    if not company_name:
        return text
    for part in COMPANY_NAME_SPLIT.split(company_name):
        name = part.strip()
        if len(name) < 3 or not AUDIO_DESC_STRONG.search(name):
            continue
        text = re.sub(re.escape(name), " ", text, flags=re.IGNORECASE)
    return text

CORPORATE_ROLE = re.compile(
    r"\b(accountant|accounts? payable|accounts? receivable|paralegal|attorney|"
    r"counsel|recruiter|human resources|hr generalist|people operations|payroll|"
    r"barista|warehouse|forklift|delivery driver|truck driver|driver|real estate|"
    r"facilities|janitor|security guard|receptionist|data entry|call cent(?:er|re)|"
    r"client service administrator|"
    r"administratif|administrativ[ao]|"
    r"insurance underwriter|tax|procurement|logistics|supply chain|help desk|"
    r"fp&a|financial analyst|finance analyst|revenue manager|revenue analyst|"
    r"revenue analytics|"
    r"internal audit|legal counsel|legal innovation|"
    r"office assistant|administrative|library|plumber|electrician|carpenter|accounting|"
    r"groundskeeper|custodian|housekeeper|mailroom|switchboard|"
    r"volleyball|athletic|coach|scrum master|sports|intramural|"
    r"lecturer|instructor|teaching assistant|adjunct|professor of|"
    r"director of development|director of admissions|financial aid|"
    r"student affairs|student engagement|registrar|enrollment|"
    r"admissions|bursar|treasurer|controller|"
    r"network engineer|linux administrator|systems administrator|"
    r"database administrator|network architect|it support|it assistant|"
    r"desktop support|helpdesk|soc analyst|security analyst|"
    r"event coordinator|"
    r"talent acquisition|talent sourcer|onboarding specialist|"
    r"compensation|benefits manager|hr business partner|"
    r"project manager|project lead|program manager|"
    r"business analyst|real time analyst|"
    r"product designer|"
    r"it security|information security|"
    r"course technician|animal care|veterinary|"
    r"ecommerce|merchandising|commercial finance|"
    r"communications lead|corporate communications|"
    r"infrastructure architect|sourcing manager|"
    r"portfolio strategy|contact cent(?:er|re)|"
    r"customer enablement|strategic transformation|"
    r"vertical ai|alliances|"
    r"workforce management|pooling|"
    r"sales operations|sales enablement|recruiting coordinator|"
    r"community manager|"
    r"social media|content manager|"
    r"creative operations|"
    r"creative director|"
    r"conversion rate|"
    r"credit collections?|trade compliance|customs broker|"
    r"buyer|incoming inspection|incoming auditor|incentive plan|"
    r"office coordinator)\b",
    re.IGNORECASE,
)

PARTIAL_SCOPE_CATEGORIES = {
    "Automotive OEMs",
    "Consumer Electronics & Tech",
    "Streaming & Music Services",
    "Audio IP & Licensing",
    "Audio Retailers & Distributors",
    "Music Education Technology",
}

AGENCY_SCOPE_CATEGORIES = frozenset({"Staffing & Recruiting Agencies"})

SCOPE_THRESHOLDS = {"native": 45, "partial": 50, "all": 55}

SALES_TITLE = re.compile(
    r"\b(?:sales|account (?:manager|executive|director)|key accounts?|"
    r"business development|territory manager|channel manager|"
    r"partner manager|distributor manager)\b",
    re.IGNORECASE,
)


SCRIPT_STYLE_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)

BLOCK_TAG_RE = re.compile(
    r"</?(p|div|br|li|ul|ol|h[1-6]|section|article|tr|table|thead|tbody|blockquote|hr)"
    r"[^>]*>",
    re.IGNORECASE,
)

TAG_RE = re.compile(r"<[^>]+>")

INLINE_WHITESPACE_RE = re.compile(r"[ \t\xa0]+")

LINE_WHITESPACE_RE = re.compile(r"[ \t]*\n[ \t]*")

EXTRA_NEWLINES_RE = re.compile(r"\n{3,}")

ROLE_START_MARKERS: tuple[str, ...] = (
    "what you'll do",
    "what you will do",
    "responsibilities",
    "about the role",
    "the role",
    "your role",
    "in this role",
    "requirements",
    "qualifications",
    "what we're looking for",
    "your impact",
    "key qualifications",
    "minimum qualifications",
    "who you are",
    "the opportunity",
    "job description",
    "duties",
)

EEO_STATEMENT = "equal employment opportunit"

TRAILING_BOILERPLATE_MARKERS: tuple[str, ...] = (
    "who we are",
    "about us",
    "about the company",
    "equal opportunity employer",
    "we are an equal",
    EEO_STATEMENT,
    "eeo",
    "benefits include",
    "our benefits",
    "compensation and benefits",
    "privacy policy",
)


def category_to_scope(category: str) -> str:
    if category in AGENCY_SCOPE_CATEGORIES:
        return "all"
    return "partial" if category in PARTIAL_SCOPE_CATEGORIES else "native"


def clean_description(raw: str | None) -> Optional[str]:
    if not raw:
        return None
    text = raw
    while True:
        unescaped = html.unescape(text)
        if unescaped == text:
            break
        text = unescaped
    text = SCRIPT_STYLE_RE.sub(" ", text)
    text = BLOCK_TAG_RE.sub("\n", text)
    text = TAG_RE.sub(" ", text)
    text = INLINE_WHITESPACE_RE.sub(" ", text)
    text = LINE_WHITESPACE_RE.sub("\n", text)
    text = EXTRA_NEWLINES_RE.sub("\n\n", text)
    text = text.strip()
    return text or None


def _role_markers_end(lowered: str) -> int:
    eeo = lowered.find(EEO_STATEMENT, int(len(lowered) * 0.3))
    return eeo if eeo != -1 else len(lowered)


def _boilerplate_start(text: str) -> int:
    zone_start = int(len(text) * 0.6)
    lowered = text.lower()
    cut_at = len(text)
    for marker in TRAILING_BOILERPLATE_MARKERS:
        idx = lowered.find(marker, zone_start)
        if idx != -1 and idx < cut_at:
            cut_at = idx
    return cut_at


def _strip_trailing_boilerplate(text: str) -> str:
    return text[:_boilerplate_start(text)].rstrip()


def extract_role_text(description: str | None) -> str:
    cleaned = clean_description(description)
    if not cleaned:
        return ""

    normalized = cleaned.replace("’", "'").replace("‘", "'")
    lowered = normalized.lower()

    body_end = min(_boilerplate_start(cleaned), _role_markers_end(lowered))
    marker_idx: Optional[int] = None
    for marker in ROLE_START_MARKERS:
        pos = lowered.find(marker, 0, body_end)
        if pos != -1 and (marker_idx is None or pos < marker_idx):
            marker_idx = pos

    if marker_idx is not None:
        role_text = cleaned[marker_idx:]
    else:
        boundary = cleaned.find("\n\n")
        if boundary == -1:
            boundary = len(cleaned)
        cutoff = min(boundary, 600)
        role_text = cleaned[cutoff:].lstrip()

    role_text = _strip_trailing_boilerplate(role_text)

    if len(role_text) < 200:
        return cleaned
    return role_text


LABEL_ONLY_CATEGORIES = frozenset({"sales_marketing_cs", "business_operations"})

COMPANY_DOMAIN_CATEGORY: dict[str, str] = {
    "Automotive OEMs": "automotive_audio",
    "Car Audio": "automotive_audio",
    "Electronic Musical Instruments": "music_technology",
    "DJ Equipment": "music_technology",
    "Audio Plugins & Virtual Instruments": "music_technology",
    "DAW & Music Production Software": "music_technology",
    "Audio Interfaces & Converters": "music_technology",
}


def with_company_domain(categories: list[str], company_category: str | None) -> list[str]:
    domain = COMPANY_DOMAIN_CATEGORY.get(company_category or "")
    if domain is None or domain in categories:
        return categories
    if categories and set(categories) <= LABEL_ONLY_CATEGORIES:
        return categories
    return sorted(set(categories) | {domain})


def score_relevance(
    title: str,
    description: str | None,
    job_categories: list[str],
    audio_scope: str = "native",
    company_name: str | None = None,
) -> tuple[int, bool]:
    if TALENT_POOL_TITLE.search(title):
        return 0, False

    if is_clinical_hearing_title(title):
        return 0, False

    if is_shift_work_dsp_title(title):
        return 0, False

    score = 0
    title = relevance_title(title)

    title_strong = bool(
        AUDIO_TITLE_STRONG.search(title) or AUDIO_TITLE_STRONG_INTL.search(title)
    )
    audio_category = any(
        category not in LABEL_ONLY_CATEGORIES for category in job_categories
    )
    title_weak = bool(
        AUDIO_TITLE_WEAK.search(title)
        or AUDIO_TITLE_WEAK_INTL.search(title)
        or (audio_category and INFOTAINMENT_TITLE.search(title))
    )

    if title_strong:
        score += 60
    elif title_weak:
        score += 30

    cleaned_description = clean_description(description) or ""
    role_text = NON_AUDIO_ACOUSTIC.sub(
        " ", strip_company_name(extract_role_text(description), company_name)
    )
    role_lower = role_text.lower()[:8000]

    strong_mentions = len(AUDIO_DESC_STRONG.findall(role_lower))
    weak_mentions = len(AUDIO_DESC_WEAK.findall(role_lower))
    if strong_mentions >= 3:
        score += 35
    elif strong_mentions >= 1:
        score += 20
    elif weak_mentions >= 3:
        score += 15

    if AUDIO_REQUIREMENT.search(role_text) or AUDIO_TEAM.search(role_text):
        score += AUDIO_REQUIREMENT_BONUS

    if audio_category:
        if audio_scope == "native":
            score += 35
        else:
            score += 25

    negative_context = f"{title}\n{cleaned_description}".lower()
    negative = bool(NEGATIVE_SIGNALS.search(negative_context))
    corporate = bool(CORPORATE_ROLE.search(title))

    if audio_scope == "native" and score > 0:
        score += 10

    if negative:
        score -= NEGATIVE_SIGNAL_PENALTY

    if corporate and not title_strong:
        score -= 70

    if audio_scope == "partial" and not title_strong and SALES_TITLE.search(title):
        return 0, False

    if score <= 0:
        return 0, False

    threshold = SCOPE_THRESHOLDS.get(audio_scope, 55)
    if not title_strong and not title_weak and audio_scope != "native":
        threshold += 15
    return score, score >= threshold


CURRENCY_SYMBOLS = {"$": "USD", "£": "GBP", "€": "EUR"}

AMOUNT = r"\d{1,3}(?:[,.]\d{3}){1,3}(?:\.\d{1,2})?|\d{1,7}(?:\.\d{1,2})?"

SALARY_RANGE_RE = re.compile(
    r"(?P<cur1>[$£€]|USD|EUR|GBP|CAD|AUD|CHF|SEK|NOK|DKK)?\s{0,3}"
    rf"(?P<a>{AMOUNT})\s{{0,3}}(?P<amult>[kK])?\s{{0,3}}"
    r"(?P<sep>[-–—~]|\bto\b|\band\b)\s{0,3}"
    r"(?P<cur2>[$£€]|USD|EUR|GBP|CAD|AUD|CHF|SEK|NOK|DKK)?\s{0,3}"
    r"(?P<cur2sym>[$£€])?\s{0,3}"
    rf"(?P<b>{AMOUNT})\s{{0,3}}(?P<bmult>[kK])?"
    r"(?:\s{0,3}(?P<code>USD|EUR|GBP|CAD|AUD|CHF|SEK|NOK|DKK))?",
)

SALARY_SINGLE_RE = re.compile(
    r"(?:(?P<cur>[$£€]|USD|EUR|GBP|CAD|AUD|CHF|SEK|NOK|DKK)\s{0,3}"
    r"(?:[$£€]\s{0,3})?)?"
    rf"(?P<v>{AMOUNT})\s{{0,3}}(?P<mult>[kK])?"
    r"\s{0,3}(?P<plus>\+)?"
    r"(?:\s{0,3}(?P<code>USD|EUR|GBP|CAD|AUD|CHF|SEK|NOK|DKK))?",
)

SALARY_LEAD_RE = re.compile(
    r"salary|\bpay\b|compensation|\bwages?\b|\brate\b|\bbase\b|stipend|\bOTE\b|earn",
    re.IGNORECASE,
)
SALARY_TRAIL_RE = re.compile(
    r"^\s{0,3}(?:/|per\s)\s{0,3}(?:hour|hr|year|yr|annum)|^\s{0,3}(?:annually|hourly|salary\b|base\s{1,3}(?:pay|salary))",
    re.IGNORECASE,
)
SALARY_MONTHLY_RE = re.compile(
    r"^\s{0,3}(?:[A-Z]{3}\s{0,3})?"
    r"(?:/\s{0,3}(?:month|mo|week|wk|day)\b|per\s{1,3}(?:month|week|day)\b|"
    r"a\s{1,3}(?:month|week|day)\b|monthly|weekly|daily)",
    re.IGNORECASE,
)
SALARY_INVISIBLE_RE = re.compile("[\ufeff\u200b\u200c\u200d\u2060]")
SALARY_NOISE_RE = re.compile(
    r"coverage|insurance|revenue|raised|funding|valuation|spend|fine\b|reimburse|stipend\s{1,3}for",
    re.IGNORECASE,
)
SALARY_NOISE_WINDOW = 40
SALARY_LEAD_WINDOW = 80
SALARY_TRAIL_WINDOW = 20
SALARY_TAG_RE = re.compile(r"<[^>]{0,500}>")
DOTTED_THOUSANDS_RE = re.compile(r"^\d{1,3}(?:\.\d{3}){1,3}$")


@dataclass
class NormalizedJob:
    title: str
    url: str
    external_id: Optional[str] = None
    location: Optional[str] = None
    country: Optional[str] = None
    description: Optional[str] = None
    remote: bool = False
    job_type: Optional[str] = None
    seniority: Optional[str] = None
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None
    salary_currency: Optional[str] = None
    job_categories: list[str] = field(default_factory=list)
    posted_date: Optional[date] = None
    relevance_score: int = 0
    is_audio_related: bool = True


def detect_seniority(title: str) -> Optional[str]:
    lowered = title.lower()
    for pattern, level in SENIORITY_PATTERNS:
        if re.search(pattern, lowered):
            return level
    return "mid"


def _keyword_pattern(keywords: tuple[str, ...]) -> Optional[re.Pattern[str]]:
    if not keywords:
        return None
    escaped = sorted((re.escape(k) for k in keywords), key=len, reverse=True)
    joined = "|".join(escaped)
    return re.compile(rf"(?<!\w)(?:{joined})(?:s|es)?(?!\w)", re.IGNORECASE)


def _compile_category_patterns() -> dict[str, dict[str, Optional[re.Pattern[str]]]]:
    patterns: dict[str, dict[str, Optional[re.Pattern[str]]]] = {}
    for category_id, tiers in CATEGORY_KEYWORDS.items():
        patterns[category_id] = {
            "strong": _keyword_pattern(tiers.get("strong", ())),
            "weak": _keyword_pattern(tiers.get("weak", ())),
        }
    return patterns


CATEGORY_PATTERNS = _compile_category_patterns()

LIVE_SOUND = "live_sound_events"
LIVE_VENUE_PATTERN = _keyword_pattern(
    (
        "stage production",
        "show production",
        "load-in",
        "venue",
        "concert",
        "stage",
        "theater",
        "theatre",
        "live events",
    )
)
VENUE_AUDIO_TITLE = re.compile(r"\b(?:audio|sound)\b", re.IGNORECASE)

CATEGORY_DOMINANCE: dict[str, tuple[str, ...]] = {
    "audio_software": (
        "music_production_recording",
        "music_technology",
        "audio_systems",
        "sound_design",
    ),
    "audio_dsp_embedded": (
        "music_production_recording",
        "audio_systems",
    ),
    "audio_ee": (
        "audio_systems",
    ),
    "transducers": (
        "audio_systems",
    ),
    "microphones_recording": (
        "audio_systems",
    ),
    "audio_research": (
        "audio_systems",
    ),
    "audio_aiml": (
        "audio_research",
    ),
    "test_measurement_qa": (
        "audio_systems",
    ),
}

COMPANY_FALLBACK_HARDWARE = "hardware"
COMPANY_FALLBACK_SOFTWARE = "software"
COMPANY_FALLBACK_AIML = "aiml"
COMPANY_FALLBACK_RESEARCH = "research"

COMPANY_CATEGORY_FALLBACK: dict[str, tuple[frozenset, Optional[str]]] = {
    "Professional Audio & Live Sound": (
        frozenset({COMPANY_FALLBACK_HARDWARE, COMPANY_FALLBACK_RESEARCH}),
        None,
    ),
    "Headphones & Personal Audio": (
        frozenset({COMPANY_FALLBACK_HARDWARE, COMPANY_FALLBACK_RESEARCH}),
        None,
    ),
    "Hi-Fi & Consumer Speakers": (
        frozenset({COMPANY_FALLBACK_HARDWARE, COMPANY_FALLBACK_RESEARCH}),
        None,
    ),
    "Transducer & Driver Manufacturers": (
        frozenset({COMPANY_FALLBACK_HARDWARE, COMPANY_FALLBACK_RESEARCH}),
        "transducers",
    ),
    "Electronic Musical Instruments": (
        frozenset(
            {COMPANY_FALLBACK_HARDWARE, COMPANY_FALLBACK_SOFTWARE, COMPANY_FALLBACK_RESEARCH}
        ),
        "music_technology",
    ),
    "DJ Equipment": (
        frozenset(
            {COMPANY_FALLBACK_HARDWARE, COMPANY_FALLBACK_SOFTWARE, COMPANY_FALLBACK_RESEARCH}
        ),
        "music_technology",
    ),
    "Car Audio": (
        frozenset({COMPANY_FALLBACK_HARDWARE, COMPANY_FALLBACK_RESEARCH}),
        "automotive_audio",
    ),
    "Audio Interfaces & Converters": (
        frozenset({COMPANY_FALLBACK_HARDWARE, COMPANY_FALLBACK_RESEARCH}),
        None,
    ),
    "Hearing Aid & Hearing Tech": (
        frozenset({COMPANY_FALLBACK_HARDWARE, COMPANY_FALLBACK_RESEARCH}),
        "audiology_hearing",
    ),
    "Audio Plugins & Virtual Instruments": (
        frozenset(
            {COMPANY_FALLBACK_HARDWARE, COMPANY_FALLBACK_SOFTWARE, COMPANY_FALLBACK_RESEARCH}
        ),
        None,
    ),
    "DAW & Music Production Software": (
        frozenset(
            {COMPANY_FALLBACK_HARDWARE, COMPANY_FALLBACK_SOFTWARE, COMPANY_FALLBACK_RESEARCH}
        ),
        None,
    ),
    "Audio Middleware & SDK": (
        frozenset(
            {COMPANY_FALLBACK_HARDWARE, COMPANY_FALLBACK_SOFTWARE, COMPANY_FALLBACK_RESEARCH}
        ),
        None,
    ),
    "Smart Home & IoT Audio": (
        frozenset({COMPANY_FALLBACK_HARDWARE, COMPANY_FALLBACK_RESEARCH}),
        None,
    ),
    "Audio Semiconductors": (
        frozenset(
            {COMPANY_FALLBACK_HARDWARE, COMPANY_FALLBACK_SOFTWARE, COMPANY_FALLBACK_RESEARCH}
        ),
        None,
    ),
    "Audio Testing & Measurement": (
        frozenset(
            {COMPANY_FALLBACK_HARDWARE, COMPANY_FALLBACK_SOFTWARE, COMPANY_FALLBACK_RESEARCH}
        ),
        "test_measurement_qa",
    ),
    "AI/ML Audio": (
        frozenset({COMPANY_FALLBACK_AIML, COMPANY_FALLBACK_RESEARCH}),
        None,
    ),
    "Voice & Speech Technology": (
        frozenset({COMPANY_FALLBACK_AIML, COMPANY_FALLBACK_RESEARCH}),
        None,
    ),
}

FALLBACK_ROLE_CATEGORIES: list[tuple[re.Pattern[str], str, str]] = [
    (
        re.compile(
            r"\b(test|testing|validation|verification|quality|reliability|qa|"
            r"metrology|calibration)\b|"
            r"(?:prüf|messtechnik|qualität|qualitäts|essai|qualité|calidad|"
            r"kvalitet|mätteknik|validierung|verifikation|kalibrier|provning)",
            re.IGNORECASE,
        ),
        "test_measurement_qa",
        COMPANY_FALLBACK_HARDWARE,
    ),
    (
        re.compile(
            r"\b(firmware|embedded|dsp|signal processing)\b|"
            r"(?:eingebettet|embarqué|embarque|integrado)",
            re.IGNORECASE,
        ),
        "audio_dsp_embedded",
        COMPANY_FALLBACK_HARDWARE,
    ),
    (
        re.compile(
            r"\b(electrical|electronics?|analog|analogue|rf|hardware|pcb|"
            r"asic|fpga|vlsi|silicon|ic design)\b|"
            r"(?:elektronik|elektro|elektrisk|elektroteknik|électronique|"
            r"electronique|electrónic|elettronic|hårdvar|hardvare|maskinvare)",
            re.IGNORECASE,
        ),
        "audio_ee",
        COMPANY_FALLBACK_HARDWARE,
    ),
    (
        re.compile(
            r"\b(mechanical|industrial design|manufacturing|tooling|packaging)\b|"
            r"(?:mechanik|mechatronik|maschinenbau|mécanique|mecánic|meccanic|"
            r"werkstoff)",
            re.IGNORECASE,
        ),
        "audio_product_mechanical",
        COMPANY_FALLBACK_HARDWARE,
    ),
    (
        re.compile(
            r"\b(?:applications?\s{1,3}engineer\w*|systems?\s{1,3}engineer\w*)\b",
            re.IGNORECASE,
        ),
        "audio_systems",
        COMPANY_FALLBACK_HARDWARE,
    ),
    (
        re.compile(
            r"\b(?:applied ai|ai|ml|machine learning|deep learning|llm|llms|nlp|"
            r"data scien\w*|speech|voice)\b",
            re.IGNORECASE,
        ),
        "audio_aiml",
        COMPANY_FALLBACK_AIML,
    ),
    (
        re.compile(
            r"\b(?:research|researcher|research staff|scientist|prototyping)\b",
            re.IGNORECASE,
        ),
        "audio_research",
        COMPANY_FALLBACK_RESEARCH,
    ),
    (
        re.compile(
            r"\b(software|developer|programmer|c\+\+)\b|"
            r"(?:mjukvar|programvar|logiciel|programmier|softwareentwick|"
            r"ohjelmisto)",
            re.IGNORECASE,
        ),
        "audio_software",
        COMPANY_FALLBACK_SOFTWARE,
    ),
]

FALLBACK_AIML_ROLE_HEAD = re.compile(
    r"\b(?:engineer\w*|developer\w*|scientist\w*|researcher\w*|research staff|"
    r"architect\w*|member of technical staff|intern|co[-–—]?op|specialist)\b",
    re.IGNORECASE,
)

FALLBACK_AIML_EXCLUSIONS = re.compile(
    r"\b(?:civil|structural|architectural|building|facade|geotechnical|hvac|plumbing|"
    r"devops|site reliability|cloud|network|networking|infrastructure|"
    r"security|web|frontend|front[- ]end|backend|back[- ]end|full[- ]stack|salesforce|"
    r"sales|solutions|presales|support|field|release|erp|sap|"
    r"developer relations|developer advocate|evangelist|devrel|"
    r"growth|marketing|platform|storage)\b",
    re.IGNORECASE,
)

FALLBACK_ROLE_HEAD = re.compile(
    r"\b(engineer|engineering|developer|scientist|technician|technologist|"
    r"architect|designer)\b",
    re.IGNORECASE,
)

FALLBACK_ROLE_HEAD_INTL = re.compile(
    r"(?:ingenieur|ingénieur|ingegnere|ingeniero|ingeniera|ingenjör|ingeniør|"
    r"insinööri|entwickler|entwicklung|techniker|tekniker|technicien|"
    r"technicienne|technicus|teknikko|tecnico|técnico|konstrukteur|"
    r"konstruktör|konstruktør|wissenschaftler|architekt|architecte|"
    r"arquitecto|développeur|developpeur|desarrollador|sviluppatore|"
    r"utvecklare|udvikler|utvikler|ontwikkelaar|kehittäjä|progettista|"
    r"concepteur|chercheur|científico|suunnittelija)",
    re.IGNORECASE,
)

FALLBACK_ROLE_EXCLUSIONS = re.compile(
    r"\b(civil|structural|architectural|building|facade|geotechnical|hvac|plumbing|"
    r"data|analytics|devops|site reliability|cloud|network|networking|infrastructure|"
    r"security|web|frontend|front[- ]end|backend|back[- ]end|full[- ]stack|salesforce|"
    r"sales|solutions|presales|support|field|release|erp|sap|"
    r"developer relations|developer advocate|evangelist|devrel|"
    r"machine learning|computer vision|llm|search|growth|marketing|platform|storage)\b",
    re.IGNORECASE,
)

FALLBACK_ROLE_EXCLUSIONS_INTL = re.compile(
    r"(?:commercial|vertrieb|verkauf|ventas|vendite|"
    r"försäljning|salg|myynti|marketing|markedsføring|einkauf|beschaffung|"
    r"buchhalt|personalwesen|kundendienst|kundenservice|service client|"
    r"atención al cliente|réseau|netzwerk|sicherheit|sécurité|seguridad|"
    r"datenbank|base de données|infrastruktur)",
    re.IGNORECASE,
)


def _company_fallback_categories(title: str, company_category: str | None) -> list[str]:
    if not company_category:
        return []
    gate = COMPANY_CATEGORY_FALLBACK.get(company_category)
    if gate is None:
        return []
    allowed, domain = gate
    if FALLBACK_ROLE_EXCLUSIONS_INTL.search(title) or CORPORATE_ROLE.search(title):
        return []
    has_std_head = bool(FALLBACK_ROLE_HEAD.search(title) or FALLBACK_ROLE_HEAD_INTL.search(title))
    has_aiml_head = bool(has_std_head or FALLBACK_AIML_ROLE_HEAD.search(title))
    std_excluded = bool(FALLBACK_ROLE_EXCLUSIONS.search(title))
    aiml_excluded = bool(FALLBACK_AIML_EXCLUSIONS.search(title))
    for pattern, category_id, kind in FALLBACK_ROLE_CATEGORIES:
        if kind not in allowed:
            continue
        if kind in (COMPANY_FALLBACK_AIML, COMPANY_FALLBACK_RESEARCH):
            if not has_aiml_head or aiml_excluded:
                continue
        elif not has_std_head or std_excluded:
            continue
        if pattern.search(title):
            found = {category_id}
            if domain:
                found.add(domain)
            return sorted(found)
    return []


def _distinct_keyword_hits(
    text: str, pattern: Optional[re.Pattern[str]], require_anchor: bool
) -> set[str]:
    hits: set[str] = set()
    if pattern is None:
        return hits
    for m in pattern.finditer(text):
        keyword = m.group(0).lower()
        if keyword in hits:
            continue
        if require_anchor:
            window_start = max(0, m.start() - 200)
            window_end = m.end() + 200
            if not _anchor_hit(text[window_start:window_end]):
                continue
        hits.add(keyword)
    return hits


def _score_category(
    category_id: str, title_lower: str, role_lower: str
) -> tuple[int, bool]:
    tiers = CATEGORY_PATTERNS[category_id]
    strong_pattern = tiers["strong"]
    weak_pattern = tiers["weak"]
    anchored = category_id in ANCHORED_CATEGORIES
    title_only = category_id == "sales_marketing_cs"

    score = 0
    title_hit = False

    title_anchored = anchored and _anchor_hit(title_lower)

    if strong_pattern is not None and strong_pattern.search(title_lower):
        score += 6
        title_hit = True
    if weak_pattern is not None and weak_pattern.search(title_lower):
        score += 6 if title_anchored else 3
        title_hit = True

    if not title_only:
        strong_hits = _distinct_keyword_hits(role_lower, strong_pattern, anchored)
        if category_id == LIVE_SOUND and VENUE_AUDIO_TITLE.search(title_lower):
            strong_hits |= _distinct_keyword_hits(role_lower, LIVE_VENUE_PATTERN, False)
        if strong_hits:
            score += min(3 + (len(strong_hits) - 1), 5)

        weak_hits = _distinct_keyword_hits(role_lower, weak_pattern, anchored)
        if weak_hits:
            score += min(len(weak_hits), 2)

    return score, title_hit


def classify_categories(
    title: str, description: str | None, company_category: str | None = None
) -> list[str]:
    title_lower = title.lower()
    role_lower = extract_role_text(description).lower()[:6000]

    scored: dict[str, int] = {}
    title_hits: dict[str, bool] = {}

    for category_id in CATEGORY_KEYWORDS:
        score, title_hit = _score_category(category_id, title_lower, role_lower)
        if score >= 5:
            scored[category_id] = score
            title_hits[category_id] = title_hit

    _apply_software_override(title_lower, role_lower, company_category, scored, title_hits)
    _apply_test_override(title_lower, scored, title_hits)

    for dominant, subordinates in CATEGORY_DOMINANCE.items():
        if title_hits.get(dominant):
            for sub in subordinates:
                if sub in scored and not title_hits.get(sub):
                    scored.pop(sub, None)
                    title_hits.pop(sub, None)

    ranked = sorted(
        scored.items(),
        key=lambda item: (-item[1], 0 if title_hits.get(item[0]) else 1, item[0]),
    )
    top = ranked[:3]
    result = sorted(category_id for category_id, _ in top)
    if is_game_studio_audio_role(title, company_category) and GAME_AUDIO not in result:
        return sorted([category_id for category_id, _ in ranked[:2]] + [GAME_AUDIO])
    if (
        AUDIO_SYSTEMS in result
        and STAGE_STUDIO_CATEGORIES & set(result)
        and not _has_strong_title_hit(AUDIO_SYSTEMS, title_lower)
    ):
        result = sorted([c for c in ranked_ids(ranked) if c != AUDIO_SYSTEMS][:3])
    if is_consultancy_acoustics_role(title, company_category, result) and AV_SYSTEMS not in result:
        kept = [c for c in result if c not in CONSULTANCY_DISPLACED]
        return sorted(set(kept[:2]) | {ACOUSTICS_CONSULTING})
    if result:
        return result
    fallback = _company_fallback_categories(title, company_category)
    if fallback:
        return fallback
    if AUDIO_ENGINEER_FALLBACK_RE.search(title) and not CORPORATE_ROLE.search(title):
        return [AUDIO_SYSTEMS]
    if TECHNICAL_TITLE.search(title):
        return []
    if BUSINESS_TITLE.search(title) or CORPORATE_ROLE.search(title):
        return [BUSINESS_OPERATIONS]
    return []


ACOUSTICS_CONSULTING = "acoustics_consulting"
AUDIO_SYSTEMS = "audio_systems"
AV_SYSTEMS = "av_systems_integration"
BUSINESS_OPERATIONS = "business_operations"
AUDIO_ENGINEER_FALLBACK_RE = re.compile(
    r"\baudio\s{1,3}(?:engineer\w*|specialist|technologist)\b",
    re.IGNORECASE,
)
CONSULTANCY_CATEGORIES = frozenset({"Acoustic Consulting & Engineering"})
CONSULTANCY_DISPLACED = frozenset({"audio_systems", "transducers"})
CONSULTANCY_ENGINEER = re.compile(r"\b(?:engineer|signal processing|sonar)", re.IGNORECASE)
CONSULTANCY_ACOUSTIC_WORD = re.compile(
    r"\b(?:acoustic\w*|acoustiqu\w*|akustik\w*|akustisch\w*)",
    re.IGNORECASE,
)
CONSULTANCY_ACOUSTICS_TITLE = re.compile(r"\b(?:consult\w*|acoustical)\b", re.IGNORECASE)
STAGE_STUDIO_CATEGORIES = frozenset(
    {"music_production_recording", "live_sound_events", "sound_design", "av_systems_integration"}
)
TECHNICAL_TITLE = re.compile(
    r"\b(?:engineer\w*|engineering|software|developer|development|scientist|research\w*|"
    r"phd|doktorand\w*|akusti\w*|acousti\w*|firmware|hardware|electronics?|"
    r"programmer|architect|machine learning|ml|ai|dsp|signal)\b",
    re.IGNORECASE,
)
BUSINESS_TITLE = re.compile(
    r"\b(?:chief (?:financial|operating|executive|people)|cfo|coo|ceo|finance|financial|"
    r"controller|bookkeep\w*|treasury|erp|it business|business applications?|"
    r"talent|people partner|hr|executive assistant|assistant to|coordinator|"
    r"sustainability|maintenance|change management|instructional design|operations|"
    r"transport|customs|commodity|value engineering|industriali[sz]ation|knowledge manager|"
    r"voice of (?:the )?consumer|property|product manag\w*|produktmanag\w*|"
    r"program manag\w*|project manag\w*|market development|strategy|"
    r"packer|assembler|production worker|operator|buyer|planner|purchas\w*|"
    r"royalt\w*|rights|licensing|copywriter|content (?:associate|designer|strateg\w*)|"
    r"data (?:analyst|engineer|scientist)|analytics|business intelligence|"
    r"ux|ui|user experience|designer|producer|director|manager|lead|head of|vp|"
    r"vice president|president|intern|internship|praktikum|stagiaire|co-?op)\b",
    re.IGNORECASE,
)


def _has_strong_title_hit(category_id: str, title_lower: str) -> bool:
    pattern = CATEGORY_PATTERNS[category_id]["strong"]
    return bool(pattern is not None and pattern.search(title_lower))


def ranked_ids(ranked: list[tuple[str, int]]) -> list[str]:
    return [category_id for category_id, _ in ranked]


def is_consultancy_acoustics_role(
    title: str, company_category: str | None, found: list[str]
) -> bool:
    if company_category not in CONSULTANCY_CATEGORIES:
        return False
    if CONSULTANCY_ACOUSTIC_WORD.search(title) and not CONSULTANCY_ENGINEER.search(title):
        return True
    return bool(found) and bool(CONSULTANCY_ACOUSTICS_TITLE.search(title))


GAME_AUDIO = "game_audio_interactive"
GAME_STUDIO_CATEGORIES = frozenset({"Gaming, VR & Immersive Audio"})
GAME_AUDIO_TITLE = re.compile(
    r"\b(?:audio|sound|music|composer|foley|dialogue|voice[- ]?over|wwise|fmod)\b",
    re.IGNORECASE,
)


def is_game_studio_audio_role(title: str, company_category: str | None) -> bool:
    return company_category in GAME_STUDIO_CATEGORIES and bool(GAME_AUDIO_TITLE.search(title))


SOFTWARE_TITLE_RE = re.compile(
    r"\b(?:software(?:\s{1,3}[\w/&+-]{1,25}){0,2}\s{1,3}"
    r"(?:engineer\w*|developer\w*|architect\w*|programmer\w*)|"
    r"software development|software programming|firmware engineer\w*)\b",
    re.IGNORECASE,
)


def _apply_software_override(
    title_lower: str,
    role_lower: str,
    company_category: Optional[str],
    scored: dict[str, int],
    title_hits: dict[str, bool],
) -> None:
    if not SOFTWARE_TITLE_RE.search(title_lower):
        return
    replaced = False
    for cat in ("music_production_recording", "music_technology"):
        if cat in scored:
            scored.pop(cat)
            title_hits.pop(cat, None)
            replaced = True
    inverted = not scored and _anchor_hit(title_lower)
    native_desc = (
        not scored
        and bool(role_lower)
        and company_category not in PARTIAL_SCOPE_CATEGORIES
        and company_category not in AGENCY_SCOPE_CATEGORIES
        and (
            (bool(company_category) and len(AUDIO_DESC_STRONG.findall(role_lower)) >= 1)
            or len(AUDIO_DESC_STRONG.findall(role_lower)) >= 2
        )
    )
    if replaced or inverted or native_desc:
        scored["audio_software"] = max(scored.get("audio_software", 0), 6)
        title_hits["audio_software"] = True


TEST_ROLE_SUBJECT = (
    r"test|testing|qa|quality|validation|verification|metrology|calibration|"
    r"reliability|essais|messtechnik|prüf\w*"
)

TEST_ROLE_HOLDER = (
    r"engineer|engineering|technician|manager|specialist|analyst|lead|developer|"
    r"scientist|architect|director|ingénieur|ingenieur|techniker|technicien\w*"
)

TEST_ROLE_TITLE_RE = re.compile(
    rf"\b(?:{TEST_ROLE_SUBJECT})\b[\w\s/&,()+-]{{0,40}}?\b(?:{TEST_ROLE_HOLDER})\b"
    rf"|\b(?:{TEST_ROLE_HOLDER})\b[\w\s/&,()+-]{{0,40}}?\b(?:{TEST_ROLE_SUBJECT})\b",
    re.IGNORECASE,
)


def _apply_test_override(
    title_lower: str, scored: dict[str, int], title_hits: dict[str, bool]
) -> None:
    if not scored:
        return
    if not TEST_ROLE_TITLE_RE.search(title_lower):
        return
    scored["test_measurement_qa"] = max(scored.get("test_measurement_qa", 0), 6)
    title_hits["test_measurement_qa"] = True


def _parse_number(raw: str) -> int:
    if DOTTED_THOUSANDS_RE.match(raw):
        return int(raw.replace(".", ""))
    cleaned = raw.replace(",", "")
    return int(float(cleaned))


def _annualize(value: int) -> int:
    if 15 <= value < 200:
        return value * 2080
    return value


def _plausible_annual(value: int) -> bool:
    return 10_000 <= value <= 2_000_000


def _salary_text(text: str) -> str:
    stripped = SALARY_TAG_RE.sub(" ", html.unescape(text))
    unescaped = SALARY_INVISIBLE_RE.sub("", html.unescape(stripped))
    return " ".join(unescaped.split())


def parse_salary(text: str | None) -> tuple[Optional[int], Optional[int], Optional[str]]:
    if not text:
        return None, None, None
    plain = _salary_text(text)
    rejected_spans: list[tuple[int, int]] = []
    for match in SALARY_RANGE_RE.finditer(plain):
        if _is_monthly(match, plain):
            rejected_spans.append((match.start(), match.end()))
            continue
        found = _range_salary(match, plain)
        if found is not None:
            return found
    for match in SALARY_SINGLE_RE.finditer(plain):
        if any(start <= match.start() < end for start, end in rejected_spans):
            continue
        found = _single_salary(match, plain)
        if found is not None:
            return found
    return None, None, None


def _range_salary(
    match: re.Match[str], text: str
) -> tuple[Optional[int], Optional[int], Optional[str]] | None:
    if _is_monthly(match, text):
        return None
    noise = text[max(0, match.start() - SALARY_NOISE_WINDOW):match.start()]
    if SALARY_NOISE_RE.search(noise):
        return None
    cur2 = match.group("cur2") or match.group("cur2sym")
    has_context = bool(
        match.group("cur1")
        or cur2
        or match.group("code")
        or match.group("amult")
        or match.group("bmult")
    )
    if not has_context and not _has_salary_lead(match, text):
        return None
    if match.group("sep").lower() == "and" and not (match.group("cur1") or cur2):
        return None
    low = _parse_number(match.group("a"))
    high = _parse_number(match.group("b"))
    if match.group("amult"):
        low *= 1000
    elif low < 1000 and match.group("bmult"):
        low *= 1000
    if match.group("bmult"):
        high *= 1000
    elif high < 1000 and match.group("amult"):
        high *= 1000
    if not has_context and (low < 10_000 or high < 10_000):
        return None
    low = _annualize(low)
    high = _annualize(high)
    if _plausible_annual(low) and _plausible_annual(high) and high >= low:
        return low, high, _resolve_currency(match.group("cur1") or cur2, match.group("code"))
    return None


def _single_salary(
    match: re.Match[str], text: str
) -> tuple[Optional[int], Optional[int], Optional[str]] | None:
    if not (match.group("cur") or match.group("code")):
        return None
    if _is_monthly(match, text):
        return None
    trail = text[match.end():match.end() + SALARY_TRAIL_WINDOW]
    if not (_has_salary_lead(match, text) or SALARY_TRAIL_RE.search(trail)):
        return None
    noise = text[max(0, match.start() - SALARY_NOISE_WINDOW):match.start()]
    if SALARY_NOISE_RE.search(noise):
        return None
    value = _parse_number(match.group("v"))
    if match.group("mult"):
        value *= 1000
    value = _annualize(value)
    if _plausible_annual(value):
        return value, None, _resolve_currency(match.group("cur"), match.group("code"))
    return None


def _has_salary_lead(match: re.Match[str], text: str) -> bool:
    lead = text[max(0, match.start() - SALARY_LEAD_WINDOW):match.start()]
    return SALARY_LEAD_RE.search(lead) is not None


def _is_monthly(match: re.Match[str], text: str) -> bool:
    trail = text[match.end():match.end() + SALARY_TRAIL_WINDOW]
    return SALARY_MONTHLY_RE.search(trail) is not None


def _resolve_currency(symbol: str | None, code: str | None) -> Optional[str]:
    if code:
        return code.upper()
    if symbol:
        return CURRENCY_SYMBOLS.get(symbol, symbol)
    return None


def normalize_job_type(text: str | None) -> Optional[str]:
    if not text:
        return None
    lowered = text.lower()
    for pattern, job_type in JOB_TYPE_PATTERNS:
        if re.search(pattern, lowered):
            return job_type
    return None


def _job_type_sentence(text: str, start: int, end: int) -> str:
    left = max(text.rfind("\n", 0, start), text.rfind(". ", 0, start), 0)
    right_nl = text.find("\n", end)
    right_dot = text.find(". ", end)
    candidates = [pos for pos in (right_nl, right_dot) if pos != -1]
    right = min(candidates) if candidates else min(len(text), end + 120)
    return text[left:min(right, end + 140)]


def _match_guarded_job_type(
    text: str, patterns: list[tuple[re.Pattern[str], str]]
) -> Optional[str]:
    for pattern, job_type in patterns:
        for match in pattern.finditer(text):
            sentence = _job_type_sentence(text, match.start(), match.end())
            if JOB_TYPE_DISQUALIFYING_CONTEXT_RE.search(sentence):
                continue
            return job_type
    return None


def _infer_job_type_from_description(description: Optional[str]) -> Optional[str]:
    cleaned = clean_description(description)
    if not cleaned:
        return None
    window = cleaned[:12000]

    for match in JOB_TYPE_STRUCTURED_RE.finditer(window):
        value = match.group(1).strip()
        if JOB_TYPE_BOTH_RE.search(value):
            continue
        found = normalize_job_type(value)
        if found in VALID_JOB_TYPES:
            return found

    body = _strip_trailing_boilerplate(window)
    if len(body) < 200:
        body = window

    found = _match_guarded_job_type(body, JOB_TYPE_DESC_PATTERNS)
    if found in VALID_JOB_TYPES:
        return found

    found = _match_guarded_job_type(body, JOB_TYPE_STANDALONE_LINE_RE)
    if found in VALID_JOB_TYPES:
        return found

    for hours_re, job_type in (
        (JOB_TYPE_HOURS_PART_RE, "part-time"),
        (JOB_TYPE_HOURS_FULL_RE, "full-time"),
    ):
        for match in hours_re.finditer(body):
            sentence = _job_type_sentence(body, match.start(), match.end())
            if JOB_TYPE_DISQUALIFYING_CONTEXT_RE.search(sentence):
                continue
            return job_type

    return _match_guarded_job_type(body, JOB_TYPE_FALLBACK_DESC_RE)


def infer_job_type(
    title: str,
    description: Optional[str],
    existing: Optional[str] = None,
) -> Optional[str]:
    if existing:
        normalized = normalize_job_type(existing)
        if normalized in VALID_JOB_TYPES:
            return normalized

    if title:
        for pattern, job_type in JOB_TYPE_TITLE_PATTERNS:
            if pattern.search(title):
                return job_type

    return _infer_job_type_from_description(description)


def detect_remote(
    location: str | None, title: str, description: str | None
) -> bool:
    for candidate in (location, title):
        if candidate and REMOTE_PATTERNS.search(REMOTE_NOUN.sub(" ", candidate)):
            return True
    if description:
        return describes_remote_role(description[:3000])
    return False


def describes_remote_role(description: str) -> bool:
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>|&nbsp;", " ", description))
    for match in REMOTE_ROLE_DESCRIPTION.finditer(text):
        sentence_start = max(text.rfind(". ", 0, match.start()), 0)
        sentence = text[sentence_start:match.end() + 60]
        if not REMOTE_NEGATION.search(sentence):
            return True
    return False


AVAILABLE_IN_LOCATIONS = re.compile(
    r"^(?:available in \d{1,4} locations?\s{0,3}){1,4}$", re.IGNORECASE
)


def clean_location(location: str | None) -> Optional[str]:
    if not location:
        return None
    cleaned = re.sub(r"\s+", " ", re.sub(r"<[^<>]{0,200}>", " ", location)).strip(" ,;-")
    if AVAILABLE_IN_LOCATIONS.match(cleaned):
        return "Multiple locations"
    return cleaned or None


def load_valid_category_ids(path: Path) -> set[str]:
    with path.open(encoding="utf-8") as fh:
        data = json.load(fh)
    return {c["id"] for c in data["job_categories"]}


class Normalizer:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.valid_ids: set[str] | None = None
        categories_path = settings.data_dir / "audio_job_categories.json"
        try:
            self.valid_ids = load_valid_category_ids(categories_path)
        except OSError:
            logger.warning("categories file missing at %s", categories_path)

    def normalize(
        self,
        raw: RawJob,
        audio_scope: str = "native",
        company_category: str | None = None,
        company_name: str | None = None,
    ) -> NormalizedJob:
        if raw.salary_min or raw.salary_max:
            salary_min, salary_max = raw.salary_min, raw.salary_max
            salary_currency = raw.salary_currency
        else:
            salary_text = " ".join(
                part for part in (raw.title, raw.description) if part
            )
            salary_min, salary_max, salary_currency = parse_salary(salary_text)

        title = strip_gender_markers(raw.title.strip())

        categories = classify_categories(title, raw.description, company_category)
        if self.valid_ids is not None:
            categories = [c for c in categories if c in self.valid_ids]

        relevance_score, is_audio_related = score_relevance(
            title, raw.description, categories, audio_scope, company_name
        )
        categories = with_company_domain(categories, company_category)
        if self.valid_ids is not None:
            categories = [c for c in categories if c in self.valid_ids]

        cleaned_desc = clean_description(raw.description)
        job_type = infer_job_type(title, raw.description, raw.job_type)

        location = clean_location(raw.location) or location_from_text(raw.description)
        return NormalizedJob(
            title=title,
            url=raw.url.strip(),
            external_id=raw.external_id,
            location=location,
            country=detect_country(location),
            description=raw.description,
            remote=detect_remote(location, title, cleaned_desc) or raw.remote_hint,
            job_type=job_type,
            seniority=detect_seniority(title),
            salary_min=salary_min,
            salary_max=salary_max,
            salary_currency=salary_currency,
            job_categories=categories,
            posted_date=raw.posted_date,
            relevance_score=relevance_score,
            is_audio_related=is_audio_related,
        )

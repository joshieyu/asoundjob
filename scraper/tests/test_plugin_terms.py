from __future__ import annotations

import unittest

from scraper.normalizer import score_relevance

DESCRIPTION = (
    "We are looking for a Head of Desktop Engineering to own two large open-source "
    "C++ desktop applications used by millions of musicians.\n\n"
    "Key responsibilities Required experience 8+ years in C++ desktop product "
    "engineering, 2-3 of them leading engineers. Shipped cross-platform desktop "
    "software to a large consumer install base. JUCE/Tracktion experience directly "
    "relevant. Large legacy codebases refactored under a live user base. Desktop "
    "distribution: installers, auto-update, signing and notarisation, crash "
    "reporting. Plugin hosts (VST3/AU/LV2) desirable. Real-time audio depth is "
    "desirable: driver modes (WASAPI shared vs exclusive, CoreAudio, ALSA), buffer "
    "sizing, round-trip latency measurement, lock-free callbacks, thread priority."
)


class PluginTermsTest(unittest.TestCase):
    def test_audio_plugin_stack_counts_as_audio(self) -> None:
        _, related = score_relevance(
            "Head of Desktop Engineering", DESCRIPTION, [], "native", "Muse Group"
        )
        self.assertTrue(related)

    def test_boost_asio_is_not_audio(self) -> None:
        description = (
            "Build low-latency trading services in modern C++.\n\n"
            "Responsibilities Design networking code with Boost.Asio and gRPC. "
            "Profile services, tune allocators, and keep latency predictable "
            "across our exchange gateways under heavy production load every day."
        )
        _, related = score_relevance(
            "Senior C++ Engineer", description, [], "partial", "Example"
        )
        self.assertFalse(related)


if __name__ == "__main__":
    unittest.main()

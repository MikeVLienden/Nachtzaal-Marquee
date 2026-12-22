"""Shared minimum coverage and time budgets for the real-media demo gate."""

MINIMUM_DEMOS = 19
MAX_SUITE_SECONDS = 480
PARENT_TIMEOUT_SECONDS = MAX_SUITE_SECONDS + 30


def suite_seconds(case_count, extended_samples=0, extra_audio_tracks=0):
    """Allow about 12 seconds per case, plus explicit weight for expensive probes."""
    return min(MAX_SUITE_SECONDS, 30 + 12 * case_count + 10 * extended_samples + 5 * extra_audio_tracks)

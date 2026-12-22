"""Run HDMI discovery with a fake mpv process, without requiring HDMI hardware."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication
from PySide6.QtTest import QSignalSpy, QTest

from app import film_os_player


DEVICE = """printf "%s\\n" "'alsa/hdmi:CARD=NVidia,DEV=0' (DENON AVR)" """


class AudioDiscoveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication([])

    def verify_probe(self, outcomes, expected_count, expected_devices):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            script, count = folder / "mpv", folder / "calls"
            script.write_text(
                "#!/bin/sh\n"
                f'n=$(cat "{count}" 2>/dev/null || echo 0)\n'
                f'n=$((n+1)); echo "$n" > "{count}"\n'
                "case $n in\n" + "".join(f"{n}) {outcome} ;;\n"
                                          for n, outcome in enumerate(outcomes, 1)) + "esac\n"
            )
            script.chmod(0o700)
            with patch.multiple(film_os_player, MPV=script, MPV_LOADER=str(script),
                                AUDIO_CONFIG=folder / "config" / "audio.json"):
                player = film_os_player.FilmOSPlayer(str(folder / "player.sock"))
                result = QSignalSpy(player.audioSearchFinished)
                player.discoverAudioDevices()
                player.discoverAudioDevices()
                self.assertTrue(result.wait(4500))
                QTest.qWait(20)
                self.assertEqual(result.count(), 1)
                self.assertEqual(len(result.at(0)[0]), expected_devices)
                self.assertEqual(int(count.read_text()), expected_count)

    def test_empty_first_scan_waits_for_hdmi(self):
        self.verify_probe(["echo pulse", DEVICE], 2, 1)

    def test_successful_first_scan_is_not_repeated(self):
        self.verify_probe([DEVICE], 1, 1)

    def test_no_hdmi_returns_one_empty_result(self):
        self.verify_probe(["exit 1", "echo pulse"], 2, 0)


if __name__ == "__main__":
    unittest.main()

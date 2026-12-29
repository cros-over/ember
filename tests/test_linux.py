import unittest
from unittest.mock import Mock, patch

from ember_linux import audio, change_audio, distribution


class HostTests(unittest.TestCase):
    @patch("ember_linux.platform.freedesktop_os_release")
    def test_distribution(self, release):
        release.return_value = {"NAME": "Debian GNU/Linux",
                                "PRETTY_NAME": "Debian GNU/Linux 13 (trixie)"}
        self.assertEqual(distribution(), ("Debian", "Debian GNU/Linux 13 (trixie)"))
        release.return_value = {"NAME": "CrOS-Over Linux", "VERSION_ID": "1"}
        self.assertEqual(distribution(), ("CrOS-Over Linux", "CrOS-Over Linux 1"))
        release.side_effect = OSError()
        self.assertEqual(distribution(), ("Linux", "Linux"))

    def test_audio(self):
        self.assertIsNone(audio(lambda *_: None))
        self.assertFalse(change_audio("down", lambda *_: None))
        for direction, current, expected in [("up", 99, 100), ("down", 2, 0), ("up", 40, 45)]:
            run = Mock(side_effect=[f"Volume: {current}%", "Mute: no", ""])
            self.assertTrue(change_audio(direction, run))
            run.assert_called_with("pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{expected}%")
        run = Mock(return_value="")
        self.assertTrue(change_audio("mute", run))
        run.assert_called_once_with("pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle")

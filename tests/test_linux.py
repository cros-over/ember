import unittest
from unittest.mock import Mock, patch

from ember_linux import audio, change_audio, distribution, low_memory, memory_switches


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

    def test_low_memory(self):
        for total, expected in (("1978000", True), ("3890000", False), ("", False)):
            with patch.dict("os.environ", clear=True), patch("ember_linux.read", return_value=f"MemTotal:  {total} kB"):
                self.assertEqual(low_memory(), expected)
        with patch.dict("os.environ", EMBER_LOW_MEMORY="1"):
            desktop, login = memory_switches(True, ["TerminalDev"]), memory_switches(False)
        self.assertIn("--renderer-process-limit=1", desktop)
        self.assertNotIn("--renderer-process-limit=1", login)
        self.assertEqual([s for s in desktop if s.startswith("--enable-features")],
                         ["--enable-features=TerminalDev,NetworkServiceInProcess2,RunVideoCaptureServiceInBrowserProcess"])
        with patch.dict("os.environ", EMBER_LOW_MEMORY="0"):
            self.assertEqual(len(memory_switches(True)), 1)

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

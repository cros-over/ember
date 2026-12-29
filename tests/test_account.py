import os
import tempfile
import unittest
from unittest.mock import patch

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf

from ember_account import Account, CATALOG, cached, login_picture


class AccountTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        env = patch.dict(os.environ, XDG_CONFIG_HOME=directory.name)
        env.start()
        self.addCleanup(env.stop)

    def test_persistence(self):
        profile = Account()
        profile.save("  Local User  ", 91)
        reloaded = Account()
        self.assertEqual((reloaded.name, reloaded.avatar), ("Local User", 91))
        self.assertEqual(reloaded.file.stat().st_mode & 0o777, 0o600)
        with patch("ember_account.os.getuid", return_value=0):
            self.assertFalse(Account().file.exists())

    def test_validation(self):
        profile = Account()
        for name, index in [("", 91), ("a" * 65, 91), ("Valid", -1)]:
            with self.assertRaises(ValueError):
                profile.save(name, index)
        self.assertFalse(profile.file.exists())

    @patch("ember_account.subprocess.run")
    def test_login_picture(self, run):
        run.return_value.returncode = 0
        login_picture(Account().picture())
        command = run.call_args.args[0]
        self.assertIn(f"/org/freedesktop/Accounts/User{os.getuid()}", command)
        self.assertIn("SetIconFile", command)
        run.return_value.returncode = 1
        with self.assertRaises(ValueError):
            login_picture(Account().picture())

    def test_catalog(self):
        self.assertEqual(len(CATALOG), 45)
        for index in CATALOG:
            loader = GdkPixbuf.PixbufLoader.new_with_type("png")
            loader.write((cached() / f"{index}.png").read_bytes())
            loader.close()
            self.assertTrue(loader.get_pixbuf().get_width() > 0)

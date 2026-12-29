import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ember_files import GLib, prepare, user_folders


class FilesTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.views = self.base / "files"

    def test_xdg_paths(self):
        public = self.base / "Shared Files"
        public.mkdir()
        (self.home / "Music").mkdir()
        (self.home / "Documents").mkdir()
        config = {
            GLib.UserDirectory.DIRECTORY_PUBLIC_SHARE: str(public),
            GLib.UserDirectory.DIRECTORY_MUSIC: str(self.home),
            GLib.UserDirectory.DIRECTORY_DOWNLOAD: "/",
        }
        self.assertEqual(dict(user_folders(self.home, config.get)), {
            "publicshare": public, "documents": self.home / "Documents",
        })

    @patch("ember_files.mount", return_value=True)
    @patch("ember_files.user_folders")
    def test_mounts(self, folders, mount):
        downloads = self.home / "Downloads"
        music = self.base / "Other Music"
        nested = self.home / "Work" / "Reports"
        folders.return_value = [
            ("download", downloads), ("music", music), ("pictures", music),
            ("documents", nested), ("desktop", self.base),
        ]
        self.assertEqual(list(prepare(self.home, self.views)), [
            f"--ember-files-home={self.views}/home",
            f"--ember-files-root={self.views}/root",
            f"--ember-downloads={downloads}",
            f"--ember-files-xdg-music={self.views}/music/Other Music",
            f"--ember-files-xdg-documents={self.views}/documents/Reports",
            '--ember-xdg-icons={"/Downloads": "download"}',
        ])
        mount.assert_any_call(Path("/"), self.views / "root", True)
        mount.assert_any_call(self.home, self.views / "home", False)

    @patch("ember_files.mount", return_value=True)
    @patch("ember_files.user_folders")
    def test_icons_follow_configured_names(self, folders, mount):
        folders.return_value = [
            ("music", self.home / "Música"),
            ("download", self.home / "Incoming files"),
        ]
        args = list(prepare(self.home, self.views))
        icons = next(arg.split("=", 1)[1] for arg in args
                     if arg.startswith("--ember-xdg-icons="))
        self.assertEqual(json.loads(icons), {
            "/Música": "music", "/Incoming files": "download",
        })

    @patch("ember_files.mount", return_value=False)
    def test_missing_fuse(self, mount):
        self.assertEqual(list(prepare(self.home, self.views)), [])
        mount.assert_called_once()

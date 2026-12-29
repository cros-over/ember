import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))


class Error(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


SECRET, QUESTION = object(), object()
repository = types.ModuleType("gi.repository")
repository.GLib = types.SimpleNamespace(Error=Error)
repository.LightDM = types.SimpleNamespace(PromptType=types.SimpleNamespace(SECRET=SECRET, QUESTION=QUESTION))
gi = types.ModuleType("gi")
gi.require_version = lambda *args: None
gi.repository = repository
with mock.patch.dict(sys.modules, {"gi": gi, "gi.repository": repository}):
    import ember_greeter


class Greeter:
    def __init__(self):
        self.handlers, self.calls, self.authenticated = {}, [], False

    def connect(self, name, handler):
        self.handlers[name] = handler

    def emit(self, name, *args):
        self.handlers[name](self, *args)

    def authenticate(self, user):
        self.calls.append(("authenticate", user))

    def respond(self, text):
        self.calls.append(("respond", text))

    def cancel_authentication(self):
        self.calls.append(("cancel",))

    def get_is_authenticated(self):
        return self.authenticated


class LoginTest(unittest.TestCase):
    def setUp(self):
        self.greeter, self.failures, self.started = Greeter(), [], []
        self.login = ember_greeter.Login(self.greeter, self.failures.append, lambda: self.started.append(True))
        self.login.begin("ada", "secret")

    def test_right_password(self):
        self.greeter.emit("show-prompt", "Password: ", SECRET)
        self.assertEqual(self.greeter.calls, [("authenticate", "ada"), ("respond", "secret")])
        self.assertEqual(self.started, [])
        self.greeter.authenticated = True
        self.greeter.emit("authentication-complete")
        self.assertEqual((self.started, self.failures), ([True], []))

    def test_wrong_password_shows_what_linux_said(self):
        self.greeter.emit("show-prompt", "Password: ", SECRET)
        self.greeter.emit("show-message", "The account is locked.\n", None)
        self.greeter.emit("authentication-complete")
        self.assertEqual((self.started, self.failures), ([], ["The account is locked."]))
        self.login.begin("ada", "again")
        self.greeter.emit("authentication-complete")
        self.assertEqual(self.failures[1:], [""])

    def test_password_is_sent_only_once(self):
        for prompt, kind in (("New password: ", SECRET), ("Code: ", QUESTION)):
            with self.subTest(prompt):
                self.setUp()
                self.greeter.emit("show-prompt", "Password: ", SECRET)
                self.greeter.emit("show-prompt", prompt, kind)
                self.greeter.authenticated = True
                self.greeter.emit("authentication-complete")
                self.assertEqual(self.greeter.calls[-1], ("cancel",))
                self.assertEqual((self.started, len(self.failures)), ([], 1))

    def test_nothing_starts_without_an_attempt(self):
        self.login.stop("")
        self.greeter.authenticated = True
        self.greeter.emit("authentication-complete")
        self.assertEqual(self.started, [])


class AccountsTest(unittest.TestCase):
    def test_accounts(self):
        with tempfile.NamedTemporaryFile() as picture:
            state, names = ember_greeter.local_state([
                {"name": "ada", "display": "Ada Lovelace", "image": picture.name},
                {"name": "grace", "display": "", "image": "/missing"}], "grace")
        self.assertEqual(names, {"user0@localhost": "grace", "user1@localhost": "ada"})
        self.assertEqual(state["UserDisplayName"], {"user0@localhost": "grace", "user1@localhost": "Ada Lovelace"})
        self.assertEqual(state["user_image_info"]["user1@localhost"], {"index": -1, "path": picture.name})


if __name__ == "__main__":
    unittest.main()

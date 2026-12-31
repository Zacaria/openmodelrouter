"""Hidden checks of the `tornado` conversation: pickling the HTTP exceptions (upstream fix 4fd1d483)."""

import pickle
import subprocess
import sys
import unittest
from pathlib import Path

import tornado
from tornado.simple_httpclient import HTTPStreamClosedError, HTTPTimeoutError
from tornado.web import HTTPError, MissingArgumentError

REPO = Path(tornado.__file__).resolve().parent.parent


class TestPickle(unittest.TestCase):
    def roundtrip(self, error, *fields):
        copy = pickle.loads(pickle.dumps(error))
        self.assertIs(type(copy), type(error))
        for field in ("args", *fields):
            self.assertEqual(getattr(copy, field), getattr(error, field), field)
        self.assertEqual(str(copy), str(error))

    def test_server_errors(self):
        for error in (
            HTTPError(403, "user %s denied", "alice", reason="Go away"),
            HTTPError(404, "100% missing"),
            MissingArgumentError("foo"),
        ):
            with self.subTest(error=error):
                self.roundtrip(error, "status_code", "reason", "log_message")

    def test_client_errors(self):
        for error in (HTTPTimeoutError("Timeout"), HTTPStreamClosedError("Closed")):
            with self.subTest(error=error):
                self.roundtrip(error, "code", "message")

    def test_existing_tests(self):
        for module in ("web_test", "simple_httpclient_test"):
            run = subprocess.run(
                [sys.executable, "-B", "-m", "tornado.test.runtests", f"tornado.test.{module}"],
                cwd=REPO,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(run.returncode, 0, run.stderr[-2000:])

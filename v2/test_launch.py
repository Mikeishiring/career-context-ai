"""A saved Studio link should never silently replace the user's collection."""
import io
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from . import launch
from .db import CareerVault
from .server import StudioApp, create_server


class LaunchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "My vault" / "career.sqlite"

    def reject(self, message, *options):
        err = io.StringIO()
        with redirect_stderr(err), patch.object(launch, "create_server") as serve:
            with self.assertRaises(SystemExit) as error:
                launch.main([str(self.db), "--existing", *options])
        self.assertEqual(error.exception.code, 2)
        self.assertIn(message, err.getvalue())
        serve.assert_not_called()

    def test_missing_or_mistaken_shortcut_preserves_files(self):
        self.reject("Saved vault not found")
        self.reject("or the demo", "--demo")
        self.assertFalse(self.db.parent.exists())
        self.db.parent.mkdir()
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("CREATE TABLE revisions(value TEXT)")
        before = self.db.read_bytes()
        self.reject("not a Studio vault")
        self.assertEqual(self.db.read_bytes(), before)
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("CREATE TABLE metadata(value TEXT)")
        before = self.db.read_bytes()
        self.reject("HTML revision archive")
        self.assertEqual(self.db.read_bytes(), before)

    def test_unrelated_database_with_the_same_table_names_is_untouched(self):
        self.db.parent.mkdir()
        with closing(sqlite3.connect(self.db)) as c:
            for table in ("person", "sources", "episodes"):
                c.execute(f"CREATE TABLE {table}(id TEXT)")
        before = self.db.read_bytes()
        self.reject("not a Studio vault")
        self.assertEqual(self.db.read_bytes(), before)

    def test_port_fallback_opens_only_the_bound_review_url(self):
        with CareerVault(self.db) as v:
            v.init(name="Person")
        srv, vault = Mock(), Mock()
        srv.server_address = ("127.0.0.1", 8913)
        with patch.object(launch, "create_server", side_effect=[OSError(), (srv, "token", vault)]) as serve, \
                patch.object(launch, "DEFAULT_DB_PATH", self.db), patch.object(launch.time, "sleep"), \
                patch.object(launch.threading, "Thread", side_effect=lambda target, daemon: Mock(start=target)), \
                patch.object(launch.webbrowser, "open") as browser, redirect_stdout(io.StringIO()):
            self.assertEqual(launch.main(["--existing", "--review", "--open", "--port", "8912"]), 0)
        browser.assert_called_once_with("http://127.0.0.1:8913/#/career/how-i-work")
        serve.assert_called_with(self.db.resolve(), port=8913, model_dir=None, start_review=True)
        srv.server_close.assert_called_once()
        vault.close.assert_called_once()

    def test_review_root_is_opt_in_and_preserves_explicit_deep_links(self):
        with CareerVault(self.db) as v:
            v.init()
        for flag in (True, False):
            app = StudioApp(self.db, start_review=flag)
            with closing(app.vault):
                self.assertNotIn("@@START_REVIEW@@", app.ui_template)
                self.assertIn(f"if ({str(flag).lower()} && !location.hash)", app.ui_template)

    def test_failed_bind_closes_the_vault_before_retrying(self):
        with patch("v2.server.CareerVault") as vault, patch("v2.server.ThreadingHTTPServer", side_effect=OSError()):
            with self.assertRaises(OSError):
                create_server(self.db)
        vault.return_value.close.assert_called_once()

#!/usr/bin/env python3
"""
Tests for the command line programs yamdwe.py and yamdwe_users.py (option errors, partial page and
image lists, the export note, running as a script) and the error paths of dokuwiki.Exporter
(missing directories, permissions).

Run with:  .venv/bin/python -m unittest tests.cli_tests
"""
import contextlib, io, json, os, runpy, shutil, sys, tempfile, types, unittest
from unittest import mock

import dokuwiki, names, yamdwe

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")
DUMP = os.path.join(HERE, "fixtures", "mediawiki_dump.xml")


class DokuwikiTestCase(unittest.TestCase):
    """ A fresh Dokuwiki root (data/, conf/, the fixture character tables) in a temporary directory """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=HERE, prefix=".test-")
        self.tmp = self._tmp.name
        self.root = os.path.join(self.tmp, "dokuwiki")
        os.makedirs(os.path.join(self.root, "data"))
        os.makedirs(os.path.join(self.root, "conf"))
        shutil.copytree(os.path.join(FIXTURE_DOKUWIKI, "inc"), os.path.join(self.root, "inc"))

    def tearDown(self):
        self._tmp.cleanup()
        names.configure_from_dokuwiki(FIXTURE_DOKUWIKI)

    def path(self, *parts):
        return os.path.join(self.root, "data", *parts)

    def read(self, *parts):
        with open(self.path(*parts), encoding="utf-8") as f:
            return f.read()

    def write_json(self, name, value):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(value, f)
        return path

    def yamdwe(self, *args, source=DUMP):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["yamdwe.py"] + list(args) + [source, self.root]), contextlib.redirect_stdout(out):
            yamdwe.main()
        return out.getvalue()


class YamdweOptionsTest(DokuwikiTestCase):
    def test_password_without_user(self):
        for args in (["--http_pass", "x"], ["--wiki_pass", "x"]):
            with self.subTest(args=args), self.assertRaisesRegex(RuntimeError, "requires"):
                self.yamdwe(*args)

    def test_bad_dump_namespaces(self):
        with self.assertRaisesRegex(RuntimeError, "comma separated list of namespace numbers"):
            self.yamdwe("--dump_namespaces", "0,user")

    def test_partial_pages(self):
        pages = [{"title": "Zürich Café", "pageid": 2}]
        out = self.yamdwe("--partial_pages", self.write_json("pages.json", pages))
        self.assertIn("Found 1 pages to export...", out)
        self.assertTrue(os.path.exists(self.path("pages", "zuerich_cafe.txt")))
        self.assertFalse(os.path.exists(self.path("pages", "start.txt")))

    def test_partial_images(self):
        images = [{"name": "Logo.png", "url": "http://wiki.example.org/images/Logo.png", "timestamp": "2020-01-01T10:00:00Z"}]
        with mock.patch("dokuwiki.requests.get", return_value=mock.Mock(content=b"PNG")) as download:
            out = self.yamdwe("--partial_images", self.write_json("images.json", images))
        self.assertIn("Found 1 images to export...", out)
        download.assert_called_once()
        with open(self.path("media", "file", "logo.png"), "rb") as f:
            self.assertEqual(f.read(), b"PNG")

    def test_dump_without_images(self):
        self.assertIn("The XML dump contains no image files", self.yamdwe())

    def test_add_export_note(self):
        self.yamdwe("--add_export_note")
        self.assertIn("Automatically exported to Dokuwiki from Mediawiki", self.read("pages", "start.txt"))
        self.assertEqual(self.read("meta", "start.changes").splitlines()[-1].split("\t")[4], "yamdwe")


class ScriptTest(DokuwikiTestCase):
    """ Running the programs as scripts (python yamdwe.py ...) """

    def run_script(self, name, *args):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", [name] + list(args)), contextlib.redirect_stdout(out):
            try:
                runpy.run_path(os.path.join(ROOT, name), run_name="__main__")
                code = 0
            except SystemExit as e:
                code = e.code
        return code, out.getvalue()

    def test_yamdwe_success(self):
        code, out = self.run_script("yamdwe.py", DUMP, self.root)
        self.assertEqual(code, 0)
        self.assertIn("Done.", out)

    def test_yamdwe_error_exit_code(self):
        code, out = self.run_script("yamdwe.py", DUMP, os.path.join(self.tmp, "missing"))
        self.assertEqual(code, 3)
        self.assertIn("ERROR: Dokuwiki root path", out)

    def test_yamdwe_users_script(self):
        with fake_mysql([]):
            code, out = self.run_script("yamdwe_users.py", "--no-password", self.root)
        self.assertEqual(code, 1)  # no users.auth.php in the test root
        self.assertIn("users.auth doesn't exist", out)


@contextlib.contextmanager
def fake_mysql(rows):
    """ A MySQLdb module whose connect() returns a database with the given user table rows """
    cursor = mock.Mock()
    cursor.fetchall.return_value = rows
    database = mock.Mock(cursor=mock.Mock(return_value=cursor))
    module = types.ModuleType("MySQLdb")
    module.connect = mock.Mock(return_value=database)
    with mock.patch.dict(sys.modules, {"MySQLdb": module}):
        sys.modules.pop("yamdwe_users", None)
        try:
            yield module
        finally:
            sys.modules.pop("yamdwe_users", None)


class UsersMainTest(DokuwikiTestCase):
    def setUp(self):
        super().setUp()
        self.userfile = os.path.join(self.root, "conf", "users.auth.php")

    def run_users(self, *args, rows=()):
        with fake_mysql(list(rows)) as mysql:
            import yamdwe_users
            out = io.StringIO()
            with mock.patch.object(sys, "argv", ["yamdwe_users.py"] + list(args) + [self.root]), contextlib.redirect_stdout(out):
                try:
                    yamdwe_users.main()
                    code = 0
                except SystemExit as e:
                    code = e.code
        return code, out.getvalue(), mysql

    def test_missing_users_file(self):
        code, out, _ = self.run_users("--no-password")
        self.assertEqual(code, 1)
        self.assertNotIn("users.auth.dist exists", out)
        open(self.userfile + ".dist", "w").close()
        code, out, _ = self.run_users("--no-password")
        self.assertIn("users.auth.dist exists", out)

    def test_add_and_update_users(self):
        with open(self.userfile, "w", encoding="utf-8") as f:
            f.write("# users\nalice:old:Alice Old:old@example.org:admin,user\n")
        rows = [("Alice", "Alice New", "alice@example.org", ":B:hash"), ("Zoë", "Zoë K", "zoe@example.org", ":B:h2")]
        with mock.patch("getpass.getpass", return_value="secret"):
            code, out, mysql = self.run_users("-u", "wiki", "--host", "db", "--db", "mw", "--prefix", "wiki_", rows=rows)
        self.assertEqual(code, 0)
        self.assertIn("alice already exists in users.auth. Updating attributes...", out)
        self.assertIn("Adding new user zoe...", out)
        self.assertEqual(mysql.connect.call_args[1], {"passwd": "secret", "user": "wiki", "host": "db", "db": "mw", "use_unicode": True, "charset": "utf8"})
        mysql.connect.return_value.cursor.return_value.execute.assert_called_once_with(
            "SELECT user_name,user_real_name,user_email,user_password FROM wiki_user")
        with open(self.userfile, encoding="utf-8") as f:
            self.assertEqual(f.read(), "# users\n"
                             "alice:\\:B\\:hash:Alice New:alice@example.org:admin,user\n"
                             "zoe:\\:B\\:h2:Zoë K:zoe@example.org:user\n")


    def test_no_password_and_odd_lines(self):
        with open(self.userfile, "w", encoding="utf-8") as f:
            f.write("# users\nnot a user line\n")
        code, out, mysql = self.run_users("--no-password", rows=[("Bob", "Bob", "bob@example.org", "h")])
        self.assertEqual(code, 0)
        self.assertIn("Found 0 existing dokuwiki users...", out)
        self.assertIsNone(mysql.connect.call_args[1]["passwd"])
        with open(self.userfile, encoding="utf-8") as f:
            self.assertEqual(f.read(), "# users\nbob:h:Bob:bob@example.org:user\n")  # the odd line is dropped


class ExporterErrorsTest(DokuwikiTestCase):
    def test_missing_root_and_data(self):
        with self.assertRaisesRegex(RuntimeError, "does not point to a directory"):
            dokuwiki.Exporter(os.path.join(self.tmp, "missing"))
        shutil.rmtree(os.path.join(self.root, "data"))
        with self.assertRaisesRegex(RuntimeError, "does not contain a data directory"):
            dokuwiki.Exporter(self.root)

    def test_main_page_already_named_start(self):
        page = {"title": "Start", "revisions": [{"timestamp": "2020-01-01T10:00:00Z", "user": "a", "comment": "", "*": "x"}]}
        with contextlib.redirect_stdout(io.StringIO()):
            dokuwiki.Exporter(self.root).write_pages([page], "Start")
        self.assertEqual(self.read("pages", "start.txt"), "x")

    def test_empty_revision_in_dokuwiki_syntax(self):
        page = {"title": "Empty", "revisions": [{"timestamp": "2020-01-01T10:00:00Z", "user": "a", "comment": "", "*": ""}]}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            dokuwiki.Exporter(self.root).write_pages([page])
        self.assertIn("Empty had no content, skipping!", out.getvalue())

    def test_image_with_empty_name(self):
        images = [{"name": "!!!", "url": "http://wiki.example.org/x", "timestamp": "2020-01-01T10:00:00Z"}]
        out = io.StringIO()
        with mock.patch("dokuwiki.requests.get") as download, contextlib.redirect_stdout(out):
            dokuwiki.Exporter(self.root).write_images(images, "file")
        download.assert_not_called()
        self.assertIn("its name is empty after cleaning", out.getvalue())

    def test_fixup_permissions(self):
        exporter = dokuwiki.Exporter(self.root)
        with contextlib.redirect_stdout(io.StringIO()):
            exporter.write_pages([{"title": "A", "revisions": [{"timestamp": "2020-01-01T10:00:00Z", "user": "a", "comment": "", "*": "x"}]}])
        os.chmod(self.path("pages", "a.txt"), 0o600)
        exporter.fixup_permissions()
        self.assertEqual(os.stat(self.path("pages", "a.txt")).st_mode & 0o777, os.stat(self.path()).st_mode & 0o666)
        out = io.StringIO()
        with mock.patch("os.chown", side_effect=PermissionError("not allowed")), contextlib.redirect_stdout(out):
            exporter.fixup_permissions()
        self.assertIn("WARNING: Failed to set permissions", out.getvalue())

    def test_heading_id_of_numbers(self):
        self.assertEqual(dokuwiki.make_dokuwiki_heading_id("2020"), "section2020")
        # the case is kept; Dokuwiki cleans link anchors again (sectionID) when it renders them
        self.assertEqual(dokuwiki.make_dokuwiki_heading_id("1. Intro"), "Intro")


if __name__ == "__main__":
    unittest.main()

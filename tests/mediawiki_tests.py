#!/usr/bin/env python3
"""
Tests for mediawiki.py (the MediaWiki API importer) and the API path of yamdwe.py, against a
fake MediaWiki API (no network): FakeMediaWiki replaces simplemediawiki.MediaWiki and answers
the API calls with canned data.

Run with:  .venv/bin/python -m unittest tests.mediawiki_tests
"""
import contextlib, io, json, os, shutil, sys, tempfile, unittest
from unittest import mock

import mediawiki, simplemediawiki

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")

NAMESPACES = {
    "-2": {"id": -2, "*": "Medium", "canonical": "Media"},
    "0": {"id": 0, "*": ""},
    "2": {"id": 2, "*": "Benutzer", "canonical": "User"},
    "6": {"id": 6, "*": "Datei", "canonical": "File"},
    "14": {"id": 14, "*": "Kategorie", "canonical": "Category"},
}
ALIASES = [{"id": 6, "*": "Bild"}, {"id": 2, "*": "Benutzerin"}]
MAGICWORDS = [{"name": "notoc", "aliases": ["__KEIN_INHALTSVERZEICHNIS__", "__NOTOC__"]},
              {"name": "redirect", "aliases": ["#WEITERLEITUNG", "#UMLEITUNG", "#REDIRECT"]}]

PAGES = [{"pageid": 1, "ns": 0, "title": "Main Page"}, {"pageid": 2, "ns": 0, "title": "Zürich Café"}]
REVISIONS = {
    # newest first, like the API returns them
    1: [{"timestamp": "2020-01-02T10:00:00Z", "user": "Bob", "comment": "Link", "size": 30, "*": "Welcome! [[Zürich Café]] [[Bild:Logo.png|20px]]"},
        {"timestamp": "2020-01-01T10:00:00Z", "user": "Alice", "comment": "First", "size": 8, "*": "Welcome!"}],
    2: [{"timestamp": "2020-01-03T10:00:00Z", "user": "Alice", "comment": "", "size": 5, "*": "Hello"}],
}
IMAGES = [{"name": "Logo.png", "url": "http://wiki.example.org/images/c/c9/Logo.png", "timestamp": "2020-01-01T09:00:00Z"}]


class FakeMediaWiki(simplemediawiki.MediaWiki):
    """
    Stand-in for simplemediawiki.MediaWiki: no network, records every call; class attributes configure it per test.
    A subclass, so helpers like parse_date stay the real ones.
    """
    generator = "MediaWiki 1.39.5"
    login_ok = True
    instances = []

    def __init__(self, api_url, http_user=None, http_password=""):
        self.api_url, self.http_user, self.http_password = api_url, http_user, http_password
        self.calls, self.logins = [], []
        self.errors = []  # exceptions or responses returned instead of the next answer
        FakeMediaWiki.instances.append(self)

    def login(self, user, password):
        self.logins.append((user, password))
        return self.login_ok

    def call(self, query):
        self.calls.append(dict(query))
        if self.errors:
            error = self.errors.pop(0)
            if isinstance(error, Exception):
                raise error
            return error
        if query.get("meta") == "siteinfo":
            siprop = query.get("siprop")
            if siprop == "namespaces|namespacealiases":
                return {"query": {"namespaces": NAMESPACES, "namespacealiases": ALIASES}}
            if siprop == "magicwords":
                return {"query": {"magicwords": MAGICWORDS}}
            if siprop == "general":
                return {"query": {"general": {"mainpage": "Main Page"}}}
            return {"query": {"general": {"generator": self.generator}}}
        if query.get("list") == "allpages":
            # two result pages
            if "apcontinue" not in query:
                return {"query": {"allpages": PAGES[:1]}, "query-continue": {"allpages": {"apcontinue": "Zürich Café"}}}
            return {"query": {"allpages": PAGES[1:]}}
        if query.get("prop") == "revisions":
            pageid = int(query["pageids"])
            revisions = REVISIONS[pageid]
            if pageid == 1 and "rvcontinue" not in query:
                return {"query": {"pages": {"1": {"revisions": revisions[:1]}}}, "query-continue": {"revisions": {"rvcontinue": "11"}}}
            if pageid == 1:
                return {"query": {"pages": {"1": {"revisions": revisions[1:]}}}}
            return {"query": {"pages": {str(pageid): {"revisions": revisions}}}}
        if query.get("list") == "allimages":
            return {"query": {"allimages": IMAGES}, "warnings": {"allimages": {"*": "test warning"}}}
        if query.get("list") == "allusers":
            return {"query": {"allusers": [{"userid": 2, "name": "Alice"}]}}
        raise AssertionError("unexpected query %s" % query)


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


class ImporterTestCase(unittest.TestCase):
    def setUp(self):
        FakeMediaWiki.generator = "MediaWiki 1.39.5"
        FakeMediaWiki.login_ok = True
        FakeMediaWiki.instances = []
        patcher = mock.patch("simplemediawiki.MediaWiki", FakeMediaWiki)
        patcher.start()
        self.addCleanup(patcher.stop)

    def importer(self, **kwargs):
        with quiet():
            return mediawiki.Importer("http://wiki.example.org/api.php", **kwargs)


class VersionTest(ImporterTestCase):
    def test_current_version_uses_rawcontinue(self):
        importer = self.importer()
        self.assertTrue(importer.need_rawcontinue)
        with quiet():
            importer.get_all_users()
        self.assertIn("rawcontinue", importer.mw.calls[-1])

    def test_version_without_rawcontinue(self):
        FakeMediaWiki.generator = "MediaWiki 1.20.2"
        importer = self.importer()
        self.assertFalse(importer.need_rawcontinue)
        importer.get_all_users()
        self.assertNotIn("rawcontinue", importer.mw.calls[-1])

    def test_version_2(self):
        FakeMediaWiki.generator = "MediaWiki 2.0"
        self.assertTrue(self.importer().need_rawcontinue)

    def test_too_old(self):
        FakeMediaWiki.generator = "MediaWiki 1.12.0"
        with self.assertRaisesRegex(RuntimeError, "too old"):
            self.importer()

    def test_unreadable_version(self):
        FakeMediaWiki.generator = "MediaWiki 1"
        with self.assertRaisesRegex(RuntimeError, "Failed to read Mediawiki siteinfo/generator"):
            self.importer()


class LoginTest(ImporterTestCase):
    def test_http_auth_and_login(self):
        importer = self.importer(http_user="h", http_pass="hp", wiki_user="w", wiki_pass="wp")
        self.assertEqual((importer.mw.http_user, importer.mw.http_password), ("h", "hp"))
        self.assertEqual(importer.mw.logins, [("w", "wp")])

    def test_login_failed(self):
        FakeMediaWiki.login_ok = False
        with self.assertRaisesRegex(RuntimeError, "login failed"):
            self.importer(wiki_user="w", wiki_pass="wrong")


class QueryTest(ImporterTestCase):
    def test_all_pages_with_continuations(self):
        importer = self.importer(verbose=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            pages = importer.get_all_pages()
        self.assertEqual([p["title"] for p in pages], ["Main Page", "Zürich Café"])
        self.assertEqual([r["user"] for r in pages[0]["revisions"]], ["Bob", "Alice"])
        self.assertEqual(len(pages[1]["revisions"]), 1)
        self.assertIn("Got 2 revisions.", out.getvalue())
        # the continuation parameters are passed on
        self.assertTrue(any(c.get("apcontinue") == "Zürich Café" for c in importer.mw.calls))
        self.assertTrue(any(c.get("rvcontinue") == "11" for c in importer.mw.calls))

    def test_partial_pages(self):
        importer = self.importer()
        with quiet():
            pages = importer.get_partial_pages([dict(PAGES[1])])
        self.assertEqual(pages[0]["revisions"][0]["*"], "Hello")

    def test_images_and_warnings(self):
        importer = self.importer()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            images = importer.get_all_images()
        self.assertEqual(images, IMAGES)
        self.assertIn("WARNING: allimages function throws the warning test warning", out.getvalue())

    def test_delay(self):
        importer = self.importer(delay=0.5)
        with mock.patch("time.sleep") as sleep:
            importer.get_all_users()
        sleep.assert_called_with(0.5)

    def test_unexpected_response(self):
        importer = self.importer()
        importer.mw.errors.append({"error": {"code": "readapidenied"}})
        with self.assertRaisesRegex(RuntimeError, "returned unexpected response"):
            importer.get_all_users()

    def non_json_error(self, doc):
        error = ValueError("Expecting value")
        error.pos, error.doc = 0, doc
        return error

    def test_non_json_response(self):
        importer = self.importer()
        importer.mw.errors.append(self.non_json_error("<html>login</html>"))
        with self.assertRaisesRegex(RuntimeError, "pass the --verbose flag"):
            importer.get_all_users()

    def test_non_json_response_verbose(self):
        importer = self.importer(verbose=True)
        for doc in ("<html>login</html>", b"<html>bytes \xff</html>"):
            importer.mw.errors.append(self.non_json_error(doc))
            with self.assertRaisesRegex(RuntimeError, r"(?s)Invalid response follows.*<html>"):
                importer.get_all_users()

    def test_other_json_error_is_raised(self):
        importer = self.importer()
        error = ValueError("Extra data")
        error.pos = 5
        importer.mw.errors.append(error)
        with self.assertRaisesRegex(ValueError, "Extra data"):
            importer.get_all_users()


class SiteinfoTest(ImporterTestCase):
    def test_file_namespaces(self):
        name, aliases = self.importer().get_file_namespaces()
        self.assertEqual(name, "Datei")
        self.assertEqual(aliases, ["File", "Media", "Medium", "Bild"])

    def test_file_namespaces_defaults(self):
        importer = self.importer()
        importer.mw.errors.append({"query": {"namespaces": {"0": {"id": 0, "*": ""}}}})
        self.assertEqual(importer.get_file_namespaces(), ("Files", ["File", "Media", "Media"]))

    def test_namespace_map(self):
        ns = self.importer().get_namespace_map()
        self.assertEqual(ns.split("Benutzerin:Alice"), (2, "Alice"))
        self.assertEqual(ns.link_mappings()["bild"], "File")

    def test_main_page(self):
        importer = self.importer()
        self.assertEqual(importer.get_main_pagetitle(), "Main Page")
        importer.mw.errors.append({"query": {"general": {}}})
        self.assertEqual(importer.get_main_pagetitle(), "Main")

    def test_title_case(self):
        importer = self.importer()
        importer.mw.errors.append({"query": {"general": {"case": "case-sensitive"}}})
        self.assertEqual(importer.get_title_case(), "case-sensitive")
        importer.mw.errors.append({"query": {"general": {}}})
        self.assertEqual(importer.get_title_case(), "first-letter")


class ApiExportTest(ImporterTestCase):
    """ yamdwe.py with an API URL: pages with all revisions and the current images """

    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory(dir=HERE, prefix=".test-")
        self.root = os.path.join(self._tmp.name, "dokuwiki")
        os.makedirs(os.path.join(self.root, "data"))
        os.makedirs(os.path.join(self.root, "conf"))
        shutil.copytree(os.path.join(FIXTURE_DOKUWIKI, "inc"), os.path.join(self.root, "inc"))

    def tearDown(self):
        self._tmp.cleanup()

    def run_yamdwe(self, *args, url="http://wiki.example.org/api.php"):
        import yamdwe
        out = io.StringIO()
        download = mock.Mock(return_value=mock.Mock(content=b"PNG"))
        with mock.patch.object(sys, "argv", ["yamdwe.py"] + list(args) + [url, self.root]), \
             mock.patch("dokuwiki.requests.get", download), contextlib.redirect_stdout(out):
            yamdwe.main()
        return out.getvalue(), download

    def read(self, *path):
        with open(os.path.join(self.root, "data", *path), encoding="utf-8") as f:
            return f.read()

    def test_export(self):
        out, download = self.run_yamdwe("--format", "markdown", "--namespace", "intern", "--http_user", "h", "--http_pass", "p")
        self.assertIn("Found 2 pages to export...", out)
        self.assertIn("Found 1 images to export...", out)
        self.assertNotIn("WARNING: Mediawiki URL", out)
        # localized alias 'Bild' from the API is mapped automatically, the main page becomes intern:start
        self.assertEqual(self.read("pages", "intern", "start.txt"), "Welcome! [Zürich Café](intern:zuerich_cafe) ![Logo.png](intern:file:logo.png?20)\n")
        changes = self.read("meta", "intern", "start.changes").splitlines()
        self.assertEqual([line.split("\t")[4] for line in changes], ["alice", "bob"])
        self.assertEqual(download.call_args[0][0], IMAGES[0]["url"])
        self.assertEqual(download.call_args[1]["auth"].username, "h")
        with open(os.path.join(self.root, "data", "media", "intern", "file", "logo.png"), "rb") as f:
            self.assertEqual(f.read(), b"PNG")

    def test_url_without_api_php_and_prompted_passwords(self):
        with mock.patch("getpass.getpass", side_effect=["hp", "wp"]) as prompt:
            out, _ = self.run_yamdwe("--http_user", "h", "--wiki_user", "w", url="http://wiki.example.org/wiki")
        self.assertIn("WARNING: Mediawiki URL does not end in 'api.php'", out)
        self.assertEqual(prompt.call_count, 2)
        mw = FakeMediaWiki.instances[-1]
        self.assertEqual((mw.http_password, mw.logins), ("hp", [("w", "wp")]))
        self.assertIn("[[:zuerich_cafe|Zürich Café]]", self.read("pages", "start.txt"))

    def test_list_templates(self):
        target = os.path.join(self._tmp.name, "templates.json")
        out, download = self.run_yamdwe("--list_templates", target)
        with open(target, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {})
        download.assert_not_called()
        self.assertFalse(os.path.exists(os.path.join(self.root, "data", "pages")))


if __name__ == "__main__":
    unittest.main()

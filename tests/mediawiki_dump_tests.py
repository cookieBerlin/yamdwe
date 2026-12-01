#!/usr/bin/env python3
"""
Tests for mediawiki_dump.py (reading a MediaWiki XML dump) and an end-to-end run of
yamdwe.main() from the dump in tests/fixtures/ into a temporary Dokuwiki directory.

Run with:  .venv/bin/python -m unittest tests.mediawiki_dump_tests
"""
import bz2, contextlib, gzip, io, os, shutil, sys, tempfile, unittest
from unittest import mock

import mediawiki_dump

HERE = os.path.dirname(os.path.abspath(__file__))
DUMP = os.path.join(HERE, "fixtures", "mediawiki_dump.xml")
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=HERE, prefix=".test-")
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()


class DumpImporterTest(TempDirTestCase):
    def pages(self, path=DUMP, **kwargs):
        with quiet():
            return {p["title"]: p for p in mediawiki_dump.DumpImporter(path, **kwargs).get_all_pages()}

    def test_main_namespace_only_by_default(self):
        self.assertEqual(sorted(self.pages()), ["Main Page", "Old Page", "Zürich Café"])
        self.assertIn("User:Alice", self.pages(namespaces=[0, 2]))

    def test_revisions_newest_first_like_the_api(self):
        main = self.pages()["Main Page"]
        self.assertEqual(main["pageid"], 1)
        self.assertEqual([r["timestamp"] for r in main["revisions"]], ["2020-01-03T10:00:00Z", "2020-01-01T10:00:00Z"])
        latest, first = main["revisions"]
        self.assertEqual(first, {"timestamp": "2020-01-01T10:00:00Z", "user": "Alice", "comment": "First version",
                                 "size": 24, "*": "Welcome! [[Zürich Café]]"})
        self.assertEqual(latest["user"], "192.0.2.7")
        self.assertIn("anon", latest)
        self.assertEqual(latest["*"], "Welcome to the wiki! [[Zürich Café]] & more")

    def test_hidden_parts(self):
        newest, hidden, first = self.pages()["Zürich Café"]["revisions"]
        self.assertNotIn("*", hidden)
        self.assertIn("texthidden", hidden)
        for rev in (newest, hidden):
            self.assertNotIn("user", rev)
            self.assertIn("userhidden", rev)
            self.assertNotIn("comment", rev)
            self.assertIn("commenthidden", rev)
        self.assertEqual(newest["*"], "We are very nice.")
        self.assertEqual(first["user"], "Bob")

    def test_missing_comment_is_empty(self):
        self.assertEqual(self.pages()["Old Page"]["revisions"][0]["comment"], "")

    def test_compressed_dumps(self):
        with open(DUMP, "rb") as f:
            data = f.read()
        for suffix, opener in ((".xml.gz", gzip.open), (".xml.bz2", bz2.open)):
            path = os.path.join(self.tmp, "dump" + suffix)
            with opener(path, "wb") as f:
                f.write(data)
            self.assertEqual(sorted(self.pages(path)), ["Main Page", "Old Page", "Zürich Café"])

    def test_siteinfo(self):
        importer = mediawiki_dump.DumpImporter(DUMP)
        with quiet():
            self.assertEqual(importer.get_main_pagetitle(), "Main Page")
            self.assertEqual(importer.get_file_namespaces(), ("File", ["File", "Media"]))
            self.assertEqual(importer.get_all_images(), [])
            self.assertEqual(importer.get_title_case(), "first-letter")

    def test_partial_pages(self):
        importer = mediawiki_dump.DumpImporter(DUMP)
        with quiet():
            pages = importer.get_partial_pages([{"pageid": 2, "title": "Zürich Café"}, {"title": "Old Page"}])
        self.assertEqual(sorted(p["title"] for p in pages), ["Old Page", "Zürich Café"])

    def test_main_page_from_base(self):
        f = mediawiki_dump.main_page_from_base
        self.assertEqual(f("https://wiki/index.php/Main_Page"), "Main Page")
        self.assertEqual(f("https://wiki/index.php?title=Main_Page&action=view"), "Main Page")
        self.assertEqual(f("https://wiki/wiki/Caf%C3%A9"), "Café")
        self.assertEqual(f(""), "Main Page")

    def test_is_dump_path(self):
        self.assertTrue(mediawiki_dump.is_dump_path("dump.xml"))
        self.assertTrue(mediawiki_dump.is_dump_path("/x/Dump.XML.GZ"))
        self.assertTrue(mediawiki_dump.is_dump_path("dump.xml.bz2"))
        self.assertFalse(mediawiki_dump.is_dump_path("https://wiki/api.php"))

    def test_errors(self):
        broken = os.path.join(self.tmp, "broken.xml")
        with open(broken, "w") as f:
            f.write("<mediawiki><page>")
        not_a_dump = os.path.join(self.tmp, "other.xml")
        with open(not_a_dump, "w") as f:
            f.write("<html></html>")
        for path in (broken, not_a_dump, os.path.join(self.tmp, "missing.xml")):
            with self.assertRaises(RuntimeError), quiet():
                mediawiki_dump.DumpImporter(path).get_all_pages()


    def test_verbose(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            mediawiki_dump.DumpImporter(DUMP, verbose=True).get_all_pages()
        self.assertIn("Skipped 1 pages outside of namespaces [0].", out.getvalue())

    def test_siteinfo_without_namespaces(self):
        path = os.path.join(self.tmp, "dump.xml")
        with open(path, "w", encoding="utf-8") as f:
            f.write('<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/"><siteinfo>'
                    '<base>https://wiki.example.org/wiki/Start</base></siteinfo></mediawiki>')
        with quiet():
            importer = mediawiki_dump.DumpImporter(path)
            self.assertEqual(importer.get_all_pages(), [])
            self.assertEqual(importer.get_main_pagetitle(), "Start")
            self.assertEqual(importer.get_namespace_map().localized[6], "File")
            self.assertEqual(importer.get_title_case(), "first-letter")  # MediaWiki's default

class EndToEndTest(TempDirTestCase):
    """ yamdwe.main() from the XML dump into a temporary Dokuwiki directory """

    def run_yamdwe(self, *options):
        import yamdwe
        root = os.path.join(self.tmp, "dokuwiki")
        os.makedirs(os.path.join(root, "data"))
        os.makedirs(os.path.join(root, "conf"))
        shutil.copytree(os.path.join(FIXTURE_DOKUWIKI, "inc"), os.path.join(root, "inc"))
        with open(os.path.join(root, "conf", "local.php"), "w") as f:
            f.write("<?php\n")
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["yamdwe.py", *options, DUMP, root]), contextlib.redirect_stdout(out):
            yamdwe.main()
        return root, out.getvalue()

    def read(self, root, *path):
        with open(os.path.join(root, "data", *path), encoding="utf-8") as f:
            return f.read()

    def test_export_from_dump(self):
        root, out = self.run_yamdwe("--namespace", "intern")
        self.assertIn("Found 3 pages to export", out)
        self.assertIn("The XML dump contains no image files", out)
        self.assertTrue(out.rstrip().endswith("Done."))
        # the redirect page is written for the Dokuwiki pageredirect plugin
        self.assertEqual(self.read(root, "pages", "intern", "old_page.txt"), "~~REDIRECT>intern:zuerich_cafe~~\n")
        changes = [line.split("\t") for line in self.read(root, "meta", "intern", "zuerich_cafe.changes").splitlines()]
        # the revision with hidden text is skipped, the hidden user and comment stay empty
        self.assertEqual([(c[2], c[4], c[5]) for c in changes], [("C", "bob", "New"), ("E", "", "")])
        self.assertFalse(os.path.exists(os.path.join(root, "data", "pages", "intern", "user")))
        # the main page 'Main Page' becomes the namespace start page
        self.assertIn("Main page 'Main Page' becomes 'intern:start'", out)
        self.assertIn("Welcome to the wiki!", self.read(root, "pages", "intern", "start.txt"))
        self.assertFalse(os.path.exists(os.path.join(root, "data", "pages", "intern", "main_page.txt")))

    def test_keep_main_page_name(self):
        root, _ = self.run_yamdwe("--namespace", "intern", "--keep_main_page_name")
        self.assertIn("Welcome to the wiki!", self.read(root, "pages", "intern", "main_page.txt"))
        self.assertFalse(os.path.exists(os.path.join(root, "data", "pages", "intern", "start.txt")))


if __name__ == "__main__":
    unittest.main()

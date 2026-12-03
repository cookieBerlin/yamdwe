#!/usr/bin/env python3
"""
Tests for MediaWiki redirect pages (mediawiki_redirects.py and the exporter): recognizing redirects
in any wiki language, and writing them for the DokuWiki pageredirect plugin, as a link, or not at all.

Run with:  .venv/bin/python -m unittest tests.redirects_tests
"""
import contextlib, gzip, io, os, shutil, sys, tempfile, unittest
from unittest import mock

import dokuwiki, mediawiki_dump, mediawiki_redirects, names, yamdwe
from tests.mediawiki_tests import ImporterTestCase

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")
DUMP = os.path.join(HERE, "fixtures", "mediawiki_dump_redirects_de.xml")


class RedirectWordsTest(unittest.TestCase):
    def setUp(self):
        self.words = mediawiki_redirects.RedirectWords(["umleitung", "#", " "])

    def test_redirects(self):
        cases = [
            ("#REDIRECT [[Main Page]]", "Main Page"),
            ("#redirect[[Main Page]]", "Main Page"),               # case-insensitive, no space needed
            ("  \n#REDIRECT : [[ Main Page |label]] text", "Main Page"),  # whitespace, ':', a label and more text
            ("#WEITERLEITUNG [[Über uns#Kontakt]]\n[[Kategorie:Alt]]", "Über uns#Kontakt"),
            ("#Redirección [[Página]]", "Página"),                 # case-insensitive beyond ASCII
            ("#UMLEITUNG [[Ziel]]", "Ziel"),                       # an extra word, given without '#'
            ("#REDIRECT [[:Category:Old]]", ":Category:Old"),
        ]
        for text, target in cases:
            with self.subTest(text=text):
                self.assertEqual(self.words.target(text), target)

    def test_no_redirects(self):
        for text in ["# list item", "Text\n#REDIRECT [[Main Page]]", "#REDIRECT Main Page", "#REDIRECTED [[A]]",
                     "#REDIRECT [[#Section]]", "#REDIRECT [[]]", "#UMLEITUNGEN [[A]]", ""]:
            with self.subTest(text=text):
                self.assertIsNone(self.words.target(text))

    def test_words(self):
        self.assertEqual(mediawiki_redirects.normalize_word(" #weiterleitung "), "#WEITERLEITUNG")
        self.assertEqual(mediawiki_redirects.normalize_word("##"), "")
        self.assertIn("#UMLEITUNG", self.words.words)
        self.assertNotIn("", self.words.words)

    def test_words_from_api(self):
        query = {"magicwords": [{"name": "notoc", "aliases": ["__NOTOC__"]}, {"name": "redirect", "aliases": ["#WEITERLEITUNG", "#REDIRECT"]}]}
        self.assertEqual(mediawiki_redirects.words_from_api(query), ["#WEITERLEITUNG", "#REDIRECT"])
        self.assertEqual(mediawiki_redirects.words_from_api({}), [])


class ImporterWordsTest(ImporterTestCase):
    def test_api(self):
        self.assertEqual(self.importer().get_redirect_words(), ["#WEITERLEITUNG", "#UMLEITUNG", "#REDIRECT"])

    def test_dump(self):
        importer = mediawiki_dump.DumpImporter(DUMP)
        self.assertEqual(importer.get_redirect_words(), [])
        with contextlib.redirect_stdout(io.StringIO()):
            pages = {page["title"]: page for page in importer.get_all_pages()}
        self.assertEqual(pages["Alte Seite"]["redirect"], "Über uns")
        self.assertNotIn("redirect", pages["Über uns"])


class RedirectExportTest(unittest.TestCase):
    """ yamdwe.main() with the German test dump of redirect pages """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=HERE, prefix=".test-")
        self.root = os.path.join(self._tmp.name, "dokuwiki")
        os.makedirs(os.path.join(self.root, "data"))
        os.makedirs(os.path.join(self.root, "conf"))
        shutil.copytree(os.path.join(FIXTURE_DOKUWIKI, "inc"), os.path.join(self.root, "inc"))

    def tearDown(self):
        self._tmp.cleanup()
        names.configure_from_dokuwiki(FIXTURE_DOKUWIKI)
        dokuwiki.set_namespaces(None)

    def export(self, *options):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["yamdwe.py", "--namespace", "intern", *options, DUMP, self.root]), contextlib.redirect_stdout(out):
            yamdwe.main()
        return out.getvalue()

    def path(self, *parts):
        return os.path.join(self.root, "data", *parts)

    def page(self, name):
        with open(self.path("pages", "intern", name + ".txt"), encoding="utf-8") as f:
            return f.read()

    def attic(self, name):
        """ All revisions of a page, oldest first """
        directory = self.path("attic", "intern")
        result = []
        for filename in sorted(f for f in os.listdir(directory) if f.startswith(name + ".")):
            with gzip.open(os.path.join(directory, filename), "rt", encoding="utf-8") as f:
                result.append(f.read())
        return result

    def test_plugin_markdown(self):
        out = self.export("--format", "markdown")
        self.assertEqual(self.page("alte_seite"), "#redirect intern:ueber_uns#kontakt\n")
        self.assertEqual(self.attic("alte_seite"), ["Some old content.\n", "#redirect intern:ueber_uns#kontakt\n"])  # history kept
        self.assertEqual(self.page("startseite"), "#redirect intern:start\n")  # the main page became intern:start
        # the plugin cannot redirect to files and special pages: written as a link
        self.assertEqual(self.page("logo"), "This page has moved to ![Datei:Logo.png](intern:file:logo.png?linkonly).\n")
        self.assertEqual(self.page("aenderungen"), "This page has moved to [[:intern:start?do=recent|Spezial:Letzte Änderungen]].\n")
        self.assertIn("WARNING: Redirect of page 'Logo' to 'Datei:Logo.png' is written as a link", out)
        # not redirects
        self.assertTrue(self.page("start").startswith("1.  A numbered list\n2.  is not a redirect\n"))
        # an unknown redirect word: the dump's <redirect> mark gives a warning
        self.assertIn("WARNING: MediaWiki marks page 'Umleitung' as a redirect to 'Über uns', but its text does not start "
                      "with a known redirect word; add the word with --redirect_words", out)
        self.assertEqual(self.page("umleitung"), "1.  UMLEITUNG [Über uns](intern:ueber_uns)\n")

    def test_plugin_dokuwiki_syntax_and_extra_word(self):
        out = self.export("--redirect_words", "#UMLEITUNG")
        self.assertEqual(self.page("alte_seite"), "~~REDIRECT>intern:ueber_uns#kontakt~~\n")
        self.assertEqual(self.page("startseite"), "~~REDIRECT>intern:start~~\n")
        self.assertEqual(self.page("umleitung"), "~~REDIRECT>intern:ueber_uns~~\n")
        self.assertEqual(self.page("logo"), "This page has moved to {{intern:file:logo.png?linkonly|Datei:Logo.png}}.")
        self.assertNotIn("MediaWiki marks page", out)
        # the size in the history is the size of the written redirect
        changes = self.path("meta", "intern", "alte_seite.changes")
        with open(changes, encoding="utf-8") as f:
            last = f.read().splitlines()[-1].split("\t")
        self.assertEqual(last[3:6], ["intern:alte_seite", "bob", "Moved to Über uns"])
        self.assertEqual(int(last[7]), len("~~REDIRECT>intern:ueber_uns#kontakt~~\n") - len("Some old content."))

    def test_markdown_marker(self):
        self.export("--format", "markdown", "--markdown_flavor", "commonmark", "--markdown_marker")
        self.assertEqual(self.page("alte_seite"), "<!DOCTYPE markdown>\n#redirect intern:ueber_uns#kontakt\n")

    def test_link(self):
        self.export("--format", "markdown", "--redirects", "link")
        self.assertEqual(self.page("alte_seite"), "This page has moved to [Über uns#Kontakt](intern:ueber_uns#Kontakt).\n")
        self.assertEqual(self.page("startseite"), "This page has moved to [Hauptseite](intern:start).\n")
        self.export("--redirects", "link")
        self.assertEqual(self.page("alte_seite"), "This page has moved to [[intern:ueber_uns#Kontakt|Über uns#Kontakt]].")

    def test_skip(self):
        out = self.export("--redirects", "skip", "--redirect_words", "UMLEITUNG")
        self.assertEqual(sorted(os.listdir(self.path("pages", "intern"))), ["start.txt", "ueber_uns.txt"])
        self.assertIn("Skipping redirect page 'Alte Seite' (to 'Über uns#Kontakt')", out)
        self.assertFalse(os.path.exists(self.path("meta", "intern", "alte_seite.changes")))

    def test_unknown_mode(self):
        with self.assertRaisesRegex(RuntimeError, "Unknown redirects mode 'forward' \\(supported: plugin, link, skip\\)"):
            dokuwiki.Exporter(self.root, redirects="forward")


if __name__ == "__main__":
    unittest.main()

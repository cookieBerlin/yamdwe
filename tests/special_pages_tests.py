"""
Tests for links to MediaWiki special pages as links to DokuWiki actions (special_pages.py, --special_pages, --special_page).
"""
import contextlib, io, os, shutil, sys, tempfile, unittest
from unittest import mock

import dokuwiki, mdcontent, mediawiki_namespaces, names, special_pages, wikicontent

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")
TEXT = "[[Spezial:Recentchanges|Changes]] [[special:Userlogin|log in]] [[Spezial:Letzte_Änderungen]] [[Spezial:Export|export]]\n"


def setUpModule():
    names.configure_from_dokuwiki(FIXTURE_DOKUWIKI)


def target(name):
    return special_pages.SpecialPages(":intern:start", "intern:file", "intern:kategorie", lambda t: ":intern:" + names.clean_id(t),
                                      {"Contributions": ":intern:start?do=recent", "Export": ""}).target(name)


class TargetTest(unittest.TestCase):
    def test_targets(self):
        cases = {
            "Recentchanges": ":intern:start?do=recent", "Letzte_Änderungen": ":intern:start?do=recent",
            "recent changes": ":intern:start?do=recent", "Allpages": ":intern:start?do=index",
            "Präfixindex": ":intern:start?do=index", "Watchlist": ":intern:start?do=subscribe",
            "Suche/a b&c": ":intern:start?do=search&q=a%20b%26c", "Search": ":intern:start?do=search&q=",
            "Hochladen": ":intern:start?do=media&ns=intern:file", "Linkliste/Über uns": ":intern:ueber_uns?do=backlink",
            "Anmelden": ":intern:start?do=login", "CreateAccount": ":intern:start?do=register",
            "Kategorien": ":intern:start?do=index&idx=intern:kategorie",
            "Contributions/Alice": ":intern:start?do=recent",  # --special_page
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(target(name), expected)
        for name in ("Export", "Randompage", "Whatlinkshere", "Linkliste/ "):
            with self.subTest(name=name):
                self.assertIsNone(target(name))

    def test_parse_mappings(self):
        self.assertEqual(special_pages.parse_mappings(["Contributions = :intern:start?do=recent", "Export="]),
                         {"Contributions": ":intern:start?do=recent", "Export": ""})
        self.assertEqual(special_pages.parse_mappings(None), {})
        for value in ("Export", "=x"):
            with self.subTest(value=value), self.assertRaises(RuntimeError):
                special_pages.parse_mappings([value])


class ConverterTest(unittest.TestCase):
    def setUp(self):
        dokuwiki.set_namespaces(mediawiki_namespaces.NamespaceMap({-1: "Spezial"}), "localized")

    def tearDown(self):
        dokuwiki.set_namespaces(None)

    def test_markdown(self):
        for flavor in ("core", "commonmark"):
            with self.subTest(flavor=flavor):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    text = mdcontent.convert_pagecontent("x", TEXT, "intern:", {}, flavor=flavor, special_target=target)
                self.assertEqual(text, "[[:intern:start?do=recent|Changes]] [[:intern:start?do=login|log in]] "
                                       "[[:intern:start?do=recent|Spezial:Letzte_Änderungen]] export\n")
                self.assertIn("WARNING: Ignoring link to special page Spezial:Export", out.getvalue())

    def test_markdown_table(self):
        text = "{|\n| colspan=2 | [[Spezial:Watchlist|watch]]\n|}\n"
        self.assertEqual(mdcontent.convert_pagecontent("x", text, "intern:", {}, special_target=target),
                         "| [[:intern:start?do=subscribe|watch]] ||\n")

    def test_dokuwiki_syntax(self):
        with contextlib.redirect_stdout(io.StringIO()):
            text = wikicontent.convert_pagecontent("x", TEXT, "intern:", {}, special_target=target)
        self.assertEqual(text, "[[:intern:start?do=recent|Changes]] [[:intern:start?do=login|log in]] "
                               "[[:intern:start?do=recent|Spezial:Letzte_Änderungen]] export\n")

    def test_without_targets(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(mdcontent.convert_pagecontent("x", TEXT, "intern:", {}), "Changes log in Spezial:Letzte_Änderungen export\n")
            self.assertEqual(wikicontent.convert_pagecontent("x", TEXT, "intern:", {}), "Changes log in Spezial:Letzte_Änderungen export\n")


class ExporterTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=HERE, prefix=".test-")
        self.root = os.path.join(self._tmp.name, "dokuwiki")
        os.makedirs(os.path.join(self.root, "data"))
        os.makedirs(os.path.join(self.root, "conf"))
        shutil.copytree(os.path.join(FIXTURE_DOKUWIKI, "inc"), os.path.join(self.root, "inc"))

    def tearDown(self):
        self._tmp.cleanup()

    def export(self, namespace="intern", **kwargs):
        page = {"title": "Page", "revisions": [{"timestamp": "2020-01-01T10:00:00Z", "user": "A", "comment": "", "size": 1,
                                                "*": "[[Spezial:Recentchanges|Changes]] [[Spezial:Kategorien|cats]] [[Spezial:Linkliste/Main Page|links]]"}]}
        with contextlib.redirect_stdout(io.StringIO()):
            exporter = dokuwiki.Exporter(self.root, namespace=namespace, output_format="markdown",
                                         namespace_map=mediawiki_namespaces.NamespaceMap({-1: "Spezial", 14: "Kategorie"}), **kwargs)
            exporter.write_pages([page], "Main Page")
        with open(os.path.join(self.root, "data", "pages", *(namespace.split(":") if namespace else []), "page.txt"), encoding="utf-8") as f:
            return f.read()

    def test_link(self):
        self.assertEqual(self.export(), "[[:intern:start?do=recent|Changes]] [[:intern:start?do=index&idx=intern:kategorie|cats]] "
                                        "[[:intern:start?do=backlink|links]]\n")

    def test_without_namespace(self):
        self.assertEqual(self.export(namespace=None), "[[:start?do=recent|Changes]] [[:start?do=index&idx=kategorie|cats]] "
                                                      "[[:start?do=backlink|links]]\n")

    def test_text_and_mappings(self):
        self.assertEqual(self.export(special_pages_mode="text"), "Changes cats links\n")
        self.tearDown()
        self.setUp()
        self.assertEqual(self.export(special_page_mappings={"Recentchanges": ":intern:wiki:changes", "Kategorien": ""}),
                         "[[:intern:wiki:changes|Changes]] cats [[:intern:start?do=backlink|links]]\n")
        with self.assertRaises(RuntimeError), contextlib.redirect_stdout(io.StringIO()):
            dokuwiki.Exporter(self.root, output_format="markdown", special_pages_mode="links")

    def test_cli(self):
        import yamdwe
        argv = ["yamdwe.py", "--special_page", "Export", os.path.join(HERE, "fixtures", "mediawiki_dump.xml"), self.root]
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError):
            yamdwe.main()


if __name__ == "__main__":
    unittest.main()

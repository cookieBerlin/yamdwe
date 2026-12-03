#!/usr/bin/env python3
"""
Tests for MediaWikis in other languages: mediawiki_namespaces.NamespaceMap, the automatic
rewriting of localized link prefixes, --namespace_names, and end-to-end exports of the German
and French test dumps (tests/fixtures/mediawiki_dump_de.xml, mediawiki_dump_fr.xml).

Run with:  .venv/bin/python -m unittest tests.multilingual_tests
"""
import contextlib, io, os, shutil, sys, tempfile, unittest
from unittest import mock

import dokuwiki, mediawiki, mediawiki_dump, mediawiki_namespaces

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")
DUMPS = {lang: os.path.join(HERE, "fixtures", "mediawiki_dump_%s.xml" % lang) for lang in ("de", "fr")}

# the parts of the API siteinfo response of a German wiki that are used
GERMAN_API_SITEINFO = {
    "namespaces": {
        "-2": {"id": -2, "canonical": "Media", "*": "Medium"},
        "0": {"id": 0, "*": ""},
        "2": {"id": 2, "canonical": "User", "*": "Benutzer"},
        "6": {"id": 6, "canonical": "File", "*": "Datei"},
        "14": {"id": 14, "canonical": "Category", "*": "Kategorie"},
        "100": {"id": 100, "canonical": "Portal", "*": "Portal"},
    },
    "namespacealiases": [{"id": 6, "*": "Bild"}, {"id": 2, "*": "Benutzerin"}],
}


def german_map():
    with contextlib.redirect_stdout(io.StringIO()):
        return mediawiki_dump.DumpImporter(DUMPS["de"]).get_namespace_map()


class NamespaceMapTest(unittest.TestCase):
    def tearDown(self):
        dokuwiki.set_namespaces(None)

    def test_lookup(self):
        ns = german_map()
        self.assertEqual(ns.number("Datei"), 6)
        self.assertEqual(ns.number("datei"), 6)
        self.assertEqual(ns.number("File"), 6)      # canonical names always work
        self.assertEqual(ns.number("Image"), 6)     # core alias
        self.assertEqual(ns.number("Benutzer_Diskussion"), 3)
        self.assertEqual(ns.number("benutzer  diskussion"), 3)
        self.assertIsNone(ns.number("Projects"))

    def test_split_and_title(self):
        ns = german_map()
        self.assertEqual(ns.split("Benutzer:Alice"), (2, "Alice"))
        self.assertEqual(ns.split("Projects:Foo"), (0, "Projects:Foo"))
        self.assertEqual(ns.title("User:Alice"), "Benutzer:Alice")
        self.assertEqual(ns.title("Benutzer:Alice", "canonical"), "User:Alice")
        self.assertEqual(ns.title("Benutzer_Diskussion:Alice", "canonical"), "User talk:Alice")
        # media always use the canonical file namespace
        self.assertEqual(ns.title("Datei:Logo.png"), "File:Logo.png")
        self.assertEqual(ns.title("Projects:Foo", "canonical"), "Projects:Foo")
        with self.assertRaises(RuntimeError):
            ns.title("Benutzer:Alice", "english")

    def test_link_mappings(self):
        mappings = german_map().link_mappings()
        self.assertEqual(mappings["datei"], "File")
        self.assertEqual(mappings["medium"], "Media")
        self.assertEqual(mappings["kategorie"], "Category")
        self.assertEqual(mappings["image"], "File")
        self.assertNotIn("benutzer", mappings)  # only file, media and category prefixes are rewritten

    def test_from_api_with_aliases(self):
        ns = mediawiki_namespaces.NamespaceMap.from_api(GERMAN_API_SITEINFO)
        self.assertEqual(ns.number("Bild"), 6)
        self.assertEqual(ns.number("Benutzerin"), 2)
        self.assertEqual(ns.title("Benutzerin:Alice"), "Benutzer:Alice")
        self.assertEqual(ns.title("Portal:Foo", "canonical"), "Portal:Foo")
        self.assertEqual(ns.link_mappings()["bild"], "File")

    def test_api_importer(self):
        importer = mediawiki.Importer.__new__(mediawiki.Importer)  # skip the network calls in __init__
        importer.mw = mock.Mock(call=mock.Mock(return_value={"query": GERMAN_API_SITEINFO}))
        ns = importer.get_namespace_map()
        importer.mw.call.assert_called_once_with({"action": "query", "meta": "siteinfo", "siprop": "namespaces|namespacealiases"})
        self.assertEqual(ns.number("Bild"), 6)

    def test_pagenames(self):
        import names
        names.configure_from_dokuwiki(FIXTURE_DOKUWIKI)
        dokuwiki.set_namespaces(german_map(), "localized")
        self.assertEqual(dokuwiki.make_dokuwiki_pagename("User:Alice"), "benutzer:alice")
        dokuwiki.set_namespaces(german_map(), "canonical")
        self.assertEqual(dokuwiki.make_dokuwiki_pagename("Benutzer:Alice"), "user:alice")
        self.assertEqual(dokuwiki.make_dokuwiki_pagename("Datei:Logo.png"), "file:logo.png")
        self.assertEqual(dokuwiki.namespace_number("Spezial:Suche"), -1)
        dokuwiki.set_namespaces(None)
        self.assertEqual(dokuwiki.make_dokuwiki_pagename("Benutzer:Alice"), "benutzer:alice")
        with self.assertRaises(RuntimeError):
            dokuwiki.set_namespaces(None, "english")


    def test_empty_alias_is_ignored(self):
        ns = mediawiki_namespaces.NamespaceMap({6: "Datei"}, aliases={"": 6, "Bild": 6})
        self.assertIsNone(ns.number(""))
        self.assertEqual(ns.number("bild"), 6)

class LocalizedExportTest(unittest.TestCase):
    """ yamdwe.main() with the German and French test dumps, both output formats and namespace name modes """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=HERE, prefix=".test-")
        self.root = os.path.join(self._tmp.name, "dokuwiki")
        os.makedirs(os.path.join(self.root, "data"))
        os.makedirs(os.path.join(self.root, "conf"))
        shutil.copytree(os.path.join(FIXTURE_DOKUWIKI, "inc"), os.path.join(self.root, "inc"))

    def tearDown(self):
        self._tmp.cleanup()
        dokuwiki.set_namespaces(None)

    def export(self, lang, *options):
        import yamdwe
        argv = ["yamdwe.py", "--namespace", "intern", "--dump_namespaces", "0,2", *options, DUMPS[lang], self.root]
        out = io.StringIO()
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out):
            yamdwe.main()
        return out.getvalue()

    def read(self, *path):
        with open(os.path.join(self.root, "data", "pages", *path), encoding="utf-8") as f:
            return f.read()

    def test_markdown(self):
        cases = [
            ("de", "localized", "benutzer", "benutzer_diskussion"),
            ("de", "canonical", "user", "user_talk"),
            ("fr", "localized", "utilisateur", "discussion_utilisateur"),
            ("fr", "canonical", "user", "user_talk"),
        ]
        for lang, mode, user_ns, talk_ns in cases:
            with self.subTest(lang=lang, mode=mode):
                self.setUp()
                self.export(lang, "--format", "markdown", "--namespace_names", mode)
                start = self.read("intern", "start.txt")
                self.assertEqual(start.split("\n")[0],
                                 "Welcome! ![Logo](intern:file:logo.png?100) ![Plan](intern:file:plan.pdf?linkonly) "
                                 "[Alice](intern:%s:alice) [talk](intern:%s:alice) ![logo file](intern:file:logo.png?linkonly)" % (user_ns, talk_ns))
                self.assertNotIn("Test", start)  # the category link is dropped
                self.assertEqual(self.read("intern", user_ns, "alice.txt"), "Hello, back to the [main page](intern:start).\n")
                self.tearDown()

    def test_dokuwiki_syntax(self):
        for lang, user_ns in (("de", "benutzer"), ("fr", "utilisateur")):
            with self.subTest(lang=lang):
                self.setUp()
                self.export(lang)
                start = self.read("intern", "start.txt")
                self.assertIn("{{intern:file:logo.png?100|Logo}}", start)
                self.assertIn("{{intern:file:plan.pdf?linkonly|Plan}}", start)
                self.assertIn("{{intern:file:logo.png?linkonly|logo file}}", start)
                self.assertIn("[[intern:%s:alice|Alice]]" % user_ns, start)
                self.assertNotIn("Test", start)
                self.assertIn("[[intern:start|main page]]", self.read("intern", user_ns, "alice.txt"))
                self.tearDown()

    def test_extra_alias_with_link_mapping(self):
        # aliases like the German 'Bild' are not in an XML dump; --link_mapping adds them
        page = {"title": "Seite", "revisions": [{"timestamp": "2020-01-01T10:00:00Z", "user": "A", "comment": "", "size": 1,
                                                 "*": "[[Bild:Old.png|20px]] [[Datei:New.png|20px]]"}]}
        with contextlib.redirect_stdout(io.StringIO()):
            dokuwiki.Exporter(self.root, output_format="markdown", namespace_map=german_map(),
                              link_mappings={"Bild": "File"}).write_pages([page])
        self.assertEqual(self.read("seite.txt"), "![Old.png](file:old.png?20) ![New.png](file:new.png?20)\n")

    def test_ns_parser_function(self):
        # '[[{{ns:3}}:Alice]]': Pandoc and mwlib dropped the call, the link stayed as text
        for output_format, text, expected in (
                ("markdown", "[[{{ns:3}}:Alice|talk]] {{NS:User}} <nowiki>{{ns:2}}</nowiki>",
                 "[talk](benutzer_diskussion:alice) Benutzer \\{\\{ns\\:2\\}\\}\n"),
                ("dokuwiki", "[[{{ns:3}}:Alice|talk]] {{NS:User}}\n", "[[benutzer_diskussion:alice|talk]] Benutzer\n")):
            page = {"title": "Seite", "revisions": [{"timestamp": "2020-01-01T10:00:00Z", "user": "A", "comment": "", "size": 1, "*": text}]}
            with self.subTest(output_format=output_format), contextlib.redirect_stdout(io.StringIO()):
                dokuwiki.Exporter(self.root, output_format=output_format, namespace_map=german_map()).write_pages([page])
                self.assertEqual(self.read("seite.txt"), expected)

    def test_evaluate_ns(self):
        ns = german_map()
        self.assertEqual(ns.evaluate_ns("{{ns:3}}|{{ NS : benutzer_diskussion }}|{{nse:3}}|{{ns:0}}|{{ns:-1}}|{{ns:99}}|{{ns:Foo}}|{{ns:2|x}}"),
                         "Benutzer Diskussion|Benutzer Diskussion|Benutzer_Diskussion||Spezial|{{ns:99}}|{{ns:Foo}}|{{ns:2|x}}")


if __name__ == "__main__":
    unittest.main()

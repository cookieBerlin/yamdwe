#!/usr/bin/env python3
"""
Tests for mediawiki_templates.py (--list_templates, the template inventory).

Run with:  .venv/bin/python -m unittest tests.mediawiki_templates_tests
"""
import contextlib, io, json, os, shutil, sys, tempfile, unittest
from unittest import mock

import mediawiki_dump, mediawiki_templates

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")
DUMP = os.path.join(HERE, "fixtures", "mediawiki_dump.xml")
DUMPS = {lang: os.path.join(HERE, "fixtures", "mediawiki_dump_%s.xml" % lang) for lang in ("de", "fr")}


def namespace_map(lang):
    with contextlib.redirect_stdout(io.StringIO()):
        return mediawiki_dump.DumpImporter(DUMPS[lang]).get_namespace_map()


class TemplateCallsTest(unittest.TestCase):
    def test_calls_including_nested(self):
        text = "a {{Info|x={{Flag|de}}}} b {{Note}} {{{param}}} c"
        self.assertEqual(mediawiki_templates.template_calls(text), ["{{Info|x={{Flag|de}}}}", "{{Flag|de}}", "{{Note}}"])

    def test_unbalanced_braces(self):
        self.assertEqual(mediawiki_templates.template_calls("{{Open| no end"), [])
        self.assertEqual(mediawiki_templates.template_calls("}} {{A}}"), ["{{A}}"])

    def test_names(self):
        name = mediawiki_templates.template_name
        self.assertEqual(name("{{info box|x=1}}"), "Info box")
        self.assertEqual(name("{{ Info_Box \n|x=1}}"), "Info Box")
        self.assertEqual(name("{{Template:Note}}"), "Note")
        self.assertEqual(name("{{subst:Note}}"), "Note")
        self.assertIsNone(name("{{#if:a|b}}"))
        self.assertIsNone(name("{{PAGENAME}}"))
        self.assertIsNone(name("{{DISPLAYTITLE:Title}}"))
        self.assertIsNone(name("{{User:Alice/Box}}"))  # transclusion of a page in another namespace
        self.assertIsNone(name("{{:Main Page}}"))       # transclusion of an article
        self.assertIsNone(name("{{MSGNW:Note}}"))       # the template source as text, kept by the Markdown converter
        self.assertIsNone(name("{{subst:msgnw:Note}}"))
        self.assertIsNone(name("{{\\cmd{a} \\b{\\c}}"))      # no valid title: MediaWiki shows it as text
        self.assertEqual(name("{{ {{x}} }}"), "{{x}}")       # a nested call in the name is allowed

    def test_localized_template_namespace(self):
        name = mediawiki_templates.template_name
        self.assertEqual(name("{{Vorlage:Hinweis}}", namespace_map("de")), "Hinweis")
        self.assertEqual(name("{{Modèle:Note}}", namespace_map("fr")), "Note")

    def test_inventory_counts(self):
        pages = [
            {"title": "A", "revisions": [{"*": "{{Note}} {{Note|x}} {{Box}}"}, {"*": "{{Old}}"}]},  # newest first
            {"title": "B", "revisions": [{"*": "{{Note}}"}, {"texthidden": ""}]},
        ]
        summary, calls = mediawiki_templates.inventory(pages)
        self.assertEqual(summary, [("Note", 2, 2), ("Box", 1, 1), ("Old", 0, 1)])
        self.assertEqual(calls, {"{{Box}}": "{{Box}}", "{{Note}}": "{{Note}}", "{{Note|x}}": "{{Note|x}}", "{{Old}}": "{{Old}}"})


    def test_empty_name_and_parser_functions_in_inventory(self):
        self.assertIsNone(mediawiki_templates.template_name("{{ _ |x}}"))
        summary, calls = mediawiki_templates.inventory([{"title": "A", "revisions": [{"*": "{{#if:a|b}} {{ _ }} {{Note}}"}]}])
        self.assertEqual(summary, [("Note", 1, 1)])
        self.assertEqual(calls, {"{{Note}}": "{{Note}}"})

class ListTemplatesOptionTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=HERE, prefix=".test-")
        self.root = os.path.join(self._tmp.name, "dokuwiki")
        os.makedirs(os.path.join(self.root, "data"))
        shutil.copytree(os.path.join(FIXTURE_DOKUWIKI, "inc"), os.path.join(self.root, "inc"))

    def tearDown(self):
        self._tmp.cleanup()

    def test_list_templates_does_not_export(self):
        import yamdwe
        target = os.path.join(self._tmp.name, "templates.json")
        pages = [{"title": "A", "pageid": 1, "revisions": [{"timestamp": "2020-01-01T10:00:00Z", "user": "x", "*": "{{Note|important}} text"}]}]
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["yamdwe.py", "--list_templates", target, DUMP, self.root]), \
             mock.patch.object(mediawiki_dump.DumpImporter, "get_all_pages", return_value=pages), \
             contextlib.redirect_stdout(out):
            yamdwe.main()
        with open(target, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"{{Note|important}}": "{{Note|important}}"})
        self.assertIn("Note", out.getvalue())
        self.assertIn("Found 1 templates in 1 distinct calls", out.getvalue())
        self.assertFalse(os.path.exists(os.path.join(self.root, "data", "pages")))


if __name__ == "__main__":
    unittest.main()

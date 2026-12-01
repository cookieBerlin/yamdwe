"""
Tests for pages that get the same Dokuwiki id (dokuwiki.resolve_collisions and the export).
"""
import contextlib, gzip, io, os, shutil, tempfile, unittest

import dokuwiki, mediawiki_namespaces, mediawiki_redirects, names

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")


def setUpModule():
    names.configure_from_dokuwiki(FIXTURE_DOKUWIKI)


def page(title, *revisions):
    """ revisions: (timestamp, text) oldest first; the page has them newest first like the importers """
    return {"title": title, "revisions": [{"timestamp": ts, "user": "A", "comment": "c%d" % i, "size": 1, "*": text}
                                          for i, (ts, text) in reversed(list(enumerate(revisions)))]}


def resolve(pages, first_letter=True):
    target = mediawiki_redirects.RedirectWords().target
    return dokuwiki.resolve_collisions(pages, lambda title: dokuwiki.make_dokuwiki_pagename(title.lstrip(":")), target, first_letter)


class ResolveTest(unittest.TestCase):
    def test_no_collisions(self):
        pages = [page("A", ("2020-01-01T00:00:00Z", "a")), page("B", ("2020-01-01T00:00:00Z", "b")), page("", ("2020-01-01T00:00:00Z", "x"))]
        self.assertEqual(resolve(pages), (pages, []))

    def test_redirect_to_its_twin(self):
        main, redirect = page("Über", ("2020-01-01T00:00:00Z", "text")), page("Ueber", ("2020-01-02T00:00:00Z", "#REDIRECT [[Über]]"))
        result, messages = resolve([redirect, main])
        self.assertEqual(result, [main])
        self.assertEqual(messages, ["Skipping redirect page 'Ueber' to 'Über', both have the Dokuwiki id 'ueber'"])

    def test_redirects_to_each_other_are_merged(self):
        a, b = page("Ab", ("2020-01-01T00:00:00Z", "#REDIRECT [[AB]]")), page("AB", ("2020-01-02T00:00:00Z", "#REDIRECT [[Ab]]"))
        result, messages = resolve([a, b])
        self.assertEqual(len(result), 1)
        self.assertIn("are merged", messages[0])

    def test_lowercase_first_letter(self):
        lower, upper = page("Vorlage:zb", ("2006-02-03T00:00:00Z", "old")), page("Vorlage:Zb", ("2006-09-05T00:00:00Z", "new"))
        result, messages = resolve([lower, upper])
        self.assertEqual(result, [upper])
        self.assertEqual(messages, ["WARNING: Skipping page 'Vorlage:zb', MediaWiki shows 'Vorlage:Zb' for this title (first letter), "
                                    "both have the Dokuwiki id 'vorlage:zb'"])

    def test_case_sensitive_wiki_merges(self):
        lower, upper = page("zb", ("2006-02-03T00:00:00Z", "old")), page("Zb", ("2006-09-05T00:00:00Z", "new"))
        result, messages = resolve([lower, upper], first_letter=False)
        self.assertEqual([r["title"] for r in result], ["Zb"])
        self.assertIn("are merged", messages[0])

    def test_merged(self):
        small = page("Plan-a", ("2026-05-22T10:00:00Z", "s1"), ("2026-05-22T12:00:00Z", "s2"))
        big = page("Plan-A", ("2026-05-22T11:00:00Z", "b1"), ("2026-05-26T09:00:00Z", "b2"))
        result, messages = resolve([small, big])
        merged = result[0]
        self.assertEqual(merged["title"], "Plan-A")
        self.assertEqual(merged["merged_titles"], ["Plan-a"])
        self.assertEqual([(r["*"], r["page_title"]) for r in merged["revisions"]],
                         [("b2", "Plan-A"), ("s2", "Plan-a"), ("b1", "Plan-A"), ("s1", "Plan-a")])
        self.assertEqual(messages, ["WARNING: Pages 'Plan-a', 'Plan-A' have the same Dokuwiki id 'plan-a', their revisions are merged "
                                    "into one page history under 'Plan-A'"])

    def test_hidden_current_text(self):
        hidden = {"title": "Ueber", "revisions": [{"timestamp": "2020-01-03T00:00:00Z", "texthidden": ""},
                                                  {"timestamp": "2020-01-02T00:00:00Z", "*": "#REDIRECT [[Über]]"}]}
        empty = {"title": "UEBER", "revisions": [{"timestamp": "2020-01-01T00:00:00Z"}]}
        main = page("Über", ("2020-01-01T00:00:00Z", "text"))
        result, messages = resolve([hidden, main, empty])
        self.assertNotIn(hidden, result)
        self.assertEqual(len(result), 1)


class ExportTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=HERE, prefix=".test-")
        self.root = os.path.join(self._tmp.name, "dokuwiki")
        os.makedirs(os.path.join(self.root, "data"))
        os.makedirs(os.path.join(self.root, "conf"))
        shutil.copytree(os.path.join(FIXTURE_DOKUWIKI, "inc"), os.path.join(self.root, "inc"))

    def tearDown(self):
        self._tmp.cleanup()

    def export(self, pages, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            exporter = dokuwiki.Exporter(self.root, output_format="markdown", namespace_map=mediawiki_namespaces.NamespaceMap({10: "Vorlage"}),
                                         template_pages=[p for p in pages if p["title"].startswith("Vorlage:")])
            exporter.write_pages(pages, **kwargs)
        return out.getvalue()

    def read(self, *path):
        with open(os.path.join(self.root, "data", *path), encoding="utf-8") as f:
            return f.read()

    def test_merged_history(self):
        small = page("Plan-a", ("2026-05-22T10:00:00Z", "small"))
        big = page("Plan-A", ("2026-05-22T10:00:00Z", "big one"), ("2026-05-26T09:00:00Z", "big two"))
        output = self.export([small, big])
        self.assertIn("are merged into one page history under 'Plan-A'", output)
        self.assertEqual(self.read("pages", "plan-a.txt"), "big two\n")
        changes = [line.split("\t") for line in self.read("meta", "plan-a.changes").splitlines()]
        # same second: the later one gets the next second, Dokuwiki identifies revisions by their timestamp
        self.assertEqual([c[0] for c in changes], ["1779444000", "1779444001", "1779786000"])
        self.assertEqual([c[2] for c in changes], ["C", "E", "E"])
        attic = sorted(os.listdir(os.path.join(self.root, "data", "attic")))
        self.assertEqual(len(attic), 3)
        with gzip.open(os.path.join(self.root, "data", "attic", "plan-a.1779444000.txt.gz")) as f:
            self.assertIn(f.read().decode("utf-8"), ("small\n", "big one\n"))

    def test_skipped_pages_and_template_titles(self):
        pages = [page("Vorlage:zb", ("2006-02-03T00:00:00Z", "old")), page("Vorlage:Zb", ("2006-09-05T00:00:00Z", "'''new'''")),
                 page("Main", ("2020-01-01T00:00:00Z", "x\n{{Zb}}\ny")), page("MAIN", ("2020-01-02T00:00:00Z", "#REDIRECT [[Main]]"))]
        output = self.export(pages, first_letter=True)
        self.assertIn("Skipping page 'Vorlage:zb'", output)
        self.assertIn("Skipping redirect page 'MAIN' to 'Main'", output)
        self.assertEqual(self.read("pages", "main.txt"), "x **new** y\n")  # Vorlage:Zb, not the skipped Vorlage:zb
        self.assertEqual(self.read("pages", "vorlage", "zb.txt"), "**new**\n")


if __name__ == "__main__":
    unittest.main()

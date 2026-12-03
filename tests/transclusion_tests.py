#!/usr/bin/env python3
"""
Tests for templates in the Markdown output (mediawiki_transclusion.py, --templates).

Run with:  .venv/bin/python -m unittest tests.transclusion_tests
"""
import contextlib, io, os, sys, unittest
from unittest import mock

import dokuwiki, mediawiki, mediawiki_dump, mediawiki_namespaces, mediawiki_transclusion as mt, names
from tests.exporter_tests import FIXTURE_DOKUWIKI, TempDirTestCase, make_dokuwiki_root

HERE = os.path.dirname(os.path.abspath(__file__))
DUMP = os.path.join(HERE, "fixtures", "mediawiki_dump_templates.xml")
DE = mediawiki_namespaces.NamespaceMap({10: "Vorlage", 2: "Benutzer"})


def setUpModule():
    names.configure_from_dokuwiki(FIXTURE_DOKUWIKI)


def page(title, *revisions, ns=None):
    """ revisions: (timestamp, text), oldest first """
    result = {"title": title, "revisions": [{"timestamp": ts, "*": text} for ts, text in reversed(revisions)]}
    if ns is not None:
        result["ns"] = ns
    return result


def source(*pages):
    return mt.TemplateSource(list(pages), DE)


class PartsTest(unittest.TestCase):
    def test_split_call(self):
        self.assertEqual(mt.split_call("{{Name| a |key = b|[[x|y]]|{{T|1|2}}|c=d=e}}"),
                         ("Name", [("1", " a "), ("key", "b"), ("2", "[[x|y]]"), ("3", "{{T|1|2}}"), ("c", "d=e")]))
        self.assertEqual(mt.split_call("{{subst:Name|[[a=b]]}}"), ("Name", [("1", "[[a=b]]")]))
        self.assertEqual(mt.split_call("{{ Name\n}}"), ("Name", []))

    def test_outer_calls(self):
        text = "a {{A|{{B}}}} b {{{p|{{C}}}}} {{{{D}}}} {{E}}"
        self.assertEqual([text[s:e] for s, e in mt.outer_calls(text)], ["{{A|{{B}}}}", "{{C}}", "{{{{D}}}}", "{{E}}"])
        self.assertEqual(mt.outer_calls("}} {{open"), [])
        text = "{{{a}} {{B}}"  # a parameter closed with '}}'
        self.assertEqual([text[s:e] for s, e in mt.outer_calls(text)], ["{{B}}"])

    def test_template_body(self):
        self.assertEqual(mt.template_body("<noinclude>doc\n</noinclude>X<includeonly> Y</includeonly><NOINCLUDE>tail"), "X Y")
        self.assertEqual(mt.template_body("doc <onlyinclude>A</onlyinclude> more <onlyinclude>B"), "AB")

    def test_fill_parameters(self):
        body = "{{{1}}}-{{{ key |def}}}-{{{2|}}}-{{{a|{{{b|deep}}}}}}-{{{missing}}}"
        self.assertEqual(mt.fill_parameters(body, [("1", "one"), ("key", "K")]), "one-K--deep-{{{missing}}}")
        self.assertEqual(mt.fill_parameters("{{{a|{{{b}}}}}}", [("b", "B")]), "B")
        self.assertEqual(mt.fill_parameters("{{{a|{{PAGENAME}}}}} {{{b|{{X|{{Y}}}}}}}", []), "{{PAGENAME}} {{X|{{Y}}}}")
        # an argument that is the parameter again stops after MAX_DEPTH rounds
        self.assertEqual(mt.fill_parameters("{{{a}}}", [("a", "{{{a}}}x")]), "{{{a}}}" + "x" * mt.MAX_DEPTH)

    def test_template_page(self):
        text, params = mt.template_page("<noinclude>doc</noinclude>{{{1}}} {{{name|nobody}}} {{{a|{{{b}}}}}} {{{m|x@y}}} {{{n|\n}}}")
        # innermost parameters first
        self.assertEqual(text, "YAMDWEPARAM0X YAMDWEPARAM1X YAMDWEPARAM5X YAMDWEPARAM3X YAMDWEPARAM4X")
        self.assertEqual(params, ["@1@", "@name|nobody@", "@b@", "@m@", "@n@", "@a@"])
        self.assertEqual(mt.template_page("{{{a|{{PAGENAME}}}}}"), ("YAMDWEPARAM0X", ["@a|@"]))
        # nested deeper than MAX_DEPTH: the outer parameters stay
        deep = "{{{a|" * 25 + "x" + "}}}" * 25
        self.assertTrue(mt.template_page(deep)[0].startswith("{{{a|" * 5 + "YAMDWEPARAM"))

    def test_template_view(self):
        self.assertEqual(mt.template_view("<noinclude>doc </noinclude>{{{1}}} {{{a|{{{b}}}}}}<includeonly> {{Icon}}</includeonly>"),
                         "doc <nowiki>{{{1}}}</nowiki> {{{a|<nowiki>{{{b}}}</nowiki>}}}")
        self.assertEqual(mt.template_view("{{{a|{{PAGENAME}}}}}"), "<nowiki>{{{a|{{PAGENAME}}}}}</nowiki>")

    def test_on_own_line(self):
        text = "a\n {{X}} \nb {{Y}}\n{|\n| c\n{{Z}}\n|}\n{{W}}"
        own = {text[s:e]: mt._on_own_line(text, s, e) for s, e in mt.outer_calls(text)}
        self.assertEqual(own, {"{{X}}": True, "{{Y}}": False, "{{Z}}": False, "{{W}}": True})

    def test_plugin_installed(self):
        self.assertFalse(mt.plugin_installed(FIXTURE_DOKUWIKI))


class SourceTest(unittest.TestCase):
    def test_title_lookup(self):
        s = source(page("Vorlage:Box", ("2020", "B")), page("Vorlage:icon", ("2020", "i")), page("Main page", ("2020", "M")),
                   page("Benutzer:Alice/Sig", ("2020", "S")), page("Vorlage:Hidden", ))
        self.assertEqual(s.title("box"), "Vorlage:Box")  # first letter in upper case
        self.assertEqual(s.title("Vorlage:Box"), "Vorlage:Box")
        self.assertEqual(s.title("Template:Box"), "Vorlage:Box")
        self.assertEqual(s.title("icon"), "Vorlage:icon")  # as written first
        self.assertEqual(s.title(":Main_page"), "Main page")
        self.assertEqual(s.title("Benutzer:Alice/Sig"), "Benutzer:Alice/Sig")
        self.assertIsNone(s.title("Main page"))  # without ':' it is a template
        self.assertIsNone(s.title("Hidden"))  # no revision with text

    def test_text_at_time(self):
        s = source(page("Vorlage:T", ("2020-01-01T00:00:00Z", "old"), ("2021-01-01T00:00:00Z", "new")))
        self.assertEqual(s.text("Vorlage:T", "2019-01-01T00:00:00Z"), "old")  # before the template existed: the oldest
        self.assertEqual(s.text("Vorlage:T", "2020-06-01T00:00:00Z"), "old")
        self.assertEqual(s.text("Vorlage:T", "2021-01-01T00:00:00Z"), "new")


class ExpanderTest(unittest.TestCase):
    SOURCE = (page("Vorlage:Box", ("2020", "<noinclude>doc</noinclude>[{{{1}}}|{{{name|none}}}]")),
              page("Vorlage:Icon", ("2020", "(*)")), page("Vorlage:Loop", ("2020", "{{Loop}}")))

    def rewrite(self, text, mode="expand", templater_id=None, convert_value=None, keep_missing=False):
        expander = mt.Expander(source(*self.SOURCE), mode, templater_id, convert_value, keep_missing)
        return expander.rewrite(text, "2022")

    def test_expand(self):
        text, calls, expanded, missing = self.rewrite("a {{Box|x|name={{Icon}}}} {{Nope}} {{PAGENAME}} {{#if:a|b}} {{msgnw:Icon}} {{\\b{x}}} "
                                                      "<nowiki>{{Icon}}</nowiki><!-- {{Icon}} -->")
        self.assertEqual(text, "a [x|(*)] {{Nope}} {{PAGENAME}} b {{msgnw:Icon}} {{\\b{x}}} <nowiki>{{Icon}}</nowiki>")
        self.assertEqual((calls, expanded, missing), ([], {"Box", "Icon"}, {"Nope"}))

    def test_if_and_pagename(self):
        expander = mt.Expander(source(page("Vorlage:Color", ("2020", "[{{#if:{{{c|}}}|color: {{{c}}};|plain}}|{{{name|{{PAGENAME}}}}}]")),
                                      page("Vorlage:Space", ("2020", " "))), "expand")
        text = expander.rewrite("{{Color}} {{Color|c=red|name=x}} {{#if: {{Space}} | yes | no }} {{#if:a| yes }}/{{#if:|yes}}/{{#if:a}} "
                                "{{PAGENAME}} {{FULLPAGENAME}} {{PAGENAME:X}}", "2021", "Benutzer:Alice/Sub")[0]
        self.assertEqual(text, "[plain|Alice/Sub] [color: red;|x] no yes// Alice/Sub Benutzer:Alice/Sub {{PAGENAME:X}}")
        # not evaluated: an unfilled parameter in the test (template page, templater template), no title, nowiki
        text = "{{#if:{{{x}}}|a|b}} {{#if:YAMDWEPARAM0X|a}} {{PAGENAME}} <nowiki>{{#if:a|b}}</nowiki>"
        self.assertEqual(expander.rewrite(text, "2021")[0], text)

    def test_missing_kept_as_text(self):
        text, _, expanded, missing = self.rewrite("a {{Nope|x}} {{Box|{{Nope}}}} {{PAGENAME}}", keep_missing=True)
        self.assertEqual(text, "a <nowiki>{{Nope|x}}</nowiki> [<nowiki>{{Nope}}</nowiki>|none] {{PAGENAME}}")
        self.assertEqual((expanded, missing), ({"Box"}, {"Nope"}))

    def test_templater_on_own_line(self):
        ids = {"Vorlage:Box": ":intern:vorlage:box"}
        text, calls, expanded, _ = self.rewrite("a\n{{Box|x|name=[[a|b]]|c}}\nin {{Box}} line", "templater", ids.get, lambda v: v.upper())
        self.assertEqual(text, "a\n\n\nYAMDWETEMPLATE0X\n\n\nin [{{{1}}}|none] line")
        self.assertEqual(calls, ["{{template>:intern:vorlage:box|1=X|name=[[A\\|B]]|2=C}}"])
        self.assertEqual(expanded, {"Box"})

    def test_templater_falls_back_to_writing_out(self):
        ids = {"Vorlage:Box": ":intern:vorlage:box"}
        for convert in (lambda v: None, lambda v: v + "\n", lambda v: "}}"):
            text, calls, _, _ = self.rewrite("{{Box|x}}", "templater", ids.get, convert)
            self.assertEqual((text, calls), ("[x|none]", []))
        # template page not exported
        self.assertEqual(self.rewrite("{{Icon}}", "templater", ids.get)[0], "(*)")
        # without templater_id
        self.assertEqual(self.rewrite("{{Icon}}", "templater")[0], "(*)")

    def test_nesting_limit(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            text = self.rewrite("{{Loop}}")[0]
        self.assertEqual(text, "{{Loop}}")
        self.assertIn("nested more than 20 levels", out.getvalue())


class ImporterTest(unittest.TestCase):
    def test_dump_keeps_template_pages(self):
        importer = mediawiki_dump.DumpImporter(DUMP, [0])
        with contextlib.redirect_stdout(io.StringIO()):
            titles = [p["title"] for p in importer.get_template_pages()]
            pages = [p["title"] for p in importer.get_all_pages()]
        self.assertEqual(titles, ["Vorlage:Box", "Vorlage:Icon", "Vorlage:icon"])
        self.assertEqual(pages, ["Hauptseite", "Ziel"])

    def test_api_has_none(self):
        self.assertEqual(mediawiki.Importer.get_template_pages(None), [])


class ExporterTest(TempDirTestCase):
    def export(self, namespaces=(0, 10), plugin=True, **kwargs):
        root = make_dokuwiki_root(self.tmp)
        if plugin:
            os.makedirs(os.path.join(root, "lib", "plugins", "templater"))
            open(os.path.join(root, "lib", "plugins", "templater", "syntax.php"), "w").close()
        importer = mediawiki_dump.DumpImporter(DUMP, namespaces)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            exporter = dokuwiki.Exporter(root, output_format="markdown", namespace="intern", namespace_map=importer.get_namespace_map(),
                                         template_pages=importer.get_template_pages(), **kwargs)
            exporter.write_pages(importer.get_all_pages(), importer.get_main_pagetitle())
        pages = os.path.join(root, "data", "pages", "intern")

        def read(name):
            with open(os.path.join(pages, name), encoding="utf-8") as f:
                return f.read()
        return read, out.getvalue()

    def test_templater(self):
        read, out = self.export()
        start = read("start.txt")
        self.assertIn("\n{{template>:intern:vorlage:box|1=one|name=Alice}}\n", start)
        self.assertIn("{{template>:intern:vorlage:box|1=(\\*)|name=[target](intern:ziel) **bold**}}", start)
        self.assertIn("{{template>:intern:vorlage:box|1=multi|name=line}}", start)
        self.assertIn("New icon: (\\*) and (lower icon) in a line.", start)  # inline: written out
        self.assertIn("- list (\\*)", start)
        self.assertIn("| **Box** cell by nobody (\\*) | x   |", start)  # in a table
        self.assertIn("Target text", start)  # {{:Ziel}}
        self.assertEqual(read("vorlage/box.txt"), "**Box** @1@ by @name|nobody@ (old icon)\n")
        self.assertIn("Template calls on their own line become calls of the templater plugin", out)
        self.assertIn("have no template page, the Markdown converter keeps them as text (see --list_templates): Nope (1 of 2 revisions)", out)
        self.assertIn("\\{\\{Nope\\|x\\}\\}", start)
        self.assertIn("where the templater plugin does not work; the calls are written out with the template text: "
                      ":Ziel (1 of 2 revisions), Box (1 of 2 revisions), Icon (2 of 2 revisions), icon (1 of 2 revisions)", out)

    def test_old_revision_uses_the_template_of_its_time(self):
        self.export()
        import glob, gzip
        attic = sorted(glob.glob(os.path.join(self.tmp, "dokuwiki", "data", "attic", "intern", "start.*.txt.gz")))
        with gzip.open(attic[0], "rt", encoding="utf-8") as f:
            self.assertEqual(f.read(), "Old icon: (old icon)\n")

    def test_templates_not_exported_are_written_out(self):
        read, out = self.export(namespaces=(0,))
        self.assertNotIn("{{template>", read("start.txt"))
        self.assertIn("**Box** one by Alice (\\*)", read("start.txt"))

    def test_expand_without_plugin(self):
        read, out = self.export(plugin=False)
        self.assertNotIn("{{template>", read("start.txt"))
        self.assertIn("Template calls are written out with the text of their template pages.", out)
        self.assertNotIn("where the templater plugin does not work", out)
        # the template page as MediaWiki shows it
        self.assertEqual(read("vorlage/box.txt"), "Documentation of the box. **Box** \\{\\{\\{1\\}\\}\\} by \\{\\{\\{name\\|nobody\\}\\}\\}\n")

    def test_missing_templates_dropped(self):
        read, out = self.export(missing_templates="drop")
        self.assertNotIn("Nope", read("start.txt"))
        self.assertIn("have no template page, the Markdown converter drops them (see --list_templates): Nope (1 of 2 revisions)", out)
        with self.assertRaises(RuntimeError), contextlib.redirect_stdout(io.StringIO()):
            dokuwiki.Exporter(os.path.join(self.tmp, "dokuwiki"), output_format="markdown", missing_templates="keep")

    def test_drop(self):
        read, out = self.export(templates="drop")
        self.assertIn("New icon: and in a line.", read("start.txt"))
        self.assertIn("uses templates that are not in --template_replacements, the Markdown converter drops them", out)

    def test_no_template_pages(self):
        root = make_dokuwiki_root(self.tmp)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            exporter = dokuwiki.Exporter(root, output_format="markdown", templates="expand")
        self.assertEqual(exporter.templates, "drop")
        self.assertIn("No template pages", out.getvalue())

    def test_dokuwiki_format_ignores_templates(self):
        root = make_dokuwiki_root(self.tmp)
        with contextlib.redirect_stdout(io.StringIO()):
            exporter = dokuwiki.Exporter(root, templates="expand", template_pages=[page("Vorlage:X", ("2020", "x"))])
            exporter.write_pages([])
        self.assertIsNone(exporter.expander)

    def test_unknown_mode(self):
        with self.assertRaises(RuntimeError):
            dokuwiki.Exporter(make_dokuwiki_root(self.tmp), templates="inline")


if __name__ == "__main__":
    unittest.main()

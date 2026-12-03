#!/usr/bin/env python3
"""
Unit tests for the parts of yamdwe not covered by wikicontent_tests.py:
the DokuWiki exporter, the MediaWiki importer's error handling,
the bundled simplemediawiki HTTP auth, name munging and the user export.

Run with:  .venv/bin/python -m unittest tests.exporter_tests
"""
import base64, contextlib, gzip, io, json, os, shutil, sys, tempfile, types, unittest
from unittest import mock

import simplejson

import dokuwiki, mediawiki, mediawiki_namespaces, names, simplemediawiki

HERE = os.path.dirname(os.path.abspath(__file__))
# small handwritten subset of Dokuwiki's character tables (inc/Utf8/tables/)
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")


def configure_fixture_names(**settings):
    tables = os.path.join(FIXTURE_DOKUWIKI, names.TABLES_SUBDIR)
    names.configure(names.DokuwikiNames(tables, **dict(names.DEFAULT_SETTINGS, **settings)))


def make_dokuwiki_root(parent):
    root = os.path.join(parent, "dokuwiki")
    os.makedirs(os.path.join(root, "data"))
    os.makedirs(os.path.join(root, "conf"))
    shutil.copytree(os.path.join(FIXTURE_DOKUWIKI, "inc"), os.path.join(root, "inc"))
    return root


class TempDirTestCase(unittest.TestCase):
    """ Temporary directories are created inside the repository, not in the system temp dir """
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=HERE, prefix=".test-")
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()


class ExporterPagesTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = make_dokuwiki_root(self.tmp)
        self.exporter = dokuwiki.Exporter(self.root)
        # API order: newest revision first
        self.page = {
            "title": "Project/Zürich Café",
            "revisions": [
                {"timestamp": "2020-01-02T10:00:00Z", "user": "Bob", "comment": "second\tedit",
                 "size": 30, "*": "Hello '''world''' again"},
                {"timestamp": "2020-01-01T10:00:00Z", "user": "Alice", "comment": "first",
                 "size": 10, "*": "Hello"},
            ],
        }
        self.exporter.write_pages([self.page])
        self.ts1 = dokuwiki.get_timestamp(self.page["revisions"][1])
        self.ts2 = dokuwiki.get_timestamp(self.page["revisions"][0])
        self.size1 = self.page_bytes("project/zuerich_cafe", self.ts1)
        self.size2 = self.page_bytes("project/zuerich_cafe", self.ts2)

    @staticmethod
    def ts_of(page, index):
        return dokuwiki.get_timestamp(page["revisions"][index])

    def page_bytes(self, path, timestamp):
        """ Size in bytes of an attic revision, which is what the .changes size diff must be based on """
        with gzip.open(os.path.join(self.root, "data", "attic", path + ".%d.txt.gz" % timestamp), "rb") as f:
            return len(f.read())

    def test_current_page_written(self):
        path = os.path.join(self.root, "data", "pages", "project", "zuerich_cafe.txt")
        with open(path, encoding="utf-8") as f:
            self.assertIn("**world**", f.read())
        self.assertEqual(int(os.path.getmtime(path)), self.ts2)

    def test_attic_revisions_gzipped(self):
        atticdir = os.path.join(self.root, "data", "attic", "project")
        for ts, expected in ((self.ts1, "Hello"), (self.ts2, "**world**")):
            path = os.path.join(atticdir, "zuerich_cafe.%d.txt.gz" % ts)
            with gzip.open(path, "rb") as f:
                self.assertIn(expected, f.read().decode("utf-8"))
            self.assertEqual(int(os.path.getmtime(path)), ts)

    def test_changes_file(self):
        path = os.path.join(self.root, "data", "meta", "project", "zuerich_cafe.changes")
        with open(path, encoding="utf-8", newline="") as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[-1], "")
        first = lines[0].split("\t")
        second = lines[1].split("\t")
        self.assertEqual(first, [str(self.ts1), "::1", "C", "project:zuerich_cafe", "alice", "first", "", str(self.size1)])
        self.assertEqual(second[:5], [str(self.ts2), "::1", "E", "project:zuerich_cafe", "bob"])
        self.assertEqual(second[5], "second edit")
        self.assertEqual(second[7], str(self.size2 - self.size1))

    def test_size_change_counts_bytes_of_converted_content(self):
        # the MediaWiki 'size' (10 and 30) must not be used
        self.assertNotEqual((self.size1, self.size2), (10, 30))
        # 'é' is one character but two bytes in UTF-8
        page = {"title": "Accent", "revisions": [
            {"timestamp": "2020-01-02T10:00:00Z", "user": "Bob", "comment": "", "size": 1, "*": "Cafés"},
            {"timestamp": "2020-01-01T10:00:00Z", "user": "Bob", "comment": "", "size": 1, "*": "Café"},
        ]}
        self.exporter.write_pages([page])
        with open(os.path.join(self.root, "data", "meta", "accent.changes"), encoding="utf-8") as f:
            diffs = [line.rstrip("\n").split("\t")[7] for line in f]
        self.assertEqual(diffs, [str(self.page_bytes("accent", self.ts_of(page, 1))),
                                 str(self.page_bytes("accent", self.ts_of(page, 0)) - self.page_bytes("accent", self.ts_of(page, 1)))])
        # "Café" is 4 characters but 5 bytes
        self.assertEqual(self.page_bytes("accent", self.ts_of(page, 1)), 5)

    def test_aggregate_changes_sorted(self):
        path = os.path.join(self.root, "data", "meta", "_dokuwiki.changes")
        with open(path, encoding="utf-8") as f:
            timestamps = [int(line.split("\t")[0]) for line in f]
        self.assertEqual(timestamps, [self.ts1, self.ts2])


class ExporterImagesTest(TempDirTestCase):
    def test_write_images(self):
        root = make_dokuwiki_root(self.tmp)
        exporter = dokuwiki.Exporter(root)
        image = {"name": "Logo.png", "url": "http://wiki.example/images/Logo.png",
                 "timestamp": "2019-05-05T05:05:05Z"}
        fake_response = types.SimpleNamespace(content=b"\x89PNG data")
        with mock.patch.object(dokuwiki.requests, "get", return_value=fake_response) as get, \
             mock.patch("builtins.print"):
            exporter.write_images([image], "File")
        get.assert_called_once_with(image["url"], auth=None)
        with open(os.path.join(root, "data", "media", "file", "logo.png"), "rb") as f:
            self.assertEqual(f.read(), b"\x89PNG data")
        with open(os.path.join(root, "data", "media_meta", "file", "logo.png.changes"),
                  encoding="utf-8", newline="") as f:
            line = f.read()
        # one LF terminated line with all 8 fields, like Dokuwiki writes it (it only strips "\n" when parsing)
        timestamp = dokuwiki.get_timestamp(image)
        self.assertEqual(line, "\t".join([str(timestamp), "::1", "C", "file:logo.png", "", "created", "", "9"]) + "\n")
        with open(os.path.join(root, "data", "media_meta", "_media.changes"),
                  encoding="utf-8", newline="") as f:
            self.assertEqual(f.read(), line)
        attic = os.path.join(root, "data", "media_attic", "file", "logo.%d.png" % timestamp)
        with open(attic, "rb") as f:
            self.assertEqual(f.read(), b"\x89PNG data")
        self.assertEqual(int(os.path.getmtime(os.path.join(root, "data", "media", "file", "logo.png"))), timestamp)


class HiddenRevisionsTest(TempDirTestCase):
    def export(self, revisions):
        root = make_dokuwiki_root(self.tmp)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            dokuwiki.Exporter(root).write_pages([{"title": "H", "revisions": revisions}])
        return root, out.getvalue()

    def changes(self, root):
        with open(os.path.join(root, "data", "meta", "h.changes"), encoding="utf-8") as f:
            return [line.rstrip("\n").split("\t") for line in f]

    def test_hidden_text_is_skipped(self):
        # API order: newest first; the middle revision has its text hidden
        root, out = self.export([
            {"timestamp": "2020-01-03T10:00:00Z", "user": "Carol", "comment": "third", "size": 5, "*": "Three"},
            {"timestamp": "2020-01-02T10:00:00Z", "user": "Bob", "comment": "secret", "size": 3, "texthidden": ""},
            {"timestamp": "2020-01-01T10:00:00Z", "user": "Alice", "comment": "first", "size": 3, "*": "One"},
        ])
        lines = self.changes(root)
        self.assertEqual([(l[2], l[4], l[5]) for l in lines], [("C", "alice", "first"), ("E", "carol", "third")])
        self.assertIn("Skipping revision 2020-01-02T10:00:00Z", out)
        with open(os.path.join(root, "data", "pages", "h.txt"), encoding="utf-8") as f:
            self.assertIn("Three", f.read())

    def test_hidden_user_and_comment(self):
        root, _ = self.export([
            {"timestamp": "2020-01-01T10:00:00Z", "userhidden": "", "commenthidden": "", "size": 3, "*": "One"},
        ])
        self.assertEqual(self.changes(root)[0][2:6], ["C", "h", "", ""])

    def test_all_revisions_hidden(self):
        root, out = self.export([{"timestamp": "2020-01-01T10:00:00Z", "user": "A", "texthidden": ""}])
        self.assertFalse(os.path.exists(os.path.join(root, "data", "pages", "h.txt")))
        self.assertIn("all revisions are hidden", out)

    def test_identical_revisions_do_not_reset_history(self):
        # two equal revision dicts must not be treated as 'first' twice (that would truncate the .changes file)
        rev = {"timestamp": "2020-01-01T10:00:00Z", "user": "A", "comment": "same", "size": 1, "*": "Same"}
        root, _ = self.export([dict(rev), dict(rev)])
        self.assertEqual([l[2] for l in self.changes(root)], ["C", "E"])


class TemplateReplacementsTest(TempDirTestCase):
    PAGE = {"title": "T", "revisions": [
        {"timestamp": "2020-01-01T10:00:00Z", "user": "Bob", "comment": "", "size": 1, "*": "before {{Old}} after"}]}

    def export(self, **kwargs):
        root = make_dokuwiki_root(self.tmp)
        with mock.patch("builtins.print") as printed:
            exporter = dokuwiki.Exporter(root, **kwargs)
            exporter.write_pages([json.loads(json.dumps(self.PAGE))])
        with open(os.path.join(root, "data", "pages", "t.txt"), encoding="utf-8") as f:
            return f.read(), printed

    def test_without_option_no_replacement_and_no_warning(self):
        content, printed = self.export()
        self.assertNotIn("NEW", content)
        self.assertFalse(any("WARNING" in str(c) for c in printed.call_args_list))

    def test_with_file(self):
        path = os.path.join(self.tmp, "templates.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"{{Old}}": "NEW"}, f)
        content, _ = self.export(template_replacements=path)
        self.assertIn("before NEW after", content)

    def test_missing_file_is_an_error(self):
        with self.assertRaises(RuntimeError) as ctx:
            self.export(template_replacements=os.path.join(self.tmp, "missing.json"))
        self.assertIn("missing.json", str(ctx.exception))

    def warnings(self, revisions, **kwargs):
        root = make_dokuwiki_root(tempfile.mkdtemp(dir=self.tmp))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            dokuwiki.Exporter(root, **kwargs).write_pages([{"title": "T", "revisions": revisions}])
        return [line for line in out.getvalue().splitlines() if line.startswith("WARNING")]

    def test_dropped_templates_warning(self):
        # Pandoc drops templates: one warning per page with every template left after the replacements
        path = os.path.join(self.tmp, "templates.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"{{Old}}": "NEW"}, f)
        revisions = [
            {"timestamp": "2020-01-02T10:00:00Z", "user": "A", "comment": "", "size": 1, "*": "{{Old}} {{Info|x={{Flag}}}} {{PAGENAME}} {{#if:a|b}}"},
            {"timestamp": "2020-01-01T10:00:00Z", "user": "A", "comment": "", "size": 1, "*": "{{template:info}} {{Info}}"},
        ]
        warnings = self.warnings(revisions, output_format="markdown", template_replacements=path)
        self.assertEqual(warnings, ["WARNING: Page 'T' uses templates that are not in --template_replacements, the Markdown "
                                    "converter drops them (see --list_templates): Flag (1 of 2 revisions), Info (2 of 2 revisions)"])

    def test_no_warning_without_templates_or_for_dokuwiki_syntax(self):
        revisions = [{"timestamp": "2020-01-01T10:00:00Z", "user": "A", "comment": "", "size": 1, "*": "{{Info}}"}]
        self.assertEqual(self.warnings(revisions), [])
        revisions[0]["*"] = "no templates"
        self.assertEqual(self.warnings(revisions, output_format="markdown"), [])

    def test_localized_template_namespace(self):
        namespace_map = mediawiki_namespaces.NamespaceMap({10: "Vorlage"})
        revisions = [{"timestamp": "2020-01-01T10:00:00Z", "user": "A", "comment": "", "size": 1, "*": "{{Vorlage:Info}}"}]
        warnings = self.warnings(revisions, output_format="markdown", namespace_map=namespace_map)
        self.assertIn("Info (1 of 1 revisions)", warnings[0])


class LinkMappingTest(TempDirTestCase):
    def export(self, text, **kwargs):
        root = make_dokuwiki_root(self.tmp)
        page = {"title": "L", "revisions": [
            {"timestamp": "2020-01-01T10:00:00Z", "user": "Bob", "comment": "", "size": 1, "*": text}]}
        with mock.patch("builtins.print"):
            dokuwiki.Exporter(root, **kwargs).write_pages([page])
        with open(os.path.join(root, "data", "pages", "l.txt"), encoding="utf-8") as f:
            return f.read()

    def test_no_default_mappings(self):
        # the Finnish defaults of the fork must be gone
        self.assertIn("[[kuva:x.png|Kuva:x.png]]", self.export("[[Kuva:x.png]]"))

    def test_localized_file_link_becomes_image(self):
        self.assertEqual(self.export("[[Datei:x.png]]", link_mappings={"Datei": "File"}).strip(), "{{file:x.png}}")

    def test_parse_link_mappings(self):
        import yamdwe
        self.assertEqual(yamdwe.parse_link_mappings(["Datei=File", " Bild = Image "]), {"Datei": "File", "Bild": "Image"})
        self.assertEqual(yamdwe.parse_link_mappings(None), {})
        for bad in ("Datei", "=File", "Datei="):
            with self.assertRaises(RuntimeError):
                yamdwe.parse_link_mappings([bad])


class HistoryOptionsTest(TempDirTestCase):
    def page(self):
        return {"title": "Main Page", "revisions": [
            {"timestamp": "2020-01-02T10:00:00Z", "user": "Bob", "comment": "latest", "size": 1, "*": "Two"},
            {"timestamp": "2020-01-01T10:00:00Z", "user": "Alice", "comment": "first", "size": 1, "*": "One"}]}

    def changes(self, pages, **kwargs):
        root = make_dokuwiki_root(self.tmp)
        # do not mock print here: the exporter writes .changes lines with print(..., file=f)
        with contextlib.redirect_stdout(io.StringIO()):
            dokuwiki.Exporter(root, **kwargs).write_pages(pages)
        with open(os.path.join(root, "data", "meta", "main_page.changes"), encoding="utf-8") as f:
            return [line.rstrip("\n").split("\t") for line in f]

    def test_mark_last_revision(self):
        lines = self.changes([self.page()], mark_last_revision=True)
        self.assertEqual([l[5] for l in lines], ["first", "latest + move from mediawiki to dokuwiki"])

    def test_add_export_note(self):
        import yamdwe
        pages = [self.page(), {"title": "Other", "revisions": [dict(self.page()["revisions"][0])]}]
        yamdwe.add_export_note(pages, "Main Page")
        self.assertEqual(len(pages[0]["revisions"]), 3)
        self.assertEqual(len(pages[1]["revisions"]), 1)
        note = pages[0]["revisions"][0]
        self.assertEqual(note["user"], "yamdwe")
        self.assertIn("Automatically exported", note["*"])
        lines = self.changes(pages[:1])
        self.assertEqual([l[4] for l in lines], ["alice", "bob", "yamdwe"])

    def test_default_history_unchanged(self):
        import yamdwe
        args = yamdwe.arguments.parse_args(["http://wiki.example/api.php", self.tmp])
        self.assertFalse(args.add_export_note)
        self.assertFalse(args.mark_last_revision)
        lines = self.changes([self.page()])
        self.assertEqual([(l[4], l[5]) for l in lines], [("alice", "first"), ("bob", "latest")])


class NamespaceTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = make_dokuwiki_root(self.tmp)
        self.exporter = dokuwiki.Exporter(self.root, namespace="intern")

    def test_prefix(self):
        self.assertEqual(dokuwiki.make_namespace_prefix(None), "")
        self.assertEqual(dokuwiki.make_namespace_prefix(""), "")
        self.assertEqual(dokuwiki.make_namespace_prefix("intern"), "intern:")
        self.assertEqual(dokuwiki.make_namespace_prefix(" Intern/Old Wiki: "), "intern:old_wiki:")
        with self.assertRaises(RuntimeError):
            dokuwiki.make_namespace_prefix(":/")

    def test_pages_links_and_changes(self):
        page = {"title": "Projects/Foo", "revisions": [{"timestamp": "2020-01-01T10:00:00Z", "user": "A",
                "comment": "", "size": 1,
                "*": "See [[Main Page]], [[Other/Page#Some Section|other]], [[#Local]] and [[File:Logo.png]]."}]}
        with contextlib.redirect_stdout(io.StringIO()):
            self.exporter.write_pages([page])
        with open(os.path.join(self.root, "data", "pages", "intern", "projects", "foo.txt"), encoding="utf-8") as f:
            content = f.read()
        self.assertIn("[[intern:main_page|Main Page]]", content)
        self.assertIn("[[intern:other:page#Some_Section|other]]", content)
        self.assertIn("[[#Local]]", content)
        self.assertIn("{{intern:file:logo.png}}", content)
        self.assertTrue(os.path.exists(os.path.join(self.root, "data", "attic", "intern", "projects")))
        with open(os.path.join(self.root, "data", "meta", "_dokuwiki.changes"), encoding="utf-8") as f:
            self.assertEqual(f.read().split("\t")[3], "intern:projects:foo")

    def test_images(self):
        image = {"name": "Logo.png", "url": "http://wiki.example/Logo.png", "timestamp": "2019-05-05T05:05:05Z"}
        with mock.patch.object(dokuwiki.requests, "get", return_value=types.SimpleNamespace(content=b"x")), \
             contextlib.redirect_stdout(io.StringIO()):
            self.exporter.write_images([image], "File")
        self.assertTrue(os.path.exists(os.path.join(self.root, "data", "media", "intern", "file", "logo.png")))
        with open(os.path.join(self.root, "data", "media_meta", "_media.changes"), encoding="utf-8") as f:
            self.assertEqual(f.read().split("\t")[3], "intern:file:logo.png")

    def test_links_are_absolute(self):
        # DokuWiki resolves ids without ':' relative to the namespace of the current page
        import wikicontent
        out = wikicontent.convert_pagecontent("projects:foo", "[[Other Page]] [[#Local]] [[Sub/Page]]").strip()
        self.assertEqual(out, "[[:other_page|Other Page]] [[#Local]] [[sub:page|Sub/Page]]")

    def test_no_namespace_unchanged(self):
        import wikicontent
        self.assertEqual(wikicontent.convert_pagecontent("x", "[[Main Page]]").strip(), "[[:main_page|Main Page]]")


class MainPageTest(TempDirTestCase):
    @staticmethod
    def page(title, text):
        return {"title": title, "revisions": [{"timestamp": "2020-01-01T10:00:00Z", "user": "A", "comment": "", "size": 1, "*": text}]}

    def export(self, pages, main_page, conf=None, **kwargs):
        root = make_dokuwiki_root(self.tmp)
        if conf:
            with open(os.path.join(root, "conf", "local.php"), "w") as f:
                f.write("<?php\n" + conf + "\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            dokuwiki.Exporter(root, **kwargs).write_pages(pages, main_page)
        return root, out.getvalue()

    def read(self, root, *path):
        with open(os.path.join(root, "data", *path), encoding="utf-8") as f:
            return f.read()

    def test_main_page_becomes_namespace_start(self):
        pages = [self.page("Main Page", "Welcome"), self.page("Other", "Back to [[Main Page]] or [[Main Page#News|news]]")]
        root, out = self.export(pages, "Main Page", namespace="intern")
        self.assertIn("Main page 'Main Page' becomes 'intern:start'", out)
        self.assertIn("Welcome", self.read(root, "pages", "intern", "start.txt"))
        self.assertFalse(os.path.exists(os.path.join(root, "data", "pages", "intern", "main_page.txt")))
        other = self.read(root, "pages", "intern", "other.txt")
        self.assertIn("[[intern:start|Main Page]]", other)
        self.assertIn("[[intern:start#News|news]]", other)
        self.assertEqual(self.read(root, "meta", "intern", "start.changes").split("\t")[3], "intern:start")

    def test_root_namespace_and_configured_start_name(self):
        root, _ = self.export([self.page("Main Page", "Welcome")], "Main Page", conf="$conf['start'] = 'Home';")
        self.assertIn("Welcome", self.read(root, "pages", "home.txt"))

    def test_existing_start_page_is_not_overwritten(self):
        pages = [self.page("Main Page", "Welcome"), self.page("Start", "Existing start page")]
        root, out = self.export(pages, "Main Page", namespace="intern")
        self.assertIn("Not renaming the main page", out)
        self.assertIn("Welcome", self.read(root, "pages", "intern", "main_page.txt"))
        self.assertIn("Existing start page", self.read(root, "pages", "intern", "start.txt"))

    def test_without_main_page_names_are_kept(self):
        root, _ = self.export([self.page("Main Page", "Welcome")], None)
        self.assertIn("Welcome", self.read(root, "pages", "main_page.txt"))


class Pmw2dwTest(unittest.TestCase):
    def converter(self, link_mappings=None):
        import pmw2dw
        args = pmw2dw.pmw2dw_args()
        args.link_mappings = link_mappings or {}
        return pmw2dw.pmw2dw_converter(args)

    def test_tables_with_templates_are_kept(self):
        # '|}' inside a template is no table end, so the MediaWiki table is kept (only bold/italic rewritten)
        conv = self.converter()
        cases = [
            ("{|\n| a {{X|a|}}\n|}", "{|\n| a {{X|a|}}\n|}"),
            ("Text with {{X|b|}} and\n{|\n| ''cell'' '''bold'''\n|}", "Text with {{X|b|}} and\n{|\n| //cell// **bold**\n|}"),
        ]
        for text, expected in cases:
            with self.subTest(text=text), contextlib.redirect_stdout(io.StringIO()) as out:
                content = conv.pre_process(text, "t")
                self.assertEqual(conv.post_process(content), expected)
            self.assertEqual(out.getvalue(), "")

    def test_several_links_on_one_line(self):
        conv = self.converter({"Datei": "File", "Kategorie": "Category"})
        self.assertEqual(conv.replace_links("[[Datei:a.png]] and [[Datei:b.png|Picture]] [[Kategorie:X]]"),
                         "[[File:a.png]] and [[File:b.png|Picture]] [[Category:X]]")

    def test_prefix_only_at_link_start_case_insensitive(self):
        conv = self.converter({"Datei": "File", "Kategorie": "Category"})
        self.assertEqual(conv.replace_links("[[datei:a.png]] [[ Datei : b.png]] [[:Kategorie:X]] [[My Datei:c]]"),
                         "[[File:a.png]] [[ File: b.png]] [[:Category:X]] [[My Datei:c]]")

    def test_table_style_is_not_greedy(self):
        conv = self.converter()
        content = conv.separate_tables("{|\n| '''a''' and '''b''' or ''c'' and ''d''\n|}")
        self.assertEqual(conv.join_tables_back_in(content), "{|\n| **a** and **b** or //c// and //d//\n|}")


    def test_tables_not_kept(self):
        import pmw2dw
        args = pmw2dw.pmw2dw_args()
        args.keep_tables = False
        converter = pmw2dw.pmw2dw_converter(args)
        self.assertEqual(converter.separate_tables("{|\n| a\n|}"), "{|\n| a\n|}")
        self.assertEqual(converter.join_tables_back_in("x"), "x")

    def test_find_nested_blocks(self):
        import pmw2dw
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(pmw2dw.find_nested_blocks("{|", "|}", "{| a {| b |} c |} d {| e |}", "t"), [(0, 17), (20, 27)])
            self.assertEqual(pmw2dw.find_nested_blocks("{|", "|}", "no tables", "t"), [])
            self.assertEqual(pmw2dw.find_nested_blocks("x", "x", "x", "t"), [])
            self.assertEqual(pmw2dw.find_nested_blocks("{|", "|}", "{| a", "t"), [])
            self.assertEqual(pmw2dw.find_nested_blocks("{|", "|}", "|} a {|", "t"), [])
        self.assertIn("cannot be same", out.getvalue())
        self.assertIn("WARNING: MediaWiki tables of 't' are not kept: 1 times '{|' but 0 times '|}'", out.getvalue())
        self.assertIn("WARNING: MediaWiki tables of 't' are not kept: '|}' before its '{|'", out.getvalue())

    def test_find_tables_at_line_start(self):
        import pmw2dw
        text = "a {{X|a|}}\n{|\n| b {{Y|c|}}\n|-\n|\n  {|\n  | nested\n  |}\n|}\n:{| indented\n|}"
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(pmw2dw.find_nested_blocks("{|", "|}", text, "t", line_start=True),
                             [(text.index("{|"), text.index("|}\n:") + 2), (text.index(":{|") + 1, len(text))])
            # '|}' at the start of a line outside of a table still does not match
            self.assertEqual(pmw2dw.find_nested_blocks("{|", "|}", "{|\n| x\n|}\n|} text", "t", line_start=True), [])
        self.assertEqual(out.getvalue(), "WARNING: MediaWiki tables of 't' are not kept: 1 times '{|' but 2 times '|}'\n")

class InvalidateCacheTest(TempDirTestCase):
    def test_touches_local_php(self):
        root = make_dokuwiki_root(self.tmp)
        confpath = os.path.join(root, "conf", "local.php")
        with open(confpath, "w") as f:
            f.write("<?php\n")
        os.utime(confpath, (1000000000, 1000000000))
        exporter = dokuwiki.Exporter(root)
        with mock.patch("builtins.print") as printed:
            exporter.invalidate_cache()
        self.assertGreater(os.path.getmtime(confpath), 1000000000)
        printed.assert_not_called()

    def test_warns_if_local_php_missing(self):
        root = make_dokuwiki_root(self.tmp)
        exporter = dokuwiki.Exporter(root)
        with mock.patch("builtins.print") as printed:
            exporter.invalidate_cache()
        self.assertIn(os.path.join(root, "conf", "local.php"), printed.call_args[0][0])


class NamesTest(unittest.TestCase):
    def setUp(self):
        configure_fixture_names()

    def test_pagename(self):
        self.assertEqual(dokuwiki.make_dokuwiki_pagename("Main Page"), "main_page")
        self.assertEqual(dokuwiki.make_dokuwiki_pagename("Projects/Sub Page"), "projects:sub_page")
        self.assertEqual(dokuwiki.make_dokuwiki_pagename("/Leading slash"), "leading_slash")

    def test_clean_user(self):
        self.assertEqual(names.clean_user("Some User:Name"), "some_user_name")
        self.assertEqual(names.clean_user("Zoë"), "zoe")


class SimpleMediaWikiAuthTest(unittest.TestCase):
    def test_basic_auth_header(self):
        mw = simplemediawiki.MediaWiki("http://wiki.example/api.php", http_user="user", http_password="päss")
        captured = {}

        def fake_open(request):
            captured["auth"] = request.get_header("Authorization")
            response = mock.Mock()
            response.headers = {}
            response.read.return_value = b'{"ok": true}'
            response.info.return_value.get_content_charset.return_value = "utf-8"
            return response

        mw._opener = mock.Mock(open=fake_open)
        self.assertEqual(mw.call({"action": "query"}), {"ok": True})
        expected = base64.b64encode("user:päss".encode("utf-8")).decode("ascii")
        self.assertEqual(captured["auth"], "Basic " + expected)

    def test_parse_date(self):
        dt = simplemediawiki.MediaWiki.parse_date("2020-01-02T03:04:05Z")
        self.assertEqual((dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second), (2020, 1, 2, 3, 4, 5))


class ImporterJsonErrorTest(unittest.TestCase):
    def make_importer(self, error, verbose):
        importer = mediawiki.Importer.__new__(mediawiki.Importer)  # skip the network calls in __init__
        importer.verbose = verbose
        importer.delay = 0
        importer.need_rawcontinue = False
        importer.mw = mock.Mock(call=mock.Mock(side_effect=error))
        return importer

    def check(self, error_class):
        for verbose in (False, True):
            importer = self.make_importer(error_class("Expecting value", "<html>not json</html>", 0), verbose)
            with self.assertRaises(RuntimeError) as ctx:
                importer._query({"list": "allpages"}, ["allpages"])
            self.assertIn("non-JSON response", str(ctx.exception))
            if verbose:
                self.assertIn("<html>not json</html>", str(ctx.exception))

    def test_json_decode_error(self):
        self.check(json.JSONDecodeError)

    def test_simplejson_decode_error(self):
        self.check(simplejson.JSONDecodeError)

    def test_query_continue(self):
        importer = self.make_importer(None, False)
        importer.mw.call.side_effect = [
            {"query": {"allpages": [{"title": "A"}]}, "query-continue": {"allpages": {"apcontinue": "B"}}},
            {"query": {"allpages": [{"title": "B"}]}},
        ]
        self.assertEqual(importer._query({"list": "allpages"}, ["allpages"]), [{"title": "A"}, {"title": "B"}])


class UsersExportTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        # yamdwe_users needs MySQLdb (mysqlclient) only for get_mediawiki_users; stub it if missing
        if "MySQLdb" not in sys.modules:
            try:
                import MySQLdb  # noqa: F401
            except ImportError:
                sys.modules["MySQLdb"] = types.ModuleType("MySQLdb")
        import yamdwe_users
        self.users = yamdwe_users
        configure_fixture_names()

    def test_get_mediawiki_users_decodes_bytes(self):
        cursor = mock.Mock()
        cursor.fetchall.return_value = [(b"Zo\xc3\xab", b"Zo\xc3\xab K", "j@example.org", b":pbkdf2:hash")]
        db = mock.Mock(cursor=mock.Mock(return_value=cursor))
        with mock.patch.object(self.users.MySQLdb, "connect", create=True, return_value=db):
            users = self.users.get_mediawiki_users("localhost", "root", "secret", "wiki", "")
        self.assertEqual(users["zoe"]["name"], "Zoë K")
        self.assertEqual(users["zoe"]["pwhash"], r"\:pbkdf2\:hash")

    def test_users_file_roundtrip(self):
        path = os.path.join(self.tmp, "users.auth.php")
        with open(path, "w", encoding="utf-8") as f:
            f.write("# comment\n\nadmin:hash:Admin É:admin@example.org:admin,user\n")
        comments, users = self.users.get_dokuwiki_users(path)
        self.users.write_dokuwiki_users(path, comments, users)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "# comment\n\nadmin:hash:Admin É:admin@example.org:admin,user\n")


if __name__ == "__main__":
    unittest.main()

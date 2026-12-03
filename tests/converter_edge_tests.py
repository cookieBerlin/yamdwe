#!/usr/bin/env python3
"""
Edge cases of the converters: mdcontent.py (Pandoc errors, rare document nodes, text formats in
DokuWiki table cells), wikicontent.py (rare MediaWiki constructs in the DokuWiki syntax output)
and visitor.py (the dynamic dispatch used by wikicontent).

Where Pandoc produces a node from MediaWiki text, the tests use MediaWiki text; nodes Pandoc does
not produce from MediaWiki text (e.g. raw <sub>, Quoted, Div) are built by hand.

Run with:  .venv/bin/python -m unittest tests.converter_edge_tests
"""
import contextlib, io, os, subprocess, sys, unittest
from unittest import mock

from pandocfilters import Str, Space, Para, Plain, RawInline, RawBlock, Emph, Strong

import dokuwiki, mdcontent, mediawiki_namespaces, names, visitor, wikicontent

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")


def setUpModule():
    names.configure_from_dokuwiki(FIXTURE_DOKUWIKI)
    wikicontent.set_file_namespaces("File", ["File", "Image", "Media"])


def markdown(text, flavor="core"):
    return mdcontent.convert_pagecontent("test", text, "", {}, flavor=flavor).strip()


class PandocTest(unittest.TestCase):
    def setUp(self):
        self._saved = mdcontent._pandoc_path
        mdcontent._pandoc_path = None

    def tearDown(self):
        mdcontent._pandoc_path = self._saved

    def test_without_pypandoc(self):
        with mock.patch.dict(sys.modules, {"pypandoc": None}):
            with self.assertRaisesRegex(RuntimeError, "needs the pypandoc_binary package"):
                mdcontent.pandoc_path()

    def test_pypandoc_without_binary(self):
        with mock.patch("os.path.isfile", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "install pypandoc_binary, not pypandoc"):
                mdcontent.pandoc_path()

    def test_unreadable_version(self):
        result = subprocess.CompletedProcess([], 0, stdout="something else 1.0\n")
        with mock.patch("subprocess.run", return_value=result):
            with self.assertRaisesRegex(RuntimeError, "Cannot read the Pandoc version from 'something else 1.0'"):
                mdcontent.pandoc_version()

    def test_pandoc_failure(self):
        with self.assertRaisesRegex(RuntimeError, r"Pandoc failed \(-f no-such-format"):
            mdcontent._pandoc(["-f", "no-such-format", "-t", "gfm"], "text")


class ProtectionTest(unittest.TestCase):
    """ Nodes that Pandoc does not produce from MediaWiki text, but that the protection handles """

    def test_raw_html_inlines(self):
        out = mdcontent._protect_inlines([RawInline("html", "<sub>"), Str("x"), RawInline("html", "</sub>"),
                                          RawInline("html", "<br />"), RawInline("html", "<font>")])
        self.assertEqual(out, [RawInline("html", "<sub>"), Str("x"), RawInline("html", "</sub>"), {"t": "LineBreak"}])

    def test_quoted_and_span(self):
        quoted = {"t": "Quoted", "c": [{"t": "DoubleQuote"}, [Str("a__b")]]}
        span = {"t": "Span", "c": [["", [], []], [Str("c|d")]]}
        out = mdcontent._protect_inlines([quoted, span])
        self.assertEqual(out[0]["c"][1][0], RawInline("markdown", r"%%a\_\_b%%"))
        self.assertEqual(out[1]["c"][1][0], RawInline("markdown", r"%%c\|d%%"))

    def test_div_content_is_kept(self):
        div = {"t": "Div", "c": [["", ["box"], []], [Para([Str("x__y")])]]}
        self.assertEqual(mdcontent._protect_blocks([div]), [Para([RawInline("markdown", r"%%x\_\_y%%")])])

    def test_blockquote_and_footnote_content_is_protected(self):
        self.assertEqual(markdown("<blockquote>a__b</blockquote>", "commonmark"), r"> %%a\_\_b%%")
        self.assertIn(r"[^1]: %%c\|d%%", markdown("x<ref>c|d</ref>", "commonmark"))
        self.assertEqual(markdown("<blockquote>a__b</blockquote>"), r"> a\_\_b")

    def test_other_blocks_pass_unchanged(self):
        self.assertEqual(markdown("a\n----\nb"), "a\n\n------------------------------------------------------------------------\n\nb")

    def test_media_link_with_formatted_label(self):
        # DokuWiki does not parse markup in media titles: plain text
        self.assertEqual(markdown("[[Media:A.pdf|''the'' file]]"), "![the file](file:a.pdf?linkonly)")
        self.assertEqual(markdown("[[File:A.png|100px|a ''b'' | c]]"), "![a b / c](file:a.png?100)")


class SpecialPageLinkTest(unittest.TestCase):
    """ Special pages do not exist in DokuWiki: links to them keep only their text, like in wikicontent """

    def tearDown(self):
        dokuwiki.set_namespaces(None)

    def test_markdown(self):
        dokuwiki.set_namespaces(mediawiki_namespaces.NamespaceMap({-1: "Spezial"}))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(markdown("[[Special:RecentChanges]] and [[:Spezial:Letzte_Änderungen|changes]]"),
                             "Special:RecentChanges and changes")
        self.assertEqual(out.getvalue(), "WARNING: Ignoring link to special page Special:RecentChanges\n"
                                         "WARNING: Ignoring link to special page Spezial:Letzte Änderungen\n")


class GalleryTest(unittest.TestCase):
    """ <gallery> in the Markdown output: rewritten to image links before Pandoc, which does not know it """

    def tearDown(self):
        dokuwiki.set_namespaces(None)
        names.configure_from_dokuwiki(FIXTURE_DOKUWIKI)

    def test_gallery(self):
        cases = [
            ("<gallery>\nFile:A.png|cap ''x''\nImage:B.png\n\n</gallery>", "![cap x](file:a.png?120) ![B.png](file:b.png?120)"),
            ('<GALLERY mode="packed" widths=200px heights="150px">\nA.png|alt=Alt|link=Main Page|[[Main Page|home]] page\n</gallery>',
             "![home page](file:a.png?200)"),
            ("Before\n<gallery>\nC.png\n</gallery>\nafter", "Before\n\n![C.png](file:c.png?120)\n\nafter"),
            ("<gallery>\n</gallery>", ""),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(markdown(text), expected)

    def test_localized_prefix_and_umlauts(self):
        dokuwiki.set_namespaces(mediawiki_namespaces.NamespaceMap({6: "Datei"}))
        names.configure_from_dokuwiki(FIXTURE_DOKUWIKI, deaccent=0)
        source = "<gallery>\nDatei:Bär.png|Unser Bär\nKatze:Mia.png\n</gallery>"
        self.assertEqual(markdown(source), "![Unser Bär](file:bär.png?120) ![Katze:Mia.png](file:katze:mia.png?120)")
        self.assertEqual(markdown(source, "commonmark"), "{{file:bär.png?120|Unser Bär}} ![Katze:Mia.png](file:katze:mia.png?120)")

    def test_split_outside_links(self):
        self.assertEqual(mdcontent._split_outside_links("A.png|[[B|c]] {{T|x}}|d]]e"), ["A.png", "[[B|c]] {{T|x}}", "d]]e"])


class DokuwikiTableCellTest(unittest.TestCase):
    """ Text formats in cells of tables that are written in DokuWiki syntax """

    def cell(self, text, flavor="core"):
        # a table without header row is written in DokuWiki syntax (commonmark: in a ```dokuwiki block)
        out = markdown("{|\n| %s\n|}" % text, flavor)
        start, end = ("| ", " |") if flavor == "core" else ("```dokuwiki\n| ", " |\n```")
        self.assertTrue(out.startswith(start) and out.endswith(end), out)
        return out[len(start):-len(end)]

    def test_formats_from_mediawiki(self):
        for flavor in ("core", "commonmark"):
            with self.subTest(flavor=flavor):
                self.assertEqual(self.cell("a<br>b", flavor), r"a\\ b")
                self.assertEqual(self.cell("<u>u</u> <s>s</s> <sup>p</sup> <sub>b</sub>", flavor), "u <del>s</del> <sup>p</sup> <sub>b</sub>")  # <u> is dropped
                self.assertEqual(self.cell("<code>c</code> <code>50%%</code>", flavor), "''%%c%%'' ''<nowiki>50%%</nowiki>''")
                self.assertEqual(self.cell("<math>x^2</math>", flavor), "$x^2$")  # for the MathJax plugin
                self.assertEqual(self.cell("<span>s</span>", flavor), "s")

    def test_short_row_gets_empty_cells(self):
        self.assertEqual(markdown("{|\n| a || b\n|-\n| c\n|}"), "| a | b |\n| c | |")
        self.assertEqual(markdown("{|\n| a || b\n|-\n| c\n|}", "commonmark"), "```dokuwiki\n| a | b |\n| c | |\n```")

    def test_row_with_missing_cells(self):
        # Pandoc fills short rows with empty cells; a row that still has fewer cells gets empty ones
        import json
        ast = json.loads(mdcontent._pandoc(["-f", "mediawiki", "-t", "json"], "{|\n| a || b\n|-\n| c || d\n|}"))
        table = ast["blocks"][0]
        table["c"][4][0][3][1][1].pop()  # remove cell 'd'
        self.assertEqual(mdcontent._dokuwiki_table(table)[-1], RawBlock("markdown", "```dokuwiki\n| a | b |\n| c | |\n```"))

    def test_inlines_built_by_hand(self):
        quoted = {"t": "Quoted", "c": [{"t": "SingleQuote"}, [Str("q")]]}
        cite = {"t": "Cite", "c": [[], [Str("cite")]]}
        smallcaps = {"t": "SmallCaps", "c": [Str("SC")]}  # Pandoc's MediaWiki reader does not produce it (2026-11-30)
        underline = {"t": "Underline", "c": [Str("u")]}
        strikeout = {"t": "Strikeout", "c": [Str("s")]}
        latex = RawInline("latex", "\\LaTeX")  # raw formats other than HTML are dropped
        raw = [RawInline("html", "<sup>"), RawInline("html", "<s>"), RawInline("html", "<br/>"), RawInline("html", "<font>")]
        self.assertEqual(mdcontent._dw_inlines([quoted, Space(), cite, underline, strikeout, latex] + raw), "'q' cite__u__<del>s</del><sup><del>\\\\ ")
        self.assertEqual(mdcontent._dw_inlines([Str("a"), Space(), smallcaps]), "a SC")
        # core ('md+dw'): '__' is bold, so underlined text keeps only its text
        self.assertEqual(mdcontent._dw_inlines([underline, strikeout, Space(), smallcaps], core=True), "u<del>s</del> SC")
        quote_blocks = [{"t": "BlockQuote", "c": [Para([underline])]}, {"t": "Header", "c": [2, ["", [], []], [underline]]}]
        self.assertEqual(mdcontent._dw_blocks(quote_blocks, core=True), r"u \\ **u**")

    def test_blocks_built_by_hand(self):
        blocks = [
            {"t": "CodeBlock", "c": [["", [], []], "a\nb"]},
            {"t": "BlockQuote", "c": [Para([Str("quote")])]},
            {"t": "Div", "c": [["", [], []], [Plain([Emph([Str("div")])])]]},
            {"t": "Header", "c": [2, ["", [], []], [Str("head")]]},
            {"t": "Table", "c": []},
            {"t": "HorizontalRule"},
        ]
        self.assertEqual(mdcontent._dw_blocks(blocks), r"''%%a b%%'' \\ quote \\ //div// \\ **head** \\ (nested table)")


class WikicontentEdgeTest(unittest.TestCase):
    """ Rare MediaWiki constructs in the DokuWiki syntax output """

    def convert(self, text):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = wikicontent.convert_pagecontent("test", text)
        return result, out.getvalue()

    def test_math(self):
        # for the MathJax plugin: $tex$ inline, $$tex$$ for ':<math>', display="block" and formulas over several lines
        cases = [
            ("a <math>x_1 \\\\ y</math> b", "a $x_1 \\\\ y$ b"),
            (":<math>E = mc^2</math>", "$$E = mc^2$$"),
            (":<math>x</math> and text", "$$x$$ and text"),
            (": text <math>z</math>", " text $z$"),
            ('<math display="block">x^2</math>', "$$x^2$$"),
            ("<math>a\n\nb</math>", "$$a\nb$$"),
            ("{|\n| <math>a|b</math> || x\n|}", "| $a|b$| x |\n"),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(self.convert(text)[0], expected)

    def test_constructs(self):
        cases = [
            ("<p>para one</p>", "para one\n"),
            ("a <big>big</big> b", "a **big** b"),
            ("[[File:A.png|50x20px]]", "{{file:a.png?50x20}}"),
            ("<gallery>\nFile:A.png\nFile:B.png|cap\n</gallery>", "{{file:a.png?160}}{{file:b.png?160|cap}}"),
            ("[[User:Alice]]", "[[user:alice|User:Alice]]"),
            ("text <pre>code</pre> more", "text <code>code</code> more"),
            ("a<br/>b", "a\nb"),
            ("a <hr/> b", "a <hr/> b"),
            ("[[:File:A.png]]", "{{file:a.png?linkonly}}"),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(self.convert(text)[0], expected)

    def test_image_captions(self):
        # Dokuwiki does not parse markup in media titles: the caption is plain text, '|' and '}}' would end it
        cases = [
            ("[[File:A.png]]", "{{file:a.png}}"),
            ("[[File:A.png|100px|picture]]", "{{file:a.png?100|picture}}"),
            ("[[File:A.png|thumb|right|A ''nice''   caption]]", "{{ file:a.png|A nice caption}}"),
            ("[[File:A.png|center|see [[Main Page]] and [[B|the b page]]]]", "{{ file:a.png |see Main Page and the b page}}"),
            ("[[File:A.png|a}}b]]", "{{file:a.png|a} }b}}"),
            ("<gallery>\nFile:A.png|cap ''x''\n</gallery>", "{{file:a.png?160|cap x}}"),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(self.convert(text)[0], expected)

    def test_file_links(self):
        # links to files are links (?linkonly), not embedded images, like in MediaWiki and the Markdown output
        cases = [
            ("[[:File:A.png|the ''file'']]", "{{file:a.png?linkonly|the file}}"),
            ("[[Media:Plan.pdf]]", "{{file:plan.pdf?linkonly}}"),
            ("[[Media:Plan.pdf|Plan]]", "{{file:plan.pdf?linkonly|Plan}}"),
            ("[[File:A.png]]", "{{file:a.png}}"),  # embedded
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(self.convert(text)[0], expected)

    def test_image_flagged_outside_gallery(self):
        from mwlib.parser import nodes
        from mwlib.parser.refine import uparser
        root = uparser.parse_string("test", "[[File:A.png]]")
        image = next(node for node in root.allchildren() if isinstance(node, nodes.ImageLink))
        image.in_gallery = False
        context = {"list_stack": [], "namespace_prefix": "", "page_ids": {}}
        self.assertEqual(wikicontent.convert(image, context, False), "{{file:a.png}}")

    def test_pre_in_own_paragraph_is_indented(self):
        self.assertEqual(self.convert("a\n<pre>x\ny</pre>")[0], "a\n  x\n  y")

    def test_warnings(self):
        self.assertEqual(self.convert("a <small>s</small>"), ("a s", "WARNING: Ignoring unknown formatter small\n"))
        self.assertEqual(self.convert("[[Special:RecentChanges|changes]]"), ("changes", "WARNING: Ignoring link to special page Special:RecentChanges\n"))

    def test_unknown_nodes(self):
        from mwlib.parser import nodes

        def text(value):
            node = nodes.Text(value)
            node._text = value  # set by the parser
            return node
        section = nodes.Section()
        section.tagname = "aside"
        section.children = [text("x")]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(wikicontent.convert(section, {}, False), "x")

            class Unknown(nodes.Node):
                pass
            unknown = Unknown()
            unknown.children = [text("y")]
            self.assertEqual(wikicontent.convert(unknown, {}, False), "y")
            references = nodes.TagNode()
            references.tagname, references._text = "references", None
            references.children = []
            self.assertEqual(wikicontent.convert(references, {}, False), "")
            paragraph = nodes.Section()
            paragraph.tagname, paragraph.children = "p", [text("z")]
            self.assertEqual(wikicontent.convert(paragraph, {}, False), "z")
            custom = nodes.TagNode()
            custom.tagname, custom._text, custom.children = "custom", None, [text("c")]
            self.assertEqual(wikicontent.convert(custom, {}, False), "c")
        self.assertIn("Unknown tagname aside", out.getvalue())
        self.assertIn("Unsupported node type", out.getvalue())
        self.assertIn("<references> tag has no equivalent in Dokuwiki", out.getvalue())

    def test_child_converted_to_non_text(self):
        from mwlib.parser import nodes
        article = nodes.Article()
        article.children = [nodes.Text("x")]
        with mock.patch("wikicontent.convert", side_effect=[None]):
            with self.assertRaisesRegex(RuntimeError, "returned None instead of text"):
                wikicontent.convert_children(article, {})


class VisitorTest(unittest.TestCase):
    """ visitor.py: dynamic dispatch on the type of the first argument """

    def test_functions_methods_and_cascade(self):
        class Base(object):
            pass

        class Child(Base):
            pass

        @visitor.is_visitor
        class Shapes(object):
            def __init__(self):
                self.calls = []

            @visitor.when(Base, allow_cascaded_calls=True)
            def _visit_test(self, node):
                self.calls.append("base")
                return "base"

            @visitor.when(Child)
            def _visit_test(self, node):
                self.calls.append("child")
                return "child"

        shapes = Shapes()
        self.assertEqual(shapes._visit_test(Child()), "child")
        self.assertEqual(shapes.calls, ["base", "child"])  # the superclass overload cascades
        self.assertEqual(shapes._visit_test(Base()), "base")
        with self.assertRaisesRegex(TypeError, "no compatible overloads registered for argument type <class 'int'>"):
            shapes._visit_test(1)

        @visitor.when(int)
        def _visit_function_test(value):
            return value + 1
        self.assertEqual(_visit_function_test(1), 2)
        visitor.is_visitor(object)  # forget this function's overloads


if __name__ == "__main__":
    unittest.main()

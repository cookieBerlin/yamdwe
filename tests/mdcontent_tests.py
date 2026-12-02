#!/usr/bin/env python3
"""
Tests for the Markdown output (mdcontent.py, --format markdown): DokuWiki's own Markdown (flavor
"core", the default) and the DokuWiki commonmark plugin (flavor "commonmark").

The reference cases are in tests/markdown_cases/<case>/ (mediawiki.txt -> markdown.txt for core,
commonmark.txt for commonmark).

Run with:  .venv/bin/python -m unittest tests.mdcontent_tests
"""
import contextlib, io, os, shutil, sys, tempfile, unittest
from unittest import mock

import dokuwiki, mathjax, mdcontent, names
from pandocfilters import RawInline, Str

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")
CASES = os.path.join(HERE, "markdown_cases")
DUMP = os.path.join(HERE, "fixtures", "mediawiki_dump.xml")


def setUpModule():
    names.configure_from_dokuwiki(FIXTURE_DOKUWIKI)


def convert(text, prefix="", page_ids=None):
    """ Markdown for DokuWiki's own Markdown (flavor core) """
    return mdcontent.convert_pagecontent("test", text, prefix, page_ids or {})


def convert_cm(text, prefix="", page_ids=None):
    """ Markdown for the commonmark plugin """
    return mdcontent.convert_pagecontent("test", text, prefix, page_ids or {}, flavor="commonmark")


class ReferenceCasesTest(unittest.TestCase):
    def test_cases(self):
        cases = sorted(c for c in os.listdir(CASES) if os.path.isdir(os.path.join(CASES, c)))
        self.assertTrue(cases)
        for case in cases:
            with self.subTest(case=case):
                with open(os.path.join(CASES, case, "mediawiki.txt"), encoding="utf-8") as f:
                    source = f.read()
                for name, function in (("markdown.txt", convert), ("commonmark.txt", convert_cm)):
                    with open(os.path.join(CASES, case, name), encoding="utf-8") as f:
                        expected = f.read()
                    self.assertEqual(function(source, "", {"main_page": "start"}), expected, name)


class LinkTest(unittest.TestCase):
    def test_page_links_are_absolute(self):
        # ids without ':' would be resolved relative to the current namespace by DokuWiki
        self.assertEqual(convert("[[Zürich Café]]").strip(), "[Zürich Café](:zuerich_cafe)")
        self.assertEqual(convert("[[A/B]]").strip(), "[A/B](a:b)")

    def test_namespace_prefix_and_main_page(self):
        out = convert("[[Main Page]] [[Zürich Café#Contact|K]] [[File:Logo.png]]", "intern:", {"main_page": "start"})
        self.assertIn("[Main Page](intern:start)", out)
        self.assertIn("[K](intern:zuerich_cafe#Contact)", out)
        self.assertIn("(intern:file:logo.png)", out)

    def test_local_anchor(self):
        self.assertEqual(convert("[[#Sec tion|here]]", "intern:").strip(), "[here](#Sec_tion)")

    def test_external_links_unchanged(self):
        self.assertEqual(convert("[https://example.org/a//b Beispiel]").strip(), "[Beispiel](https://example.org/a//b)")

    def test_media_links(self):
        self.assertEqual(convert("[[Media:Plan.pdf]]", "intern:").strip(), "![Plan.pdf](intern:file:plan.pdf?linkonly)")
        self.assertEqual(convert("[[:File:Logo.png|das Logo]]").strip(), "![das Logo](file:logo.png?linkonly)")
        # without a label the file name is shown, also when it contains spaces
        self.assertEqual(convert("[[Media:Plan A.pdf]]").strip(), "![Plan A.pdf](file:plan_a.pdf?linkonly)")

    def test_categories_are_dropped(self):
        self.assertEqual(convert("Text [[Category:Test]]").strip(), "Text")
        self.assertIn("(category:test)", convert("[[:Category:Test|Page]]"))


class NonAsciiIdTest(unittest.TestCase):
    """
    The commonmark plugin URL-encodes Markdown link targets and DokuWiki turns the '%' into '_', so
    links and images to ids with non-ASCII characters (deaccent = 0) are written in DokuWiki syntax
    """

    def setUp(self):
        names.configure_from_dokuwiki(FIXTURE_DOKUWIKI, deaccent=0)

    def tearDown(self):
        names.configure_from_dokuwiki(FIXTURE_DOKUWIKI)

    def test_page_links(self):
        self.assertEqual(convert_cm("[[Über uns]]", "intern:").strip(), "[[intern:über_uns|Über uns]]")
        self.assertEqual(convert_cm("[[Zürich]]").strip(), "[[:zürich|Zürich]]")
        self.assertEqual(convert_cm("[[Über uns#Geschichte|'''Wir''' a|b]]", "intern:").strip(), "[[intern:über_uns#Geschichte|Wir a/b]]")

    def test_anchors(self):
        self.assertEqual(convert_cm("[[#Über|oben]]").strip(), "[[#Über|oben]]")

    def test_images_and_media_links(self):
        self.assertEqual(convert_cm("[[File:Bär.png|100px|Ein Bär]]", "intern:").strip(), "{{intern:file:bär.png?100|Ein Bär}}")
        self.assertEqual(convert_cm("[[Media:Plan Ä.pdf]]", "intern:").strip(), "{{intern:file:plan_ä.pdf?linkonly|Plan Ä.pdf}}")

    def test_ascii_ids_stay_markdown(self):
        self.assertEqual(convert_cm("[[Plain]] [[File:Logo.png|20px]] [https://example.org/ü extern]").strip(),
                         "[Plain](:plain) ![Logo.png](file:logo.png?20) [extern](https://example.org/ü)")

    def test_deaccent_1_stays_markdown(self):
        names.configure_from_dokuwiki(FIXTURE_DOKUWIKI, deaccent=1)
        self.assertEqual(convert_cm("[[Über uns]] [[File:Bär.png]]").strip(), "[Über uns](:ueber_uns) ![Bär.png](file:baer.png)")

    def test_label_markup_is_not_protected(self):
        # DokuWiki does not parse markup in link titles; the text next to the link is still protected
        self.assertEqual(convert_cm("__x__ [[Über uns|a__b]]").strip(), r"%%\_\_x\_\_%% [[:über_uns|a__b]]")

    def test_tables(self):
        # a GFM table cell would end at the '|' of [[id|label]], so the table is written in DokuWiki syntax
        out = convert_cm("{|\n! A !! B\n|-\n| [[Über uns]] || x\n|}")
        self.assertEqual(out.strip(), "```dokuwiki\n^ A ^ B ^\n| [[:über_uns|Über uns]] | x |\n```")
        out = convert_cm("{|\n| colspan=2 | [[Datei:Bär.png|10px]] [[Über uns|ü]]\n|}".replace("Datei", "File"))
        self.assertEqual(out.strip(), "```dokuwiki\n| {{file:bär.png?10|Bär.png}} [[:über_uns|ü]] ||\n```")


class CoreLinkTest(unittest.TestCase):
    """ core: DokuWiki's own Markdown reads link and image targets as they are, labels and alt texts as plain text """

    def setUp(self):
        names.configure_from_dokuwiki(FIXTURE_DOKUWIKI, deaccent=0)

    def tearDown(self):
        names.configure_from_dokuwiki(FIXTURE_DOKUWIKI)

    def test_non_ascii_ids_stay_markdown(self):
        self.assertEqual(convert("[[Über uns#Geschichte|Wir]] [[#Über|oben]]", "intern:").strip(),
                         "[Wir](intern:über_uns#Geschichte) [oben](#Über)")
        self.assertEqual(convert("[[File:Bär.png|100px|Ein Bär]] [[Media:Plan Ä.pdf]]", "intern:").strip(),
                         "![Ein Bär](intern:file:bär.png?100) ![Plan Ä.pdf](intern:file:plan_ä.pdf?linkonly)")

    def test_labels_are_plain_text(self):
        # markup in a label would be shown literally; Pandoc's escapes are removed by DokuWiki
        self.assertEqual(convert("[[Page|'''Wir''' a__b <code>c</code> *x*]]").strip(), r"[Wir a\_\_b c \*x\*](:page)")
        self.assertEqual(convert("[https://example.org ''ext'' *x*]").strip(), r"[ext \*x\*](https://example.org)")

    def test_alt_text_is_raw(self):
        # DokuWiki's own Markdown takes the alt text literally: no escapes, no brackets, no '|' (GFM table cells)
        self.assertEqual(convert("[[File:A.png|20px|a_b *c* [d] e|f]]").strip(), "![a_b *c* (d) e/f](file:a.png?20)")
        self.assertEqual(convert("{|\n! A\n|-\n| [[File:A.png|20px|x|y]]\n|}").splitlines()[2], "| ![x/y](file:a.png?20) |")

    def test_image_as_link_label(self):
        link = {"t": "Link", "c": [["", [], []], [{"t": "Image", "c": [["", [], []], [Str("a")], ["file:a.png", ""]]}], [":page", ""]]}
        self.assertEqual(mdcontent._protect_inlines([link], core=True)[0]["c"][1], [RawInline("markdown", "![a](file:a.png)")])
        empty = {"t": "Link", "c": [["", [], []], [], [":page", ""]]}
        self.assertEqual(mdcontent._protect_inlines([empty], core=True)[0], empty)

    def test_parentheses_in_external_urls(self):
        # DokuWiki's own Markdown ends the target at the first ')'; an autolink <url> works
        self.assertEqual(convert("[https://en.wikipedia.org/wiki/Foo_(bar) Foo]").strip(), "[Foo](https://en.wikipedia.org/wiki/Foo_%28bar%29)")
        self.assertEqual(convert("https://en.wikipedia.org/wiki/Foo_(bar) x").strip(), "<https://en.wikipedia.org/wiki/Foo_(bar)> x")
        self.assertEqual(convert_cm("[https://en.wikipedia.org/wiki/Foo_(bar) Foo]").strip(), "[Foo](https://en.wikipedia.org/wiki/Foo_(bar))")


class ImageTest(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual(convert("[[File:A.png|100px|Alt]]").strip(), "![Alt](file:a.png?100)")
        self.assertEqual(convert("[[File:A.png|50x20px]]").strip(), "![A.png](file:a.png?50x20)")
        self.assertEqual(convert("[[Image:Über.jpg]]", "intern:").strip(), "![Über.jpg](intern:file:ueber.jpg)")


class ConversionTest(unittest.TestCase):
    def test_empty_content(self):
        self.assertEqual(convert(""), "")
        self.assertEqual(convert("  \n"), "")

    def test_no_line_wrapping(self):
        line = "wort " * 40
        self.assertEqual(convert(line).strip(), line.strip())

    def test_references_tag_removed(self):
        out = convert_cm("A.<ref>Source</ref>\n\n<references />")
        self.assertNotIn("references", out)
        self.assertIn("[^1]: Source", out)
        self.assertEqual(convert("A.<ref>Source</ref>\n\n<references />").strip(), "A.((Source))")

    def test_footnotes_core(self):
        # DokuWiki's own Markdown has no [^1] footnotes: DokuWiki ((...)) with DokuWiki syntax inside
        self.assertEqual(convert("A.<ref>See [[Zürich Café|here]], ''x'' a|b.</ref>").strip(),
                         "A.((See [[:zuerich_cafe|here]], //x// %%a|b.%%))")
        self.assertEqual(convert("A.<ref>One\n\nTwo</ref>").strip(), r"A.((One \\ Two))")
        # in a table the footnote's [[id|label]] would end a GFM cell: DokuWiki table syntax
        self.assertEqual(convert("{|\n! A\n|-\n| x<ref>[[Page|p]]</ref>\n|}").strip(), "^ A ^\n| x(([[:page|p]])) |")
        self.assertTrue(convert_cm("{|\n! A\n|-\n| x<ref>[[Page|p]]</ref>\n|}").startswith("| A"))

    def test_pandoc(self):
        self.assertTrue(os.path.isfile(mdcontent.pandoc_path()))
        self.assertGreaterEqual(mdcontent.check_pandoc(), mdcontent.MIN_PANDOC_VERSION)
        with mock.patch.object(mdcontent, "pandoc_version", return_value=(2, 19)):
            with self.assertRaises(RuntimeError):
                mdcontent.check_pandoc()


class DokuwikiSyntaxProtectionTest(unittest.TestCase):
    """ commonmark: the plugin lets DokuWiki parse the converted text, so DokuWiki markup must stay literal """

    def test_protect_text(self):
        self.assertEqual(mdcontent.protect_text("__so__"), r"%%\_\_so\_\_%%")
        self.assertEqual(mdcontent.protect_text("a%%b"), r"<nowiki>a\%\%b</nowiki>")

    def test_markup_in_text_is_wrapped(self):
        for text in ("__x__", "a//b", "[[x", "x]]", "{{x", "((x", "~~x", "x\\\\", "a|b", "<nowiki>''x''</nowiki>", "a==b"):
            with self.subTest(text=text):
                self.assertIn("%%", convert_cm("word " + text + " word"))

    def test_harmless_text_is_not_wrapped(self):
        self.assertEqual(convert_cm("Plain text, C:\\Data, 100% done.").strip(), "Plain text, C:\\Data, 100% done.")

    def test_paragraph_start(self):
        self.assertEqual(convert_cm("^ caret").strip(), r"%%\^%% caret")
        self.assertEqual(convert_cm("x ^ caret").strip(), r"x %%\^%% caret")  # '^' in text is wrapped anyway
        self.assertEqual(convert_cm("---- line").strip(), r"%%\-\-\-\-%% line")

    def test_headings_and_link_labels_are_not_wrapped(self):
        self.assertEqual(convert_cm("== A __b__ ==").strip(), r"## A \_\_b\_\_")
        self.assertEqual(convert_cm("[[Page|a__b <code>c</code>]]").strip(), r"[a\_\_b c](:page)")

    def test_code_blocks_are_fenced(self):
        self.assertEqual(convert_cm("<pre>\n[[x]]\n</pre>").strip(), "```\n[[x]]\n```")
        self.assertEqual(convert_cm('<syntaxhighlight lang="html"><b>x</b></syntaxhighlight>').strip(), "```html5\n<b>x</b>\n```")
        self.assertEqual(convert_cm("<pre>a ``` b</pre>").strip(), "````\na ``` b\n````")

    def test_raw_html(self):
        self.assertEqual(convert_cm("<s>a</s> <u>b</u> <span>c</span> <sup>d</sup> e<br>f").strip(), "<del>a</del> b c <sup>d</sup> e\\\nf")
        self.assertEqual(convert_cm('<div class="x">\ntext\n</div>').strip(), "text")

    def test_definition_list(self):
        self.assertEqual(convert_cm(";Term\n:Text").strip(), "**Term**\n\nText")

    def test_table_cells(self):
        out = convert_cm("{|\n! A !! B\n|-\n| x|y || __z__\n|}")
        self.assertIn(r"%%x\|y%%", out)
        self.assertIn(r"%%\_\_z\_\_%%", out)


class CoreProtectionTest(unittest.TestCase):
    """ core: DokuWiki parses Markdown and DokuWiki syntax (md+dw); backslash escapes keep DokuWiki markup literal """

    def test_protect_text(self):
        self.assertEqual(mdcontent.protect_text("__so__", core=True), r"\_\_so\_\_")
        self.assertEqual(mdcontent.protect_text("a%%b", core=True), r"a\%\%b")
        # '\\' before a space is a DokuWiki line break even when the first backslash is escaped
        self.assertEqual(mdcontent.protect_text("x\\", core=True), "%%x\\%%")
        self.assertEqual(mdcontent.protect_text("50%%\\", core=True), "<nowiki>50%%\\</nowiki>")

    def test_markup_in_text_is_escaped(self):
        for text in ("__x__", "a//b", "[[x", "x]]", "{{x", "((x", "~~x", "a|b", "<nowiki>''x''</nowiki>", "a==b", "a%%b"):
            with self.subTest(text=text):
                out = convert("word " + text + " word")
                self.assertNotIn("%%", out.replace(r"\%\%", ""))
                self.assertIn("\\", out)

    def test_trailing_backslash(self):
        self.assertEqual(convert("x\\\\ y").strip(), "%%x\\\\%% y")
        self.assertEqual(convert("C:\\Data\\ x").strip(), "%%C:\\Data\\%% x")
        # a backslash before a letter is no escape in Markdown, so it needs nothing
        self.assertEqual(convert("Plain text, C:\\Data, 100% done.").strip(), "Plain text, C:\\Data, 100% done.")

    def test_backslash_dollar(self):
        # Pandoc 3.9's gfm writer drops a '$' after a backslash ('C:\$x' -> 'C:\\x'), so such text is raw Markdown
        cases = [
            (r"C:\$x and a$b", r"C\:\\\$x and a\$b", r"%%C\:\\\$x%% and a\$b"),
            (r"[[Page|a\$b]]", r"[a\\\$b](:page)", r"[a\\\$b](:page)"),
            (r"== a\$b ==", r"## a\$b", r"## a\\\$b"),
            (r"[[File:A.png|20px|a\$b]]", r"![a\$b](file:a.png?20)", r"![a\\\$b](file:a.png?20)"),
            (r"<code>a\$b</code>", r"`a\$b`", r"`a\$b`"),
        ]
        for text, core, commonmark in cases:
            with self.subTest(text=text):
                self.assertEqual(convert(text).strip(), core)
                self.assertEqual(convert_cm(text).strip(), commonmark)

    def test_paragraph_start(self):
        self.assertEqual(convert("^ caret").strip(), r"\^ caret")
        self.assertEqual(convert("---- line").strip(), r"\-\-\-\- line")

    def test_headings_are_raw(self):
        self.assertEqual(convert("== A __b__ [[x]] ''c'' ==").strip(), "## A __b__ x c")
        self.assertEqual(convert("=== C# ===").strip(), "### C# #")
        self.assertEqual(convert("== A<ref>note</ref> ==").strip(), "## A")
        self.assertEqual(convert("==<span></span>==").strip(), "##")

    def test_lists_need_no_separator(self):
        self.assertEqual(convert("* a\n# one\n## nested").strip(), "- a\n\n1.  one\n    1.  nested")

    def test_table_cells(self):
        out = convert("{|\n! A !! B\n|-\n| x|y || __z__\n|}")
        self.assertIn(r"x\|y", out)
        self.assertIn(r"\_\_z\_\_", out)


class MathTest(unittest.TestCase):
    """ <math> for the DokuWiki MathJax plugin: $tex$ inline, $$tex$$ display (not Pandoc's $`tex`$ or ```math) """

    def test_inline(self):
        self.assertEqual(convert(r"a <math>x_1 * \frac{a}{b} \\ c|d</math> b").strip(), r"a $x_1 * \frac{a}{b} \\ c|d$ b")
        # the commonmark plugin removes Markdown escapes, also between the dollars: all punctuation escaped
        self.assertEqual(convert_cm(r"a <math>x_1 \\ y</math> b").strip(), r"a \$x\_1 \\\\ y\$ b")

    def test_inline_math_is_one_line(self):
        # the plugin only protects inline math within one line
        self.assertEqual(convert("<math>a\n  + b</math> x").strip(), "$a + b$ x")

    def test_display(self):
        self.assertEqual(convert(":<math>E = mc^2</math>").strip(), "$$E = mc^2$$")
        self.assertEqual(convert('<math display="block">x^2</math>').strip(), "$$x^2$$")
        self.assertEqual(convert("<math display='block'>a\n\nb</math>").strip(), "$$a\nb$$")  # no empty line inside
        self.assertEqual(convert_cm(":<math>E = mc^2</math>").strip(), r"\$\$E \= mc\^2\$\$")
        self.assertEqual(mathjax.mark_display_math('<math display="inline">x</math>'), '<math display="inline">x</math>')

    def test_tables(self):
        out = convert("{|\n! A !! B\n|-\n| <math>x^2</math> || <math>a|b</math>\n|}")
        self.assertIn("| $x^2$ | $a|b$ |", out.replace("  ", " "))
        self.assertIn(r"\$a\|b\$", convert_cm("{|\n! A !! B\n|-\n| <math>x^2</math> || <math>a|b</math>\n|}"))
        # in a DokuWiki table cell: one line, also display math
        self.assertEqual(convert("{|\n| <math>y_1</math> :<math>z\n+1</math>\n|}").strip(), "| $y_1$ $$z +1$$ |")

    def test_headings(self):
        self.assertEqual(convert("== Formula <math>x^2</math> ==").strip(), "## Formula $x^2$")
        self.assertEqual(convert_cm("== Formula <math>x^2</math> ==").strip(), r"## Formula \$x\^2\$")


class ListTest(unittest.TestCase):
    def test_separator_between_lists(self):
        out = convert_cm("* a\n# one\n## nested")
        self.assertEqual(out.strip(), "- a\n\n<nowiki></nowiki>\n\n1.  one\n    1.  nested")

    def test_no_separator_inside_one_list(self):
        self.assertNotIn("nowiki", convert_cm("* a\n** b\n* c"))


class TableTest(unittest.TestCase):
    def test_simple_table_is_gfm(self):
        for out in (convert("{|\n! A !! B\n|-\n| 1 || 2\n|}"), convert_cm("{|\n! A !! B\n|-\n| 1 || 2\n|}")):
            self.assertTrue(out.startswith("| A"))
            self.assertNotIn("dokuwiki", out)

    def test_colspan_rowspan(self):
        # core reads DokuWiki tables directly, the commonmark plugin needs a ```dokuwiki block
        source = '{|\n! colspan="2" | Head\n|-\n| rowspan="2" | tall || x\n|-\n| y\n|-\n| colspan="2" | wide\n|}'
        self.assertEqual(convert(source).strip(), "^ Head ^^\n| tall | x |\n| ::: | y |\n| wide ||")
        self.assertEqual(convert_cm(source).strip(), "```dokuwiki\n^ Head ^^\n| tall | x |\n| ::: | y |\n| wide ||\n```")

    def test_no_header_and_cell_content(self):
        source = "{|\n| '''b''' ''i'' [[Page|label]] || __x__<ref>note</ref>\n|}"
        self.assertEqual(convert(source).strip(), "| **b** //i// [[:page|label]] | %%__x__%%((note)) |")
        self.assertEqual(convert_cm(source).strip(), "```dokuwiki\n| **b** //i// [[:page|label]] | %%__x__%%((note)) |\n```")

    def test_list_in_cell(self):
        out = convert("{|\n! A\n|-\n|\n* x\n* y\n|}")
        self.assertIn(r"| - x \\ - y |", out)

    def test_caption_above_table(self):
        source = '{|\n|+ The caption\n! A !! B\n|-\n| colspan="2" | wide\n|}'
        self.assertTrue(convert(source).startswith("The caption\n\n^ A ^ B ^\n"))
        self.assertTrue(convert_cm(source).startswith("The caption\n\n```dokuwiki\n"))


class PandocInputTest(unittest.TestCase):
    """ Table syntax MediaWiki accepts and Pandoc rejects (the whole revision would fail) """

    def test_dashes_after_table_start(self):
        self.assertEqual(mdcontent.fix_pandoc_input("{|----\n| a\n|}"), "{|\n| a\n|}")
        self.assertEqual(mdcontent.fix_pandoc_input('  {|- class="x"\n| a\n|}'), '  {| class="x"\n| a\n|}')
        self.assertEqual(convert("{|----\n| a || b\n|-----\n| c || d\n|}").strip(), "| a | b |\n| c | d |")

    def test_text_before_first_cell_goes_in_front_of_the_table(self):
        source = "Intro\n{|\n! A\n|-\n== Head ==\nfree text\n| x\nmore\n|}"
        self.assertEqual(mdcontent.fix_pandoc_input(source),
                         "Intro\n\n== Head ==\nfree text\n{|\n! A\n|-\n| x\nmore\n|}")
        self.assertEqual(convert(source).strip(), "Intro\n\n## Head\n\nfree text\n\n| A      |\n|--------|\n| x more |")

    def test_row_line_without_bar(self):
        # a typo: the row's first line lacks the leading '|'
        source = "Text\n{|\n|-\n| a || b\n|-\nc || d\n| e || f\n|}"
        self.assertEqual(mdcontent.fix_pandoc_input(source), "Text\n\nc || d\n{|\n|-\n| a || b\n|-\n| e || f\n|}")
        self.assertIn("| a | b |\n| e | f |", convert(source))

    def test_text_right_after_table_start_and_comments(self):
        self.assertEqual(mdcontent.fix_pandoc_input("{|\nx\n|-\n<!-- c -->\n| a\n|}"), "\nx\n<!-- c -->\n{|\n|-\n| a\n|}")
        self.assertEqual(convert("{|\nx\n|-\n<!-- c -->\n| a\n|}").strip(), "x\n\n| a |")

    def test_nested_table(self):
        # moved in front of the inner table, so it stays in the outer cell
        self.assertEqual(mdcontent.fix_pandoc_input("{|\n| a\n{|\n|-\nX\n| b\n|}\n|}"), "{|\n| a\n\nX\n{|\n|-\n| b\n|}\n|}")

    def test_cells_on_the_row_start_line(self):
        # MediaWiki drops them (row attributes), they are kept as the row's cells
        source = "{|\n| a || b || c\n|-||471||PPH||\n|- !! x\n|}"
        self.assertEqual(mdcontent.fix_pandoc_input(source), "{|\n| a || b || c\n|-\n| 471||PPH||\n|-\n! yamdwe=\"th\" |! x\n|}")
        self.assertEqual(convert("{|\n| a || b || c\n|-||471||PPH||\n|}").strip(), "| a | b | c |\n| 471 | PPH | |")
        self.assertEqual(mdcontent.fix_pandoc_input("{|\n|-|x\n|}"), "{|\n|-\n|x\n|}")

    def test_double_bar_at_line_start(self):
        # '||a||b' is the cells 'a' and 'b' for MediaWiki, '||}' the cell '}'
        self.assertEqual(mdcontent.fix_pandoc_input("{|\n! A !! B\n|-\n|| x || y\n  ||}\n|}"),
                         "{|\n! A !! B\n|-\n|  x || y\n  | }\n|}")
        self.assertIn("| x   | y   |", convert("{|\n! A !! B\n|-\n|| x || y\n|}"))

    def test_table_not_closed(self):
        # MediaWiki closes open tables at the end of the text
        self.assertEqual(mdcontent.fix_pandoc_input("{|\n| a\n{|\n| b"), "{|\n| a\n{|\n| b\n|}\n|}")
        self.assertEqual(mdcontent.fix_pandoc_input("{|\n| a\n||}\n\nafter"), "{|\n| a\n| }\n\nafter\n|}")
        self.assertEqual(convert("{|\n| a\n||}\n\nafter").strip(), r"| a | } \\ after |")

    def test_unchanged(self):
        for text in ("{|\n| a\ntext after a cell\n\n|-\n\n| b\n|}", "no table\nx", "{|\n| a\n|}\nafter\n{|\n|-\n| b\n|}",
                     "<pre>\n{|----\n|-\ntext\n</pre>", "<nowiki>\n{|\nx\n</nowiki>", "<!--\n{|-\nx\n-->"):
            self.assertEqual(mdcontent.fix_pandoc_input(text), text)

    def test_unclosed_verbatim_and_table(self):
        self.assertEqual(mdcontent.fix_pandoc_input("{|\n|-\nx\n| a\n<pre>\n{|-"), "\nx\n{|\n|-\n| a\n<pre>\n{|-</pre>\n|}")
        self.assertEqual(mdcontent.fix_pandoc_input("{|<math/>\nx\n<!-- open"), "\nx\n<!-- open\n{|<math/>\n|}")


class EmptyHeadingTest(unittest.TestCase):
    def test_placeholder(self):
        self.assertEqual(convert("==  ==\ntext").strip(), "## …\n\ntext")
        self.assertEqual(convert_cm("= =\ntext").strip(), "# …\n\ntext")
        self.assertEqual(mdcontent.fix_pandoc_input("===\t===  \n====== ======"), "=== … ===\n====== … ======")

    def test_in_table_row(self):
        source = '{| class="wikitable"\n! A\n|-\n===  ===\n| x\n|}'
        self.assertEqual(convert(source).strip(), "### …\n\n| A   |\n|-----|\n| x   |")

    def test_not_empty(self):
        # MediaWiki reads '====' as a heading '==' of level 1, and '=== ==' as '=' of level 2
        for text in ("====", "=== ==", "== x ==", "======= =======", "<pre>\n==  ==\n</pre>", " ==  =="):
            self.assertEqual(mdcontent.fix_pandoc_input(text), text)


class UnclosedPreTest(unittest.TestCase):
    def test_closed_at_the_end(self):
        # also when closed with '<pre/>' by mistake: the rest of the text is preformatted
        self.assertEqual(mdcontent.fix_pandoc_input("a\n<pre>\ncode\n<pre/>\n* x"), "a\n<pre>\ncode\n<pre/>\n* x</pre>")
        self.assertEqual(convert("a\n<PRE>\ncode\n* x").strip(), "a\n\n```\ncode\n* x\n```")
        self.assertEqual(mdcontent.fix_pandoc_input("{|\n| a\n<pre>\nx"), "{|\n| a\n<pre>\nx</pre>\n|}")

    def test_unchanged(self):
        for text in ("<pre>x</pre>", "<pre class='a'>x</PRE >", "<pre/>\ntext", "<pre />", "<nowiki><pre></nowiki>", "<!-- <pre> -->"):
            self.assertEqual(mdcontent.fix_pandoc_input(text), text)


class MsgnwTest(unittest.TestCase):
    def test_kept_as_text(self):
        self.assertEqual(mdcontent.fix_pandoc_input("a {{MSGNW:Foo}} {{ msgnw:bar|x}}"),
                         "a <nowiki>{{MSGNW:Foo}}</nowiki> <nowiki>{{ msgnw:bar|x}}</nowiki>")
        self.assertEqual(convert("a {{msgnw:Foo}} b").strip(), "a \\{\\{msgnw\\:Foo\\}\\} b")

    def test_unchanged(self):
        for text in ("{{Foo}}", "<nowiki>{{msgnw:Foo}}</nowiki>", "<!-- {{msgnw:Foo}} -->"):
            self.assertEqual(mdcontent.fix_pandoc_input(text), text)


class NotocTest(unittest.TestCase):
    def test_removed_and_written_as_dokuwiki_notoc(self):
        self.assertEqual(mdcontent.remove_notoc("__NOTOC__\na __notoc__ b __KEIN_INHALTSVERZEICHNIS__ __KeinInhaltsverzeichnis__"),
                         ("\na  b  ", True))
        self.assertEqual(mdcontent.convert_pagecontent("x", "__NOTOC__\n== A ==\nText"), "~~NOTOC~~\n\n## A\n\nText\n")
        self.assertEqual(mdcontent.convert_pagecontent("x", "Text __notoc__ more", flavor="commonmark"), "\\~\\~NOTOC\\~\\~\n\nText more\n")
        self.assertEqual(mdcontent.convert_pagecontent("x", "__NOTOC__"), "~~NOTOC~~\n")

    def test_verbatim_parts_unchanged(self):
        for text in ("<nowiki>__NOTOC__</nowiki>", "<pre>__NOTOC__</pre>", "<!-- __NOTOC__ -->", "__TOC__"):
            self.assertEqual(mdcontent.remove_notoc(text), (text, False))
        self.assertEqual(mdcontent.remove_notoc("<pre>__NOTOC__</pre>__NOTOC__"), ("<pre>__NOTOC__</pre>", True))


class HtmlTableTest(unittest.TestCase):
    def test_mediawiki_table(self):
        text = ("Text <TABLE border=1 width=100%><tr><td>\n  '''A'''\n</td><td class=\"x\">B</td></tr>\n"
                "<tr><th>H</th><td>[[x|y]]\n* list</td></tr></table> after")
        self.assertEqual(mdcontent.html_tables(text),
                         "Text\n{| border=1 width=100%\n|-\n|\n'''A'''\n| class=\"x\" |\nB\n|-\n!\nH\n|\n[[x|y]]\n* list\n|}\nafter")

    def test_caption_sections_and_nested_tables(self):
        text = ("<table><caption>C</caption><thead><tr><th>H</th></tr></thead><tbody>"
                "<tr><td>a<table><tr><td>in</td></tr></table></td></tr></tbody></table>")
        self.assertEqual(mdcontent.html_tables(text), "\n{|\n|+\nC\n|-\n!\nH\n|-\n|\na\n{|\n|-\n|\nin\n|}\n|}\n")

    def test_converted(self):
        self.assertEqual(convert("<table><tr><th>A</th><th>B</th></tr><tr><td>\n  '''x'''\n</td><td>y</td></tr></table>").strip(),
                         "| A     | B   |\n|-------|-----|\n| **x** | y   |")

    def test_unchanged(self):
        # not closed, or table tags outside of a table
        for text in ("<table><tr><td>a</td></tr>", "<td>a</td>", "</table>", "<tablet>", "<pre><table></table></pre>"):
            self.assertEqual(mdcontent.fix_pandoc_input(text), text)


class HtmlBlockTest(unittest.TestCase):
    def test_headings(self):
        self.assertEqual(mdcontent.fix_pandoc_input('Intro <h2 id="x">Title</h2><p>Para</p>\n  <H3 style="m">Sub</h3>'),
                         "Intro\n== Title ==\n<p>Para</p>\n=== Sub ===")
        self.assertEqual(convert("<h1>A</h1>\n<h2> </h2>").strip(), "# A\n\n## …")

    def test_headings_in_tables_unchanged(self):
        text = "{|\n| <h2>x</h2>\n|}"
        self.assertEqual(mdcontent.fix_pandoc_input(text), text)

    def test_quotes(self):
        self.assertEqual(convert("say <q cite='x'>hi</q>").strip(), 'say "hi"')

    def test_indented_lines_after_block_tags(self):
        text = "<div>\n  <p style='x'>\n    text\n  </p>\n</div>\n  pre"
        self.assertEqual(mdcontent.fix_pandoc_input(text), "<div>\n<p style='x'>\ntext\n</p>\n</div>\n  pre")
        self.assertEqual(convert(text).strip(), "text\n\n`\xa0pre`")

    def test_indented_lines_in_tables(self):
        # like MediaWiki: after '{|' and '|-' indented lines are not preformatted, after a cell they are
        text = "{|\n  x\n|-\n  y\n| a\n  b\n|}"
        self.assertEqual(mdcontent.fix_pandoc_input(text), "\nx\ny\n{|\n|-\n| a\n  b\n|}")


class HeaderCellTest(unittest.TestCase):
    def test_marked_outside_of_the_header_row(self):
        text = "{|\n! A !! B\n|-\n! h\n| x\n|-\n| y || z\n|}"
        self.assertEqual(mdcontent.fix_pandoc_input(text), "{|\n! A !! B\n|-\n! yamdwe=\"th\" | h\n| x\n|-\n| y || z\n|}")
        self.assertEqual(convert(text).strip(), "^ A ^ B ^\n^ h | x |\n| y | z |")

    def test_attributes_links_and_mixed_first_row(self):
        text = '{|\n! style="a" | h !! [[x|y]] || {{T|a}}\n| c\n|}'
        self.assertEqual(mdcontent.fix_pandoc_input(text),
                         '{|\n! style="a" yamdwe="th" | h !! yamdwe="th" | [[x|y]] || yamdwe="th" | {{T|a}}\n| c\n|}')

    def test_nested_tables(self):
        text = "{|\n! A\n|-\n|\n{|\n! inner\n|-\n! h2\n|}\n|}"
        self.assertEqual(mdcontent.fix_pandoc_input(text), "{|\n! A\n|-\n|\n{|\n! inner\n|-\n! yamdwe=\"th\" | h2\n|}\n|}")

    def test_header_row_unchanged(self):
        for text in ("{|\n! A !! B\n|-\n| x || y\n|}", "{|\n|-\n! A\n! B\n|-\n| x\n|}", "! not a table"):
            self.assertEqual(mdcontent.fix_pandoc_input(text), text)


class InvalidCallTest(unittest.TestCase):
    def test_kept_as_text(self):
        text = "\\zsyri{{\\jdcma{A} \\qk{\\r}}} {{a[b]}} {{Box}} {{ {{x}} }}"
        self.assertEqual(mdcontent.fix_pandoc_input(text),
                         "\\zsyri<nowiki>{{\\jdcma{A} \\qk{\\r}}</nowiki>} <nowiki>{{a[b]}}</nowiki> {{Box}} {{ {{x}} }}")


class CodeLanguageTest(unittest.TestCase):
    def test_mapped(self):
        self.assertEqual(convert('<source lang="C++">int x;</source>').strip(), "```cpp\nint x;\n```")
        self.assertEqual(convert('<syntaxhighlight lang="sh">ls</syntaxhighlight>').strip(), "```bash\nls\n```")
        self.assertEqual(convert('<source lang="dns">x</source>').strip(), "```dns\nx\n```")


class ExporterMarkdownTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=HERE, prefix=".test-")
        self.root = os.path.join(self._tmp.name, "dokuwiki")
        os.makedirs(os.path.join(self.root, "data"))
        os.makedirs(os.path.join(self.root, "conf"))
        shutil.copytree(os.path.join(FIXTURE_DOKUWIKI, "inc"), os.path.join(self.root, "inc"))

    def tearDown(self):
        self._tmp.cleanup()

    def export(self, text, **kwargs):
        page = {"title": "Page", "revisions": [{"timestamp": "2020-01-01T10:00:00Z", "user": "A", "comment": "", "size": 1, "*": text}]}
        with contextlib.redirect_stdout(io.StringIO()):
            dokuwiki.Exporter(self.root, output_format="markdown", **kwargs).write_pages([page])
        namespace = kwargs.get("namespace")
        path = os.path.join(self.root, "data", "pages", *([namespace] if namespace else []), "page.txt")
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_markdown_output(self):
        self.assertEqual(self.export("'''bold''' [[Zürich Café]]"), "**bold** [Zürich Café](:zuerich_cafe)\n")

    def test_marker_line(self):
        self.assertEqual(self.export("''x''", markdown_marker=True, markdown_flavor="commonmark"), "<!DOCTYPE markdown>\n*x*\n")
        with self.assertRaisesRegex(RuntimeError, "only for the commonmark plugin"):
            dokuwiki.Exporter(self.root, output_format="markdown", markdown_marker=True)

    def test_unknown_flavor(self):
        with self.assertRaisesRegex(RuntimeError, "Unknown Markdown flavor"):
            dokuwiki.Exporter(self.root, output_format="markdown", markdown_flavor="markdowku")
        with self.assertRaisesRegex(RuntimeError, "Unknown Markdown flavor"):
            mdcontent.convert_pagecontent("test", "x", flavor="gfm")

    def test_link_mapping_and_templates(self):
        templates = os.path.join(self._tmp.name, "templates.json")
        with open(templates, "w", encoding="utf-8") as f:
            f.write('{"{{Note}}": "\'\'Note:\'\'"}')
        out = self.export("{{Note}} [[Datei:Logo.png|20px]] [[Kategorie:Old]]", namespace="intern",
                          link_mappings={"Datei": "File", "Kategorie": "Category"}, template_replacements=templates)
        self.assertEqual(out, "*Note:* ![Logo.png](intern:file:logo.png?20)\n")

    def test_unknown_format(self):
        with self.assertRaises(RuntimeError):
            dokuwiki.Exporter(self.root, output_format="markdowku")

    def test_end_to_end_from_dump(self):
        import yamdwe
        with mock.patch.object(sys, "argv", ["yamdwe.py", "--format", "markdown", "--namespace", "intern", DUMP, self.root]), \
             contextlib.redirect_stdout(io.StringIO()):
            yamdwe.main()
        with open(os.path.join(self.root, "data", "pages", "intern", "start.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "Welcome to the wiki! [Zürich Café](intern:zuerich_cafe) & more\n")


if __name__ == "__main__":
    unittest.main()

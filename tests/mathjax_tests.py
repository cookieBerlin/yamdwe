#!/usr/bin/env python3
"""
Tests for the DokuWiki MathJax plugin support (mathjax.py, --mathjax): with the plugin, MathJax
typesets text between two '$' as math, so '$' in normal text is written as '\\$' (MathJax shows
'$'); code, formulas and image alt texts are not changed.

Run with:  .venv/bin/python -m unittest tests.mathjax_tests
"""
import contextlib, io, os, shutil, tempfile, unittest

import dokuwiki, mathjax, mdcontent, names, wikicontent

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")


def setUpModule():
    names.configure_from_dokuwiki(FIXTURE_DOKUWIKI)


class PluginDetectionTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=HERE, prefix=".test-")
        self.root = self._tmp.name
        os.makedirs(os.path.join(self.root, "conf"))

    def tearDown(self):
        self._tmp.cleanup()

    def write_conf(self, name, text):
        with open(os.path.join(self.root, "conf", name), "w", encoding="utf-8") as f:
            f.write(text)

    def test_detection(self):
        self.assertFalse(mathjax.plugin_installed(self.root))
        os.makedirs(os.path.join(self.root, "lib", "plugins", "mathjax"))
        self.assertTrue(mathjax.plugin_installed(self.root))
        self.write_conf("plugins.local.php", "<?php\n$plugins['tag'] = 0;\n")
        self.assertTrue(mathjax.plugin_installed(self.root))
        self.write_conf("plugins.protected.php", "<?php\n$plugins[\"mathjax\"] = false;\n")
        self.assertFalse(mathjax.plugin_installed(self.root))

    def test_disabled_in_local_conf(self):
        os.makedirs(os.path.join(self.root, "lib", "plugins", "mathjax"))
        self.write_conf("plugins.local.php", "<?php\n$plugins['mathjax'] = 0;\n")
        self.assertFalse(mathjax.plugin_installed(self.root))


class MarkdownTest(unittest.TestCase):
    def convert(self, text, flavor="core", plugin=True):
        return mdcontent.convert_pagecontent("t", text, "", {}, flavor=flavor, mathjax_plugin=plugin).strip()

    def test_text(self):
        # core: '\\\$' -> HTML '\$'; commonmark: %%\\\$%% -> '\$'
        self.assertEqual(self.convert("costs $5 and $10"), r"costs \\\$5 and \\\$10")
        self.assertEqual(self.convert("costs $5", "commonmark"), r"costs %%\\\$5%%")
        # without the plugin: Pandoc's own escape, DokuWiki shows '$'
        self.assertEqual(self.convert("costs $5", plugin=False), r"costs \$5")

    def test_code_math_and_alt_text_are_kept(self):
        self.assertEqual(self.convert("<code>$HOME</code> <math>x^2</math> [[File:A.png|20px|alt $1]]"),
                         "`$HOME` $x^2$ ![alt $1](file:a.png?20)")
        self.assertEqual(self.convert("<pre>\necho $HOME\n</pre>"), "```\necho $HOME\n```")

    def test_headings_and_labels(self):
        self.assertEqual(self.convert("== Price $5 and <math>y</math> =="), r"## Price \$5 and $y$")
        self.assertEqual(self.convert("== Price $5 ==", "commonmark"), r"## Price \\\$5")
        self.assertEqual(self.convert("[[Page|for $5]] [https://x.org pay $3]"), r"[for \\\$5](:page) [pay \\\$3](https://x.org)")
        self.assertEqual(self.convert("[[Page|for $5]]", "commonmark"), r"[for \\\$5](:page)")

    def test_dokuwiki_table_cells_and_footnotes(self):
        # core ('md+dw') removes Markdown escapes also in DokuWiki syntax: '\\$' there, '\$' inside %%...%%
        source = "{|\n| $5 a//b || colspan=2 | $6<ref>$7</ref>\n|}"
        self.assertEqual(self.convert(source), r"| \\$5 %%a//b%% | \\$6((\\$7)) ||")
        self.assertEqual(self.convert("{|\n| a//b$5\n|}"), r"| %%a//b\$5%% |")
        # commonmark passes the ```dokuwiki block unchanged
        self.assertEqual(self.convert(source, "commonmark"), "```dokuwiki\n" + r"| \$5 %%a//b%% | \$6((\$7)) ||" + "\n```")


class DokuwikiSyntaxTest(unittest.TestCase):
    def convert(self, text):
        return wikicontent.convert_pagecontent("t", text, mathjax_plugin=True)

    def test_text(self):
        cases = [
            ("costs $5 and $10", r"costs \$5 and \$10"),
            ("== Price $5 ==", "\n====== Price \\$5 ======\n"),
            ("[[Page|for $5]]", r"[[:page|for \$5]]"),
            ("<nowiki>$5 [[x]]</nowiki>", r"<nowiki>\$5 [[x]]</nowiki>"),
            ("<ref>$5</ref>", r"((\$5))"),
            # MathJax does not look into code
            ("a <code>$x</code> b", "a <code>$x</code> b"),
            ("<pre>\n$HOME\n</pre>", "<code>\n$HOME\n</code>"),
            ("<tt>$a $b</tt>", "''$a $b''"),
            ("<math>x^2</math> $1", r"$x^2$ \$1"),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(self.convert(text), expected)

    def test_without_plugin(self):
        self.assertEqual(wikicontent.convert_pagecontent("t", "costs $5"), "costs $5")


class ExporterTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=HERE, prefix=".test-")
        self.root = os.path.join(self._tmp.name, "dokuwiki")
        os.makedirs(os.path.join(self.root, "data"))
        os.makedirs(os.path.join(self.root, "conf"))
        shutil.copytree(os.path.join(FIXTURE_DOKUWIKI, "inc"), os.path.join(self.root, "inc"))

    def tearDown(self):
        self._tmp.cleanup()

    def export(self, **kwargs):
        page = {"title": "Page", "revisions": [{"timestamp": "2020-01-01T10:00:00Z", "user": "A", "comment": "", "size": 1, "*": "costs $5"}]}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            dokuwiki.Exporter(self.root, **kwargs).write_pages([page])
        with open(os.path.join(self.root, "data", "pages", "page.txt"), encoding="utf-8") as f:
            return f.read(), out.getvalue()

    def test_auto(self):
        text, printed = self.export()
        self.assertEqual(text, "costs $5")
        self.assertNotIn("MathJax plugin", printed)
        os.makedirs(os.path.join(self.root, "lib", "plugins", "mathjax"))
        text, printed = self.export()
        self.assertEqual(text, r"costs \$5")
        self.assertIn("MathJax plugin", printed)
        self.assertEqual(self.export(output_format="markdown")[0], "costs \\\\\\$5\n")

    def test_yes_and_no(self):
        self.assertEqual(self.export(mathjax_plugin="yes")[0], r"costs \$5")
        os.makedirs(os.path.join(self.root, "lib", "plugins", "mathjax"))
        self.assertEqual(self.export(mathjax_plugin="no")[0], "costs $5")
        with self.assertRaisesRegex(RuntimeError, "Unknown --mathjax value"):
            dokuwiki.Exporter(self.root, mathjax_plugin="maybe")


if __name__ == "__main__":
    unittest.main()

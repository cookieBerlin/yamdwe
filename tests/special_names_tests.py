#!/usr/bin/env python3
"""
Exports with special names, from open issues of the original yamdwe (github.com/projectgus/yamdwe):

* #34: a terminal that cannot show every character (e.g. an ISO-8859-1 locale) must not stop the export
* #38: invisible text direction marks (U+200E ...) in link targets, which MediaWiki removes
* #36: category pages, exported from an XML dump with --dump_namespaces 0,14
* #49: Chinese page and image names

Run with:  .venv/bin/python -m unittest tests.special_names_tests
"""
import contextlib, hashlib, io, os, shutil, sys, tempfile, unittest
from unittest import mock

import dokuwiki, mdcontent, names, wikicontent, yamdwe

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")
DUMP = os.path.join(HERE, "fixtures", "mediawiki_dump_names.xml")


class DirectionMarksTest(unittest.TestCase):
    """ #38: MediaWiki removes U+200E, U+200F and U+202A-U+202E from titles and link targets """

    def setUp(self):
        names.configure_from_dokuwiki(FIXTURE_DOKUWIKI)
        wikicontent.set_file_namespaces("File", ["File", "Image", "Media"])

    def test_pagename(self):
        for mark in ("‎", "‏", "‪", "‫", "‬", "‭", "‮"):
            with self.subTest(mark=hex(ord(mark))):
                self.assertEqual(dokuwiki.make_dokuwiki_pagename("Main%s Page%s" % (mark, mark)), "main_page")

    def test_links_and_images(self):
        text = "[[Main‎ Page|home]] [[File:Logo‏.png]]"
        self.assertEqual(mdcontent.convert_pagecontent("test", text, "", {}).strip(), "[home](:main_page) ![Logo‏.png](file:logo.png)")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(wikicontent.convert_pagecontent("test", text), "[[:main_page|home]] {{file:logo.png}}")

    def test_text_keeps_the_marks(self):
        self.assertEqual(mdcontent.convert_pagecontent("test", "a‎b", "", {}).strip(), "a‎b")


class SpecialNamesExportTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=HERE, prefix=".test-")
        self.tmp = self._tmp.name
        self.root = os.path.join(self.tmp, "dokuwiki")
        os.makedirs(os.path.join(self.root, "data"))
        os.makedirs(os.path.join(self.root, "conf"))
        shutil.copytree(os.path.join(FIXTURE_DOKUWIKI, "inc"), os.path.join(self.root, "inc"))

    def tearDown(self):
        self._tmp.cleanup()
        names.configure_from_dokuwiki(FIXTURE_DOKUWIKI)
        dokuwiki.set_namespaces(None)

    def export(self, *options, stdout=None):
        argv = ["yamdwe.py", "--namespace", "intern", "--dump_namespaces", "0,14", *options, DUMP, self.root]
        out = stdout or io.StringIO()
        with mock.patch.object(sys, "argv", argv), mock.patch.object(sys, "stdout", out):
            yamdwe.main()
        return out

    def read(self, *path):
        with open(os.path.join(self.root, "data", *path), encoding="utf-8") as f:
            return f.read()

    def make_images(self):
        """ MediaWiki's images/ directory with the Chinese file name in its md5 hashed directory """
        name = "图片.png"
        digest = hashlib.md5(name.encode("utf-8")).hexdigest()
        path = os.path.join(self.tmp, "images", digest[0], digest[:2], name)
        os.makedirs(os.path.dirname(path))
        with open(path, "wb") as f:
            f.write(b"PNG")
        return os.path.join(self.tmp, "images")

    def test_markdown(self):
        self.export("--format", "markdown", "--images_dir", self.make_images())
        self.assertEqual(self.read("pages", "intern", "start.txt"),
                         "Links: [中文页面](intern:中文页面), [Gyűjtés](intern:gyűjtes), [this page](intern:start), "
                         "[all projects](intern:category:projects).\n")
        # file names are URL encoded like Dokuwiki does it (fnencode = url)
        self.assertEqual(self.read("pages", "intern", "%E4%B8%AD%E6%96%87%E9%A1%B5%E9%9D%A2.txt"),
                         "A page with a Chinese title. ![picture](intern:file:图片.png?100)\n")
        self.assertIn("\t::1\tC\tintern:中文页面\tbob\t新页面\t",
                      self.read("meta", "intern", "%E4%B8%AD%E6%96%87%E9%A1%B5%E9%9D%A2.changes"))
        with open(os.path.join(self.root, "data", "media", "intern", "file", "%E5%9B%BE%E7%89%87.png"), "rb") as f:
            self.assertEqual(f.read(), b"PNG")
        # #36: the category page is exported, and links to it work
        self.assertEqual(self.read("pages", "intern", "category", "projects.txt"),
                         "All our projects. Back to the [Main Page](intern:start).\n")

    def test_markdown_commonmark(self):
        # the commonmark plugin URL-encodes Markdown link targets: non-ASCII ids in DokuWiki syntax
        self.export("--format", "markdown", "--markdown_flavor", "commonmark", "--images_dir", self.make_images())
        self.assertEqual(self.read("pages", "intern", "start.txt"),
                         "Links: [[intern:中文页面|中文页面]], [[intern:gyűjtes|Gyűjtés]], [this page](intern:start), "
                         "[all projects](intern:category:projects).\n")
        self.assertEqual(self.read("pages", "intern", "%E4%B8%AD%E6%96%87%E9%A1%B5%E9%9D%A2.txt"),
                         "A page with a Chinese title. {{intern:file:图片.png?100|picture}}\n")

    def test_dokuwiki_syntax(self):
        self.export()
        self.assertEqual(self.read("pages", "intern", "start.txt").rstrip("\n"),  # the category link leaves empty lines
                         "Links: [[intern:中文页面]], [[intern:gyűjtes|Gyűjtés]], [[intern:start|this page]], "
                         "[[intern:category:projects|all projects]].")
        self.assertEqual(self.read("pages", "intern", "category", "projects.txt"), "All our projects. Back to the [[intern:start|Main Page]].")

    def test_terminal_that_cannot_show_all_characters(self):
        # #34: like a terminal with an ISO-8859-1 locale; 'ű' and Chinese are printed as escapes
        out = io.TextIOWrapper(io.BytesIO(), encoding="latin-1")
        self.export(stdout=out)
        out.flush()
        printed = out.buffer.getvalue().decode("latin-1")
        self.assertIn("page 'Gy\\u0171jtés'", printed)
        self.assertIn("page '\\u4e2d\\u6587\\u9875\\u9762'", printed)
        self.assertIn("Done.", printed)


if __name__ == "__main__":
    unittest.main()

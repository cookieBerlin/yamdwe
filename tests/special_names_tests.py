#!/usr/bin/env python3
"""
Exports with special names, from open issues of the original yamdwe (github.com/projectgus/yamdwe):

* #38: invisible text direction marks (U+200E ...) in link targets, which MediaWiki removes

Run with:  .venv/bin/python -m unittest tests.special_names_tests
"""
import contextlib, io, os, unittest

import dokuwiki, mdcontent, names, wikicontent

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")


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


if __name__ == "__main__":
    unittest.main()

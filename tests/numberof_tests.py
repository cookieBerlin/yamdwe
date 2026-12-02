"""
Tests for the count magic words and the DokuWiki numberof plugin (--numberof).
"""
import contextlib, io, os, shutil, tempfile, unittest

import dokuwiki, names, numberof

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")
TEXT = "We have '''{{NUMBEROFARTICLES}}''' articles and ''{{NUMBEROFFILES:R}}'' files.\n"


def setUpModule():
    names.configure_from_dokuwiki(FIXTURE_DOKUWIKI)


class RewriteTest(unittest.TestCase):
    def test_with_plugin(self):
        text, calls = numberof.rewrite("{{NUMBEROFARTICLES}} {{ SEITENANZAHL }} {{NUMBEROFFILES|R}} {{DATEIANZAHL}}", "intern")
        self.assertEqual(text, "YAMDWENUMBEROF0X YAMDWENUMBEROF1X YAMDWENUMBEROF2X YAMDWENUMBEROF3X")
        self.assertEqual(calls, ["{{NUMBEROFPAGES>intern}}", "{{NUMBEROFPAGES>intern}}", "{{NUMBEROFMEDIAS>intern}}", "{{NUMBEROFMEDIAS>intern}}"])
        self.assertEqual(numberof.restore("a " + text, calls), "a {{NUMBEROFPAGES>intern}} {{NUMBEROFPAGES>intern}} "
                                                                "{{NUMBEROFMEDIAS>intern}} {{NUMBEROFMEDIAS>intern}}")
        self.assertEqual(numberof.rewrite("{{NUMBEROFPAGES}}")[1], ["{{NUMBEROFPAGES}}"])

    def test_without_plugin(self):
        self.assertEqual(numberof.rewrite(TEXT, "intern", plugin=False), ("We have  articles and  files.\n", []))
        self.assertEqual(numberof.rewrite("'''''{{NUMBEROFPAGES}}''''' x {{NUMBEROFPAGES}}", plugin=False), (" x ", []))

    def test_unchanged(self):
        for text in ("<nowiki>{{NUMBEROFARTICLES}}</nowiki>", "<pre>{{NUMBEROFARTICLES}}</pre>", "{{numberofarticles}}", "{{NUMBEROFUSERS}}"):
            self.assertEqual(numberof.rewrite(text, "intern"), (text, []))
            self.assertEqual(numberof.rewrite(text, "intern", plugin=False), (text, []))
        self.assertEqual(numberof.restore("YAMDWENUMBEROF0X", []), "YAMDWENUMBEROF0X")


class ExporterTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=HERE, prefix=".test-")
        self.root = os.path.join(self._tmp.name, "dokuwiki")
        os.makedirs(os.path.join(self.root, "data"))
        os.makedirs(os.path.join(self.root, "conf"))
        shutil.copytree(os.path.join(FIXTURE_DOKUWIKI, "inc"), os.path.join(self.root, "inc"))

    def tearDown(self):
        self._tmp.cleanup()

    def install(self):
        os.makedirs(os.path.join(self.root, "lib", "plugins", "numberof"))
        open(os.path.join(self.root, "lib", "plugins", "numberof", "plugin.info.txt"), "w").close()

    def export(self, output_format="markdown", **kwargs):
        pages = [{"title": "Page", "revisions": [{"timestamp": "2020-01-01T10:00:00Z", "user": "A", "comment": "", "size": 1, "*": TEXT}]}]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            exporter = dokuwiki.Exporter(self.root, namespace="intern", output_format=output_format, templates="drop", **kwargs)
            exporter.write_pages(pages)
        with open(os.path.join(self.root, "data", "pages", "intern", "page.txt"), encoding="utf-8") as f:
            return exporter, f.read(), out.getvalue()

    def test_auto_with_the_plugin(self):
        self.install()
        exporter, page, output = self.export()
        self.assertTrue(exporter.numberof_plugin)
        self.assertIn("numberof plugin", output)
        self.assertEqual(page, "We have **{{NUMBEROFPAGES>intern}}** articles and *{{NUMBEROFMEDIAS>intern}}* files.\n")

    def test_dokuwiki_syntax(self):
        _, page, _ = self.export("dokuwiki", numberof_plugin="yes")
        self.assertEqual(page, "We have **{{NUMBEROFPAGES>intern}}** articles and //{{NUMBEROFMEDIAS>intern}}// files.\n")
        _, page, _ = self.export("dokuwiki", numberof_plugin="no")
        self.assertEqual(page, "We have  articles and  files.\n")

    def test_auto_without_the_plugin_drops(self):
        exporter, page, _ = self.export()
        self.assertFalse(exporter.numberof_plugin)
        self.assertEqual(page, "We have articles and files.\n")

    def test_unknown_mode(self):
        with self.assertRaises(RuntimeError):
            self.export(numberof_plugin="maybe")


if __name__ == "__main__":
    unittest.main()

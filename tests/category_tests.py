"""
Tests for categories as tags of the Dokuwiki tag plugin (--categories).
"""
import contextlib, io, os, shutil, tempfile, unittest

import dokuwiki, mdcontent, mediawiki_namespaces, names, wikicontent

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")


def setUpModule():
    names.configure_from_dokuwiki(FIXTURE_DOKUWIKI)


def tag(name):
    return "intern:kategorie:" + name.replace(" ", "_")


class ConverterTest(unittest.TestCase):
    def test_markdown(self):
        text = "Text [[Category:Über uns|sort key]] more [[Category:B]] [[Category:Über uns]]"
        self.assertEqual(mdcontent.convert_pagecontent("x", text, "intern:", {}, category_tag=tag),
                         "Text more\n\n{{tag>intern:kategorie:Über_uns intern:kategorie:B}}\n")
        self.assertEqual(mdcontent.convert_pagecontent("x", text, "intern:", {}), "Text more\n")
        self.assertEqual(mdcontent.convert_pagecontent("x", "No categories", "intern:", {}, category_tag=tag), "No categories\n")

    def test_dokuwiki_syntax(self):
        text = "Text [[Category:Über uns|sort key]] more [[Category:B]]\n"
        self.assertEqual(wikicontent.convert_pagecontent("x", text, "intern:", {}, category_tag=tag),
                         "Text  more \n\n{{tag>intern:kategorie:Über_uns intern:kategorie:B}}\n")
        self.assertEqual(wikicontent.convert_pagecontent("x", "No categories\n", "intern:", {}, category_tag=tag), "No categories\n")

    def test_tag_line(self):
        self.assertEqual(mdcontent.tag_line(["A", "", "A"], lambda name: tag(name) if name else None), "\n{{tag>intern:kategorie:A}}\n")
        self.assertEqual(mdcontent.tag_line([], tag), "")


class ExporterTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=HERE, prefix=".test-")
        self.root = os.path.join(self._tmp.name, "dokuwiki")
        os.makedirs(os.path.join(self.root, "data"))
        os.makedirs(os.path.join(self.root, "conf"))
        shutil.copytree(os.path.join(FIXTURE_DOKUWIKI, "inc"), os.path.join(self.root, "inc"))

    def tearDown(self):
        self._tmp.cleanup()

    def install(self, *plugins):
        for plugin in plugins:
            os.makedirs(os.path.join(self.root, "lib", "plugins", plugin))
            open(os.path.join(self.root, "lib", "plugins", plugin, "plugin.info.txt"), "w").close()

    def export(self, output_format="markdown", **kwargs):
        pages = [{"title": "Page", "revisions": [{"timestamp": "2020-01-01T10:00:00Z", "user": "A", "comment": "", "size": 1,
                                                 "*": "Text\n[[Kategorie:Über uns]]\n"}]},
                 {"title": "Kategorie:Über uns", "revisions": [{"timestamp": "2020-01-01T10:00:00Z", "user": "A", "comment": "", "size": 1,
                                                               "*": "About us.\n"}]}]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            exporter = dokuwiki.Exporter(self.root, namespace="intern", output_format=output_format,
                                         namespace_map=mediawiki_namespaces.NamespaceMap({14: "Kategorie"}), **kwargs)
            exporter.write_pages(pages)
        return exporter, out.getvalue()

    def read(self, *path):
        with open(os.path.join(self.root, "data", "pages", "intern", *path), encoding="utf-8") as f:
            return f.read()

    def test_auto_with_the_plugins(self):
        self.install("tag", "pagelist")
        exporter, output = self.export()
        self.assertEqual(exporter.categories, "tag")
        self.assertIn("Categories become tags of the tag plugin", output)
        self.assertNotIn("pagelist plugin is not installed", output)
        self.assertEqual(self.read("page.txt"), "Text\n\n{{tag>intern:kategorie:Über_uns}}\n")
        self.assertEqual(self.read("kategorie", "ueber_uns.txt"), "About us.\n\n{{topic>intern:kategorie:ueber_uns&simplelist}}\n")
        self.assertEqual(exporter.category_tag("A/B c"), "intern:kategorie:A:B_c")

    def test_dokuwiki_syntax_output(self):
        self.export("dokuwiki", categories="tag")
        self.assertEqual(self.read("page.txt"), "Text\n\n{{tag>intern:kategorie:Über_uns}}\n")
        self.assertEqual(self.read("kategorie", "ueber_uns.txt"), "About us.\n\n{{topic>intern:kategorie:ueber_uns&simplelist}}\n")

    def test_tag_without_pagelist(self):
        exporter, output = self.export(categories="tag")
        self.assertIn("WARNING: The pagelist plugin is not installed", output)

    def test_auto_without_the_plugin_drops(self):
        exporter, output = self.export()
        self.assertEqual(exporter.categories, "drop")
        self.assertEqual(self.read("page.txt"), "Text\n")
        self.assertEqual(self.read("kategorie", "ueber_uns.txt"), "About us.\n")

    def test_empty_name_and_unknown_mode(self):
        exporter, _ = self.export(categories="tag")
        self.assertIsNone(exporter.category_tag("!!!"))
        with self.assertRaises(RuntimeError):
            self.export(categories="tags")


if __name__ == "__main__":
    unittest.main()

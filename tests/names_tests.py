#!/usr/bin/env python3
"""
Tests for names.py, the port of Dokuwiki's cleanID(), cleanUser() and utf8_encodeFN().

The unit tests use the small table subset in tests/fixtures/dokuwiki/.

The parity test compares the port with Dokuwiki's own PHP code. It runs only if PHP is
installed and DOKUWIKI_SRC points to a Dokuwiki source tree (e.g. an unpacked release):

    DOKUWIKI_SRC=../dokuwiki-src/dokuwiki-release-2026-07-14c .venv/bin/python -m unittest tests.names_tests
"""
import contextlib, io, json, os, random, shutil, subprocess, tempfile, unittest

import dokuwiki, names

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")
FIXTURE_TABLES = os.path.join(FIXTURE_DOKUWIKI, names.TABLES_SUBDIR)
DOKUWIKI_SRC = os.environ.get("DOKUWIKI_SRC")


def fixture_names(**settings):
    return names.DokuwikiNames(FIXTURE_TABLES, **dict(names.DEFAULT_SETTINGS, **settings))


class TableReaderTest(unittest.TestCase):
    def test_string_table_ignores_comments_and_unescapes(self):
        table = names.read_php_string_table(os.path.join(FIXTURE_TABLES, "romanization.php"))
        self.assertEqual(table["ь"], "'")
        self.assertNotIn("q", table)
        accents = names.read_php_string_table(os.path.join(FIXTURE_TABLES, "loweraccents.php"))
        self.assertEqual(accents["ü"], "ue")
        self.assertNotIn("x", accents)

    def test_codepoint_table_skips_bom_and_out_of_range(self):
        chars = names.read_php_codepoint_table(os.path.join(FIXTURE_TABLES, "specials.php"))
        self.assertIn(" ", chars)
        self.assertIn("€", chars)
        self.assertNotIn("﻿", chars)
        self.assertTrue(all(len(c) == 1 for c in chars))


class CleanIdTest(unittest.TestCase):
    def test_deaccent_1_default(self):
        n = fixture_names()
        for raw, expected in [("Zürich Café", "zuerich_cafe"), ("Müller Weiß", "mueller_weiss"), ("Weißhorn", "weisshorn"),
                              ("Øresund", "oresund"), ("Café", "cafe"), ("Über-Key", "ueber-key"),
                              ("Projects:Foo Bar", "projects:foo_bar"), ("  a//b;;c ", "a_b:c"),
                              (":lead:", "lead"), ("-._x._-", "x"), ("a*b", "a_b"), ("ns:_sub", "ns:sub"),
                              ("Q&A", "q_a"), ("!!!", "")]:
            self.assertEqual(n.clean_id(raw), expected, raw)

    def test_deaccent_0_keeps_accents(self):
        n = fixture_names(deaccent=0)
        self.assertEqual(n.clean_id("Zürich Café"), "zürich_café")
        self.assertEqual(n.clean_id("Weißhorn"), "weißhorn")

    def test_deaccent_2_romanizes(self):
        n = fixture_names(deaccent=2)
        self.assertEqual(n.clean_id("Москва"), "moskva")
        self.assertEqual(n.clean_id("Über"), "ueber")

    def test_sepchar_and_useslash(self):
        self.assertEqual(fixture_names(sepchar="-").clean_id("Zürich Café"), "zuerich-cafe")
        self.assertEqual(fixture_names(useslash=1).clean_id("a/b c"), "a:b_c")

    def test_preserve_case(self):
        self.assertEqual(fixture_names().clean_id("Section C", preserve_case=True), "Section_C")

    def test_clean_user(self):
        n = fixture_names()
        self.assertEqual(n.clean_user("Some User:Name/x;y"), "some_user_name_x_y")
        self.assertEqual(n.clean_user("Zoë"), "zoe")

    def test_encode_fn(self):
        self.assertEqual(fixture_names().encode_fn("projects/zuerich_cafe"), "projects/zuerich_cafe")
        self.assertEqual(fixture_names(deaccent=0).encode_fn("projects/zürich_café"), "projects/z%C3%BCrich_caf%C3%A9")
        self.assertEqual(fixture_names(fnencode="utf-8").encode_fn("über"), "über")
        with self.assertRaises(RuntimeError):
            fixture_names(fnencode="safe").encode_fn("über")

    def test_invalid_settings(self):
        with self.assertRaises(RuntimeError):
            fixture_names(deaccent=3)
        with self.assertRaises(RuntimeError):
            fixture_names(fnencode="latin1")


class ConfigurationTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=HERE, prefix=".test-")
        self.root = os.path.join(self._tmp.name, "dokuwiki")
        os.makedirs(os.path.join(self.root, "conf"))
        os.makedirs(os.path.join(self.root, "data"))
        shutil.copytree(os.path.join(FIXTURE_DOKUWIKI, "inc"), os.path.join(self.root, "inc"))

    def tearDown(self):
        self._tmp.cleanup()

    def write_conf(self, name, text):
        with open(os.path.join(self.root, "conf", name), "w", encoding="utf-8") as f:
            f.write(text)

    def test_settings_from_conf_files(self):
        self.write_conf("dokuwiki.php", "<?php\n$conf['deaccent'] = 1; // default\n$conf['sepchar'] = '_';\n")
        self.write_conf("local.php", "<?php\n/* $conf['deaccent'] = 2; */\n$conf['deaccent'] = 0;\n$conf['fnencode'] = \"utf-8\";\n")
        self.write_conf("local.protected.php", "<?php\n$conf['sepchar'] = '-';\n")
        self.assertEqual(names.read_dokuwiki_settings(self.root),
                         {"deaccent": 0, "sepchar": "-", "useslash": 0, "fnencode": "utf-8"})

    def test_defaults_without_conf(self):
        self.assertEqual(names.read_dokuwiki_settings(self.root), names.DEFAULT_SETTINGS)

    def test_override_deaccent(self):
        self.write_conf("local.php", "<?php\n$conf['deaccent'] = 0;\n")
        self.assertEqual(names.configure_from_dokuwiki(self.root).deaccent, 0)
        self.assertEqual(names.configure_from_dokuwiki(self.root, deaccent=1).deaccent, 1)

    def test_missing_tables(self):
        shutil.rmtree(os.path.join(self.root, "inc"))
        with self.assertRaises(RuntimeError) as ctx:
            names.configure_from_dokuwiki(self.root)
        self.assertIn("inc/Utf8/tables", str(ctx.exception).replace(os.sep, "/"))

    def test_exporter_uses_dokuwiki_names(self):
        page = {"title": "Zürich Café", "revisions": [{"timestamp": "2020-01-01T10:00:00Z", "user": "Zoë",
                "comment": "", "size": 1, "*": "See [[Weißhorn]]"}]}
        with contextlib.redirect_stdout(io.StringIO()):
            dokuwiki.Exporter(self.root).write_pages([page])
        with open(os.path.join(self.root, "data", "pages", "zuerich_cafe.txt"), encoding="utf-8") as f:
            self.assertIn("[[:weisshorn|Weißhorn]]", f.read())
        with open(os.path.join(self.root, "data", "meta", "zuerich_cafe.changes"), encoding="utf-8") as f:
            self.assertEqual(f.read().split("\t")[3:5], ["zuerich_cafe", "zoe"])

    def test_exporter_deaccent_0_encodes_file_names(self):
        self.write_conf("local.php", "<?php\n$conf['deaccent'] = 0;\n")
        page = {"title": "Zürich Café", "revisions": [{"timestamp": "2020-01-01T10:00:00Z", "user": "A",
                "comment": "", "size": 1, "*": "x"}]}
        with contextlib.redirect_stdout(io.StringIO()):
            dokuwiki.Exporter(self.root).write_pages([page])
        self.assertTrue(os.path.exists(os.path.join(self.root, "data", "pages", "z%C3%BCrich_caf%C3%A9.txt")))
        with open(os.path.join(self.root, "data", "meta", "z%C3%BCrich_caf%C3%A9.changes"), encoding="utf-8") as f:
            self.assertEqual(f.read().split("\t")[3], "zürich_café")

    def test_empty_name_is_skipped(self):
        page = {"title": "!!!", "revisions": [{"timestamp": "2020-01-01T10:00:00Z", "user": "A",
                "comment": "", "size": 1, "*": "x"}]}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            dokuwiki.Exporter(self.root).write_pages([page])
        self.assertIn("empty after cleaning", out.getvalue())
        self.assertEqual(os.listdir(os.path.join(self.root, "data", "pages")), [])



class InternalsTest(unittest.TestCase):
    def test_not_configured(self):
        saved, names._current = names._current, None
        try:
            with self.assertRaisesRegex(RuntimeError, "not configured"):
                names.current()
        finally:
            names._current = saved

    def test_php_scalars_and_empty_table(self):
        self.assertEqual(names._php_scalar("'a\\'b'"), "a'b")
        self.assertEqual(names._php_scalar("2"), 2)
        self.assertEqual(names._php_scalar("true"), "true")
        self.assertEqual(names._strtr_function({})("unchanged"), "unchanged")

@unittest.skipUnless(DOKUWIKI_SRC and shutil.which("php"), "needs PHP and DOKUWIKI_SRC pointing to a Dokuwiki source tree")
class DokuwikiParityTest(unittest.TestCase):
    """ Compare the port with Dokuwiki's own cleanID(), cleanUser() and utf8_encodeFN() """

    def test_same_results_as_dokuwiki(self):
        tables = os.path.join(DOKUWIKI_SRC, names.TABLES_SUBDIR)
        accents = names.read_php_string_table(os.path.join(tables, "loweraccents.php"))
        romanization = names.read_php_string_table(os.path.join(tables, "romanization.php"))
        specials = names.read_php_codepoint_table(os.path.join(tables, "specials.php"))
        samples = ["Zürich Café", "Müller Weiß", "Weißhorn", "Øresund", "Café", "Über-Key", "Projects:Foo Bar",
                   "  a//b;;c ", "Åland/Öland", "__init__", ":lead:", "-._x._-", "a..b", "İstanbul", "ΣΟΦΙΑ",
                   "Москва", "東京", "a*b", "tab\there", "é", "ﬁle", "ǅ", "ẞ", "%41", "~home", "C++", ""]
        samples += list(accents) + [c.upper() for c in accents] + list(romanization) + specials
        rng = random.Random(1)
        pool = list(accents) + list(romanization) + specials + list("abcXYZ019 :/;._-*")
        samples += ["".join(rng.choice(pool) for _ in range(rng.randint(1, 12))) for _ in range(2000)]
        script = os.path.join(HERE, "tools", "dokuwiki_names.php")
        for deaccent in (0, 1, 2):
            for fnencode in ("url", "utf-8"):
                for sepchar in ("_", "-"):
                    conf = {"deaccent": deaccent, "fnencode": fnencode, "sepchar": sepchar}
                    result = subprocess.run(["php", script, DOKUWIKI_SRC], input=json.dumps({"conf": conf, "names": samples}),
                                            capture_output=True, text=True, check=True)
                    expected = json.loads(result.stdout)
                    port = names.DokuwikiNames(tables, deaccent=deaccent, sepchar=sepchar, fnencode=fnencode)
                    for name, ref in zip(samples, expected):
                        cleaned = port.clean_id(name)
                        got = {"id": cleaned, "user": port.clean_user(name), "fn": port.encode_fn(cleaned.replace(":", "/"))}
                        self.assertEqual(got, ref, "%r with %r" % (name, conf))


if __name__ == "__main__":
    unittest.main()

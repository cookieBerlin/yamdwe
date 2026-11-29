#!/usr/bin/env python3
"""
Tests for mediawiki_images.py (reading MediaWiki's images/ directory) and
dokuwiki.Exporter.write_local_images (media with old versions).

Run with:  .venv/bin/python -m unittest tests.mediawiki_images_tests
"""
import calendar, contextlib, hashlib, io, os, shutil, sys, tempfile, time, unittest
from unittest import mock

import dokuwiki, mediawiki_images

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DOKUWIKI = os.path.join(HERE, "fixtures", "dokuwiki")
DUMP = os.path.join(HERE, "fixtures", "mediawiki_dump.xml")


def ts(text):
    return calendar.timegm(time.strptime(text, "%Y-%m-%d %H:%M:%S"))


def mw_stamp(text):
    return time.strftime("%Y%m%d%H%M%S", time.gmtime(ts(text)))


class ImagesDirTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=HERE, prefix=".test-")
        self.tmp = self._tmp.name
        self.images = os.path.join(self.tmp, "images")
        os.makedirs(self.images)

    def tearDown(self):
        self._tmp.cleanup()

    def put(self, relpath, data, mtime):
        path = os.path.join(self.images, relpath)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        os.utime(path, (mtime, mtime))
        return path

    @staticmethod
    def hashed(name):
        """ MediaWiki's hashed upload directory: md5 of the file name """
        digest = hashlib.md5(name.encode("utf-8")).hexdigest()
        return "%s/%s/%s" % (digest[0], digest[:2], name)

    def make_hashed_images(self):
        """ Logo_New.png uploaded 2020-01-01 10:00, replaced 2020-01-02 12:00 and 2020-01-03 12:00 """
        self.put(self.hashed("Logo_New.png"), b"version three", ts("2024-06-01 00:00:00"))
        self.put("archive/" + os.path.dirname(self.hashed("Logo_New.png")) + "/%s!Logo_New.png" % mw_stamp("2020-01-02 12:00:00"),
                 b"v1", ts("2020-01-01 10:00:00"))
        self.put("archive/" + os.path.dirname(self.hashed("Logo_New.png")) + "/%s!Logo_New.png" % mw_stamp("2020-01-03 12:00:00"),
                 b"version 2", ts("2020-01-02 12:00:00"))
        self.put(self.hashed("Plan.pdf"), b"%PDF", ts("2021-05-05 05:05:05"))
        self.put("thumb/" + self.hashed("Logo_New.png") + "/120px-Logo_New.png", b"thumb", ts("2024-01-01 00:00:00"))
        self.put("archive/0/0a/%s!Gone.png" % mw_stamp("2020-01-01 00:00:00"), b"x", ts("2019-01-01 00:00:00"))
        self.put(".htaccess", b"Deny", ts("2024-01-01 00:00:00"))
        self.put("README", b"readme", ts("2024-01-01 00:00:00"))


class ScanImagesTest(ImagesDirTestCase):
    def scan(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            images = {i["name"]: i for i in mediawiki_images.scan_images(self.images)}
        return images, out.getvalue()

    def test_hashed_layout_with_versions(self):
        self.make_hashed_images()
        images, out = self.scan()
        self.assertEqual(sorted(images), ["Logo_New.png", "Plan.pdf"])
        versions = images["Logo_New.png"]["versions"]
        self.assertEqual([v["timestamp"] for v in versions],
                         [ts("2020-01-01 10:00:00"), ts("2020-01-02 12:00:00"), ts("2020-01-03 12:00:00")])
        with open(versions[0]["path"], "rb") as f:
            self.assertEqual(f.read(), b"v1")
        self.assertEqual(versions[-1]["path"], os.path.join(self.images, self.hashed("Logo_New.png")))
        self.assertEqual([v["timestamp"] for v in images["Plan.pdf"]["versions"]], [ts("2021-05-05 05:05:05")])
        self.assertIn("Ignoring old versions of 'Gone.png'", out)

    def test_flat_layout(self):
        self.put("Logo.png", b"new", ts("2024-01-01 00:00:00"))
        self.put("archive/%s!Logo.png" % mw_stamp("2022-02-02 02:02:02"), b"old", ts("2021-01-01 00:00:00"))
        self.put("README", b"readme", ts("2024-01-01 00:00:00"))
        images, _ = self.scan()
        self.assertEqual(sorted(images), ["Logo.png"])
        self.assertEqual([v["timestamp"] for v in images["Logo.png"]["versions"]],
                         [ts("2021-01-01 00:00:00"), ts("2022-02-02 02:02:02")])

    def test_first_version_mtime_after_replacement_is_clamped(self):
        self.put("Logo.png", b"new", ts("2024-01-01 00:00:00"))
        self.put("archive/%s!Logo.png" % mw_stamp("2022-02-02 02:02:02"), b"old", ts("2023-01-01 00:00:00"))
        images, _ = self.scan()
        self.assertEqual(images["Logo.png"]["versions"][0]["timestamp"], ts("2022-02-02 02:02:01"))

    def test_missing_directory(self):
        with self.assertRaises(RuntimeError):
            mediawiki_images.scan_images(os.path.join(self.tmp, "missing"))


    def test_verbose_summary(self):
        self.make_hashed_images()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            mediawiki_images.scan_images(self.images, verbose=True)
        self.assertIn("Found 2 files with 2 old versions in %s" % self.images, out.getvalue())

    def test_odd_entries_duplicates_and_no_archive(self):
        self.put(self.hashed("Logo.png"), b"one", ts("2024-01-01 00:00:00"))
        self.put("c/zz/Logo.png", b"not a hash directory", ts("2024-01-01 00:00:00"))
        self.put("c/notes.txt", b"file next to the hash directories", ts("2024-01-01 00:00:00"))
        other = "f/f0/Logo.png" if not self.hashed("Logo.png").startswith("f/f0") else "e/e0/Logo.png"
        self.put(other, b"two", ts("2024-01-01 00:00:00"))
        images, out = self.scan()
        self.assertEqual(sorted(images), ["Logo.png"])
        self.assertIn("WARNING: Ignoring duplicate file", out)
        self.assertEqual(len(images["Logo.png"]["versions"]), 1)  # no archive/ directory

    def test_archive_files_with_other_names_are_ignored(self):
        self.put("Logo.png", b"new", ts("2024-01-01 00:00:00"))
        self.put("archive/README", b"readme", ts("2024-01-01 00:00:00"))
        images, _ = self.scan()
        self.assertEqual(len(images["Logo.png"]["versions"]), 1)

class WriteLocalImagesTest(ImagesDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = os.path.join(self.tmp, "dokuwiki")
        os.makedirs(os.path.join(self.root, "data"))
        os.makedirs(os.path.join(self.root, "conf"))
        shutil.copytree(os.path.join(FIXTURE_DOKUWIKI, "inc"), os.path.join(self.root, "inc"))

    def write(self, images, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            dokuwiki.Exporter(self.root, **kwargs).write_local_images(images, "File")
        return out.getvalue()

    def data(self, *path):
        return os.path.join(self.root, "data", *path)

    def test_versions_attic_and_changes(self):
        self.make_hashed_images()
        with contextlib.redirect_stdout(io.StringIO()):
            images = mediawiki_images.scan_images(self.images)
        self.write(images, namespace="intern")
        current = self.data("media", "intern", "file", "logo_new.png")
        with open(current, "rb") as f:
            self.assertEqual(f.read(), b"version three")
        # the current file's mtime must match the last changelog entry, otherwise Dokuwiki sees an external edit
        self.assertEqual(int(os.path.getmtime(current)), ts("2020-01-03 12:00:00"))
        for stamp, data in (("2020-01-01 10:00:00", b"v1"), ("2020-01-02 12:00:00", b"version 2"),
                            ("2020-01-03 12:00:00", b"version three")):
            with open(self.data("media_attic", "intern", "file", "logo_new.%d.png" % ts(stamp)), "rb") as f:
                self.assertEqual(f.read(), data)
        with open(self.data("media_meta", "intern", "file", "logo_new.png.changes"), encoding="utf-8", newline="") as f:
            lines = [line.split("\t") for line in f.read().split("\n") if line]
        self.assertEqual([(l[2], l[3], l[5], l[7]) for l in lines],
                         [("C", "intern:file:logo_new.png", "created", "2"), ("E", "intern:file:logo_new.png", "", "7"),
                          ("E", "intern:file:logo_new.png", "", "4")])
        with open(self.data("media_meta", "_media.changes"), encoding="utf-8") as f:
            self.assertEqual(len(f.read().splitlines()), 4)  # 3 versions of the logo + the PDF

    def test_duplicate_timestamps_are_made_unique(self):
        paths = [self.put("a%d.png" % i, b"x" * i, 0) for i in (1, 2)]
        self.write([{"name": "Logo.png", "versions": [{"path": paths[0], "timestamp": 1000}, {"path": paths[1], "timestamp": 1000}]}])
        self.assertTrue(os.path.exists(self.data("media_attic", "file", "logo.1000.png")))
        self.assertTrue(os.path.exists(self.data("media_attic", "file", "logo.1001.png")))

    def test_name_clash_and_missing_extension(self):
        path = self.put("x.png", b"x", 0)
        out = self.write([{"name": "Logo.png", "versions": [{"path": path, "timestamp": 1000}]},
                          {"name": "LOGO.png", "versions": [{"path": path, "timestamp": 1000}]},
                          {"name": "Notes", "versions": [{"path": path, "timestamp": 1000}]}])
        self.assertIn("another image already has the Dokuwiki name 'logo.png'", out)
        self.assertIn("has no file extension", out)
        self.assertTrue(os.path.exists(self.data("media", "file", "notes")))
        self.assertFalse(os.path.exists(self.data("media_attic", "file", "notes.1000")))

    def test_end_to_end_with_dump(self):
        import yamdwe
        self.make_hashed_images()
        with mock.patch.object(sys, "argv", ["yamdwe.py", "--namespace", "intern", "--images_dir", self.images, DUMP, self.root]), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            yamdwe.main()
        self.assertIn("Found 2 images", out.getvalue())
        self.assertTrue(os.path.exists(self.data("media", "intern", "file", "logo_new.png")))
        self.assertTrue(os.path.exists(self.data("media", "intern", "file", "plan.pdf")))


if __name__ == "__main__":
    unittest.main()

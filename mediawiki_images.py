"""
Read uploaded files, including their old versions, from a copy of MediaWiki's images/ directory.

Layout of the images/ directory (with the default $wgHashedUploadDirectory = true):

    images/a/ab/Logo.png                          current version
    images/archive/a/ab/20200102120000!Logo.png   old version, replaced at 2020-01-02 12:00:00 UTC
    images/thumb/, images/temp/, images/deleted/  ignored

Without hashed directories the files are directly in images/ and images/archive/.

The timestamp in an archive name is the time the version was replaced, which is the upload
time of the next version. So all versions except the first get their exact upload time:

    first version:   modification time of its archived file (keep mtimes when copying: rsync -a, cp -p)
    version k:       timestamp of the archive name of version k-1
    current version: timestamp of the newest archive name, or its file modification time without archives

Licensed under New BSD License as described in the file LICENSE.
"""
import calendar, os, re, time

IGNORED_DIRS = {"archive", "thumb", "temp", "deleted", "lockdir", "transcoded"}
IGNORED_FILES = {"README", "index.html"}
ARCHIVE_NAME = re.compile(r"^(\d{14})!(.+)$")
HASH_DIR = re.compile(r"^[0-9a-f]$")
HASH_SUBDIR = re.compile(r"^[0-9a-f]{2}$")


def scan_images(images_dir, verbose=False):
    """
    Return a list of {"name": MediaWiki file name, "versions": [{"path", "timestamp"}, ...] oldest first}
    """
    if not os.path.isdir(images_dir):
        raise RuntimeError("MediaWiki images directory '%s' does not exist" % images_dir)
    current = _current_files(images_dir)
    archives = _archived_files(os.path.join(images_dir, "archive"))

    images = []
    for name in sorted(current):
        path = current[name]
        old = sorted(archives.pop(name, []))  # (archive timestamp, path), oldest first
        versions = []
        for index, (archived_at, old_path) in enumerate(old):
            if index == 0:
                uploaded = int(os.path.getmtime(old_path))
                if uploaded >= archived_at:
                    uploaded = archived_at - 1
            else:
                uploaded = old[index - 1][0]
            versions.append({"path": old_path, "timestamp": uploaded})
        uploaded = old[-1][0] if old else int(os.path.getmtime(path))
        versions.append({"path": path, "timestamp": uploaded})
        images.append({"name": name, "versions": versions})
    for name in sorted(archives):
        print("WARNING: Ignoring old versions of '%s', the current file is missing" % name)
    if verbose:
        print("Found %d files with %d old versions in %s" % (len(images), sum(len(i["versions"]) - 1 for i in images), images_dir))
    return images


def _current_files(images_dir):
    entries = sorted(os.listdir(images_dir))
    hashed = [e for e in entries if HASH_DIR.match(e) and os.path.isdir(os.path.join(images_dir, e))]
    files = {}
    if hashed:
        for first in hashed:
            for second in sorted(os.listdir(os.path.join(images_dir, first))):
                subdir = os.path.join(images_dir, first, second)
                if HASH_SUBDIR.match(second) and os.path.isdir(subdir):
                    for name in sorted(os.listdir(subdir)):
                        _add_file(files, name, os.path.join(subdir, name))
    else:
        for name in entries:
            if name not in IGNORED_DIRS:
                _add_file(files, name, os.path.join(images_dir, name))
    return files


def _add_file(files, name, path):
    if name.startswith(".") or name in IGNORED_FILES or not os.path.isfile(path):
        return
    if name in files:
        print("WARNING: Ignoring duplicate file %s (already found at %s)" % (path, files[name]))
        return
    files[name] = path


def _archived_files(archive_dir):
    """ name -> [(archive timestamp, path), ...] for all files below images/archive/ """
    archives = {}
    if not os.path.isdir(archive_dir):
        return archives
    for root, dirs, filenames in os.walk(archive_dir):
        dirs.sort()
        for filename in sorted(filenames):
            match = ARCHIVE_NAME.match(filename)
            if not match:
                continue
            timestamp = calendar.timegm(time.strptime(match.group(1), "%Y%m%d%H%M%S"))
            archives.setdefault(match.group(2), []).append((timestamp, os.path.join(root, filename)))
    return archives

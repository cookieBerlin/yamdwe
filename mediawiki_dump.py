"""
Read pages and revisions from a MediaWiki XML dump instead of the MediaWiki API.

Create the dump on the MediaWiki server with all revisions, e.g.:

    php maintenance/dumpBackup.php --full > dump.xml

The dump can be plain XML or compressed with gzip (.gz) or bzip2 (.bz2).

DumpImporter returns the same structures as mediawiki.Importer, so the rest of yamdwe
does not need to know where the pages came from:

    page = {"title": ..., "pageid": ..., "ns": ..., "revisions": [newest first, ...]}
    revision = {"timestamp", "user", "comment", "size", "*"}

Pages whose current revision is a redirect also get "redirect": target title (from <redirect title=... />),
which the exporter uses as a cross-check.

Hidden parts of a revision (MediaWiki revision deletion) are marked like the API does it:
no "*" plus "texthidden", no "user" plus "userhidden", no "comment" plus "commenthidden".

Licensed under New BSD License as described in the file LICENSE.
"""
import bz2, gzip, urllib.parse
import xml.etree.ElementTree as ET

DUMP_SUFFIXES = (".xml", ".xml.gz", ".xml.bz2")
TEMPLATE_NAMESPACE = 10


def is_dump_path(source):
    """ Is this command line source an XML dump file (and not an API URL)? """
    return source.lower().endswith(DUMP_SUFFIXES)


def open_dump(path):
    if path.lower().endswith(".gz"):
        return gzip.open(path, "rb")
    if path.lower().endswith(".bz2"):
        return bz2.open(path, "rb")
    return open(path, "rb")


def _local(tag):
    """ Tag name without the export schema namespace, e.g. '{http://www.mediawiki.org/xml/export-0.11/}page' -> 'page' """
    return tag.rsplit("}", 1)[-1]


def _child(element, name):
    for child in element:
        if _local(child.tag) == name:
            return child
    return None


def _children(element, name):
    return [child for child in element if _local(child.tag) == name]


def _text(element, name, default=None):
    child = _child(element, name)
    if child is None:
        return default
    return child.text if child.text is not None else ""


def _deleted(element):
    return element is not None and element.get("deleted") is not None


class DumpImporter(object):
    def __init__(self, path, namespaces=(0,), verbose=False):
        """
        path: MediaWiki XML dump (.xml, .xml.gz or .xml.bz2)
        namespaces: MediaWiki namespace numbers to import (default only the main namespace 0, like the API's allpages)
        """
        self.path = path
        self.namespaces = set(int(ns) for ns in namespaces)
        self.verbose = verbose
        self.siteinfo = None
        self._pages = None
        self._template_pages = None

    def verbose_print(self, msg):
        if self.verbose:
            print(msg)

    def _read(self):
        if self._pages is not None:
            return
        print("Reading MediaWiki XML dump %s..." % self.path)
        pages = []
        template_pages = []
        skipped = 0
        try:
            with open_dump(self.path) as f:
                for event, element in ET.iterparse(f, events=("end",)):
                    tag = _local(element.tag)
                    if tag == "siteinfo":
                        self.siteinfo = self._parse_siteinfo(element)
                        element.clear()
                    elif tag == "page":
                        page = self._parse_page(element)
                        if page["ns"] in self.namespaces:
                            pages.append(page)
                        else:
                            skipped += 1
                        if page["ns"] == TEMPLATE_NAMESPACE:
                            template_pages.append(page)  # also when not exported, to write out template calls
                        element.clear()
        except (OSError, ET.ParseError) as e:
            raise RuntimeError("Cannot read MediaWiki XML dump '%s': %s" % (self.path, e))
        if self.siteinfo is None:
            raise RuntimeError("'%s' is not a MediaWiki XML dump (no <siteinfo>)" % self.path)
        self.verbose_print("Skipped %d pages outside of namespaces %s." % (skipped, sorted(self.namespaces)))
        self._pages = pages
        self._template_pages = template_pages

    @staticmethod
    def _parse_siteinfo(element):
        namespaces = {}
        ns_element = _child(element, "namespaces")
        if ns_element is not None:
            for ns in _children(ns_element, "namespace"):
                namespaces[int(ns.get("key"))] = ns.text or ""
        return {
            "sitename": _text(element, "sitename", ""),
            "base": _text(element, "base", ""),
            "generator": _text(element, "generator", ""),
            "case": _text(element, "case", "first-letter") or "first-letter",
            "namespaces": namespaces,
        }

    @staticmethod
    def _parse_page(element):
        page = {
            "title": _text(element, "title", ""),
            "ns": int(_text(element, "ns", "0") or 0),
            "pageid": int(_text(element, "id", "0") or 0),
        }
        redirect = _child(element, "redirect")
        if redirect is not None:
            # MediaWiki marks pages whose current revision is a redirect (<redirect title="Target" />)
            page["redirect"] = redirect.get("title", "")
        revisions = []
        for rev in _children(element, "revision"):
            revision = {"timestamp": _text(rev, "timestamp", "")}
            contributor = _child(rev, "contributor")
            if contributor is None or _deleted(contributor):
                revision["userhidden"] = ""
            else:
                user = _text(contributor, "username")
                if user is None:
                    user = _text(contributor, "ip", "")
                    revision["anon"] = ""
                revision["user"] = user
            comment = _child(rev, "comment")
            if _deleted(comment):
                revision["commenthidden"] = ""
            else:
                revision["comment"] = (comment.text or "") if comment is not None else ""
            text = _child(rev, "text")
            if text is None or _deleted(text):
                revision["texthidden"] = ""
            else:
                revision["*"] = text.text or ""
            size = text.get("bytes") if text is not None else None
            revision["size"] = int(size) if size else len(revision.get("*", "").encode("utf-8"))
            revisions.append(revision)
        # the dump lists revisions oldest first, the API (and the exporter) expects newest first
        revisions.sort(key=lambda r: r["timestamp"], reverse=True)
        page["revisions"] = revisions
        return page

    def get_all_pages(self):
        self._read()
        return self._pages

    def get_template_pages(self):
        """ All pages of the template namespace (10) with all revisions, also when it is not in the exported namespaces """
        self._read()
        return self._template_pages

    def get_partial_pages(self, partial_pages):
        """ Only the pages listed in a --partial_pages JSON list (matched by 'pageid' or 'title') """
        self._read()
        ids = set(p["pageid"] for p in partial_pages if "pageid" in p)
        titles = set(p["title"] for p in partial_pages if "title" in p)
        return [page for page in self._pages if page["pageid"] in ids or page["title"] in titles]

    def get_main_pagetitle(self):
        """ The main page title, from the <base> URL of the siteinfo (e.g. .../index.php/Main_Page) """
        self._read()
        return main_page_from_base(self.siteinfo["base"])

    def get_title_case(self):
        """ 'first-letter' (MediaWiki capitalizes the first letter of titles, the default) or 'case-sensitive' """
        self._read()
        return self.siteinfo["case"]

    def get_file_namespaces(self):
        """ Same result as mediawiki.Importer.get_file_namespaces(): (file namespace name, list of aliases) """
        self._read()
        names = self.siteinfo["namespaces"]
        file_ns = names.get(6) or "File"
        aliases = ["File", "Media"]
        for name in (names.get(6), names.get(-2)):
            if name and name not in aliases:
                aliases.append(name)
        return file_ns, aliases

    def get_namespace_map(self):
        """ mediawiki_namespaces.NamespaceMap with the localized names of this wiki (a dump has no aliases) """
        import mediawiki_namespaces
        self._read()
        return mediawiki_namespaces.NamespaceMap.from_dump(self.siteinfo["namespaces"])

    def get_all_images(self):
        """ An XML dump does not contain the image files; use --partial_images to export images """
        return []

    def get_redirect_words(self):
        """ An XML dump does not contain the localized redirect words (see mediawiki_redirects.DEFAULT_WORDS) """
        return []


def main_page_from_base(base):
    """ 'https://wiki/index.php/Main_Page' or 'https://wiki/index.php?title=Main_Page' -> 'Main Page' """
    if not base:
        return "Main Page"
    url = urllib.parse.urlparse(base)
    title = urllib.parse.parse_qs(url.query).get("title", [None])[0]
    if title is None:
        title = urllib.parse.unquote(url.path.rstrip("/").rsplit("/", 1)[-1])
    return title.replace("_", " ")

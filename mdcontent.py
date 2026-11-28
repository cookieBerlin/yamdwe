"""
Convert MediaWiki content to Markdown for the DokuWiki commonmark plugin
(https://github.com/clockoon/dokuwiki-plugin-commonmark).

The markdowku and mdpage plugins are not supported (markdowku crashes on current DokuWiki,
mdpage is abandoned).

Pandoc parses the MediaWiki text into its JSON document tree. The tree is changed in Python
(pandocfilters) so that wiki links and images point to DokuWiki ids, cleaned with the same
rules as the page file names (names.py, a port of DokuWiki's cleanID), and Pandoc writes
GitHub-flavored Markdown from it.

Pandoc is not a Python library but a separate program. yamdwe uses the Pandoc binary bundled
with the pypandoc_binary package (see requirements.txt), so the results do not depend on the
system's Pandoc version.

Licensed under New BSD License as described in the file LICENSE.
"""
import json, os, re, subprocess

from pandocfilters import walk, Link, Image, Str

import dokuwiki

MIN_PANDOC_VERSION = (3, 1)
MARKDOWN_MARKER = "<!DOCTYPE markdown>"

# link prefixes that point to files (after --link_mapping has mapped localized prefixes)
FILE_PREFIXES = ("file", "image", "media")
CATEGORY_PREFIX = "category"

_pandoc_path = None


def pandoc_path():
    """ Path of the Pandoc binary bundled with pypandoc_binary """
    global _pandoc_path
    if _pandoc_path is None:
        try:
            import pypandoc
        except ImportError:
            raise RuntimeError("The Markdown output needs the pypandoc_binary package (pip install -r requirements.txt)")
        binary = "pandoc.exe" if os.name == "nt" else "pandoc"
        path = os.path.join(os.path.dirname(pypandoc.__file__), "files", binary)
        if not os.path.isfile(path):
            raise RuntimeError("No Pandoc binary bundled with pypandoc at %s; install pypandoc_binary, not pypandoc" % path)
        _pandoc_path = path
    return _pandoc_path


def pandoc_version():
    output = subprocess.run([pandoc_path(), "--version"], capture_output=True, text=True, check=True).stdout
    match = re.match(r"pandoc\S*\s+(\d+)\.(\d+)", output)
    if not match:
        raise RuntimeError("Cannot read the Pandoc version from '%s'" % output.splitlines()[0])
    return int(match.group(1)), int(match.group(2))


def check_pandoc():
    """ Raise RuntimeError if the bundled Pandoc is missing or too old """
    version = pandoc_version()
    if version < MIN_PANDOC_VERSION:
        raise RuntimeError("Pandoc %d.%d is too old, the Markdown output needs %d.%d or newer" % (version + MIN_PANDOC_VERSION))
    return version


def _pandoc(args, text):
    result = subprocess.run([pandoc_path()] + args, input=text, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError("Pandoc failed (%s): %s" % (" ".join(args), result.stderr.strip()))
    return result.stdout


def convert_pagecontent(title, content, namespace_prefix="", page_ids=None, file_namespace="file"):
    """
    Convert a string in MediaWiki content format to Markdown for the DokuWiki commonmark plugin.

    namespace_prefix (e.g. "intern:") is put in front of all internal page and file links.
    page_ids maps cleaned page names to the names they are exported as (e.g. the main page to "start").
    """
    if not content.strip():
        return ""
    ast = json.loads(_pandoc(["-f", "mediawiki", "-t", "json"], content))
    context = {"prefix": namespace_prefix, "page_ids": page_ids or {}, "file_namespace": file_namespace, "title": title}
    ast = walk(ast, lambda key, value, fmt, meta: _action(key, value, context), "gfm", ast.get("meta", {}))
    return _pandoc(["-f", "json", "-t", "gfm", "--wrap=none"], json.dumps(ast))


def _split_prefix(target):
    """ 'Category:Foo' -> ('category', 'Foo'); 'Foo' -> (None, 'Foo') """
    prefix, sep, rest = target.lstrip(":").partition(":")
    if sep and prefix.strip():
        return prefix.strip().lower(), rest
    return None, target


def page_link(target, context):
    """ DokuWiki id for a MediaWiki link target like 'Zürich_Café#Contact', '#Tables' or 'Projects/Foo' """
    target = target.replace("_", " ")
    page, sep, anchor = target.partition("#")
    if page.strip():
        page = dokuwiki.make_dokuwiki_pagename(page)
        page = context["prefix"] + context["page_ids"].get(page, page)
        if ":" not in page:
            # DokuWiki resolves ids without ':' relative to the current namespace ("auto-relative"),
            # a leading ':' makes them absolute
            page = ":" + page
    else:
        page = ""
    if sep and anchor.strip():
        page += "#" + dokuwiki.make_dokuwiki_heading_id(anchor)
    return page


def media_id(name, context):
    """ DokuWiki media id for a MediaWiki file name like 'Logo_New.png' """
    return "%s%s:%s" % (context["prefix"], context["file_namespace"], dokuwiki.make_dokuwiki_pagename(name.replace("_", " ")))


def _text(inlines):
    """ Plain text of simple inline nodes (enough to compare a label with its link target) """
    parts = []
    for node in inlines:
        if node.get("t") == "Str":
            parts.append(node["c"])
        elif node.get("t") == "Space":
            parts.append(" ")
    return "".join(parts)


def _plain_attr():
    return ["", [], []]


def _action(key, value, context):
    """ pandocfilters action: None keeps the node, [] deletes it, a node or a list of nodes replaces it """
    if key == "Link":
        attr, inlines, (url, title) = value
        if "wikilink" not in attr[1]:
            return None  # external link, keep
        prefix, rest = _split_prefix(url.replace("_", " "))
        if prefix == CATEGORY_PREFIX and not url.startswith(":"):
            return []  # [[Category:Foo]] categorizes the page; DokuWiki has no categories
        if prefix in FILE_PREFIXES:
            # [[Media:Plan.pdf]] or [[:File:Logo.png]]: a link to the file, not an embedded image.
            # Without a label Pandoc uses the link target as text; show the file name instead.
            label = inlines if inlines and _text(inlines) != url else [Str(rest)]
            return Image(_plain_attr(), label, [media_id(rest, context) + "?linkonly", ""])
        return Link(_plain_attr(), inlines, [page_link(url, context), ""])
    if key == "Image":
        attr, inlines, (url, title) = value
        prefix, rest = _split_prefix(url)
        name = rest if prefix in FILE_PREFIXES else url
        attributes = dict(attr[2])
        size = ""
        width, height = attributes.get("width", "").replace("px", ""), attributes.get("height", "").replace("px", "")
        if width and height:
            size = "?%sx%s" % (width, height)
        elif width:
            size = "?%s" % width
        alt = inlines or ([Str(title)] if title else [])
        return Image(_plain_attr(), alt, [media_id(name, context) + size, ""])
    if key == "Figure":
        # [attr, caption, blocks]: keep only the blocks (the image); pandocfilters walks the replacement
        return value[2]
    if key == "RawBlock" and value[0] == "html" and value[1].strip().lower().startswith("<references"):
        return []  # footnotes are written by the Markdown writer
    return None

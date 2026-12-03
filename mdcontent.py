"""
Convert MediaWiki content to Markdown for DokuWiki. Two flavors:

- "core": DokuWiki's own Markdown support (since release 2026-07-14 "Mort", setting
  $conf['syntax'] = 'md+dw'), no plugin needed.
- "commonmark": the DokuWiki commonmark plugin (https://github.com/clockoon/dokuwiki-plugin-commonmark).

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

from pandocfilters import walk, stringify, Link, Image, Str, Strong, Para, RawInline, RawBlock

import code_languages, dokuwiki, mathjax, mediawiki_templates, mediawiki_transclusion

MIN_PANDOC_VERSION = (3, 1)
MARKDOWN_MARKER = "<!DOCTYPE markdown>"
# --markdown_flavor: DokuWiki's own Markdown ($conf['syntax'] = 'md+dw') or the commonmark plugin
FLAVORS = ("core", "commonmark")

# link prefixes that point to files (after --link_mapping has mapped localized prefixes)
FILE_PREFIXES = ("file", "image", "media")
CATEGORY_PREFIX = "category"
SPECIAL_NAMESPACE = -1  # mediawiki_namespaces.SPECIAL
FILE_NAMESPACE = 6  # mediawiki_namespaces.FILE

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


def convert_pagecontent(title, content, namespace_prefix="", page_ids=None, file_namespace="file", flavor="core", mathjax_plugin=False,
                        category_tag=None, special_target=None):
    """
    Convert a string in MediaWiki content format to Markdown for DokuWiki.

    namespace_prefix (e.g. "intern:") is put in front of all internal page and file links.
    page_ids maps cleaned page names to the names they are exported as (e.g. the main page to "start").
    flavor: "core" (DokuWiki's own Markdown) or "commonmark" (the commonmark plugin), see FLAVORS.
    mathjax_plugin: the target has the MathJax plugin, so '$' in text is written as '\\$' (see mathjax.py)
    category_tag(name): the tag plugin tag for a category ('Über uns' -> 'intern:kategorie:Über_uns'); the
    categories of the page are then written as '{{tag>...}}' at its end. None drops them.
    special_target(name): DokuWiki link target for a special page ('Letzte_Änderungen' -> 'intern:start?do=recent',
    see special_pages.py), None if it has none; links to special pages without a target become their label.
    """
    global _escape_dollars
    if flavor not in FLAVORS:
        raise RuntimeError("Unknown Markdown flavor '%s' (supported: %s)" % (flavor, ", ".join(FLAVORS)))
    if not content.strip():
        return ""
    _escape_dollars = mathjax_plugin
    try:
        return _convert(title, content, namespace_prefix, page_ids, file_namespace, flavor, category_tag, special_target)
    finally:
        _escape_dollars = False


def _convert(title, content, namespace_prefix, page_ids, file_namespace, flavor, category_tag=None, special_target=None):
    content, no_toc = remove_notoc(content)
    content = mathjax.mark_display_math(rewrite_galleries(fix_pandoc_input(content)))
    ast = json.loads(_pandoc(["-f", "mediawiki", "-t", "json"], content))
    core = flavor == "core"
    context = {"prefix": namespace_prefix, "page_ids": page_ids or {}, "file_namespace": file_namespace, "title": title, "core": core,
               "categories": [], "special_target": special_target}
    ast = walk(ast, lambda key, value, fmt, meta: _action(key, value, context), "gfm", ast.get("meta", {}))
    ast["blocks"] = _protect_blocks(ast["blocks"], core)
    output = _pandoc(["-f", "json", "-t", "gfm", "--wrap=none"], json.dumps(ast))
    if no_toc:
        # the commonmark plugin reads raw '~~x~~' as strikethrough, its escapes are removed before DokuWiki parses the page
        output = ("~~NOTOC~~" if core else r"\~\~NOTOC\~\~") + ("\n\n" + output if output.strip() else "\n")
    return output + tag_line(context["categories"], category_tag) if category_tag else output


# MediaWiki's magic word that hides the table of contents (any case; English works in every wiki language, German aliases)
_NOTOC = re.compile(r"__(?:NOTOC|KEIN_?INHALTSVERZEICHNIS)__", re.IGNORECASE)


def remove_notoc(text):
    """
    Remove '__NOTOC__' (Pandoc drops only the upper case English word and keeps the others as text) outside of
    nowiki, pre, code and comments. Returns the text and whether the page hides its table of contents.
    """
    found = []

    def remove(part):
        cleaned = _NOTOC.sub("", part)
        found.append(cleaned != part)
        return cleaned

    return outside_verbatim(text, remove), any(found)


def outside_verbatim(text, function):
    """ Apply function to the parts of text outside of nowiki, pre, code, math and comments, in which no wiki syntax counts """
    parts = []
    position = 0
    for match in _VERBATIM.finditer(text):
        parts += [function(text[position:match.start()]), match.group(0)]
        position = match.end()
    parts.append(function(text[position:]))
    return "".join(parts)


def tag_line(categories, category_tag):
    """ '{{tag>...}}' for the tag plugin with the tags of the categories (a paragraph at the end of the page), '' without categories """
    tags = []
    for name in categories:
        tag = category_tag(name)
        if tag and tag not in tags:
            tags.append(tag)
    return "\n{{tag>%s}}\n" % " ".join(tags) if tags else ""


# Wiki text that MediaWiki accepts, but Pandoc's MediaWiki reader either rejects (the whole revision
# fails) or reads differently, is rewritten first (fix_pandoc_input).
# Text in which no wiki syntax counts is hidden from these rewrites
_VERBATIM = re.compile(r"<!--.*?(?:-->|\Z)|<(nowiki|pre|source|syntaxhighlight|math|chem|ce)\b[^>]*?(?:/>|>.*?(?:</\1\s*>|\Z))",
                       re.IGNORECASE | re.DOTALL)
# a <pre> with its end tag, or written as <pre/>
_CLOSED_PRE = re.compile(r"</pre\s*>\Z|\A<pre\b[^>]*/>\Z", re.IGNORECASE)
_TABLE_START = re.compile(r"^([ \t]*\{\|)-+")
_ROW_WITH_CELLS = re.compile(r"^([ \t]*\|-+)[ \t]*([|!].*)$")
# '||a||b' at the start of a line is the cell 'a' and the cell 'b' for MediaWiki ('||}' is the cell '}'),
# Pandoc reads a cell '|a' and drops the rest -> '| a||b'
_DOUBLE_BAR_CELL = re.compile(r"^([ \t]*)\|\|")
# a heading with only spaces between the '=': MediaWiki shows an empty heading, it gets a placeholder
_EMPTY_HEADING = re.compile(r"^(={1,6})[ \t]+\1[ \t]*$", re.MULTILINE)
EMPTY_HEADING_TEXT = "…"
# '{{msgnw:Name}}' shows the source of a template as text (no nested calls, they would be in the source)
_MSGNW = re.compile(r"\{\{[ \t]*msgnw:[^{}]*\}\}", re.IGNORECASE)
# HTML headings (MediaWiki shows them like '== x ==' headings) and quotes
_HTML_HEADING = re.compile(r"[ \t]*<h([1-6])\b[^>]*>([^\n]*?)</h\1\s*>[ \t]*", re.IGNORECASE)
_HTML_QUOTE = re.compile(r"<q\b[^>]*>([^\n]*?)</q\s*>", re.IGNORECASE)
# MediaWiki's block level tags (Parser::doBlockLevels): a line with one of them is never preformatted,
# and after an opening one (without a closing one in the same line) indented lines are not either
_BLOCK_OPEN = re.compile(r"<(?:table|h[1-6]|pre|tr|p|ul|ol|dl|li)\b|</(?:tr|td|th)\b", re.IGNORECASE)
_BLOCK_CLOSE = re.compile(r"</(?:table|h[1-6]|pre|p|li|ul|ol|dl)\b|<(?:td|th|hr)\b|</?(?:blockquote|div|center)\b", re.IGNORECASE)
# the attribute that marks header cells outside of the header row ('!' in a body row) for the AST
HEADER_CELL_ATTRIBUTE = ("yamdwe", "th")
# the tags of HTML tables
_HTML_TABLE_TAG = re.compile(r"<(/?)(table|caption|thead|tbody|tfoot|tr|td|th)\b((?:[^>\"']|\"[^\"]*\"|'[^']*')*?)/?>", re.IGNORECASE)


def fix_pandoc_input(text):
    """
    - '{|----': MediaWiki ignores the invalid table attributes, Pandoc fails -> '{|'
    - text between the start of a table or row ('{|', '|-') and its first cell: MediaWiki shows it in front
      of the table, Pandoc fails -> the lines are moved in front of the table
    - cells on the row start line ('|-||a||b'): MediaWiki reads them as row attributes and drops them,
      Pandoc fails -> they are kept as the row's cells on their own line ('|-' and '||a||b')
    - a table that is not closed until the end of the text: MediaWiki closes it, Pandoc fails -> '|}' added
    - empty headings ('===  ==='), which Pandoc writes as '###' -> '=== … ==='
    - a <pre> that is not closed until the end of the text (also one closed with '<pre/>' by mistake):
      Pandoc fails -> '</pre>' added at the end, the rest of the text is preformatted
    - '{{msgnw:Name}}' (the template source as text): Pandoc drops it like a template -> kept as text
    - HTML tables ('<table><tr><td>'): Pandoc drops their structure and keeps only the cell texts ->
      written as MediaWiki tables (see html_tables)
    - HTML headings ('<h2>x</h2>'): Pandoc keeps only the text -> '== x ==' (outside of tables)
    - '<q>x</q>': Pandoc drops the quotes the browser shows -> '"x"'
    - indented lines that MediaWiki does not preformat because of a block level tag ('  <div>', or
      text after a '<p>' line): Pandoc makes them code -> the indentation is removed
    - header cells ('!') outside of the header row: Pandoc makes them normal cells -> marked with the
      attribute HEADER_CELL_ATTRIBUTE, the table is written in DokuWiki syntax with '^'
    - '{{...}}' with a name that is no valid title (LaTeX '{{\\x{a}}}'): MediaWiki shows it as text,
      Pandoc drops it like a template -> kept as text
    """
    hidden = []

    def hide(match):
        part = match.group(0)
        if (match.group(1) or "").lower() == "pre" and not _CLOSED_PRE.search(part):
            part += "</pre>"
        hidden.append(part)
        return "\0%d\0" % (len(hidden) - 1)

    text = _VERBATIM.sub(hide, text)
    text = _MSGNW.sub(lambda m: "<nowiki>%s</nowiki>" % m.group(0), text)
    text = _invalid_calls_as_text(text)
    text = html_tables(text)
    text = _HTML_QUOTE.sub(lambda m: '"%s"' % m.group(1), text)
    text = _html_headings(text)
    text = _unindent_block_lines(text)
    text = _EMPTY_HEADING.sub(lambda m: "%s %s %s" % (m.group(1), EMPTY_HEADING_TEXT, m.group(1)), text)
    text = _move_stray_table_lines(text)
    text = _mark_header_cells(text)
    return re.sub("\0([0-9]+)\0", lambda m: hidden[int(m.group(1))], text)


def _invalid_calls_as_text(text):
    """ '{{...}}' whose name is no valid title in <nowiki> """
    output, pos = [], 0
    for start, end in mediawiki_transclusion.outer_calls(text):
        name = mediawiki_transclusion._split_top_level(text[start + 2:end - 2])[0]
        if mediawiki_templates.invalid_name(name):
            output += [text[pos:start], "<nowiki>", text[start:end], "</nowiki>"]
            pos = end
    return "".join(output) + text[pos:]


def _table_line(line, depth):
    """ The kind of a line of MediaWiki table syntax ('start', 'end', 'row', 'caption', 'cell', 'header'), None for others """
    stripped = line.lstrip(" \t")
    if stripped.startswith("{|"):
        return "start"
    if not depth:
        return None
    for prefix, kind in (("|}", "end"), ("|-", "row"), ("|+", "caption"), ("|", "cell"), ("!", "header")):
        if stripped.startswith(prefix):
            return kind
    return None


def _html_headings(text):
    """ '<h2>x</h2>' -> '== x ==' on a line of its own, outside of tables (a heading would break the cell) """
    lines, depth = [], 0
    for line in text.split("\n"):
        kind = _table_line(line, depth)
        depth += 1 if kind == "start" else -1 if kind == "end" else 0
        if not depth and kind is None:
            line = _HTML_HEADING.sub(lambda m: "\n%s %s %s\n" % ("=" * int(m.group(1)), m.group(2).strip(), "=" * int(m.group(1))), line)
            line = "\n".join(part for part in line.split("\n") if part.strip()) if "\n" in line else line
        lines.append(line)
    return "\n".join(lines)


def _unindent_block_lines(text):
    """ MediaWiki's rule for preformatted lines with block level tags (see fix_pandoc_input) """
    lines, depth, in_block = [], 0, False
    for line in text.split("\n"):
        kind = _table_line(line, depth)
        depth += 1 if kind == "start" else -1 if kind == "end" else 0
        if kind is not None:
            # MediaWiki writes table syntax as <table>, <tr>, <td> ... before this rule
            in_block = {"start": True, "row": True, "end": False, "cell": False, "header": False}.get(kind, in_block)
        elif _BLOCK_OPEN.search(line) or _BLOCK_CLOSE.search(line):
            in_block = not _BLOCK_CLOSE.search(line)
            line = line.lstrip(" \t")
        elif in_block and line.strip():
            line = line.lstrip(" \t")
        lines.append(line)
    return "\n".join(lines)


def _mark_header_cells(text):
    """ Header cells ('!') outside of the header row get the attribute HEADER_CELL_ATTRIBUTE """
    lines = text.split("\n")
    stack = []  # per open table: [row number, [(line index, is header)] of the current row]

    def finish_row(table):
        row, cells = table
        if cells and not (row == 0 and all(header for _, header in cells)):
            for index, header in cells:
                if header:
                    lines[index] = _header_cell_line(lines[index])
        table[0] += 1 if cells else 0
        table[1] = []

    for index, line in enumerate(lines):
        kind = _table_line(line, len(stack))
        if kind == "start":
            stack.append([0, []])
        elif kind == "end":
            finish_row(stack.pop())
        elif kind == "row":
            finish_row(stack[-1])
        elif kind in ("cell", "header"):
            stack[-1][1].append((index, kind == "header"))
    return "\n".join(lines)


def _header_cell_line(line):
    """ '! a !! style="x" | b' -> '! yamdwe="th" | a !! style="x" yamdwe="th" | b' """
    indent, rest = re.match(r"([ \t]*!)(.*)$", line).groups()
    parts = re.split(r"(!!|\|\|)", rest)
    attribute = '%s="%s"' % HEADER_CELL_ATTRIBUTE
    for i in range(0, len(parts), 2):
        cell = parts[i]
        bar = re.search(r"(?<!\|)\|(?!\|)", cell)
        if bar and "[[" not in cell[:bar.start()] and "{{" not in cell[:bar.start()]:
            parts[i] = " %s %s |%s" % (cell[:bar.start()].strip(), attribute, cell[bar.end():])
        else:
            parts[i] = " %s |%s" % (attribute, cell)
    return indent + "".join(parts)


def html_tables(text):
    """
    HTML tables as MediaWiki tables: '<table a>' -> '{| a', '<tr a>' -> '|- a', '<td a>' -> '| a |',
    '<th>' -> '!', '<caption>' -> '|+', '</table>' -> '|}'; end tags of rows and cells, thead/tbody/tfoot dropped.
    Every tag starts a line and the cell text follows on the next lines, without its indentation (the
    cell texts are often indented in the source, which would make them preformatted). A table without
    '</table>' and table tags outside of a table stay as they are.
    """
    tags = list(_HTML_TABLE_TAG.finditer(text))
    tables, stack = [], []  # (index of '<table>', index of '</table>') of the outermost tables
    for index, tag in enumerate(tags):
        if tag.group(2).lower() != "table":
            continue
        if not tag.group(1):
            stack.append(index)
        elif stack:
            start = stack.pop()
            if not stack:
                tables.append((start, index))
    output, pos = [], 0
    for first, last in tables:
        output.append(text[pos:tags[first].start()].rstrip(" \t"))
        lines = []
        for index in range(first, last + 1):
            tag = tags[index]
            closing, name, attrs = tag.group(1), tag.group(2).lower(), " ".join(tag.group(3).split())
            if not closing:
                if name in ("table", "tr"):
                    lines.append(("{|" if name == "table" else "|-") + (" " + attrs if attrs else ""))
                elif name in ("td", "th", "caption"):
                    mark = {"td": "|", "th": "!", "caption": "|+"}[name]
                    lines.append(mark + (" %s |" % attrs if attrs else ""))
            elif name == "table":
                lines.append("|}")
            if index < last:
                between = text[tag.end():tags[index + 1].start()]
                lines += [line.strip() for line in between.split("\n") if line.strip()]
        output.append("\n" + "\n".join(lines) + "\n")
        pos = tags[last].end()
        while text[pos:pos + 1] in (" ", "\t"):
            pos += 1  # text after the table on the same line would be preformatted
    output.append(text[pos:])
    return "".join(output)


def _move_stray_table_lines(text):
    lines = text.split("\n")
    output = []
    # per open table: index of its '{|' line in output, whether a row is waiting for its first cell,
    # whether lines were moved in front of it
    tables = []
    for line in lines:
        stripped = line.lstrip(" \t")
        if stripped.startswith("{|"):
            output.append(_TABLE_START.sub(r"\1", line))
            tables.append([len(output) - 1, True, False])
        elif not tables:
            output.append(line)
        elif stripped.startswith("||"):
            output.append(_DOUBLE_BAR_CELL.sub(r"\1| ", line))
            tables[-1][1] = False
        elif stripped.startswith("|}"):
            output.append(line)
            tables.pop()
        elif stripped.startswith("|-"):
            cells = _ROW_WITH_CELLS.match(line)
            if cells:
                output.extend((cells.group(1), _DOUBLE_BAR_CELL.sub(r"\1| ", cells.group(2))))
            else:
                output.append(line)
            tables[-1][1] = not cells
        elif stripped.startswith(("|", "!")):
            output.append(line)
            tables[-1][1] = False
        elif tables[-1][1] and stripped:
            # in front of the innermost table, like MediaWiki; the first moved line starts a new paragraph
            start = tables[-1][0]
            moved = [line] if tables[-1][2] else ["", line]
            output[start:start] = moved
            tables[-1][0] += len(moved)
            tables[-1][2] = True
        else:
            output.append(line)
    output.extend("|}" for table in tables)
    return "\n".join(output)


# <gallery>: Pandoc does not know it (it reads the lines as text and broken links), so galleries are
# rewritten to image links first, one per line. MediaWiki's default gallery image width is 120px.
GALLERY_WIDTH = 120
_GALLERY = re.compile(r"<gallery\b([^>]*)>(.*?)</gallery\s*>", re.IGNORECASE | re.DOTALL)
_GALLERY_WIDTHS = re.compile(r"""\bwidths\s*=\s*["']?(\d+)""", re.IGNORECASE)
# per-image options of a gallery line that are not the caption
_GALLERY_OPTION = re.compile(r"^\s*(alt|link|page|class|lang)\s*=", re.IGNORECASE)


def _split_outside_links(text):
    """ 'A.png|[[Main Page|home]] text' -> ['A.png', '[[Main Page|home]] text']: '|' inside [[...]] or {{...}} does not split """
    parts, current, depth, i = [], "", 0, 0
    while i < len(text):
        pair = text[i:i + 2]
        if pair in ("[[", "{{"):
            depth += 1
        elif pair in ("]]", "}}") and depth:
            depth -= 1
        elif text[i] == "|" and not depth:
            parts.append(current)
            current, i = "", i + 1
            continue
        else:
            current, i = current + text[i], i + 1
            continue
        current, i = current + pair, i + 2
    return parts + [current]


def rewrite_galleries(text):
    """
    '<gallery widths=200px>\\nDatei:A.png|Caption\\nB.png\\n</gallery>' ->
    '[[File:A.png|200px|Caption]]\\n[[File:B.png|200px]]' (the File: prefix is optional in a gallery)
    """
    def gallery(match):
        widths = _GALLERY_WIDTHS.search(match.group(1))
        size = "%spx" % (widths.group(1) if widths else GALLERY_WIDTH)
        images = []
        for line in match.group(2).splitlines():
            parts = _split_outside_links(line.strip())
            name = parts[0].strip()
            if not name:
                continue
            prefix, sep, rest = name.partition(":")
            if sep and dokuwiki.namespace_number(name) == FILE_NAMESPACE:
                name = rest  # also localized, e.g. 'Datei:A.png'
            captions = [part.strip() for part in parts[1:] if part.strip() and not _GALLERY_OPTION.match(part)]
            images.append("[[File:%s|%s%s]]" % (name.strip(), size, "|" + captions[-1] if captions else ""))
        return "\n\n" + "\n".join(images) + "\n\n"
    return _GALLERY.sub(gallery, text)


# --- Math ---
#
# <math> becomes $tex$ (inline) or $$tex$$ (display: ':<math>' or <math display="block">) for the
# DokuWiki MathJax plugin (see mathjax.py). Pandoc's own Markdown math ($`tex`$ and ```math
# blocks) is not understood there.


def math_text(math_type, tex, single_line=False):
    """ MathJax delimiters for a Pandoc Math node (InlineMath or DisplayMath) """
    return mathjax.math_text(tex, math_type == "DisplayMath", single_line)


# set by convert_pagecontent: write '$' in text as '\\$' for the MathJax plugin
_escape_dollars = False


def _dollars(text):
    return mathjax.escape_dollars(text) if _escape_dollars else text


def _has_dollar(text):
    return _escape_dollars and "$" in text


def _needs_raw(text):
    """
    Text that must not go through Pandoc's Markdown writer: '$' for the MathJax plugin, and any
    '\\$' (Pandoc 3.9's gfm writer drops a '$' after a backslash: 'C:\\$x' -> 'C:\\\\x')
    """
    return _has_dollar(text) or "\\$" in text


def _raw_label_text(text, dollars=True):
    """ Link label, heading or image alt text as raw Markdown with all punctuation escaped (see _needs_raw) """
    return RawInline("markdown", MARKDOWN_PUNCTUATION.sub(r"\\\1", _dollars(text) if dollars else text))


def _math(node, core):
    """ Raw Markdown for a Math node; the commonmark plugin removes Markdown escapes, so there all punctuation is escaped """
    text = math_text(node["c"][0]["t"], node["c"][1])
    return RawInline("markdown", text if core else MARKDOWN_PUNCTUATION.sub(r"\\\1", text))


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


# --- Ids with non-ASCII characters ---
#
# With deaccent = 0 DokuWiki ids keep non-ASCII characters (intern:über_uns). The commonmark plugin
# URL-encodes the target of a Markdown link or image (intern:%C3%BCber_uns) and DokuWiki's cleanID
# then turns '%' into '_' (intern:c3_bcber_uns), so such links and images point to a missing page.
# For commonmark they are written in DokuWiki syntax instead ([[id|label]], {{id|alt}}), which the
# plugin passes through unchanged. ASCII ids stay Markdown. DokuWiki's own Markdown (core) reads
# the ids as they are, so there all links and images are Markdown.


def _is_ascii(text):
    return all(ord(ch) < 128 for ch in text)


def _dw_title(inlines):
    """ Plain text for a DokuWiki link title or image alt text (DokuWiki does not parse markup there) """
    return stringify(inlines).replace("|", "/").replace("]]", "] ]").replace("}}", "} }")


def _link(inlines, target, core=False):
    if core or _is_ascii(target):
        return Link(_plain_attr(), inlines, [target, ""])
    title = _dw_title(inlines)
    return RawInline("markdown", "[[%s|%s]]" % (target, title) if title else "[[%s]]" % target)


def _image(alt, target, core=False):
    if core or _is_ascii(target):
        # the alt text becomes the DokuWiki media title, which DokuWiki does not parse: plain text
        title = _dw_title(alt)
        return Image(_plain_attr(), [Str(title)] if title else [], [target, ""])
    title = _dw_title(alt)
    return RawInline("markdown", "{{%s|%s}}" % (target, title) if title else "{{%s}}" % target)


def _is_dokuwiki_link(node):
    """ A link or image written in DokuWiki syntax by _link/_image (the only raw Markdown before protection) """
    return node.get("t") == "RawInline" and node["c"][0] == "markdown"


def _contains_dokuwiki_link(blocks):
    found = []
    walk(blocks, lambda key, value, fmt, meta: found.append(1) if key == "RawInline" and value[0] == "markdown" else None, "", {})
    return bool(found)


def _action(key, value, context):
    """ pandocfilters action: None keeps the node, [] deletes it, a node or a list of nodes replaces it """
    if key == "Link":
        attr, inlines, (url, title) = value
        if "wikilink" not in attr[1]:
            if context["core"] and ("(" in url or ")" in url) and _text(inlines) != url:
                # DokuWiki's own Markdown ends the link target at the first ')' (an autolink <url> is fine)
                return Link(attr, inlines, [url.replace("(", "%28").replace(")", "%29"), title])
            return None  # external link, keep
        prefix, rest = _split_prefix(url.replace("_", " "))
        if prefix == CATEGORY_PREFIX and not url.startswith(":"):
            # [[Category:Foo]] categorizes the page: a tag at the end of the page (category_tag) or dropped
            context["categories"].append(rest.strip())
            return []
        if prefix in FILE_PREFIXES:
            # [[Media:Plan.pdf]] or [[:File:Logo.png]]: a link to the file, not an embedded image.
            # Without a label Pandoc uses the link target as text; show the file name instead.
            label = inlines if inlines and _text(inlines) != url.replace("_", " ") else [Str(rest)]
            return _image(label, media_id(rest, context) + "?linkonly", context["core"])
        if dokuwiki.namespace_number(url.replace("_", " ")) == SPECIAL_NAMESPACE:
            # special pages do not exist in DokuWiki: a link to the DokuWiki counterpart ('?do=recent'), always in
            # DokuWiki syntax (a Markdown link target would need '?', '&' and '=' escaped), or the label as plain text
            name = url.replace("_", " ").lstrip(":").split(":", 1)[1]
            target = context["special_target"](name) if context["special_target"] else None
            if target is None:
                print("WARNING: Ignoring link to special page " + url.replace("_", " ").lstrip(":"))
                return inlines
            title = _dw_title(inlines) or url.replace("_", " ").lstrip(":")
            return RawInline("markdown", "[[%s|%s]]" % (target, title))
        return _link(inlines, page_link(url, context), context["core"])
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
        return _image(alt, media_id(name, context) + size, context["core"])
    if key == "Figure":
        # [attr, caption, blocks]: keep only the blocks (the image); pandocfilters walks the replacement
        return value[2]
    if key == "RawBlock" and value[0] == "html" and value[1].strip().lower().startswith("<references"):
        return []  # footnotes are written where they are (core) or by the Markdown writer (commonmark)
    return None


# --- Protection against DokuWiki syntax ---
#
# commonmark: the plugin converts Markdown to DokuWiki syntax and lets DokuWiki's parser render
# the result. Markdown escapes are removed in that step, so text like '__so__', '[[x]]' or 'a//b'
# would be interpreted as DokuWiki syntax. Such text is wrapped in DokuWiki's %%...%% (no markup),
# with all ASCII punctuation Markdown-escaped inside, so it stays literal. DokuWiki does not parse
# markup in headings, and %% would show up literally in headings and link labels, so those are
# left alone.
#
# core: DokuWiki's own parser reads Markdown and, with 'md+dw', DokuWiki syntax at the same time.
# A backslash escape makes any ASCII punctuation literal, so such text only gets escapes (inside
# %%...%% the escapes would stay visible). The one exception is a backslash before a space or line
# end: '\\\\ ' is a DokuWiki line break, so text ending with a backslash is wrapped in %%...%%
# without escapes. Headings are not parsed at all, so they are written as raw text.

# DokuWiki markup that can appear inside a word or text run
DOKUWIKI_MARKUP = re.compile(r"\*\*|//|__|''|\[\[|\]\]|\{\{|\}\}|\(\(|\)\)|~~|%%|\\\\|==|\||\^|<[A-Za-z/!]")
# DokuWiki block markup at the start of a paragraph (tables, headings, horizontal rule)
DOKUWIKI_LINE_START = re.compile(r"^(\^|\||=|-{4,}|>)")
MARKDOWN_PUNCTUATION = re.compile(r"([!-/:-@\[-`{-~])")

# raw HTML tags DokuWiki understands itself, and replacements for some others
KEEP_HTML = {"<sub>", "</sub>", "<sup>", "</sup>", "<del>", "</del>"}
REPLACE_HTML = {"<s>": "<del>", "</s>": "</del>", "<strike>": "<del>", "</strike>": "</del>"}
# info strings of fenced code blocks that the commonmark plugin treats specially


def _unformatted(text, original=None):
    """ DokuWiki %%...%% (or <nowiki> if the original text contains %%): no markup inside """
    return "<nowiki>%s</nowiki>" % text if "%%" in (text if original is None else original) else "%%%%%s%%%%" % text


def protect_text(text, core=False):
    """
    Inline Markdown for literal text.
    commonmark: %%...%% (or <nowiki> if the text contains %%) with Markdown escapes inside.
    core: Markdown escapes only; %%...%% without escapes if the text ends with a backslash.
    """
    text = _dollars(text)
    if core and text.endswith("\\"):
        return _unformatted(text)
    escaped = MARKDOWN_PUNCTUATION.sub(r"\\\1", text)
    return escaped if core else _unformatted(escaped, text)


def _needs_protection(text, at_line_start, core=False):
    return bool(DOKUWIKI_MARKUP.search(text) or (at_line_start and DOKUWIKI_LINE_START.search(text))
                or (core and text.endswith("\\")) or _needs_raw(text))


def _core_image(alt, target):
    """ core: DokuWiki's own Markdown takes the alt text of ![alt](id) literally (no escapes, no brackets) """
    alt = " ".join(_dw_title(alt).replace("[", "(").replace("]", ")").split())
    return RawInline("markdown", "![%s](%s)" % (alt, target))


def _heading(level, inlines):
    """ core: a raw Markdown heading; DokuWiki shows the text as it is (a closing ' #' keeps a trailing '#') """
    def plain(key, value, fmt, meta):
        if key in ("Note", "RawInline"):
            return []
        if key == "Str":
            return Str(_dollars(value))
        return None
    def math(key, value, fmt, meta):
        return Str(math_text(value[0]["t"], value[1], single_line=True)) if key == "Math" else None
    inlines = walk(walk(inlines, plain, "", {}), math, "", {})
    text = " ".join(stringify(inlines).split())
    return RawBlock("markdown", ("#" * level + " " + text + (" #" if text.endswith("#") else "")).rstrip())


def _protect_inlines(inlines, at_line_start=False, core=False):
    out = []
    for node in inlines:
        t, c = node.get("t"), node.get("c")
        if t == "Str":
            if _needs_protection(c, at_line_start and not out, core):
                node = RawInline("markdown", protect_text(c, core))
        elif t == "Image" and core:
            node = _core_image(c[1], c[2][0])
        elif t == "Link" and core:
            # DokuWiki's own Markdown shows link labels as plain text; one image as label is a linked image
            label = c[1]
            if len(label) == 1 and label[0].get("t") == "Image":
                label = [_core_image(label[0]["c"][1], label[0]["c"][2][0])]
            elif label:
                text = stringify(label)
                label = [_raw_label_text(text) if _needs_raw(text) else Str(text)]
            node = {"t": t, "c": [c[0], label, c[2]]}
        elif t in ("Link", "Image"):
            # no %% in link labels (it would show up literally); inline code in labels is mangled by the plugin
            label = [Str(x["c"][1]) if x.get("t") == "Code" else x for x in c[1]]
            if t == "Link":
                label = [_raw_label_text(x["c"]) if x.get("t") == "Str" and _needs_raw(x["c"]) else x for x in label]
            else:
                # alt text: MathJax does not look into it, so only Pandoc's '\\$' problem matters
                label = [_raw_label_text(x["c"], dollars=False) if x.get("t") == "Str" and "\\$" in x["c"] else x for x in label]
            node = {"t": t, "c": [c[0], label, c[2]]}
        elif t == "RawInline" and c[0] == "html":
            tag = c[1].strip().lower()
            if tag in KEEP_HTML:
                pass
            elif tag in REPLACE_HTML:
                node = RawInline("html", REPLACE_HTML[tag])
            elif re.match(r"<br\s*/?>$", tag):
                node = {"t": "LineBreak"}
            else:
                continue  # other tags (span, u, font, ...) are dropped, their content stays
        elif t in ("Emph", "Strong", "Strikeout", "Superscript", "Subscript", "SmallCaps", "Underline"):
            node = {"t": t, "c": _protect_inlines(c, core=core)}
        elif t in ("Quoted",):
            node = {"t": t, "c": [c[0], _protect_inlines(c[1], core=core)]}
        elif t == "Span":
            node = {"t": t, "c": [c[0], _protect_inlines(c[1], core=core)]}
        elif t == "Math":
            node = _math(node, core)
        elif t == "Note" and core:
            # DokuWiki's own Markdown has no [^1] footnotes; DokuWiki's ((...)) works in 'md+dw'
            node = RawInline("markdown", "((%s))" % _dw_blocks(c, core))
        elif t == "Note":
            node = {"t": t, "c": _protect_blocks(c, core)}
        out.append(node)
    return out


def _fenced_code(attr, code, keep_info=False):
    longest = max([len(run) for run in re.findall(r"`+", code)] + [2])
    fence = "`" * (longest + 1)
    info = attr[1][0] if attr[1] else ""
    if not keep_info:
        info = code_languages.dokuwiki_name(info)
    return RawBlock("markdown", "%s%s\n%s\n%s" % (fence, info, code, fence))


LIST_BLOCKS = ("BulletList", "OrderedList")
# commonmark: DokuWiki merges directly following lists, and the nesting of the second one gets lost;
# an empty <nowiki></nowiki> between them ends the first list and renders nothing (core keeps them apart)
LIST_SEPARATOR = "<nowiki></nowiki>"


def _protect_blocks(blocks, core=False):
    out = []
    for node in blocks:
        t, c = node.get("t"), node.get("c")
        if t in LIST_BLOCKS and out and out[-1].get("t") in LIST_BLOCKS and not core:
            out.append(RawBlock("markdown", LIST_SEPARATOR))
        if t in ("Para", "Plain"):
            node = {"t": t, "c": _protect_inlines(c, at_line_start=True, core=core)}
        elif t == "Header" and core:
            node = _heading(c[0], c[2])
        elif t == "Header":
            inlines = [x for x in c[2] if x.get("t") != "RawInline"]
            inlines = [_raw_label_text(x["c"]) if x.get("t") == "Str" and _needs_raw(x["c"]) else x for x in inlines]
            node = {"t": t, "c": [c[0], c[1], [_math(x, core) if x.get("t") == "Math" else x for x in inlines]]}
        elif t == "CodeBlock":
            # indented code blocks are parsed as DokuWiki syntax by the plugin, fenced ones are not
            node = _fenced_code(c[0], c[1])
        elif t == "RawBlock" and c[0] == "html":
            continue  # <div>, <center>, ... tags; their content is parsed as separate blocks
        elif t == "BlockQuote":
            node = {"t": t, "c": _protect_blocks(c, core)}
        elif t == "BulletList":
            node = {"t": t, "c": [_protect_blocks(item, core) for item in c]}
        elif t == "OrderedList":
            node = {"t": t, "c": [c[0], [_protect_blocks(item, core) for item in c[1]]]}
        elif t == "DefinitionList":
            # GFM has no definition lists (Pandoc would write HTML): bold term, then the definitions
            for term, definitions in c:
                out.append(Para([Strong(_protect_inlines(term, core=core))]))
                for definition in definitions:
                    out.extend(_protect_blocks(definition, core))
            continue
        elif t == "Div":
            out.extend(_protect_blocks(c[1], core))
            continue
        elif t == "Table":
            if _is_simple_table(node, core):
                node = _protect_table(node, core)
            else:
                out.extend(_dokuwiki_table(node, core))
                continue
        out.append(node)
    return out


def _protect_table(node, core=False):
    """ Protect the text in all table cells (a literal '|' in a cell would end the cell in DokuWiki) """
    def cells(rows):
        for row in rows:
            for cell in row[1]:
                cell[4] = _protect_blocks(cell[4], core)
    attr, caption, colspecs, head, bodies, foot = node["c"]
    cells(head[1])
    for body in bodies:
        cells(body[2])
        cells(body[3])
    cells(foot[1])
    return node


# --- Tables ---
#
# Simple tables (one header row, no merged cells, one line of text per cell) are written as GFM
# tables. Everything else would become an HTML table, which DokuWiki shows as text, so such tables
# are written in DokuWiki table syntax (colspan: empty following cells, rowspan: ':::' in the cells
# below). core ('md+dw') reads DokuWiki tables directly; the commonmark plugin needs them inside a
# ```dokuwiki block, which it passes to DokuWiki unchanged.


def _rows(node):
    """ (head rows, body rows, foot rows) of a Pandoc table, each row a list of cells """
    attr, caption, colspecs, head, bodies, foot = node["c"]
    body_rows = []
    for body in bodies:
        body_rows.extend(body[2])
        body_rows.extend(body[3])
    return [r[1] for r in head[1]], [r[1] for r in body_rows], [r[1] for r in foot[1]]


def _contains_note(blocks):
    found = []
    walk(blocks, lambda key, value, fmt, meta: found.append(1) if key == "Note" else None, "", {})
    return bool(found)


def _is_header_cell(cell):
    """ A header cell outside of the header row, marked by fix_pandoc_input """
    return list(HEADER_CELL_ATTRIBUTE) in cell[0][2]


def _is_simple_table(node, core=False):
    head, body, foot = _rows(node)
    if len(head) != 1 or foot:
        return False
    for row in head + body:
        for cell in row:
            if _is_header_cell(cell):
                return False  # GFM tables have no header cells outside of the header row
            rowspan, colspan, blocks = cell[2], cell[3], cell[4]
            if rowspan != 1 or colspan != 1 or len(blocks) > 1:
                return False
            if blocks and (blocks[0]["t"] not in ("Plain", "Para") or any(x.get("t") == "LineBreak" for x in blocks[0]["c"])):
                return False
            if _contains_dokuwiki_link(blocks):
                return False  # the '|' of [[id|label]] would end the cell of a GFM table
            if core and _contains_note(blocks):
                return False  # a footnote ((...)) is written in DokuWiki syntax and may contain [[id|label]]
    return True


def _dokuwiki_table(node, core=False):
    """ Blocks for a table in DokuWiki syntax: the caption (as a paragraph above the table) and the table (commonmark: in a ```dokuwiki block) """
    attr, caption, colspecs, head, bodies, foot = node["c"]
    head_rows, body_rows, foot_rows = _rows(node)
    rows = [(row, True) for row in head_rows] + [(row, False) for row in body_rows + foot_rows]
    columns = len(colspecs)
    lines = []
    rowspans = {}  # column -> number of rows below that are still covered by a rowspan
    for row, is_head in rows:
        cells = iter(row)
        line = []
        column = 0
        while column < columns:
            if rowspans.get(column):
                rowspans[column] -= 1
                line.append(("^" if is_head else "|") + " ::: ")
                column += 1
                continue
            cell = next(cells, None)
            if cell is None:
                line.append(("^" if is_head else "|") + " ")
                column += 1
                continue
            rowspan, colspan = cell[2], max(cell[3], 1)
            marker = "^" if is_head or _is_header_cell(cell) else "|"
            line.append("%s %s " % (marker, _dw_blocks(cell[4], core)))
            for extra in range(1, colspan):
                line.append(marker)  # an empty following cell spans the previous one
            if rowspan > 1:
                for c in range(column, column + colspan):
                    rowspans[c] = rowspan - 1
            column += colspan
        # the closing separator, the one of the last cell; after a spanned cell it must follow directly ('| wide ||')
        closing = line[-1][0] if line else "^" if is_head else "|"
        text_line = "".join(line).rstrip()
        lines.append(text_line + closing if line and line[-1] in ("^", "|") else text_line + " " + closing)
    text = "\n".join(lines)
    blocks = []
    caption_blocks = caption[1]
    if caption_blocks:
        blocks.extend(_protect_blocks([{"t": "Para", "c": b["c"]} if b["t"] == "Plain" else b for b in caption_blocks], core))
    blocks.append(RawBlock("markdown", text) if core else _fenced_code(["", ["dokuwiki"], []], text, keep_info=True))
    return blocks


def _dw_text(text, core=False):
    """
    Literal text in DokuWiki syntax (no Markdown escaping). For the MathJax plugin '$' becomes '\\$'
    (MathJax shows '$'); core ('md+dw') also removes Markdown escapes in DokuWiki syntax, so outside
    of %%...%% it is '\\\\$' there.
    """
    if DOKUWIKI_MARKUP.search(text) or DOKUWIKI_LINE_START.search(text):
        text = _dollars(text)
        return "<nowiki>%s</nowiki>" % text if "%%" in text else "%%%%%s%%%%" % text
    return text.replace("$", "\\\\$") if core and _has_dollar(text) else _dollars(text)


def _dw_inlines(inlines, core=False):
    """ Inline nodes in DokuWiki syntax; core: '__' is bold in Markdown-preferred DokuWiki, so there is no underline """
    parts = []
    for node in inlines:
        t, c = node.get("t"), node.get("c")
        if t == "Str":
            parts.append(_dw_text(c, core))
        elif t in ("Space", "SoftBreak"):
            parts.append(" ")
        elif t == "LineBreak":
            parts.append("\\\\ ")
        elif t == "Emph":
            parts.append("//%s//" % _dw_inlines(c, core))
        elif t == "Strong":
            parts.append("**%s**" % _dw_inlines(c, core))
        elif t == "Underline":
            parts.append(_dw_inlines(c, core) if core else "__%s__" % _dw_inlines(c))
        elif t == "Strikeout":
            parts.append("<del>%s</del>" % _dw_inlines(c, core))
        elif t == "Superscript":
            parts.append("<sup>%s</sup>" % _dw_inlines(c, core))
        elif t == "Subscript":
            parts.append("<sub>%s</sub>" % _dw_inlines(c, core))
        elif t == "Code":
            parts.append("''%%%%%s%%%%''" % c[1] if "%%" not in c[1] else "''<nowiki>%s</nowiki>''" % c[1])
        elif t == "Link":
            label = _dw_inlines(c[1], core).replace("|", "/").replace("]]", "] ]")
            parts.append("[[%s|%s]]" % (c[2][0], label) if label else "[[%s]]" % c[2][0])
        elif t == "Image":
            alt = _text(c[1])
            parts.append("{{%s|%s}}" % (c[2][0], alt) if alt else "{{%s}}" % c[2][0])
        elif _is_dokuwiki_link(node):
            parts.append(c[1])
        elif t == "Note":
            parts.append("((%s))" % _dw_blocks(c, core))
        elif t == "Quoted":
            quote = '"' if c[0]["t"] == "DoubleQuote" else "'"
            parts.append(quote + _dw_inlines(c[1], core) + quote)
        elif t in ("Span", "Cite"):
            parts.append(_dw_inlines(c[1], core))
        elif t == "SmallCaps":  # Dokuwiki has no small caps: keep the text
            parts.append(_dw_inlines(c, core))
        elif t == "Math":
            parts.append(math_text(c[0]["t"], c[1], single_line=True))
        elif t == "RawInline" and c[0] == "html":
            tag = c[1].strip().lower()
            if tag in KEEP_HTML:
                parts.append(tag)
            elif tag in REPLACE_HTML:
                parts.append(REPLACE_HTML[tag])
            elif re.match(r"<br\s*/?>$", tag):
                parts.append("\\\\ ")
    return "".join(parts)


def _dw_blocks(blocks, core=False):
    """ Cell content in DokuWiki syntax; several blocks or list items become lines with forced line breaks """
    lines = []
    for block in blocks:
        t, c = block.get("t"), block.get("c")
        if t in ("Plain", "Para"):
            lines.append(_dw_inlines(c, core))
        elif t in ("BulletList", "OrderedList"):
            items = c if t == "BulletList" else c[1]
            for number, item in enumerate(items, 1):
                lines.append(("- " if t == "BulletList" else "%d. " % number) + _dw_blocks(item, core))
        elif t == "CodeBlock":
            lines.append("''%%%%%s%%%%''" % c[1].replace("\n", " "))
        elif t in ("BlockQuote", "Div"):
            lines.append(_dw_blocks(c if t == "BlockQuote" else c[1], core))
        elif t == "Header":
            lines.append("**%s**" % _dw_inlines(c[2], core))
        elif t == "Table":
            lines.append("(nested table)")
    return " \\\\ ".join(line.strip() for line in lines if line.strip())

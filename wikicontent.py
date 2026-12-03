"""
Methods for converting Mediawiki content to the Dokuwiki format.

Uses mwlib to parse the Mediawiki markup.

Copyright (C) 2014 Angus Gratton
Licensed under New BSD License as described in the file LICENSE.
"""
import re, code_languages, dokuwiki, mathjax, mdcontent, visitor
from mwlib.parser import *
from mwlib.parser.refine import uparser

# Regex to match any known File: namespace (can be updated based on the mediawiki installation language)
mw_file_namespace_aliases = re.compile("^(Image|File):", re.IGNORECASE)
dw_file_namespace = "File:"

def set_file_namespaces(canonical_alias, aliases):
    """
    Allow the mediawiki parser to match localised namespaces for files/images

    Arguments:
    canonical_alias is the single namespace that dokuwiki will use (default File:)
    aliases is a list of alternative namespace names that will be converted to the canonical alias
    """
    global mw_file_namespace_aliases
    global dw_file_namespace
    dw_file_namespace = canonical_alias + ":"
    mw_file_namespace_aliases = re.compile("^(%s):" % "|".join(aliases), re.IGNORECASE)

def is_file_namespace(target):
    """
    Is this target URL part of a known File or Image path?
    """
    return re.match(mw_file_namespace_aliases, target)

def canonicalise_file_namespace(target):
    """
    Convert any known File: or Image: (or alias) namespace link to be File:
    ... mediawiki stores all these under a common namespace, so dokuwiki has no choice but to import
    them all under a single canonical
    """
    return re.sub(mw_file_namespace_aliases, dw_file_namespace, target)

def convert_pagecontent(title, content, namespace_prefix="", page_ids=None, mathjax_plugin=False, category_tag=None, special_target=None):
    """
    Convert a string in Mediawiki content format to a string in
    Dokuwiki content format.

    namespace_prefix (e.g. "intern:") is put in front of all internal page and file links.
    page_ids maps cleaned page names to the names they are exported as (e.g. the main page to "start").
    mathjax_plugin: the target has the MathJax plugin, so '$' in text (not in code) is written as '\\$' (see mathjax.py)
    category_tag(name): the tag plugin tag for a category; the categories of the page are then written as
    '{{tag>...}}' at its end (see mdcontent.tag_line). None drops them.
    special_target(name): DokuWiki link target for a special page (see special_pages.py), None if it has none
    """

    # this is a hack for mwlib discarding the content of <nowiki> tags
    # and replacing them with plaintext parsed HTML versions of the
    # content (pragmatic, but not what we want)
    nowiki_plaintext = []

    # Instead we save the content here, replace it with the "magic" placeholder
    # tag <__yamdwe_nowiki> and the index where the content was saved, then pass
    # the list of nowiki content into the parser as context.
    def add_nowiki_block(match):
        nowiki_plaintext.append(match.group(0))
        return "<__yamdwe_nowiki>%d</__yamdwe_nowiki>" % (len(nowiki_plaintext)-1,)
    content = re.sub(r"<nowiki>.+?</nowiki>", add_nowiki_block, content)

    #root = uparser.parseString(title, content) # create parse tree
    root = uparser.parse_string(title, content) # create parse tree
    context = {}
    context["list_stack"] = []
    context["nowiki_plaintext"] = nowiki_plaintext # hacky way of attaching to child nodes
    context["namespace_prefix"] = namespace_prefix
    context["page_ids"] = page_ids or {}
    context["mathjax_plugin"] = mathjax_plugin
    context["in_code"] = 0  # inside <code>, <pre>, <tt> or an indented block: '$' stays as it is
    context["categories"] = []
    context["special_target"] = special_target
    result = convert(root, context, False)
    if category_tag:
        result = result.rstrip("\n") + "\n" + mdcontent.tag_line(context["categories"], category_tag) if context["categories"] else result

    # mwlib doesn't parse NOTOC, so check for it manually
    if re.match(r"^\s*__NOTOC__\s*$", content, re.MULTILINE):
        result = "~~NOTOC~~"+("\n" if not result.startswith("\n") else "")+result
    return result

def convert_children(node, context):
    """Walk the children of this parse node and call convert() on each.
    """
    result = ""
    for child in node.children:
        res = convert(child, context, result.endswith("\n"))
        if type(res) is not str:
            raise RuntimeError("Converting %r returned %r instead of text" % (child, res))
        result += res
    return result

@visitor.when(Article)
def convert(node, context, trailing_newline):
    return convert_children(node, context)

@visitor.when(Paragraph)
def convert(node, context, trailing_newline):
    return convert_children(node, context) + "\n"

_NOWIKI_PLACEHOLDER = re.compile(r"<__yamdwe_nowiki>([0-9]+)</__yamdwe_nowiki>")


@visitor.when(Text)
def convert(text, context, trailing_newline):
    if text._text is None:
        return ""
    # nowiki content: the placeholders can be anywhere in the text ('a <nowiki>x</nowiki> b'); each
    # nowiki_plaintext entry includes its <nowiki> tags. A text of only a placeholder and white space
    # becomes just the nowiki part (the line break after it comes from the paragraph)
    caption = text.caption
    if re.fullmatch(_NOWIKI_PLACEHOLDER.pattern + r"\s*", caption):
        caption = caption.rstrip()
    text = _NOWIKI_PLACEHOLDER.sub(lambda m: context["nowiki_plaintext"][int(m.group(1))], caption)
    return mathjax.escape_dollars(text) if context.get("mathjax_plugin") and not context.get("in_code") else text


def convert_code_children(node, context):
    """ convert_children for code: MathJax does not look into code, so '$' is not escaped there """
    context["in_code"] = context.get("in_code", 0) + 1
    try:
        return convert_children(node, context)
    finally:
        context["in_code"] -= 1

@visitor.when(Section)
def convert(section, context, trailing_newline):
    result = ""
    if section.tagname == "p":
        pass
    elif section.tagname == "@section":
        level = section.level
        heading = convert(section.children.pop(0), context, trailing_newline).strip()
        heading_boundary = "="*(8-level)
        result = "\n%s %s %s\n" % (heading_boundary, heading, heading_boundary)
    else:
        print("Unknown tagname %s" % section.tagname)

    return result + convert_children(section, context)

@visitor.when(Style)
def convert(style, context, trailing_newline):
    formatter = {
        ";" :  ("**", r"**\\"),     # definition (essentially boldface)
        "''" : ("//", "//"),        # italics
        "'''" :("**", "**"),        # boldface "'''"
        ":"   : ("", ""),           # other end of a definition???
        "sub" : ("<sub>","</sub>"),
        "sup" : ("<sup>","</sup>"),
        "big" : ("**", "**"),       # <big> not in dokuwiki so use bold
        "-" : ("<blockquote>", "</blockquote>"), # use dokuwikis Blockquote Plugin for this
        "u" : ("", ""),              # <br> already handled in TagNode @visitor
        "s" : ("<del>", "</del>")   # According to the mediawiki docs <s>..</s> is synonymous with <del>...</del> (although one is treates as a tag and one a style in the parser??)
        }.get(style.caption, None)
    if formatter is None:
        print("WARNING: Ignoring unknown formatter %s" % style.caption)
        formatter = ("","")
    if style.caption == ":":
        # ':<math>...</math>' is MediaWiki's way to write a formula on its own line
        first = _first_leaf(style)
        if isinstance(first, Math):
            first.display = True
    return formatter[0] + convert_children(style, context) + formatter[1]


def _first_leaf(node):
    """ The first node below node that has no children (or a Math node) """
    while node.children and not isinstance(node, Math):
        node = node.children[0]
    return node

@visitor.when(NamedURL)
def convert(url, context, trailing_newline):
    text = convert_children(url, context).strip(" ")
    url = url.caption
    if len(text):
        return u"[[%s|%s]]" % (url, text)
    else:
        return u"%s" % (url)

@visitor.when(URL)
def convert(url, context, trailing_newline):
    return url.caption

@visitor.when(ImageLink)
def convert(link, context, trailing_newline):
    suffix = ""
    if link.width:
        if not link.height:  # mwlib uses 0 for "no height"
            suffix = "?%s" % link.width
        else:
            suffix = "?%sx%s" % (link.width, link.height)
    else:
        try:
            if link.in_gallery: # see below for Tag->gallery handling
                suffix = "?160" # gallery images should be thumbnailed
        except AttributeError:
            pass # not in a gallery
    prealign = " " if link.align in [ "center", "right" ] else ""
    postalign = " " if link.align in [ "center", "left" ] else ""
    target = canonicalise_file_namespace(link.target)
    target = convert_internal_link(target, context)
    caption = media_title(link)
    if caption:
        return "{{%s%s%s%s|%s}}" % (prealign, target, suffix, postalign, caption)
    return "{{%s%s%s%s}}" % (prealign, target, suffix, postalign)

def plain_text(node):
    """ The text of a parse node without markup; links without a label give their target """
    if isinstance(node, Text):
        return node.caption
    if isinstance(node, Link) and not node.children:
        return node.target
    return "".join(plain_text(child) for child in node.children)

def media_title(link):
    """
    The caption of an image or file link as a Dokuwiki media title: plain text, because Dokuwiki does not
    parse markup there, without '|' and '}}', which would end the title
    """
    title = re.sub(r"\s+", " ", "".join(plain_text(child) for child in link.children)).strip()
    return title.replace("|", "/").replace("}}", "} }")

@visitor.when(ArticleLink)
def convert(link, context, trailing_newline):
    text = convert_children(link, context).strip(" ")
    pagename = convert_internal_link(link.target, context)
    return page_link(pagename, text, link.target)

@visitor.when(CategoryLink)
def convert(link, context, trailing_newline):
    # the page's categories become tag plugin tags at its end (convert_pagecontent's category_tag) or are dropped
    context["categories"].append(link.target.split(":", 1)[1].strip())
    return ""

@visitor.when(NamespaceLink)
def convert(link, context, trailing_newline):
    if is_file_namespace(link.target):
        # [[:File:Logo.png]] or [[Media:Plan.pdf|Plan]]: a link to the file, not an embedded image
        # (embedded images are ImageLinks), so '?linkonly' like in the Markdown output
        filename = context["namespace_prefix"] + dokuwiki.make_dokuwiki_pagename(canonicalise_file_namespace(link.target))
        caption = media_title(link)
        if caption:
            return u"{{%s?linkonly|%s}}" % (filename, caption)
        return u"{{%s?linkonly}}" % filename

    # links into other namespaces ([[User:Alice]], localized [[Benutzer:Alice]]) are page links,
    # except special pages, which do not exist in Dokuwiki
    if dokuwiki.namespace_number(link.target) == -1:
        # the DokuWiki counterpart ('intern:start?do=recent', see special_pages.py) or the label as plain text
        special_target = context.get("special_target")
        target = special_target(link.target.lstrip(":").split(":", 1)[1]) if special_target else None
        label = convert_children(link, context).strip(" ") or link.target.strip().lstrip(":")  # MediaWiki shows the link as written
        if target is None:
            print("WARNING: Ignoring link to special page " + link.target)
            return label
        return u"[[%s|%s]]" % (target, label)
    text = convert_children(link, context).strip(" ")
    pagename = convert_internal_link(link.target, context)
    return page_link(pagename, text, link.target)


def page_link(pagename, text, target):
    """
    '[[id|text]]'. Without a label MediaWiki shows the link as written ('[[Main Page]]' shows 'Main Page'),
    Dokuwiki would show the page name of the id without its namespace ('main_page'), so the original target
    becomes the label if it differs (upstream #45)
    """
    if not text:
        text = target.strip().lstrip(":").strip()
        if text == pagename.lstrip(":") or ("#" not in pagename and text == pagename.rsplit(":", 1)[-1]):
            text = ""
    return u"[[%s|%s]]" % (pagename, text) if text else u"[[%s]]" % pagename


@visitor.when(ItemList)
def convert(itemlist, context, trailing_newline):
    context["list_stack"].append("* " if itemlist.tagname == "ul" else "- ")
    converted_list = convert_children(itemlist, context)
    context["list_stack"].pop()
    return converted_list

@visitor.when(Item)
def convert(item, context, trailing_newline):
    item_content = convert_children(item, context)
    list_stack = context["list_stack"]
    return "  "*len(list_stack) + list_stack[-1] + item_content

@visitor.when(Table)
def convert(table, context, trailing_newline):
    # we ignore the actual Table tags, instead convert each Row & Cell individually
    return convert_children(table, context)

@visitor.when(Cell)
def convert(cell, context, trailing_newline):
    marker = "^" if cell.tagname == "th" else "|"
    result = u"%s %s" % (marker, convert_children(cell, context).replace('\n','').strip())
    return result

@visitor.when(Row)
def convert(row, context, trailing_newline):
    return convert_children(row, context) + " |\n"

@visitor.when(PreFormatted)
def convert(pre, context, trailing_newline):
    in_list = len(context["list_stack"]) > 0
    if trailing_newline and not in_list: # in its own paragraph, use a two space indent
        return "  " + convert_code_children(pre, context).replace("\n","\n  ").strip(" ")
    else: # inline in a list or a paragraph body, use <code> tags
        return "<code>" + convert_code_children(pre, context) + "</code>"

@visitor.when(TagNode)
def convert(tag, context, trailing_newline):
    # dict maps mediawiki tag name to tuple of starting, ending dokuwiki tag
    simple_tagitems = {
        "tt" : ("''", "''"),
        "ref" : ("((","))"), # references converted to footnotes
        "code" : ("<code>","</code>"),
        "del": ("<del>", "</del>"),
    }
    if tag.tagname in simple_tagitems:
        pre,post = simple_tagitems[tag.tagname]
        if tag.tagname in ("tt", "code"):
            return pre + convert_code_children(tag, context) + post
        return pre + convert_children(tag, context) + post
    elif tag.tagname == "source":
        # <source> and <syntaxhighlight> (mwlib reads both as 'source'): a DokuWiki code block with the
        # language for highlighting. mwlib drops the 'inline' attribute, so it is always a block (like
        # Pandoc's Markdown output)
        lang = code_languages.dokuwiki_name(re.sub(r"[^a-z0-9_+#-]", "", ((tag.vlist or {}).get("lang") or "").lower()))
        code = convert_code_children(tag, context).strip("\n")
        # MediaWiki shows <nowiki> inside a code block as it is
        code = re.sub(r"<__yamdwe_nowiki>([0-9]+)</__yamdwe_nowiki>", lambda m: context["nowiki_plaintext"][int(m.group(1))], code)
        return "<code%s>\n%s\n</code>\n" % (" " + lang if lang else "", code)
    elif tag._text is not None:
        if tag._text.replace(" ","").replace("/","") == "<br>":
            return "\n" # this is a oneoff hack for one wiki page covered in <br/>
        return tag._text # may not work for non-selfclosing tags
    elif tag.tagname == "gallery":
        # with a lot of cleverness we could use the gallery plugin for this,
        # but this should do. We flag each child image as in the gallery, then
        # deal with the ImageLinks above
        for child in tag.children:
            child.in_gallery = True
    elif tag.tagname == "references":
        print("WARNING: <references> tag has no equivalent in Dokuwiki, ignoring...")

    return convert_children(tag, context)

@visitor.when(Math)
def convert(node, context, trailing_newline):
    """
    <math> for the DokuWiki MathJax plugin (see mathjax.py): $tex$ inline, $$tex$$ for display
    math (':<math>', <math display="block">, or a formula over several lines)
    """
    display = getattr(node, "display", False) or (node.vlist or {}).get("display") == "block" or "\n" in node.math.strip()
    return mathjax.math_text(node.math, display)


@visitor.when(Caption)
def convert(node, context, trailing_newline):
	"""
	Convert table captions to bold paragraph preceeding the table.
	
	Because we ignore the <table> tags when converting to dokuwiki,
	we can get away with simply converting to bold text without
	worrying about it being inside <table> (which <caption> should be)
	in the rendered HTML.
	"""
	return "** %s **\n" % convert_children(node, context)

# catchall for Node, which is the parent class of everything above
@visitor.when(Node)
def convert(node, context, trailing_newline):
    if node.__class__ != Node:
        print("WARNING: Unsupported node type: %s" % (node.__class__))
    return convert_children(node, context)

def convert_internal_link(mw_target, context):
    """
    Convert an internal Mediawiki link, with or without an anchor # in the middle.

    Same as converting a plain pagename, only we want to preserve any #s in the target text.
    Links to other pages get the target namespace prefix; anchor-only links (#section) stay on the current page.
    """
    if "#" in mw_target:
        page,anchor = mw_target.split("#",1)
    else:
        page = mw_target
        anchor = None
    if len(page):
        page = dokuwiki.make_dokuwiki_pagename(page)
        page = context["namespace_prefix"] + context["page_ids"].get(page, page)
        if page and ":" not in page:
            # DokuWiki resolves ids without ':' relative to the current namespace ("auto-relative"),
            # a leading ':' makes them absolute
            page = ":" + page
    if anchor is not None:
        page = page + "#" + dokuwiki.make_dokuwiki_heading_id(anchor)
    return page

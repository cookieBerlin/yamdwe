"""
Inventory of the MediaWiki templates used in the exported pages (--list_templates).

Pandoc drops templates ({{Name|...}}) when converting to Markdown, and mwlib cannot expand them
either. The inventory lists every template with the number of pages and revisions that use it,
and writes a JSON skeleton for --template_replacements with every distinct template call found in
all revisions. Each value is the call itself (so the file changes nothing until it is edited);
replace it with the wanted text, or with "" to remove the call.

Licensed under New BSD License as described in the file LICENSE.
"""
import collections, json, re

import mediawiki_namespaces

TEMPLATE_NAMESPACE = 10
# {{NAME}} and {{NAME:...}} magic words and variables that are not templates
MAGIC_WORDS = {
    "pagename", "pagenamee", "fullpagename", "fullpagenamee", "basepagename", "subpagename", "namespace",
    "talkpagename", "sitename", "server", "servername", "scriptpath", "currentyear", "currentmonth",
    "currentmonthname", "currentday", "currentdayname", "currenttime", "currenttimestamp", "localyear",
    "localmonth", "localday", "localtime", "numberofarticles", "numberofpages", "numberoffiles", "numberofusers",
    "artikelanzahl", "seitenanzahl", "dateianzahl", "revisionid",
    "revisiontimestamp", "revisionuser", "displaytitle", "defaultsort", "defaultsortkey", "lc", "uc", "lcfirst",
    "ucfirst", "urlencode", "anchorencode", "fullurl", "localurl", "canonicalurl", "filepath", "ns", "nse", "int",
    "formatnum", "padleft", "padright", "plural", "grammar", "gender", "tag", "!", "=",
}
SUBST_PREFIXES = ("subst:", "safesubst:", "msgnw:", "msg:", "raw:")
# a single brace, a square or angle bracket: no valid title, MediaWiki shows such a '{{...}}' as text
# (LaTeX in a page: '\\cmd{{\\x{a} \\y}}'); '{{' and '}}' of nested calls are allowed in the name
_INVALID_NAME = re.compile(r"(?<!\{)\{(?!\{)|(?<!\})\}(?!\})|[\[\]<>]")


def invalid_name(name):
    """ True if the name of a call '{{name|...}}' is no valid page title (MediaWiki shows the call as text) """
    return bool(_INVALID_NAME.search(re.sub(r"\{\{.*?\}\}", "", name)))


def template_calls(text):
    """ All template calls '{{...}}' in a MediaWiki text, including nested ones (outermost first) """
    calls = []
    stack = []
    i = 0
    while i < len(text):
        if text.startswith("{{{", i):
            # template parameter {{{x}}} (only inside template definitions), skip it
            end = text.find("}}}", i + 3)
            i = len(text) if end == -1 else end + 3
            continue
        if text.startswith("{{", i):
            stack.append(i)
            i += 2
            continue
        if text.startswith("}}", i) and stack:
            start = stack.pop()
            calls.append((start, text[start:i + 2]))
            i += 2
            continue
        i += 1
    return [call for start, call in sorted(calls)]


def template_name(call, namespace_map=None):
    """ Normalized template name of a call like '{{ vorlage:info box |x=1}}' -> 'Info box', None if no template """
    inner = call[2:-2].strip()
    if not inner or inner.startswith("#"):
        return None  # parser function like {{#if:...}}
    name = re.split(r"[|\n]", inner, 1)[0].strip()
    if invalid_name(name):
        return None
    lower = name.lower()
    for prefix in SUBST_PREFIXES:
        if lower.startswith(prefix):
            if prefix == "msgnw:":
                return None  # the template source as text, kept by the Markdown converter
            name = name[len(prefix):].strip()
            lower = name.lower()
    head = lower.split(":", 1)[0].strip()
    if head in MAGIC_WORDS:
        return None
    namespace_map = namespace_map or mediawiki_namespaces.NamespaceMap()
    number, rest = namespace_map.split(name)
    if number == TEMPLATE_NAMESPACE:
        name = rest
    elif number != 0 or name.startswith(":"):
        return None  # transclusion of a page in another namespace
    name = re.sub(r"[ _]+", " ", name).strip()
    if not name:
        return None
    return name[0].upper() + name[1:]


def inventory(pages, namespace_map=None):
    """
    Returns (summary, calls): summary is a list of (name, pages using it in their current revision,
    revisions using it), sorted by use; calls maps every distinct call text to itself.
    """
    pages_using = collections.Counter()
    revisions_using = collections.Counter()
    calls = {}
    for page in pages:
        revisions = [r for r in page.get("revisions", []) if "*" in r]
        for index, revision in enumerate(revisions):
            names_here = set()
            for call in template_calls(revision["*"]):
                name = template_name(call, namespace_map)
                if name:
                    names_here.add(name)
                    calls.setdefault(call, call)
            for name in names_here:
                revisions_using[name] += 1
                if index == 0:  # revisions are newest first
                    pages_using[name] += 1
    summary = sorted(((name, pages_using[name], revisions_using[name]) for name in revisions_using),
                     key=lambda entry: (-entry[1], -entry[2], entry[0]))
    return summary, dict(sorted(calls.items()))


def write_inventory(pages, path, namespace_map=None):
    """ Print the summary and write the JSON skeleton for --template_replacements to path """
    summary, calls = inventory(pages, namespace_map)
    print("%-40s %8s %10s" % ("Template", "pages", "revisions"))
    for name, page_count, revision_count in summary:
        print("%-40s %8d %10d" % (name, page_count, revision_count))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(calls, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("Found %d templates in %d distinct calls, wrote %s (use it with --template_replacements after editing)." % (len(summary), len(calls), path))
    return summary, calls

"""
MediaWiki's count magic words ('{{NUMBEROFARTICLES}}') for the DokuWiki numberof plugin
(https://www.dokuwiki.org/plugin:numberof, https://github.com/dryoo/numberof).

The plugin shows the number of pages ('{{NUMBEROFPAGES>ns}}') or media files ('{{NUMBEROFMEDIAS>ns}}')
in a namespace and all its sub-namespaces. With --namespace intern, the words count what was exported
under 'intern:'. The numbers differ from MediaWiki's: NUMBEROFARTICLES only counts content pages with
a link, the plugin counts every page (also user, template, talk and redirect pages).

Pandoc and mwlib drop the magic words, so a call is replaced by a placeholder before the conversion
and the placeholder by the plugin syntax after it. Without the plugin the words are dropped, together
with bold or italic quotes that would be left empty ("'''{{NUMBEROFARTICLES}}'''" would become '****').
"""
import re

import mdcontent

# --numberof: 'yes' writes the plugin syntax, 'no' drops the words, 'auto' does what the target allows
MODES = ("auto", "yes", "no")

# magic word -> what the plugin counts (English, case-sensitive like in MediaWiki, and the German aliases);
# an optional ':R' (raw number without thousands separators) is ignored, the plugin never adds separators
WORDS = {
    "NUMBEROFARTICLES": "PAGES", "ARTIKELANZAHL": "PAGES",
    "NUMBEROFPAGES": "PAGES", "SEITENANZAHL": "PAGES",
    "NUMBEROFFILES": "MEDIAS", "DATEIANZAHL": "MEDIAS",
}
_WORD = r"\{\{[ \t]*(%s)[ \t]*(?:[:|][ \t]*R[ \t]*)?\}\}" % "|".join(WORDS)
_CALL = re.compile(_WORD)
# a word that is all the text of bold and/or italic quotes
_QUOTED_CALL = re.compile(r"('{2,5})%s\1(?!')" % _WORD)
_PLACEHOLDER = re.compile(r"YAMDWENUMBEROF(\d+)X")


def placeholder(index):
    return "YAMDWENUMBEROF%dX" % index


def rewrite(text, namespace=None, plugin=True):
    """
    Replace the count magic words outside of nowiki, pre, code and comments. With the plugin, each becomes a
    placeholder; returns (text, [plugin syntax for each placeholder]). Without it, the words are dropped.
    namespace: the namespace the pages are exported to ('intern'), counted by the plugin; None counts the whole wiki.
    """
    calls = []

    def call(match):
        calls.append("{{NUMBEROF%s%s}}" % (WORDS[match.group(1)], ">" + namespace if namespace else ""))
        return placeholder(len(calls) - 1)

    def replace(part):
        if plugin:
            return _CALL.sub(call, part)
        return _CALL.sub("", _QUOTED_CALL.sub("", part))

    return mdcontent.outside_verbatim(text, replace), calls


def restore(text, calls):
    """ The placeholders of rewrite() -> the plugin syntax """
    return _PLACEHOLDER.sub(lambda m: calls[int(m.group(1))], text) if calls else text

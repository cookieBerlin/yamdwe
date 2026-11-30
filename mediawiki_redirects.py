"""
MediaWiki redirect pages ("#REDIRECT [[Target]]") in any wiki language.

A MediaWiki page is a redirect if its text starts with a redirect magic word, then optionally ':',
then a link: "#REDIRECT [[Target]]", "#redirect:[[Target#Section]]", German "#WEITERLEITUNG [[Ziel]]".
The magic word is case-insensitive, and text after the link (categories, templates) does not
matter. English "#REDIRECT" works in every wiki language, the localized words are read from the
API (siteinfo magicwords); an XML dump does not contain them, so a few common ones are built in
and more can be given with --redirect_words.

Redirects are written for the DokuWiki pageredirect plugin (https://www.dokuwiki.org/plugin:pageredirect),
or as a short page with a link to the target.

Licensed under New BSD License as described in the file LICENSE.
"""
import re

# Redirect magic words of some common wiki languages (MediaWiki languages/messages/Messages*.php)
DEFAULT_WORDS = [
    "#REDIRECT",                                # English, works in every wiki language
    "#WEITERLEITUNG",                           # German
    "#REDIRECTION",                             # French
    "#REDIRECCIÓN", "#REDIRECCION",             # Spanish
    "#RINVIA", "#RINVIO",                       # Italian
    "#DOORVERWIJZING",                          # Dutch
    "#OHJAUS", "#UUDELLEENOHJAUS",              # Finnish
]

# --redirects: 'plugin' writes the pageredirect syntax, 'link' a page with a link to the target,
# 'skip' does not export pages whose current revision is a redirect
MODES = ("plugin", "link", "skip")

# the page text of a redirect written as a link (converted like normal page text); the label keeps
# links to special pages, which become plain text, readable
MOVED_TEXT = "This page has moved to [[:%(target)s|%(target)s]]."


def normalize_word(word):
    """ '#Umleitung' and 'Umleitung' -> '#UMLEITUNG' (redirect words always start with '#') """
    word = word.strip()
    return ("#" + word.lstrip("#")).upper() if word.lstrip("#") else ""


class RedirectWords(object):
    def __init__(self, words=()):
        """ words: redirect magic words in addition to DEFAULT_WORDS, e.g. ['#UMLEITUNG'] """
        self.words = sorted(set(w for w in map(normalize_word, list(DEFAULT_WORDS) + list(words)) if w),
                            key=lambda w: (-len(w), w))
        # MediaWiki: the word at the start (after whitespace), then  \s*:?\s*\[\[target(|label)?\]\]
        self.pattern = re.compile(r"\s*(?:%s)\s*:?\s*\[\[([^\[\]|]*)(?:\|[^\[\]]*)?\]\]" % "|".join(map(re.escape, self.words)),
                                  re.IGNORECASE)

    def target(self, text):
        """ Target of a redirect text ('Main Page', 'About us#Contact', ':Category:Old'), None if it is no redirect """
        match = self.pattern.match(text)
        if not match:
            return None
        target = match.group(1).strip()
        # a target without page name ('#Section' only) is not a valid redirect in MediaWiki
        return target if target.lstrip(":").partition("#")[0].strip() else None


def words_from_api(query):
    """ Redirect words from the 'query' part of an API siteinfo response with siprop=magicwords """
    for magicword in query.get("magicwords", []):
        if magicword.get("name") == "redirect":
            return list(magicword.get("aliases", []))
    return []

"""
Links to MediaWiki special pages ('[[Spezial:Letzte Änderungen]]') as links to their DokuWiki counterparts.

DokuWiki has no special pages, but actions on a page: '[[intern:start?do=recent|label]]' (DokuWiki
internal links take URL parameters after '?'). 'do=recent' and 'do=index' only show the namespace of
the page they are called on, so with --namespace intern they show what was exported.

Special pages without a counterpart (Contributions, Randompage, Statistics, Export ...) stay plain text
with a warning. --special_page NAME=TARGET adds names or changes targets, --special_pages text turns
the links off.

Licensed under New BSD License as described in the file LICENSE.
"""
import urllib.parse

# --special_pages: 'link' writes links to the DokuWiki counterparts, 'text' keeps only the label (as before)
MODES = ("link", "text")

# DokuWiki action per canonical special page name; '{start}' is the start page of the target namespace,
# '{media}' the media namespace, '{categories}' the category namespace, '{page}' the
# page given after '/', '{query}' the URL-encoded text after '/'
ACTIONS = {
    "recentchanges": "{start}?do=recent",
    "allpages": "{start}?do=index",
    "prefixindex": "{start}?do=index",
    "watchlist": "{start}?do=subscribe",
    "search": "{start}?do=search&q={query}",
    "upload": "{start}?do=media&ns={media}",
    "listfiles": "{start}?do=media&ns={media}",
    "newimages": "{start}?do=media&ns={media}",
    "whatlinkshere": "{page}?do=backlink",
    "userlogin": "{start}?do=login",
    "userlogout": "{start}?do=logout",
    "createaccount": "{start}?do=register",
    "preferences": "{start}?do=profile",
    "categories": "{start}?do=index&idx={categories}",
}

# other names for the canonical ones (old English names and German aliases, compared without case,
# '_' = ' ')
ALIASES = {
    "recent changes": "recentchanges", "letzte änderungen": "recentchanges",
    "all pages": "allpages", "alle seiten": "allpages",
    "präfixindex": "prefixindex", "prefix index": "prefixindex",
    "beobachtungsliste": "watchlist",
    "suche": "search",
    "hochladen": "upload", "dateien": "listfiles", "imagelist": "listfiles", "file list": "listfiles",
    "neue dateien": "newimages", "new files": "newimages",
    "linkliste": "whatlinkshere", "verweisliste": "whatlinkshere",
    "anmelden": "userlogin", "abmelden": "userlogout",
    "benutzerkonto anlegen": "createaccount", "einstellungen": "preferences",
    "kategorien": "categories",
}


def _key(name):
    return " ".join(name.replace("_", " ").split()).lower()


class SpecialPages(object):
    """ DokuWiki link targets for special page links """

    def __init__(self, start, media, categories, page_id, extra=None):
        """
        start: id of the start page of the target namespace ('intern:start'), the page the actions are called on
        media: media namespace ('intern:file'); categories: category namespace ('intern:kategorie')
        page_id(title): DokuWiki id of a MediaWiki page title (for 'Whatlinkshere/Title')
        extra: {special page name: DokuWiki target} from --special_page; an empty target keeps the link as text
        """
        self.values = {"start": start, "media": media, "categories": categories}
        self.page_id = page_id
        self.extra = {_key(name): target for name, target in (extra or {}).items()}

    def target(self, name):
        """ 'Letzte_Änderungen' -> 'intern:start?do=recent', 'Linkliste/Über uns' -> 'intern:ueber_uns?do=backlink', None without a counterpart """
        special, _, subpage = name.partition("/")
        key = _key(special)
        if key in self.extra:
            return self.extra[key] or None
        action = ACTIONS.get(ALIASES.get(key, key))
        if action is None or ("{page}" in action and not subpage.strip()):
            return None
        return action.format(page=self.page_id(subpage) if subpage.strip() else "",
                             query=urllib.parse.quote(subpage.strip(), safe=""), **self.values)


def parse_mappings(values):
    """ ['Contributions=intern:start?do=recent', 'Export='] -> {name: target}; RuntimeError without '=' """
    result = {}
    for value in values or []:
        name, sep, target = value.partition("=")
        if not sep or not name.strip():
            raise RuntimeError("--special_page needs NAME=TARGET, got '%s'" % value)
        result[name.strip()] = target.strip()
    return result

"""
MediaWiki namespaces in any wiki language.

A MediaWiki stores pages with a namespace prefix in their title ("User:Alice") and links use
the same prefixes ("[[File:Logo.png]]", "[[Category:Test]]"). In wikis that are not in English
the prefixes are localized ("Benutzer:Alice", "[[Datei:Logo.png]]", "[[Catégorie:Test]]"),
and every namespace can also have aliases ("Bild" for "Datei" in German wikis, "Image" for
"File" in every wiki).

NamespaceMap knows, per namespace number, the canonical English name, the localized name and
the aliases. It is built from the MediaWiki API (siteinfo namespaces + namespacealiases) or from
an XML dump (<siteinfo><namespaces>, localized names only, no aliases).

Licensed under New BSD License as described in the file LICENSE.
"""
import re

# canonical (English) names of the MediaWiki core namespaces
CANONICAL = {
    -2: "Media", -1: "Special", 0: "",
    1: "Talk", 2: "User", 3: "User talk", 4: "Project", 5: "Project talk",
    6: "File", 7: "File talk", 8: "MediaWiki", 9: "MediaWiki talk",
    10: "Template", 11: "Template talk", 12: "Help", 13: "Help talk",
    14: "Category", 15: "Category talk",
}
# aliases every MediaWiki knows (Image: was renamed to File: in MediaWiki 1.14)
CORE_ALIASES = {"Image": 6, "Image talk": 7}

MEDIA = -2
SPECIAL = -1
FILE = 6
CATEGORY = 14
# namespaces whose localized link prefixes are rewritten to the canonical ones before conversion,
# because Pandoc and mwlib only know the English prefixes
LINK_NAMESPACES = (MEDIA, FILE, CATEGORY)

NAMES_MODES = ("localized", "canonical")
# the parser functions {{ns:...}} and {{nse:...}} (namespace name of a number or name)
_NS_CALL = re.compile(r"\{\{[ \t]*(nse?)[ \t]*:([^{}|]*)\}\}", re.IGNORECASE)


def _key(name):
    """ Namespace names are case-insensitive, and spaces and underscores are the same """
    return re.sub(r"[ _]+", " ", name.strip()).lower()


class NamespaceMap(object):
    def __init__(self, localized=None, canonical=None, aliases=None):
        """
        localized: {number: localized name}, e.g. {6: "Datei"}
        canonical: {number: canonical name} for namespaces outside the core table (extensions)
        aliases:   {alias: number}, e.g. {"Bild": 6}
        """
        self.canonical = dict(CANONICAL)
        self.canonical.update(canonical or {})
        self.localized = dict(self.canonical)
        self.localized.update({k: v for k, v in (localized or {}).items() if v or k == 0})
        self.lookup = {}
        for number, name in list(self.canonical.items()) + list(self.localized.items()):
            if name:
                self.lookup[_key(name)] = number
        for alias, number in list(CORE_ALIASES.items()) + list((aliases or {}).items()):
            if alias:
                self.lookup.setdefault(_key(alias), number)

    @classmethod
    def from_api(cls, query):
        """ From the 'query' part of an API siteinfo response with siprop=namespaces|namespacealiases """
        localized, canonical = {}, {}
        for ns in query.get("namespaces", {}).values():
            number = int(ns["id"])
            localized[number] = ns.get("*", "")
            if ns.get("canonical"):
                canonical[number] = ns["canonical"]
        aliases = {a["*"]: int(a["id"]) for a in query.get("namespacealiases", [])}
        return cls(localized, canonical, aliases)

    @classmethod
    def from_dump(cls, namespaces):
        """ From the {number: localized name} of an XML dump's <siteinfo><namespaces> """
        return cls(namespaces)

    def number(self, prefix):
        """ Namespace number of a prefix like 'Datei', 'image' or 'Benutzer_Diskussion', None if unknown """
        return self.lookup.get(_key(prefix))

    def evaluate_ns(self, text):
        """
        '{{ns:3}}', '{{ns:User talk}}' -> the localized namespace name ('Benutzer Diskussion'), '{{nse:3}}' with '_'
        for spaces, like MediaWiki. Pandoc drops the calls ('[[{{ns:3}}:Alice]]' stayed as text). Unknown names stay.
        """
        def name(match):
            key = match.group(2).strip()
            number = int(key) if re.fullmatch(r"-?[0-9]+", key) else self.number(key)
            if number is None or number not in self.localized:
                return match.group(0)
            result = self.localized[number]
            return result.replace(" ", "_") if match.group(1).lower() == "nse" else result.replace("_", " ")
        return _NS_CALL.sub(name, text)

    def split(self, title):
        """ 'Benutzer:Alice' -> (2, 'Alice'); 'Projects:Foo' (no namespace) -> (0, 'Projects:Foo') """
        prefix, sep, rest = title.partition(":")
        if sep:
            number = self.number(prefix)
            if number is not None and number != 0:
                return number, rest
        return 0, title

    def link_mappings(self):
        """
        {localized name or alias: canonical name} for the file, media and category namespaces, used to
        rewrite link prefixes before conversion (e.g. {"Datei": "File", "Bild": "File", "Kategorie": "Category"})
        """
        result = {}
        for name, number in self.lookup.items():
            if number in LINK_NAMESPACES and name != _key(self.canonical[number]):
                result[name] = self.canonical[number]  # lowercase; the link mapping is case-insensitive
        return result

    def title(self, title, mode="localized"):
        """
        Title with its namespace prefix in the wanted form: 'localized' ('Benutzer:Alice', also for aliases)
        or 'canonical' ('User:Alice'). File and media titles always use the canonical 'File', because
        yamdwe stores all media in the 'file' namespace. Titles without a namespace are unchanged.
        """
        if mode not in NAMES_MODES:
            raise RuntimeError("Unknown namespace names mode '%s' (supported: %s)" % (mode, ", ".join(NAMES_MODES)))
        number, rest = self.split(title)
        if number == 0:
            return title
        if number in (FILE, MEDIA) or mode == "canonical":
            name = self.canonical.get(number) or self.localized.get(number)
        else:
            name = self.localized.get(number) or self.canonical.get(number)
        return "%s:%s" % (name, rest)

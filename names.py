"""
Name munging functions used by both yamdwe.py and yamdwe_users.py

Page ids, media ids and user names must be cleaned exactly like Dokuwiki does it,
otherwise links in the converted pages do not match the page file names.
This is a port of cleanID() and utf8_encodeFN() from inc/pageutils.php and of
cleanUser() from lib/plugins/authplain/auth.php.

The character tables (accents, romanization, special characters) are read at runtime
from the target Dokuwiki installation (inc/Utf8/tables/), so they always match the
installed Dokuwiki version. The settings deaccent, sepchar, useslash and fnencode are
read from its conf/ directory.

Copyright (C) 2014 Angus Gratton
Licensed under New BSD License as described in the file LICENSE.
"""
import os.path, re, unicodedata, urllib.parse

# Dokuwiki defaults (conf/dokuwiki.php)
DEFAULT_SETTINGS = {"deaccent": 1, "sepchar": "_", "useslash": 0, "fnencode": "url"}

TABLES_SUBDIR = os.path.join("inc", "Utf8", "tables")
CONF_FILES = ("dokuwiki.php", "local.php", "local.protected.php")


class DokuwikiNames(object):
    """ Dokuwiki's id cleaning rules for one set of settings and character tables """

    def __init__(self, tables_dir, deaccent=1, sepchar="_", useslash=0, fnencode="url"):
        if int(deaccent) not in (0, 1, 2):
            raise RuntimeError("Invalid deaccent setting '%s' (expected 0, 1 or 2)" % deaccent)
        if fnencode not in ("url", "utf-8", "safe"):
            raise RuntimeError("Invalid fnencode setting '%s'" % fnencode)
        self.deaccent = int(deaccent)
        self.sepchar = sepchar
        self.useslash = bool(int(useslash))
        self.fnencode = fnencode
        self.lower_accents = _strtr_function(read_php_string_table(os.path.join(tables_dir, "loweraccents.php")))
        self.romanization = _strtr_function(read_php_string_table(os.path.join(tables_dir, "romanization.php")))
        specials = read_php_codepoint_table(os.path.join(tables_dir, "specials.php"))
        # Clean::stripspecials(): control chars 0x00-0x19, the '*' passed as $additional, and the specials table
        self.specials_re = re.compile("[*\x00-\x19" + "".join(re.escape(c) for c in specials) + "]")
        self.sepchar_re = re.compile(re.escape(sepchar) + "+")

    def clean_id(self, raw_id, preserve_case=False):
        """ cleanID() from inc/pageutils.php (preserve_case skips the lowercasing, used for heading anchors) """
        result = raw_id.strip(" \t\n\r\0\x0b")  # PHP trim()
        if not preserve_case:
            # PhpString::strtolower(): mb_strtolower() followed by Normalizer::normalize() (NFC)
            result = unicodedata.normalize("NFC", result.lower())
        if self.useslash:
            result = result.replace(";", ":").replace("/", ":")
        else:
            result = result.replace(";", ":").replace("/", self.sepchar)
        if self.deaccent == 2:
            result = self.romanization(result)
        if self.deaccent:
            result = self.lower_accents(result)
        result = self.specials_re.sub(self.sepchar, result)
        result = self.sepchar_re.sub(self.sepchar, result)
        result = re.sub(r":+", ":", result)
        result = result.strip(":._-")
        result = re.sub(r":[:._\-]+", ":", result)
        result = re.sub(r"[:._\-]+:", ":", result)
        return result

    def clean_user(self, name):
        """ cleanUser() from lib/plugins/authplain/auth.php """
        for c in (":", "/", ";"):
            name = name.replace(c, self.sepchar)
        return self.clean_id(name)

    def encode_fn(self, path):
        """ utf8_encodeFN() from inc/pageutils.php: file name on disk for an id path (':' already replaced by '/') """
        if self.fnencode == "utf-8":
            return path
        if re.fullmatch(r"[a-zA-Z0-9/_\-.%]+", path):
            return path
        if self.fnencode == "safe":
            raise RuntimeError("Dokuwiki setting fnencode='safe' is not supported for non-ASCII page names ('%s')" % path)
        # PHP urlencode(): everything except letters, digits and -_. is %-encoded, spaces become '+'
        return urllib.parse.quote_plus(path, safe="").replace("~", "%7E").replace("%2F", "/")


def read_dokuwiki_settings(root, defaults=DEFAULT_SETTINGS):
    """
    Read Dokuwiki settings from conf/dokuwiki.php, conf/local.php and conf/local.protected.php.
    Only the keys of 'defaults' are read (default: deaccent, sepchar, useslash and fnencode).
    """
    settings = dict(defaults)
    pattern = re.compile(r"^\s*\$conf\[['\"](\w+)['\"]\]\s*=\s*(.+?)\s*;", re.MULTILINE)
    for name in CONF_FILES:
        path = os.path.join(root, "conf", name)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as f:
            for key, value in pattern.findall(_strip_php_comments(f.read())):
                if key in settings:
                    settings[key] = _php_scalar(value)
    return settings


def configure(names):
    """ Set the DokuwikiNames instance used by the module level functions """
    global _current
    _current = names


def configure_from_dokuwiki(root, deaccent=None):
    """
    Configure name cleaning from a Dokuwiki installation (tables from inc/, settings from conf/).
    deaccent overrides the setting from the Dokuwiki configuration if given.
    """
    tables_dir = os.path.join(root, TABLES_SUBDIR)
    if not os.path.isfile(os.path.join(tables_dir, "specials.php")):
        raise RuntimeError("Dokuwiki character tables not found in '%s'. yamdwe needs a Dokuwiki release that has inc/Utf8/tables/ (2020 or newer)." % tables_dir)
    settings = read_dokuwiki_settings(root)
    if deaccent is not None:
        settings["deaccent"] = deaccent
    names = DokuwikiNames(tables_dir, **settings)
    configure(names)
    return names


def current():
    if _current is None:
        raise RuntimeError("Name cleaning is not configured, call names.configure_from_dokuwiki() first")
    return _current


def clean_id(name, preserve_case=False):
    """ Return a Dokuwiki-compliant id, cleaned like Dokuwiki's cleanID() """
    return current().clean_id(name, preserve_case)


def clean_user(name):
    """ Return a Dokuwiki-authplain-compliant user name, cleaned like Dokuwiki's cleanUser() """
    return current().clean_user(name)


def encode_fn(path):
    """ Return the file name Dokuwiki uses on disk for an id path """
    return current().encode_fn(path)


_current = None


# --- Reading Dokuwiki's PHP table files ---

def read_php_string_table(path):
    """ Read a PHP file returning an array of 'from' => 'to' string pairs """
    with open(path, encoding="utf-8") as f:
        text = _strip_php_comments(f.read())
    pair = re.compile(r"'((?:[^'\\]|\\.)*)'\s*=>\s*'((?:[^'\\]|\\.)*)'", re.DOTALL)
    return {_php_unquote(k): _php_unquote(v) for k, v in pair.findall(text)}


def read_php_codepoint_table(path):
    """
    Read a PHP file returning an array of code points (specials.php) and return the characters.
    Like Unicode::toUtf8() (non-strict), the BOM, surrogates and values above 0x10FFFF are skipped.
    """
    with open(path, encoding="utf-8") as f:
        text = _strip_php_comments(f.read())
    body = text[text.index("return"):]
    chars = []
    for token in re.findall(r"\b(0x[0-9a-fA-F]+|\d+)\b", body):
        cp = int(token, 0)
        if cp == 0xFEFF or 0xD800 <= cp <= 0xDFFF or cp > 0x10FFFF:
            continue
        chars.append(chr(cp))
    return chars


def _strip_php_comments(text):
    """ Remove // and # line comments and /* */ block comments outside of quoted strings """
    out = []
    i, n = 0, len(text)
    quote = None
    while i < n:
        c = text[i]
        if quote:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == quote:
                quote = None
            i += 1
        elif c in "'\"":
            quote = c
            out.append(c)
            i += 1
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
        elif text.startswith("//", i) or (c == "#" and not text.startswith("#[", i)):
            end = text.find("\n", i)
            i = n if end == -1 else end
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _php_unquote(s):
    """ Unescape a PHP single-quoted string body """
    return re.sub(r"\\([\\'])", r"\1", s)


def _php_scalar(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return _php_unquote(value[1:-1])
    try:
        return int(value)
    except ValueError:
        return value


def _strtr_function(table):
    """ Return a function behaving like PHP strtr($string, $table): longest match first, no re-scanning """
    if not table:
        return lambda s: s
    keys = sorted(table, key=len, reverse=True)
    pattern = re.compile("|".join(re.escape(k) for k in keys))
    return lambda s: pattern.sub(lambda m: table[m.group(0)], s)

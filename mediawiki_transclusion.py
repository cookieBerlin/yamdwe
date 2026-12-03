"""
MediaWiki templates in the Markdown output (--templates).

Pandoc drops template calls ({{Name|a|key=b}}). With the template pages from an XML dump, yamdwe
can do better:

- "templater": a call that stands on its own line(s) becomes a call of the Dokuwiki templater
  plugin (https://www.dokuwiki.org/plugin:templater), '{{template>:ns:vorlage:name|1=a|key=b}}',
  and the template page is exported as a templater template ('{{{key|default}}}' -> '@key|default@').
  The plugin is a block and does not work in table cells, so calls inside a line of text, in list
  items or in tables are written out (expanded) like MediaWiki would show them.
- "expand": every call is written out, no plugin is needed. The pages are no longer templates.
- "drop": the calls are dropped (Pandoc's behavior).

Writing out a call uses the template text of the time of the revision (the template revision that
was current then, or the oldest one), with its parameters filled in, '<noinclude>' parts removed and
'<includeonly>'/'<onlyinclude>' applied, and templates inside it written out too. Parser functions
are not evaluated, except '{{#if:test|then|else}}' (when the test has no unfilled parameter) and
{{PAGENAME}}/{{FULLPAGENAME}} (the page that is converted); Pandoc drops the others. Calls of templates
without a template page are kept as text (--missing_templates).

Licensed under New BSD License as described in the file LICENSE.
"""
import bisect, os, re

import mediawiki_namespaces, mediawiki_templates

MODES = ("auto", "templater", "expand", "drop")
# --missing_templates: a call of a template without a template page is kept as text (MediaWiki shows a red link
# 'Vorlage:Name' there, so readers see that something is missing) or dropped (Pandoc's behavior)
MISSING_MODES = ("text", "drop")
TEMPLATE_NAMESPACE = 10
# nesting limit when writing out templates (MediaWiki stops at 40, real templates need a few levels)
MAX_DEPTH = 20

# text in which MediaWiki does not expand templates; comments are removed
_VERBATIM = re.compile(r"<!--.*?(?:-->|\Z)|<(nowiki|pre|source|syntaxhighlight|math|chem|ce)\b[^>]*?(?:/>|>.*?(?:</\1\s*>|\Z))",
                       re.IGNORECASE | re.DOTALL)
_NOINCLUDE = re.compile(r"<noinclude\s*>.*?(?:</noinclude\s*>|\Z)", re.IGNORECASE | re.DOTALL)
_ONLYINCLUDE = re.compile(r"<onlyinclude\s*>(.*?)(?:</onlyinclude\s*>|\Z)", re.IGNORECASE | re.DOTALL)
# a template parameter '{{{key}}}' or '{{{key|default}}}'; the default may contain template calls (two levels deep)
_PARAMETER = re.compile(r"\{\{\{([^{}|]*)(?:\|((?:[^{}]|\{\{(?:[^{}]|\{\{[^{}]*\}\})*\}\})*))?\}\}\}")
_INCLUDEONLY = re.compile(r"<includeonly\s*>.*?(?:</includeonly\s*>|\Z)", re.IGNORECASE | re.DOTALL)
_INCLUDE_TAGS = re.compile(r"</?(?:includeonly|onlyinclude|noinclude)\s*/?>", re.IGNORECASE)


def plugin_installed(rootpath):
    """ Has the Dokuwiki installation the templater plugin? """
    return os.path.isfile(os.path.join(rootpath, "lib", "plugins", "templater", "syntax.php"))


def _normalize(name):
    return re.sub(r"[ _]+", " ", name).strip()


class TemplateSource(object):
    """ The revisions of the template pages (and other pages that can be transcluded) of the source wiki """

    def __init__(self, pages, namespace_map=None):
        """ pages: page dicts like mediawiki_dump.DumpImporter returns them (revisions newest first) """
        self.namespace_map = namespace_map or mediawiki_namespaces.NamespaceMap()
        self._pages = {}
        for page in pages:
            versions = sorted((r["timestamp"], r["*"]) for r in page.get("revisions", []) if "*" in r and "texthidden" not in r)
            if versions:
                self._pages[self._key(page["title"])] = (page["title"], [v[0] for v in versions], [v[1] for v in versions])

    def _key(self, title):
        number, rest = self.namespace_map.split(_normalize(title))
        return number, _normalize(rest)

    def title(self, name):
        """
        Title of the page a call '{{name}}' transcludes, None if the dump has no such page:
        'Box' -> 'Vorlage:Box', ':Main page' -> 'Main page', 'Benutzer:Alice/Sig' -> 'Benutzer:Alice/Sig'.
        The first letter is tried as written and in upper case (MediaWiki's usual first-letter rule).
        """
        name = _normalize(name)
        if name.startswith(":"):
            number, rest = 0, _normalize(name[1:])
        else:
            number, rest = self.namespace_map.split(name)
            if number == 0:
                number = TEMPLATE_NAMESPACE
        for candidate in (rest, rest[:1].upper() + rest[1:]):
            if (number, candidate) in self._pages:
                return self._pages[(number, candidate)][0]
        return None

    def text(self, title, timestamp):
        """ Text of the page at an ISO timestamp: the revision current then, or the oldest one """
        _, times, texts = self._pages[self._key(title)]
        index = bisect.bisect_right(times, timestamp) - 1
        return texts[max(index, 0)]


def split_call(call):
    """ '{{Name|a|key = b|[[x|y]]}}' -> ('Name', [('1', 'a'), ('key', 'b'), ('2', '[[x|y]]')]) """
    parts = _split_top_level(call[2:-2])
    name = parts[0].strip()
    lower = name.lower()
    for prefix in mediawiki_templates.SUBST_PREFIXES:
        if lower.startswith(prefix):
            name = name[len(prefix):].strip()
            lower = name.lower()
    args = []
    position = 0
    for part in parts[1:]:
        key, sep, value = part.partition("=")
        if sep and key.strip() and not re.search(r"[\[\]{}<>]", key):
            args.append((key.strip(), value.strip()))  # named parameters are trimmed, positional ones are not
        else:
            position += 1
            args.append((str(position), part))
    return name, args


def _split_top_level(text):
    """ Split at '|' that are not inside [[...]], {{...}} or {{{...}}} """
    parts, start, depth, i = [], 0, 0, 0
    while i < len(text):
        pair = text[i:i + 2]
        if pair in ("[[", "{{"):
            depth, i = depth + 1, i + 2
        elif pair in ("]]", "}}") and depth:
            depth, i = depth - 1, i + 2
        elif text[i] == "|" and not depth:
            parts.append(text[start:i])
            start = i = i + 1
        else:
            i += 1
    return parts + [text[start:]]


def outer_calls(text):
    """ [(start, end)] of the outermost template calls '{{...}}' (not '{{{param}}}') in a text """
    result = []
    for start, call in _calls_with_positions(text):
        if not result or start >= result[-1][1]:
            result.append((start, start + len(call)))
    return result


def _calls_with_positions(text):
    calls, stack, i = [], [], 0
    while i < len(text):
        if text.startswith("{{{", i) and not text.startswith("{{{{", i):
            stack.append(-1)  # a parameter, its '}}}' is not a call end
            i += 3
        elif text.startswith("{{", i):
            stack.append(i)
            i += 2
        elif text.startswith("}}}", i) and stack and stack[-1] == -1:
            stack.pop()
            i += 3
        elif text.startswith("}}", i) and stack:
            start = stack.pop()
            if start >= 0:
                calls.append((start, text[start:i + 2]))
            i += 2
        else:
            i += 1
    return sorted(calls)


def template_body(text):
    """ The part of a template page that is transcluded: without <noinclude>, only <onlyinclude> if there is one """
    only = _ONLYINCLUDE.findall(text)
    if only:
        return "".join(only)
    return _INCLUDE_TAGS.sub("", _NOINCLUDE.sub("", text))


def template_view(text):
    """
    A template page as MediaWiki shows it when it is not used as a template: <noinclude> content shown,
    <includeonly> content hidden, parameters as text ('{{{1}}}' in <nowiki>)
    """
    text = _INCLUDEONLY.sub("", text)
    text = _INCLUDE_TAGS.sub("", text)
    return _PARAMETER.sub(lambda m: "<nowiki>%s</nowiki>" % m.group(0), text)


def fill_parameters(body, args):
    """ '{{{1}}}', '{{{key|default}}}' -> the argument, or the default; without both the parameter stays as it is """
    values = dict(args)
    for _ in range(MAX_DEPTH):  # defaults can be parameters again: {{{a|{{{b|x}}}}}}
        changed = _PARAMETER.sub(lambda m: values.get(m.group(1).strip(), m.group(0) if m.group(2) is None else m.group(2)), body)
        if changed == body:
            break
        body = changed
    return body


class Expander(object):
    """ Rewrites the template calls of one revision's MediaWiki text before the Markdown conversion """

    def __init__(self, source, mode, templater_id=None, convert_value=None, keep_missing=False):
        """
        source: TemplateSource
        mode: "templater" or "expand" (see MODES)
        templater_id(title): Dokuwiki id of an exported template page for '{{template>...}}', None if the page is not exported
        convert_value(text): Markdown for an argument value of a templater call (one line), None if it cannot be passed
        keep_missing: keep calls of templates without a template page as text ('<nowiki>{{Name|a}}</nowiki>'), else Pandoc drops them
        """
        self.source = source
        self.mode = mode
        self.templater_id = templater_id or (lambda title: None)
        self.convert_value = convert_value or (lambda text: text)
        self.keep_missing = keep_missing

    def rewrite(self, text, timestamp, title=None):
        """
        Returns (text, templater calls, written out, missing): templater calls is a list of '{{template>...}}'
        lines, each in the text as the placeholder templater_placeholder(i); written out and missing are the
        sets of template names written out and without a page in the dump.
        title: the MediaWiki title of the page, for {{PAGENAME}} and {{FULLPAGENAME}}; None leaves them (a templater
        template, where they would name the page that calls it)
        """
        result = {"calls": [], "expanded": set(), "missing": set(), "title": title}
        text = self._rewrite(text, timestamp, result, 0, self.mode == "templater")
        return text, result["calls"], result["expanded"], result["missing"]

    def _rewrite(self, text, timestamp, result, depth, templater):
        hidden = []

        def hide(match):
            if match.group(0).startswith("<!--"):
                return ""
            hidden.append(match.group(0))
            return "\0%d\0" % (len(hidden) - 1)

        text = _VERBATIM.sub(hide, text)
        output, pos = [], 0
        for start, end in outer_calls(text):
            output.append(text[pos:start])
            output.append(self._call(text, start, end, timestamp, result, depth, templater))
            pos = end
        output.append(text[pos:])
        return re.sub("\0([0-9]+)\0", lambda m: hidden[int(m.group(1))], "".join(output))

    def _call(self, text, start, end, timestamp, result, depth, templater):
        call = text[start:end]
        name, args = split_call(call)
        head = name.lower().split(":", 1)[0].strip()
        if head == "#if" and depth < MAX_DEPTH:
            evaluated = self._if(call, timestamp, result, depth)
            if evaluated is not None:
                return evaluated
        if head in ("pagename", "fullpagename") and ":" not in name and not args and result["title"]:
            title = result["title"]
            return title if head == "fullpagename" else self.source.namespace_map.split(title)[1]
        if (not name or name.startswith("#") or head in mediawiki_templates.MAGIC_WORDS or call[2:].lstrip().lower().startswith("msgnw:")
                or mediawiki_templates.invalid_name(name)):
            return call  # parser function, magic word, the template source as text ({{msgnw:...}}), or no valid name
        title = self.source.title(name)
        if title is None:
            result["missing"].add(_normalize(name))
            return "<nowiki>%s</nowiki>" % call if self.keep_missing else call
        if depth >= MAX_DEPTH:
            print("WARNING: Template '%s' is nested more than %d levels deep, it is not written out" % (name, MAX_DEPTH))
            return call
        # templates in the arguments are written out first (MediaWiki expands them before the call)
        args = [(key, self._rewrite(value, timestamp, result, depth + 1, False)) for key, value in args]
        if templater and _on_own_line(text, start, end):
            line = self._templater_call(title, args)
            if line is not None:
                result["calls"].append(line)
                # a paragraph of its own, the plugin is a block
                return "\n\n%s\n\n" % templater_placeholder(len(result["calls"]) - 1)
        result["expanded"].add(_normalize(name))
        body = fill_parameters(template_body(self.source.text(title, timestamp)), args)
        return self._rewrite(body, timestamp, result, depth + 1, False)

    def _if(self, call, timestamp, result, depth):
        """
        '{{#if: test | then | else }}': 'then' if the test (with its templates written out) is not empty or white
        space, else 'else' (or nothing), both trimmed like MediaWiki does. None if the test still has a parameter
        ('{{{x}}}' on a template page, or a templater parameter), which only the call would fill.
        """
        parts = _split_top_level(call[2:-2])
        test = self._rewrite(parts[0].partition(":")[2], timestamp, result, depth + 1, False)
        if "{{{" in test or _PARAMETER_PLACEHOLDER.search(test):
            return None
        branch = (parts + ["", ""])[1 if test.strip() else 2]
        return self._rewrite(branch.strip(), timestamp, result, depth + 1, False)

    def _templater_call(self, title, args):
        page_id = self.templater_id(title)
        if page_id is None:
            return None
        parts = ["{{template>" + page_id]
        for key, value in args:
            value = self.convert_value(value)
            if value is None or "}}" in value or "\n" in value:
                return None
            parts.append("%s=%s" % (key, value.replace("|", "\\|")))
        return "|".join(parts) + "}}"


def templater_placeholder(index):
    """ A word that Pandoc keeps as it is, standing for templater call number index """
    return "YAMDWETEMPLATE%dX" % index


def _on_own_line(text, start, end):
    """ Is the call alone on its line(s) and outside of a table? """
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    line_end = len(text) if line_end == -1 else line_end
    if text[line_start:start].strip() or text[end:line_end].strip():
        return False
    depth = 0
    for line in text[:line_start].split("\n"):
        stripped = line.lstrip()
        if stripped.startswith("{|"):
            depth += 1
        elif stripped.startswith("|}") and depth:
            depth -= 1
    return depth == 0


def template_page(text):
    """
    A template page for the templater plugin: the transcluded part (see template_body), and every parameter
    '{{{key}}}' / '{{{key|default}}}' as a placeholder. Returns (text, [templater parameter for each placeholder]):
    '@key@' or '@key|default@'. A default with a parameter, '@' or a line break in it is dropped ('{{{a|{{{b}}}}}}' -> '@a@'),
    one with a template call or magic word becomes empty ('{{{a|{{PAGENAME}}}}}' -> '@a|@').
    """
    params = []

    def param(match):
        key, default = match.group(1).strip(), match.group(2)
        if default is not None and "{{" in default:
            params.append("@%s|@" % key)  # templater cannot evaluate templates or magic words like {{PAGENAME}}
        elif default is not None and "YAMDWEPARAM" not in default and "@" not in default and "\n" not in default:
            params.append("@%s|%s@" % (key, default.strip()))
        else:
            params.append("@%s@" % key)
        return parameter_placeholder(len(params) - 1)

    body = template_body(text)
    for _ in range(MAX_DEPTH):  # innermost first
        changed = _PARAMETER.sub(param, body)
        if changed == body:
            break
        body = changed
    return body, params


_PARAMETER_PLACEHOLDER = re.compile(r"YAMDWEPARAM[0-9]+X", re.IGNORECASE)


def parameter_placeholder(index):
    """ A word that Pandoc keeps as it is, standing for template parameter number index """
    return "YAMDWEPARAM%dX" % index

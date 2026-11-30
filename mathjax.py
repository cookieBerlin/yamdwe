"""
MediaWiki <math> for the DokuWiki MathJax plugin (https://www.dokuwiki.org/plugin:mathjax).

The plugin keeps TeX between $...$ (inline) and $$...$$ (display) away from DokuWiki's parser,
and MathJax typesets it in the browser. Both converters (Markdown and DokuWiki syntax) write
formulas in this form.

Licensed under New BSD License as described in the file LICENSE.
"""
import os, re

# Pandoc ignores <math display="block">, so such formulas get this marker in front of the TeX
# before Pandoc reads the text (mark_display_math), and math_text makes them display math again
DISPLAY_MARKER = "\\yamdwedisplay "
_DISPLAY_MATH = re.compile(r"""<math\b([^>]*\bdisplay\s*=\s*["']?block\b[^>]*)>""", re.IGNORECASE)


def mark_display_math(text):
    """ '<math display="block">x</math>' -> '<math display="block">\\yamdwedisplay x</math>' """
    return _DISPLAY_MATH.sub(lambda match: "<math%s>%s" % (match.group(1), DISPLAY_MARKER), text)


def math_text(tex, display=False, single_line=False):
    """
    '$tex$' (inline, on one line: the plugin does not protect inline math over line breaks) or
    '$$tex$$' (display, without empty lines, which would end the paragraph; on one line if
    single_line, e.g. in a table cell). A DISPLAY_MARKER in front of the TeX makes it display math.
    """
    if tex.startswith(DISPLAY_MARKER):
        tex, display = tex[len(DISPLAY_MARKER):], True
    tex = tex.strip()
    if not display or single_line:
        tex = " ".join(tex.split())
    else:
        tex = "\n".join(line for line in tex.splitlines() if line.strip())
    return ("$$%s$$" if display else "$%s$") % tex


# --- Literal dollar signs ---
#
# MathJax typesets everything between two '$' on a page, also in normal text ('costs $5 and $10').
# With processEscapes (the plugin's default), '\$' in the page's HTML shows a '$', and the plugin
# does not start a formula at a '$' after a backslash. So if the target has the plugin, every '$'
# in text (not in code or formulas) is written as '\$'.
MODES = ("auto", "yes", "no")
_DISABLED = re.compile(r"""\$plugins\s*\[\s*['"]mathjax['"]\s*\]\s*=\s*(0|false)\s*;""", re.IGNORECASE)


def plugin_installed(dokuwiki_root):
    """ Is the MathJax plugin installed (lib/plugins/mathjax) and not disabled (conf/plugins.local.php, plugins.protected.php)? """
    if not os.path.isdir(os.path.join(dokuwiki_root, "lib", "plugins", "mathjax")):
        return False
    for name in ("plugins.local.php", "plugins.protected.php"):
        try:
            with open(os.path.join(dokuwiki_root, "conf", name), encoding="utf-8") as f:
                if _DISABLED.search(f.read()):
                    return False
        except OSError:
            pass
    return True


def escape_dollars(text):
    """ 'costs $5' -> 'costs \\$5' (MathJax shows '$' and does not start a formula) """
    return text.replace("$", "\\$")

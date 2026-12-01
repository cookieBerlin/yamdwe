"""
Code languages of MediaWiki's <source>/<syntaxhighlight> (Pygments names) for DokuWiki's highlighter (GeSHi).

Most names are the same in both; this maps the Pygments names and aliases that GeSHi knows under another
name (c++ -> cpp, sh -> bash). Every target is a language of the GeSHi bundled with DokuWiki "Mort";
unknown names stay as they are (DokuWiki shows such code without highlighting).

Licensed under New BSD License as described in the file LICENSE.
"""

DOKUWIKI_NAMES = {
    # C family
    "c++": "cpp", "cxx": "cpp", "hpp": "cpp", "h": "c", "c#": "csharp", "cs": "csharp",
    "objective-c": "objc", "obj-c": "objc", "objectivec": "objc",
    # shells and scripts
    "sh": "bash", "shell": "bash", "console": "bash", "shell-session": "bash", "zsh": "bash", "ksh": "bash",
    "ps1": "powershell", "posh": "powershell", "pwsh": "powershell", "bat": "batch", "cmd": "batch", "dosbatch": "batch",
    "py": "python", "py3": "python", "python3": "python", "python2": "python",
    "rb": "ruby", "pl": "perl", "raku": "perl6", "golang": "go", "rs": "rust", "kt": "kotlin", "hs": "haskell",
    "erl": "erlang", "clj": "clojure", "ml": "ocaml", "f90": "fortran", "nasm": "asm",
    "js": "javascript", "node": "javascript", "json": "javascript", "ts": "javascript", "typescript": "javascript",
    "coffee": "coffeescript", "vb.net": "vbnet", "viml": "vim", "tex": "latex",
    # markup, configuration and data
    "html": "html5", "htm": "html5", "xhtml": "html5", "svg": "xml", "yml": "yaml",
    "cfg": "ini", "dosini": "ini", "apacheconf": "apache", "nginxconf": "nginx", "makefile": "make", "mf": "make",
    "patch": "diff", "udiff": "diff", "postgres": "postgresql", "psql": "postgresql",
    # no highlighting
    "txt": "text", "plain": "text", "none": "text", "dokuwiki": "text", "nowiki": "text",
}


def dokuwiki_name(lang):
    """ The GeSHi name for a MediaWiki code language: 'C++' -> 'cpp', 'bash' -> 'bash', '' -> '' """
    return DOKUWIKI_NAMES.get(lang.lower(), lang)

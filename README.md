# Yet Another Mediawiki to DokuWiki Exporter

[![tests](https://github.com/cookieBerlin/yamdwe/actions/workflows/tests.yml/badge.svg?branch=master)](https://github.com/cookieBerlin/yamdwe/actions/workflows/tests.yml?query=branch%3Amaster)

Yamdwe is made up of two Python programs to export an existing
Mediawiki install to a Dokuwiki install.

**yamde needs a new maintainer** - I've gotten busy with other responsibilities and I'm not giving yamdwe the attention it deserves. It's mostly mature software, the only issue is occasionally content in some wikis that doesn't convert properly. Yamdwe has automated tests and continuous integration so it's not too painful to add bugfixes, the usual slow point is investigating behaviour of mediawiki installs that aren't publically available. If you're interested in helping out then please get in touch, or just browse the [Issues](https://github.com/projectgus/yamdwe/issues) list and maybe send some PRs! Any active maintainer will be gladly credited and/or I'll transfer the repo to you if you'd like that. *-- Angus*

## Contents

* [Features](#features)
* [Compatible Versions](#compatible-versions)
* [Requirements](#requirements)
  * [If exporting users is required](#if-exporting-users-is-required)
* [Using yamdwe](#using-yamdwe)
  * [Installation](#installation)
  * [Set up Dokuwiki](#set-up-dokuwiki)
  * [Exporting pages & images](#exporting-pages--images)
    * [Exporting from an XML dump](#exporting-from-an-xml-dump)
    * [Images from MediaWiki's images/ directory](#images-from-mediawikis-images-directory)
    * [Exporting part of a wiki](#exporting-part-of-a-wiki)
    * [Page names](#page-names)
    * [Markdown output](#markdown-output)
    * [Templates](#templates)
    * [Template replacements](#template-replacements)
    * [Wikis in other languages](#wikis-in-other-languages)
    * [Changes to the imported history](#changes-to-the-imported-history)
    * [Target namespace](#target-namespace)
    * [Main page](#main-page)
    * [Categories](#categories)
    * [Redirects](#redirects)
    * [Math](#math)
    * [Page counts](#page-counts)
    * [Special pages](#special-pages)
    * [Running the export](#running-the-export)
  * [Dokuwiki Plugin Features](#dokuwiki-plugin-features)
  * [Exporting users](#exporting-users)
  * [Post Import Steps](#post-import-steps)
  * [Common Manual Cleanup Items](#common-manual-cleanup-items)
* [Known Issues](#known-issues)
  * [Submitting Good Bug Reports](#submitting-good-bug-reports)
  * [Better Bug Reports?](#better-bug-reports)
  * [Best Bug Reports?](#best-bug-reports)

## Features

* Exports and recreates full revision history of all pages, including author information for correct attribution. The size change shown for each revision is the change in bytes of the converted Dokuwiki page.
* Exports images and maintains modification dates. Past revisions of an image are kept when the images are copied from MediaWiki's `images/` directory (`--images_dir`).
* Can optionally export user accounts to the default dokuiwiki "basicauth" format (see below.)
* Parses MediaWiki syntax using the [mwlib library](http://mwlib.readthedocs.org/en/latest/index.html) (as used by Wikipedia), so can convert most pages very cleanly - minimal manual cleanup.
* Syntax support includes: tables, image embeds, code blocks.
* Can write the pages as Markdown, for Dokuwiki's own Markdown support (`md+dw`) or the commonmark plugin (see [Markdown output](#markdown-output)).
* Redirect pages become redirects for the Dokuwiki [pageredirect plugin](https://www.dokuwiki.org/plugin:pageredirect) (see [Redirects](#redirects)).
* Uses the MediaWiki API to export pages and images, so a MediaWiki install can be exported remotely and without admin privileges (NB: Yamdwe does hit the API quite hard, so please do not export other people's wikis for fun. Or, at minimum, please read their Terms of Service first and comply by them.)
* Supports logging in to Mediawiki to export, and also HTTP Basic Auth.

## Compatible Versions

* Dokuwiki 2014-09-29a "Hrun", but should work on any recent version. Exporting users only works on 2014-09-29a or newer (see below).
* MediaWiki 1.13 or newer (ie any recent version, 1.13 is from *2008*!)

Yamdwe has now been used successfully on many wikis of various sizes. If you've used it on a particularly large or unusual wiki, please let me know!

## Requirements

* Python 3.11 or newer
* [requests module](http://docs.python-requests.org/en/latest/)
* [mwlib module](http://mwlib.readthedocs.org/en/latest/index.html) 0.19
* simplemediawiki is bundled as `simplemediawiki.py` (the PyPI release only supports Python 2)
* For the Markdown output: [pypandoc_binary](https://pypi.org/project/pypandoc-binary/), which ships the [Pandoc](https://pandoc.org) program, and [pandocfilters](https://pypi.org/project/pandocfilters/) (both in `requirements.txt`)
* A Dokuwiki installation from 2020 or newer as the target (yamdwe reads its character tables from `inc/Utf8/tables/`, see "Page names" below)

### If exporting users is required

* [mysqlclient](https://pypi.org/project/mysqlclient/) (provides the `MySQLdb` module)

## Using yamdwe

### Installation

Use a Python virtual environment to keep yamdwe's dependencies isolated from the rest of your system:

    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt

Then run the tools with the virtual environment's interpreter, e.g. `.venv/bin/python yamdwe.py ...`.

To run all tests (the test scripts, reference cases and fixtures are in `tests/`):

    .venv/bin/python -m unittest discover -s tests -t . -p "*_tests.py"

A single test file runs with e.g. `.venv/bin/python -m unittest tests.mdcontent_tests`, a single Dokuwiki syntax case with `.venv/bin/python -m tests.wikicontent_tests notoc`.

The name tests also compare the page name cleaning with Dokuwiki's own PHP code if PHP is installed and `DOKUWIKI_SRC` points to an unpacked Dokuwiki release; otherwise that test is skipped:

    DOKUWIKI_SRC=/path/to/dokuwiki-release .venv/bin/python -m unittest discover -s tests -t . -p "*_tests.py"

To measure the test coverage (statements and branches of yamdwe's own modules, configured in `.coveragerc`), install the development tools and run the tests with `coverage`:

    .venv/bin/pip install -r requirements-dev.txt
    .venv/bin/coverage run -m unittest discover -s tests -t . -p "*_tests.py"
    .venv/bin/coverage report

The report lists the files that are not fully covered with their missing lines, and fails if the total is below 95% (`fail_under`); the CI does the same. The tests need no network access: the MediaWiki API is faked, and the bundled `simplemediawiki` is tested against a local HTTP server on 127.0.0.1.

If the installation of mwlib fails, install the build dependencies recommended for mwlib: <https://mwlib.readthedocs.io/en/latest/installation.html>

### Set up Dokuwiki

If you're creating a new DokuWiki then set up your
[DokuWiki](http://dokuwiki.org) installation and perform the initial
installation steps (name the wiki, set up an admin user, etc.) You can
also use yamdwe with an existing wiki, but any existing content with
the same name will be overwritten.

### Exporting pages & images

To start an export, you will need the URL of the mediawiki API (usually `http://mywiki/wiki/api.php` or similar) and the local path to the Dokuwiki installation.

    yamdwe.py MEDIAWIKI_API_URL DOKUWIKI_ROOT_PATH

If you need to log in to to your Mediawiki install (either with a Mediawiki username or via HTTP Basic Auth) then run `yamdwe.py -h` to view the command line options for authentication.

#### Exporting from an XML dump

Instead of the API URL you can pass a MediaWiki XML dump with the full history. This is much faster, does not load the live wiki and needs no login. Create the dump on the MediaWiki server:

    php maintenance/dumpBackup.php --full > dump.xml

Then run yamdwe with the dump file (`.xml`, `.xml.gz` or `.xml.bz2`):

    yamdwe.py dump.xml DOKUWIKI_ROOT_PATH

Like the API export, only the main namespace (0) is imported by default; `--dump_namespaces 0,2,4` imports more MediaWiki namespaces. Category pages (the text on them) are in namespace 14: `--dump_namespaces 0,14` imports them as `category:<name>` (localized, e.g. `kategorie:<name>`), and links like `[[:Category:Projects]]` point to them; for the categories of the pages see [Categories](#categories). The main page title is taken from the dump's `<siteinfo><base>` URL. The dump contains no image files, so images are exported with `--images_dir` (see below) or `--partial_images`. Revisions hidden in MediaWiki are handled like with the API (see "Changes to the imported history").

#### Images from MediaWiki's images/ directory

By default yamdwe downloads the current version of each image via the API. With a copy of MediaWiki's `images/` directory, `--images_dir` copies all images **including their old versions** instead (also together with an XML dump):

    rsync -a mediawiki-server:/path/to/mediawiki/images/ images/
    yamdwe.py --images_dir images/ dump.xml DOKUWIKI_ROOT_PATH

Keep the file modification times when copying (`rsync -a`, `cp -p`): the upload time of the first version of each file comes from them. The upload times of all later versions come from the names of the archived files (`images/archive/.../<timestamp>!<name>`), which record when a version was replaced. `thumb/`, `temp/` and `deleted/` are ignored. Each version is stored like Dokuwiki does it: the current file in `data/media/`, every version in `data/media_attic/` and one line per version in `data/media_meta/<name>.changes`. Files without an extension keep only their current version.

#### Exporting part of a wiki

`--partial_pages FILE` exports only the pages listed in a JSON file instead of all pages. It works with the API and with an XML dump. Each entry needs `pageid` and `title` for the API; with a dump, either one is enough:

    [{"pageid": 12, "title": "Main Page"}, {"pageid": 34, "title": "Projects/Foo"}]

* Write titles with spaces, not underscores (`Main Page`, not `Main_Page`), like MediaWiki's API and dumps do.
* MediaWiki's `list=allpages` only returns the pages of one namespace (by default the main namespace), so a list built with it contains no category pages or pages from other namespaces.
* If several pages look like they have the same title, `index.php?title=Foo&curid=1234` on the MediaWiki shows the page with id 1234.

`--partial_images FILE` does the same for images, with entries like `{"name": "Logo.png", "url": "https://wiki.example.org/images/a/a1/Logo.png", "timestamp": "2020-01-01T10:00:00Z"}`. The scripts in `extras/` were used to build such lists.

When exporting through the API, `--query_delay SECONDS` waits between requests to give the MediaWiki server a break.

#### Page names

Page, media and user names are cleaned exactly like Dokuwiki's `cleanID()` does it, so links in the converted pages match the page file names. yamdwe reads the character tables from the target installation (`inc/Utf8/tables/`) and the settings `deaccent`, `sepchar`, `useslash` and `fnencode` from its `conf/` directory, so the result matches that Dokuwiki version and configuration.

With the default `deaccent = 1`, accented characters are replaced (`ü` → `ue`, `ß` → `ss`, `é` → `e`), e.g. `Zürich Café` becomes `zuerich_cafe`. `--deaccent 0` (keep accents), `1` (replace them) or `2` (romanize) overrides the configured setting. With `deaccent = 0`, names keep their accents and the files on disk are URL-encoded like Dokuwiki does it (`fnencode = url`). `fnencode = safe` is not supported for non-ASCII names.

Invisible text direction marks (U+200E, U+200F, U+202A–U+202E, often pasted in by accident) are removed from page names and link targets first, like MediaWiki does, so such links still point to the right page.

Pages whose name is empty after cleaning (e.g. `!!!`) are skipped with a warning.

Pages whose names differ only in case, umlaut spelling or removed characters (`Über`/`Ueber`, `McxUai`/`Mcxuai`) get the same Dokuwiki id and would overwrite each other. The export resolves this:

* A page that only redirects to its twin is not exported (it would redirect to itself).
* A page whose title starts with a lowercase letter is not exported, with a warning, if its twin has the capitalized title and the wiki capitalizes the first letter of titles (MediaWiki's default, `case` in the siteinfo): MediaWiki shows the twin for both titles; such pages are left over from old MediaWiki versions.
* Otherwise the pages are merged, with a warning: one Dokuwiki page with the revisions of all of them, ordered by time, under the title of the page with the newest revision. To keep such pages apart, rename them in MediaWiki before the export.

Revisions in the same second (MediaWiki allows that, merged pages too) get the following seconds, because Dokuwiki identifies revisions by their timestamp.

Links are written with absolute page ids: an id without a namespace gets a leading `:` (`[[:page]]`, `[text](:page)`), because Dokuwiki resolves ids without `:` relative to the namespace of the current page, so a link from `projects:foo` to `[[page]]` would point to `projects:page`.

Names that the terminal cannot show (e.g. `Gyűjtés` with an ISO-8859-1 locale) are printed as escapes like `Gy\u0171jtés` instead of stopping the export.

#### Markdown output

By default the pages are written in Dokuwiki syntax. With `--format markdown` every revision is written as Markdown:

    yamdwe.py --format markdown --namespace intern dump.xml DOKUWIKI_ROOT_PATH

`--markdown_flavor` chooses how the target reads Markdown:

* `core` (default): Dokuwiki's own Markdown support (release 2026-07-14 "Mort" and newer), no plugin needed. Set "Wiki syntax flavor" (`$conf['syntax']`) to **`md+dw`** (Markdown preferred, Dokuwiki syntax also allowed); yamdwe needs the Dokuwiki syntax for complex tables and footnotes.
* `commonmark`: the Dokuwiki [commonmark plugin](https://github.com/clockoon/dokuwiki-plugin-commonmark). If the plugin's `force_commonmark` setting is off, add `--markdown_marker`: every revision then starts with `<!DOCTYPE markdown>`.

The markdowku and mdpage plugins are **not supported**: markdowku crashes on current Dokuwiki releases, mdpage is abandoned.

Both flavors:

* Pandoc converts the MediaWiki text, yamdwe rewrites wiki links and images to Dokuwiki ids (`[text](intern:page)`, `![alt](intern:file:logo.png?100)`), cleaned with the same rules as the page names. Page ids without a namespace are written as absolute ids (`:page`), because Dokuwiki resolves ids without `:` relative to the current namespace.
* `[[Media:...]]` and `[[:File:...]]` become media links (`?linkonly`), categories become tags of the tag plugin or are dropped (see [Categories](#categories)), `<references />` is removed (the footnotes are written where they are, see below).
* All code blocks are fenced; the code language is mapped to the name Dokuwiki's highlighter (GeSHi) uses where they differ (`c++` → `cpp`, `sh` → `bash`), see `code_languages.py`. `<s>`/`<strike>` become `<del>`, `<sub>`, `<sup>`, `<del>` are kept, other HTML tags are dropped (their text stays), definition lists become a bold term followed by the definition. Dokuwiki's typography (e.g. `->` becomes an arrow) and smileys still apply.
* Simple tables (one header row, no merged cells, one line of text per cell) become Markdown tables. All other tables (merged cells, no header row, lists or several paragraphs in a cell) are written in Dokuwiki table syntax: `colspan` as empty following cells (`| wide ||`), `rowspan` as `:::`, lists in cells as lines with forced line breaks, the caption as a paragraph above the table. A table with header cells outside of the header row (`! x` after the first row, also row headers) is written in Dokuwiki table syntax with `^` for those cells (Pandoc would make them normal cells).
* Table syntax that MediaWiki accepts but Pandoc rejects (the revision would fail) is fixed first: dashes after the table start (`{|----`) are removed, and lines between the start of a table or row and its first cell (a heading, a row line without its leading `|`) are moved in front of the table, where MediaWiki shows them. Cells on the row start line (`|-||a||b`), which MediaWiki takes as row attributes and drops, are kept as the row's cells, and a line starting with `||` is read as MediaWiki does (`||a||b` is the cells `a` and `b`, Pandoc would make one cell `|a`). A table that is not closed until the end of the text is closed there, like MediaWiki does.
* HTML tables (`<table>`, `<tr>`, `<td>`, `<th>`, `<caption>`), of which Pandoc keeps only the cell texts, are written as MediaWiki tables first, so they become tables. Indentation of the cell texts is dropped (it would make them preformatted); a table without `</table>` stays as it is.
* HTML headings (`<h2>x</h2>`, MediaWiki shows them like `== x ==`) become headings, `<q>x</q>` becomes `"x"` (Pandoc keeps only the text). Indented lines that MediaWiki does not preformat, because of a block level tag (a line with `<div>`, `<p>`, `<h3>` …, or text after a line that opens `<p>`), are not preformatted either (Pandoc would make them code).
* `{{…}}` whose name is no valid page title (e.g. LaTeX `\cmd{{\x{a}}}`) is kept as text, like MediaWiki shows it.
* `{{msgnw:Name}}` (MediaWiki shows the template source as text) is kept as the text `{{msgnw:Name}}` instead of being dropped like a template call; `--list_templates` does not count it as a template.
* A `<pre>` that is not closed until the end of the text (or closed with `<pre/>` by mistake) is closed there, so the rest of the text is preformatted.
* Empty headings (`===  ===`, MediaWiki shows nothing) get the text `…`, because an empty Markdown heading (`###`) is not useful in Dokuwiki.
* Template replacements and `--link_mapping` work as in the Dokuwiki output; the other Dokuwiki specific rewrites (kept tables, `**`/`//`, `<BR>`) are not used.
* yamdwe uses the Pandoc binary bundled with `pypandoc_binary`, not a system Pandoc, so the result does not depend on the installed Pandoc version (3.1 or newer is required).

`core` (Dokuwiki reads Markdown and, with `md+dw`, Dokuwiki syntax at the same time):

* Text that looks like Dokuwiki markup (`__x__`, `[[x]]`, `a//b`, `''x''`, `|`, `^` at the start of a line …) is kept literal with Markdown backslash escapes (`\_\_x\_\_`). Text ending with a backslash is wrapped in `%%…%%` instead, because a backslash pair before a space is a Dokuwiki line break.
* Headings are written as plain text (Dokuwiki shows heading text as it is, without markup); footnotes in headings are dropped.
* Footnotes (`<ref>`) become Dokuwiki footnotes `((…))` in place; Dokuwiki's Markdown has no `[^1]` footnotes. A table with a footnote is written in Dokuwiki table syntax.
* Complex tables are written in Dokuwiki table syntax directly.
* Link labels and image alt texts are plain text; `(` and `)` in external link targets are written as `%28`/`%29`, because Dokuwiki ends the target at the first `)`.
* Nested lists under a numbered item get one level too many in their CSS class (`level3` instead of `level2`); the nesting itself is right, Dokuwiki's styles do not use the class.

`commonmark` (the plugin converts Markdown to Dokuwiki syntax and lets Dokuwiki render it):

* Text that looks like Dokuwiki markup is wrapped in `%%…%%` (or `<nowiki>` if it contains `%%`) with Markdown escapes inside; headings and link labels are left alone.
* Footnotes are Markdown footnotes (`[^1]`), complex tables go into a ```` ```dokuwiki ```` block, which the plugin passes to Dokuwiki unchanged.
* Links and images whose id or anchor contains non-ASCII characters (page names with `deaccent = 0`, e.g. `intern:über_uns`, or anchors like `#Über`) are written in Dokuwiki syntax: `[[intern:über_uns|Über uns]]`, `{{intern:file:bär.png?100|Bär}}`. The plugin URL-encodes the target of a Markdown link (`intern:%C3%BCber_uns`) and Dokuwiki then turns the `%` into `_`, so the Markdown link would point to a missing page. Tables containing such a link are written in Dokuwiki table syntax, because the `|` would end a Markdown table cell.
* Dokuwiki merges directly following lists (the nesting of the second one gets lost), so yamdwe puts an empty `<nowiki></nowiki>` between them, which renders nothing.

#### Templates

With the Markdown output and an XML dump, yamdwe keeps MediaWiki templates (`{{Name|a|key=b}}`) with `--templates` (default `auto`):

* `templater`: for the Dokuwiki [templater](https://www.dokuwiki.org/plugin:templater) plugin. A call that stands alone on its line(s) becomes a templater call, `{{template>:intern:vorlage:name|1=a|key=b}}` (positional parameters as `1=`, `2=`; argument values converted to Markdown; a call over several lines on one line), and the template page (exported with `--dump_namespaces` including 10) becomes a templater template: its `<includeonly>` part without the `<noinclude>` part, `{{{key}}}` as `@key@` and `{{{key|default}}}` as `@key|default@`. The plugin is a block and does not work inside table cells, so calls inside a line of text, in a list item or in a table are written out instead, like in `expand`; yamdwe prints one warning per page with these templates.
* `expand`: every call is written out with the text of its template page, parameters filled in, no plugin needed. The pages are no longer templates, a later change of a template page does not change them.
* `drop`: the calls are dropped, as Pandoc does.
* `auto`: `templater` if the target has `lib/plugins/templater`, else `expand`.

Writing out a call uses the template text of the time of the revision (the template revision that was current then, or the oldest one), so old revisions look like they did in MediaWiki. Templates in the arguments and in the template text are written out too (also inside a templater template, with the template text of that template revision). `{{:Page}}` and `{{Benutzer:Alice/Sig}}` transclude pages of the exported namespaces. The template namespace is always read from the dump, also when it is not exported (then every call is written out). A template page that is not used as a templater template shows what MediaWiki shows on it: the `<noinclude>` part, parameters as text.

Not evaluated: parser functions (`{{#switch:…}}`) and magic words (`{{SITENAME}}`); Pandoc drops them or keeps them as text. Exceptions: `{{#if:test|then|else}}` (when its test has no unfilled parameter, so in written-out calls and normal pages, not in templater templates), `{{PAGENAME}}` and `{{FULLPAGENAME}}` (the converted page; not in templater templates, where they would name the calling page), `{{ns:3}}` and `{{nse:3}}`, which become the namespace name from the dump (`[[{{ns:3}}:Alice]]` → `[[Benutzer Diskussion:Alice]]`, in both output formats), and the count magic words (see [Page counts](#page-counts)). A templater default that contains a magic word becomes empty (`{{{a|{{PAGENAME}}}}}` → `@a|@`). Calls of templates without a template page are kept as text (`{{Name|a}}`, where MediaWiki shows a red link), with a warning; `--missing_templates drop` drops them like Pandoc. `{{msgnw:…}}` is kept as text. With the API as source there are no template pages, the calls are dropped. `--template_replacements` is applied first, so it can replace single templates.

#### Template replacements

To replace template strings before conversion, pass a JSON file containing one object that maps each template string to its replacement:

    yamdwe.py --template_replacements templates.json MEDIAWIKI_API_URL DOKUWIKI_ROOT_PATH

Without the option no templates are replaced. If the given file does not exist, yamdwe stops with an error.

To find out which templates a wiki uses, run yamdwe with `--list_templates` first. It does not export anything: it prints every template with the number of pages (current revision) and revisions using it, and writes every distinct template call of all revisions to a JSON file in the format of `--template_replacements`. Each value is initially the call itself, so the file changes nothing until you edit it; replace a value with the wanted text, or with `""` to remove the call:

    yamdwe.py --list_templates templates.json dump.xml DOKUWIKI_ROOT_PATH
    # edit templates.json
    yamdwe.py --template_replacements templates.json --format markdown dump.xml DOKUWIKI_ROOT_PATH

Parser functions (`{{#if:…}}`), magic words (`{{PAGENAME}}`) and template parameters (`{{{1}}}`) are not listed; the template namespace prefix is recognized in any wiki language (e.g. German `{{Vorlage:Hinweis}}`).

The Markdown output keeps every template that is left after the replacements and has no template page as text (see [Templates](#templates); dropped with `--missing_templates drop`, and with `--templates drop` every template left is dropped). yamdwe prints one warning per page with these templates and the number of revisions using them, e.g. `WARNING: Page 'Projekte' uses templates that are not in --template_replacements and have no template page, the Markdown converter keeps them as text (see --list_templates): Info (3 of 5 revisions)`. Map a template call to `""` to drop it on purpose without a warning.

#### Wikis in other languages

yamdwe reads the namespace names of the source wiki (from the API including aliases, or from the XML dump's `<siteinfo>`) and handles them in any wiki language:

* Localized file, media and category prefixes (e.g. German `[[Datei:Logo.png]]`, French `[[Catégorie:Test]]`) are rewritten to the canonical English prefixes before conversion, so they are converted as images, media links and categories. Names are case-insensitive, and spaces and underscores are the same.
* Pages in MediaWiki namespaces (with `--dump_namespaces`, e.g. `User:Alice` / German `Benutzer:Alice`) keep the wiki's localized namespace name (`benutzer:alice`) by default. `--namespace_names canonical` uses the English names instead (`user:alice`). Links to these pages follow the same setting. Media always go to the `file` namespace.
* Links to special pages (`Special:`, localized e.g. `Spezial:`) become links to their DokuWiki counterparts, see [Special pages](#special-pages).

An XML dump contains the localized namespace names but not their aliases (e.g. German `Bild` for `Datei`). Add such aliases with `--link_mapping LOCAL=CANONICAL` (can be given several times):

    yamdwe.py --link_mapping Bild=File dump.xml DOKUWIKI_ROOT_PATH

Only the prefix right after `[[` is replaced, case-insensitively like in MediaWiki, so several links on one line and links like `[[:Kategorie:Foo]]` (a link to the category page) are converted too. Your mappings win over the ones read from the wiki.

#### Changes to the imported history

By default the imported revision history is left unchanged. Two options add markers on request:

* `--add_export_note` adds an extra latest revision by user `yamdwe` to the main page with a note about the export.
* `--mark_last_revision` appends " + move from mediawiki to dokuwiki" to the comment of each page's current revision.

Revisions whose text was hidden in MediaWiki (revision deletion) are skipped with a warning, because importing them as empty pages would look like the page was blanked. Hidden authors and comments are imported as empty fields.

#### Target namespace

By default pages are imported into the root namespace. With `--namespace` all pages, media and internal links are put under one Dokuwiki namespace, e.g. to restrict the imported content with an ACL on that namespace:

    yamdwe.py --namespace intern MEDIAWIKI_API_URL DOKUWIKI_ROOT_PATH

`Projects/Foo` then becomes `intern:projects:foo`, images go to `intern:file:`, and links are written as `[[intern:...]]`. Links to a section of the same page (`[[#Section]]`) are left as they are.

#### Main page

The MediaWiki main page becomes the start page of the target namespace, e.g. `start` or with `--namespace intern` the page `intern:start`, and all links to it are rewritten. The start page name is read from the Dokuwiki setting `$conf['start']` (default `start`). If another MediaWiki page already gets that name, the main page keeps its converted name and yamdwe prints a warning. `--keep_main_page_name` keeps the converted name in any case.

#### Categories

MediaWiki categories (`[[Category:Projects]]`, localized `[[Kategorie:Projekte]]`) need the Dokuwiki [tag plugin](https://www.dokuwiki.org/plugin:tag) and the [pagelist plugin](https://www.dokuwiki.org/plugin:pagelist) it uses for lists. `--categories`:

* `auto` (default): `tag` if the target has `lib/plugins/tag`, else `drop`.
* `tag`: the categories of a page become a tag line at its end, `{{tag>intern:kategorie:Projekte intern:kategorie:Über_uns}}`. A tag shows the category name and links to the category page (`intern:kategorie:projekte`, exported with `--dump_namespaces …,14`). For a category without a category page, the tag plugin shows the list of its pages instead. Category pages get the list of their pages at the end, `{{topic>intern:kategorie:projekte&simplelist}}`, like MediaWiki shows it. The sort key (`[[Category:Projects|Key]]`) is dropped.
* `drop`: categories are dropped.

The tag plugin finds the tags in DokuWiki's search index, so rebuild it after the import (`php bin/indexer.php -c`), otherwise the lists stay empty.

#### Redirects

MediaWiki redirect pages (`#REDIRECT [[Target]]`) are written for the Dokuwiki [pageredirect plugin](https://www.dokuwiki.org/plugin:pageredirect), which has to be installed in the target wiki (without it, use `--redirects link`). Every revision is checked on its own, so a page that became a redirect keeps its older content in the history:

* Dokuwiki syntax: `~~REDIRECT>intern:target~~`
* Markdown: `#redirect intern:target` (the plugin's other form, because `~~...~~` is strikethrough in Markdown; checked with both Markdown flavors)

The target id is absolute (the plugin resolves ids without `:` relative to the current namespace), with the `--namespace` prefix and the main page mapping like links. An anchor (`[[Target#Section]]`) is lowercased like Dokuwiki's heading ids. The plugin only redirects to pages: redirects to files and special pages are written as a link instead (to the DokuWiki counterpart of a special page, see [Special pages](#special-pages)), with a warning.

`--redirects` chooses how redirects are written:

* `plugin` (default): for the pageredirect plugin, as above.
* `link`: a page with the text "This page has moved to *target*." and a normal link; needs no plugin.
* `skip`: pages whose current revision is a redirect are not exported. Older redirect revisions of other pages are written as a link.

**Note on access control:** the pageredirect plugin redirects before Dokuwiki checks read access. A visitor without read access to a redirect page (e.g. a guest opening `intern:old_page`) is still sent on to the target. They see "Permission denied" there and none of the content, but they learn the target page's name and anchor. If page names in a protected namespace must stay hidden, use `--redirects link`: the "moved to" page is protected by the ACL like any other page. (Checked with pageredirect 2024-03-01 on Dokuwiki 2026-07-14c.)

A page is a redirect if its text starts with a redirect word (case-insensitive), optionally `:`, and a link; text after the link (e.g. categories) is dropped. English `#REDIRECT` works in every wiki language. Through the API, yamdwe reads the wiki's own localized words. An XML dump does not contain them, so the words of some common languages are built in (German `#WEITERLEITUNG`, French `#REDIRECTION`, Spanish `#REDIRECCIÓN`, Italian `#RINVIA`, Dutch `#DOORVERWIJZING`, Finnish `#OHJAUS`); add others with `--redirect_words` (can be given several times):

    yamdwe.py --redirect_words '#UMLEITUNG' dump.xml DOKUWIKI_ROOT_PATH

A dump marks redirect pages, so yamdwe warns about pages that MediaWiki considers a redirect but whose text does not start with a known word.

#### Math

`<math>` formulas are written for the Dokuwiki [MathJax plugin](https://www.dokuwiki.org/plugin:mathjax) (checked with [liffiton/dokuwiki-plugin-mathjax](https://github.com/liffiton/dokuwiki-plugin-mathjax) 2026-10-05, MathJax 2.7), in all output formats: `$tex$` inline (on one line, the plugin does not protect inline math over line breaks) and `$$tex$$` for display math (`:<math>`, `<math display="block">` and formulas over several lines). For the commonmark plugin, which removes Markdown escapes also between the dollars, all punctuation in the formula is escaped. Without the plugin the TeX is shown as text.

MathJax typesets everything between two `$` on a page, also in normal text: `costs $5 and $10` or `$HOME and $PATH` would become formulas. If the target has the plugin, yamdwe writes every `$` in text so that the page shows `\$`, which MathJax displays as `$` (its `processEscapes` setting, on by default in the plugin). Code, formulas and image alt texts are not changed. `--mathjax` chooses when:

* `auto` (default): if the target has `lib/plugins/mathjax` and it is not disabled in `conf/plugins.local.php` or `conf/plugins.protected.php`. yamdwe prints a note when it found the plugin.
* `yes`: always (e.g. if the plugin is installed after the import).
* `no`: never.

So install the plugin **before** the import, or use `--mathjax yes`. Formulas that use MediaWiki-only TeX commands (e.g. `\R`, `\and`) are not known to MathJax; `<chem>` needs MathJax's mhchem extension.

#### Page counts

The count magic words `{{NUMBEROFARTICLES}}`, `{{NUMBEROFPAGES}}` and `{{NUMBEROFFILES}}` (also with `:R`, and the German `{{ARTIKELANZAHL}}`, `{{SEITENANZAHL}}`, `{{DATEIANZAHL}}`) need the Dokuwiki [numberof plugin](https://www.dokuwiki.org/plugin:numberof) (checked with [dryoo/numberof](https://github.com/dryoo/numberof) 2026-11-17). With it, they become `{{NUMBEROFPAGES>intern}}` and `{{NUMBEROFMEDIAS>intern}}`, in all output formats: the number of pages or media files below the target namespace (`--namespace`, the whole wiki without it). The number differs from MediaWiki's: MediaWiki counts only content pages with a link, the plugin counts every page, also user, template, talk and redirect pages. Without the plugin the words are dropped, together with bold or italic quotes around them (`'''{{NUMBEROFARTICLES}}'''` would leave `****`). `--numberof`:

* `auto` (default): if the target has `lib/plugins/numberof`. yamdwe prints a note when it found the plugin.
* `yes`: always (e.g. if the plugin is installed after the import).
* `no`: never.

#### Special pages

DokuWiki has no special pages, but actions on a page, and internal links take URL parameters. Links to MediaWiki special pages (`[[Spezial:Letzte Änderungen|changes]]`, also the old English names like `Recentchanges` that work in every language) become links to the DokuWiki counterpart in both output formats, always written in DokuWiki syntax: `[[:intern:start?do=recent|changes]]`. Recent changes and the index are shown for the namespace of the page they are called on, so with `--namespace intern` only for `intern:`.

| MediaWiki (English / German) | DokuWiki |
| --- | --- |
| Recentchanges / Letzte Änderungen | `:intern:start?do=recent` |
| Allpages, Prefixindex / Alle Seiten, Präfixindex | `:intern:start?do=index` |
| Watchlist / Beobachtungsliste | `:intern:start?do=subscribe` (subscriptions, needs `$conf['subscribers'] = 1`) |
| Search/term / Suche/term | `:intern:start?do=search&q=term` |
| Upload, Listfiles, Newimages / Hochladen, Dateien, Neue Dateien | `:intern:start?do=media&ns=intern:file` |
| Whatlinkshere/Page / Linkliste/Page | `:intern:page?do=backlink` |
| Userlogin, Userlogout, CreateAccount, Preferences / Anmelden, Abmelden, Benutzerkonto anlegen, Einstellungen | `?do=login`, `?do=logout`, `?do=register`, `?do=profile` on `:intern:start` |
| Categories / Kategorien | `:intern:start?do=index&idx=intern:kategorie` |

Special pages without a counterpart (Contributions, Randompage, Statistics, Export, Listusers, Wantedpages ...) become their label as plain text, with a warning. `--special_page NAME=TARGET` (can be given several times) adds a target or changes one, e.g. `--special_page Contributions=:intern:start?do=recent`; `--special_page Export=` keeps a name as text. `--special_pages text` keeps all special page links as text.

Guests can open the index of `intern:` (`?do=index`) and see the names of its sub-namespaces (not of the pages), with or without these links; DokuWiki's `$conf['sneaky_index'] = 1` hides namespaces they cannot read.

#### Running the export

If installation goes well it should print the names of pages and images as it is exporting, and finally print "Done". This process can be slow, and can load up the Mediawiki server for large wikis.

At the end yamdwe touches `conf/local.php` in the Dokuwiki installation so that Dokuwiki invalidates its page cache. If this fails, it prints the `touch` command to run by hand.

Yamdwe may also warn you at the end that it is unable to set [correct permissions for the Dokuwiki data directories and files](https://www.dokuwiki.org/install:permissions) - regardless, you should check and correct these manually.

Inevitably some content will not import cleanly, so a manual check/edit/cleanup pass is almost certainly necessary.

For a complete walkthrough, from exporting and packing everything on the MediaWiki host to importing it on a new DokuWiki host (German wiki, Markdown output, `intern:` namespace), see [docs/migrate-german-mediawiki-to-markdown-dokuwiki.md](docs/migrate-german-mediawiki-to-markdown-dokuwiki.md).

### Dokuwiki Plugin Features

Yamdwe supports some features in Mediawiki that aren't supported by a base Dokuwiki installaton. To display these elements Dokuwiki plugins are required:

* `<blockquote>` tags in Mediawiki can use the [blockquote plugin](https://www.dokuwiki.org/plugin:blockquote) in Dokuwiki.
* `<math>` tags in Mediawiki can use the [MathJax plugin](https://www.dokuwiki.org/plugin:mathjax) in Dokuwiki (see [Math](#math)).
* `{{NUMBEROFARTICLES}}` can use the [numberof plugin](https://www.dokuwiki.org/plugin:numberof) in Dokuwiki (see [Page counts](#page-counts)).

You only need the plugins for any features that you are using in your Mediawiki and want to keep using as-is.

### Exporting users

This step is optional, but it's nice as it matches the user names in the imported revision history with actual users in dokuwiki.

For this step you need access to the MySQL database backing the mediawiki install, and local access to the dokuwiki root directory.

An example usage looks like this:

    ./yamdwe_users.py -u mediawiki --prefix wiki_ /srv/www/dokuwiki/

Run yamdwe_users.py with "-h" to see all options:

Any settings you're unsure about (like `--prefix` for table prefix)
can be found in the LocalSettings.php file of your Mediawiki
installation.

yamdwe_users exports mediawiki password hashes to a dokuwiki "basicauth" text file. These imported passwords require Dokuwiki version 2014-09-29 "Hrun" or newer. On older Dokuwiki installs the password file format is not compatible and it will break user auth. The best thing to do is to update to 2014-09-29 or newer before running `yamdwe_users.py`.

### Post Import Steps

* After the export please check for [correct permissions](https://www.dokuwiki.org/install:permissions) on
  the dokuwiki `data/conf/users.auth.php` file and other data/conf files.

* The search index needs to be manually rebuilt with the contents of the new pages: on the server with `php bin/indexer.php -c` in the Dokuwiki directory (run it as the web server user), or with the [searchindex plugin](https://www.dokuwiki.org/plugin:searchindex).

### Common Manual Cleanup Items

* Page naming and namespaces will probably need some rearranging/renaming to seem "natural" in Dokuwiki. The [move Plugin](https://www.dokuwiki.org/plugin:move) makes this straightforward.

* Some uncommon URL schemes, such as `file://`, are not detected by Dokuwiki as links unless you [add a scheme.local.conf file as described here](https://www.dokuwiki.org/urlschemes)

## Known Issues

Please check the [Issues list on github](https://github.com/projectgus/yamdwe/issues) to see what's going on.

If you do find a bug or have trouble exporting a wiki then please open an issue there and I (or other yamdwe users) can try and help you out.

### Submitting Good Bug Reports

If the bug is with some Mediawiki markup that doesn't provide the expected Dokuwiki markup, for a good bug report please include:

* Excerpt of the Mediawiki markup causing the problem.
* Desired Dokuwiki markup output.
* Actual (problematic) Dokuwiki output from yamdwe.

### Better Bug Reports?

Want to put a huge smile on my face and get a massive karma dose by
submitting an even better bug report? Are you comfortable using git &
github?

* Fork the yamdwe repository on github.
* Add a test case directory under `tests/dokuwiki_cases/` (or `tests/markdown_cases/` for the Markdown output, with `markdown.txt` for `core` and `commonmark.txt` for the commonmark plugin) and place the problematic Mediawiki markup into a file `mediawiki.txt`, and the desired correct Dokuwiki output into `dokuwiki.txt`.
* Run `python -m tests.wikicontent_tests` (or `python -m unittest tests.mdcontent_tests`) to verify that the incorrect output you expected is printed as part of the test failure.
* Add a commmit which adds the new test case directory.
* Submit a Pull Request for the test failure. Use the Pull Request description field to explain the problem.

### Best Bug Reports?

If you want to outclass even that bug report, your commit could also add a fix for the conversion problem in yamdwe, so all tests pass including the new one you added! *A+++ would accept Pull Request again!*

Don't worry if you don't want to perform any extra steps though, any (polite) bug report is always welcome!

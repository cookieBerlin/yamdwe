# Example: moving a German MediaWiki to a Markdown DokuWiki on a new host

This walkthrough moves a German MediaWiki from one host to DokuWiki 2026-07-14c "Mort" (the current release) on a new host, using DokuWiki's own Markdown support (no Markdown plugin needed):

* Pages are stored as Markdown, with their full history (authors, timestamps, comments).
* Images keep their old versions.
* Umlauts stay in page names (`Über uns` becomes `intern:über_uns`).
* Everything is imported into the namespace `intern:`, which only the group `member` can see.
* User accounts are not migrated. The author names stay in the page history.

Only one archive moves from the source host to the target host. The paths `/var/www/mediawiki` and `/var/www/dokuwiki` are examples; use the paths of your installations. The options are explained in the [README](../README.md#exporting-pages--images).

## Part 1: Source host (MediaWiki): export and pack

1. Optional: freeze the wiki, so that nothing changes after the export. Add to `LocalSettings.php`:

       $wgReadOnly = 'Moving to a new wiki';

2. Create a full XML dump with every revision:

       cd /var/www/mediawiki
       php maintenance/dumpBackup.php --full --quiet > ~/dump.xml

3. Pack the dump and the `images/` directory into one archive. `images/archive/` holds the old versions of the images and is included; thumbnails, temporary and deleted files are left out. `tar` keeps the file modification times, which yamdwe needs for the upload times of the images.

       tar -czf ~/mediawiki-export.tar.gz \
           --exclude=images/thumb --exclude=images/temp --exclude=images/deleted \
           -C ~ dump.xml -C /var/www/mediawiki images

4. Copy the archive to the target host:

       scp ~/mediawiki-export.tar.gz target-host:

## Part 2: Target host (DokuWiki): import

1. Install yamdwe (Python 3.11 or newer; Pandoc is included in the Python package `pypandoc_binary`):

       git clone https://github.com/cookieBerlin/yamdwe.git
       cd yamdwe
       python3 -m venv .venv
       .venv/bin/pip install -r requirements.txt

   All later commands are run in this directory with `.venv/bin/python`. If mwlib fails to build, see [Installation](../README.md#installation).

2. Prepare DokuWiki **before** the import, because yamdwe reads the settings from the target's `conf/` directory:

   * Install the [pageredirect plugin](https://www.dokuwiki.org/plugin:pageredirect) with the extension manager, for the redirect pages (`#WEITERLEITUNG`). It also redirects guests from `intern:` redirect pages to their targets. They don't see the content, only the target's name; see the note in [Redirects](../README.md#redirects). To avoid this, skip the plugin and add `--redirects link` to the import command.
   * Install the [templater plugin](https://www.dokuwiki.org/plugin:templater), so that templates (`{{Vorlage:…}}`) stay templates. yamdwe finds it (see [Templates](../README.md#templates)); without it, template calls are written out with the template text.
   * Install the [tag plugin](https://www.dokuwiki.org/plugin:tag) and the [pagelist plugin](https://www.dokuwiki.org/plugin:pagelist), so that categories (`[[Kategorie:…]]`) become tags and category pages list their pages (see [Categories](../README.md#categories)); without them, categories are dropped.
   * If the wiki has formulas (`<math>`), install the [MathJax plugin](https://www.dokuwiki.org/plugin:mathjax). yamdwe finds it and then writes `$` in normal text so that MathJax does not take it for a formula (see [Math](../README.md#math)).
   * If pages show the number of articles (`{{NUMBEROFARTICLES}}`, `{{ARTIKELANZAHL}}`), install the [numberof plugin](https://www.dokuwiki.org/plugin:numberof). yamdwe finds it and writes `{{NUMBEROFPAGES>intern}}`, which counts all pages under `intern:` (see [Page counts](../README.md#page-counts)); without it, the number is dropped.
   * In the configuration manager:
     * Set "Wiki syntax flavor" (`syntax`) to **`md+dw`** (`$conf['syntax'] = 'md+dw';`): Markdown is the page syntax, and DokuWiki syntax still works, which yamdwe uses for complex tables and footnotes. (For the [commonmark plugin](https://github.com/clockoon/dokuwiki-plugin-commonmark) instead, add `--markdown_flavor commonmark` to the import command, see [Markdown output](../README.md#markdown-output).)
     * Set "How to clean pagenames" (`deaccent`) to **off** (`$conf['deaccent'] = 0;` in `conf/local.php`) to keep umlauts in page names. Changing it after the import breaks the links, because DokuWiki then looks for the pages under other names. See [Page names](../README.md#page-names).
     * Note the name of the start page (`start`, default `start`).
     * Set "Use sneaky index" (`sneaky_index`) to **on** (`$conf['sneaky_index'] = 1;`): otherwise guests see the names of the namespaces under `intern:` in the index (`?do=index`).
     * Links to the MediaWiki watchlist (`[[Spezial:Beobachtungsliste]]`) go to DokuWiki's subscriptions (`?do=subscribe`), which need "Enable subscription support" (`subscribers`) **on** (`$conf['subscribers'] = 1;`, and working e-mail). See [Special pages](../README.md#special-pages).
   * Add these rules to `conf/acl.auth.php` (in addition to your other rules), so that only the group `member` can read and write `intern:`:

         intern:*   @ALL      0
         intern:*   @member   16

3. Unpack the archive:

       mkdir ~/migration
       tar -xzf ~/mediawiki-export.tar.gz -C ~/migration

4. List the templates the wiki uses. This does not export anything:

       .venv/bin/python yamdwe.py --list_templates ~/migration/templates.json ~/migration/dump.xml /var/www/dokuwiki

   yamdwe prints every template with the number of pages and revisions using it, and writes every distinct template call to `templates.json`. Edit the values: the replacement is MediaWiki text and is converted together with the page, or `""` removes the call. Example:

       {
         "{{Hinweis|Bitte beachten}}": "''Hinweis:'' Bitte beachten"
       }

   This is only needed for exceptions: yamdwe turns template calls into templater calls or writes them out with the template text (see [Templates](../README.md#templates)). A replacement in `templates.json` wins. See [Template replacements](../README.md#template-replacements). During the import, yamdwe warns about every page that uses a template without a template page; the Markdown output keeps such a call as text (`{{Name}}`), like MediaWiki shows a red link.

5. Import:

       .venv/bin/python yamdwe.py --format markdown --namespace intern \
           --dump_namespaces 0,2,10,14 --images_dir ~/migration/images/ \
           --template_replacements ~/migration/templates.json --link_mapping Bild=File \
           ~/migration/dump.xml /var/www/dokuwiki

   * `--dump_namespaces 0,2,10,14` imports the articles, the user pages, the templates and the category pages: `Benutzer:Alice` becomes `intern:benutzer:alice`, `Vorlage:Hinweis` becomes `intern:vorlage:hinweis`, `Kategorie:Projekte` becomes `intern:kategorie:projekte`.
   * `[[Kategorie:Projekte]]` on a page becomes the tag line `{{tag>intern:kategorie:Projekte}}` at its end; the category page lists the pages with `{{topic>intern:kategorie:projekte&simplelist}}`.
   * A template call on its own line (`{{Hinweis|Bitte beachten}}`) becomes `{{template>:intern:vorlage:hinweis|1=Bitte beachten}}`; calls inside a line, a list or a table are written out, because the plugin does not work there (yamdwe warns per page).
   * German link prefixes like `[[Datei:...]]`, `[[Medium:...]]` and `[[Kategorie:...]]` are recognized automatically (see [Wikis in other languages](../README.md#wikis-in-other-languages)). The dump does not contain the alias `Bild` for `Datei`, so `--link_mapping Bild=File` adds it.
   * `Über uns` becomes `intern:über_uns`. DokuWiki stores it URL-encoded as `data/pages/intern/%C3%BCber_uns.txt`; links to it are Markdown links (`[Über uns](intern:über_uns)`, see [Markdown output](../README.md#markdown-output)).
   * The main page (`Hauptseite`) becomes `intern:start`, and links to it are rewritten.
   * Redirect pages (`#WEITERLEITUNG [[Über uns]]`) become `#redirect intern:über_uns` for the pageredirect plugin (see [Redirects](../README.md#redirects)).
   * Images go to `intern:file:`, with all their versions.

   Import into a target without existing `intern:` pages: pages with the same name are overwritten. The import can be repeated (e.g. with a newer dump); it rewrites the imported pages and their history, so edits made in DokuWiki since the last run are lost.

6. After the import:

   * Give the files to the web server user:

         chown -R www-data: /var/www/dokuwiki/data

   * Rebuild the search index (the tag plugin's category lists need it too):

         php /var/www/dokuwiki/bin/indexer.php -c

   * Check a few pages: the history of a page with several revisions, an image with old versions, a page with umlauts in its name, a redirect page (and, logged out, that it ends on "Permission denied"), and that `intern:` is hidden when you are logged out.
   * Create the accounts of the `member` users (user manager); they are not migrated.
   * Later, single pages can be made public by moving them out of `intern:` with the [move plugin](https://www.dokuwiki.org/plugin:move), which keeps their history.

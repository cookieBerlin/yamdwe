#!/usr/bin/env python3
"""
Export all revisions of all pages, plus all images/meda, from a
Mediawiki install to a Dokuwiki install. Mediawiki install can be
remote (uses API, but check terms of service.) Dokuwiki install is
local.

Requirements:
Python 3.11+, mwlib, requests (simplemediawiki is bundled)

Copyright (C) 2014 Angus Gratton
Licensed under New BSD License as described in the file LICENSE.
"""
import argparse, sys, getpass, datetime, json
import mediawiki, mediawiki_dump, mediawiki_images, mediawiki_redirects, mediawiki_templates, mediawiki_transclusion, dokuwiki, mathjax, mdcontent, numberof, special_pages, wikicontent

def tolerant_output():
    """
    Print characters the terminal encoding cannot show (e.g. 'ű' with an ISO-8859-1 locale) as
    escapes like \\u0171 instead of stopping the export with a UnicodeEncodeError
    """
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # not when redirected to e.g. io.StringIO
            stream.reconfigure(errors="backslashreplace")

def main():
    tolerant_output()
    # the wikicontent code (that uses visitor module) tends to recurse quite deeply for complex pages
    sys.setrecursionlimit(20000)

    args = arguments.parse_args()

    if args.http_pass is not None and args.http_user is None:
        raise RuntimeError("ERROR: Option --http_pass requires --http_user to also be specified")
    if args.wiki_pass is not None and args.wiki_user is None:
        raise RuntimeError("ERROR: Option --wiki_pass requires --wiki_user to also be specified")

    if args.http_user is not None and args.http_pass is None:
        args.http_pass = getpass.getpass("Enter password for HTTP auth (%s):" % args.http_user)
    if args.wiki_user is not None and args.wiki_pass is None:
        args.wiki_pass = getpass.getpass("Enter password for Wiki login (%s):" % args.wiki_user)

    from_dump = mediawiki_dump.is_dump_path(args.mediawiki)
    if from_dump:
        importer = mediawiki_dump.DumpImporter(args.mediawiki, parse_namespace_list(args.dump_namespaces), args.verbose)
    else:
        if not args.mediawiki.endswith("api.php"):
            print("WARNING: Mediawiki URL does not end in 'api.php'... This has to be the URL of the Mediawiki API, not just the wiki. If you can't export anything, try adding '/api.php' to the wiki URL.")
        importer = mediawiki.Importer(args.mediawiki, args.http_user, args.http_pass, args.wiki_user, args.wiki_pass, args.verbose, args.query_delay)
    if args.list_templates:
        # only the template inventory, no export
        pages = read_pages(importer, args)
        mediawiki_templates.write_inventory(pages, args.list_templates, importer.get_namespace_map())
        return

    exporter = dokuwiki.Exporter(args.dokuwiki, args.template_replacements, parse_link_mappings(args.link_mapping), args.mark_last_revision, args.namespace, args.deaccent,
                                args.format, args.markdown_marker, importer.get_namespace_map(), args.namespace_names,
                                args.redirects, (args.redirect_words or []) + importer.get_redirect_words(), args.markdown_flavor,
                                args.mathjax, args.templates, importer.get_template_pages(), args.categories, args.numberof, args.missing_templates,
                                args.special_pages, special_pages.parse_mappings(args.special_page))

    # Set the wikicontent's definition of File: and Image: prefixes (varies by language settings)
    canonical_file, aliases = importer.get_file_namespaces()
    canonical_file = "File"  # Hard-coding this
    wikicontent.set_file_namespaces(canonical_file, aliases)

    # Read all (wanted) pages and page revisions
    pages = read_pages(importer, args)
    print("Found %d pages to export..." % len(pages))

    mainpage = importer.get_main_pagetitle()

    # Optionally add a shameless "exported by yamdwe" note to the front page of the wiki
    if args.add_export_note:
        add_export_note(pages, mainpage)

    # Export pages to Dokuwiki format; the main page becomes the namespace start page unless --keep_main_page_name
    exporter.write_pages(pages, None if args.keep_main_page_name else mainpage, importer.get_title_case() == "first-letter")

    # Bring over images
    if args.images_dir:
        images = mediawiki_images.scan_images(args.images_dir, args.verbose)
        print("Found %d images in %s to export..." % (len(images), args.images_dir))
        exporter.write_local_images(images, canonical_file)
        images = None
    elif args.partial_images:
        with open(args.partial_images, mode='r', encoding="utf-8") as f:
            images = json.load(f)
    elif from_dump:
        print("The XML dump contains no image files, use --images_dir or --partial_images to export images.")
        images = []
    else:
        images = importer.get_all_images()
    if images is not None:
        print("Found %d images to export..." % len(images))
        exporter.write_images(images, canonical_file, args.http_user, args.http_pass)

    # fix permissions on data directory if possible
    exporter.fixup_permissions()

    # touch conf file to invalidate cached pages
    exporter.invalidate_cache()

    print("Done.")

def read_pages(importer, args):
    """ All pages, or only the ones listed in the --partial_pages file """
    if args.partial_pages:
        with open(args.partial_pages, mode='r', encoding="utf-8") as f:
            return importer.get_partial_pages(json.load(f))
    return importer.get_all_pages()

def add_export_note(pages, mainpage):
    """ Add a new latest revision by user 'yamdwe' with an "exported by yamdwe" note to the main page """
    for page in pages:
        if page["title"] == mainpage:
            latest = dict(page["revisions"][0])
            latest["user"] = "yamdwe"
            now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0, tzinfo=None)
            latest["timestamp"] = now.isoformat() + "Z"
            latest["comment"] = "Automated note about use of yamdwe Dokuwiki import tool"
            latest["*"] += "\n\n(Automatically exported to Dokuwiki from Mediawiki by [https://github.com/projectgus/yamdwe Yamdwe] on %s.)" % (datetime.date.today().strftime("%x"))
            page["revisions"].insert(0, latest)

def parse_namespace_list(value):
    """ Turn '0,4,12' into [0, 4, 12] """
    try:
        return [int(part) for part in value.split(",") if part.strip()]
    except ValueError:
        raise RuntimeError("Option --dump_namespaces expects a comma separated list of namespace numbers, got '%s'" % value)

def parse_link_mappings(values):
    """ Turn a list of 'LOCAL=CANONICAL' strings into a dict """
    result = {}
    for value in values or []:
        local, sep, canonical = value.partition("=")
        if not sep or not local.strip() or not canonical.strip():
            raise RuntimeError("Option --link_mapping expects LOCAL=CANONICAL, got '%s'" % value)
        result[local.strip()] = canonical.strip()
    return result

# Parser for command line arguments
arguments = argparse.ArgumentParser(description='Convert a Mediawiki installation to a Dokuwiki installation.')
#arguments.add_argument('-y', '--yes',help="Don't pause for confirmation before exporting", action="store_true")
arguments.add_argument('--http_user', help="Username for HTTP basic auth")
arguments.add_argument('--http_pass', help="Password for HTTP basic auth (if --http_user is specified but not --http_pass, yamdwe will prompt for a password)")
arguments.add_argument('--wiki_user', help="Mediawiki login username")
arguments.add_argument('--wiki_pass', help="Mediawiki login password (if --wiki_user is specified but not --wiki_pass, yamdwe will prompt for a password)")
#if "domain" in inspect.getargspec(simplemediawiki.MediaWiki.__init__)[0]:
#if "domain" in inspect.getfullargspec(simplemediawiki.MediaWiki.__init__)[0]:
#    arguments.add_argument('--wiki_domain', help="Mediawiki login domain (needs a non-standard simplemediawiki library)")
arguments.add_argument('-v', '--verbose',help="Print verbose progress and error messages", action="store_true")
arguments.add_argument('--partial_pages', help="Read this file for the page data instead of getting all_pages from the mediawiki")
arguments.add_argument('--images_dir', metavar='DIR', help="Copy images with all their old versions from a copy of MediaWiki's images/ directory instead of downloading the current versions (keep file modification times when copying it, e.g. rsync -a)")
arguments.add_argument('--partial_images', help="Read this file for the image data instead of getting all_images from the mediawiki")
arguments.add_argument('--list_templates', metavar='JSON_FILE', help="Do not export: list the templates used in the pages (with the number of pages and revisions) and write every distinct template call to JSON_FILE, as a skeleton for --template_replacements")
arguments.add_argument('--templates', choices=mediawiki_transclusion.MODES, default="auto", help="Markdown output, XML dump only: what happens to template calls. 'templater': calls on their own line become calls of the Dokuwiki templater plugin and the template pages its templates, calls inside a line, a list or a table are written out with the template text; 'expand': all calls are written out; 'drop': dropped like Pandoc does; 'auto' (default): 'templater' if the target has lib/plugins/templater, else 'expand'. --template_replacements is applied first")
arguments.add_argument('--categories', choices=dokuwiki.CATEGORY_MODES, default="auto", help="What happens to the categories of a page ([[Category:Foo]]). 'tag': tags of the Dokuwiki tag plugin at the end of the page ({{tag>intern:category:Foo}}, linking to the category page), and category pages list their pages ({{topic>...}}, needs the pagelist plugin); 'drop': dropped; 'auto' (default): 'tag' if the target has lib/plugins/tag, else 'drop'")
arguments.add_argument('--template_replacements', metavar='JSON_FILE', help="JSON file with one object mapping MediaWiki template strings to their replacements (default: templates are not replaced)")
arguments.add_argument('--link_mapping', metavar='LOCAL=CANONICAL', action='append', help="Rename an extra localized link prefix to its canonical name before conversion, e.g. the German alias Bild=File (can be given several times). The wiki's own localized file, media and category prefixes are rewritten automatically")
arguments.add_argument('--add_export_note', action="store_true", help="Add an extra revision by user 'yamdwe' to the main page with a note about the export (default: history is left unchanged)")
arguments.add_argument('--mark_last_revision', action="store_true", help="Append '%s' to the comment of each page's current revision (default: comments are left unchanged)" % dokuwiki.LAST_REVISION_MARK.strip())
arguments.add_argument('--namespace', metavar='NAMESPACE', help="Put all pages, media and internal links under this Dokuwiki namespace, e.g. 'intern' (default: root namespace)")
arguments.add_argument('--format', choices=dokuwiki.OUTPUT_FORMATS, default="dokuwiki", help="Output syntax of the pages: 'dokuwiki' (default) or 'markdown' (see --markdown_flavor)")
arguments.add_argument('--markdown_flavor', choices=mdcontent.FLAVORS, default="core", help="With --format markdown: 'core' (default) for Dokuwiki's own Markdown (release 2026-07-14 \"Mort\" or newer, $conf['syntax'] = 'md+dw'), or 'commonmark' for the Dokuwiki commonmark plugin (https://github.com/clockoon/dokuwiki-plugin-commonmark). The markdowku and mdpage plugins are not supported (markdowku crashes on current Dokuwiki, mdpage is abandoned).")
arguments.add_argument('--mathjax', choices=mathjax.MODES, default="auto", help="Does the target Dokuwiki have the MathJax plugin (https://www.dokuwiki.org/plugin:mathjax)? 'auto' (default) looks for it in lib/plugins/. Formulas (<math>) are always written for the plugin ($...$, $$...$$); with the plugin, '$' in normal text is written as '\\$', because MathJax would take text between two '$' for a formula")
arguments.add_argument('--numberof', choices=numberof.MODES, default="auto", help="Does the target Dokuwiki have the numberof plugin (https://www.dokuwiki.org/plugin:numberof)? With it, the count magic words {{NUMBEROFARTICLES}}, {{NUMBEROFPAGES}} and {{NUMBEROFFILES}} show the number of pages or media files below --namespace ({{NUMBEROFPAGES>intern}}); without it they are dropped. 'auto' (default) looks for it in lib/plugins/")
arguments.add_argument('--missing_templates', choices=mediawiki_transclusion.MISSING_MODES, default="text", help="Markdown output with template pages from an XML dump: what happens to calls of templates that have no template page. 'text' (default): the call is kept as text ({{Name|a}}), where MediaWiki shows a red link; 'drop': dropped")
arguments.add_argument('--special_pages', choices=special_pages.MODES, default="link", help="Links to MediaWiki special pages ([[Spezial:Letzte Änderungen]]). 'link' (default): links to the DokuWiki counterpart, e.g. [[:intern:start?do=recent|…]] (recent changes of the --namespace), see special_pages.py; special pages without one become their label. 'text': always the label")
arguments.add_argument('--special_page', metavar='NAME=TARGET', action='append', help="DokuWiki link target for a special page, e.g. Contributions=:intern:start?do=recent, or NAME= to keep it as text (can be given several times)")
arguments.add_argument('--markdown_marker', action="store_true", help="With --format markdown --markdown_flavor commonmark: start every revision with '<!DOCTYPE markdown>'. Needed if the commonmark plugin's force_commonmark setting is off (default: no marker)")
arguments.add_argument('--namespace_names', choices=["localized", "canonical"], default="localized", help="How pages in MediaWiki namespaces are named: 'localized' as in the wiki (e.g. 'benutzer:alice', default) or 'canonical' English names ('user:alice'). Links follow the same setting; media always go to the 'file' namespace")
arguments.add_argument('--keep_main_page_name', action="store_true", help="Keep the converted name of the MediaWiki main page (default: it becomes the start page of the target namespace, e.g. 'intern:start', and links to it are rewritten)")
arguments.add_argument('--deaccent', type=int, choices=[0, 1, 2], help="Override Dokuwiki's 'deaccent' setting for page names: 0 keep accents, 1 replace them (ü -> ue), 2 romanize (default: read from the Dokuwiki configuration)")
arguments.add_argument('--redirects', choices=mediawiki_redirects.MODES, default="plugin", help="How MediaWiki redirect pages are written: 'plugin' for the Dokuwiki pageredirect plugin (default, https://www.dokuwiki.org/plugin:pageredirect), 'link' as a page with a link to the target, 'skip' not at all (pages whose current revision is a redirect are not exported)")
arguments.add_argument('--redirect_words', metavar='WORD', action='append', help="Another redirect magic word of the wiki's language, e.g. '#UMLEITUNG' (can be given several times). English #REDIRECT and the words of some common languages are known; with the API the wiki's own words are read automatically")
arguments.add_argument('--dump_namespaces', metavar='NUMBERS', default="0", help="With an XML dump: comma separated MediaWiki namespace numbers to import (default: 0, the main namespace, like the API export)")
arguments.add_argument('--query_delay', default=0, type=float, help="Sleep this amount of seconds between queries to mediawiki")
arguments.add_argument('mediawiki', metavar='MEDIAWIKI_SOURCE', help="URL of mediawiki's api.php file (something like http://mysite/wiki/api.php), or a MediaWiki XML dump file (.xml, .xml.gz or .xml.bz2, created with 'php maintenance/dumpBackup.php --full')")
arguments.add_argument('dokuwiki', metavar='DOKUWIKI_ROOT', help="Root path to an existing dokuwiki installation to add the Mediawiki pages to (can be a brand new install.)")

if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:
        print("ERROR: %s" % e)
        sys.exit(3)

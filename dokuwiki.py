"""
Methods for exporting mediawiki pages & images to a dokuwiki data/ directory.

Tested with Dokuwiki 2014-05-05 "Ponder Stibbons".

Copyright (C) 2014 Angus Gratton
Licensed under New BSD License as described in the file LICENSE.
"""
import os, os.path, gzip, re, requests, calendar, collections, time
from requests.auth import HTTPBasicAuth
import mathjax, numberof, special_pages, wikicontent, mdcontent
import simplemediawiki
import names
import mediawiki_namespaces
import mediawiki_redirects
import mediawiki_templates
import mediawiki_transclusion
from pmw2dw import pmw2dw_args, pmw2dw_converter

# what happens to MediaWiki categories ([[Category:Foo]]): "tag" for the Dokuwiki tag plugin, "drop", or "auto"
# ("tag" if the target has the plugin)
CATEGORY_MODES = ("auto", "tag", "drop")


def tag_plugin_installed(root, plugin="tag"):
    """ Is the tag plugin (or the pagelist plugin it needs for topic lists) installed in the Dokuwiki at root? """
    return os.path.isfile(os.path.join(root, "lib", "plugins", plugin, "plugin.info.txt"))

class Exporter(object):
    def __init__(self, rootpath, template_replacements=None, link_mappings=None, mark_last_revision=False, namespace=None, deaccent=None,
                 output_format="dokuwiki", markdown_marker=False, namespace_map=None, namespace_names="localized",
                 redirects="plugin", redirect_words=(), markdown_flavor="core", mathjax_plugin="auto", templates="auto",
                 template_pages=(), categories="auto", numberof_plugin="auto", missing_templates="text",
                 special_pages_mode="link", special_page_mappings=None):
        """
        rootpath: root of the Dokuwiki installation
        template_replacements: optional path to a JSON file mapping MediaWiki template strings to replacements
        link_mappings: optional dict mapping localized link prefixes to canonical ones, e.g. {"Datei": "File"}
        mark_last_revision: append " + move from mediawiki to dokuwiki" to the comment of each page's current revision
        namespace: optional Dokuwiki namespace (e.g. "intern") that all pages, media and links are put under
        deaccent: override the Dokuwiki 'deaccent' setting (0, 1 or 2) used to clean page names
        output_format: "dokuwiki" (Dokuwiki syntax via mwlib) or "markdown" (via Pandoc)
        markdown_marker: with "markdown" and the commonmark flavor, start every revision with '<!DOCTYPE markdown>'
                         (needed if the commonmark plugin's force_commonmark setting is off)
        namespace_map: mediawiki_namespaces.NamespaceMap of the source wiki. Its localized file, media and category
                       link prefixes are rewritten to the canonical ones before conversion (link_mappings win).
        namespace_names: "localized" or "canonical" names for pages in MediaWiki namespaces ('benutzer:alice' or
                         'user:alice'); links follow the same setting. Media always go to the 'file' namespace.
        redirects: how MediaWiki redirect pages are written (see mediawiki_redirects.MODES): "plugin" for the
                   Dokuwiki pageredirect plugin, "link" as a page with a link to the target, "skip" not at all
        redirect_words: redirect magic words in addition to mediawiki_redirects.DEFAULT_WORDS, e.g. ['#UMLEITUNG']
        markdown_flavor: with "markdown", the Markdown reader of the target (see mdcontent.FLAVORS): "core" for
                         Dokuwiki's own Markdown ($conf['syntax'] = 'md+dw'), "commonmark" for the commonmark plugin
        mathjax_plugin: does the target have the MathJax plugin (see mathjax.MODES)? "auto" looks for it in
                        lib/plugins/; with the plugin, '$' in text is written as '\\$' so MathJax does not take it for math
        templates: with "markdown", what happens to template calls (see mediawiki_transclusion): "templater" for the
                   Dokuwiki templater plugin (calls on their own line; the others are written out), "expand" (all written
                   out), "drop", or "auto" ("templater" if the target has the plugin, else "expand")
        template_pages: the template pages of the source wiki with all revisions (mediawiki_dump.DumpImporter.get_template_pages()),
                        needed to write out template calls
        categories: what happens to the categories of a page (see CATEGORY_MODES): "tag" writes them as tags of the
                    Dokuwiki tag plugin at the end of the page ('{{tag>intern:kategorie:Foo}}', the tag links to the
                    category page), and category pages get the list of their pages ('{{topic>...}}', pagelist plugin);
                    "drop", or "auto" ("tag" if the target has the tag plugin)
        numberof_plugin: does the target have the numberof plugin (see numberof.MODES)? "auto" looks for it in lib/plugins/;
                         with the plugin, '{{NUMBEROFARTICLES}}' becomes '{{NUMBEROFPAGES>intern}}', without it it is dropped
        missing_templates: with "markdown" and template pages, calls of templates without a template page (see
                           mediawiki_transclusion.MISSING_MODES): "text" keeps the call as text (MediaWiki shows a red
                           link), "drop" drops it (Pandoc's behavior)
        special_pages_mode: links to special pages (see special_pages.MODES): "link" to their DokuWiki counterparts
                            ('intern:start?do=recent'), "text" keeps only the label
        special_page_mappings: {special page name: DokuWiki target} in addition to (or instead of) special_pages.ACTIONS
        """
        set_namespaces(namespace_map, namespace_names)
        if namespace_map is not None:
            link_mappings = dict(namespace_map.link_mappings(), **(link_mappings or {}))
        if output_format not in OUTPUT_FORMATS:
            raise RuntimeError("Unknown output format '%s' (supported: %s)" % (output_format, ", ".join(OUTPUT_FORMATS)))
        if redirects not in mediawiki_redirects.MODES:
            raise RuntimeError("Unknown redirects mode '%s' (supported: %s)" % (redirects, ", ".join(mediawiki_redirects.MODES)))
        self.redirects = redirects
        self.redirect_words = mediawiki_redirects.RedirectWords(redirect_words)
        self.mark_last_revision = mark_last_revision
        if markdown_flavor not in mdcontent.FLAVORS:
            raise RuntimeError("Unknown Markdown flavor '%s' (supported: %s)" % (markdown_flavor, ", ".join(mdcontent.FLAVORS)))
        if markdown_marker and markdown_flavor != "commonmark":
            raise RuntimeError("The '<!DOCTYPE markdown>' marker line is only for the commonmark plugin (--markdown_flavor commonmark)")
        self.output_format = output_format
        self.markdown_flavor = markdown_flavor
        self.markdown_marker = markdown_marker
        # templates of the current page that the Markdown converter drops / writes out (name -> number of revisions)
        self._dropped_templates = collections.Counter()
        self._expanded_templates = collections.Counter()
        if templates not in mediawiki_transclusion.MODES:
            raise RuntimeError("Unknown --templates value '%s' (supported: %s)" % (templates, ", ".join(mediawiki_transclusion.MODES)))
        self.templates = templates
        self.template_pages = list(template_pages)
        self.expander = None
        self._template_page_titles = set()
        self._current_title = ""
        if output_format == "markdown":
            mdcontent.check_pandoc()

        # verify the dokuwiki rootpath exists
        self.root = rootpath
        if not os.path.isdir(rootpath):
            raise RuntimeError("Dokuwiki root path '%s' does not point to a directory" % rootpath)

        if mathjax_plugin not in mathjax.MODES:
            raise RuntimeError("Unknown --mathjax value '%s' (supported: %s)" % (mathjax_plugin, ", ".join(mathjax.MODES)))
        self.mathjax_plugin = mathjax_plugin == "yes" or (mathjax_plugin == "auto" and mathjax.plugin_installed(rootpath))
        if self.mathjax_plugin:
            print("The target has the MathJax plugin (or --mathjax yes): '$' in text is written as '\\$', so MathJax does not take it for math.")
        if categories not in CATEGORY_MODES:
            raise RuntimeError("Unknown --categories value '%s' (supported: %s)" % (categories, ", ".join(CATEGORY_MODES)))
        self.categories = categories
        if categories == "auto":
            self.categories = "tag" if tag_plugin_installed(rootpath) else "drop"
        if numberof_plugin not in numberof.MODES:
            raise RuntimeError("Unknown --numberof value '%s' (supported: %s)" % (numberof_plugin, ", ".join(numberof.MODES)))
        self.numberof_plugin = numberof_plugin == "yes" or (numberof_plugin == "auto" and tag_plugin_installed(rootpath, "numberof"))
        if self.numberof_plugin:
            print("Count magic words ({{NUMBEROFARTICLES}}) become calls of the numberof plugin.")
        if self.categories == "tag":
            print("Categories become tags of the tag plugin, category pages list their pages.")
            if not tag_plugin_installed(rootpath, "pagelist"):
                print("WARNING: The pagelist plugin is not installed in the target; the tag plugin needs it for the page lists of the category pages.")
        if missing_templates not in mediawiki_transclusion.MISSING_MODES:
            raise RuntimeError("Unknown --missing_templates value '%s' (supported: %s)" % (missing_templates, ", ".join(mediawiki_transclusion.MISSING_MODES)))
        self.missing_templates = missing_templates
        if special_pages_mode not in special_pages.MODES:
            raise RuntimeError("Unknown --special_pages value '%s' (supported: %s)" % (special_pages_mode, ", ".join(special_pages.MODES)))
        self.special_pages_mode = special_pages_mode
        self.special_page_mappings = special_page_mappings or {}
        if self.templates == "auto":
            self.templates = "templater" if mediawiki_transclusion.plugin_installed(rootpath) else "expand"
        if output_format == "markdown" and self.templates != "drop":
            if not self.template_pages:
                print("No template pages (they are only read from an XML dump): template calls are dropped.")
                self.templates = "drop"
            elif self.templates == "templater":
                print("Template calls on their own line become calls of the templater plugin, the others are written out.")
            else:
                print("Template calls are written out with the text of their template pages.")

        # clean names exactly like this Dokuwiki installation does (its character tables and conf/ settings)
        names.configure_from_dokuwiki(rootpath, deaccent)
        self.ns_prefix = make_namespace_prefix(namespace)
        # name of the namespace start page ($conf['start'], default 'start'), used for the Mediawiki main page
        self.start_page = names.clean_id(str(names.read_dokuwiki_settings(rootpath, {"start": "start"})["start"]))
        # cleaned Mediawiki page name -> Dokuwiki page name, for pages that are renamed (the main page)
        self.page_ids = {}

        # check a 'data' directory exists, establish pathes for each subdirectory
        self.data = os.path.join(rootpath, "data")
        if not os.path.isdir(self.data):
            raise RuntimeError("Dokuwiki root path '%s' does not contain a data directory" % rootpath)

        # create meta, attic, pages subdirs if they don't exist (OK to have deleted them before the import)
        self.meta = os.path.join(self.data, "meta")
        self.attic = os.path.join(self.data, "attic")
        self.pages = os.path.join(self.data, "pages")
        for subdir in [ self.meta, self.attic, self.pages]:
            ensure_directory_exists(subdir)
        conv_args = pmw2dw_args()
        conv_args.template_replacements_filename = template_replacements
        conv_args.link_mappings = dict(link_mappings or {})
        self.pmw2dw_conv = pmw2dw_converter(conv_args)

    def write_pages(self, pages, main_page=None, first_letter=True):
        """
        Given 'pages' as a list of mediawiki pages with revisions attached, export them to dokuwiki pages

        main_page: title of the Mediawiki main page. It becomes the start page of the target namespace
        (e.g. intern:start), and all links to it are rewritten. None keeps its converted name.
        first_letter: the wiki capitalizes the first letter of titles (MediaWiki's default, siteinfo 'case'),
        see resolve_collisions.
        """
        self.page_ids = self._main_page_mapping(pages, main_page)
        pages, messages = resolve_collisions(pages, self.page_id, self.redirect_words.target, first_letter)
        for message in messages:
            print(message)
        self._setup_templates(pages)
        for page in pages:
            self._convert_page(page)
        self._aggregate_changes(self.meta, "_dokuwiki.changes")

    def category_tag(self, name):
        """ The tag plugin tag of a category: 'Über uns' -> 'intern:kategorie:Über_uns' (the tag shows the name and links to the category page) """
        if not make_dokuwiki_pagename(name):
            return None
        namespace = self.page_id("Category:x").rsplit(":", 1)[0]  # 'intern:kategorie'
        return namespace + ":" + name.strip().replace("/", ":").replace(" ", "_")

    def special_target(self, name):
        """ DokuWiki link target of a special page link ('Recentchanges' -> ':intern:start?do=recent'), None without one """
        if self.special_pages_mode != "link":
            return None
        start = ":" + self.ns_prefix + self.start_page
        categories = self.page_id("Category:x").rsplit(":", 1)[0]
        return special_pages.SpecialPages(start, self.ns_prefix + "file", categories, lambda title: ":" + self.page_id(title),
                                          self.special_page_mappings).target(name)

    def page_id(self, title):
        """ The full Dokuwiki id of a MediaWiki title (with the target namespace and the main page mapping), '' if it is empty """
        cleaned = make_dokuwiki_pagename(title.lstrip(":"))
        return self.ns_prefix + self.page_ids.get(cleaned, cleaned) if cleaned else ""

    def _main_page_mapping(self, pages, main_page):
        if not main_page or not self.start_page:
            return {}
        main_id = make_dokuwiki_pagename(main_page)
        if not main_id or main_id == self.start_page:
            return {}
        clashes = [p["title"] for p in pages if p["title"] != main_page and make_dokuwiki_pagename(p["title"]) == self.start_page]
        if clashes:
            print("WARNING: Not renaming the main page '%s' to '%s%s', the page '%s' already has that name" %
                  (main_page, self.ns_prefix, self.start_page, clashes[0]))
            return {}
        print("Main page '%s' becomes '%s%s'" % (main_page, self.ns_prefix, self.start_page))
        return {main_id: self.start_page}

    def _setup_templates(self, pages):
        """ The expander for template calls (see mediawiki_transclusion), with the exported template pages for templater calls """
        self.expander = None
        self._template_page_titles = set()
        if self.output_format != "markdown" or self.templates == "drop":
            return
        namespace_map = _namespace_map or mediawiki_namespaces.NamespaceMap()
        source = mediawiki_transclusion.TemplateSource(self.template_pages + [p for p in pages if p.get("ns") != mediawiki_transclusion.TEMPLATE_NAMESPACE],
                                                       namespace_map)
        exported = {title for p in pages for title in [p["title"]] + p.get("merged_titles", [])}
        if self.templates == "templater":
            self._template_page_titles = {title for title in exported if namespace_number(title) == mediawiki_transclusion.TEMPLATE_NAMESPACE}

        def templater_id(title):
            if title not in exported:
                return None
            cleaned = make_dokuwiki_pagename(title)
            return ":" + self.ns_prefix + self.page_ids.get(cleaned, cleaned) if cleaned else None

        self.expander = mediawiki_transclusion.Expander(source, self.templates, templater_id, self._template_value,
                                                        keep_missing=self.missing_templates == "text")

    def _template_value(self, text):
        """ Markdown of an argument of a templater call, None if it is more than one line """
        content = mdcontent.convert_pagecontent(self._current_title, text, self.ns_prefix, self.page_ids, flavor=self.markdown_flavor,
                                                mathjax_plugin=self.mathjax_plugin).strip()
        return None if "\n" in content else content

    def write_images(self, images, file_namespace, http_user=None, http_pass=None):
        """
        Given 'images' as a list of mediawiki image metadata API entries,
        download and write out dokuwiki images. Does not bring over revisions.

        Images are all written to the file_namespace specified (file: by default), to match mediawiki.
        """
        auth=None if http_user is None else HTTPBasicAuth(http_user, http_pass)
        seen = set()
        for image in images:
            name = self._media_name(image['name'], seen)
            if not name:
                continue
            # download the image from the Mediawiki server
            print("Downloading %s... (%s)" % (image['name'], image['url']))
            r = requests.get(image['url'], auth=auth)
            self._write_media(file_namespace, name, [(get_timestamp(image), r.content)])
        # aggregate all the new changes to the media_meta/_media.changes file
        self._aggregate_changes(os.path.join(self.data, "media_meta"), "_media.changes")

    def write_local_images(self, images, file_namespace):
        """
        Write images read from a copy of Mediawiki's images/ directory (see mediawiki_images.scan_images),
        including all old versions, to the file_namespace (file: by default).
        """
        seen = set()
        for image in images:
            name = self._media_name(image['name'], seen)
            if not name:
                continue
            print("Copying %s (%d versions)..." % (image['name'], len(image['versions'])))
            versions = []
            for version in image['versions']:
                with open(version['path'], "rb") as f:
                    versions.append((version['timestamp'], f.read()))
            self._write_media(file_namespace, name, versions)
        self._aggregate_changes(os.path.join(self.data, "media_meta"), "_media.changes")

    def _media_name(self, mediawiki_name, seen):
        """ Cleaned Dokuwiki media name, or None (with a warning) if it is empty or already used """
        name = make_dokuwiki_pagename(mediawiki_name)
        if not name:
            print("WARNING: Skipping image '%s', its name is empty after cleaning" % mediawiki_name)
            return None
        if name in seen:
            print("WARNING: Skipping image '%s', another image already has the Dokuwiki name '%s'" % (mediawiki_name, name))
            return None
        seen.add(name)
        return name

    def _write_media(self, file_namespace, name, versions):
        """
        Write one media file with its versions [(unix timestamp, bytes), ...] oldest first, like Dokuwiki stores them:
        the current version in data/media/, every version in data/media_attic/ (<name>.<timestamp>.<ext>) and
        one line per version in data/media_meta/<name>.changes. The current file's mtime is the last
        changelog date, otherwise Dokuwiki would treat it as an external edit.
        """
        media_id = "%s%s:%s" % (self.ns_prefix, file_namespace.lower(), name)
        id_path = media_id.replace(":", "/")
        base, ext = os.path.splitext(id_path)
        changes = []
        prev_size = 0
        prev_timestamp = None
        for index, (timestamp, data) in enumerate(versions):
            # Dokuwiki identifies revisions by their timestamp, so they must be unique and increasing
            if prev_timestamp is not None and timestamp <= prev_timestamp:
                timestamp = prev_timestamp + 1
            prev_timestamp = timestamp
            if ext:
                atticpath = os.path.join(self.data, "media_attic", names.encode_fn("%s.%d%s" % (base, timestamp, ext)))
                self._write_file(atticpath, data, timestamp)
            fields = (str(timestamp), "::1", "C" if index == 0 else "E", media_id, "",
                      "created" if index == 0 else "", "", str(len(data) - prev_size))
            changes.append("\t".join(fields) + "\n")
            prev_size = len(data)
        if not ext:
            print("WARNING: '%s' has no file extension, its old versions are not kept" % media_id)
        self._write_file(os.path.join(self.data, "media", names.encode_fn(id_path)), versions[-1][1], prev_timestamp)
        changespath = os.path.join(self.data, "media_meta", names.encode_fn(id_path) + ".changes")
        ensure_directory_exists(os.path.dirname(changespath))
        with open(changespath, "w", encoding="utf-8", newline="") as f:
            f.writelines(changes)

    @staticmethod
    def _write_file(path, data, timestamp):
        ensure_directory_exists(os.path.dirname(path))
        with open(path, "wb") as f:
            f.write(data)
        os.utime(path, (timestamp, timestamp))

    def _convert_page(self, page):
        """ Convert the supplied mediawiki page to a Dokuwiki page """
        print("Converting %d revisions of page '%s'..." %
              (len(page["revisions"]), page['title']))
        # Sanitise the mediawiki pagename to something matching the dokuwiki pagename convention
        cleaned = make_dokuwiki_pagename(page['title'])
        if not cleaned:
            print("WARNING: Skipping page '%s', its name is empty after cleaning" % page['title'])
            return
        cleaned = self.page_ids.get(cleaned, cleaned)
        full_title = self.ns_prefix + cleaned

        # Walk through the list of revisions, oldest first.
        # Revisions whose text was hidden in Mediawiki (revision deletion) have no content and are skipped,
        # importing them as empty pages would look like the page was blanked.
        revisions = []
        for revision in reversed(page["revisions"]):
            if "*" not in revision or "texthidden" in revision:
                print("WARNING: Skipping revision %s of page '%s', its text is hidden or missing" % (revision.get("timestamp", "?"), page['title']))
            else:
                revisions.append(revision)
        if not revisions:
            print("WARNING: Skipping page '%s', all revisions are hidden" % page['title'])
            return
        current_target = self.redirect_words.target(revisions[-1]["*"])
        if page.get("redirect") is not None and current_target is None:
            print("WARNING: MediaWiki marks page '%s' as a redirect to '%s', but its text does not start with a known "
                  "redirect word; add the word with --redirect_words" % (page['title'], page["redirect"]))
        if current_target is not None and self.redirects == "skip":
            print("Skipping redirect page '%s' (to '%s')" % (page['title'], current_target))
            return

        # Mediawiki pagenames can contain namespace :s, convert these to dokuwiki / paths on the filesystem (becoming : namespaces in dokuwiki).
        # File names are encoded like Dokuwiki does it (fnencode setting), e.g. for non-ASCII names with deaccent=0.
        subdir, pagename = os.path.split(names.encode_fn(full_title.replace(':','/')))
        pagedir = os.path.join(self.pages, subdir)
        metadir = os.path.join(self.meta, subdir)
        atticdir = os.path.join(self.attic, subdir)
        for d in pagedir, metadir, atticdir:
            ensure_directory_exists(d)
        prev_size = 0
        prev_timestamp = None
        self._dropped_templates = collections.Counter()
        self._expanded_templates = collections.Counter()
        for index, revision in enumerate(revisions):
            is_current = (index == len(revisions) - 1)
            is_first = (index == 0)
            timestamp = get_timestamp(revision)
            # Dokuwiki identifies revisions by their timestamp (MediaWiki can have several in one second, merged pages too)
            if prev_timestamp is not None and timestamp <= prev_timestamp:
                timestamp = prev_timestamp + 1
            prev_timestamp = timestamp
            # revisions of a merged page (see resolve_collisions) are converted with the title they had
            content = self._convert_content(revision.get("page_title", page["title"]), full_title, revision["*"], timestamp)
            # hidden comments or users have no 'comment' / 'user' key
            comment = revision.get("comment", "").replace("\t", " ").split("\n")[0]
            user = names.clean_user(revision["user"]) if revision.get("user") else ""
            if is_current and self.mark_last_revision:
                comment += LAST_REVISION_MARK
            # path to the .changes metafile
            changespath = os.path.join(metadir, "%s.changes"%pagename)
            # for current revision, create 'pages' .txt
            if is_current:
                txtpath = os.path.join(pagedir, "%s.txt"%pagename)
                with open(txtpath, "w", encoding="utf-8", newline="") as f:
                    f.write(content)
                os.utime(txtpath, (timestamp,timestamp))
            # create gzipped attic revision
            atticname = "%s.%s.txt.gz" % (pagename, timestamp)
            atticpath = os.path.join(atticdir, atticname)
            with gzip.open(atticpath, "wb") as f:
                f.write(content.encode("utf-8"))
            os.utime(atticpath, (timestamp,timestamp))
            # append entry to page's 'changes' metadata index
            # the size change is in bytes of the converted Dokuwiki page, as Dokuwiki computes it
            size = len(content.encode("utf-8"))
            with open(changespath, "w" if is_first else "a", encoding="utf-8", newline="") as f:
                changes_title = full_title.replace("/", ":")
                fields = (str(timestamp), "::1", "C" if is_first else "E", changes_title, user, comment, '', str(size - prev_size))
                print("\t".join(fields), file=f)
            prev_size = size
        if self._dropped_templates:
            print("WARNING: Page '%s' uses templates that are not in --template_replacements%s, the Markdown converter %s "
                  "(see --list_templates): %s" % (page['title'], "" if self.expander is None else " and have no template page",
                                                  "keeps them as text" if self.expander is not None and self.expander.keep_missing else "drops them", ", ".join(
                      "%s (%d of %d revisions)" % (name, count, len(revisions)) for name, count in sorted(self._dropped_templates.items()))))
        if self._expanded_templates and self.templates == "templater":
            print("WARNING: Page '%s' calls templates inside a line, a list or a table, where the templater plugin does not work; "
                  "the calls are written out with the template text: %s" % (page['title'], ", ".join(
                      "%s (%d of %d revisions)" % (name, count, len(revisions)) for name, count in sorted(self._expanded_templates.items()))))


    def _convert_content(self, title, full_title, text, timestamp):
        """ Convert the MediaWiki text of one revision to the output format """
        identifier = title + "/" + str(timestamp)
        target = self.redirect_words.target(text)
        if target is not None:
            redirect = self._plugin_redirect(title, target)
            if redirect is not None:
                return (mdcontent.MARKDOWN_MARKER + "\n" if self.markdown_marker else "") + redirect
            # converted like normal text, so special pages, files and non-ASCII ids are handled as in links
            text = mediawiki_redirects.MOVED_TEXT % {"target": target.lstrip(":")}
        if self.output_format == "markdown":
            content = self.pmw2dw_conv.pre_process_markdown(text, identifier)
            content = mdcontent.outside_verbatim(content, (_namespace_map or mediawiki_namespaces.NamespaceMap()).evaluate_ns)
            content, counts = numberof.rewrite(content, self.ns_prefix.strip(":") or None, self.numberof_plugin)
            params, calls = [], []
            if self.expander is None:
                # Pandoc drops templates silently: remember the ones left after --template_replacements
                self._dropped_templates.update({name for name in (mediawiki_templates.template_name(call, _namespace_map)
                                                                  for call in mediawiki_templates.template_calls(content)) if name})
            else:
                if title in self._template_page_titles:
                    # a template for the templater plugin: '{{{key|default}}}' -> '@key|default@'
                    content, params = mediawiki_transclusion.template_page(content)
                elif namespace_number(title) == mediawiki_transclusion.TEMPLATE_NAMESPACE:
                    content = mediawiki_transclusion.template_view(content)
                self._current_title = full_title
                content, calls, expanded, missing = self.expander.rewrite(content, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(timestamp)),
                                                                          None if title in self._template_page_titles else title)
                self._expanded_templates.update(expanded)
                self._dropped_templates.update(missing)
            content = mdcontent.convert_pagecontent(full_title, content, self.ns_prefix, self.page_ids, flavor=self.markdown_flavor,
                                                    mathjax_plugin=self.mathjax_plugin, category_tag=self._category_tag_function(),
                                                    special_target=self.special_target)
            content = re.sub(r"YAMDWETEMPLATE(\d+)X", lambda m: calls[int(m.group(1))], content)
            content = re.sub(r"YAMDWEPARAM(\d+)X", lambda m: params[int(m.group(1))], content, flags=re.IGNORECASE)
            content = numberof.restore(content, counts)
            if self.markdown_marker:
                content = mdcontent.MARKDOWN_MARKER + "\n" + content
            return content + self._topic_list(title, full_title)
        content = self.pmw2dw_conv.pre_process(text, identifier)
        content = mdcontent.outside_verbatim(content, (_namespace_map or mediawiki_namespaces.NamespaceMap()).evaluate_ns)
        content, counts = numberof.rewrite(content, self.ns_prefix.strip(":") or None, self.numberof_plugin)
        if content:  # mwlib uparser throws error if no content
            content = wikicontent.convert_pagecontent(full_title, content, self.ns_prefix, self.page_ids, self.mathjax_plugin,
                                                      category_tag=self._category_tag_function(), special_target=self.special_target)
        else:
            print(f"{title} had no content, skipping!")
        return numberof.restore(self.pmw2dw_conv.post_process(content), counts) + self._topic_list(title, full_title)

    def _category_tag_function(self):
        return self.category_tag if self.categories == "tag" else None

    def _topic_list(self, title, full_title):
        """
        For a category page with --categories tag: the tag plugin's list of the pages in the category. Only the page
        names, like MediaWiki shows them ('simplelist'): the pagelist plugin would show the creation date from the
        page metadata, which is the time of the import for imported pages.
        """
        if self.categories != "tag" or namespace_number(title) != mediawiki_namespaces.CATEGORY:
            return ""
        return "\n{{topic>%s&simplelist}}\n" % full_title

    def _plugin_redirect(self, title, target):
        """
        Page text of a redirect for the Dokuwiki pageredirect plugin, or None if the redirect is written as a link
        (--redirects link or skip, or a target the plugin cannot redirect to: special pages and files).

        The id is absolute, the plugin resolves ids without ':' relative to the current namespace. The anchor
        is lowercased like Dokuwiki's heading ids, because the plugin puts it into the URL as it is.
        In Markdown the plugin's '~~REDIRECT>id~~' would be strikethrough, so the '#redirect id' line is used.
        """
        if self.redirects != "plugin":
            return None
        if namespace_number(target) in (mediawiki_namespaces.SPECIAL, mediawiki_namespaces.MEDIA, mediawiki_namespaces.FILE):
            print("WARNING: Redirect of page '%s' to '%s' is written as a link, the pageredirect plugin only redirects to pages" % (title, target))
            return None
        page_id = mdcontent.page_link(target.lstrip(":"), {"prefix": self.ns_prefix, "page_ids": self.page_ids})
        page_id, sep, anchor = page_id.partition("#")
        page_id += sep + anchor.lower()
        if self.output_format == "markdown":
            return "#redirect %s\n" % page_id
        return "~~REDIRECT>%s~~\n" % page_id

    def _aggregate_changes(self, metadir, aggregate):
        """
        Rebuild the wiki-wide changelong from meta/ to meta/_dokuwiki.changes or
        from media_meta to media_meta/_media.changes

        This is a Pythonified version of https://www.dokuwiki.org/tips:Recreate_Wiki_Change_Log
        """
        lines = []
        for root, dirs, files in os.walk(metadir):
            for changesfile in files:
                if changesfile == aggregate or not changesfile.endswith(".changes"):
                    continue
                with open(os.path.join(root,changesfile), "r", encoding="utf-8", newline="") as f:
                    lines += f.readlines()
        lines = sorted(lines, key=lambda r: int(r.split("\t")[0]))
        ensure_directory_exists(metadir)
        with open(os.path.join(metadir, aggregate), "w", encoding="utf-8", newline="") as f:
            f.writelines(lines)

    def fixup_permissions(self):
        """ Fix permissions under the data directory

        This means applying the data directory's permissions and ownership to all underlying parts.

        If this fails due to insufficient privileges then it just prints a warning and continues on.
        """
        stat = os.stat(self.data)
        try:
            for root, dirs, files in os.walk(self.data):
                for name in files:
                    path = os.path.join(root, name)
                    os.chmod(path, stat.st_mode & 0o666)
                    os.chown(path, stat.st_uid, stat.st_gid)
                for name in dirs:
                    path = os.path.join(root, name)
                    os.chmod(path, stat.st_mode)
                    os.chown(path, stat.st_uid, stat.st_gid)

        except OSError:
            print("WARNING: Failed to set permissions under the data directory (not owned by process?) May need to be manually fixed.")

    def invalidate_cache(self):
        """ Invalidate cached pages by updating modification date of a config file

        If this fails due to insufficient privileges then it just prints a warning and continues on.
        """
        confpath = os.path.join(self.root, "conf", "local.php")
        try:
            os.utime(confpath, None)
        except OSError:
            print(CACHE_WARNING_MSG % confpath)

OUTPUT_FORMATS = ("dokuwiki", "markdown")

LAST_REVISION_MARK = " + move from mediawiki to dokuwiki"

CACHE_WARNING_MSG = """WARNING: Failed to invalidate page cache by updating config file timestamp.
If pre-existing pages exist in Dokuwiki, run the following command (with sufficient privileges):
  touch "%s"
"""

def get_timestamp(node):
    """
    Return a dokuwiki-Compatible Unix int timestamp for a mediawiki API page/image/revision
    """
    dt = simplemediawiki.MediaWiki.parse_date(node['timestamp'])
    return int(calendar.timegm(dt.utctimetuple()))

def ensure_directory_exists(path):
    if not os.path.isdir(path):
        os.makedirs(path)

# MediaWiki namespaces of the source wiki (see set_namespaces); None means titles are used as they are
_namespace_map = None
_namespace_names = "localized"


def set_namespaces(namespace_map, namespace_names="localized"):
    """ Set how MediaWiki namespace prefixes in page titles and links are written (see make_dokuwiki_pagename) """
    global _namespace_map, _namespace_names
    if namespace_names not in mediawiki_namespaces.NAMES_MODES:
        raise RuntimeError("Unknown namespace names mode '%s' (supported: %s)" % (namespace_names, ", ".join(mediawiki_namespaces.NAMES_MODES)))
    _namespace_map = namespace_map
    _namespace_names = namespace_names


def namespace_number(mediawiki_name):
    """ MediaWiki namespace number of a title or link target ('Spezial:Suche' -> -1), 0 for the main namespace """
    namespace_map = _namespace_map or mediawiki_namespaces.NamespaceMap()
    return namespace_map.split(mediawiki_name.lstrip(":"))[0]


def make_namespace_prefix(namespace):
    """
    Return the cleaned id prefix for a target namespace, e.g. "intern" -> "intern:", "Intern/Old" -> "intern:old:".
    None or "" means no prefix.
    """
    if not namespace:
        return ""
    parts = [names.clean_id(part.strip()).strip("_") for part in re.split(r"[:/]", namespace)]
    parts = [part for part in parts if part]
    if not parts:
        raise RuntimeError("Invalid namespace '%s'" % namespace)
    return ":".join(parts) + ":"

# Left-to-right/right-to-left marks and embeddings (U+200E, U+200F, U+202A-U+202E), often pasted in by
# accident; MediaWiki removes them from titles (MediaWikiTitleCodec::splitTitleString)
_DIRECTION_MARKS = re.compile("[\u200e\u200f\u202a-\u202e]+")

def _current_text(page):
    for revision in page.get("revisions", []):  # newest first
        if "*" in revision and "texthidden" not in revision:
            return revision["*"]
    return ""


def resolve_collisions(pages, page_id, redirect_target, first_letter=True):
    """
    Pages that get the same Dokuwiki id (titles that differ only in case, umlaut spelling or removed
    characters) would overwrite each other. Returns (pages, messages):
    - a page whose current revision redirects to its twin is not exported (it would redirect to itself)
    - with first_letter (the wiki capitalizes the first letter of titles), a page whose title starts with a
      lowercase letter is not exported if its twin has the capitalized title: MediaWiki shows the twin
      for both (such pages are left over from old MediaWiki versions)
    - the remaining pages of one id are merged: one page with the revisions of all of them, ordered by
      time, under the title of the page with the newest revision (each revision keeps its title in "page_title")
    page_id(title) -> Dokuwiki id, redirect_target(text) -> redirect target or None
    """
    groups = collections.OrderedDict()
    for page in pages:
        groups.setdefault(page_id(page["title"]) or id(page), []).append(page)
    result, messages = [], []
    namespace_map = _namespace_map or mediawiki_namespaces.NamespaceMap()
    for key, group in groups.items():
        if len(group) > 1:
            redirects = [p for p in group if page_id(redirect_target(_current_text(p)) or "") == key]
            if len(redirects) < len(group):
                for p in redirects:
                    messages.append("Skipping redirect page '%s' to '%s', both have the Dokuwiki id '%s'" % (
                        p["title"], redirect_target(_current_text(p)).strip(), key))
                group = [p for p in group if p not in redirects]
        if len(group) > 1 and first_letter:
            titles = {p["title"] for p in group}
            lowercase = []
            for p in group:
                number, rest = namespace_map.split(p["title"])
                prefix = p["title"][:len(p["title"]) - len(rest)]
                capitalized = prefix + rest[:1].upper() + rest[1:]
                if rest[:1].islower() and capitalized in titles:
                    lowercase.append(p)
                    messages.append("WARNING: Skipping page '%s', MediaWiki shows '%s' for this title (first letter), both have "
                                    "the Dokuwiki id '%s'" % (p["title"], capitalized, key))
            group = [p for p in group if p not in lowercase]
        if len(group) > 1:
            newest = max(group, key=lambda p: max((r.get("timestamp", "") for r in p["revisions"]), default=""))
            merged = dict(newest)
            merged["revisions"] = sorted(({**r, "page_title": p["title"]} for p in group for r in p["revisions"]),
                                         key=lambda r: r.get("timestamp", ""), reverse=True)
            merged["merged_titles"] = [p["title"] for p in group if p is not newest]
            messages.append("WARNING: Pages %s have the same Dokuwiki id '%s', their revisions are merged into one page "
                            "history under '%s'" % (", ".join("'%s'" % p["title"] for p in group), key, newest["title"]))
            group = [merged]
        result.extend(group)
    return result, messages


def make_dokuwiki_pagename(mediawiki_name):
    """
    Convert a canonical mediawiki pagename to a dokuwiki pagename

    Subpages ('/') and namespaces (':') both become Dokuwiki namespaces. The result is cleaned
    with Dokuwiki's own cleanID() rules (see names.py), which also lowercases it, removes leading
    and trailing ':', '_', '.', '-' and collapses separators. An empty result is possible.

    A MediaWiki namespace prefix ('Benutzer:Alice') is written localized or canonical, see set_namespaces.
    Invisible text direction marks are removed first, like MediaWiki does for titles and link targets.
    """
    mediawiki_name = _DIRECTION_MARKS.sub("", mediawiki_name)
    if _namespace_map is not None:
        mediawiki_name = _namespace_map.title(mediawiki_name, _namespace_names)
    return names.clean_id(mediawiki_name.replace("/", ":"))

def make_dokuwiki_heading_id(mw_heading_name):
    """
    Convert a Mediawiki internal anchor heading link to the Dokuwiki anchor heading link id

    Equivalent function in dokuwiki is _headerToLink in inc/parser/xhtml.php
    which calls sectionID in inc/pageutils.php
    """
    result = names.clean_id(mw_heading_name, True)
    result = re.sub(r'[:.]', '', result)

    nums_stripped = result.lstrip("0123456789_-")
    if len(nums_stripped):
        return nums_stripped
    else:
        return "section"+re.sub(r"[^0-9]+", "", result)

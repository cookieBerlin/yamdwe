# Partial MediaWiki to DokuWiki conversion
import os.path
import re
import json

# All the arguments for running pmw2dy
class pmw2dw_args():
	#   Change these as necessary
	# File containg one json object to use as replacements, key being old, value being new.
	# None means no template replacement (set with the --template_replacements option)
	template_replacements_filename: str | None = None
	# Keep mediawiki tables, if using a plugin in dokuwiki such as exttab3
	keep_tables: bool = True
	# What replacements will be made within the table string, since they won't be handled by the parser.
	in_table_style_replacements: list[tuple[str, str]] = [("'''", "**"), ("''", "//")]  # '''
	# Other replacements to make within the mediawiki content
	other_html_replacements: list[tuple[str, str]] = [("<BR>", r"\\ "), ("<BR/>", r"\\ "), ("<BR />", r"\\ "), ("<U>", "__"), ("</U>", "__")]
	# What localized internal link prefixes need to be renamed to their canonical (English) names,
	# e.g. { "Datei": "File", "Bild": "Image", "Kategorie": "Category" } (set with the --link_mapping option)
	link_mappings: dict[str, str] = {}
	#   These are probably fine as is
	# Special markers to denote where the mediawiki table strings go
	tables_start_marker: str = '<__pmw2dw_table>'
	tables_end_marker: str = '</__pmw2dw_table>'

# Main class to actually do all the substitutions & stuff
class pmw2dw_converter():
	def __init__(self, args: pmw2dw_args):
		# For replacing template contents
		self.template_replacements: dict[str, str] | None = None
		if args.template_replacements_filename:
			if not os.path.isfile(args.template_replacements_filename):
				raise RuntimeError(f"Template replacements file '{args.template_replacements_filename}' not found")
			with open(args.template_replacements_filename, mode='r', encoding="utf-8") as f:
				self.template_replacements = json.load(f)
		# For keeping mediawiki-formtted tables
		self.table_contents: list[str] | None = None
		# For fixing ArticleLinks into ImageLinks or CategoryLinks
		self.link_maps: list[tuple[re.Pattern, str]] = []
		for in_txt, out_txt in args.link_mappings.items():
			# Only the prefix right after '[[' is replaced (also '[[:Prefix:...]]', which links to e.g. a category
			# page instead of categorizing). MediaWiki namespace names are case-insensitive.
			# spaces and underscores are the same in MediaWiki names ('Benutzer_Diskussion' = 'Benutzer Diskussion')
			name_pattern: str = "[ _]+".join(re.escape(part) for part in re.split(r"[ _]+", in_txt.strip()))
			regex_pattern: re.Pattern = re.compile(r"\[\[(\s*:?\s*)" + name_pattern + r"\s*:", re.IGNORECASE)
			replacement: str = "[[" + r"\1" + out_txt.replace("\\", "\\\\") + ":"
			self.link_maps.append( (regex_pattern, replacement) )
		# For use of our methods
		self.case_id: str = ""
		self.args: pmw2dw_args = args

	# Separate tables from mediawiki string
	def separate_tables(self, content: str) -> str:
		if not self.args.keep_tables:
			return content
		# like MediaWiki, '{|' and '|}' only start and end a table at the start of a line, so '|}' in
		# templates like {{X|a|}} does not count
		slice_locs = find_nested_blocks('{|', '|}', content, self.case_id, line_start=True)
		not_tables: list[str] = []
		self.table_contents = []
		prev_end: int = 0
		for counter, splits in enumerate(slice_locs):
			start: int = splits[0]
			end: int = splits[1]
			not_tables.append(content[prev_end:start])
			not_tables.append(self.args.tables_start_marker + str(counter) + self.args.tables_end_marker)
			prev_end = end
			table: str = content[start:end]
			for repl in self.args.in_table_style_replacements:
				# non-greedy, so '''a''' and '''b''' are two bold parts and not one
				pattern = re.escape(repl[0]) + '(.+?)' + re.escape(repl[0])
				replacement = repl[1] + r'\1' + repl[1]
				table = re.sub(pattern, replacement, table)
			# Tables may also contain templates
			table = self.replace_templates(table)
			self.table_contents.append(table)
		not_tables.append(content[prev_end:])
		return "".join(not_tables)

	# Join mediawiki tables back in to dokuwiki string
	def join_tables_back_in(self, content: str) -> str:
		if not self.args.keep_tables:
			return content
		regex = self.args.tables_start_marker + '([0-9]+)' + self.args.tables_end_marker
		def get_table(matchobj):
			return self.table_contents[int(matchobj.group(1))]
		return re.sub(regex, get_table, content)

	# Replacing locally translated link types to en versions
	def replace_links(self, content: str) -> str:
		for regex_pattern, replacement in self.link_maps:
			content = regex_pattern.sub(replacement, content)
		return content

	# Replace templates with what should be acceptable dokuwiki files
	def replace_templates(self, content: str) -> str:
		if '{{' not in content or not self.template_replacements:
			return content
		for old_templ, new_file in self.template_replacements.items():
			content = content.replace(old_templ, new_file)
		return content

	# Replace any other html stuff
	def replace_other_html(self, content: str) -> str:
		for old_templ, new_file in self.args.other_html_replacements:
			content = content.replace(old_templ, new_file)
		return content

	# The order here matters, as separating tables removes them from
	# the string that will be parsed and converted to dokuwiki markup
	def pre_process(self, content: str, identifier: str) -> str:
		self.case_id = identifier
		content = self.separate_tables(content)
		content = self.replace_templates(content)
		content = self.replace_links(content)
		return content

	# For the Markdown output only the parts that do not produce Dokuwiki syntax are used:
	# template replacement and the mapping of localized link prefixes
	def pre_process_markdown(self, content: str, identifier: str) -> str:
		self.case_id = identifier
		content = self.replace_templates(content)
		content = self.replace_links(content)
		self.case_id = ""
		return content

	def post_process(self, content: str) -> str:
		content = self.join_tables_back_in(content)
		content = self.replace_other_html(content)
		self.case_id = ""
		return content


# A function to find top-level blocks from text,
# with possible inner nested blocks left within the top-level ones.
# line_start: only count start strings at the start of a line (after spaces, tabs or ':' indentation)
# and end strings at the start of a line (after spaces or tabs), like MediaWiki's table syntax.
def find_nested_blocks(start: str, end: str, text: str, identifier: str, line_start: bool = False) -> list[int]:
	if start == end:
		# Could raise some Exception at these, being lazy for now.
		print(f"Block start and end cannot be same! ({identifier})")
		return []
	
	# Function for finding all locations of substrings.
	# Does not find overlapping strings.
	def find_all(pattern: str, allowed_before: str):
		ind: int = text.find(pattern)
		while ind != -1:
			before: str = text[text.rfind("\n", 0, ind) + 1:ind]
			if not line_start or before.strip(allowed_before) == "":
				yield ind
			ind = text.find(pattern, ind+len(pattern))
	
	starts: list[int] = list(find_all(start, " \t:"))
	ends: list[int] = list(find_all(end, " \t"))
	if len(starts) != len(ends):
		print(f"WARNING: MediaWiki tables of '{identifier}' are not kept: {len(starts)} times '{start}' but {len(ends)} times '{end}'")
		return []
	elif not starts:
		return []
	lengths: int = len(starts)
	#print(f"DEBUG, lengths: {lengths}, starts: {starts}, ends: {ends}")
	results: list[int] = []
	s: int = 0
	e: int = 0
	depth_count: int = 0
	outermost_start: int | None = None
	while True:
		start_loc: int = starts[s] if s < lengths else len(text)+1
		end_loc: int = ends[e] if e < lengths else len(text)+1
		#print(f"DEBUG, s[{s}]tart_loc: {start_loc}, e[{e}]nd_loc: {end_loc}, depth: {depth_count}")
		if start_loc < end_loc:
			if depth_count == 0:
				outermost_start = start_loc
			depth_count += 1
			s += 1
		else:  # start_loc > end_loc: the start and end strings differ, so they never begin at the same place
			depth_count -= 1
			if depth_count < 0:
				print(f"WARNING: MediaWiki tables of '{identifier}' are not kept: '{end}' before its '{start}'")
				return []
			elif depth_count == 0:
				results.append( (outermost_start, end_loc + len(end)) )
				outermost_start = None
			else:
				pass  # Decreasing depth, everything Ok.
			e += 1
		if s >= lengths and e >= lengths:
			break
	return results


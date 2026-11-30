# Markdown reference cases

Reference cases for the Markdown output (`--format markdown`), checked by `tests/mdcontent_tests.py`.

Each directory contains `mediawiki.txt` (input), `markdown.txt` (expected output for DokuWiki's own Markdown, `--markdown_flavor core`) and `commonmark.txt` (expected output for the commonmark plugin, `--markdown_flavor commonmark`). The cases are converted as page `test` in the root namespace, with `Main Page` as the main page (exported as `start`).

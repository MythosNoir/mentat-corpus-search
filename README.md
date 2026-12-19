# Mentat

Mentat is a local desktop research tool for searching Markdown corpora. It
builds and updates a separate search database, and provides tools to review
passages, compare books, save research material, and export results.

## Features

- Search a folder of Markdown files.
- Build and update a separate local search database.
- Search with Single term, Term map, or Proximity modes.
- Use whole-word, phrase, and wildcard matching, exclusions, and Boolean
  expressions.
- Search the whole corpus or selected books.
- Review source locations and passage context.
- Compare books and explore Term-map results.
- Save searches, book notes, tags, and passage collections.
- Export results as Markdown, CSV, or HTML.
- Switch between light and dark themes.

## Requirements

- Windows
- Python 3.15
- Tkinter available in the Python installation

## Run from source

Run this from the repository root:

`py -3.15 -m corpus_search.main`

## Your corpus and database

Mentat uses your local Markdown corpus and a separate local search database.
Neither is included in this repository. On first use, choose the corpus and
database folders with the Browse buttons. Mentat saves those folder choices
locally.

The search database can be substantially larger than the Markdown files it
indexes. Keep it outside the repository and do not commit it.

## Privacy

This repository contains Mentat's source code, not your books, corpus, search
database, notes, or exports. Review any logs or reports before sharing them,
as they may contain local paths or research details.

## License

Mentat is released under the MIT License. See `LICENSE`.

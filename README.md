# Mentat

                .
              /=\\
             /===\ \
            /=====\' \
           /=======\'' \
          /=========\ ' '\
         /===========\''   \
        /=============\ ' '  \
       /===============\   ''  \
      /=================\' ' ' ' \
     /===================\' ' '  ' \
    /=====================\' '   ' ' \
   /=======================\  '   ' /
  /=========================\   ' /
 /===========================\'  /
/=============================\/


Mentat is a local desktop research tool for searching Markdown corpora. It
builds and updates a separate search database, and provides tools to review
passages, compare books, save research material, and export results.

## Features

- Search a folder of Markdown files.
- Build and update a separate local search database.
- Search with Single term, Term map, or Proximity modes.
    - Single term will find all instances of the search words and phrases you've entered. You can browse the results and export in the Explore tab.
    - Term map will find the number of times a search word or phrase you've entered appears in your corpus database.
    - Proximity mode is a fast way to find words or phrases within a certain number of lines of each other. 
- Use whole-word, phrase, and wildcard matching, exclusions, and Boolean
  expressions.
- Search the whole corpus or selected books.
- Review source locations and passage context.
- Compare books and explore Term-map results.
- Save searches, book notes, tags, and passage collections.
- Export results as Markdown, CSV, or HTML.
- Switch between light and dark themes.
- NOTE: Mentat is built to work with Markdown; you can find a eBook to Markdown converter here: 

## Requirements

- Python 3.15
- Tkinter available in the Python installation

## Run from source

Windows users: Run this from the repository root:

`py -3.15 -m corpus_search.main`

macOS / Linux users: Run this from the repository root:

`python3.15 -m corpus_search.main`

NOTE: app is untested in macOS / Linux; if you find bugs please let me know. 

## Your corpus and database

Mentat uses your local Markdown corpus and a separate local search database.
Neither is included in this repository. On first use, choose the corpus and
database folders with the Browse buttons. Mentat saves those folder choices
locally.

The search database can be substantially larger than the Markdown files it
indexes, usually at least 3x larger; keep this in mind for disk space. :) 

## License

Mentat is released under the MIT License. See `LICENSE`.

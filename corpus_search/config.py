from pathlib import Path

DEFAULT_CORPUS_DIR = ""
DEFAULT_EXPORT_DIR = Path.home()
DEFAULT_WINDOW = 50
DEFAULT_CONTEXT = 3
APP_DATA_FILE = Path.home() / ".corpus_search_gui.json"
COLLECTIONS_FILE = Path.home() / ".corpus_search_collections.json"
MAX_HISTORY = 30
INDEX_FILENAME = "corpus_search_index.sqlite3"
INDEX_SCHEMA_VERSION = "3"

THEMES = {
    "Light": {
        "paper": "#C0C0C0",
        "panel": "#D2D2D2",
        "paper_dark": "#AAAAAA",
        "ink": "#080D08",
        "muted": "#263B29",
        "green": "#008000",
        "green_dark": "#006000",
        "white": "#F0F0F0",
        "line": "#008000",
        "select_bg": "#72C875",
        "select_fg": "#000000",
        "tree_none": "#D0D0D0",
        "tree_low": "#C8DFC7",
        "tree_medium": "#B1D1B0",
        "tree_high": "#98C498",
    },
    "Dark": {
        "paper": "#020502",
        "panel": "#050805",
        "paper_dark": "#0A100A",
        "ink": "#72D477",
        "muted": "#55B85E",
        "green": "#72D477",
        "green_dark": "#42A84D",
        "white": "#050805",
        "line": "#5DBE63",
        "select_bg": "#72D477",
        "select_fg": "#020502",
        "tree_none": "#090F09",
        "tree_low": "#122015",
        "tree_medium": "#1B2D1D",
        "tree_high": "#254027",
    },
}

COLORS = THEMES["Light"]
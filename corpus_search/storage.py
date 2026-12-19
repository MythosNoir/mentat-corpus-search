import json

from .config import APP_DATA_FILE, COLLECTIONS_FILE


def load_collections():
    """Load passage collections from a separate file, not the search index."""
    try:
        data = json.loads(COLLECTIONS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("collections"), list):
            return data["collections"]
    except (OSError, json.JSONDecodeError):
        pass
    return []


def save_collections(collections):
    """Atomically save collections outside the corpus search index."""
    COLLECTIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = COLLECTIONS_FILE.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(
            {"collections": collections},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    temporary.replace(COLLECTIONS_FILE)


def load_app_data():
    try:
        data = json.loads(APP_DATA_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("history", [])
            data.setdefault("saved_searches", [])
            data.setdefault("books", {})
            data.setdefault("index_dir", "")
            data.setdefault("theme", "Light")
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {
        "history": [],
        "saved_searches": [],
        "books": {},
        "index_dir": "",
        "theme": "Light",
    }


def save_app_data(data):
    """Write app data through a temporary file."""
    try:
        APP_DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = APP_DATA_FILE.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary.replace(APP_DATA_FILE)
    except OSError as error:
        raise OSError(f"Could not save app data: {error}") from error
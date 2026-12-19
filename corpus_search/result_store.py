"""Per-search temporary SQLite storage for results and comparison rows."""

import json
import os
from pathlib import Path
import sqlite3
import tempfile


class SearchResultStore:
    """Temporary result database, separate from the persistent corpus index.

    Result and Term-map comparison metadata are stored as JSON payloads.
    Pages and exports are read in bounded batches. Source context is not
    stored here: fetch it from the persistent index when needed.

    The owner must eventually call close(delete=True). A worker may close
    its connection with delete=False before transferring the file path to
    the GUI.
    """

    def __init__(self, directory=None):
        fd, filename = tempfile.mkstemp(
            prefix="corpus_search_results_",
            suffix=".sqlite3",
            dir=str(directory) if directory is not None else None,
        )
        os.close(fd)
        self.path = Path(filename)
        self.connection = sqlite3.connect(str(self.path))
        self.closed = False
        self._create_tables()

    @classmethod
    def open_existing(cls, path):
        """Open a worker-created temporary result database."""
        instance = cls.__new__(cls)
        instance.path = Path(path)
        if not instance.path.is_file():
            raise FileNotFoundError(
                f"Temporary search result store not found: {instance.path}"
            )
        instance.connection = sqlite3.connect(str(instance.path))
        instance.closed = False
        # This is the per-search store, not the persistent corpus index.
        # Ensure the sort helper table exists when opening a store created by
        # this version of the application.
        instance._ensure_comparison_sort_table()
        return instance

    def _create_tables(self):
        self.connection.execute(
            "CREATE TABLE results ("
            "result_id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "payload TEXT NOT NULL)"
        )
        self.connection.execute(
            "CREATE TABLE comparison_rows ("
            "row_id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "payload TEXT NOT NULL)"
        )
        self._ensure_comparison_sort_table()
        self.connection.commit()

    def _ensure_comparison_sort_table(self):
        """Create sortable metadata for comparison pages.

        Counts are normalized only in this disposable per-search database.
        The persistent index schema is not involved or changed.
        """
        self.connection.execute(
            "CREATE TABLE IF NOT EXISTS comparison_sort ("
            "row_id INTEGER NOT NULL, "
            "term TEXT NOT NULL, "
            "lines INTEGER NOT NULL, "
            "occurrences INTEGER NOT NULL, "
            "PRIMARY KEY(row_id, term))"
        )
        self.connection.execute(
            "CREATE INDEX IF NOT EXISTS comparison_sort_term_counts "
            "ON comparison_sort(term, lines, occurrences, row_id)"
        )

    @staticmethod
    def _json_default(value):
        if isinstance(value, Path):
            return str(value)
        if isinstance(value, set):
            return sorted(value)
        raise TypeError(
            f"Object of type {type(value).__name__} is not JSON serializable."
        )

    @staticmethod
    def _restore_result(payload, result_id=None):
        result = json.loads(payload)
        if "path" in result:
            result["path"] = Path(result["path"])
        if "highlighted" in result:
            result["highlighted"] = set(result["highlighted"])
        result["lines"] = {}
        if result_id is not None:
            result["_result_id"] = result_id
        return result

    @staticmethod
    def _restore_comparison(payload, row_id=None):
        row = json.loads(payload)
        if "path" in row:
            row["path"] = Path(row["path"])
        if row_id is not None:
            row["_comparison_id"] = row_id
        return row

    def _ensure_open(self):
        if self.closed:
            raise RuntimeError("The temporary search result store is closed.")

    def append_result(self, result):
        """Append one metadata record and return its 1-based result ID."""
        self._ensure_open()
        record = dict(result)
        record.pop("lines", None)
        record.pop("_result_id", None)
        payload = json.dumps(
            record,
            ensure_ascii=False,
            default=self._json_default,
            separators=(",", ":"),
        )
        cursor = self.connection.execute(
            "INSERT INTO results(payload) VALUES(?)",
            (payload,),
        )
        return cursor.lastrowid

    def append_comparison_row(self, row):
        """Append one comparison row and return its 1-based database ID."""
        self._ensure_open()
        record = dict(row)
        record.pop("_comparison_id", None)
        payload = json.dumps(
            record,
            ensure_ascii=False,
            default=self._json_default,
            separators=(",", ":"),
        )
        cursor = self.connection.execute(
            "INSERT INTO comparison_rows(payload) VALUES(?)",
            (payload,),
        )
        row_id = cursor.lastrowid

        # Keep only sortable count values in the helper table. The complete
        # comparison record remains in its JSON payload for display/export.
        counts = record.get("counts", {})
        self.connection.executemany(
            "INSERT INTO comparison_sort"
            "(row_id, term, lines, occurrences) VALUES(?, ?, ?, ?)",
            (
                (
                    row_id,
                    str(term),
                    int(values.get("lines", 0)),
                    int(values.get("occurrences", 0)),
                )
                for term, values in counts.items()
            ),
        )
        return row_id

    def commit(self):
        self._ensure_open()
        self.connection.commit()

    @property
    def result_count(self):
        self._ensure_open()
        return self.connection.execute(
            "SELECT COUNT(*) FROM results"
        ).fetchone()[0]

    @property
    def comparison_count(self):
        self._ensure_open()
        return self.connection.execute(
            "SELECT COUNT(*) FROM comparison_rows"
        ).fetchone()[0]

    def get_results(self, offset, limit):
        """Return one page of result metadata."""
        self._ensure_open()
        if offset < 0 or limit < 0:
            raise ValueError("Page offset and size must be non-negative.")
        rows = self.connection.execute(
            "SELECT result_id, payload FROM results "
            "ORDER BY result_id LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return [
            self._restore_result(payload, result_id)
            for result_id, payload in rows
        ]

    def get_result(self, result_id):
        """Return one result by its database ID, or None if absent."""
        self._ensure_open()
        row = self.connection.execute(
            "SELECT result_id, payload FROM results WHERE result_id=?",
            (result_id,),
        ).fetchone()
        if row is None:
            return None
        return self._restore_result(row[1], row[0])

    def iter_results(self, batch_size=100):
        """Yield all results in bounded batches for full-result exports."""
        self._ensure_open()
        if batch_size < 1:
            raise ValueError("Batch size must be at least 1.")

        cursor = self.connection.execute(
            "SELECT result_id, payload FROM results ORDER BY result_id"
        )
        while True:
            rows = cursor.fetchmany(batch_size)
            if not rows:
                break
            for result_id, payload in rows:
                yield self._restore_result(payload, result_id)

    def get_comparison_rows(
        self,
        offset,
        limit,
        sort_column=None,
        descending=False,
    ):
        """Return one comparison page, optionally sorted across all rows.

        sort_column may be:
        - None: retain insertion order;
        - "book": sort by the stored path;
        - "total": sort by total matching lines, then occurrences;
        - a term name: sort by that term's matching lines, then occurrences.

        For numeric sorts, equal counts are ordered by book path and then
        row ID. For Book sorting, row ID is the stable tie-breaker.
        """
        self._ensure_open()
        if offset < 0 or limit < 0:
            raise ValueError("Page offset and size must be non-negative.")

        if sort_column is None:
            rows = self.connection.execute(
                "SELECT row_id, payload FROM comparison_rows "
                "ORDER BY row_id LIMIT ? OFFSET ?",
                (limit, offset),
            )
        elif sort_column == "book":
            direction = "DESC" if descending else "ASC"
            rows = self.connection.execute(
                "SELECT row_id, payload FROM comparison_rows "
                "ORDER BY "
                "lower(json_extract(payload, '$.path')) "
                f"{direction}, row_id ASC LIMIT ? OFFSET ?",
                (limit, offset),
            )
        elif sort_column == "total":
            direction = "DESC" if descending else "ASC"
            rows = self.connection.execute(
                "SELECT row_id, payload FROM comparison_rows "
                "ORDER BY "
                "CAST(json_extract(payload, '$.total_lines') AS INTEGER) "
                f"{direction}, "
                "CAST(json_extract(payload, '$.total_occurrences') AS INTEGER) "
                f"{direction}, "
                "lower(json_extract(payload, '$.path')) ASC, "
                "row_id ASC LIMIT ? OFFSET ?",
                (limit, offset),
            )
        else:
            direction = "DESC" if descending else "ASC"
            rows = self.connection.execute(
                "SELECT cr.row_id, cr.payload "
                "FROM comparison_rows AS cr "
                "LEFT JOIN comparison_sort AS cs "
                "ON cs.row_id = cr.row_id AND cs.term = ? "
                "ORDER BY "
                f"COALESCE(cs.lines, 0) {direction}, "
                f"COALESCE(cs.occurrences, 0) {direction}, "
                "lower(json_extract(cr.payload, '$.path')) ASC, "
                "cr.row_id ASC LIMIT ? OFFSET ?",
                (str(sort_column), limit, offset),
            )

        return [
            self._restore_comparison(payload, row_id)
            for row_id, payload in rows
        ]

    def iter_comparison_rows(self, batch_size=100):
        """Yield comparison rows in bounded batches for exports."""
        self._ensure_open()
        if batch_size < 1:
            raise ValueError("Batch size must be at least 1.")

        cursor = self.connection.execute(
            "SELECT row_id, payload FROM comparison_rows ORDER BY row_id"
        )
        while True:
            rows = cursor.fetchmany(batch_size)
            if not rows:
                break
            for row_id, payload in rows:
                yield self._restore_comparison(payload, row_id)

    def close(self, delete=True):
        """Close the connection and optionally delete the temporary files."""
        if not self.closed:
            self.closed = True
            try:
                self.connection.close()
            finally:
                if delete:
                    self._delete_files()
        elif delete:
            self._delete_files()

    def _delete_files(self):
        for candidate in (
            self.path,
            Path(str(self.path) + "-wal"),
            Path(str(self.path) + "-shm"),
            Path(str(self.path) + "-journal"),
        ):
            try:
                candidate.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                # Best-effort cleanup; do not mask an active exception.
                pass

    def __enter__(self):
        self._ensure_open()
        return self

    def __exit__(self, _exception_type, _exception, _traceback):
        self.close(delete=True)
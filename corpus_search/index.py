import re
import sqlite3
from pathlib import Path

from .config import INDEX_FILENAME, INDEX_SCHEMA_VERSION


def get_markdown_files(corpus_dir):
    """Return Markdown files recursively, regardless of extension casing."""
    return sorted(
        (
            path.resolve()
            for path in corpus_dir.rglob("*")
            if path.is_file() and path.suffix.casefold() == ".md"
        ),
        key=lambda path: str(path).casefold(),
    )


def read_file(path):
    """Return (text, None) or (None, error_message)."""
    try:
        return path.read_text(encoding="utf-8", errors="replace"), None
    except OSError as error:
        return None, str(error)


class SearchIndex:
    """
    SQLite line-level index.

    line_fts indexes words. Python applies the exact search pattern to
    candidate lines. No trigram index is created.

    Phrase searches use the least-common whole word in the phrase as the
    candidate lookup. Phrase matching requires word boundaries, which
    ensures the chosen word occurs as a separate FTS token in every matching
    line. Wildcard searches fall back to scanning the selected scope.
    """

    def __init__(self, index_dir):
        self.index_dir = Path(index_dir).expanduser().resolve()
        self.db_path = self.index_dir / INDEX_FILENAME
        self.connection = None
        self.trigram_available = False

    def open(self):
        self.index_dir.mkdir(parents=True, exist_ok=True)
        try:
            self.connection = sqlite3.connect(str(self.db_path))
            self.connection.execute("PRAGMA journal_mode=WAL")
            self.connection.execute("PRAGMA synchronous=NORMAL")
            self.connection.execute("PRAGMA cache_size=-65536")
            self.connection.execute("PRAGMA temp_store=MEMORY")
            self._create_schema()
        except sqlite3.DatabaseError as error:
            self.close()
            raise RuntimeError(
                f"Could not open or create the search index: {error}"
            ) from error

    def close(self):
        if self.connection is not None:
            self.connection.close()
            self.connection = None

    def _create_schema(self):
        db = self.connection
        db.execute(
            "CREATE TABLE IF NOT EXISTS index_meta "
            "(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        version_row = db.execute(
            "SELECT value FROM index_meta WHERE key='schema_version'"
        ).fetchone()
        old_version = version_row[0] if version_row else None

        # Earlier versions used incompatible index structures.
        if old_version != INDEX_SCHEMA_VERSION:
            for trigger in (
                "indexed_lines_ai",
                "indexed_lines_ad",
                "indexed_lines_au",
                "indexed_lines_tri_ai",
                "indexed_lines_tri_ad",
                "indexed_lines_tri_au",
            ):
                db.execute(f"DROP TRIGGER IF EXISTS {trigger}")
            db.execute("DROP TABLE IF EXISTS line_trigram")
            db.execute("DROP TABLE IF EXISTS line_fts")
            db.execute("DROP TABLE IF EXISTS indexed_lines")
            db.execute("DROP TABLE IF EXISTS indexed_files")
            db.execute("DROP TABLE IF EXISTS documents")
            db.execute(
                "INSERT OR REPLACE INTO index_meta(key, value) "
                "VALUES('schema_version', ?)",
                (INDEX_SCHEMA_VERSION,),
            )
            db.commit()

        db.execute(
            "CREATE TABLE IF NOT EXISTS indexed_files ("
            "file_id INTEGER PRIMARY KEY, "
            "path TEXT NOT NULL UNIQUE, "
            "mtime_ns INTEGER NOT NULL, "
            "size INTEGER NOT NULL, "
            "line_count INTEGER NOT NULL DEFAULT 0)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS indexed_lines ("
            "line_id INTEGER PRIMARY KEY, "
            "file_id INTEGER NOT NULL, "
            "line_number INTEGER NOT NULL, "
            "body TEXT NOT NULL, "
            "UNIQUE(file_id, line_number))"
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS indexed_lines_file_line "
            "ON indexed_lines(file_id, line_number)"
        )

        try:
            db.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS line_fts USING "
                "fts5(body, content='indexed_lines', "
                "content_rowid='line_id', "
                "tokenize='unicode61 remove_diacritics 0')"
            )
        except sqlite3.OperationalError as error:
            raise RuntimeError(
                "This Python installation's SQLite does not support FTS5. "
                "Use a Python build with SQLite FTS5 support."
            ) from error

        db.execute(
            "CREATE TRIGGER IF NOT EXISTS indexed_lines_ai "
            "AFTER INSERT ON indexed_lines BEGIN "
            "INSERT INTO line_fts(rowid, body) "
            "VALUES(new.line_id, new.body); END"
        )
        db.execute(
            "CREATE TRIGGER IF NOT EXISTS indexed_lines_ad "
            "AFTER DELETE ON indexed_lines BEGIN "
            "INSERT INTO line_fts(line_fts, rowid, body) "
            "VALUES('delete', old.line_id, old.body); END"
        )
        db.execute(
            "CREATE TRIGGER IF NOT EXISTS indexed_lines_au "
            "AFTER UPDATE ON indexed_lines BEGIN "
            "INSERT INTO line_fts(line_fts, rowid, body) "
            "VALUES('delete', old.line_id, old.body); "
            "INSERT INTO line_fts(rowid, body) "
            "VALUES(new.line_id, new.body); END"
        )

        # Remove trigram triggers and table left by an earlier version.
        # This preserves indexed_lines and the word-search index.
        for trigger in (
            "indexed_lines_tri_ai",
            "indexed_lines_tri_ad",
            "indexed_lines_tri_au",
        ):
            db.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        db.execute("DROP TABLE IF EXISTS line_trigram")

        db.execute(
            "INSERT OR IGNORE INTO index_meta(key, value) VALUES(?, ?)",
            ("schema_version", INDEX_SCHEMA_VERSION),
        )
        db.commit()
        self.trigram_available = False

    def _reset_for_corpus(self, corpus_dir):
        db = self.connection
        old_root = db.execute(
            "SELECT value FROM index_meta WHERE key='corpus_root'"
        ).fetchone()
        root = str(corpus_dir.resolve())
        if old_root and old_root[0] == root:
            return
        db.execute("DELETE FROM indexed_lines")
        db.execute("DELETE FROM indexed_files")
        db.execute(
            "INSERT OR REPLACE INTO index_meta(key, value) VALUES(?, ?)",
            ("corpus_root", root),
        )
        db.commit()

    def sync(self, corpus_dir, files, cancel_event, progress_callback):
        """
        Add/update changed files and remove files absent from the scan.

        progress_callback(phase, done, total, name) is called for every file
        during metadata checking, indexing, and removal.

        Stat failures are not treated as absence. If an indexed path cannot
        be inspected or read, its existing indexed data is retained.
        """
        self._reset_for_corpus(corpus_dir)
        db = self.connection

        diagnostics = {
            "discovered": len(files),
            "added": 0,
            "updated": 0,
            "unchanged": 0,
            "removed": 0,
            "unreadable": 0,
            "unable_to_inspect": 0,
            "issues": [],
        }

        discovered_paths = {str(path) for path in files}
        current = {}
        existing = {
            row[1]: (row[0], row[2], row[3], row[4])
            for row in db.execute(
                "SELECT file_id, path, mtime_ns, size, line_count "
                "FROM indexed_files"
            )
        }

        total = len(files)
        progress_callback("metadata", 0, total, "")

        # Phase 1: inspect metadata for every discovered file.
        for processed, path in enumerate(files, start=1):
            if cancel_event.is_set():
                db.commit()
                raise InterruptedError("Index update stopped.")

            path_text = str(path)
            try:
                stat = path.stat()
            except OSError as error:
                diagnostics["unable_to_inspect"] += 1
                if path_text in existing:
                    diagnostics["issues"].append(
                        f"Unable to inspect {path_text}: {error}. "
                        "Its older indexed version was retained."
                    )
                else:
                    diagnostics["issues"].append(
                        f"Unable to inspect {path_text}: {error}. "
                        "The file was not indexed."
                    )
            else:
                current[path_text] = (path, stat.st_mtime_ns, stat.st_size)

            progress_callback("metadata", processed, total, path.name)

        # Phase 2: add or update changed files.
        progress_callback("indexing", 0, total, "")

        for processed, path in enumerate(files, start=1):
            if cancel_event.is_set():
                db.commit()
                raise InterruptedError("Index update stopped.")

            path_text = str(path)
            info = current.get(path_text)

            if info is None:
                progress_callback("indexing", processed, total, path.name)
                continue

            path, mtime_ns, size = info
            old = existing.get(path_text)

            if old and old[1] == mtime_ns and old[2] == size:
                diagnostics["unchanged"] += 1
                progress_callback("indexing", processed, total, path.name)
                continue

            text, error = read_file(path)
            if text is None:
                diagnostics["unreadable"] += 1
                if old:
                    diagnostics["issues"].append(
                        f"Could not read changed file {path_text}: {error}. "
                        "Its older indexed version was retained; search "
                        "results may use that older version."
                    )
                else:
                    diagnostics["issues"].append(
                        f"Could not read {path_text}: {error}. "
                        "The file was not indexed."
                    )
                progress_callback("indexing", processed, total, path.name)
                continue

            lines = text.splitlines()
            with db:
                if old:
                    file_id = old[0]
                    db.execute(
                        "DELETE FROM indexed_lines WHERE file_id=?",
                        (file_id,),
                    )
                    db.execute(
                        "UPDATE indexed_files SET "
                        "mtime_ns=?, size=?, line_count=? "
                        "WHERE file_id=?",
                        (mtime_ns, size, len(lines), file_id),
                    )
                    diagnostics["updated"] += 1
                else:
                    cursor = db.execute(
                        "INSERT INTO indexed_files"
                        "(path, mtime_ns, size, line_count) "
                        "VALUES(?, ?, ?, ?)",
                        (path_text, mtime_ns, size, len(lines)),
                    )
                    file_id = cursor.lastrowid
                    diagnostics["added"] += 1

                db.executemany(
                    "INSERT INTO indexed_lines"
                    "(file_id, line_number, body) VALUES(?, ?, ?)",
                    (
                        (file_id, line_number, line)
                        for line_number, line in enumerate(lines, start=1)
                    ),
                )

            progress_callback("indexing", processed, total, path.name)

        # Phase 3: remove indexed files no longer present in the corpus.
        stale_paths = sorted(set(existing) - discovered_paths)
        progress_callback("removing", 0, len(stale_paths), "")

        for processed, path_text in enumerate(stale_paths, start=1):
            if cancel_event.is_set():
                db.commit()
                raise InterruptedError("Index update stopped.")

            file_id = existing[path_text][0]
            with db:
                db.execute(
                    "DELETE FROM indexed_lines WHERE file_id=?",
                    (file_id,),
                )
                db.execute(
                    "DELETE FROM indexed_files WHERE file_id=?",
                    (file_id,),
                )

            diagnostics["removed"] += 1
            progress_callback(
                "removing",
                processed,
                len(stale_paths),
                Path(path_text).name,
            )

        db.commit()
        return diagnostics

    def _prepare_scope(self, scope_paths):
        """
        Stage selected paths in a temporary table.

        The table is connection-local and temporary. This avoids a large
        SQL IN clause and preserves the meaning of an empty selected scope.
        """
        if scope_paths is None:
            return ""

        db = self.connection
        db.execute(
            "CREATE TEMP TABLE IF NOT EXISTS search_scope "
            "(path TEXT PRIMARY KEY)"
        )
        db.execute("DELETE FROM search_scope")
        if scope_paths:
            db.executemany(
                "INSERT OR IGNORE INTO search_scope(path) VALUES(?)",
                ((path,) for path in scope_paths),
            )
        return (
            " JOIN indexed_files sf ON sf.file_id=il.file_id "
            "JOIN search_scope ss ON ss.path=sf.path "
        )

    @staticmethod
    def _quoted_fts_string(text):
        return '"' + text.replace('"', '""') + '"'

    def _phrase_candidate_word(self, term):
        """Choose the phrase word appearing in the fewest indexed lines."""
        words = sorted({
            word.casefold()
            for word in re.findall(r"[A-Za-z0-9]+", term)
        })
        if not words:
            return None

        try:
            self.connection.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS temp.line_fts_vocab "
                "USING fts5vocab(main, line_fts, 'row')"
            )

            frequencies = []
            for word in words:
                row = self.connection.execute(
                    "SELECT doc FROM temp.line_fts_vocab WHERE term=?",
                    (word,),
                ).fetchone()
                document_count = row[0] if row else 0
                frequencies.append((document_count, word))

            return min(
                frequencies,
                key=lambda item: (
                    item[0],
                    -len(item[1]),
                    item[1],
                ),
            )[1]

        except sqlite3.OperationalError:
            # Keep phrase searching functional if vocabulary lookup fails.
            return max(words, key=len)

    def _candidate_spec(self, term, match_mode):
        """Return (FTS table, MATCH expression), or None for full fallback."""
        if (
            match_mode == "Whole word"
            and term
            and term.isascii()
            and term.isalnum()
        ):
            return (
                "line_fts",
                "body : " + self._quoted_fts_string(term),
            )

        if match_mode == "Phrase":
            word = self._phrase_candidate_word(term)
            if word is not None:
                return (
                    "line_fts",
                    "body : " + self._quoted_fts_string(word),
                )

        # There is no trigram index. Wildcard searches and phrases without
        # an ASCII word candidate scan the selected scope.
        return None

    def _iter_candidate_rows(self, specs, combine, scope_paths):
        """Query FTS candidate line IDs, then yield the stored line records."""
        if not specs:
            yield from self.iter_all_lines(scope_paths)
            return

        join = self._prepare_scope(scope_paths)
        clauses = []
        params = []

        for table, query in specs:
            if table != "line_fts":
                raise ValueError("Unexpected full-text index table.")
            clauses.append(
                "il.line_id IN ("
                f"SELECT rowid FROM {table} WHERE {table} MATCH ?"
                ")"
            )
            params.append(query)

        where = (
            " OR ".join(f"({clause})" for clause in clauses)
            if combine == "OR"
            else " AND ".join(f"({clause})" for clause in clauses)
        )
        sql = (
            "SELECT il.file_id, il.line_number, il.body "
            "FROM indexed_lines il "
            f"{join} "
            f"WHERE {where} "
            "ORDER BY il.file_id, il.line_number"
        )

        try:
            cursor = self.connection.execute(sql, params)
        except sqlite3.OperationalError:
            yield from self.iter_all_lines(scope_paths)
            return

        yield from cursor

    def iter_all_lines(self, scope_paths=None):
        """Yield every indexed line, optionally restricted to selected books."""
        if scope_paths is not None and not scope_paths:
            return

        join = self._prepare_scope(scope_paths)
        sql = (
            "SELECT il.file_id, il.line_number, il.body "
            "FROM indexed_lines il "
            f"{join} "
            "ORDER BY il.file_id, il.line_number"
        )
        yield from self.connection.execute(sql)

    def iter_term_lines(self, term, match_mode, scope_paths=None):
        """Yield lines that may match one term; caller checks the exact regex."""
        spec = self._candidate_spec(term, match_mode)
        if spec is None:
            yield from self.iter_all_lines(scope_paths)
        else:
            yield from self._iter_candidate_rows([spec], "OR", scope_paths)

    def iter_search_lines(
        self,
        terms,
        logic,
        match_mode,
        mode,
        scope_paths=None,
    ):
        """Yield candidate lines for Single term or Proximity searches."""
        specs = []
        unsupported = False

        for term in terms:
            spec = self._candidate_spec(term, match_mode)
            if spec is None:
                unsupported = True
            else:
                specs.append(spec)

        if mode == "Proximity":
            if unsupported:
                yield from self.iter_all_lines(scope_paths)
            else:
                yield from self._iter_candidate_rows(
                    specs, "OR", scope_paths
                )
            return

        if logic == "OR":
            if unsupported:
                yield from self.iter_all_lines(scope_paths)
            else:
                yield from self._iter_candidate_rows(
                    specs, "OR", scope_paths
                )
            return

        if not specs:
            yield from self.iter_all_lines(scope_paths)
        else:
            yield from self._iter_candidate_rows(
                specs, "AND", scope_paths
            )

    def get_file_records(self, scope_paths=None):
        """Return (file_id, path, line_count) records for a scope."""
        if scope_paths is None:
            rows = self.connection.execute(
                "SELECT file_id, path, line_count FROM indexed_files"
            ).fetchall()
        elif not scope_paths:
            rows = []
        else:
            self._prepare_scope(scope_paths)
            rows = self.connection.execute(
                "SELECT f.file_id, f.path, f.line_count "
                "FROM indexed_files f "
                "JOIN search_scope ss ON ss.path=f.path"
            ).fetchall()

        return [(row[0], Path(row[1]), row[2]) for row in rows]

    def fetch_lines(self, file_id, line_numbers):
        """Fetch only source lines needed to display result context."""
        line_numbers = sorted(set(line_numbers))
        output = {}

        for offset in range(0, len(line_numbers), 800):
            chunk = line_numbers[offset:offset + 800]
            if not chunk:
                continue

            placeholders = ",".join("?" for _ in chunk)
            rows = self.connection.execute(
                "SELECT line_number, body FROM indexed_lines "
                f"WHERE file_id=? AND line_number IN ({placeholders})",
                (file_id, *chunk),
            )
            output.update({row[0]: row[1] for row in rows})

        return output
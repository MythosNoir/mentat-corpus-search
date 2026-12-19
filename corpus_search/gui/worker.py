import os
from datetime import datetime
from pathlib import Path

from ..config import DEFAULT_EXPORT_DIR
from ..exporters import export_markdown
from ..index import SearchIndex
from ..result_store import SearchResultStore
from ..search import perform_indexed_search


def _discover_markdown_files(corpus, cancel_event, result_queue):
    """
    Find Markdown files in the worker thread.

    Scanning reports progress periodically so the GUI can show activity
    without doing filesystem work on the Tkinter thread.
    """
    corpus = Path(corpus).resolve()
    files = []
    scanned = 0
    last_directory = str(corpus)

    def raise_walk_error(error):
        raise error

    for directory, directory_names, filenames in os.walk(
        corpus,
        onerror=raise_walk_error,
    ):
        if cancel_event.is_set():
            raise InterruptedError("Index update stopped during file scan.")

        directory_names.sort(key=str.casefold)
        filenames.sort(key=str.casefold)
        last_directory = directory

        for filename in filenames:
            if cancel_event.is_set():
                raise InterruptedError(
                    "Index update stopped during file scan."
                )

            if Path(filename).suffix.casefold() == ".md":
                files.append((Path(directory) / filename).resolve())

            scanned += 1

            # Scanning total is not known yet. Report regularly and at the
            # end of each directory so the status visibly changes.
            if scanned % 100 == 0:
                result_queue.put(
                    ("progress", "scan", scanned, 0, directory)
                )

        result_queue.put(
            ("progress", "scan", scanned, 0, directory)
        )

    files.sort(key=lambda path: str(path).casefold())
    result_queue.put(
        ("scan_complete", len(files), last_directory)
    )
    return files


def _load_result_context(index, result, context):
    """Load context for a single result, for citation/export on demand."""
    hydrated = dict(result)
    if hydrated.get("kind") == "book":
        hydrated["lines"] = {}
        return hydrated

    file_id = hydrated.get("file_id")
    if file_id is None:
        raise ValueError(
            "Result has no indexed file ID; cannot load its source context."
        )

    first = max(1, hydrated["start"] - context)
    last = min(
        hydrated["line_count"],
        hydrated["end"] + context,
    )
    line_numbers = range(first, last + 1)
    hydrated["lines"] = index.fetch_lines(file_id, line_numbers)
    return hydrated


def task_worker(
    task,
    corpus,
    index_dir,
    files,
    cancel_event,
    search_config,
    result_queue,
):
    """Run indexing/search work and publish queue messages, not widget calls."""
    index = SearchIndex(index_dir)
    result_store = None
    preserve_result_file = False

    def index_progress(phase, done, total, name):
        result_queue.put(
            ("progress", phase, done, total, name)
        )

    def search_progress(count):
        result_queue.put(("search_progress", count))

    try:
        if files is None:
            result_queue.put(("phase", "scan", 0, 0, ""))
            files = _discover_markdown_files(
                corpus,
                cancel_event,
                result_queue,
            )

        if not files:
            raise RuntimeError(
                "No .md files were found in the selected corpus folder "
                "or its subfolders."
            )

        if task == "search":
            scope_paths = search_config.get("scope_paths")
            if scope_paths is not None:
                available_paths = {str(path) for path in files}
                scope_paths = set(scope_paths) & available_paths
                if not scope_paths:
                    raise RuntimeError(
                        "None of the selected books were found in the "
                        "current corpus folder."
                    )
                search_config["scope_paths"] = scope_paths

        if cancel_event.is_set():
            raise InterruptedError("Index update stopped.")

        result_queue.put(("phase", "open", 0, 0, ""))
        index.open()

        result_queue.put(("phase", "prepare", 0, 0, ""))
        diagnostics = index.sync(
            corpus,
            files,
            cancel_event,
            index_progress,
        )

        if task == "index":
            trigram_available = index.trigram_available
            index.close()
            size = (
                index.db_path.stat().st_size
                if index.db_path.exists()
                else 0
            )
            result_queue.put(
                (
                    "index_complete",
                    size,
                    trigram_available,
                    diagnostics,
                )
            )
            return

        index_size = (
            index.db_path.stat().st_size
            if index.db_path.exists()
            else 0
        )
        trigram_available = index.trigram_available
        result_queue.put(("search_started", trigram_available))

        result_store = SearchResultStore()
        conf = search_config

        report, _results, _comparison_rows, cancelled = perform_indexed_search(
            store=index,
            corpus_dir=corpus,
            scope_paths=conf["scope_paths"],
            mode=conf["mode"],
            terms=conf["terms"],
            excluded_terms=conf["excluded"],
            logic=conf["logic"],
            match_mode=conf["match_mode"],
            window_size=conf["window"],
            context=conf["context"],
            cancel_event=cancel_event,
            progress_callback=search_progress,
            index_diagnostics=diagnostics,
            trigram_available=trigram_available,
            index_size=index_size,
            query_ast=conf.get("query_ast"),
            result_store=result_store,
        )

        result_store.commit()
        result_count = result_store.result_count
        comparison_count = result_store.comparison_count

        automatic_markdown = None

        # Do not write a report automatically. The user can export manually
        # from the Report tab after choosing the desired sort order.
        save_automatic_markdown = conf.get("auto_markdown", False)

        if not cancelled and save_automatic_markdown:
            try:
                DEFAULT_EXPORT_DIR.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                automatic_markdown = (
                    DEFAULT_EXPORT_DIR / f"corpus_search_{stamp}.md"
                )

                def context_loader(result, context):
                    return _load_result_context(
                        index,
                        result,
                        context,
                    )

                export_markdown(
                    automatic_markdown,
                    report,
                    conf["config"],
                    corpus_dir=corpus,
                    context=conf["context"],
                    context_loader=context_loader,
                    result_store=result_store,
                )
            except OSError as error:
                automatic_markdown = (
                    "Could not save automatic Markdown report: "
                    f"{error}"
                )

        result_path = result_store.path
        result_store.close(delete=False)
        result_store = None
        preserve_result_file = True

        index.close()
        result_queue.put((
            "complete",
            report,
            str(result_path),
            result_count,
            comparison_count,
            cancelled,
            automatic_markdown,
            conf["config"],
            corpus,
            conf["context"],
            diagnostics,
            trigram_available,
            index_size,
        ))

    except InterruptedError:
        if result_store is not None:
            result_store.close(delete=True)
            result_store = None
        index.close()
        result_queue.put(("task_stopped", task))

    except Exception as error:
        if result_store is not None:
            result_store.close(delete=True)
            result_store = None
        index.close()
        result_queue.put(("error", str(error), task))

    finally:
        if result_store is not None:
            result_store.close(delete=not preserve_result_file)
        index.close()
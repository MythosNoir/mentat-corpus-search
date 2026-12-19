from itertools import groupby
from pathlib import Path
import re

from .query import evaluate_boolean_query, make_term_pattern


_MARKDOWN_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")


def _parse_markdown_heading(body):
    """Return (level, text) for a simple ATX Markdown heading, if present."""
    match = _MARKDOWN_HEADING_RE.match(body)
    if match is None:
        return None
    return len(match.group(1)), match.group(2).strip()


def _heading_entries_for_file(store, file_id, heading_cache):
    """Load and cache ATX heading lines from the already-built index."""
    if file_id not in heading_cache:
        headings = []
        cursor = store.connection.execute(
            "SELECT line_number, body FROM indexed_lines "
            "WHERE file_id=? ORDER BY line_number",
            (file_id,),
        )
        for line_number, body in cursor:
            heading = _parse_markdown_heading(body)
            if heading is not None:
                level, text = heading
                headings.append((line_number, level, text))
        heading_cache[file_id] = headings
    return heading_cache[file_id]


def _heading_trail_at(store, file_id, line_number, heading_cache):
    """Return the active heading hierarchy at a source line."""
    stack = []
    for heading_line, level, text in _heading_entries_for_file(
        store,
        file_id,
        heading_cache,
    ):
        if heading_line > line_number:
            break
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, text))
    return [text for _level, text in stack]


def _attach_source_reference(store, result, heading_cache):
    """Attach indexed source metadata and a heading trail to a passage."""
    file_id = result.get("file_id")
    if file_id is None:
        return

    row = store.connection.execute(
        "SELECT mtime_ns, size FROM indexed_files WHERE file_id=?",
        (file_id,),
    ).fetchone()
    if row is not None:
        result["indexed_mtime_ns"] = row[0]
        result["indexed_size"] = row[1]

    result["heading_trail"] = _heading_trail_at(
        store,
        file_id,
        result["start"],
        heading_cache,
    )


def _source_change_notice(result):
    """Compare the current source file with metadata captured by the index."""
    indexed_mtime = result.get("indexed_mtime_ns")
    indexed_size = result.get("indexed_size")
    if indexed_mtime is None or indexed_size is None:
        return None

    try:
        current = Path(result["path"]).stat()
    except OSError as error:
        return (
            "WARNING: The source could not be checked against its indexed "
            f"version ({error}). The excerpt comes from the index."
        )

    if (
        current.st_mtime_ns != indexed_mtime
        or current.st_size != indexed_size
    ):
        return (
            "WARNING: The source file has changed since it was indexed. "
            "The excerpt and line references below reflect the indexed "
            "version; update the index and rerun the search to refresh them."
        )
    return None


def _highlight_matches(body, terms):
    """Mark literal query matches with visible delimiters in plain text."""
    spans = []
    for term in terms:
        pattern = make_term_pattern(term, "Whole word")
        spans.extend(
            (match.start(), match.end())
            for match in pattern.finditer(body)
            if match.start() != match.end()
        )

    if not spans:
        return body

    spans.sort()
    merged = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))

    parts = []
    position = 0
    for start, end in merged:
        parts.append(body[position:start])
        parts.append(f"⟦{body[start:end]}⟧")
        position = end
    parts.append(body[position:])
    return "".join(parts)


def format_index_diagnostics(diagnostics, trigram_available, db_size):
    """Return a compact summary and detailed index-update diagnostics."""
    summary = (
        f"Discovered {diagnostics['discovered']}; "
        f"added {diagnostics['added']}; "
        f"updated {diagnostics['updated']}; "
        f"unchanged {diagnostics['unchanged']}; "
        f"removed {diagnostics['removed']}; "
        f"unreadable {diagnostics['unreadable']}; "
        f"unable to inspect {diagnostics['unable_to_inspect']}. "
        f"Trigram: {'available' if trigram_available else 'unavailable'}. "
        f"Database: {db_size / (1024 * 1024):,.1f} MB."
    )

    details = [
        "INDEX UPDATE DIAGNOSTICS",
        summary,
    ]
    if diagnostics["issues"]:
        details.extend(["", "Issues:"])
        details.extend(f"- {issue}" for issue in diagnostics["issues"])
    else:
        details.append(
            "No unreadable or uninspectable files were reported."
        )
    return summary, "\n".join(details)


def display_path(path, corpus_dir):
    try:
        return str(path.relative_to(corpus_dir))
    except ValueError:
        return str(path)


def format_context(
    lines,
    start_line,
    end_line,
    context,
    highlighted_lines,
    total_lines=None,
    terms=(),
):
    """Format context from a full list or sparse {line_number: text} mapping."""
    if isinstance(lines, dict):
        total = total_lines or max(lines, default=0)
        first_line = max(1, start_line - context)
        last_line = min(total, end_line + context)
        return "\n".join(
            f"{'>>>' if number in highlighted_lines else '   '} "
            f"{number}: {_highlight_matches(lines.get(number, ''), terms)}"
            for number in range(first_line, last_line + 1)
        )

    first_line = max(1, start_line - context)
    last_line = min(len(lines), end_line + context)
    return "\n".join(
        f"{'>>>' if number in highlighted_lines else '   '} "
        f"{number}: {_highlight_matches(lines[number - 1].rstrip(), terms)}"
        for number in range(first_line, last_line + 1)
    )


def format_result_context(result, context):
    """Format a passage with its source trail, counts, and visible match marks."""
    lines = result["lines"]
    output = []

    heading_trail = result.get("heading_trail", [])
    if heading_trail:
        output.append("Heading trail: " + " › ".join(heading_trail))

    change_notice = _source_change_notice(result)
    if change_notice:
        output.append(change_notice)

    terms = result.get("terms", [])
    line_counts = result.get("line_counts", {})
    occurrence_counts = result.get("occurrence_counts", {})
    count_details = [
        (
            f"{term}: {line_counts.get(term, 0)} matching line(s), "
            f"{occurrence_counts.get(term, 0)} occurrence(s)"
        )
        for term in terms
        if term in line_counts or term in occurrence_counts
    ]
    if count_details:
        output.append("Matched term counts: " + "; ".join(count_details))

    if output:
        output.append("")

    output.append(
        format_context(
            lines,
            result["start"],
            result["end"],
            context,
            result["highlighted"],
            result.get("line_count"),
            terms,
        )
    )
    return "\n".join(output)


def make_citation(result, corpus_dir, context):
    relative = display_path(result["path"], corpus_dir)
    absolute = Path(result["path"])
    start = result["start"]
    end = result["end"]
    line_reference = str(start) if start == end else f"{start}-{end}"

    if result["kind"] == "book":
        excerpt = (
            "Book-level term-map result; no individual passage is identified."
        )
    else:
        excerpt = format_result_context(result, context)

    terms = ", ".join(result.get("terms", [])) or "not specified"
    return (
        f"Source: {relative}\n"
        f"Full path: {absolute}\n"
        f"Line(s): {line_reference}\n"
        f"Search term(s): {terms}\n\n"
        f"Excerpt:\n{excerpt}"
    )


def find_minimal_windows_from_hits(
    line_hits,
    excluded_lines,
    terms,
    window_size,
):
    """Find minimal windows from {line_number: set_of_terms} hit data."""
    if window_size < 1:
        raise ValueError("The proximity window must be at least 1 line.")
    if not terms or not line_hits:
        return []

    matching_lines = sorted(line_hits)
    counts = {term: 0 for term in terms}
    left = 0
    windows = []

    for right, right_line in enumerate(matching_lines):
        for term in line_hits[right_line]:
            counts[term] += 1

        while all(counts[term] > 0 for term in terms):
            left_line = matching_lines[left]
            if right_line - left_line + 1 <= window_size:
                if not any(
                    left_line <= number <= right_line
                    for number in excluded_lines
                ):
                    windows.append((left_line, right_line))

            for term in line_hits[left_line]:
                counts[term] -= 1
            left += 1
            if left > right:
                break

    return windows


def find_minimal_boolean_windows_from_hits(
    line_hits,
    line_count,
    excluded_lines,
    ast,
    window_size,
):
    """Find minimal Boolean-matching intervals for one file."""
    if window_size < 1:
        raise ValueError("The proximity window must be at least 1 line.")
    if line_count < 1:
        return []

    qualifying = []
    for start in range(1, line_count + 1):
        present = set()
        last = min(line_count, start + window_size - 1)

        for end in range(start, last + 1):
            present.update(
                term.casefold()
                for term in line_hits.get(end, set())
            )

            if not evaluate_boolean_query(ast, present):
                continue
            if any(start <= number <= end for number in excluded_lines):
                continue

            qualifying.append((start, end))

    minimal = []
    for start, end in sorted(
        set(qualifying),
        key=lambda interval: (interval[1] - interval[0], interval[0]),
    ):
        if not any(
            inner_start >= start and inner_end <= end
            for inner_start, inner_end in minimal
        ):
            minimal.append((start, end))

    return sorted(minimal)


def build_excluded_line_map(
    store,
    excluded_terms,
    match_mode,
    scope_paths,
    progress_callback,
    cancel_event=None,
):
    """Find excluded line numbers, checking cancellation during the scan.

    Cancellation here raises InterruptedError. The caller has not yet
    generated results, so the worker can discard the empty temporary store.
    """
    patterns = [
        make_term_pattern(term, match_mode)
        for term in excluded_terms
    ]
    excluded = {}
    checked = 0

    for term, pattern in zip(excluded_terms, patterns):
        for file_id, line_number, body in store.iter_term_lines(
            term, match_mode, scope_paths
        ):
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Search stopped during exclusion scan.")

            checked += 1
            if pattern.search(body):
                excluded.setdefault(file_id, set()).add(line_number)
            if checked % 5000 == 0:
                progress_callback(checked)

    return excluded


def hydrate_result_contexts(store, results, context):
    """Hydrate a bounded set of results with context from the index."""
    requested = {}
    for result in results:
        if result["kind"] == "book":
            result["lines"] = {}
            continue
        first = max(1, result["start"] - context)
        last = min(result["line_count"], result["end"] + context)
        requested.setdefault(result["file_id"], set()).update(
            range(first, last + 1)
        )

    fetched = {
        file_id: store.fetch_lines(file_id, numbers)
        for file_id, numbers in requested.items()
    }
    for result in results:
        if result["kind"] != "book":
            result["lines"] = fetched.get(result["file_id"], {})
            result.pop("file_id", None)


def perform_indexed_search(
    store,
    corpus_dir,
    scope_paths,
    mode,
    terms,
    excluded_terms,
    logic,
    match_mode,
    window_size,
    context,
    cancel_event,
    progress_callback,
    index_diagnostics=None,
    trigram_available=False,
    index_size=0,
    query_ast=None,
    result_store=None,
):
    """Search the index and optionally write results to a temporary store.

    When result_store is supplied, results are appended to it as they are
    found, rather than collecting the full result set in GUI memory.
    Cancellation during a scan returns the results collected so far.
    """
    file_records = store.get_file_records(scope_paths)
    file_info = {
        file_id: {"path": path, "line_count": line_count}
        for file_id, path, line_count in file_records
    }
    heading_cache = {}

    report = [
        f"Corpus: {corpus_dir}",
        f"Books in scope: {len(file_records)}",
        f"Mode: {mode}",
        f"Match mode: {match_mode}",
        (
            "Include logic: Boolean expression"
            if query_ast is not None
            else f"Include logic: {logic}"
        ),
        f"Included terms: {', '.join(terms)}",
        (
            "Excluded terms: "
            f"{', '.join(excluded_terms) if excluded_terms else 'None'}"
        ),
        "Search source: SQLite line-level index",
    ]
    if index_diagnostics is not None:
        _, diagnostic_details = format_index_diagnostics(
            index_diagnostics,
            trigram_available,
            index_size,
        )
        report.extend(["", diagnostic_details])
    report.append("")

    results = []
    comparison_rows = []

    def record_result(result):
        if result_store is None:
            results.append(result)
        else:
            result_store.append_result(result)

    def record_comparison(row):
        if result_store is None:
            comparison_rows.append(row)
        else:
            result_store.append_comparison_row(row)

    totals = {
        term: {"lines": 0, "occurrences": 0}
        for term in terms
    }
    books_with_matches = 0
    total_matching_lines = 0
    total_occurrences = 0
    total_windows = 0
    total_result_records = 0
    total_comparison_records = 0
    checked_candidates = 0
    cancelled = False

    include_patterns = {
        term: make_term_pattern(term, match_mode)
        for term in terms
    }

    excluded_by_file = build_excluded_line_map(
        store,
        excluded_terms,
        match_mode,
        scope_paths,
        progress_callback,
        cancel_event=cancel_event,
    )

    if cancel_event.is_set():
        report.append("Search stopped before matching began.")
        return "\n".join(report), results, comparison_rows, True

    if mode == "Term map":
        # Keep per-book totals for qualification and the comparison table,
        # while retaining each matching line so qualifying books can expose
        # passage-level citations in the Sources and passages table.
        per_file_counts = {}
        per_file_line_hits = {}

        for term in terms:
            if cancel_event.is_set():
                cancelled = True
                break

            pattern = include_patterns[term]
            for file_id, line_number, body in store.iter_term_lines(
                term, match_mode, scope_paths
            ):
                if cancel_event.is_set():
                    cancelled = True
                    break

                checked_candidates += 1
                if checked_candidates % 5000 == 0:
                    progress_callback(checked_candidates)

                if file_id not in file_info:
                    continue
                if line_number in excluded_by_file.get(file_id, set()):
                    continue

                found = list(pattern.finditer(body))
                if not found:
                    continue

                file_counts = per_file_counts.setdefault(file_id, {})
                count = file_counts.setdefault(
                    term, {"lines": 0, "occurrences": 0}
                )
                count["lines"] += 1
                count["occurrences"] += len(found)

                line_terms = (
                    per_file_line_hits
                    .setdefault(file_id, {})
                    .setdefault(line_number, {})
                )
                line_terms[term] = len(found)

            if cancelled:
                break

        # Materialize the counts found so far, so cancellation can retain a
        # coherent partial comparison/result set in the temporary store.
        for file_id, info in file_info.items():
            sparse_counts = per_file_counts.get(file_id, {})
            counts = {
                term: sparse_counts.get(
                    term, {"lines": 0, "occurrences": 0}
                )
                for term in terms
            }

            present = [counts[term]["lines"] > 0 for term in terms]
            qualifies = all(present) if logic == "AND" else any(present)
            book_lines = sum(item["lines"] for item in counts.values())
            book_occurrences = sum(
                item["occurrences"] for item in counts.values()
            )

            if book_lines == 0:
                continue

            comparison = {
                "path": info["path"],
                "counts": counts,
                "total_lines": book_lines,
                "total_occurrences": book_occurrences,
                "qualifies": qualifies,
            }
            record_comparison(comparison)
            total_comparison_records += 1

            if not qualifies:
                continue

            books_with_matches += 1
            total_matching_lines += book_lines
            total_occurrences += book_occurrences
            for term in terms:
                totals[term]["lines"] += counts[term]["lines"]
                totals[term]["occurrences"] += counts[term]["occurrences"]

            matching_line_hits = per_file_line_hits.get(file_id, {})
            file_results = []

            for line_number in sorted(matching_line_hits):
                term_occurrences = matching_line_hits[line_number]
                matched_terms = [
                    term for term in terms if term in term_occurrences
                ]
                if not matched_terms:
                    continue

                result = {
                    "path": info["path"],
                    "file_id": file_id,
                    "line_count": info["line_count"],
                    "start": line_number,
                    "end": line_number,
                    "lines": {},
                    "highlighted": {line_number},
                    "terms": matched_terms,
                    "kind": "match",
                    "line_counts": {
                        term: 1 for term in matched_terms
                    },
                    "occurrence_counts": {
                        term: term_occurrences[term]
                        for term in matched_terms
                    },
                }
                _attach_source_reference(
                    store,
                    result,
                    heading_cache,
                )
                file_results.append(result)

            if result_store is None:
                # For in-memory callers, hydrate the passages for the report
                # and return values just as the result-store caller can load
                # them later from the persistent index.
                hydrate_result_contexts(store, file_results, context)
                report.extend([
                    "=" * 80,
                    display_path(info["path"], corpus_dir),
                    "Qualifying Term-map book",
                ])
                for term in terms:
                    count = counts[term]
                    report.append(
                        f"  {term}: {count['lines']} matching line(s); "
                        f"{count['occurrences']} occurrence(s)"
                    )
                report.append("Matching passages:")
                for result in file_results:
                    report.append(
                        f"  Line {result['start']} "
                        f"[{', '.join(result['terms'])}]"
                    )
                    report.append(format_result_context(result, context))
                    report.append("")
                    record_result(result)
                    total_result_records += 1
            else:
                for result in file_results:
                    record_result(result)
                    total_result_records += 1

    elif mode == "Proximity":
        if query_ast is None:
            candidate_lines = store.iter_search_lines(
                terms, logic, match_mode, "Proximity", scope_paths
            )
        else:
            # Boolean NOT requires scanning lines without positive hits.
            candidate_lines = store.iter_all_lines(scope_paths)

        for file_id, file_rows in groupby(
            candidate_lines,
            key=lambda row: row[0],
        ):
            if cancel_event.is_set():
                cancelled = True
                break
            if file_id not in file_info:
                continue

            line_hits = {}
            line_occurrences = {}
            file_complete = True
            for _file_id, line_number, body in file_rows:
                if cancel_event.is_set():
                    cancelled = True
                    file_complete = False
                    break

                checked_candidates += 1
                if checked_candidates % 5000 == 0:
                    progress_callback(checked_candidates)

                hits = {
                    term
                    for term, pattern in include_patterns.items()
                    if pattern.search(body)
                }
                if query_ast is not None or hits:
                    line_hits[line_number] = hits
                if hits:
                    line_occurrences[line_number] = {
                        term: len(list(include_patterns[term].finditer(body)))
                        for term in hits
                    }

            # An incomplete Boolean file could create false NOT matches on
            # lines that have not yet been scanned. Do not evaluate it.
            if query_ast is not None and not file_complete:
                break

            if query_ast is None:
                windows = find_minimal_windows_from_hits(
                    line_hits,
                    excluded_by_file.get(file_id, set()),
                    terms,
                    window_size,
                )
            else:
                windows = find_minimal_boolean_windows_from_hits(
                    line_hits,
                    file_info[file_id]["line_count"],
                    excluded_by_file.get(file_id, set()),
                    query_ast,
                    window_size,
                )

            if not windows:
                if cancelled:
                    break
                continue

            info = file_info[file_id]
            books_with_matches += 1
            file_results = []

            for start, end in windows:
                highlighted = {
                    number
                    for number, hits in line_hits.items()
                    if start <= number <= end and hits
                }
                found_terms = [
                    term
                    for term in terms
                    if any(
                        term in line_hits[number]
                        for number in highlighted
                    )
                ]
                line_counts = {
                    term: sum(
                        term in line_hits.get(number, set())
                        for number in range(start, end + 1)
                    )
                    for term in found_terms
                }
                occurrence_counts = {
                    term: sum(
                        line_occurrences.get(number, {}).get(term, 0)
                        for number in range(start, end + 1)
                    )
                    for term in found_terms
                }
                result = {
                    "path": info["path"],
                    "file_id": file_id,
                    "line_count": info["line_count"],
                    "start": start,
                    "end": end,
                    "lines": {},
                    "highlighted": highlighted,
                    "terms": found_terms,
                    "kind": "window",
                    "line_counts": line_counts,
                    "occurrence_counts": occurrence_counts,
                }
                _attach_source_reference(
                    store,
                    result,
                    heading_cache,
                )
                if result_store is None:
                    file_results.append(result)
                else:
                    record_result(result)
                total_result_records += 1
                total_windows += 1

            if result_store is None:
                hydrate_result_contexts(store, file_results, context)
                for result in file_results:
                    report.append(
                        f"Window {display_path(result['path'], corpus_dir)}:"
                        f"{result['start']}-{result['end']} "
                        f"({', '.join(result['terms'])})"
                    )
                    report.append(format_result_context(result, context))
                    report.append("")
                    record_result(result)

            if cancelled:
                break

    else:
        if query_ast is None:
            candidate_lines = store.iter_search_lines(
                terms, logic, match_mode, "Single term", scope_paths
            )
        else:
            candidate_lines = store.iter_all_lines(scope_paths)

        for file_id, file_rows in groupby(
            candidate_lines,
            key=lambda row: row[0],
        ):
            if cancel_event.is_set():
                cancelled = True
                break
            if file_id not in file_info:
                continue

            file_results = []
            file_matching_lines = 0

            for _file_id, line_number, body in file_rows:
                if cancel_event.is_set():
                    cancelled = True
                    break

                checked_candidates += 1
                if checked_candidates % 5000 == 0:
                    progress_callback(checked_candidates)

                if line_number in excluded_by_file.get(file_id, set()):
                    continue

                matched_terms = [
                    term
                    for term, pattern in include_patterns.items()
                    if pattern.search(body)
                ]
                present_terms = {
                    term.casefold() for term in matched_terms
                }

                if query_ast is not None:
                    qualifies = evaluate_boolean_query(
                        query_ast,
                        present_terms,
                    )
                else:
                    qualifies = (
                        len(matched_terms) == len(terms)
                        if logic == "AND"
                        else bool(matched_terms)
                    )
                if not qualifies:
                    continue

                occurrence_counts = {
                    term: len(
                        list(include_patterns[term].finditer(body))
                    )
                    for term in matched_terms
                }
                info = file_info[file_id]
                result = {
                    "path": info["path"],
                    "file_id": file_id,
                    "line_count": info["line_count"],
                    "start": line_number,
                    "end": line_number,
                    "lines": {line_number: body},
                    "highlighted": {line_number},
                    "terms": matched_terms,
                    "kind": "match",
                    "line_counts": {
                        term: 1 for term in matched_terms
                    },
                    "occurrence_counts": occurrence_counts,
                }
                _attach_source_reference(
                    store,
                    result,
                    heading_cache,
                )

                if result_store is None:
                    file_results.append(result)
                else:
                    record_result(result)
                total_result_records += 1
                file_matching_lines += 1
                line_occurrences = sum(occurrence_counts.values())
                total_matching_lines += 1
                total_occurrences += line_occurrences

                for term in matched_terms:
                    totals[term]["lines"] += 1
                    totals[term]["occurrences"] += occurrence_counts[term]

            if file_matching_lines:
                books_with_matches += 1
                if result_store is None:
                    hydrate_result_contexts(store, file_results, context)
                    report.extend([
                        "=" * 80,
                        display_path(file_info[file_id]["path"], corpus_dir),
                        f"Matching lines: {len(file_results)}",
                        "=" * 80,
                    ])
                    for result in file_results:
                        number = result["start"]
                        body = result["lines"].get(number, "")
                        counts_text = ", ".join(
                            f"{term}: {result['occurrence_counts'][term]}"
                            for term in result["terms"]
                        )
                        report.append(
                            f"Line {number} [{counts_text}]: {body}"
                        )
                        record_result(result)

            if cancelled:
                break

    if mode == "Term map":
        report.extend(["", "=" * 70, "TERM TOTALS", "=" * 70])
        for term in terms:
            report.append(
                f"{term}: {totals[term]['lines']} matching line(s); "
                f"{totals[term]['occurrences']} occurrence(s)"
            )

    if cancelled:
        report.append("")
        report.append(
            "Search stopped. Results shown are partial and may not include "
            "matches from the entire scope."
        )

    report.extend([
        "",
        "=" * 70,
        "SUMMARY",
        "=" * 70,
        f"Books meeting search logic: {books_with_matches}",
        f"Matching lines: {total_matching_lines}",
        f"Total occurrences: {total_occurrences}",
        f"Proximity windows: {total_windows}",
    ])

    if result_store is not None:
        report.append(f"Result records: {total_result_records}")
        if mode == "Term map":
            report.append(
                f"Book comparison rows: {total_comparison_records}"
            )

    return "\n".join(report), results, comparison_rows, cancelled
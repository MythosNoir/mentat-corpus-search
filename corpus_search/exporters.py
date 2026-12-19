from datetime import datetime
import csv
import html
from itertools import chain
from pathlib import Path
from urllib.parse import quote

from .search import display_path, format_result_context


def _result_iterator(results, result_store):
    """Yield explicitly supplied results before falling back to store order."""
    if results is not None:
        yield from results
    elif result_store is not None:
        yield from result_store.iter_results()


def _comparison_iterator(comparison_rows, result_store):
    """Yield explicitly supplied rows before falling back to store order."""
    if comparison_rows is not None:
        yield from comparison_rows
    elif result_store is not None:
        yield from result_store.iter_comparison_rows()


def _load_for_export(result, context, context_loader):
    """Load one result's context on demand, when a loader is supplied."""
    if context_loader is None or result.get("kind") == "book":
        return result
    return context_loader(result, context)


def export_markdown(
    destination,
    report,
    config,
    results=None,
    comparison_rows=None,
    corpus_dir=None,
    context=0,
    context_loader=None,
    result_store=None,
):
    """Write the report and optionally stream every result and comparison row."""
    generated = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    destination = Path(destination)

    with destination.open("w", encoding="utf-8", newline="") as file:
        file.write(
            "# Corpus Search Results\n\n"
            f"Generated: {generated}\n\n"
            f"- Search mode: {config.get('mode', '')}\n"
            f"- Match mode: {config.get('match_mode', '')}\n"
            f"- Include logic: {config.get('logic', '')}\n"
            f"- Included terms: {config.get('query', '')}\n"
            f"- Excluded terms: {config.get('excluded', '') or 'None'}\n\n"
            "---\n\n"
            "```text\n"
            f"{report.rstrip()}\n"
            "```\n"
        )

        if corpus_dir is None:
            return

        for result in _result_iterator(results, result_store):
            result = _load_for_export(result, context, context_loader)
            label = display_path(result["path"], corpus_dir)
            start = result["start"]
            end = result["end"]
            line_range = str(start) if start == end else f"{start}-{end}"
            matched_terms = ", ".join(result.get("terms", []))

            file.write(
                "\n---\n\n"
                f"## {label} — lines {line_range}\n\n"
                f"Matched terms: {matched_terms or 'not specified'}\n\n"
            )
            if result.get("kind") == "book":
                file.write(
                    "Book-level Term-map result; no individual passage "
                    "is identified.\n"
                )
            else:
                file.write(
                    "```text\n"
                    f"{format_result_context(result, context)}\n"
                    "```\n"
                )

        comparison_rows_iter = iter(
            _comparison_iterator(comparison_rows, result_store)
        )
        first_row = next(comparison_rows_iter, None)
        if first_row is not None:
            terms = list(first_row["counts"])
            file.write("\n## Book comparison\n\n")
            file.write("| Book | " + " | ".join(terms) + " | Total |\n")
            file.write("|---|" + "|".join("---" for _ in terms) + "|---|\n")

            for row in chain((first_row,), comparison_rows_iter):
                cells = [
                    (
                        f"{row['counts'][term]['lines']} lines / "
                        f"{row['counts'][term]['occurrences']} occurrences"
                    )
                    for term in terms
                ]
                cells.append(
                    f"{row['total_lines']} lines / "
                    f"{row['total_occurrences']} occurrences"
                )
                file.write(
                    "| "
                    + display_path(row["path"], corpus_dir)
                    + " | "
                    + " | ".join(cells)
                    + " |\n"
                )


def export_csv(
    destination,
    results,
    comparison_rows,
    config,
    corpus_dir,
    context,
    *,
    result_store=None,
    context_loader=None,
):
    """Write the full stored result set, or full Term-map comparison, to CSV."""
    fields = [
        "search_mode",
        "match_mode",
        "logic",
        "included_terms",
        "excluded_terms",
        "book",
        "start_line",
        "end_line",
        "term",
        "matching_lines",
        "occurrences",
        "excerpt",
    ]

    with Path(destination).open(
        "w",
        newline="",
        encoding="utf-8-sig",
    ) as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()

        if config.get("mode") == "Term map":
            for row in _comparison_iterator(comparison_rows, result_store):
                for term, counts in row["counts"].items():
                    writer.writerow({
                        "search_mode": config.get("mode", ""),
                        "match_mode": config.get("match_mode", ""),
                        "logic": config.get("logic", ""),
                        "included_terms": config.get("query", ""),
                        "excluded_terms": config.get("excluded", ""),
                        "book": display_path(row["path"], corpus_dir),
                        "term": term,
                        "matching_lines": counts["lines"],
                        "occurrences": counts["occurrences"],
                    })
            return

        for result in _result_iterator(results, result_store):
            result = _load_for_export(result, context, context_loader)
            excerpt = (
                ""
                if result.get("kind") == "book"
                else format_result_context(result, context)
            )
            for term in result.get("terms", []) or [""]:
                writer.writerow({
                    "search_mode": config.get("mode", ""),
                    "match_mode": config.get("match_mode", ""),
                    "logic": config.get("logic", ""),
                    "included_terms": config.get("query", ""),
                    "excluded_terms": config.get("excluded", ""),
                    "book": display_path(result["path"], corpus_dir),
                    "start_line": result["start"],
                    "end_line": result["end"],
                    "term": term,
                    "matching_lines": result.get(
                        "line_counts", {}
                    ).get(term, ""),
                    "occurrences": result.get(
                        "occurrence_counts", {}
                    ).get(term, ""),
                    "excerpt": excerpt,
                })


def export_html(
    destination,
    report,
    results,
    comparison_rows,
    config,
    corpus_dir,
    context,
    *,
    result_store=None,
    context_loader=None,
):
    """Stream a standalone HTML export containing every stored result."""

    def esc(value):
        return html.escape(str(value), quote=True)

    generated = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with Path(destination).open("w", encoding="utf-8", newline="") as file:
        file.write(f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Corpus Search Results</title>
<style>
body {{
  margin: 0; background: #f1ecdf; color: #292820;
  font: 16px/1.55 Georgia, "Times New Roman", serif;
}}
main {{ max-width: 1100px; margin: auto; padding: 2rem; }}
header, .result, .report {{
  background: #fffdf8; border: 1px solid #c8beaa;
  padding: 1.25rem; margin: 1rem 0;
}}
h1, h2, h3 {{ color: #3d5341; }}
a {{ color: #3d6347; }}
.meta, .result h3 span {{ color: #716b5e; font-weight: normal; }}
pre {{
  white-space: pre-wrap; overflow-wrap: anywhere;
  background: #f8f5ec; padding: 1rem;
  border-left: 3px solid #526b55;
  font: .9rem/1.5 Consolas, monospace;
}}
.table-wrap {{ overflow-x: auto; }}
table {{ width: 100%; border-collapse: collapse; background: #fffdf8; }}
th, td {{ border: 1px solid #c8beaa; padding: .6rem; text-align: left; }}
th {{ background: #e5ddcb; }}
@media print {{ body {{ background: white; }} main {{ padding: 0; }} }}
</style>
</head>
<body>
<main>
<header>
<h1>Corpus Search Results</h1>
<p class="meta">Generated {esc(generated)}</p>
<p><strong>Mode:</strong> {esc(config.get('mode', ''))} ·
<strong>Match:</strong> {esc(config.get('match_mode', ''))} ·
<strong>Logic:</strong> {esc(config.get('logic', ''))}</p>
<p><strong>Included:</strong> {esc(config.get('query', ''))}<br>
<strong>Excluded:</strong> {esc(config.get('excluded', '') or 'None')}</p>
</header>
<section class="report">
<h2>Search report</h2>
<pre>{esc(report)}</pre>
</section>
""")

        comparison_iter = iter(
            _comparison_iterator(comparison_rows, result_store)
        )
        first_comparison = next(comparison_iter, None)

        if first_comparison is not None:
            terms = list(first_comparison["counts"])
            file.write(
                "<h2>Book comparison</h2>"
                "<div class='table-wrap'><table><thead><tr><th>Book</th>"
            )
            for term in terms:
                file.write(f"<th>{esc(term)}</th>")
            file.write("<th>Total</th></tr></thead><tbody>")

            for row in chain((first_comparison,), comparison_iter):
                file.write(
                    "<tr><th>"
                    f"{esc(display_path(row['path'], corpus_dir))}"
                    "</th>"
                )
                for term in terms:
                    count = row["counts"][term]
                    file.write(
                        "<td>"
                        f"{count['lines']} lines / "
                        f"{count['occurrences']} occurrences"
                        "</td>"
                    )
                file.write(
                    "<td>"
                    f"{row['total_lines']} lines / "
                    f"{row['total_occurrences']} occurrences"
                    "</td></tr>"
                )

            file.write("</tbody></table></div>")

        file.write("<section><h2>Source locations</h2>")
        found_results = False

        for result in _result_iterator(results, result_store):
            found_results = True
            result = _load_for_export(result, context, context_loader)
            path = result["path"].resolve()
            try:
                file_url = path.as_uri()
            except ValueError:
                file_url = "file:///" + quote(
                    str(path).replace("\\", "/")
                )

            start = result["start"]
            end = result["end"]
            line_range = str(start) if start == end else f"{start}-{end}"
            label = display_path(path, corpus_dir)
            matched_terms = ", ".join(result.get("terms", []))

            excerpt = (
                "Book-level term-map result."
                if result.get("kind") == "book"
                else format_result_context(result, context)
            )

            file.write(
                "<article class='result'>"
                f"<h3><a href='{esc(file_url)}'>{esc(label)}</a> "
                f"<span>lines {esc(line_range)}</span></h3>"
                f"<p><strong>Terms:</strong> {esc(matched_terms)}</p>"
                f"<pre>{esc(excerpt)}</pre>"
                "</article>"
            )

        if not found_results:
            file.write("<p>No individual source locations.</p>")

        file.write("</section></main></body></html>\n")
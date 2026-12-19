"""Interactive exploration of terms from a completed Term-map search."""

import bisect
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from .index import SearchIndex
from .query import make_term_pattern


class TermMapExplorer:
    """Explore nearby matching lines and show the files containing them."""

    def __init__(
        self,
        parent,
        index_dir,
        scope_paths,
        terms,
        match_mode,
        excluded_terms,
        qualifying_paths,
    ):
        self.parent = parent
        self.index_dir = index_dir
        self.scope_paths = (
            None if scope_paths is None else set(scope_paths)
        )
        self.terms = list(terms)
        self.match_mode = match_mode
        self.excluded_terms = list(excluded_terms)
        self.qualifying_paths = set(qualifying_paths)

        self.messages = queue.Queue()
        self.cancel_event = None
        self.running = False
        self.closed = False
        self.files_by_term = {}

        self.window = tk.Toplevel(parent)
        self.window.title("Term-map exploration")
        self.window.geometry("900x740")
        self.window.minsize(650, 500)
        self.window.transient(parent)
        self.window.protocol("WM_DELETE_WINDOW", self._close)

        self.anchor_var = tk.StringVar(
            value=self.terms[0] if self.terms else ""
        )
        self.distance_var = tk.StringVar(value="5")
        self.qualified_only_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(
            value="Choose an anchor term and line distance."
        )
        self.files_heading_var = tk.StringVar(
            value="Files containing the selected related term"
        )

        self._build_interface()
        self.parent.after(100, self._poll)

    def _build_interface(self):
        controls = ttk.LabelFrame(
            self.window,
            text="Exploration settings",
            padding=9,
        )
        controls.pack(fill="x", padx=10, pady=(10, 6))

        ttk.Label(controls, text="Anchor term:").grid(
            row=0, column=0, sticky="w"
        )
        self.anchor_combo = ttk.Combobox(
            controls,
            textvariable=self.anchor_var,
            values=self.terms,
            state="readonly",
            width=24,
        )
        self.anchor_combo.grid(
            row=0, column=1, sticky="w", padx=(5, 12)
        )

        ttk.Label(controls, text="Distance (lines):").grid(
            row=0, column=2, sticky="w"
        )
        self.distance_entry = ttk.Entry(
            controls,
            textvariable=self.distance_var,
            width=7,
        )
        self.distance_entry.grid(
            row=0, column=3, sticky="w", padx=(5, 12)
        )

        self.qualified_check = ttk.Checkbutton(
            controls,
            text="Only books that qualified in the last Term-map search",
            variable=self.qualified_only_var,
        )
        self.qualified_check.grid(
            row=1, column=0, columnspan=4, sticky="w", pady=(7, 0)
        )

        buttons = ttk.Frame(controls)
        buttons.grid(row=0, column=4, rowspan=2, padx=(10, 0))
        self.calculate_button = ttk.Button(
            buttons,
            text="Explore",
            command=self._start,
        )
        self.calculate_button.pack(fill="x")
        self.stop_button = ttk.Button(
            buttons,
            text="Stop",
            command=self._stop,
            state="disabled",
        )
        self.stop_button.pack(fill="x", pady=(5, 0))

        ttk.Label(
            self.window,
            textvariable=self.status_var,
            anchor="w",
        ).pack(fill="x", padx=12, pady=(0, 6))

        chart_frame = ttk.LabelFrame(
            self.window,
            text="Most frequent nearby terms · raw matching-line counts",
            padding=6,
        )
        chart_frame.pack(fill="x", padx=10, pady=(0, 7))
        self.chart = tk.Canvas(
            chart_frame,
            height=190,
            highlightthickness=0,
        )
        self.chart.pack(fill="x", expand=True)

        results_panes = ttk.Panedwindow(
            self.window,
            orient=tk.VERTICAL,
        )
        results_panes.pack(
            fill="both",
            expand=True,
            padx=10,
            pady=(0, 10),
        )

        terms_frame = ttk.LabelFrame(
            results_panes,
            text="All related terms",
            padding=6,
        )
        terms_frame.columnconfigure(0, weight=1)
        terms_frame.rowconfigure(0, weight=1)

        self.results_tree = ttk.Treeview(
            terms_frame,
            columns=("term", "count"),
            show="headings",
            height=8,
            selectmode="browse",
        )
        self.results_tree.heading("term", text="Related term")
        self.results_tree.heading("count", text="Matching lines")
        self.results_tree.column("term", width=440, anchor="w")
        self.results_tree.column("count", width=130, anchor="e")
        self.results_tree.grid(row=0, column=0, sticky="nsew")
        self.results_tree.bind(
            "<<TreeviewSelect>>",
            self._show_selected_term_files,
        )

        terms_scrollbar = ttk.Scrollbar(
            terms_frame,
            orient="vertical",
            command=self.results_tree.yview,
        )
        self.results_tree.configure(yscrollcommand=terms_scrollbar.set)
        terms_scrollbar.grid(row=0, column=1, sticky="ns")
        results_panes.add(terms_frame, weight=1)

        files_frame = ttk.LabelFrame(
            results_panes,
            text="",
            padding=6,
        )
        files_frame.columnconfigure(0, weight=1)
        files_frame.rowconfigure(0, weight=1)

        # ttk.LabelFrame has no textvariable option. Use a label widget so
        # the heading can be updated when the user selects a related term.
        self.files_heading_label = ttk.Label(
            files_frame,
            textvariable=self.files_heading_var,
        )
        files_frame.configure(labelwidget=self.files_heading_label)

        self.files_tree = ttk.Treeview(
            files_frame,
            columns=("path", "count"),
            show="headings",
            height=8,
        )
        self.files_tree.heading("path", text="File")
        self.files_tree.heading("count", text="Matching lines")
        self.files_tree.column(
            "path", width=690, minwidth=250, anchor="w"
        )
        self.files_tree.column(
            "count", width=130, minwidth=100, anchor="e"
        )
        self.files_tree.grid(row=0, column=0, sticky="nsew")

        files_scrollbar = ttk.Scrollbar(
            files_frame,
            orient="vertical",
            command=self.files_tree.yview,
        )
        self.files_tree.configure(yscrollcommand=files_scrollbar.set)
        files_scrollbar.grid(row=0, column=1, sticky="ns")
        results_panes.add(files_frame, weight=1)

    def _start(self):
        if self.running:
            return

        try:
            distance = int(self.distance_var.get())
            if distance < 0:
                raise ValueError
        except ValueError:
            messagebox.showerror(
                "Invalid distance",
                "Enter a whole number of zero or more.",
                parent=self.window,
            )
            return

        anchor = self.anchor_var.get()
        if anchor not in self.terms:
            messagebox.showerror(
                "Choose an anchor",
                "Choose an anchor term from the last Term-map search.",
                parent=self.window,
            )
            return

        self.cancel_event = threading.Event()
        self.running = True
        self.calculate_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.anchor_combo.configure(state="disabled")
        self.distance_entry.configure(state="disabled")
        self.qualified_check.configure(state="disabled")
        self.status_var.set("Scanning indexed lines…")
        self.results_tree.delete(*self.results_tree.get_children())
        self.files_tree.delete(*self.files_tree.get_children())
        self.chart.delete("all")
        self.files_by_term = {}

        thread = threading.Thread(
            target=self._scan,
            args=(
                anchor,
                distance,
                self.qualified_only_var.get(),
                self.cancel_event,
            ),
            daemon=True,
        )
        thread.start()

    def _stop(self):
        if self.cancel_event is not None:
            self.cancel_event.set()
            self.stop_button.configure(state="disabled")
            self.status_var.set("Stopping exploration…")

    def _scan(self, anchor, distance, qualified_only, cancel_event):
        """Scan in the background and return counts grouped by term and file."""
        index = SearchIndex(self.index_dir)
        scanned = 0
        cancelled = False

        try:
            scope = self.scope_paths
            if qualified_only:
                scope = (
                    self.qualifying_paths
                    if scope is None
                    else scope & self.qualifying_paths
                )

            patterns = {
                term: make_term_pattern(term, self.match_mode)
                for term in self.terms
            }
            exclusion_patterns = [
                make_term_pattern(term, self.match_mode)
                for term in self.excluded_terms
            ]

            anchors_by_file = {}
            lines_by_term = {
                term: {} for term in self.terms if term != anchor
            }

            index.open()
            try:
                paths_by_file = {
                    file_id: path
                    for file_id, path in index.connection.execute(
                        "SELECT file_id, path FROM indexed_files"
                    )
                }

                for file_id, line_number, body in index.iter_all_lines(scope):
                    if cancel_event.is_set():
                        cancelled = True
                        break

                    scanned += 1
                    if scanned % 5000 == 0:
                        self.messages.put(("progress", scanned))

                    if any(
                        pattern.search(body)
                        for pattern in exclusion_patterns
                    ):
                        continue

                    if patterns[anchor].search(body):
                        anchors_by_file.setdefault(file_id, set()).add(
                            line_number
                        )

                    for term, term_pattern in patterns.items():
                        if term == anchor:
                            continue
                        if term_pattern.search(body):
                            lines_by_term[term].setdefault(
                                file_id, set()
                            ).add(line_number)
            finally:
                index.close()

            sorted_anchors = {
                file_id: sorted(lines)
                for file_id, lines in anchors_by_file.items()
            }
            counts = {term: 0 for term in lines_by_term}
            files_by_term = {term: [] for term in lines_by_term}

            for term, per_file_lines in lines_by_term.items():
                for file_id, matching_lines in per_file_lines.items():
                    anchor_lines = sorted_anchors.get(file_id, [])
                    if not anchor_lines:
                        continue

                    nearby_count = 0
                    for line_number in matching_lines:
                        left = bisect.bisect_left(
                            anchor_lines,
                            line_number - distance,
                        )
                        if (
                            left < len(anchor_lines)
                            and anchor_lines[left] <= line_number + distance
                        ):
                            # Count a matching line once, even when multiple
                            # anchor lines fall within the chosen distance.
                            nearby_count += 1

                    if nearby_count:
                        file_path = paths_by_file.get(file_id)
                        if file_path is None:
                            continue
                        counts[term] += nearby_count
                        files_by_term[term].append(
                            (file_path, nearby_count)
                        )

                files_by_term[term].sort(
                    key=lambda item: (
                        -item[1],
                        str(item[0]).casefold(),
                    )
                )

            self.messages.put((
                "complete",
                counts,
                files_by_term,
                scanned,
                cancelled,
            ))

        except Exception as error:
            try:
                index.close()
            except Exception:
                pass
            self.messages.put(("error", str(error)))

    def _poll(self):
        if self.closed:
            return

        try:
            while True:
                message = self.messages.get_nowait()

                if message[0] == "progress":
                    self.status_var.set(
                        f"Scanned {message[1]:,} indexed lines…"
                    )

                elif message[0] == "complete":
                    _, counts, files_by_term, scanned, cancelled = message
                    self._finish_run()
                    self.files_by_term = files_by_term

                    scope_text = (
                        "qualifying books only"
                        if self.qualified_only_var.get()
                        else "last Term-map search scope"
                    )
                    ending = (
                        " · partial scan stopped by user"
                        if cancelled
                        else ""
                    )
                    self.status_var.set(
                        f"Scanned {scanned:,} lines · {scope_text}{ending}. "
                        "Exclusion-matching lines were omitted."
                    )
                    self._show_counts(counts)

                elif message[0] == "error":
                    self._finish_run()
                    self.status_var.set("Exploration failed.")
                    messagebox.showerror(
                        "Term-map exploration failed",
                        message[1],
                        parent=self.window,
                    )

        except queue.Empty:
            pass

        if not self.closed:
            self.parent.after(100, self._poll)

    def _finish_run(self):
        self.running = False
        self.calculate_button.configure(state="normal")
        self.stop_button.configure(state="disabled")
        self.anchor_combo.configure(state="readonly")
        self.distance_entry.configure(state="normal")
        self.qualified_check.configure(state="normal")

    def _show_counts(self, counts):
        self.results_tree.delete(*self.results_tree.get_children())
        self.files_tree.delete(*self.files_tree.get_children())

        ordered = sorted(
            counts.items(),
            key=lambda item: (-item[1], item[0].casefold()),
        )

        for index, (term, count) in enumerate(ordered):
            self.results_tree.insert(
                "",
                "end",
                iid=f"term_{index}",
                values=(term, f"{count:,}"),
            )

        self.chart.delete("all")
        chart_rows = ordered[:10]
        if not chart_rows:
            self.chart.create_text(
                12,
                18,
                anchor="w",
                text="No related terms to display.",
            )
            return

        width = max(self.chart.winfo_width(), 500)
        label_width = min(180, width // 3)
        count_width = 55
        bar_left = label_width + 8
        bar_right = max(bar_left + 20, width - count_width - 10)
        largest = max(count for _term, count in chart_rows) or 1

        for row, (term, count) in enumerate(chart_rows):
            y = 10 + row * 18
            self.chart.create_text(
                5,
                y + 7,
                anchor="w",
                text=term[:28],
            )
            bar_end = bar_left + (
                (bar_right - bar_left) * count / largest
            )
            self.chart.create_rectangle(
                bar_left,
                y + 2,
                max(bar_left + 1, bar_end),
                y + 13,
                fill="#71866a",
                outline="",
            )
            self.chart.create_text(
                width - 5,
                y + 7,
                anchor="e",
                text=f"{count:,}",
            )

    def _show_selected_term_files(self, _event=None):
        selection = self.results_tree.selection()
        self.files_tree.delete(*self.files_tree.get_children())

        if not selection:
            self.files_heading_var.set(
                "Files containing the selected related term"
            )
            return

        values = self.results_tree.item(selection[0], "values")
        if not values:
            return

        term = values[0]
        file_rows = self.files_by_term.get(term, [])
        self.files_heading_var.set(
            f"Files containing “{term}” within the anchor distance"
        )

        for index, (path, count) in enumerate(file_rows):
            self.files_tree.insert(
                "",
                "end",
                iid=f"file_{index}",
                values=(str(path), f"{count:,}"),
            )

        if not file_rows:
            self.status_var.set(
                f"No nearby matching lines for “{term}” in the scanned scope."
            )

    def _close(self):
        self.closed = True
        if self.cancel_event is not None:
            self.cancel_event.set()
        self.window.destroy()
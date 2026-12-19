from datetime import datetime
from pathlib import Path
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from .. import config as app_config
from ..config import (
    DEFAULT_CONTEXT,
    DEFAULT_CORPUS_DIR,
    DEFAULT_EXPORT_DIR,
    DEFAULT_WINDOW,
    THEMES,
)
from ..exporters import export_csv, export_html, export_markdown
from ..index import SearchIndex, get_markdown_files
from ..query import (
    parse_boolean_query,
    parse_search_query,
    parse_terms,
    query_uses_boolean_syntax,
)
from ..result_store import SearchResultStore
from ..search import (
    display_path,
    format_index_diagnostics,
    format_result_context,
    make_citation,
)
from ..storage import (
    load_app_data,
    load_collections,
    save_app_data,
    save_collections,
)
from ..term_map_explorer import TermMapExplorer
from . import theme
from .dialogs import (
    BookNotesDialog,
    BookSelectionDialog,
    CollectionsDialog,
)
from .worker import task_worker


MENTAT_PYRAMID = r"""               .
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
/=============================\/"""


class CorpusSearchGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Mentat  /  Corpus Research")
        self.root.geometry("1180x820")
        self.root.minsize(820, 600)

        self.data = load_app_data()
        self.collections = load_collections()
        self.theme_name = (
            self.data.get("theme", "Light")
            if self.data.get("theme") in THEMES
            else "Light"
        )
        self.root.configure(bg=app_config.COLORS["paper"])

        self.result_queue = queue.Queue()
        self.cancel_event = None
        self.worker_thread = None
        self.search_running = False
        self.index_running = False
        self.closing = False
        self._close_after_worker = False

        self.result_store = None
        self.result_store_path = None
        self.result_count = 0
        self.comparison_count = 0
        self.current_results = []
        self.current_comparison_rows = []
        self.current_terms = []
        self.current_page_result_by_id = {}
        self.source_item_to_index = {}
        self.comparison_item_to_row = {}
        self.comparison_column_terms = {}
        self.comparison_sort_column = None
        self.comparison_sort_descending = False
        self.history_labels = {}
        self.sort_states = {}
        self.last_report = ""
        self.last_config = {}
        self.last_corpus = Path.cwd()
        self.last_context = DEFAULT_CONTEXT
        self.last_index_dir = None

        self.selected_book_paths = set()
        self.term_map_rank_var = tk.StringVar(value="Raw occurrences")

        self.corpus_var = tk.StringVar(value=self.data.get("corpus_dir", DEFAULT_CORPUS_DIR))
        self.index_var = tk.StringVar(value=self.data.get("index_dir", ""))
        self.mode_var = tk.StringVar(value="Single term")
        self.scope_var = tk.StringVar(value="Whole folder")
        self.search_var = tk.StringVar()
        self.exclude_var = tk.StringVar()
        self.match_mode_var = tk.StringVar(value="Whole word")
        self.window_var = tk.StringVar(value=str(DEFAULT_WINDOW))
        self.context_var = tk.StringVar(value=str(DEFAULT_CONTEXT))
        self.status_var = tk.StringVar(value="Ready")
        self.progress_text_var = tk.StringVar(value="Ready")
        self.selection_var = tk.StringVar(value="No books selected")
        self.history_var = tk.StringVar()

        self.advanced_expanded = False

        self._configure_styles()
        self._build_interface()
        self._refresh_history_menu()
        self._apply_theme(self.theme_name, save=False)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._poll_worker)

    # --------------------------------------------------------
    # THEMING
    # --------------------------------------------------------

    def _configure_styles(self):
        theme.configure_styles(
            self.root,
            app_config.COLORS,
            self.theme_name,
        )
        self._apply_mentat_font_overrides()

    def _apply_theme(self, theme_name, save=True):
        if theme_name not in THEMES:
            theme_name = "Light"

        self.theme_name = theme_name
        app_config.COLORS = THEMES[theme_name]

        theme.configure_styles(
            self.root,
            app_config.COLORS,
            self.theme_name,
        )
        theme.apply_widget_colors(self.root, app_config.COLORS)
        self._apply_mentat_font_overrides()

        if hasattr(self, "theme_button"):
            target = "Dark" if self.theme_name == "Light" else "Light"
            self.theme_button.configure(text=f"{target} mode")

        if hasattr(self, "comparison_tree"):
            theme.apply_comparison_tag_colors(
                self.comparison_tree,
                app_config.COLORS,
            )

        if save:
            self.data["theme"] = self.theme_name
            try:
                self._persist_data()
            except OSError as error:
                self.status_var.set(
                    f"Theme changed, but preference could not be saved: {error}"
                )

    def _apply_mentat_font_overrides(self):
        """Use readable monospaced text for Mentat's terminal-inspired look."""
        style = ttk.Style(self.root)

        style.configure(".", font=("Consolas", 10))
        style.configure("TLabel", font=("Consolas", 10))
        style.configure("Heading.TLabel", font=("Consolas", 15, "bold"))
        style.configure("Muted.TLabel", font=("Consolas", 9))

        style.configure(
            "Logo.TLabel",
            background=app_config.COLORS["paper"],
            foreground=app_config.COLORS["green"],
            font=("Consolas", 5),
            padding=0,
        )

        style.configure("TButton", font=("Consolas", 9, "bold"))
        style.configure("Accent.TButton", font=("Consolas", 10, "bold"))
        style.configure("Stop.TButton", font=("Consolas", 9, "bold"))
        style.configure("TEntry", font=("Consolas", 10))
        style.configure("TCombobox", font=("Consolas", 10))
        style.configure("Treeview", font=("Consolas", 10), rowheight=30)
        style.configure("Treeview.Heading", font=("Consolas", 9, "bold"))

        style.configure(
            "TNotebook",
            borderwidth=0,
            padding=0,
            relief="flat",
        )
        style.configure(
            "TNotebook.Tab",
            font=("Consolas", 10, "bold"),
            borderwidth=0,
        )
        style.configure("TFrame", borderwidth=0, relief="flat")
        style.configure("TLabelframe", borderwidth=0, relief="flat")
        style.configure("Treeview", borderwidth=0, relief="flat")
        style.configure(
            "Treeview.Heading",
            borderwidth=0,
            relief="flat",
        )

    def _toggle_theme(self):
        target = "Dark" if self.theme_name == "Light" else "Light"
        self._apply_theme(target)

    @staticmethod
    def _make_paned_window(parent, orient):
        return tk.PanedWindow(
            parent,
            orient=orient,
            background=app_config.COLORS["paper"],
            sashwidth=4,
            sashrelief=tk.FLAT,
            sashpad=0,
            relief=tk.FLAT,
            bd=0,
            borderwidth=0,
            opaqueresize=True,
        )

    # --------------------------------------------------------
    # INTERFACE
    # --------------------------------------------------------

    def _build_interface(self):
        self.root.grid_rowconfigure(0, weight=0)
        self.root.grid_rowconfigure(1, weight=1)
        self.root.grid_rowconfigure(2, weight=0, minsize=54)
        self.root.grid_columnconfigure(0, weight=1)

        brand_bar = ttk.Frame(self.root, padding=(12, 7))
        brand_bar.grid(row=0, column=0, sticky="ew")
        brand_bar.columnconfigure(1, weight=1)

        ttk.Label(
            brand_bar,
            text=MENTAT_PYRAMID,
            style="Logo.TLabel",
            justify="left",
            anchor="nw",
        ).grid(
            row=0,
            column=0,
            rowspan=2,
            sticky="nw",
            padx=(0, 12),
        )

        ttk.Label(
            brand_bar,
            text="MENTAT",
            style="Heading.TLabel",
            font=("Consolas", 18, "bold"),
        ).grid(row=0, column=1, sticky="sw")

        ttk.Label(
            brand_bar,
            text="CORPUS RESEARCH  //  LOCAL TEXT DATABASE",
            style="Muted.TLabel",
        ).grid(row=1, column=1, sticky="nw", pady=(1, 0))

        self.theme_button = ttk.Button(
            brand_bar,
            text="Light mode",
            command=self._toggle_theme,
        )
        self.theme_button.grid(
            row=0,
            column=2,
            rowspan=2,
            sticky="e",
            padx=(8, 0),
        )

        self.pages = ttk.Notebook(self.root)
        self.pages.grid(
            row=1,
            column=0,
            sticky="nsew",
            padx=9,
            pady=(3, 3),
        )
        self.search_page = ttk.Frame(self.pages, padding=12)
        self.explore_page = ttk.Frame(self.pages, padding=8)
        self.pages.add(self.search_page, text="  Search  ")
        self.pages.add(self.explore_page, text="  Explore  ")

        self._build_search_page()
        self._build_explore_page()
        self._build_status_strip()

    def _build_search_page(self):
        page = self.search_page
        page.columnconfigure(0, weight=1)

        ttk.Label(
            page,
            text=(
                "Search your Markdown corpus. Review passages and export "
                "results in Explore."
            ),
            style="Muted.TLabel",
            wraplength=1050,
        ).grid(row=0, column=0, sticky="w", pady=(0, 10))

        source_frame = ttk.LabelFrame(
            page,
            text="Corpus and database",
            padding=10,
        )
        source_frame.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        source_frame.columnconfigure(1, weight=1)

        ttk.Label(source_frame, text="Corpus folder").grid(
            row=0,
            column=0,
            sticky="w",
            padx=(0, 8),
            pady=4,
        )
        ttk.Entry(
            source_frame,
            textvariable=self.corpus_var,
        ).grid(row=0, column=1, sticky="ew", pady=4)
        ttk.Button(
            source_frame,
            text="Browse…",
            command=self._browse_folder,
        ).grid(row=0, column=2, padx=(7, 0), pady=4)

        ttk.Label(source_frame, text="Database folder").grid(
            row=1,
            column=0,
            sticky="w",
            padx=(0, 8),
            pady=4,
        )
        ttk.Entry(
            source_frame,
            textvariable=self.index_var,
        ).grid(row=1, column=1, sticky="ew", pady=4)
        ttk.Button(
            source_frame,
            text="Browse…",
            command=self._browse_index,
        ).grid(row=1, column=2, padx=(7, 0), pady=4)

        self.index_button = ttk.Button(
            source_frame,
            text="Build / update database",
            command=self._start_index_update,
        )
        self.index_button.grid(row=1, column=3, padx=(7, 0), pady=4)

        ttk.Label(
            source_frame,
            text=(
                "The database is stored separately from your corpus. "
                "Only changed files are updated after the initial build. NOTE: Your database will be at least 3x larger than your markdown corpus."
            ),
            style="Muted.TLabel",
            wraplength=1000,
        ).grid(row=2, column=1, columnspan=3, sticky="w", pady=(4, 0))

        query_frame = ttk.LabelFrame(
            page,
            text="Search",
            padding=10,
        )
        query_frame.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        query_frame.columnconfigure(0, weight=1)

        ttk.Label(
            query_frame,
            text="Query",
            style="Heading.TLabel",
        ).grid(row=0, column=0, sticky="w", pady=(0, 5))

        query_row = ttk.Frame(query_frame)
        query_row.grid(row=1, column=0, sticky="ew")
        query_row.columnconfigure(0, weight=1)

        self.search_entry = ttk.Entry(
            query_row,
            textvariable=self.search_var,
            font=("Consolas", 12),
        )
        self.search_entry.grid(
            row=0,
            column=0,
            sticky="ew",
            padx=(0, 8),
        )

        ttk.Label(query_row, text="Mode").grid(
            row=0,
            column=1,
            sticky="e",
            padx=(0, 5),
        )
        ttk.Combobox(
            query_row,
            textvariable=self.mode_var,
            values=("Single term", "Term map", "Proximity"),
            state="readonly",
            width=14,
        ).grid(row=0, column=2, padx=(0, 8))

        self.run_button = ttk.Button(
            query_row,
            text="Run search",
            command=self._start_search,
            style="Accent.TButton",
        )
        self.run_button.grid(row=0, column=3)

        ttk.Label(
            query_frame,
            text=(
                "Use comma-separated terms, quoted phrases, or uppercase "
                "AND / OR / NOT expressions."
            ),
            style="Muted.TLabel",
        ).grid(row=2, column=0, sticky="w", pady=(6, 0))

        history = ttk.LabelFrame(
            page,
            text="Saved and recent searches",
            padding=8,
        )
        history.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        history.columnconfigure(0, weight=1)

        self.history_combo = ttk.Combobox(
            history,
            textvariable=self.history_var,
            state="readonly",
        )
        self.history_combo.grid(row=0, column=0, sticky="ew")
        self.history_combo.bind(
            "<<ComboboxSelected>>",
            self._load_chosen_search,
        )
        ttk.Button(
            history,
            text="Save current search…",
            command=self._save_current_search,
        ).grid(row=0, column=1, padx=(7, 0))

        self.advanced_button = ttk.Button(
            page,
            text="Advanced options  +",
            command=self._toggle_advanced_options,
        )
        self.advanced_button.grid(row=4, column=0, sticky="w", pady=(0, 6))

        self.advanced_frame = ttk.LabelFrame(
            page,
            text="Advanced search options",
            padding=10,
        )
        self.advanced_frame.grid(row=5, column=0, sticky="ew", pady=(0, 8))
        self.advanced_frame.columnconfigure(1, weight=1)
        self.advanced_frame.columnconfigure(3, weight=1)

        ttk.Label(self.advanced_frame, text="Scope").grid(
            row=0,
            column=0,
            sticky="w",
            padx=(0, 6),
            pady=4,
        )
        ttk.Combobox(
            self.advanced_frame,
            textvariable=self.scope_var,
            values=("Whole folder", "Selected books"),
            state="readonly",
            width=18,
        ).grid(row=0, column=1, sticky="w", pady=4)

        ttk.Button(
            self.advanced_frame,
            text="Choose books…",
            command=self._choose_books,
        ).grid(row=0, column=2, padx=(8, 8), pady=4)

        ttk.Label(
            self.advanced_frame,
            textvariable=self.selection_var,
            style="Muted.TLabel",
        ).grid(row=0, column=3, sticky="w", pady=4)

        ttk.Label(self.advanced_frame, text="Match").grid(
            row=1,
            column=0,
            sticky="w",
            padx=(0, 6),
            pady=4,
        )
        ttk.Combobox(
            self.advanced_frame,
            textvariable=self.match_mode_var,
            values=("Whole word", "Phrase", "Wildcard"),
            state="readonly",
            width=18,
        ).grid(row=1, column=1, sticky="w", pady=4)

        ttk.Label(
            self.advanced_frame,
            text="Proximity window (lines)",
        ).grid(row=1, column=2, sticky="e", padx=(8, 6), pady=4)
        ttk.Entry(
            self.advanced_frame,
            textvariable=self.window_var,
            width=8,
        ).grid(row=1, column=3, sticky="w", pady=4)

        ttk.Label(
            self.advanced_frame,
            text="Exclude terms or phrases",
        ).grid(row=2, column=0, sticky="w", padx=(0, 6), pady=4)
        ttk.Entry(
            self.advanced_frame,
            textvariable=self.exclude_var,
        ).grid(row=2, column=1, columnspan=3, sticky="ew", pady=4)

        ttk.Label(
            self.advanced_frame,
            text="Context lines",
        ).grid(row=3, column=0, sticky="w", padx=(0, 6), pady=4)
        ttk.Entry(
            self.advanced_frame,
            textvariable=self.context_var,
            width=8,
        ).grid(row=3, column=1, sticky="w", pady=4)

        ttk.Label(
            self.advanced_frame,
            text=(
                "Term Map retains its per-book AND/OR behavior. "
                "Proximity checks terms within the selected line window."
            ),
            style="Muted.TLabel",
            wraplength=950,
        ).grid(row=4, column=0, columnspan=4, sticky="w", pady=(6, 0))

        self.advanced_frame.grid_remove()

        tools = ttk.Frame(page)
        tools.grid(row=6, column=0, sticky="ew", pady=(4, 0))
        ttk.Label(
            tools,
            text="Book notes and tags",
            style="Muted.TLabel",
        ).pack(side="left")
        ttk.Button(
            tools,
            text="Manage notes and tags…",
            command=self._book_notes,
        ).pack(side="right")

    def _toggle_advanced_options(self):
        self.advanced_expanded = not self.advanced_expanded
        if self.advanced_expanded:
            self.advanced_frame.grid()
            self.advanced_button.configure(text="Advanced options  −")
        else:
            self.advanced_frame.grid_remove()
            self.advanced_button.configure(text="Advanced options  +")

    def _build_explore_page(self):
        page = self.explore_page
        page.columnconfigure(0, weight=1)
        page.rowconfigure(1, weight=1)

        header = ttk.Frame(page)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 7))
        header.columnconfigure(0, weight=1)

        ttk.Label(
            header,
            text="RESULTS / EXPLORE",
            style="Heading.TLabel",
            font=("Consolas", 15, "bold"),
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            header,
            text="Review passages, compare books, and export the full search.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, sticky="w")

        self.explore_tabs = ttk.Notebook(page)
        self.explore_tabs.grid(row=1, column=0, sticky="nsew")
        self.report_tab = ttk.Frame(self.explore_tabs, padding=6)
        self.sources_tab = ttk.Frame(self.explore_tabs, padding=6)
        self.comparison_tab = ttk.Frame(self.explore_tabs, padding=6)
        self.explore_tabs.add(self.report_tab, text="Report")
        self.explore_tabs.add(self.sources_tab, text="Sources and passages")
        self.explore_tabs.add(self.comparison_tab, text="Book comparison")
        self._build_report_tab()
        self._build_sources_tab()
        self._build_comparison_tab()

    def _build_report_tab(self):
        self.report_tab.columnconfigure(0, weight=1)
        self.report_tab.rowconfigure(1, weight=1)

        ttk.Label(
            self.report_tab,
            text="SEARCH REPORT",
            style="Heading.TLabel",
        ).grid(row=0, column=0, sticky="w", pady=(2, 6))

        report_frame = ttk.Frame(self.report_tab)
        report_frame.grid(row=1, column=0, sticky="nsew")
        report_frame.columnconfigure(0, weight=1)
        report_frame.rowconfigure(0, weight=1)

        self.report_text = tk.Text(
            report_frame,
            wrap="word",
            font=("Consolas", 12),
            relief="flat",
            borderwidth=0,
            highlightthickness=0,
            padx=10,
            pady=9,
        )
        scroll = ttk.Scrollbar(
            report_frame,
            orient="vertical",
            command=self.report_text.yview,
        )
        self.report_text.configure(yscrollcommand=scroll.set)
        self.report_text.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")

        bar = ttk.Frame(self.report_tab)
        bar.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        ttk.Label(bar, text="Export:").pack(side="left")

        for label, kind in (
            ("Markdown…", "md"),
            ("CSV…", "csv"),
            ("HTML…", "html"),
        ):
            ttk.Button(
                bar,
                text=label,
                command=lambda item=kind: self._export(item),
            ).pack(side="left", padx=(7, 0))

    def _build_sources_tab(self):
        self.sources_tab.columnconfigure(0, weight=1)
        self.sources_tab.rowconfigure(0, weight=1)

        panes = self._make_paned_window(self.sources_tab, tk.VERTICAL)
        panes.grid(row=0, column=0, sticky="nsew")

        tree_frame = ttk.Frame(panes, padding=(2, 2, 2, 4))
        tree_frame.columnconfigure(0, weight=1)
        tree_frame.rowconfigure(1, weight=1)

        ttk.Label(
            tree_frame,
            text="SOURCE LOCATIONS",
            style="Heading.TLabel",
        ).grid(row=0, column=0, sticky="w", pady=(0, 5))

        self.source_tree = ttk.Treeview(
            tree_frame,
            columns=("location", "terms", "counts"),
            show="headings",
            selectmode="browse",
        )
        self._setup_sortable_tree(
            self.source_tree,
            {
                "location": ("Book and line", 430, "w"),
                "terms": ("Matched terms", 220, "w"),
                "counts": ("Lines / occurrences", 170, "e"),
            },
            "source",
            self._source_sort_key,
        )
        self.source_tree.grid(row=1, column=0, sticky="nsew")

        self.source_scrollbar = ttk.Scrollbar(
            tree_frame,
            orient="vertical",
            command=self.source_tree.yview,
        )
        self.source_tree.configure(
            yscrollcommand=self.source_scrollbar.set
        )
        self.source_scrollbar.grid(row=1, column=1, sticky="ns")
        self.source_tree.bind(
            "<<TreeviewSelect>>",
            self._show_source_detail,
        )
        self.source_tree.bind(
            "<Double-1>",
            self._open_selected_source,
        )
        panes.add(tree_frame, minsize=170, stretch="always")

        detail = ttk.Frame(panes, padding=(2, 4, 2, 2))
        detail.columnconfigure(0, weight=1)
        detail.rowconfigure(1, weight=1)

        ttk.Label(
            detail,
            text="PASSAGE DETAILS / CITATION",
            style="Heading.TLabel",
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 5))

        self.detail_text = tk.Text(
            detail,
            wrap="word",
            font=("Consolas", 12),
            relief="flat",
            borderwidth=0,
            highlightthickness=0,
            padx=10,
            pady=8,
        )
        self.detail_text.grid(row=1, column=0, sticky="nsew")

        buttons = ttk.Frame(detail, padding=(8, 0, 0, 0))
        buttons.grid(row=1, column=1, sticky="ns")

        for label, command in (
            ("Open source file", self._open_selected_source),
            ("Copy citation", self._copy_citation),
            ("Save citation…", self._save_citation),
            ("Save to collection…", self._save_selected_to_collection),
            ("Browse collections…", self._show_collections),
        ):
            ttk.Button(
                buttons,
                text=label,
                command=command,
            ).pack(fill="x", pady=(0, 5))

        panes.add(detail, minsize=130, stretch="always")

    def _build_comparison_tab(self):
        self.comparison_tab.columnconfigure(0, weight=1)
        self.comparison_tab.rowconfigure(2, weight=1)
        ttk.Label(
            self.comparison_tab,
            text=(
                "Term-map counts are raw matching lines / occurrences. "
                "Click a column heading to sort all comparison rows. "
                "Rank all displayed rows separately with the rank control."
            ),
            wraplength=1000,
            style="Muted.TLabel",
        ).grid(row=0, column=0, sticky="w", pady=(0, 7))

        controls = ttk.Frame(self.comparison_tab)
        controls.grid(row=1, column=0, sticky="ew", pady=(0, 7))
        ttk.Label(controls, text="Rank all rows by:").pack(side="left")
        ttk.Combobox(
            controls,
            textvariable=self.term_map_rank_var,
            values=("Raw occurrences", "Number of matched terms"),
            state="readonly",
            width=31,
        ).pack(side="left", padx=(5, 7))
        ttk.Button(
            controls,
            text="Rank all rows",
            command=self._rank_comparison,
        ).pack(side="left")
        ttk.Button(
            controls,
            text="Explore Term map…",
            command=self._explore_cooccurrence,
        ).pack(side="right")

        frame = ttk.Frame(self.comparison_tab)
        frame.grid(row=2, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        self.comparison_tree = ttk.Treeview(
            frame,
            show="headings",
            selectmode="extended",
        )
        self.comparison_tree.grid(row=0, column=0, sticky="nsew")
        self.comparison_tree.bind(
            "<Double-1>",
            self._use_comparison_books,
        )
        self.comparison_scrollbar = ttk.Scrollbar(
            frame,
            orient="vertical",
            command=self.comparison_tree.yview,
        )
        horizontal = ttk.Scrollbar(
            frame,
            orient="horizontal",
            command=self.comparison_tree.xview,
        )
        self.comparison_tree.configure(
            yscrollcommand=self.comparison_scrollbar.set,
            xscrollcommand=horizontal.set,
        )
        self.comparison_scrollbar.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")

        actions = ttk.Frame(frame)
        actions.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(7, 0))
        ttk.Button(
            actions,
            text="Use selected books for next search",
            command=self._use_comparison_books,
        ).pack(side="left", padx=(8, 0))
        ttk.Button(
            actions,
            text="Clear selection",
            command=lambda: self.comparison_tree.selection_remove(
                self.comparison_tree.selection()
            ),
        ).pack(side="left", padx=(6, 0))

    def _build_status_strip(self):
        strip = ttk.Frame(self.root, padding=(10, 5))
        strip.grid(
            row=2,
            column=0,
            sticky="ew",
            padx=8,
            pady=(0, 5),
        )
        strip.columnconfigure(0, weight=1)

        ttk.Label(
            strip,
            textvariable=self.status_var,
            style="Muted.TLabel",
            anchor="w",
        ).grid(row=0, column=0, sticky="ew")

        self.progress = ttk.Progressbar(
            strip,
            mode="determinate",
            length=210,
            style="Horizontal.TProgressbar",
        )
        self.progress.grid(row=0, column=1, padx=(10, 8))

        ttk.Label(
            strip,
            textvariable=self.progress_text_var,
            width=25,
            anchor="w",
            style="Muted.TLabel",
        ).grid(row=0, column=2, padx=(0, 8))

        self.stop_button = ttk.Button(
            strip,
            text="Stop task",
            command=self._stop_search,
            state="disabled",
            style="Stop.TButton",
        )
        self.stop_button.grid(row=0, column=3)

    # --------------------------------------------------------
    # TABLE SORTING AND RESULT LOADING
    # --------------------------------------------------------

    def _setup_sortable_tree(self, tree, columns, name, key_function):
        for column, (heading, width, anchor) in columns.items():
            tree.heading(
                column,
                text=heading,
                command=lambda selected=column: self._sort_tree(
                    name, tree, selected, key_function
                ),
            )
            tree.column(column, width=width, minwidth=70, anchor=anchor)
        self.sort_states[name] = (None, False)

    def _sort_tree(self, name, tree, column, key_function):
        old_column, reverse = self.sort_states.get(name, (None, False))
        reverse = not reverse if old_column == column else False
        items = list(tree.get_children(""))
        items.sort(
            key=lambda item: key_function(item, column),
            reverse=reverse,
        )
        for position, item in enumerate(items):
            tree.move(item, "", position)
        self.sort_states[name] = (column, reverse)

    def _source_sort_key(self, item_id, column):
        result = self.current_page_result_by_id[item_id]
        if column == "location":
            return (
                str(result["path"]).casefold(),
                result["start"],
                result["end"],
            )
        if column == "terms":
            return ", ".join(result.get("terms", [])).casefold()
        lines = (
            result.get("count", 0)
            if result["kind"] == "book"
            else sum(result.get("line_counts", {}).values())
        )
        occurrences = sum(result.get("occurrence_counts", {}).values())
        return lines, occurrences

    def _comparison_heading_text(self, column, label):
        if column != self.comparison_sort_column:
            return label
        arrow = " ▼" if self.comparison_sort_descending else " ▲"
        return label + arrow

    def _sort_comparison_globally(self, column):
        """Sort all comparison rows in SQLite, then reload them all."""
        if self.result_store is None or self.comparison_count == 0:
            return

        store_column = (
            "book"
            if column == "book"
            else self.comparison_column_terms.get(column)
        )
        if store_column is None:
            return

        if self.comparison_sort_column == store_column:
            self.comparison_sort_descending = (
                not self.comparison_sort_descending
            )
        else:
            self.comparison_sort_column = store_column
            self.comparison_sort_descending = False

        self._load_all_comparison_rows()
        direction = (
            "descending"
            if self.comparison_sort_descending
            else "ascending"
        )
        label = "Book" if store_column == "book" else store_column
        self.status_var.set(
            f"All comparison rows sorted by {label} ({direction})."
        )

    def _load_all_results(self):
        if self.result_store is None:
            self.current_results = []
        else:
            self.current_results = self.result_store.get_results(
                0,
                self.result_count,
            )
        self._populate_source_table()

    def _load_all_comparison_rows(self):
        if self.result_store is None:
            self.current_comparison_rows = []
        else:
            self.current_comparison_rows = (
                self.result_store.get_comparison_rows(
                    0,
                    self.comparison_count,
                    sort_column=self.comparison_sort_column,
                    descending=self.comparison_sort_descending,
                )
            )
        self._populate_comparison_table(
            self.current_comparison_rows,
            self.current_terms,
        )

    # --------------------------------------------------------
    # CORPUS, DATABASE, DIALOGS
    # --------------------------------------------------------

    def _get_corpus_dir(self, show_error=True):
        text = self.corpus_var.get().strip()
        if not text:
            if show_error:
                messagebox.showerror(
                    "Missing folder",
                    "Choose a folder containing Markdown files.",
                )
            return None
        path = Path(text).expanduser().resolve()
        if not path.is_dir():
            if show_error:
                messagebox.showerror(
                    "Invalid folder",
                    "Choose an existing corpus folder.",
                )
            return None
        return path

    def _get_index_dir(self, show_error=True):
        text = self.index_var.get().strip()
        if not text:
            if show_error:
                messagebox.showerror(
                    "Database location required",
                    "Choose a folder for the search database.",
                )
            return None
        return Path(text).expanduser().resolve()

    def _browse_folder(self):
        current = self.corpus_var.get().strip()
        initialdir = (
            current
            if current and Path(current).is_dir()
            else str(Path.home())
        )

        selected = filedialog.askdirectory(
            title="Select Markdown corpus folder",
            initialdir=initialdir,
        )
        if selected:
            resolved = str(Path(selected).resolve())
            self.corpus_var.set(resolved)
            self.data["corpus_dir"] = resolved

            try:
                self._persist_data()
            except OSError as error:
                messagebox.showerror(
                    "Could not save setting",
                    str(error),
                )

            self.selected_book_paths.clear()
            self._update_selection_summary()
            self._clear_comparison()
    def _browse_index(self):
        selected = filedialog.askdirectory(
            title="Choose database folder",
            initialdir=self.index_var.get() or str(Path.home()),
        )
        if selected:
            self.index_var.set(str(Path(selected).resolve()))
            self.data["index_dir"] = self.index_var.get()
            try:
                self._persist_data()
            except OSError as error:
                messagebox.showerror("Could not save setting", str(error))

    def _choose_books(self):
        corpus = self._get_corpus_dir()
        if corpus is None:
            return
        files = get_markdown_files(corpus)
        if not files:
            messagebox.showinfo("No books", "No Markdown files were found.")
            return
        dialog = BookSelectionDialog(
            self.root,
            corpus,
            files,
            self.selected_book_paths & set(files),
        )
        self.root.wait_window(dialog.window)
        if dialog.result is not None:
            self.selected_book_paths = dialog.result
            self.scope_var.set("Selected books")
            self._update_selection_summary()

    def _update_selection_summary(self):
        count = len(self.selected_book_paths)
        self.selection_var.set(
            "No books selected"
            if count == 0
            else f"{count} book{'s' if count != 1 else ''} selected"
        )

    def _book_notes(self):
        corpus = self._get_corpus_dir()
        if corpus is None:
            return
        files = get_markdown_files(corpus)
        if not files:
            messagebox.showinfo("No books", "No Markdown files were found.")
            return
        BookNotesDialog(
            self.root,
            corpus,
            files,
            self.data["books"],
            self._persist_data,
        )

    # --------------------------------------------------------
    # SAVED SEARCHES AND QUERY PARSING
    # --------------------------------------------------------

    def _persist_data(self):
        save_app_data(self.data)

    def _parse_search_query(self, text):
        return parse_search_query(text, self.match_mode_var.get())

    def _parse_terms(self, text, field_name):
        return parse_terms(text, field_name, self.match_mode_var.get())

    def _parse_current_query(self, text, mode):
        if mode != "Term map" and query_uses_boolean_syntax(text):
            ast, terms = parse_boolean_query(
                text,
                self.match_mode_var.get(),
            )
            return terms, "Boolean", ast
        terms, logic = parse_search_query(
            text,
            self.match_mode_var.get(),
        )
        return terms, logic, None

    def _current_config(self, logic=None):
        if logic is None:
            query = self.search_var.get()
            if query.strip():
                _terms, logic, _ast = self._parse_current_query(
                    query,
                    self.mode_var.get(),
                )
            else:
                logic = "AND"
        return {
            "corpus": self.corpus_var.get().strip(),
            "index_dir": self.index_var.get().strip(),
            "mode": self.mode_var.get(),
            "query": self.search_var.get(),
            "excluded": self.exclude_var.get(),
            "logic": logic,
            "match_mode": self.match_mode_var.get(),
            "scope": self.scope_var.get(),
            "selected_paths": [
                str(path) for path in sorted(self.selected_book_paths)
            ],
            "window": self.window_var.get(),
            "context": self.context_var.get(),
        }

    def _apply_config(self, config):
        self.corpus_var.set(config.get("corpus", DEFAULT_CORPUS_DIR))
        self.index_var.set(
            config.get("index_dir", self.data.get("index_dir", ""))
        )
        self.mode_var.set(config.get("mode", "Single term"))
        self.search_var.set(config.get("query", ""))
        self.exclude_var.set(config.get("excluded", ""))
        self.match_mode_var.set(config.get("match_mode", "Whole word"))
        self.scope_var.set(config.get("scope", "Whole folder"))
        self.selected_book_paths = {
            Path(value) for value in config.get("selected_paths", [])
        }
        self.window_var.set(str(config.get("window", DEFAULT_WINDOW)))
        self.context_var.set(str(config.get("context", DEFAULT_CONTEXT)))
        self._update_selection_summary()

    def _refresh_history_menu(self):
        self.history_labels.clear()
        labels = []
        for item in self.data["saved_searches"]:
            label = f"Saved: {item.get('name', 'Unnamed search')}"
            labels.append(label)
            self.history_labels[label] = item.get("config", {})
        for item in self.data["history"]:
            label = (
                f"Recent: {item.get('label', 'Search')} "
                f"({item.get('timestamp', '')})"
            )
            labels.append(label)
            self.history_labels[label] = item.get("config", {})
        self.history_combo["values"] = labels

    def _load_chosen_search(self, _event=None):
        config = self.history_labels.get(self.history_var.get())
        if config:
            self._apply_config(config)

    def _save_current_search(self):
        query = self.search_var.get()
        if not query.strip():
            messagebox.showerror(
                "No search",
                "Enter search terms before saving a search.",
            )
            return
        try:
            _terms, logic, _ast = self._parse_current_query(
                query,
                self.mode_var.get(),
            )
        except ValueError as error:
            messagebox.showerror(
                "Invalid search",
                f"Correct the query before saving it:\n\n{error}",
            )
            return

        name = simpledialog.askstring(
            "Save search",
            "Name this saved search:",
            parent=self.root,
        )
        if not name or not name.strip():
            return
        self.data["saved_searches"].append({
            "name": name.strip(),
            "config": self._current_config(logic),
        })
        try:
            self._persist_data()
        except OSError as error:
            messagebox.showerror("Could not save", str(error))
            return
        self._refresh_history_menu()
        self.status_var.set(f"Saved search: {name.strip()}")

    def _record_history(self, config):
        self.data["history"].insert(0, {
            "label": f"{config['mode']}: {config['query']}",
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "config": config,
        })
        self.data["history"] = self.data["history"][: app_config.MAX_HISTORY]
        self._persist_data()
        self._refresh_history_menu()

    # --------------------------------------------------------
    # TASK START, WORKER QUEUE
    # --------------------------------------------------------

    def _set_busy(self, busy):
        state = "disabled" if busy else "normal"
        self.run_button.configure(state=state)
        self.index_button.configure(state=state)
        self.stop_button.configure(
            state="normal" if busy else "disabled"
        )

    def _start_index_update(self):
        if self.search_running or self.index_running:
            return
        corpus = self._get_corpus_dir()
        index_dir = self._get_index_dir()
        if corpus is None or index_dir is None:
            return

        # File discovery runs in the worker thread, so the GUI stays
        # responsive and can report scanning progress.
        self._begin_task("index", corpus, index_dir, None, None)

    def _start_search(self):
        if self.search_running or self.index_running:
            return
        corpus = self._get_corpus_dir()
        index_dir = self._get_index_dir()
        if corpus is None or index_dir is None:
            return

        # Do not scan the corpus here: discovery is done in the worker.
        # The worker will intersect these paths with the discovered files.
        if self.scope_var.get() == "Selected books":
            if not self.selected_book_paths:
                messagebox.showerror(
                    "No books selected",
                    "Choose books or select Whole folder.",
                )
                return
            scope_paths = {
                str(path.resolve())
                for path in self.selected_book_paths
            }
        else:
            scope_paths = None

        try:
            query = self.search_var.get()
            if not query.strip():
                raise ValueError("Enter include terms.")
            mode = self.mode_var.get()
            match_mode = self.match_mode_var.get()
            terms, logic, query_ast = self._parse_current_query(query, mode)
            excluded = self._parse_terms(
                self.exclude_var.get(),
                "Exclude terms",
            )
            window_size = int(self.window_var.get())
            context = int(self.context_var.get())
            if window_size < 1:
                raise ValueError("Proximity window must be at least 1.")
            if context < 0:
                raise ValueError("Context must be zero or greater.")
        except ValueError as error:
            messagebox.showerror("Invalid search settings", str(error))
            return

        if mode == "Proximity" and query_ast is None and logic == "OR":
            messagebox.showinfo(
                "Proximity uses AND",
                "Legacy Proximity searches require every included term "
                "in a window. OR does not change this behavior.",
            )

        self.current_terms = terms
        config = self._current_config(logic)
        search_config = {
            "scope_paths": scope_paths,
            "mode": mode,
            "terms": terms,
            "excluded": excluded,
            "logic": logic,
            "match_mode": match_mode,
            "window": window_size,
            "context": context,
            "query_ast": query_ast,
            "config": config,
        }
        self.last_index_dir = index_dir
        self._discard_result_store()
        self._begin_task(
            "search",
            corpus,
            index_dir,
            None,
            search_config,
        )

    def _begin_task(self, task, corpus, index_dir, files, search_config):
        self.cancel_event = threading.Event()
        self.progress.stop()

        if files:
            self.progress.configure(
                maximum=max(len(files), 1),
                value=0,
                mode="determinate",
            )
            self.progress_text_var.set(f"0 / {len(files)} files")
        else:
            self.progress.configure(
                maximum=100,
                value=0,
                mode="indeterminate",
            )
            self.progress.start(12)
            self.progress_text_var.set("Scanning corpus files…")

        self.search_running = task == "search"
        self.index_running = task == "index"
        self._set_busy(True)

        self.status_var.set(
            "Scanning files…"
            if files is None
            else (
                "Building / updating database…"
                if task == "index"
                else "Updating database before search…"
            )
        )

        if task == "search":
            self.pages.select(self.explore_page)
            self.explore_tabs.select(self.report_tab)
            self.report_text.delete("1.0", tk.END)
            self.report_text.insert(
                tk.END, "Preparing database and searching…\n"
            )
            self.detail_text.delete("1.0", tk.END)
            self.current_results = []
            self.current_comparison_rows = []
            self.result_count = 0
            self.comparison_count = 0
            self.source_tree.delete(*self.source_tree.get_children())
            self._clear_comparison()

        self.worker_thread = threading.Thread(
            target=task_worker,
            args=(
                task,
                corpus,
                index_dir,
                files,
                self.cancel_event,
                search_config,
                self.result_queue,
            ),
            daemon=True,
        )
        self.worker_thread.start()

    def _stop_search(self):
        if self.cancel_event is not None and (
            self.search_running or self.index_running
        ):
            self.cancel_event.set()
            self.stop_button.configure(state="disabled")
            self.status_var.set("Stopping task…")

    def _poll_worker(self):
        if self.closing:
            if self.worker_thread is not None and self.worker_thread.is_alive():
                self.root.after(100, self._poll_worker)
                return
            self._finish_close()
            return

        self.root.after(100, self._poll_worker)

        try:
            while True:
                item = self.result_queue.get_nowait()

                if item[0] == "phase":
                    _, phase, _done, _total, _name = item

                    if phase == "scan":
                        self.progress.stop()
                        self.progress.configure(mode="indeterminate")
                        self.progress.start(12)
                        self.status_var.set("Scanning files…")
                        self.progress_text_var.set("Finding Markdown files")

                    elif phase == "open":
                        self.progress.stop()
                        self.progress.configure(mode="indeterminate")
                        self.progress.start(12)
                        self.status_var.set("Opening database…")
                        self.progress_text_var.set("Preparing database")

                    elif phase == "prepare":
                        self.status_var.set("Preparing database…")
                        self.progress_text_var.set("Checking database")

                elif item[0] == "scan_complete":
                    _, file_count, _last_directory = item
                    self.progress.stop()
                    self.progress.configure(
                        mode="determinate",
                        maximum=max(file_count, 1),
                        value=0,
                    )
                    self.status_var.set(
                        f"File scan complete: {file_count:,} Markdown files. "
                        "Checking file metadata…"
                    )
                    self.progress_text_var.set(
                        f"{file_count:,} Markdown files"
                    )

                elif item[0] == "progress":
                    _, phase, done, total, name = item

                    if phase == "scan":
                        self.progress.configure(mode="indeterminate")
                        self.status_var.set(
                            f"Scanning files… "
                            f"{done:,} files and entries checked"
                        )
                        self.progress_text_var.set(
                            str(name)[:25] if name else "Scanning corpus"
                        )

                    else:
                        self.progress.stop()
                        self.progress.configure(
                            mode="determinate",
                            maximum=max(total, 1),
                            value=done,
                        )

                        phase_labels = {
                            "metadata": "Checking file metadata",
                            "indexing": "Updating database",
                            "removing": "Removing deleted files",
                        }
                        label = phase_labels.get(phase, phase.title())

                        self.status_var.set(
                            f"{label}: {done:,} / {total:,}"
                            + (f" · {name}" if name else "")
                        )
                        self.progress_text_var.set(
                            f"{done:,} / {total:,} files"
                        )

                elif item[0] == "index_progress":
                    _, done, total, name = item
                    self.progress.stop()
                    self.progress.configure(
                        maximum=max(total, 1),
                        value=done,
                        mode="determinate",
                    )
                    self.progress_text_var.set(
                        f"{done} / {total} · {name[:20]}"
                    )
                    self.status_var.set(f"Updating database: {name}")

                elif item[0] == "search_started":
                    self.progress.stop()
                    self.progress.configure(mode="indeterminate")
                    self.progress.start(12)
                    self.progress_text_var.set("Database line search")
                    self.status_var.set("Searching database…")

                elif item[0] == "search_progress":
                    self.progress_text_var.set(
                        f"{item[1]:,} candidate lines"
                    )

                elif item[0] == "index_complete":
                    _, size, trigram, diagnostics = item
                    self.progress.stop()
                    self.progress.configure(mode="determinate")
                    self.index_running = False
                    self.search_running = False
                    self._set_busy(False)
                    summary, details = format_index_diagnostics(
                        diagnostics, trigram, size
                    )
                    self.status_var.set(f"Database ready. {summary}")
                    self.progress_text_var.set("Database complete")
                    if diagnostics["issues"]:
                        messagebox.showwarning(
                            "Database update diagnostics",
                            details,
                            parent=self.root,
                        )

                elif item[0] == "task_stopped":
                    self.index_running = False
                    self.search_running = False
                    self.progress.stop()
                    self.progress.configure(mode="determinate")
                    self._set_busy(False)
                    self.status_var.set("Task stopped.")
                    self.progress_text_var.set("Stopped")

                elif item[0] == "complete":
                    (
                        _,
                        report,
                        result_path,
                        result_count,
                        comparison_count,
                        cancelled,
                        automatic_markdown,
                        config,
                        corpus,
                        context,
                        diagnostics,
                        trigram,
                        database_size,
                    ) = item

                    self.progress.stop()
                    self.progress.configure(mode="determinate")
                    self.result_store_path = Path(result_path)
                    self.result_store = SearchResultStore.open_existing(
                        result_path
                    )
                    self.result_count = result_count
                    self.comparison_count = comparison_count
                    self.comparison_sort_column = None
                    self.comparison_sort_descending = False
                    self.last_report = report
                    self.last_config = config
                    self.last_corpus = corpus
                    self.last_context = context

                    self.report_text.delete("1.0", tk.END)
                    self.report_text.insert(tk.END, report or "No results.")
                    self._load_all_results()

                    if self.comparison_count:
                        self._load_all_comparison_rows()
                        self.explore_tabs.select(self.comparison_tab)
                    else:
                        self.explore_tabs.select(self.report_tab)

                    self.search_running = False
                    self.index_running = False
                    self._set_busy(False)

                    if cancelled:
                        self.status_var.set(
                            f"Search stopped; retained {result_count:,} "
                            "partial results."
                        )
                        self.progress_text_var.set("Stopped")
                    else:
                        summary, _details = format_index_diagnostics(
                            diagnostics, trigram, database_size
                        )
                        status = (
                            f"Search complete: {result_count:,} results. "
                            f"{summary}"
                        )
                        if isinstance(automatic_markdown, Path):
                            status += (
                                f" Markdown saved: {automatic_markdown}"
                            )
                        elif automatic_markdown:
                            status += f" {automatic_markdown}"
                        try:
                            self._record_history(config)
                        except OSError as error:
                            status += (
                                f" History could not be saved: {error}"
                            )
                        self.status_var.set(status)
                        self.progress_text_var.set("Search complete")

                elif item[0] == "error":
                    _, error, task = item
                    self.progress.stop()
                    self.progress.configure(mode="determinate")
                    self.search_running = False
                    self.index_running = False
                    self._set_busy(False)
                    if task == "search":
                        self.report_text.delete("1.0", tk.END)
                        self.report_text.insert(
                            tk.END, f"Search failed:\n{error}"
                        )
                    else:
                        messagebox.showerror("Database update failed", error)
                    self.status_var.set("Task failed.")
                    self.progress_text_var.set("")

        except queue.Empty:
            pass

    # --------------------------------------------------------
    # RESULTS, LAZY CONTEXT, CITATIONS
    # --------------------------------------------------------

    def _populate_source_table(self):
        self.source_tree.delete(*self.source_tree.get_children())
        self.current_page_result_by_id = {}

        for result in self.current_results:
            result_id = result.get("_result_id")
            if result_id is None:
                continue

            start = result["start"]
            end = result["end"]
            location = display_path(result["path"], self.last_corpus)
            location += f":{start}" if start == end else f":{start}-{end}"
            terms = ", ".join(result.get("terms", []))
            line_count = (
                result.get("count", 0)
                if result.get("kind") == "book"
                else sum(result.get("line_counts", {}).values())
            )
            occurrences = sum(result.get("occurrence_counts", {}).values())
            item_id = f"result_{result_id}"
            self.current_page_result_by_id[item_id] = result
            self.source_tree.insert(
                "",
                "end",
                iid=item_id,
                values=(location, terms, f"{line_count} / {occurrences}"),
            )

        self.sort_states["source"] = (None, False)

    def _selected_result(self):
        selection = self.source_tree.selection()
        if not selection:
            return None
        return self.current_page_result_by_id.get(selection[0])

    def _load_context(self, result):
        """Fetch context only for the selected result or requested citation."""
        hydrated = dict(result)
        if hydrated.get("kind") == "book":
            hydrated["lines"] = {}
            return hydrated

        file_id = hydrated.get("file_id")
        if file_id is None:
            raise ValueError("Result is missing its indexed file ID.")

        index = SearchIndex(self.last_index_dir)
        index.open()
        try:
            first = max(1, hydrated["start"] - self.last_context)
            last = min(
                hydrated["line_count"],
                hydrated["end"] + self.last_context,
            )
            hydrated["lines"] = index.fetch_lines(
                file_id,
                range(first, last + 1),
            )
        finally:
            index.close()
        return hydrated

    def _show_source_detail(self, _event=None):
        result = self._selected_result()
        if result is None:
            return

        self.detail_text.delete("1.0", tk.END)
        self.detail_text.insert(tk.END, f"Source: {result['path']}\n")
        if result["start"] == result["end"]:
            self.detail_text.insert(tk.END, f"Line: {result['start']}\n")
        else:
            self.detail_text.insert(
                tk.END, f"Lines: {result['start']}-{result['end']}\n"
            )
        self.detail_text.insert(
            tk.END,
            f"Matched terms: {', '.join(result.get('terms', []))}\n",
        )

        if result.get("line_counts"):
            self.detail_text.insert(tk.END, "Counts by term:\n")
            for term in result.get("terms", []):
                self.detail_text.insert(
                    tk.END,
                    f"  {term}: "
                    f"{result['line_counts'].get(term, 0)} matching line(s), "
                    f"{result.get('occurrence_counts', {}).get(term, 0)} "
                    "occurrence(s)\n",
                )

        self.detail_text.insert(tk.END, "\n")
        if result.get("kind") == "book":
            self.detail_text.insert(
                tk.END,
                "Book-level term-map summary. "
                "Use Book comparison to review per-term counts.",
            )
            return

        try:
            hydrated = self._load_context(result)
            self.detail_text.insert(
                tk.END,
                format_result_context(hydrated, self.last_context),
            )
        except Exception as error:
            self.detail_text.insert(
                tk.END,
                f"Could not load source context: {error}",
            )

    def _open_selected_source(self, _event=None):
        result = self._selected_result()
        if result is None:
            messagebox.showinfo(
                "No result selected",
                "Select a source location first.",
            )
            return
        try:
            if sys.platform == "win32":
                os.startfile(str(result["path"]))
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(result["path"])])
            else:
                subprocess.Popen(["xdg-open", str(result["path"])])
        except (OSError, AttributeError) as error:
            messagebox.showerror("Could not open file", str(error))

    def _copy_citation(self):
        result = self._selected_result()
        if result is None:
            messagebox.showinfo(
                "No result selected",
                "Select a source location before copying a citation.",
            )
            return
        try:
            hydrated = self._load_context(result)
            citation = make_citation(
                hydrated,
                self.last_corpus,
                self.last_context,
            )
        except Exception as error:
            messagebox.showerror("Citation failed", str(error))
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(citation)
        self.status_var.set("Citation copied to clipboard.")

    def _save_citation(self):
        result = self._selected_result()
        if result is None:
            messagebox.showinfo(
                "No result selected",
                "Select a source location before saving a citation.",
            )
            return

        destination = filedialog.asksaveasfilename(
            title="Save citation snippet",
            defaultextension=".md",
            filetypes=[
                ("Markdown", "*.md"),
                ("Text", "*.txt"),
                ("All files", "*.*"),
            ],
            initialdir=str(DEFAULT_EXPORT_DIR),
            initialfile="citation.md",
        )
        if not destination:
            return
        try:
            hydrated = self._load_context(result)
            citation = make_citation(
                hydrated,
                self.last_corpus,
                self.last_context,
            )
            Path(destination).write_text(
                citation + "\n",
                encoding="utf-8",
            )
        except (OSError, RuntimeError, ValueError) as error:
            messagebox.showerror("Could not save citation", str(error))
            return
        self.status_var.set(f"Citation saved: {destination}")

    # --------------------------------------------------------
    # COMPARISON, COLLECTIONS, TERM-MAP EXPLORATION, EXPORTS
    # --------------------------------------------------------

    def _rank_comparison(self):
        if not self.comparison_item_to_row:
            messagebox.showinfo(
                "No comparison results",
                "Run a Term map search first.",
                parent=self.root,
            )
            return

        criterion = self.term_map_rank_var.get()
        items = list(self.comparison_tree.get_children(""))

        def key(item_id):
            row = self.comparison_item_to_row[item_id]
            if criterion == "Raw occurrences":
                return row["total_occurrences"]
            return sum(
                count["occurrences"] > 0
                for count in row["counts"].values()
            )

        items.sort(key=key, reverse=True)
        for position, item in enumerate(items):
            self.comparison_tree.move(item, "", position)
        self.status_var.set(
            f"All comparison rows ranked by {criterion}."
        )

    def _explore_cooccurrence(self):
        """Launch the replacement Term-map exploration dialog."""
        if self.last_config.get("mode") != "Term map":
            messagebox.showinfo(
                "Term-map search required",
                "Run a Term map search before exploring related terms.",
                parent=self.root,
            )
            return

        if self.result_store is None or not self.current_terms:
            messagebox.showinfo(
                "No Term-map results",
                "Run a Term map search first.",
                parent=self.root,
            )
            return

        try:
            excluded_terms = self._parse_terms(
                self.last_config.get("excluded", ""),
                "Exclude terms",
            )

            scope_paths = None
            if self.last_config.get("scope") == "Selected books":
                scope_paths = set(
                    self.last_config.get("selected_paths", [])
                )

            qualifying_paths = {
                str(row["path"])
                for row in self.result_store.iter_comparison_rows()
                if row.get("qualifies")
            }

            TermMapExplorer(
                parent=self.root,
                index_dir=self.last_index_dir,
                scope_paths=scope_paths,
                terms=self.current_terms,
                match_mode=self.last_config.get(
                    "match_mode",
                    "Whole word",
                ),
                excluded_terms=excluded_terms,
                qualifying_paths=qualifying_paths,
            )
        except Exception as error:
            messagebox.showerror(
                "Could not open Term-map exploration",
                str(error),
                parent=self.root,
            )

    def _save_selected_to_collection(self):
        result = self._selected_result()
        if result is None:
            messagebox.showinfo(
                "No result selected",
                "Select a source passage first.",
                parent=self.root,
            )
            return
        if result.get("kind") == "book":
            messagebox.showinfo(
                "No individual passage",
                "A book-level Term-map result is not a passage citation. "
                "Select a Single term or Proximity result instead.",
                parent=self.root,
            )
            return

        name = simpledialog.askstring(
            "Save to collection",
            "Collection name:",
            parent=self.root,
        )
        if not name or not name.strip():
            return
        name = name.strip()

        collection = next(
            (
                item for item in self.collections
                if item.get("name", "").casefold() == name.casefold()
            ),
            None,
        )
        if collection is None:
            collection = {"name": name, "items": []}
            self.collections.append(collection)

        note = simpledialog.askstring(
            "Researcher note",
            "Optional researcher note (kept separate from the excerpt):",
            parent=self.root,
        )
        try:
            hydrated = self._load_context(result)
            excerpt = format_result_context(hydrated, self.last_context)
        except Exception as error:
            messagebox.showerror(
                "Could not load passage",
                str(error),
                parent=self.root,
            )
            return

        collection["items"].append({
            "source_path": str(result["path"]),
            "start_line": result["start"],
            "end_line": result["end"],
            "excerpt": excerpt,
            "matched_terms": list(result.get("terms", [])),
            "query": self.last_config.get("query", ""),
            "captured_at": datetime.now().isoformat(timespec="seconds"),
            "researcher_note": note or "",
        })
        try:
            save_collections(self.collections)
        except OSError as error:
            messagebox.showerror(
                "Could not save collection", str(error), parent=self.root
            )
            return
        self.status_var.set(f"Passage saved to collection “{name}”.")

    def _show_collections(self):
        CollectionsDialog(self.root, self.collections)

    def _export(self, file_type):
        if not self.last_report or self.result_store is None:
            messagebox.showinfo(
                "No results", "Run a search before exporting."
            )
            return

        extensions = {
            "md": (".md", [("Markdown", "*.md")]),
            "csv": (".csv", [("CSV", "*.csv")]),
            "html": (".html", [("HTML", "*.html")]),
        }
        extension, filetypes = extensions[file_type]
        destination = filedialog.asksaveasfilename(
            title=f"Export {file_type.upper()} report",
            defaultextension=extension,
            filetypes=filetypes + [("All files", "*.*")],
            initialdir=str(DEFAULT_EXPORT_DIR),
            initialfile=(
                f"corpus_search_{datetime.now():%Y%m%d_%H%M%S}"
                f"{extension}"
            ),
        )
        if not destination:
            return

        index = SearchIndex(self.last_index_dir)
        try:
            index.open()

            def context_loader(result, context):
                hydrated = dict(result)
                if hydrated.get("kind") == "book":
                    hydrated["lines"] = {}
                    return hydrated
                file_id = hydrated.get("file_id")
                if file_id is None:
                    raise ValueError(
                        "Result is missing its indexed file ID."
                    )
                first = max(1, hydrated["start"] - context)
                last = min(
                    hydrated["line_count"],
                    hydrated["end"] + context,
                )
                hydrated["lines"] = index.fetch_lines(
                    file_id,
                    range(first, last + 1),
                )
                return hydrated

            if file_type == "md":
                export_markdown(
                    destination,
                    self.last_report,
                    self.last_config,
                    corpus_dir=self.last_corpus,
                    context=self.last_context,
                    context_loader=context_loader,
                    result_store=self.result_store,
                )
            elif file_type == "csv":
                export_csv(
                    destination,
                    None,
                    None,
                    self.last_config,
                    self.last_corpus,
                    self.last_context,
                    result_store=self.result_store,
                    context_loader=context_loader,
                )
            else:
                export_html(
                    destination,
                    self.last_report,
                    None,
                    None,
                    self.last_config,
                    self.last_corpus,
                    self.last_context,
                    result_store=self.result_store,
                    context_loader=context_loader,
                )
        except Exception as error:
            messagebox.showerror("Export failed", str(error))
            return
        finally:
            index.close()

        self.status_var.set(f"Exported {file_type.upper()}: {destination}")

    # --------------------------------------------------------
    # COMPARISON TABLE
    # --------------------------------------------------------

    def _clear_comparison(self):
        if not hasattr(self, "comparison_tree"):
            return
        self.current_comparison_rows = []
        self.comparison_item_to_row = {}
        self.comparison_column_terms = {}
        self.comparison_sort_column = None
        self.comparison_sort_descending = False
        self.comparison_tree.delete(
            *self.comparison_tree.get_children()
        )
        self.comparison_tree["columns"] = ()
        self.sort_states["comparison"] = (None, False)

    def _populate_comparison_table(self, rows, terms):
        self.comparison_tree.delete(
            *self.comparison_tree.get_children()
        )
        self.comparison_item_to_row = {}
        columns = ["book"] + [
            f"term_{index}" for index in range(len(terms))
        ]
        self.comparison_tree["columns"] = columns
        self.comparison_column_terms = {
            f"term_{index}": term for index, term in enumerate(terms)
        }

        book_heading = self._comparison_heading_text("book", "Book")
        self.comparison_tree.heading(
            "book",
            text=book_heading,
            command=lambda: self._sort_comparison_globally("book"),
        )
        self.comparison_tree.column(
            "book", width=390, minwidth=160, anchor="w"
        )

        for index, term in enumerate(terms):
            column = f"term_{index}"
            heading = self._comparison_heading_text(column, term)
            self.comparison_tree.heading(
                column,
                text=heading,
                command=lambda selected=column:
                    self._sort_comparison_globally(selected),
            )
            self.comparison_tree.column(
                column, width=145, minwidth=90, anchor="center"
            )

        highest = max(
            (
                count["lines"]
                for row in rows
                for count in row["counts"].values()
            ),
            default=1,
        )
        for row in rows:
            row_id = row.get("_comparison_id")
            if row_id is None:
                continue
            item_id = f"comparison_{row_id}"
            self.comparison_item_to_row[item_id] = row
            values = [display_path(row["path"], self.last_corpus)]
            for term in terms:
                count = row["counts"].get(
                    term,
                    {"lines": 0, "occurrences": 0},
                )
                values.append(
                    f"{count['lines']} lines / "
                    f"{count['occurrences']} occurrences"
                )
            ratio = row["total_lines"] / max(highest, 1)
            tag = (
                "none" if row["total_lines"] == 0
                else "low" if ratio < 0.34
                else "medium" if ratio < 0.67
                else "high"
            )
            self.comparison_tree.insert(
                "",
                "end",
                iid=item_id,
                values=values,
                tags=(tag,),
            )

        theme.apply_comparison_tag_colors(
            self.comparison_tree,
            app_config.COLORS,
        )

    def _use_comparison_books(self, _event=None):
        selected = self.comparison_tree.selection()
        paths = {
            self.comparison_item_to_row[item]["path"]
            for item in selected
            if item in self.comparison_item_to_row
        }
        if not paths:
            messagebox.showinfo(
                "No books selected",
                "Select one or more comparison rows first.",
                parent=self.root,
            )
            return
        self.selected_book_paths = paths
        self.scope_var.set("Selected books")
        self._update_selection_summary()
        self.pages.select(self.search_page)
        self.status_var.set(
            f"{len(paths)} comparison book(s) selected for the next search."
        )

    # --------------------------------------------------------
    # TEMPORARY STORE CLEANUP
    # --------------------------------------------------------

    def _discard_result_store(self):
        if self.result_store is not None:
            self.result_store.close(delete=True)
        elif self.result_store_path is not None:
            try:
                store = SearchResultStore.open_existing(
                    self.result_store_path
                )
                store.close(delete=True)
            except (OSError, RuntimeError):
                pass
        self.result_store = None
        self.result_store_path = None
        self.result_count = 0
        self.comparison_count = 0
        self.current_results = []
        self.current_comparison_rows = []

    def _on_close(self):
        if self.closing:
            return
        self.closing = True
        self._close_after_worker = True
        if self.cancel_event is not None:
            self.cancel_event.set()
        if self.worker_thread is not None and self.worker_thread.is_alive():
            self.status_var.set("Stopping task before cleanup…")
            self.root.after(100, self._poll_worker)
        else:
            self._finish_close()

    def _finish_close(self):
        while True:
            try:
                item = self.result_queue.get_nowait()
            except queue.Empty:
                break
            if item and item[0] == "complete" and len(item) > 2:
                path = Path(item[2])
                if path != self.result_store_path:
                    try:
                        temporary = SearchResultStore.open_existing(path)
                        temporary.close(delete=True)
                    except (OSError, RuntimeError):
                        pass

        self._discard_result_store()
        self.root.destroy()


def main():
    root = tk.Tk()
    CorpusSearchGUI(root)
    root.mainloop()

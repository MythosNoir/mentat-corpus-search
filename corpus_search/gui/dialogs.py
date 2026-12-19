import os
from pathlib import Path
import subprocess
import sys
import tkinter as tk
from tkinter import messagebox, ttk

from ..search import display_path


class CollectionsDialog:
    """Browse captured passages and reopen their original source files."""

    def __init__(self, parent, collections):
        self.collections = collections
        self.visible_items = []
        self.window = tk.Toplevel(parent)
        self.window.title("Research collections")
        self.window.geometry("900x620")
        self.window.transient(parent)

        outer = ttk.Frame(self.window, padding=10)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.columnconfigure(1, weight=2)
        outer.rowconfigure(1, weight=1)

        ttk.Label(outer, text="Collection").grid(
            row=0, column=0, sticky="w"
        )
        self.collection_var = tk.StringVar()
        self.collection_combo = ttk.Combobox(
            outer,
            textvariable=self.collection_var,
            state="readonly",
        )
        self.collection_combo.grid(
            row=0, column=0, sticky="ew", pady=(22, 6)
        )
        self.collection_combo.bind(
            "<<ComboboxSelected>>", self._refresh_items
        )

        ttk.Label(outer, text="Captured passages").grid(
            row=0, column=1, sticky="w"
        )

        self.item_list = tk.Listbox(outer, exportselection=False)
        self.item_list.grid(
            row=1, column=0, sticky="nsew", padx=(0, 8)
        )
        self.item_list.bind("<<ListboxSelect>>", self._show_item)

        right = ttk.Frame(outer)
        right.grid(row=1, column=1, sticky="nsew")
        right.rowconfigure(0, weight=1)
        right.columnconfigure(0, weight=1)

        self.detail = tk.Text(right, wrap="word")
        self.detail.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(
            right, orient="vertical", command=self.detail.yview
        )
        scroll.grid(row=0, column=1, sticky="ns")
        self.detail.configure(yscrollcommand=scroll.set)

        buttons = ttk.Frame(outer)
        buttons.grid(
            row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0)
        )
        ttk.Button(
            buttons, text="Open source", command=self._open_source
        ).pack(side="left")
        ttk.Button(
            buttons, text="Close", command=self.window.destroy
        ).pack(side="right")

        names = [
            item.get("name", "Unnamed collection")
            for item in collections
        ]
        self.collection_combo["values"] = names
        if names:
            self.collection_combo.current(0)
            self._refresh_items()
        else:
            self.detail.insert(
                "1.0",
                "No saved collections yet. Select a passage in Search "
                "results and use “Save to collection…”.",
            )

    def _selected_collection(self):
        index = self.collection_combo.current()
        if index < 0 or index >= len(self.collections):
            return None
        return self.collections[index]

    def _refresh_items(self, _event=None):
        self.item_list.delete(0, tk.END)
        self.detail.delete("1.0", tk.END)
        collection = self._selected_collection()
        self.visible_items = (
            collection.get("items", []) if collection else []
        )

        for item in self.visible_items:
            path = item.get("source_path", "(unknown source)")
            start = item.get("start_line", "")
            end = item.get("end_line", start)
            location = f"{path}:{start}"
            if end != start:
                location += f"-{end}"
            self.item_list.insert(tk.END, location)

    def _show_item(self, _event=None):
        selection = self.item_list.curselection()
        if not selection:
            return
        item = self.visible_items[selection[0]]
        self.detail.delete("1.0", tk.END)
        self.detail.insert(
            "1.0",
            f"Source: {item.get('source_path', '')}\n"
            f"Lines: {item.get('start_line', '')}"
            f"-{item.get('end_line', '')}\n"
            f"Captured: {item.get('captured_at', '')}\n"
            f"Search: {item.get('query', '')}\n"
            f"Matched terms: {', '.join(item.get('matched_terms', []))}\n\n"
            "RESEARCHER NOTE\n"
            f"{item.get('researcher_note', '')}\n\n"
            "CAPTURED SOURCE EXCERPT\n"
            f"{item.get('excerpt', '')}\n",
        )

    def _open_source(self):
        selection = self.item_list.curselection()
        if not selection:
            messagebox.showinfo(
                "No passage selected",
                "Select a captured passage first.",
                parent=self.window,
            )
            return
        path = Path(self.visible_items[selection[0]].get("source_path", ""))
        if not path.exists():
            messagebox.showwarning(
                "Source unavailable",
                f"The source file could not be found:\n{path}",
                parent=self.window,
            )
            return
        try:
            if sys.platform == "win32":
                os.startfile(str(path))
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except (OSError, AttributeError) as error:
            messagebox.showerror(
                "Could not open source",
                str(error),
                parent=self.window,
            )


class BookNotesDialog:
    def __init__(self, parent, corpus_dir, files, book_data, on_save):
        self.files = files
        self.book_data = book_data
        self.on_save = on_save
        self.current_path = None
        self.window = tk.Toplevel(parent)
        self.window.title("Book notes and tags")
        self.window.geometry("850x570")
        self.window.transient(parent)

        outer = ttk.Frame(self.window, padding=10)
        outer.pack(fill="both", expand=True)

        left = ttk.Frame(outer)
        left.pack(side="left", fill="both", expand=True)
        ttk.Label(left, text="Books in corpus").pack(anchor="w")
        self.book_list = tk.Listbox(left, exportselection=False, width=42)
        self.book_list.pack(fill="both", expand=True, pady=(4, 0))
        for path in files:
            self.book_list.insert(tk.END, display_path(path, corpus_dir))
        self.book_list.bind("<<ListboxSelect>>", self._selected)

        right = ttk.Frame(outer, padding=(12, 0, 0, 0))
        right.pack(side="left", fill="both", expand=True)
        ttk.Label(right, text="Tags (comma-separated)").pack(anchor="w")
        self.tags_var = tk.StringVar()
        ttk.Entry(right, textvariable=self.tags_var).pack(
            fill="x", pady=(4, 12)
        )
        ttk.Label(right, text="Research notes").pack(anchor="w")
        self.notes = tk.Text(right, wrap="word")
        self.notes.pack(fill="both", expand=True, pady=(4, 10))

        buttons = ttk.Frame(right)
        buttons.pack(fill="x")
        ttk.Button(
            buttons, text="Save book notes", command=self._save
        ).pack(side="left")
        ttk.Button(
            buttons, text="Close", command=self.window.destroy
        ).pack(side="right")

        if files:
            self.book_list.selection_set(0)
            self._load_book(files[0])

    def _selected(self, _event=None):
        selection = self.book_list.curselection()
        if selection:
            self._load_book(self.files[selection[0]])

    def _load_book(self, path):
        self.current_path = path
        record = self.book_data.get(str(path), {})
        self.tags_var.set(", ".join(record.get("tags", [])))
        self.notes.delete("1.0", tk.END)
        self.notes.insert("1.0", record.get("notes", ""))

    def _save(self):
        if self.current_path is None:
            return
        self.book_data[str(self.current_path)] = {
            "tags": [
                tag.strip()
                for tag in self.tags_var.get().split(",")
                if tag.strip()
            ],
            "notes": self.notes.get("1.0", "end-1c"),
        }
        try:
            self.on_save()
        except OSError as error:
            messagebox.showerror(
                "Could not save", str(error), parent=self.window
            )
            return
        messagebox.showinfo(
            "Saved", "Book notes and tags saved.", parent=self.window
        )


class BookSelectionDialog:
    def __init__(self, parent, corpus_dir, files, initially_selected):
        self.corpus_dir = corpus_dir
        self.files = files
        self.result = None
        self.visible_paths = []
        self.window = tk.Toplevel(parent)
        self.window.title("Choose books")
        self.window.geometry("700x580")
        self.window.transient(parent)
        self.window.grab_set()

        self.search_var = tk.StringVar()
        self.count_var = tk.StringVar()
        self.check_vars = {
            path: tk.BooleanVar(
                master=self.window,
                value=path in initially_selected,
            )
            for path in files
        }

        outer = ttk.Frame(self.window, padding=10)
        outer.pack(fill="both", expand=True)
        ttk.Label(
            outer, text="Filter by filename or folder path:"
        ).pack(anchor="w")
        ttk.Entry(outer, textvariable=self.search_var).pack(
            fill="x", pady=(3, 6)
        )

        toolbar = ttk.Frame(outer)
        toolbar.pack(fill="x", pady=(0, 5))
        ttk.Button(
            toolbar,
            text="Select all shown",
            command=lambda: self._set_visible(True),
        ).pack(side="left")
        ttk.Button(
            toolbar,
            text="Clear shown",
            command=lambda: self._set_visible(False),
        ).pack(side="left", padx=(6, 0))
        ttk.Label(toolbar, textvariable=self.count_var).pack(side="right")

        list_frame = ttk.Frame(outer)
        list_frame.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(list_frame, highlightthickness=0)
        scrollbar = ttk.Scrollbar(
            list_frame,
            orient="vertical",
            command=self.canvas.yview,
        )
        self.canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.checklist = ttk.Frame(self.canvas)
        self.canvas_window = self.canvas.create_window(
            (0, 0), window=self.checklist, anchor="nw"
        )
        self.checklist.bind(
            "<Configure>",
            lambda _event: self.canvas.configure(
                scrollregion=self.canvas.bbox("all")
            ),
        )
        self.canvas.bind(
            "<Configure>",
            lambda event: self.canvas.itemconfigure(
                self.canvas_window, width=event.width
            ),
        )
        self.search_var.trace_add("write", self._refresh)
        self._refresh()

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", pady=(8, 0))
        ttk.Button(
            buttons, text="Cancel", command=self.window.destroy
        ).pack(side="right")
        ttk.Button(
            buttons,
            text="Use selected books",
            command=self._accept,
        ).pack(side="right", padx=(0, 6))

    def _refresh(self, *_args):
        query = self.search_var.get().strip().casefold()
        self.visible_paths = [
            path for path in self.files
            if not query
            or query in display_path(path, self.corpus_dir).casefold()
        ]
        for child in self.checklist.winfo_children():
            child.destroy()
        for path in self.visible_paths:
            ttk.Checkbutton(
                self.checklist,
                text=display_path(path, self.corpus_dir),
                variable=self.check_vars[path],
                command=self._update_count,
            ).pack(anchor="w", fill="x", padx=4, pady=2)
        self.canvas.yview_moveto(0)
        self._update_count()

    def _update_count(self):
        selected_total = sum(
            variable.get() for variable in self.check_vars.values()
        )
        visible_selected = sum(
            self.check_vars[path].get()
            for path in self.visible_paths
        )
        self.count_var.set(
            f"{selected_total} selected; "
            f"{visible_selected} of {len(self.visible_paths)} shown"
        )

    def _set_visible(self, value):
        for path in self.visible_paths:
            self.check_vars[path].set(value)
        self._update_count()

    def _accept(self):
        self.result = {
            path for path, variable in self.check_vars.items()
            if variable.get()
        }
        if not self.result:
            messagebox.showerror(
                "No books selected",
                "Select at least one book.",
                parent=self.window,
            )
            return
        self.window.destroy()
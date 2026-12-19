import tkinter as tk
from tkinter import messagebox, ttk
import tkinter.font as tkfont


def _classic_font_family(root):
    """Choose an available compact font close to the Windows 3.x UI font."""
    try:
        available = {name.casefold(): name for name in tkfont.families(root)}
    except tk.TclError:
        available = {}

    for candidate in (
        "MS Sans Serif",
        "Microsoft Sans Serif",
        "Tahoma",
        "Arial",
    ):
        if candidate.casefold() in available:
            return available[candidate.casefold()]

    return "TkDefaultFont"


def configure_styles(root, colors, theme_name):
    """Configure compact, beveled styles inspired by classic Windows dialogs."""
    style = ttk.Style(root)

    # The clam theme permits more control over colors and 3-D-like borders
    # than the modern themed Windows controls.
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    c = colors
    font_family = _classic_font_family(root)
    normal_font = (font_family, 9)
    small_font = (font_family, 8)
    heading_font = (font_family, 9, "bold")

    style.configure(
        ".",
        background=c["paper"],
        foreground=c["ink"],
        font=normal_font,
    )

    style.configure(
        "TFrame",
        background=c["paper"],
    )
    style.configure(
        "TLabel",
        background=c["paper"],
        foreground=c["ink"],
        font=normal_font,
    )
    style.configure(
        "Heading.TLabel",
        background=c["paper"],
        foreground=c["green_dark"],
        font=heading_font,
    )
    style.configure(
        "Muted.TLabel",
        background=c["paper"],
        foreground=c["muted"],
        font=small_font,
    )

    style.configure(
        "TLabelframe",
        background=c["paper"],
        bordercolor=c["line"],
        lightcolor=c["white"],
        darkcolor=c["line"],
        borderwidth=2,
        relief="groove",
    )
    style.configure(
        "TLabelframe.Label",
        background=c["paper"],
        foreground=c["ink"],
        font=heading_font,
    )

    button_options = {
        "background": c["paper_dark"],
        "foreground": c["ink"],
        "bordercolor": c["line"],
        "lightcolor": c["white"],
        "darkcolor": c["line"],
        "borderwidth": 2,
        "relief": "raised",
        "padding": (8, 3),
        "font": normal_font,
    }
    style.configure("TButton", **button_options)
    style.map(
        "TButton",
        relief=[
            ("pressed", "sunken"),
            ("active", "raised"),
        ],
        background=[
            ("disabled", c["paper_dark"]),
            ("pressed", c["paper_dark"]),
            ("active", c["paper_dark"]),
        ],
        foreground=[
            ("disabled", c["muted"]),
            ("pressed", c["ink"]),
        ],
    )

    style.configure(
        "Accent.TButton",
        background=c["paper_dark"],
        foreground=c["green_dark"],
        bordercolor=c["line"],
        lightcolor=c["white"],
        darkcolor=c["line"],
        borderwidth=2,
        relief="raised",
        padding=(8, 3),
        font=heading_font,
    )
    style.map(
        "Accent.TButton",
        relief=[
            ("pressed", "sunken"),
            ("active", "raised"),
        ],
        background=[
            ("pressed", c["paper_dark"]),
            ("active", c["paper_dark"]),
            ("disabled", c["paper_dark"]),
        ],
        foreground=[
            ("disabled", c["muted"]),
        ],
    )

    style.configure(
        "Stop.TButton",
        background=c["paper_dark"],
        foreground=c["ink"],
        bordercolor=c["line"],
        lightcolor=c["white"],
        darkcolor=c["line"],
        borderwidth=2,
        relief="raised",
        padding=(8, 3),
        font=normal_font,
    )
    style.map(
        "Stop.TButton",
        relief=[
            ("pressed", "sunken"),
            ("active", "raised"),
        ],
        background=[
            ("pressed", c["paper_dark"]),
            ("active", c["paper_dark"]),
            ("disabled", c["paper_dark"]),
        ],
        foreground=[
            ("disabled", c["muted"]),
        ],
    )

    style.configure(
        "TEntry",
        fieldbackground=c["panel"],
        foreground=c["ink"],
        insertcolor=c["ink"],
        bordercolor=c["line"],
        lightcolor=c["white"],
        darkcolor=c["line"],
        borderwidth=2,
        relief="sunken",
        padding=(3, 2),
        font=normal_font,
    )

    style.configure(
        "TCombobox",
        fieldbackground=c["panel"],
        foreground=c["ink"],
        arrowcolor=c["ink"],
        bordercolor=c["line"],
        lightcolor=c["white"],
        darkcolor=c["line"],
        borderwidth=2,
        relief="sunken",
        padding=(3, 2),
        font=normal_font,
    )
    style.map(
        "TCombobox",
        fieldbackground=[
            ("readonly", c["panel"]),
            ("disabled", c["paper_dark"]),
        ],
        foreground=[
            ("readonly", c["ink"]),
            ("disabled", c["muted"]),
        ],
    )

    style.configure(
        "TRadiobutton",
        background=c["paper"],
        foreground=c["ink"],
        font=normal_font,
        padding=(2, 1),
    )
    style.map(
        "TRadiobutton",
        background=[
            ("active", c["paper"]),
            ("disabled", c["paper"]),
        ],
        foreground=[
            ("disabled", c["muted"]),
        ],
    )

    style.configure(
        "TCheckbutton",
        background=c["paper"],
        foreground=c["ink"],
        font=normal_font,
        padding=(2, 1),
    )
    style.map(
        "TCheckbutton",
        background=[
            ("active", c["paper"]),
            ("disabled", c["paper"]),
        ],
        foreground=[
            ("disabled", c["muted"]),
        ],
    )

    style.configure(
        "Treeview",
        background=c["panel"],
        fieldbackground=c["panel"],
        foreground=c["ink"],
        rowheight=21,
        bordercolor=c["line"],
        lightcolor=c["white"],
        darkcolor=c["line"],
        borderwidth=2,
        relief="sunken",
        font=normal_font,
    )
    style.map(
        "Treeview",
        background=[
            ("selected", c["select_bg"]),
        ],
        foreground=[
            ("selected", c["select_fg"]),
        ],
    )

    style.configure(
        "Treeview.Heading",
        background=c["paper_dark"],
        foreground=c["ink"],
        bordercolor=c["line"],
        lightcolor=c["white"],
        darkcolor=c["line"],
        borderwidth=2,
        relief="raised",
        padding=(5, 2),
        font=heading_font,
    )
    style.map(
        "Treeview.Heading",
        relief=[
            ("pressed", "sunken"),
            ("active", "raised"),
        ],
        background=[
            ("active", c["paper_dark"]),
        ],
    )

    style.configure(
        "TNotebook",
        background=c["paper"],
        bordercolor=c["line"],
        lightcolor=c["white"],
        darkcolor=c["line"],
        borderwidth=2,
        relief="raised",
    )
    style.configure(
        "TNotebook.Tab",
        background=c["paper_dark"],
        foreground=c["ink"],
        bordercolor=c["line"],
        lightcolor=c["white"],
        darkcolor=c["line"],
        borderwidth=2,
        relief="raised",
        padding=(8, 3),
        font=normal_font,
    )
    style.map(
        "TNotebook.Tab",
        relief=[
            ("selected", "sunken"),
            ("active", "raised"),
        ],
        background=[
            ("selected", c["paper"]),
            ("active", c["paper_dark"]),
        ],
        foreground=[
            ("selected", c["ink"]),
            ("active", c["ink"]),
        ],
    )

    style.configure(
        "Horizontal.TProgressbar",
        troughcolor=c["panel"],
        background=c["green"],
        bordercolor=c["line"],
        lightcolor=c["white"],
        darkcolor=c["line"],
        borderwidth=2,
        relief="sunken",
    )
    style.configure(
        "TSeparator",
        background=c["line"],
    )


def _apply_menu_colors(root, colors):
    """Recolor the classic Tk menus installed by install_classic_menubar."""
    menu_widgets = getattr(root, "_corpus_search_classic_menus", ())
    font_family = _classic_font_family(root)
    menu_font = (font_family, 9)

    for menu in menu_widgets:
        try:
            menu.configure(
                background=colors["paper"],
                foreground=colors["ink"],
                activebackground=colors["select_bg"],
                activeforeground=colors["select_fg"],
                disabledforeground=colors["muted"],
                selectcolor=colors["ink"],
                borderwidth=1,
                relief="raised",
                activeborderwidth=1,
                font=menu_font,
            )
        except tk.TclError:
            pass


def install_classic_menubar(root, app, colors):
    """Install File, Search, Mode, View, and Help menus for the main window."""
    bar = tk.Menu(root, tearoff=False)

    file_menu = tk.Menu(bar, tearoff=False)
    file_menu.add_command(
        label="Export Markdown…",
        command=lambda: app._export("md"),
        underline=7,
    )
    file_menu.add_command(
        label="Export CSV…",
        command=lambda: app._export("csv"),
        underline=7,
    )
    file_menu.add_command(
        label="Export HTML…",
        command=lambda: app._export("html"),
        underline=7,
    )
    file_menu.add_separator()
    file_menu.add_command(
        label="Exit",
        command=app._on_close,
        underline=1,
    )
    bar.add_cascade(label="File", menu=file_menu, underline=0)

    search_menu = tk.Menu(bar, tearoff=False)
    search_menu.add_command(
        label="Run Search",
        command=app._start_search,
        underline=0,
    )
    search_menu.add_command(
        label="Build / Update Index",
        command=app._start_index_update,
        underline=0,
    )
    search_menu.add_command(
        label="Stop Task",
        command=app._stop_search,
        underline=0,
    )
    bar.add_cascade(label="Search", menu=search_menu, underline=0)

    mode_menu = tk.Menu(bar, tearoff=False)
    for label, value in (
        ("Single term", "Single term"),
        ("Term map", "Term map"),
        ("Proximity", "Proximity"),
    ):
        mode_menu.add_radiobutton(
            label=label,
            variable=app.mode_var,
            value=value,
        )
    mode_menu.add_separator()

    match_menu = tk.Menu(mode_menu, tearoff=False)
    for label, value in (
        ("Whole word", "Whole word"),
        ("Phrase", "Phrase"),
        ("Wildcard", "Wildcard"),
    ):
        match_menu.add_radiobutton(
            label=label,
            variable=app.match_mode_var,
            value=value,
        )
    mode_menu.add_cascade(label="Match type", menu=match_menu)
    bar.add_cascade(label="Mode", menu=mode_menu, underline=0)

    view_menu = tk.Menu(bar, tearoff=False)
    view_menu.add_command(
        label="Light mode",
        command=lambda: app._apply_theme("Light"),
    )
    view_menu.add_command(
        label="Dark mode",
        command=lambda: app._apply_theme("Dark"),
    )
    bar.add_cascade(label="View", menu=view_menu, underline=0)

    help_menu = tk.Menu(bar, tearoff=False)
    help_menu.add_command(
        label="About Corpus Search",
        command=lambda: messagebox.showinfo(
            "About Corpus Search",
            "Corpus Search\n"
            "A local Markdown corpus search and research tool.",
            parent=root,
        ),
    )
    bar.add_cascade(label="Help", menu=help_menu, underline=0)

    root.configure(menu=bar)
    root._corpus_search_classic_menus = (
        bar,
        file_menu,
        search_menu,
        mode_menu,
        match_menu,
        view_menu,
        help_menu,
    )
    _apply_menu_colors(root, colors)
    return bar


def apply_widget_colors(root, colors):
    """Apply the selected palette to Tk widgets beneath the root."""
    root.configure(bg=colors["paper"])

    widgets = [root]
    while widgets:
        widget = widgets.pop()
        try:
            widgets.extend(widget.winfo_children())
        except tk.TclError:
            pass

        try:
            if isinstance(widget, (tk.Text, tk.Listbox)):
                widget.configure(
                    bg=colors["panel"],
                    fg=colors["ink"],
                    insertbackground=colors["ink"],
                    selectbackground=colors["select_bg"],
                    selectforeground=colors["select_fg"],
                    highlightbackground=colors["line"],
                    highlightcolor=colors["green"],
                    highlightthickness=1,
                    borderwidth=2,
                    relief="sunken",
                )
            elif isinstance(widget, tk.Canvas):
                widget.configure(
                    bg=colors["paper"],
                    highlightbackground=colors["line"],
                    highlightthickness=1,
                )
            elif isinstance(widget, tk.PanedWindow):
                widget.configure(
                    background=colors["paper"],
                    sashrelief=tk.RAISED,
                    relief=tk.RAISED,
                    bd=2,
                )
        except tk.TclError:
            pass

    _apply_menu_colors(root, colors)


def apply_comparison_tag_colors(tree, colors):
    """Apply the current palette to comparison heatmap tags."""
    tree.tag_configure("none", background=colors["tree_none"])
    tree.tag_configure("low", background=colors["tree_low"])
    tree.tag_configure("medium", background=colors["tree_medium"])
    tree.tag_configure("high", background=colors["tree_high"])
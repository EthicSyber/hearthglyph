"""hearthglyph.term - a from-scratch terminal engine.

Layers, lowest to highest:

* :mod:`.width`    - Unicode cell widths and grapheme clusters
* :mod:`.color`    - colors (16/256/truecolor with automatic downsampling) and styles
* :mod:`.ansi`     - raw escape sequences
* :mod:`.keys`     - keyboard / mouse / paste / focus event parser
* :mod:`.terminal` - modes, input, size, attribute-style formatting
* :mod:`.buffer`   - cell buffers, clipped surfaces, diffing renderer
* :mod:`.markup`   - ``[bold red]inline[/]`` style markup
* :mod:`.layout`   - rectangles and splits
* :mod:`.widgets`  - menus, inputs, controls, tables, trees, tabs, split panes,
                     forms, progress, charts, a text editor
* :mod:`.app`      - scene stack, fixed-tick loop, dialogs, error policies, headless mode
* :mod:`.tools`    - inline helpers for ordinary scripts: tables, trees, panels,
                     progress, spinners, prompts and pickers

All errors derive from :class:`hearthglyph.errors.HearthglyphException`.
"""
from .app import App, Dialog, Scene, alert, confirm, mouse_in
from .buffer import Buffer, Screen, Surface, BORDERS
from .color import Color, Style, style
from .keys import Event, Focus, InputParser, Key, KeyboardMode, KeyRelease, Mouse, Paste, Resize
from .held import HeldKeys, KeyFrame
from .layout import Rect
from .pixels import PixelCanvas, draw_pixels, pixel_mode, pixel_modes, pixel_size
from .anim import Animator, Frames, Gradient, Particles, Timeline, Tween, transition
from . import motion             # also registers the bezier easings ("ease", "overshoot"…)
from .history import History
from .store import Settings, Store, atomic_write, config_dir, data_dir
from .words import language, set_language, tr
from .fuzzy import fuzzy_filter, fuzzy_match
from .markup import escape as escape_markup, length as markup_length, parse as parse_markup
from .terminal import Terminal
from .theme import Theme, current as current_theme, set_theme
from .widgets import (BarChart, Button, Checkbox, Column, Field, FocusGroup, Form, LogView, Menu, MenuItem, Pager,
                      ProgressBar, RadioGroup, ScrollView, Select, Slider, Sparkline, Spinner, SplitPane, Switch,
                      Table, Tabs, TextArea, TextInput, Tree, TreeNode, Widget, gauge, key_hints, panel, scrollbar,
                      sparkline, CodeView, DatePicker, GridEditor, Markdown, highlight, HexView, JsonView, LogViewer,
                      follow_file, read_csv, read_records, table_for, RecordView, DiffView, Accordion, Fold,
                      Breadcrumbs, NumberBox, ComboBox, MultiSelect, SortableList, ToggleGroup)
from .width import display_width, graphemes, truncate, wrap
from .dialogs import Command, CommandPalette, FilePicker, TextPrompt, ask_text, open_palette, pick_file  # noqa: E402
from .process import Jobs, JobsPanel, Process, ProcessPanel, run_command  # noqa: E402
from .logs import compile_query, parse_log, read_log  # noqa: E402
from .diff import diff_json, diff_lines, unified  # noqa: E402
from .keymap import Action, KeyHelp, Keymap, all_commands, find_action, run_action, show_keys  # noqa: E402
from .dragdrop import DragData, DragDrop, dropped_paths  # noqa: E402
from .layouts import Layouts  # noqa: E402
from .argform import ArgsScene, ask_args, form_for  # noqa: E402
from .widgets.charts import Histogram, LineChart, histogram  # noqa: E402

__all__ = [
    "motion",
    "App", "Dialog", "Scene", "alert", "confirm", "mouse_in", "Buffer", "Screen", "Surface", "BORDERS",
    "Color", "Style", "style", "Event", "Focus", "InputParser", "Key", "Mouse", "Paste", "Resize", "Rect",
    "KeyRelease", "KeyboardMode", "HeldKeys", "KeyFrame",
    "escape_markup", "markup_length", "parse_markup", "Terminal", "Theme", "current_theme", "set_theme",
    "LogView", "Menu", "MenuItem", "Pager", "TextInput", "gauge", "key_hints", "panel", "scrollbar",
    "Widget", "BarChart", "Button", "Checkbox", "Column", "Field", "FocusGroup", "Form", "ProgressBar", "RadioGroup",
    "ScrollView", "Select", "Slider", "Sparkline", "Spinner", "SplitPane", "Switch", "Table", "Tabs", "TextArea",
    "Tree", "TreeNode", "sparkline", "Accordion", "Fold", "Breadcrumbs", "NumberBox", "ComboBox", "MultiSelect",
    "SortableList", "ToggleGroup", "DragData", "DragDrop", "dropped_paths",
    "display_width", "graphemes", "truncate", "wrap", "draw_pixels", "pixel_size", "PixelCanvas", "pixel_mode", "pixel_modes",
    "Animator", "Frames", "Gradient", "Particles", "Timeline", "Tween", "transition",
    "History", "Settings", "Store", "atomic_write", "config_dir", "data_dir", "tr", "language", "set_language",
    "Command", "CommandPalette", "FilePicker", "open_palette", "pick_file", "TextPrompt", "ask_text", "GridEditor", "fuzzy_filter", "fuzzy_match",
    "CodeView", "Markdown", "DatePicker", "highlight",
    "HexView", "JsonView", "LogViewer", "follow_file", "read_csv", "read_records", "table_for",
    "Jobs", "JobsPanel", "Process", "ProcessPanel", "run_command",
    "RecordView", "DiffView", "parse_log", "read_log", "compile_query", "diff_lines", "diff_json", "unified",
    "Keymap", "Action", "KeyHelp", "show_keys", "all_commands", "find_action", "run_action", "Layouts", "ask_args", "form_for", "ArgsScene",
    "LineChart", "Histogram", "histogram",
]

"""Widgets. Each draws into a Surface you give it and handles events; focusable
widgets (``can_focus``) work with :class:`FocusGroup` for tab navigation.

* basic      - Menu, LogView, Pager, TextInput, gauge, scrollbar, panel, key_hints
* controls   - Button, Checkbox, Switch, RadioGroup, Select, Slider
* extras     - Accordion, Breadcrumbs, NumberBox, ComboBox, MultiSelect, SortableList, ToggleGroup
* data       - Table/Column, Tree/TreeNode, Sparkline/sparkline, BarChart
* containers - FocusGroup, Tabs, SplitPane, ScrollView, Form/Field + validators
* progress   - ProgressBar, Spinner
* textarea   - TextArea
* reader     - Markdown, CodeView, highlight
* calendar   - DatePicker
* grid       - GridEditor
* viewers    - read_csv/read_records/table_for, JsonView, LogViewer/follow_file, HexView
* imageview  - ImageView (PNG and GIF, zoom, pan, animation)
* explore    - RecordView (records with filters and summaries), DiffView
* charts     - LineChart, Histogram/histogram
"""
from .basic import (LogView, Menu, MenuItem, Pager, TextInput, Toast, Widget, gauge, key_hints, panel, scrollbar)
from .containers import Field, FocusGroup, Form, ScrollView, SplitPane, Tabs, length, matches, number, required
from .controls import Button, Checkbox, RadioGroup, Select, Slider, Switch
from .extras import Accordion, Breadcrumbs, ComboBox, Fold, MultiSelect, NumberBox, SortableList, ToggleGroup
from .data import BarChart, Column, Sparkline, Table, Tree, TreeNode, sparkline
from .progress import SPINNERS, ProgressBar, Spinner
from .textarea import TextArea
from .reader import CodeView, Markdown, highlight, language_for
from .calendar import DatePicker
from .grid import GridEditor
from .imageview import ImageView
from .viewers import (FileFollower, HexView, JsonView, LogHandler, LogViewer, columns_for, follow_file, json_tree, read_csv,
                      read_records, table_for)
from .explore import DiffView, RecordView
from .charts import BrailleCanvas, Histogram, LineChart, histogram

__all__ = [
    "Widget", "Menu", "MenuItem", "LogView", "Pager", "TextInput", "Toast", "gauge", "key_hints", "panel",
    "scrollbar", "Button", "Checkbox", "Switch", "RadioGroup", "Select", "Slider", "Accordion", "Fold", "Breadcrumbs",
    "NumberBox", "ComboBox", "MultiSelect", "SortableList", "ToggleGroup", "Table", "Column", "Tree",
    "TreeNode", "Sparkline", "sparkline", "BarChart", "FocusGroup", "Tabs", "SplitPane", "ScrollView", "Form",
    "Field", "required", "length", "number", "matches", "ProgressBar", "Spinner", "SPINNERS", "TextArea",
    "CodeView", "Markdown", "highlight", "language_for", "DatePicker", "GridEditor",
    "JsonView", "json_tree", "LogViewer", "LogHandler", "follow_file", "FileFollower", "HexView", "ImageView", "read_csv", "read_records",
    "columns_for", "table_for", "RecordView", "DiffView", "LineChart", "Histogram", "histogram", "BrailleCanvas",
]

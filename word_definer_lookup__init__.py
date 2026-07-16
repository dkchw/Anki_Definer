# Word Definer / Multi-Dictionary Lookup (Amboss-style)
#
# Select a word anywhere in Anki (Reviewer, Card Previewer, Editor fields)
# and press a shortcut (default Shift+Alt+W) -- no menu click needed. A
# definer opens showing one tab per configured dictionary (each tab is a
# small embedded browser), with the first dictionary's tab shown first.
#
# Two display modes (choose in Tools > Configure Dictionaries...):
#   - Popup:  a frameless panel that disappears as soon as you click
#             anywhere outside it (or press Escape).
#   - Window: a normal, persistent window that stays open until you
#             close it, and that you can keep flipping tabs on.
#
# Right-click on a selection still works too, as an alternative trigger.
#
# URLs use {{str}} as the placeholder for the looked-up word, e.g.:
#   https://www.linguee.com/german-english/translation/{{str}}.html

from urllib.parse import quote
import json
import os
import webbrowser

from aqt import mw, gui_hooks
from aqt.qt import (
    QApplication,
    QAction,
    QMenu,
    QDialog,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QTabWidget,
    QLabel,
    QPushButton,
    QComboBox,
    QTableWidget,
    QTableWidgetItem,
    QDialogButtonBox,
    QHeaderView,
    QInputDialog,
    QLineEdit,
    QFileDialog,
    QCursor,
    QKeySequence,
    QShortcut,
    QUrl,
    Qt,
)
from aqt.utils import tooltip, showInfo, showWarning

try:
    from PyQt6.QtWebEngineWidgets import QWebEngineView
except ImportError:  # pragma: no cover - older Anki bundles PyQt5
    from PyQt5.QtWebEngineWidgets import QWebEngineView

ADDON_NAME = __name__

DEFAULT_CONFIG = {
    "dictionaries": [
        {"name": "Linguee", "url": "https://www.linguee.com/german-english/translation/{{str}}.html"},
        {"name": "Cambridge Dictionary", "url": "https://dictionary.cambridge.org/dictionary/english/{{str}}"},
        {"name": "Wiktionary", "url": "https://en.wiktionary.org/wiki/{{str}}"},
    ],
    "shortcut": "Shift+Alt+W",
    "mode": "popup",  # "popup" or "window"
    "popup_width": 950,
    "popup_height": 650,
}


def get_config() -> dict:
    conf = mw.addonManager.getConfig(ADDON_NAME)
    if not conf:
        conf = dict(DEFAULT_CONFIG)
    for key, value in DEFAULT_CONFIG.items():
        conf.setdefault(key, value)
    return conf


def save_config(conf: dict) -> None:
    mw.addonManager.writeConfig(ADDON_NAME, conf)


def get_dictionaries() -> list:
    return get_config().get("dictionaries") or []


def build_url(url_template: str, word: str) -> str:
    encoded = quote(word.strip())
    if "{{str}}" in url_template:
        return url_template.replace("{{str}}", encoded)
    if "{word}" in url_template:  # backwards compatibility
        return url_template.replace("{word}", encoded)
    sep = "&" if "?" in url_template else "?"
    return f"{url_template}{sep}q={encoded}"


# ---------------------------------------------------------------------------
# Shared tab-building logic (used by both the Popup and the Window)
# ---------------------------------------------------------------------------

def _populate_tabs(tabs: QTabWidget, url_label: QLabel, word: str, dictionaries: list) -> None:
    def refresh_label():
        view = tabs.currentWidget()
        if view is not None:
            url_label.setText(view.url().toString())

    for entry in dictionaries:
        name = entry.get("name") or "Dictionary"
        url_template = entry.get("url") or ""
        view = QWebEngineView(tabs)
        view.urlChanged.connect(lambda _qurl, v=view: refresh_label() if v is tabs.currentWidget() else None)
        if url_template:
            view.load(QUrl(build_url(url_template, word)))
        tabs.addTab(view, name)

    tabs.currentChanged.connect(lambda _i: refresh_label())
    if tabs.count():
        tabs.setCurrentIndex(0)
        refresh_label()


def _build_toolbar(container_layout, tabs: QTabWidget, extra_buttons=None):
    toolbar = QHBoxLayout()
    url_label = QLabel("")
    url_label.setStyleSheet("color: palette(mid);")
    toolbar.addWidget(url_label, 1)

    def reload_current():
        view = tabs.currentWidget()
        if view is not None:
            view.reload()

    def open_external():
        view = tabs.currentWidget()
        if view is not None:
            webbrowser.open(view.url().toString())

    reload_btn = QPushButton("Reload")
    reload_btn.setFlat(True)
    reload_btn.clicked.connect(reload_current)
    toolbar.addWidget(reload_btn)

    open_btn = QPushButton("Open in Browser")
    open_btn.setFlat(True)
    open_btn.clicked.connect(open_external)
    toolbar.addWidget(open_btn)

    if extra_buttons:
        for btn in extra_buttons:
            toolbar.addWidget(btn)

    container_layout.addLayout(toolbar)
    return url_label


# ---------------------------------------------------------------------------
# Window mode: persistent, normal window with a title bar
# ---------------------------------------------------------------------------

class DefinerWindow(QDialog):
    def __init__(self, parent, word: str, dictionaries: list):
        super().__init__(parent)
        self.word = word
        self.setWindowTitle(f'Definer \u2014 "{word}"')
        conf = get_config()
        self.resize(conf.get("popup_width", 950), conf.get("popup_height", 650))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)

        self.tabs = QTabWidget(self)
        layout.addWidget(self.tabs, 1)

        url_label = _build_toolbar(layout, self.tabs)
        _populate_tabs(self.tabs, url_label, word, dictionaries)


# ---------------------------------------------------------------------------
# Popup mode: frameless, auto-dismisses on outside click / Escape
# ---------------------------------------------------------------------------

class DefinerPopup(QWidget):
    def __init__(self, word: str, dictionaries: list):
        super().__init__(None, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.word = word
        self.dictionaries = dictionaries
        conf = get_config()
        self.resize(conf.get("popup_width", 950), conf.get("popup_height", 650))
        self.setObjectName("definerPopupRoot")
        self.setStyleSheet(
            "#definerPopupRoot { border: 1px solid palette(mid); background: palette(window); }"
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)

        header = QHBoxLayout()
        header.setContentsMargins(8, 4, 4, 0)
        title = QLabel(f"<b>{word}</b>")
        header.addWidget(title, 1)

        pin_btn = QPushButton("Pin as Window")
        pin_btn.setFlat(True)
        pin_btn.clicked.connect(self._pin_as_window)
        header.addWidget(pin_btn)

        close_btn = QPushButton("\u2715")
        close_btn.setFlat(True)
        close_btn.setFixedWidth(28)
        close_btn.clicked.connect(self.close)
        header.addWidget(close_btn)

        outer.addLayout(header)

        self.tabs = QTabWidget(self)
        outer.addWidget(self.tabs, 1)

        url_label = _build_toolbar(outer, self.tabs)
        _populate_tabs(self.tabs, url_label, word, dictionaries)

    def _pin_as_window(self) -> None:
        win = DefinerWindow(mw, self.word, self.dictionaries)
        win.show()
        win.raise_()
        win.activateWindow()
        self.close()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def show_near_cursor(self) -> None:
        pos = QCursor.pos()
        screen = QApplication.screenAt(pos) or QApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else None
        x, y = pos.x(), pos.y()
        w, h = self.width(), self.height()
        if geo is not None:
            if x + w > geo.right():
                x = geo.right() - w
            if y + h > geo.bottom():
                y = geo.bottom() - h
            x = max(geo.left(), x)
            y = max(geo.top(), y)
        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()


# ---------------------------------------------------------------------------
# Entry point that respects the configured mode; keeps a live reference so
# the widget isn't garbage-collected while shown.
# ---------------------------------------------------------------------------

_active_definer = None


def show_definer(word: str) -> None:
    global _active_definer
    word = (word or "").strip()
    if not word:
        tooltip("No word selected.")
        return

    dictionaries = get_dictionaries()
    if not dictionaries:
        showInfo(
            "No dictionaries are configured.\n\n"
            "Go to Tools > Configure Dictionaries... to add at least one."
        )
        return

    mode = get_config().get("mode", "popup")

    if _active_definer is not None:
        try:
            _active_definer.close()
        except Exception:
            pass
        _active_definer = None

    if mode == "window":
        widget = DefinerWindow(mw, word, dictionaries)
        widget.setWindowModality(Qt.WindowModality.NonModal)
        widget.show()
        widget.raise_()
        widget.activateWindow()
    else:
        widget = DefinerPopup(word, dictionaries)
        widget.destroyed.connect(_clear_active_definer)
        widget.show_near_cursor()

    _active_definer = widget


def _clear_active_definer(*_args) -> None:
    global _active_definer
    _active_definer = None


# ---------------------------------------------------------------------------
# Getting the current text selection from wherever focus currently is
# (Reviewer webview, Card Previewer webview, or an Editor field)
# ---------------------------------------------------------------------------

def _find_focused_webview():
    widget = QApplication.focusWidget()
    while widget is not None:
        if isinstance(widget, QWebEngineView):
            return widget
        widget = widget.parentWidget()
    return None


def get_current_selection() -> str:
    view = _find_focused_webview()
    if view is not None:
        try:
            return view.selectedText()
        except Exception:
            return ""
    return ""


# ---------------------------------------------------------------------------
# Shortcut: select text anywhere, press the shortcut, popup/window appears
# immediately -- no button or menu click needed.
# ---------------------------------------------------------------------------

def on_shortcut_triggered() -> None:
    selected = get_current_selection()
    if not selected.strip():
        tooltip("Select a word first, then press the shortcut.")
        return
    show_definer(selected.strip())


_global_shortcut = None


def _install_global_shortcut() -> None:
    global _global_shortcut
    shortcut_str = get_config().get("shortcut") or DEFAULT_CONFIG["shortcut"]
    try:
        if _global_shortcut is None:
            _global_shortcut = QShortcut(QKeySequence(shortcut_str), mw)
            # ApplicationShortcut: fires no matter which Anki window (main
            # window, Browse, Add, Previewer) currently has focus.
            _global_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
            _global_shortcut.activated.connect(on_shortcut_triggered)
        else:
            _global_shortcut.setKey(QKeySequence(shortcut_str))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Right-click context menu integration (alternative to the shortcut)
# ---------------------------------------------------------------------------

def _add_lookup_action(menu: QMenu, word: str) -> None:
    word = (word or "").strip()
    if not word:
        return
    action = menu.addAction(f'Define "{word}"')
    action.triggered.connect(lambda checked=False, w=word: show_definer(w))


def on_webview_context_menu(webview, menu: QMenu) -> None:
    try:
        selected = webview.selectedText()
    except Exception:
        selected = ""
    _add_lookup_action(menu, selected)


def on_editor_context_menu(editor_webview, menu: QMenu) -> None:
    try:
        selected = editor_webview.selectedText()
    except Exception:
        selected = ""
    _add_lookup_action(menu, selected)


gui_hooks.webview_will_show_context_menu.append(on_webview_context_menu)
gui_hooks.editor_will_show_context_menu.append(on_editor_context_menu)


# ---------------------------------------------------------------------------
# Manual lookup via Tools menu (type a word instead of selecting one)
# ---------------------------------------------------------------------------

def manual_lookup() -> None:
    dictionaries = get_dictionaries()
    if not dictionaries:
        showInfo(
            "No dictionaries are configured.\n\n"
            "Go to Tools > Configure Dictionaries... to add at least one."
        )
        return

    word, ok = QInputDialog.getText(
        mw, "Define Word", "Word to look up:", QLineEdit.EchoMode.Normal, ""
    )
    if not ok or not word.strip():
        return
    show_definer(word.strip())


# ---------------------------------------------------------------------------
# In-Anki configuration dialog (no manual JSON editing required)
# ---------------------------------------------------------------------------

class ConfigDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Configure Dictionaries")
        self.resize(650, 460)

        v = QVBoxLayout(self)

        info = QLabel(
            'Add one row per dictionary. Use <b>{{str}}</b> in the URL as the '
            "placeholder for the looked-up word.<br>"
            "Example: <i>https://www.linguee.com/german-english/translation/{{str}}.html</i>"
        )
        info.setWordWrap(True)
        v.addWidget(info)

        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(["Name", "URL (use {{str}})"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        v.addWidget(self.table, 1)

        btn_row = QHBoxLayout()
        add_btn = QPushButton("Add Row")
        remove_btn = QPushButton("Remove Row")
        up_btn = QPushButton("Move Up")
        down_btn = QPushButton("Move Down")
        for b in (add_btn, remove_btn, up_btn, down_btn):
            btn_row.addWidget(b)
        v.addLayout(btn_row)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Display mode:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Popup (auto-dismiss on outside click)", "popup")
        self.mode_combo.addItem("Window (persistent, stays open)", "window")
        current_mode = get_config().get("mode", "popup")
        idx = self.mode_combo.findData(current_mode)
        self.mode_combo.setCurrentIndex(idx if idx >= 0 else 0)
        mode_row.addWidget(self.mode_combo, 1)
        v.addLayout(mode_row)

        shortcut_row = QHBoxLayout()
        shortcut_row.addWidget(QLabel("Shortcut (select a word, then press this):"))
        self.shortcut_edit = QLineEdit(get_config().get("shortcut", DEFAULT_CONFIG["shortcut"]))
        shortcut_row.addWidget(self.shortcut_edit, 1)
        v.addLayout(shortcut_row)

        io_row = QHBoxLayout()
        import_btn = QPushButton("Import Settings...")
        export_btn = QPushButton("Export Settings...")
        io_row.addWidget(import_btn)
        io_row.addWidget(export_btn)
        io_row.addStretch(1)
        v.addLayout(io_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        v.addWidget(buttons)

        add_btn.clicked.connect(lambda: self._add_row())
        remove_btn.clicked.connect(self._remove_row)
        up_btn.clicked.connect(lambda: self._move_row(-1))
        down_btn.clicked.connect(lambda: self._move_row(1))
        import_btn.clicked.connect(self._import_settings)
        export_btn.clicked.connect(self._export_settings)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)

        self._pending_popup_size = None
        self._load_data()

    def _load_data(self) -> None:
        for entry in get_dictionaries():
            self._add_row(entry.get("name", ""), entry.get("url", ""))
        if self.table.rowCount() == 0:
            self._add_row()

    def _add_row(self, name: str = "", url: str = "") -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(name))
        self.table.setItem(row, 1, QTableWidgetItem(url))

    def _remove_row(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)

    def _move_row(self, direction: int) -> None:
        row = self.table.currentRow()
        new_row = row + direction
        if row < 0 or new_row < 0 or new_row >= self.table.rowCount():
            return
        for col in range(2):
            item_a = self.table.takeItem(row, col)
            item_b = self.table.takeItem(new_row, col)
            self.table.setItem(new_row, col, item_a)
            self.table.setItem(row, col, item_b)
        self.table.setCurrentCell(new_row, 0)

    def _collect_dictionaries(self) -> list:
        dictionaries = []
        for row in range(self.table.rowCount()):
            name_item = self.table.item(row, 0)
            url_item = self.table.item(row, 1)
            name = name_item.text().strip() if name_item else ""
            url = url_item.text().strip() if url_item else ""
            if name and url:
                dictionaries.append({"name": name, "url": url})
        return dictionaries

    def _current_settings_dict(self) -> dict:
        conf = get_config()
        return {
            "dictionaries": self._collect_dictionaries(),
            "mode": self.mode_combo.currentData() or "popup",
            "shortcut": self.shortcut_edit.text().strip() or DEFAULT_CONFIG["shortcut"],
            "popup_width": conf.get("popup_width", DEFAULT_CONFIG["popup_width"]),
            "popup_height": conf.get("popup_height", DEFAULT_CONFIG["popup_height"]),
        }

    def _export_settings(self) -> None:
        settings = self._current_settings_dict()
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Definer Settings", "definer_settings.json", "JSON Files (*.json)"
        )
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(settings, f, indent=4, ensure_ascii=False)
        except Exception as e:
            showWarning(f"Could not export settings:\n{e}")
            return
        tooltip(f"Settings exported to {os.path.basename(path)}")

    def _import_settings(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Definer Settings", "", "JSON Files (*.json);;All Files (*)"
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            showWarning(f"Could not read this file:\n{e}")
            return

        dictionaries = data.get("dictionaries")
        if not isinstance(dictionaries, list):
            showWarning(
                "This doesn't look like a valid Definer settings file "
                "(missing a 'dictionaries' list)."
            )
            return

        self.table.setRowCount(0)
        for entry in dictionaries:
            if isinstance(entry, dict):
                self._add_row(str(entry.get("name", "")), str(entry.get("url", "")))
        if self.table.rowCount() == 0:
            self._add_row()

        mode = data.get("mode")
        if mode in ("popup", "window"):
            idx = self.mode_combo.findData(mode)
            if idx >= 0:
                self.mode_combo.setCurrentIndex(idx)

        shortcut = data.get("shortcut")
        if isinstance(shortcut, str) and shortcut.strip():
            self.shortcut_edit.setText(shortcut.strip())

        width = data.get("popup_width")
        height = data.get("popup_height")
        if isinstance(width, int) and isinstance(height, int):
            self._pending_popup_size = (width, height)

        tooltip("Settings imported. Click Save to apply.")

    def _save(self) -> None:
        conf = get_config()
        conf["dictionaries"] = self._collect_dictionaries()
        conf["mode"] = self.mode_combo.currentData() or "popup"
        shortcut_str = self.shortcut_edit.text().strip() or DEFAULT_CONFIG["shortcut"]
        conf["shortcut"] = shortcut_str
        if self._pending_popup_size is not None:
            conf["popup_width"], conf["popup_height"] = self._pending_popup_size
        save_config(conf)

        _install_global_shortcut()

        tooltip("Dictionaries saved.")
        self.accept()


def open_config_dialog() -> None:
    dlg = ConfigDialog(mw)
    dlg.exec()


# ---------------------------------------------------------------------------
# Menu items and startup
# ---------------------------------------------------------------------------

def setup_menu() -> None:
    lookup_action = QAction("Define Word...", mw)
    lookup_action.triggered.connect(manual_lookup)
    mw.form.menuTools.addAction(lookup_action)

    config_action = QAction("Configure Dictionaries...", mw)
    config_action.triggered.connect(open_config_dialog)
    mw.form.menuTools.addAction(config_action)


setup_menu()
_install_global_shortcut()

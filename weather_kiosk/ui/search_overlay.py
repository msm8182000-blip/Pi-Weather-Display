"""
ui/search_overlay.py — city-search overlay.

A floating panel (toggled with Ctrl+K / Ctrl+F) holding a text field and a
results list.  Typing a place name and pressing Enter queries Open-Meteo's
keyless geocoder on a background thread; picking a result calls
BoardState.set_location(), which recenters the map and refetches every feed.
"""

from __future__ import annotations

import threading

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QLineEdit, QListWidget,
                             QLabel)

from .. import config
from ..state import BoardState
from ..data import geocode


class SearchOverlay(QWidget):
    """Type a city -> geocode -> pick -> state.set_location()."""

    _results_ready = pyqtSignal(list, str, int)   # (results, error, seq)

    def __init__(self, state: BoardState, parent=None):
        super().__init__(parent)
        self._state   = state
        self._results = []
        self._seq     = 0     # bumped per query; stale async replies are dropped

        self.setObjectName("searchOverlay")
        self.setStyleSheet("""
            QWidget#searchOverlay {
                background-color: rgba(16, 22, 32, 238);
                border: 1px solid rgba(255, 255, 255, 40);
                border-radius: 14px;
            }
            QLineEdit {
                background-color: rgba(255, 255, 255, 18);
                border: 1px solid rgba(255, 255, 255, 55);
                border-radius: 9px;
                padding: 10px 12px;
                color: #e8f0f8;
                font-size: 18px;
            }
            QListWidget {
                background-color: transparent;
                border: none;
                color: #e8f0f8;
                font-size: 16px;
                outline: none;
            }
            QListWidget::item { padding: 7px 6px; border-radius: 7px; }
            QListWidget::item:selected { background-color: rgba(90, 160, 255, 110); }
            QLabel#hint { color: rgba(232, 240, 248, 150); font-size: 13px; }
        """)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 14)
        lay.setSpacing(10)

        self._input = QLineEdit()
        self._input.setPlaceholderText("Search city…   (Enter to search · Esc to close)")
        self._list  = QListWidget()
        self._hint  = QLabel("")
        self._hint.setObjectName("hint")

        lay.addWidget(self._input)
        lay.addWidget(self._list, stretch=1)
        lay.addWidget(self._hint)

        self._input.returnPressed.connect(self._do_search)
        self._list.itemActivated.connect(lambda *_: self._choose())
        self._results_ready.connect(self._on_results)

        self.hide()

    # ── Open / close ──────────────────────────────────────────────────────────

    def open(self):
        """Show centered over the parent and focus the text field."""
        self._input.clear()
        self._list.clear()
        self._results = []
        self._hint.setText("")
        self._reposition()
        self.show()
        self.raise_()
        self._input.setFocus()

    def _reposition(self):
        par = self.parentWidget()
        if par is None:
            return
        W, H = par.width(), par.height()
        w = max(360, min(520, int(W * 0.5)))
        h = max(300, min(440, int(H * 0.6)))
        self.setGeometry((W - w) // 2, max(20, int(H * 0.12)), w, h)

    # ── Search (async) ─────────────────────────────────────────────────────────

    def _do_search(self):
        q = self._input.text().strip()
        if not q:
            return
        self._seq += 1
        seq = self._seq
        self._hint.setText("Searching…")

        def work():
            try:
                res, err = geocode.search(q), ""
            except Exception as exc:
                res, err = [], str(exc)
            self._results_ready.emit(res, err, seq)

        threading.Thread(target=work, name="geocode", daemon=True).start()

    def _on_results(self, results, err, seq):
        if seq != self._seq:
            return                      # a newer query superseded this one
        self._results = results
        self._list.clear()
        if err:
            self._hint.setText(f"Search failed: {err}")
            return
        if not results:
            self._hint.setText("No matches — try a different spelling.")
            return
        for r in results:
            self._list.addItem(r["city"])
        self._list.setCurrentRow(0)
        self._hint.setText("↑ ↓ to choose · Enter to go there")
        self._list.setFocus()

    def _choose(self):
        row = self._list.currentRow()
        if 0 <= row < len(self._results):
            r = self._results[row]
            self._state.set_location(r["lat"], r["lon"], r["city"])
            print(f"[search] -> {r['city']} ({r['lat']:.3f}, {r['lon']:.3f})")
            self.hide()

    # ── Keys ────────────────────────────────────────────────────────────────────

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            event.accept()
            return
        super().keyPressEvent(event)

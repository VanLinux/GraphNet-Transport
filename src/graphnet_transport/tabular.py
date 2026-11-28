"""Editable Qt tables with a CSV representation."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QHBoxLayout, QHeaderView, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from .csv_io import csv_text, rows_from_text


class CsvTable(QWidget):
    """Editable rows with a canonical CSV representation for old project fields."""
    def __init__(self, headers, *, variable=False, on_error=None):
        super().__init__()
        self.headers = headers
        self.variable = variable
        self.on_error = on_error
        self.grid = QTableWidget()
        self.grid.setAlternatingRowColors(True)
        self.grid.setMinimumHeight(110)
        self.grid.setMaximumHeight(190)
        self.grid.setTabKeyNavigation(True)
        self.grid.horizontalHeader().setDefaultSectionSize(77)
        self.grid.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.grid)
        actions = QHBoxLayout()
        for text, handler in (("+ Fila", self.add_row), ("Quitar fila", self.remove_rows)):
            button = QPushButton(text)
            button.clicked.connect(handler)
            actions.addWidget(button)
        self.column_button = QPushButton("+ Columna")
        self.column_button.clicked.connect(lambda: self.grid.setColumnCount(min(500, self.grid.columnCount() + 1)))
        self.column_button.setVisible(variable)
        actions.addWidget(self.column_button)
        actions.addStretch()
        layout.addLayout(actions)
        paste = QShortcut(QKeySequence.StandardKey.Paste, self.grid)
        paste.setContext(Qt.ShortcutContext.WidgetShortcut)
        paste.activated.connect(self.paste)
        self.setPlainText("")

    def rows(self):
        data = []
        for row in range(self.grid.rowCount()):
            cells = [self.grid.item(row, col) for col in range(self.grid.columnCount())]
            values = [cell.text().strip() if cell is not None else "" for cell in cells]
            if any(values):
                data.append(values)
        return data

    def toPlainText(self):
        return csv_text(self.rows()).rstrip("\n")

    def setPlainText(self, text):
        self.set_rows(rows_from_text(text))

    def set_rows(self, rows):
        width = (max(map(len, rows), default=len(self.headers)) if self.variable else
                 max(len(self.headers), max(map(len, rows), default=0)))
        if len(rows) > 5000 or width > 500:
            raise ValueError("La tabla admite hasta 5000 filas y 500 columnas.")
        self.grid.clearContents()
        self.grid.setColumnCount(width)
        self.grid.setHorizontalHeaderLabels(self.headers)
        self.grid.setRowCount(max(len(rows), 1))
        for row, cells in enumerate(rows):
            for col, value in enumerate(cells):
                self.grid.setItem(row, col, QTableWidgetItem(str(value)))

    def clear(self):
        self.set_rows([])

    def add_row(self):
        row = self.grid.rowCount()
        if row < 5000:
            self.grid.insertRow(row)
            self.grid.setCurrentCell(row, 0)

    def remove_rows(self):
        for row in sorted({index.row() for index in self.grid.selectedIndexes()}, reverse=True):
            self.grid.removeRow(row)
        if not self.grid.rowCount():
            self.add_row()

    def paste(self):
        try:
            rows = rows_from_text(QApplication.clipboard().text())
            if not rows:
                return
            if self.variable:
                self.set_rows(rows)
                return
            width = self.grid.columnCount()
            if any(len(row) > width for row in rows):
                raise ValueError(f"Hay más columnas de las esperadas ({width}).")
            first = max(self.grid.currentRow(), 0) if all(len(row) < width for row in rows) else 0
            col = max(self.grid.currentColumn(), 0) if all(len(row) == 1 for row in rows) else 0
            if first + len(rows) > 5000:
                raise ValueError("La tabla admite hasta 5000 filas.")
            self.grid.setRowCount(max(self.grid.rowCount(), first + len(rows)))
            for i, row in enumerate(rows, first):
                for j, cell in enumerate(row, col):
                    self.grid.setItem(i, j, QTableWidgetItem(cell))
        except ValueError as exc:
            if self.on_error:
                self.on_error(exc)

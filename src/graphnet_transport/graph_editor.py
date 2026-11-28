"""Matrix, node and arc editing around a single authoritative graph."""
import csv
import io
from pathlib import Path

import networkx as nx
import numpy as np
from PySide6.QtCore import Signal, QTimer, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QSpinBox, QSplitter, QTabWidget, QToolButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import project
from .visuals import Plot

EDGE_FIELDS = (
    ("id", "ID"), ("from", "Origen"), ("to", "Destino"), ("name", "Nombre"), ("weight", "Peso"),
    ("model", "Función"), ("t0", "t₀ [min]"), ("slope", "Pendiente"), ("capacity", "Capacidad [veh/h]"),
    ("alpha", "α"), ("beta", "β"), ("expression", "Función en x"), ("money", "Costo monetario"),
    ("toll", "Peaje"), ("length_m", "Long. [m]"), ("speed_kmh", "Vel. libre [km/h]"),
    ("lanes", "Carriles"), ("priority", "Prioridad"), ("mode", "Modo"), ("transfer", "Transbordo"),
)
NODE_FIELDS = (("id", "ID"), ("name", "Nombre"), ("x_m", "x [m]"), ("y_m", "y [m]"), ("junction", "Tipo SUMO"))


def number(value):
    return float(value.replace(",", "."))


def matrix_text(text, delimiter=None):
    if not text.strip():
        raise ValueError("Pegue o importe una matriz con datos.")
    if delimiter is None:
        delimiter = "\t" if "\t" in text else ";" if ";" in text else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    rows = [r for r in rows if r]
    if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
        raise ValueError("Todas las filas deben tener el mismo número de columnas.")
    return [[number(v.strip()) if v.strip() else np.nan for v in row] for row in rows]


def fill(table, rows, headers=(), row_labels=()):
    table.blockSignals(True)
    try:
        table.clear()
        table.setRowCount(len(rows))
        table.setColumnCount(len(headers) if headers else len(rows[0]) if len(rows) else 0)
        if headers:
            table.setHorizontalHeaderLabels(list(headers))
        if row_labels:
            table.setVerticalHeaderLabels(list(row_labels))
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                value = "" if value is None or (isinstance(value, float) and np.isnan(value)) else str(value)
                table.setItem(i, j, QTableWidgetItem(value))
    finally:
        table.blockSignals(False)


class GraphEditor(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.graph = nx.MultiDiGraph(name="Grafo")
        self.graph.add_nodes_from(("1", "2", "3", "4"))
        self.pending = None
        self.matrix_ids = []
        self.timer = QTimer(self, interval=380, singleShot=True)
        self.timer.timeout.connect(self.apply_pending)
        self.name = QLineEdit()
        self.name.editingFinished.connect(self.rename_graph)
        self.directed = QCheckBox("Dirigido", checked=True)
        self.directed.toggled.connect(self.change_direction)
        self.kind = QComboBox()
        self.kind.addItems(["Adyacencia", "Incidencia", "Pesos"])
        self.kind.currentIndexChanged.connect(self.change_kind)
        self.previous_kind = self.kind.currentText()
        self.size = QSpinBox(minimum=1, maximum=500, value=4)
        resize = QPushButton("Aplicar tamaño")
        resize.clicked.connect(self.resize_nodes)
        self.layout = QComboBox()
        self.layout.addItems(["Circular", "Fuerzas"])
        self.layout.currentIndexChanged.connect(self.draw)
        self.show_labels = QCheckBox("Nombres", checked=True)
        self.show_weights = QCheckBox("Pesos", checked=True)
        self.show_arrows = QCheckBox("Sentidos", checked=True)
        for checkbox in (self.show_labels, self.show_weights, self.show_arrows):
            checkbox.toggled.connect(self.draw)
        self.tables = QTabWidget()
        self.matrix = QTableWidget()
        self.nodes = QTableWidget()
        self.edges = QTableWidget()
        self.tables.addTab(self.matrix, "Matriz")
        self.tables.addTab(self.nodes, "Nodos")
        self.tables.addTab(self.edges, "Arcos")
        for table in (self.matrix, self.nodes, self.edges):
            table.setAlternatingRowColors(True)
            table.itemChanged.connect(lambda _, field=table: self.request_update(field))
        paste = QShortcut(QKeySequence.Paste, self.matrix)
        paste.activated.connect(lambda: self.import_matrix(QApplication.clipboard().text()))
        paste.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.plot = Plot()
        root = QVBoxLayout(self)
        bar = QHBoxLayout()
        for widget in (QLabel("Nombre del grafo"), self.name, self.directed, QLabel("Nodos"), self.size, resize):
            bar.addWidget(widget)
        root.addLayout(bar)
        opts = QHBoxLayout()
        actions = QToolButton(text="Editar red", popupMode=QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(actions)
        for label, click in (("Importar CSV", self.open_csv), ("Columna de incidencia", self.add_column),
                             ("Agregar arco", self.add_edge), ("Eliminar selección", self.delete_selected)):
            menu.addAction(label, click)
        actions.setMenu(menu)
        opts.addWidget(self.kind)
        opts.addWidget(actions)
        opts.addStretch()
        root.addLayout(opts)
        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        split.addWidget(self.tables)
        split.addWidget(self.plot)
        split.setSizes([250, 350])
        root.addWidget(split, 1)
        caption = QHBoxLayout()
        for widget in (self.layout, self.show_labels, self.show_weights, self.show_arrows):
            caption.addWidget(widget)
        caption.addStretch()
        root.addLayout(caption)
        self.status = QLabel()
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        self.render()

    def set_graph(self, graph):
        self.graph = project.normalize(graph)
        self.pending = None
        self.timer.stop()
        self.render()
        self.changed.emit()

    def render(self, skip=None):
        graph = self.graph
        self.name.setText(graph.graph.get("name", "Grafo"))
        self.directed.blockSignals(True)
        self.directed.setChecked(graph.is_directed())
        self.directed.blockSignals(False)
        self.size.setValue(len(graph))
        if skip is not self.matrix:
            matrix, labels, columns = project.matrix_from_graph(graph, self.kind.currentText())
            self.matrix_ids = columns
            fill(self.matrix, matrix, columns, labels)
        if skip is not self.nodes:
            fill(self.nodes, [[key, *(attr.get(k) for k, _ in NODE_FIELDS[1:])] for key, attr in graph.nodes(data=True)],
                 [label for _, label in NODE_FIELDS])
            for i in range(self.nodes.rowCount()):
                item = self.nodes.item(i, 0)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        if skip is not self.edges:
            fill(self.edges, [[data["id"], u, v, *(data.get(k) for k, _ in EDGE_FIELDS[3:])]
                              for u, v, _, data in project.graph_edges(graph)], [label for _, label in EDGE_FIELDS])
        examples = {"Adyacencia": "0 = sin arco. Valores enteros para arcos paralelos y lazos.",
                    "Incidencia": "−1 origen, +1 destino. Use 1/1 en aristas no dirigidas y 2 en lazos.",
                    "Pesos": "Vacío = sin arco. 0 = peso cero. Para arcos paralelos se muestra el peso mínimo."}
        self.status.setText(examples[self.kind.currentText()] + " Arrastre nodos para ajustar su posición.")
        self.draw()

    def draw(self):
        self.plot.network([self.graph], layout=self.layout.currentText(), labels=self.show_labels.isChecked(),
                          weights=self.show_weights.isChecked(), arrows=self.show_arrows.isChecked(), move=self.move_node)

    def move_node(self, key, x, y):
        self.graph.nodes[key].update(x=x, y=y)
        self.draw()
        self.changed.emit()

    def rename_graph(self):
        self.graph.graph["name"] = self.name.text().strip() or "Grafo"
        self.draw()
        self.changed.emit()

    def request_update(self, table):
        self.pending = table
        self.timer.start()

    def text(self, table, row, col):
        item = table.item(row, col)
        return item.text().strip() if item else ""

    def apply_pending(self):
        if self.pending is None:
            return True
        table = self.pending
        self.timer.stop()
        try:
            if table is self.matrix:
                rows = [[number(value) if value else np.nan for value in (self.text(table, i, j)
                         for j in range(table.columnCount()))] for i in range(table.rowCount())]
                graph = project.apply_matrix(rows, list(self.graph), self.graph.is_directed(),
                                             self.previous_kind, self.graph, self.matrix_ids)
            elif table is self.nodes:
                graph = self.graph.copy()
                for i, key in enumerate(graph):
                    for j, (field, _) in enumerate(NODE_FIELDS[1:], 1):
                        value = self.text(table, i, j)
                        if value:
                            graph.nodes[key][field] = number(value) if field in ("x_m", "y_m") else value
                        else:
                            graph.nodes[key].pop(field, None)
            else:
                graph = self.graph.copy()
                graph.remove_edges_from(list(graph.edges(keys=True)))
                old = {data["id"]: data for _, _, _, data in project.graph_edges(self.graph)}
                identifiers = set()
                for i in range(table.rowCount()):
                    key, u, v = (self.text(table, i, j) for j in range(3))
                    if not key or key in identifiers or u not in graph or v not in graph:
                        raise ValueError(f"Revise identificador y extremos del arco de la fila {i + 1}.")
                    data = old.get(key, {}).copy()
                    data["id"] = key
                    for j, (field, _) in enumerate(EDGE_FIELDS[3:], 3):
                        value = self.text(table, i, j)
                        if value:
                            data[field] = value if field in ("name", "model", "expression", "mode", "transfer") else number(value)
                            if isinstance(data[field], float) and not np.isfinite(data[field]):
                                raise ValueError(f"Valor no finito para {field} en {key}.")
                        else:
                            data.pop(field, None)
                    graph.add_edge(u, v, key=key, **data)
                    identifiers.add(key)
            self.graph = graph
        except (ValueError, TypeError) as exc:
            self.status.setText(str(exc))
            return False
        self.pending = None
        self.render(skip=table)
        self.changed.emit()
        return True

    def change_kind(self):
        if not self.apply_pending():
            self.kind.blockSignals(True)
            self.kind.setCurrentText(self.previous_kind)
            self.kind.blockSignals(False)
            return
        self.previous_kind = self.kind.currentText()
        self.render()

    def change_direction(self, directed):
        if not self.apply_pending():
            self.directed.blockSignals(True)
            self.directed.setChecked(self.graph.is_directed())
            self.directed.blockSignals(False)
            return
        target = self.graph.to_directed() if directed else self.graph.to_undirected()
        self.set_graph(target)

    def resize_nodes(self):
        if not self.apply_pending():
            return
        graph = self.graph.copy()
        nodes = list(graph)
        size = self.size.value()
        graph.remove_nodes_from(nodes[size:])
        number = 1
        while len(graph) < size:
            if str(number) not in graph:
                graph.add_node(str(number))
            number += 1
        self.set_graph(graph)

    def import_matrix(self, text):
        try:
            rows = matrix_text(text)
            if max(len(rows), len(rows[0])) > 500:
                raise ValueError("La interfaz admite hasta 500 filas y columnas.")
            current = list(self.graph)[:len(rows)]
            index = 1
            while len(current) < len(rows):
                if str(index) not in current:
                    current.append(str(index))
                index += 1
            self.set_graph(project.apply_matrix(rows, current, self.graph.is_directed(),
                                               self.kind.currentText(), self.graph))
        except ValueError as exc:
            self.status.setText(str(exc))

    def open_csv(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Importar matriz", "", "CSV (*.csv)")
        if filename:
            try:
                self.import_matrix(Path(filename).read_text(encoding="utf-8-sig"))
            except (OSError, UnicodeError) as exc:
                self.status.setText(str(exc))

    def add_column(self):
        if self.pending is not self.matrix and not self.apply_pending():
            return
        self.kind.setCurrentText("Incidencia")
        if self.kind.currentText() != "Incidencia":
            return
        self.tables.setCurrentWidget(self.matrix)
        self.matrix.setColumnCount(self.matrix.columnCount() + 1)
        identifier = project.next_arc_id(set(self.matrix_ids))
        self.matrix_ids.append(identifier)
        self.matrix.setHorizontalHeaderLabels(self.matrix_ids)

    def add_edge(self):
        if not self.apply_pending() or not self.graph:
            return
        name, accepted = QInputDialog.getItem(self, "Agregar arco", "Origen", list(self.graph), 0, False)
        if not accepted:
            return
        end, accepted = QInputDialog.getItem(self, "Agregar arco", "Destino", list(self.graph), len(self.graph) - 1, False)
        if accepted:
            graph = self.graph.copy()
            key = project.next_arc_id({d["id"] for _, _, _, d in project.graph_edges(graph)})
            graph.add_edge(name, end, key=key, id=key, weight=1.0)
            self.set_graph(graph)
            self.tables.setCurrentWidget(self.edges)

    def delete_selected(self):
        if not self.apply_pending():
            return
        current = self.tables.currentWidget()
        if current not in (self.nodes, self.edges):
            self.status.setText("Seleccione un nodo o arco en su tabla.")
            return
        rows = {item.row() for item in current.selectedIndexes()}
        if not rows:
            return
        graph = self.graph.copy()
        if current is self.nodes:
            nodes = list(graph)
            if len(rows) >= len(nodes):
                self.status.setText("Conserve al menos un nodo para editar la red.")
                return
            graph.remove_nodes_from(nodes[row] for row in rows)
        else:
            keys = {self.text(self.edges, row, 0) for row in rows}
            graph.remove_edges_from([(u, v, key) for u, v, key in graph.edges(keys=True) if key in keys])
        self.set_graph(graph)

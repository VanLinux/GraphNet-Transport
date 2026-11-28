"""Preparation dialog for the data shared by a GraphNet project."""
from pathlib import Path
from xml.etree.ElementTree import ParseError

import networkx as nx
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QTabWidget, QVBoxLayout, QWidget,
)

from . import core, project
from .graph_editor import graph_from_matrix
from .transport_ui import parse_demand


class ProjectSetupDialog(QDialog):
    def __init__(self, workspace):
        super().__init__(workspace)
        self.setWindowTitle("Preparar proyecto")
        self.resize(670, 460)
        self.graph = workspace.graph_editor.graph
        self.graph_changed = False
        self.graphs = workspace._graphs.copy()
        self.scenarios = workspace.transport.scenarios
        metadata = workspace.project_metadata()

        layout = QVBoxLayout(self)
        identity = QFormLayout()
        self.name = QLineEdit(metadata["Proyecto"])
        self.analyst = QLineEdit(metadata["Analista"])
        identity.addRow("Nombre del proyecto", self.name)
        identity.addRow("Analista", self.analyst)
        layout.addLayout(identity)

        tabs = QTabWidget()
        layout.addWidget(tabs, 1)
        network = QWidget()
        network_layout = QVBoxLayout(network)
        self.graph_info = QLabel()
        self.graph_info.setWordWrap(True)
        network_layout.addWidget(self.graph_info)
        options = QFormLayout()
        self.matrix_kind = QComboBox()
        self.matrix_kind.addItems(("Adyacencia", "Incidencia", "Pesos"))
        self.matrix_kind.setCurrentText(workspace.graph_editor.kind.currentText())
        self.directed = QCheckBox("Red dirigida", checked=self.graph.is_directed())
        options.addRow("Formato de la matriz CSV", self.matrix_kind)
        options.addRow(self.directed)
        network_layout.addLayout(options)
        imports = QHBoxLayout()
        for label, callback in (("Importar matriz CSV…", self.import_matrix), ("Importar GraphML…", self.import_graphml)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            imports.addWidget(button)
        network_layout.addLayout(imports)

        self.sources = QComboBox()
        network_layout.addWidget(self.sources)
        saved_actions = QHBoxLayout()
        self.use_saved = QPushButton("Usar red")
        self.use_saved.clicked.connect(self.load_saved)
        save = QPushButton("Guardar con nombre…")
        save.clicked.connect(self.save_graph)
        self.remove_saved = QPushButton("Quitar grafo")
        self.remove_saved.clicked.connect(self.remove_graph)
        for widget in (self.use_saved, save, self.remove_saved):
            saved_actions.addWidget(widget)
        network_layout.addLayout(saved_actions)
        network_layout.addStretch()
        self.sources.currentIndexChanged.connect(self.update_source_actions)
        self.refresh_sources()
        self.update_graph_info()
        tabs.addTab(network, "Red")

        self.demand_fields = {}
        for key, label, page in (("transport", "Demanda estática", workspace.transport),
                                 ("microsimulation", "Demanda para SUMO", workspace.microsimulation)):
            tab = QWidget()
            form = QFormLayout(tab)
            mode, units = QComboBox(), QComboBox()
            for field, original in ((mode, page.demand_mode), (units, page.demand_units)):
                field.addItems([original.itemText(i) for i in range(original.count())])
                field.setCurrentText(original.currentText())
            editor = QPlainTextEdit(page.demand.toPlainText())
            editor.setPlaceholderText(page.demand.placeholderText())
            form.addRow("Formato", mode)
            form.addRow("Unidad", units)
            form.addRow("Datos OD", editor)
            load = QPushButton("Importar demanda CSV…")
            load.clicked.connect(lambda checked=False, field=editor: self.import_demand(field))
            form.addRow(load)
            tabs.addTab(tab, label)
            self.demand_fields[key] = (mode, units, editor)

        self.original_demand = {key: self.demand_inputs(key) for key in self.demand_fields}
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Aceptar")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def metadata(self):
        return {"Proyecto": self.name.text().strip() or "Proyecto sin título", "Analista": self.analyst.text().strip()}

    def demand_inputs(self, key):
        mode, units, editor = self.demand_fields[key]
        return {"demand_mode": mode.currentText(), "demand_units": units.currentText(), "demand": editor.toPlainText()}

    def accept(self):
        for key, label in (("transport", "Demanda estática"), ("microsimulation", "Demanda para SUMO")):
            inputs = self.demand_inputs(key)
            if inputs != self.original_demand[key] and inputs["demand"].strip():
                try:
                    parse_demand(inputs["demand"], inputs["demand_mode"], inputs["demand_units"])
                except (ValueError, OverflowError) as exc:
                    self.status.setText(f"{label} · {exc}")
                    return
        super().accept()

    def update_graph_info(self):
        self.graph_info.setText(
            f"{self.graph.graph.get('name', 'Red activa')} · {len(self.graph)} nodos · {self.graph.number_of_edges()} arcos"
        )

    def set_graph(self, graph):
        self.graph = graph
        self.graph_changed = True
        self.directed.setChecked(graph.is_directed())
        self.update_graph_info()
        self.status.clear()

    def import_matrix(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Importar matriz", "", "CSV (*.csv)")
        if filename:
            path = Path(filename)
            base = nx.MultiDiGraph(name=path.stem) if self.directed.isChecked() else nx.MultiGraph(name=path.stem)
            try:
                self.set_graph(graph_from_matrix(path.read_text(encoding="utf-8-sig"), self.matrix_kind.currentText(), base))
            except (OSError, ValueError) as exc:
                self.status.setText(str(exc))

    def import_graphml(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Importar GraphML", "", "GraphML (*.graphml)")
        if filename:
            try:
                graph = core.load_graphml(filename)
                graph.graph.setdefault("name", Path(filename).stem)
                self.set_graph(project.normalize(graph))
            except (OSError, ValueError, ParseError, nx.NetworkXException) as exc:
                self.status.setText(str(exc))

    def import_demand(self, editor):
        filename, _ = QFileDialog.getOpenFileName(self, "Importar demanda", "", "CSV (*.csv)")
        if filename:
            try:
                editor.setPlainText(Path(filename).read_text(encoding="utf-8-sig"))
                self.status.clear()
            except (OSError, UnicodeError) as exc:
                self.status.setText(str(exc))

    def refresh_sources(self):
        self.sources.clear()
        self.sources.addItem("Selecciona un grafo o escenario")
        for name in self.graphs:
            self.sources.addItem(f"Grafo · {name}", ("graph", name))
        for name in self.scenarios:
            self.sources.addItem(f"Escenario · {name}", ("scenario", name))

    def update_source_actions(self):
        source = self.sources.currentData()
        self.use_saved.setEnabled(source is not None)
        self.remove_saved.setEnabled(source is not None and source[0] == "graph")

    def load_saved(self):
        kind, name = self.sources.currentData()
        payload = self.graphs[name] if kind == "graph" else self.scenarios[name]["graph"]
        self.set_graph(project.decode_graph(payload))

    def save_graph(self):
        default = self.graph.graph.get("name", "")
        name, accepted = QInputDialog.getText(self, "Guardar grafo", "Nombre", text=default)
        name = name.strip()
        if not accepted or not name:
            return
        if name in self.graphs:
            self.status.setText("Elige un nombre de grafo que aún no exista.")
            return
        payload = project.encode_graph(self.graph)
        payload["attributes"]["name"] = name
        self.graphs[name] = payload
        self.refresh_sources()
        self.sources.setCurrentText(f"Grafo · {name}")
        self.status.clear()

    def remove_graph(self):
        _, name = self.sources.currentData()
        del self.graphs[name]
        self.refresh_sources()

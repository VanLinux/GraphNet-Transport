"""Desktop workflows for static exercises, scenarios and SUMO."""
from __future__ import annotations

import csv
from dataclasses import asdict, replace
import io
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import mkdtemp
from threading import Event

import networkx as nx
import numpy as np
from PySide6.QtCore import QEvent, QSettings, QSignalBlocker, QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QMenu,
                               QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSplitter,
                               QTabWidget, QTextBrowser, QToolButton, QVBoxLayout, QWidget)

from . import core, experiments, presentation, project, reports, sumo_adapter, transport
from .csv_io import number
from .graph_editor import edit_graph
from .simulation_ui import SimulationForm
from .tabular import CsvTable
from .traffic_input import (OD_HEADERS, PARALLEL_HEADERS, demand_records as parse_demand, fixed_rows,
                            parallel_csv, parallel_graph, parallel_rows)
from .visuals import Plot

MODES = ("Primer principio de Wardrop (UE)", "Segundo principio de Wardrop (SO)", "Precio de la anarquía",
         "Paradoja de Braess", "Detección de arcos candidatos", "Asignación Todo o Nada", "Asignación incremental",
         "Sensibilidad", "Vulnerabilidad y cierre de arcos", "Flujo máximo y cuellos de botella",
         "Funciones de costo")
SCENARIOS = {"Paradoja de Braess", "Detección de arcos candidatos", "Sensibilidad"}
SETTINGS = "Microsimulación SUMO"
SIMULATION_METHODS = ("Simulación directa", "Asignación dinámica (duaIterate.py)",
                      "Asignación dinámica con costo marginal")


class Worker(QThread):
    done = Signal(object)
    failed = Signal(str)
    message = Signal(str)

    def __init__(self, operation, parent):
        super().__init__(parent)
        self.operation = operation
        self.cancelled = Event()

    def run(self):
        try:
            self.done.emit(self.operation(self.message.emit, self.cancelled))
        except Exception as exc:
            self.failed.emit(str(exc))


def _button(label, handler):
    button = QPushButton(label)
    button.clicked.connect(handler)
    return button


class TransportPage(QWidget):
    scenarios_changed = Signal()

    def __init__(self, editor, status, metadata, *, configure_sumo=None, show_template=None, prepare_dialog=None, ask_report=None):
        super().__init__()
        self.editor, self.status, self.metadata = editor, status, metadata
        self.show_template = show_template
        self.prepare_dialog = prepare_dialog
        self.ask_report = ask_report
        self.local_graph = None
        self.local_original = None
        self.od_drafts = {}
        self.scenarios = {}
        self.saved = {}
        self.result = None
        self.context = None
        self.worker = None
        self.simulation = configure_sumo is not None
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.mode = QComboBox()
        self.mode.addItems((SETTINGS,) if self.simulation else MODES)
        form.addRow("Análisis", self.mode)
        self.simulation_method = QComboBox()
        self.simulation_method.addItems(SIMULATION_METHODS)
        form.addRow("Tipo de microsimulación", self.simulation_method)
        self.network_source = QComboBox()
        self.network_source.addItem("Red activa del constructor")
        self.network_source.addItem("Red del ejercicio", "local")
        form.addRow("Red del ejercicio", self.network_source)
        self.edit_network_button = _button("Editar red del ejercicio…", self.edit_network)
        form.addRow(self.edit_network_button)
        self.guide = QLabel()
        self.guide.setWordWrap(True)
        form.addRow(self.guide)
        self.input = QComboBox()
        self.input.addItems(["Red del constructor", "Rutas paralelas"])
        form.addRow("Datos del ejercicio", self.input)
        self.reference = QComboBox()
        form.addRow("Escenario original", self.reference)
        self.original_button = _button("Editar red original…", lambda: self.edit_network(original=True))
        self.copy_original_button = _button("Copiar original a modificada", self.copy_original)
        form.addRow(self.original_button)
        form.addRow(self.copy_original_button)
        self.methods = QComboBox()
        self.methods.addItems(["Frank-Wolfe", "MSA"])
        self.tolerance = QLineEdit("1e-8")
        self.criterion = QComboBox()
        self.criterion.addItem("Brecha relativa", "relative")
        self.criterion.addItem("Brecha absoluta", "absolute")
        self.iterations = QLineEdit("800")
        self.vot = QLineEdit("0")
        self.limit = QLineEdit("20")
        self.combinations = QLineEdit("1")
        self.dimension = QComboBox()
        self.dimension.addItems(["Factor de demanda", *experiments.DIMENSIONS])
        self.arc = QLineEdit()
        self.values = QLineEdit("0.5; 0.75; 1; 1.25; 1.5")
        self.demand_mode = QComboBox()
        self.demand_mode.addItems(["Lista OD", "Matriz OD con encabezados"])
        if self.simulation:
            self.demand_mode.addItem("Intervalos SUMO")
        form.addRow("Formato de demanda", self.demand_mode)
        self.demand_units = QComboBox()
        self.demand_units.addItems(["veh/h", "veh/min"])
        form.addRow("Unidad de entrada OD", self.demand_units)
        self._demand_format = self.demand_mode.currentText()
        self.demand = CsvTable(OD_HEADERS[self._demand_format], variable=True, on_error=self.error)
        form.addRow("Pares OD", self.demand)
        self.od_help = QLabel(wordWrap=True)
        form.addRow(self.od_help)
        self.demand_mode.currentTextChanged.connect(self.change_demand_format)
        self.change_demand_format(self._demand_format)
        od_files = QToolButton(text="Archivos OD", popupMode=QToolButton.ToolButtonPopupMode.InstantPopup)
        od_menu = QMenu(od_files)
        od_menu.addAction("Importar OD", self.import_demand)
        od_menu.addAction("Exportar OD", self.export_demand)
        if self.show_template:
            od_menu.addAction("Ver plantilla", lambda: self.show_template(self.demand_template()))
        od_files.setMenu(od_menu)
        form.addRow(od_files)
        self.routes = CsvTable(("Origen", "Destino", "IDs de arcos en orden"), on_error=self.error)
        self.routes.setToolTip("Introduce los IDs de los arcos de la ruta separados por espacios.")
        form.addRow("Rutas permitidas (opcional)", self.routes)
        self.parallel = CsvTable(PARALLEL_HEADERS, on_error=self.error)
        self.parallel.setToolTip("Modelos: constante, afín, potencial, BPR o personalizada. t₀ se expresa en minutos.")
        form.addRow("Funciones por ruta", self.parallel)
        self.parallel_demand = QLineEdit()
        form.addRow("Demanda total", self.parallel_demand)
        self.parallel_units = QComboBox()
        self.parallel_units.addItems(["veh/h", "veh/min"])
        form.addRow("Unidad de demanda", self.parallel_units)
        parallel_files = QToolButton(text="Archivos de rutas", popupMode=QToolButton.ToolButtonPopupMode.InstantPopup)
        parallel_menu = QMenu(parallel_files)
        parallel_menu.addAction("Importar rutas CSV…", self.import_parallel)
        parallel_menu.addAction("Exportar rutas CSV…", self.export_parallel)
        if self.show_template:
            parallel_menu.addAction("Ver plantilla", lambda: self.show_template("wardrop-so" if self.mode.currentText() == MODES[1] else "wardrop-ue"))
        parallel_files.setMenu(parallel_menu)
        form.addRow(parallel_files)
        self.parallel_files = parallel_files
        form.addRow("Método", self.methods)
        form.addRow("Tolerancia", self.tolerance)
        form.addRow("Convergencia", self.criterion)
        form.addRow("Máx. iteraciones", self.iterations)
        form.addRow("Valor del tiempo [mon./h]", self.vot)
        form.addRow("Límite / incrementos", self.limit)
        form.addRow("Arcos por combinación", self.combinations)
        form.addRow("Variable de sensibilidad", self.dimension)
        form.addRow("Arco (ID)", self.arc)
        form.addRow("Valores separados por ;", self.values)
        self.sumo_parameters = SimulationForm() if self.simulation else None
        if self.simulation:
            self.sumo_parameters.set_dynamic(False)
            self.simulation_method.currentIndexChanged.connect(lambda index: self.sumo_parameters.set_dynamic(index != 0))
            form.addRow("Parámetros SUMO", self.sumo_parameters)
        sumo_tools = QToolButton(text="Herramientas SUMO", popupMode=QToolButton.ToolButtonPopupMode.InstantPopup)
        sumo_menu = QMenu(sumo_tools)
        if self.simulation:
            sumo_menu.addAction("Configurar SUMO…", configure_sumo)
        if self.simulation and self.show_template:
            sumo_menu.addAction("Ver plantilla de red SUMO", lambda: self.show_template("red-sumo"))
        sumo_menu.addAction("Comprobar SUMO", self.check_sumo)
        sumo_menu.addAction("Abrir SUMO-GUI", self.sumo_gui)
        sumo_tools.setMenu(sumo_menu)
        form.addRow(sumo_tools)
        actions = QHBoxLayout()
        self.run_button = _button("Ejecutar", self.run_analysis)
        self.cancel_button = _button("Cancelar", self.cancel)
        self.cancel_button.setEnabled(False)
        actions.addWidget(self.run_button)
        actions.addWidget(self.cancel_button)
        controls = QWidget()
        controls.setLayout(form)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setWidget(controls)
        panel = QWidget()
        panel.setObjectName("transport_controls")
        panel.setMinimumWidth(205)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.addWidget(scroll, 1)
        panel_layout.addLayout(actions)
        self.output = QTextBrowser()
        self.output.setPlaceholderText("Los resultados del análisis aparecerán aquí.")
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMaximumBlockCount(400)
        self.network = Plot()
        self.series = Plot()
        self.tabs = QTabWidget()
        self.tabs.addTab(self.network, "Red")
        self.tabs.addTab(self.series, "Gráfica")
        self.tabs.addTab(self.output, "Resultados")
        self.tabs.addTab(self.log, "Registro")
        area = QWidget()
        right = QVBoxLayout(area)
        right.addWidget(self.tabs)
        tools = QHBoxLayout()
        self.indicator = QComboBox()
        indicators = ["flujo [veh/h]", "capacidad [veh/h]", "v/c"]
        indicators += (["velocidad [km/h]", "densidad [veh/km]", "ocupación [%]", "cola [m]", "tiempo [s]"]
                       if self.simulation else ["tiempo [min]"])
        self.indicator.addItems(indicators)
        self.indicator.currentIndexChanged.connect(self.refresh_network)
        self.frame = QComboBox()
        self.frame.currentIndexChanged.connect(self.refresh_network)
        self.frame.hide()
        self.playback = QTimer(self, interval=850)
        self.playback.timeout.connect(self.next_interval)
        self.play_button = _button("Reproducir", self.toggle_playback)
        self.play_button.hide()
        self.plot_kind = QComboBox()
        self.plot_kind.addItems(["Convergencia / indicador", "Flujo por ruta", "Tiempo por ruta",
                                 "Tiempo / costo del escenario", "Objetivo por iteración"])
        self.plot_kind.currentIndexChanged.connect(self.refresh_series)
        tools.addWidget(self.indicator, 1)
        if self.simulation:
            tools.addWidget(self.frame)
            tools.addWidget(self.play_button)
            self.plot_kind.hide()
        else:
            tools.addWidget(self.plot_kind, 1)
        right.addLayout(tools)
        exports = QHBoxLayout()
        exports.addStretch()
        export = QToolButton(text="Exportar", popupMode=QToolButton.ToolButtonPopupMode.InstantPopup)
        export_menu = QMenu(export)
        items = [("CSV", self.export_csv), ("Informe .tex", self.export_latex), ("PNG / SVG", self.export_plot)]
        if self.simulation:
            items.append(("Archivos SUMO", self.export_sumo))
        for label, handler in items:
            export_menu.addAction(label, handler)
        export.setMenu(export_menu)
        exports.addWidget(export)
        right.addLayout(exports)

        root = QVBoxLayout(self)
        if not self.simulation:
            top = QHBoxLayout()
            scenarios = QToolButton(text="Escenarios", popupMode=QToolButton.ToolButtonPopupMode.InstantPopup)
            menu = QMenu(scenarios)
            for label, handler in (("Guardar escenario", self.add_scenario), ("Recuperar escenario", self.restore_scenario),
                                   ("Quitar escenario", self.remove_scenario)):
                menu.addAction(label, handler)
            scenarios.setMenu(menu)
            top.addWidget(scenarios)
            top.addStretch()
            root.addLayout(top)
        self.splitter = QSplitter()
        self.splitter.addWidget(panel)
        self.splitter.addWidget(area)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setSizes([360, 640])
        root.addWidget(self.splitter)
        self.form = form
        self.controls_viewport = scroll.viewport()
        self.controls_viewport.installEventFilter(self)
        self.od_actions = od_files
        self.sumo_actions = sumo_tools
        self.mode.currentIndexChanged.connect(self.update_form)
        self.input.currentIndexChanged.connect(self.update_form)
        self.editor.changed.connect(self.update_network)
        self.network_source.currentIndexChanged.connect(self.update_network)
        self.refresh_scenarios()
        self.update_form()
        self.update_network()
        self.initial_inputs = self.state()

    def eventFilter(self, watched, event):
        if watched is self.controls_viewport and event.type() == QEvent.Type.Resize:
            policy = (QFormLayout.RowWrapPolicy.WrapAllRows if event.size().width() < 320
                      else QFormLayout.RowWrapPolicy.WrapLongRows)
            if self.form.rowWrapPolicy() != policy:
                self.form.setRowWrapPolicy(policy)
        return super().eventFilter(watched, event)

    def error(self, exc):
        self.log.appendPlainText(str(exc))
        self.status(str(exc), 10000)
        self.tabs.setCurrentWidget(self.log)

    def update_form(self):
        mode = self.mode.currentText()
        simulation = self.simulation
        parallel = self.input.currentIndex() == 1 and not simulation and mode not in SCENARIOS
        info = {
            "Primer principio de Wardrop (UE)": "Distribuye la demanda para que las rutas usadas de cada par OD tengan costo mínimo.",
            "Segundo principio de Wardrop (SO)": "Minimiza la suma de flujo por costo con los costos marginales de cada arco.",
            "Precio de la anarquía": "Compara UE y SO con la misma red y demanda. La cota 4/3 corresponde a latencias afines no decrecientes con flujo no atómico.",
            "Paradoja de Braess": "Compara el escenario original con la red activa. Use el ejemplo para reproducir el caso clásico.",
            "Detección de arcos candidatos": "Usa los arcos nuevos de la red activa como candidatos y conserva la red del escenario original.",
            "Sensibilidad": "Evalúa cada valor. Para Braess seleccione un escenario original y varíe el factor de demanda.",
            "Vulnerabilidad y cierre de arcos": "Retira un arco por escenario y mide demanda sin acceso y variación de costos.",
            "Flujo máximo y cuellos de botella": "Usa el primer par OD como fuente y sumidero y muestra el corte mínimo.",
            "Funciones de costo": "Grafica el costo de los arcos de la red activa entre cero y la demanda total.",
            SETTINGS: "Elija una red y el tipo de microsimulación. Use los valores predeterminados para estimar la geometría que falte.",
        }
        if mode == MODES[3]:
            info[mode] = "Edita la original, copia esa red como modificada y cambia sus arcos. También puedes elegir un escenario guardado."
        self.guide.setText(info.get(mode, "Asigna la demanda a partir de caminos de menor costo."))
        self.edit_network_button.setText("Editar red modificada…" if mode == MODES[3] else "Editar red del ejercicio…")
        self.run_button.setProperty("advanced", simulation)
        self.run_button.style().unpolish(self.run_button)
        self.run_button.style().polish(self.run_button)
        self.run_button.setText("Ejecutar SUMO" if simulation else "Ejecutar análisis")
        for widget, visible in ((self.mode, not simulation), (self.simulation_method, simulation),
                                (self.network_source, not parallel), (self.edit_network_button, not parallel),
                                (self.input, mode in MODES[:3]), (self.reference, mode in SCENARIOS),
                                (self.original_button, mode == MODES[3]), (self.copy_original_button, mode == MODES[3]),
                                (self.methods, mode not in {SETTINGS, *MODES[5:7], *MODES[9:11]}),
                                (self.tolerance, not simulation and mode not in MODES[5:7] and mode not in MODES[9:11]),
                                (self.criterion, not simulation and mode not in MODES[5:7] and mode not in MODES[9:11]),
                                (self.iterations, not simulation and mode not in MODES[5:7] and mode not in MODES[9:11]),
                                (self.vot, not simulation and mode != MODES[9]), (self.limit, mode in {MODES[4], MODES[6], MODES[8]}),
                                (self.combinations, mode == MODES[4]), (self.dimension, mode == MODES[7]),
                                (self.arc, mode == MODES[7]), (self.values, mode == MODES[7]), (self.demand, not parallel),
                                (self.demand_mode, not parallel), (self.demand_units, not parallel),
                                (self.od_actions, not parallel), (self.od_help, not parallel),
                                (self.routes, mode in MODES[:3] and not parallel), (self.parallel, parallel),
                                (self.parallel_demand, parallel), (self.parallel_units, parallel),
                                (self.parallel_files, parallel), (self.sumo_actions, simulation)):
            self.form.setRowVisible(widget, visible)

    def selected_network(self):
        source = self.network_source.currentData()
        if source == "local":
            return project.decode_graph(self.local_graph) if self.local_graph is not None else nx.MultiDiGraph()
        return self.editor.graph if source is None else project.decode_graph(source)

    def original_network(self):
        scenario = self.scenarios.get(self.reference.currentText())
        if scenario is not None:
            return project.decode_graph(scenario["graph"])
        if self.local_original is not None:
            return project.decode_graph(self.local_original)
        return None

    def edit_network(self, *, original=False):
        source = self.original_network() if original else self.selected_network()
        if source is None:
            source = self.editor.graph
        title = "Red original del ejercicio" if original else "Red del ejercicio"
        kind = None if self.simulation else "Pesos"
        edited = edit_graph(self, source, title, prepare=self.prepare_dialog, kind=kind)
        if edited is None:
            return
        payload = project.encode_graph(edited)
        if original:
            self.local_original = payload
            self.refresh_scenarios()
            self.reference.setCurrentIndex(0)
        else:
            self.local_graph = payload
            self.network_source.setCurrentIndex(1)
        self.set_result(None, None)
        self.status("Red del ejercicio actualizada", 5000)

    def copy_original(self):
        original = self.original_network()
        if original is None:
            self.error("Define primero la red original o selecciona un escenario guardado.")
            return
        if self.local_graph is not None and QMessageBox.question(
            self, "Copiar red", "¿Reemplazar la red modificada del ejercicio con una copia de la original?",
        ) != QMessageBox.StandardButton.Yes:
            return
        original.graph["name"] = "Red modificada"
        self.local_graph = project.encode_graph(original)
        self.network_source.setCurrentIndex(1)
        self.set_result(None, None)

    def demand_template(self):
        return {"Lista OD": "lista-od", "Matriz OD con encabezados": "matriz-od", "Intervalos SUMO": "intervalos-sumo"}[
            self.demand_mode.currentText()]

    def change_demand_format(self, mode, *, save_current=True):
        if save_current:
            self.od_drafts[self._demand_format] = self.demand.toPlainText()
        self._demand_format = mode
        self.demand.headers = OD_HEADERS[mode]
        self.demand.variable = mode == "Matriz OD con encabezados"
        if hasattr(self.demand, "column_button"):
            self.demand.column_button.setVisible(self.demand.variable)
        self.demand.setPlainText(self.od_drafts.get(mode, ""))
        guidance = {
            "Lista OD": "Una fila por par OD. CSV sin encabezados: O,D,400.",
            "Matriz OD con encabezados": "Primera fila: destinos. Primera columna: orígenes. Deja vacía la esquina superior izquierda.",
            "Intervalos SUMO": "Cada fila indica origen, destino, inicio y fin en segundos, y tasa de demanda.",
        }
        self.od_help.setText(guidance[mode])

    def update_network(self):
        if self.result is None:
            self.network.network([self.selected_network()])

    def refresh_scenarios(self):
        name = self.reference.currentText()
        self.reference.clear()
        self.reference.addItem("Original del ejercicio" if self.local_original else "Seleccione un escenario")
        self.reference.addItems(self.scenarios)
        if name in self.scenarios:
            self.reference.setCurrentText(name)

    def set_network_sources(self, graphs, scenarios):
        previous = self.network_source.currentText()
        with QSignalBlocker(self.network_source):
            self.network_source.clear()
            self.network_source.addItem("Red activa del constructor")
            self.network_source.addItem("Red del ejercicio", "local")
            for name, graph in graphs.items():
                self.network_source.addItem(f"Grafo · {name}", graph)
            for name, scenario in scenarios.items():
                self.network_source.addItem(f"Escenario · {name}", scenario["graph"])
            if self.network_source.findText(previous) >= 0:
                self.network_source.setCurrentText(previous)
        self.update_network()

    def state(self):
        widgets = ("tolerance", "iterations", "vot", "limit", "combinations", "arc", "values", "parallel_demand")
        combos = ("mode", "input", "reference", "methods", "criterion", "demand_mode", "demand_units",
                  "dimension", "parallel_units", "network_source")
        inputs = {k: getattr(self, k).text() for k in widgets}
        inputs.update({k: getattr(self, k).currentText() for k in combos})
        inputs.update(demand=self.demand.toPlainText(), routes=self.routes.toPlainText(),
                      parallel=parallel_csv(self.parallel.rows()) if self.parallel.rows() else "",
                      od_drafts={**self.od_drafts, self._demand_format: self.demand.toPlainText()},
                      local_graph=self.local_graph, local_original=self.local_original)
        if self.simulation:
            inputs.update(sumo_parameters=self.sumo_parameters.toPlainText(),
                          simulation_method=self.simulation_method.currentText())
        return inputs

    def set_state(self, inputs, *, reset=False):
        inputs = inputs.copy()
        if inputs.get("input") == "Rutas paralelas afines":
            inputs["input"] = "Rutas paralelas"
        if self.simulation and "simulation_method" not in inputs and inputs.get("sumo_parameters"):
            try:
                config = sumo_adapter.Simulation(**json.loads(inputs["sumo_parameters"]))
                if config.iterations:
                    inputs["simulation_method"] = SIMULATION_METHODS[2 if config.marginal else 1]
            except (ValueError, TypeError):
                pass
        if reset:
            inputs = {**self.initial_inputs, **inputs}
        allowed = self.state()
        for key in ("local_graph", "local_original", "od_drafts"):
            if key in inputs:
                value = inputs.pop(key)
                setattr(self, key, dict(value) if key == "od_drafts" else value)
        reference = inputs.pop("reference", self.reference.currentText())
        self.refresh_scenarios()
        if self.reference.findText(reference) >= 0:
            self.reference.setCurrentText(reference)
        if "demand_mode" in inputs:
            mode = inputs.pop("demand_mode")
            if self.demand_mode.findText(mode) >= 0:
                with QSignalBlocker(self.demand_mode):
                    self.demand_mode.setCurrentText(mode)
                self.change_demand_format(mode, save_current=False)
        for k, v in inputs.items():
            if k not in allowed:
                continue
            widget = getattr(self, k)
            if k == "parallel":
                # Preserve an incomplete old draft so it can be repaired in the table.
                try:
                    widget.set_rows(parallel_rows(v))
                except ValueError:
                    widget.setPlainText(v)
            elif isinstance(widget, QComboBox):
                widget.setCurrentText(v)
            elif isinstance(widget, (CsvTable, SimulationForm)):
                widget.setPlainText(v)
            else:
                widget.setText(v)
        if self.simulation:
            self.sumo_parameters.set_dynamic(self.simulation_method.currentIndex() != 0)
        self.update_form()
        self.update_network()

    def add_scenario(self):
        if not self.editor.apply_pending():
            return
        name, good = QInputDialog.getText(self, "Guardar escenario", "Nombre")
        name = name.strip()
        if not good or not name:
            return
        if name in self.scenarios:
            self.error("Elija un nombre de escenario que todavía no exista.")
            return
        graph = project.encode_graph(self.selected_network())
        inputs = self.state()
        same_input = (self.context is not None and self.context["graph"] == graph and self.context["inputs"] == inputs)
        self.scenarios[name] = {"graph": graph, "inputs": inputs,
                                "result": self.result if same_input else None,
                                "context": self.context if same_input else None}
        self.refresh_scenarios()
        self.reference.setCurrentText(name)
        self.scenarios_changed.emit()
        self.status(f"Escenario guardado: {name}", 6000)

    def restore_scenario(self):
        name, accepted = QInputDialog.getItem(self, "Recuperar escenario", "Escenario", list(self.scenarios), 0, False)
        if accepted and name in self.scenarios:
            snapshot = self.scenarios[name]
            self.set_state(snapshot.get("inputs", {}))
            self.local_graph = snapshot["graph"]
            self.network_source.setCurrentIndex(1)
            self.set_result(snapshot.get("result"), snapshot.get("context"))

    def remove_scenario(self):
        name, accepted = QInputDialog.getItem(self, "Quitar escenario", "Escenario", list(self.scenarios), 0, False)
        if accepted and name in self.scenarios:
            del self.scenarios[name]
            self.refresh_scenarios()
            self.scenarios_changed.emit()

    def example(self):
        mode = self.mode.currentText()
        if self.input.currentIndex() == 1 and mode in MODES[:3]:
            self.parallel.set_rows(parallel_rows("10,12,15\n1,0.5,0.25"))
            self.parallel_demand.setText("12")
            self.parallel_units.setCurrentText("veh/h")
            self.set_result(None, None)
            return
        self.demand_units.setCurrentText("veh/h")
        original, modified, _ = transport.classic_braess()
        for _, _, _, data in project.graph_edges(modified):
            data["capacity"] = 1800.0
        if self.simulation:
            modified.graph["name"] = "Red física demostrativa"
            params = asdict(sumo_adapter.Simulation(duration=600, interval=60))
            self.sumo_parameters.setPlainText(json.dumps(params, indent=2))
            self.demand_mode.setCurrentText("Intervalos SUMO")
            self.demand.setPlainText("O,D,0,420,600")
        else:
            for _, _, _, data in project.graph_edges(original):
                data["capacity"] = 1800.0
            self.demand_mode.setCurrentText("Lista OD")
            self.demand.setPlainText("O,D,4000")
            self.routes.clear()
            self.local_original = project.encode_graph(original)
            self.refresh_scenarios()
            self.reference.setCurrentIndex(0)
        self.local_graph = project.encode_graph(modified)
        self.network_source.setCurrentIndex(1)
        self.set_result(None, None)

    def show_import_error(self, filename, error, template):
        self.error(f"{Path(filename).name} · {error}")
        if self.show_template and QMessageBox.question(
            self, "Importación", f"{Path(filename).name} · {error}\n\n¿Ver la plantilla?",
        ) == QMessageBox.StandardButton.Yes:
            self.show_template(template)

    def import_demand(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Importar demanda", "", "CSV (*.csv)")
        if filename:
            try:
                text = Path(filename).read_text(encoding="utf-8-sig")
                parse_demand(text, self.demand_mode.currentText(), self.demand_units.currentText())
                self.demand.setPlainText(text)
            except (OSError, ValueError) as exc:
                self.show_import_error(filename, exc, self.demand_template())

    def export_input(self, title, filename, contents):
        name, _ = QFileDialog.getSaveFileName(self, title, filename, "CSV (*.csv)")
        if name:
            try:
                path = Path(name)
                if path.suffix.lower() != ".csv":
                    path = path.with_name(path.name + ".csv")
                path.write_text(contents, encoding="utf-8")
            except OSError as exc:
                self.error(exc)

    def export_demand(self):
        self.export_input("Guardar datos OD", "demanda.csv", self.demand.toPlainText() + "\n")

    def import_parallel(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Importar funciones por ruta", "", "CSV (*.csv)")
        if filename:
            try:
                text = Path(filename).read_text(encoding="utf-8-sig")
                parallel_graph(text, "1", "veh/h")
                self.parallel.set_rows(parallel_rows(text))
            except (OSError, ValueError) as exc:
                self.show_import_error(filename, exc, "wardrop-so" if self.mode.currentText() == MODES[1] else "wardrop-ue")

    def export_parallel(self):
        self.export_input("Guardar funciones por ruta", "rutas.csv", parallel_csv(self.parallel.rows()))

    def read_demand(self):
        return parse_demand(self.demand.toPlainText(), self.demand_mode.currentText(), self.demand_units.currentText())

    def parallel_network(self):
        return parallel_graph(parallel_csv(self.parallel.rows()), self.parallel_demand.text(), self.parallel_units.currentText())

    def installation(self):
        store = QSettings("GraphNet", "Transport")
        return sumo_adapter.detect(*(store.value("SUMO/" + option, "") for option in ("bin", "home", "python")))

    def check_sumo(self):
        try:
            installation = self.installation()
            version = sumo_adapter.version(installation)
            self.log.appendPlainText(version)
            for name in sumo_adapter.PROGRAMS:
                self.log.appendPlainText(f"{name} · {installation.binaries.get(name, 'No encontrado')}")
            self.log.appendPlainText(f"duaIterate.py · {installation.dua_script or 'No encontrado'}")
            for name, available in installation.modules.items():
                self.log.appendPlainText(f"{name} · {'Disponible' if available else 'No encontrado'}")
            self.tabs.setCurrentWidget(self.log)
        except Exception as exc:
            self.error(exc)

    def sumo_gui(self):
        try:
            if not self.result or "corridas" not in self.result:
                raise ValueError("Ejecute una corrida SUMO antes de abrir el visualizador.")
            executable = self.installation().binaries.get("sumo-gui")
            if executable is None:
                raise ValueError("No se encontró SUMO-GUI.")
            cfg = self.result["corridas"][0]["configuración"]
            subprocess.Popen([executable, "-c", cfg], cwd=Path(cfg).parent)
        except (ValueError, OSError) as exc:
            self.error(exc)

    def plan(self):
        mode = self.mode.currentText()
        graph = self.selected_network().copy()
        if self.input.currentIndex() == 1 and mode in MODES[:3]:
            graph, demand, prescribed = self.parallel_network()
        else:
            demand = self.read_demand()
            prescribed = {}
            if mode in MODES[:3]:
                for u, v, route in fixed_rows(self.routes.toPlainText(), 3):
                    prescribed.setdefault((u, v), []).append(route.split())
        original = self.original_network() if mode in SCENARIOS else None
        context = {"mode": mode, "graph": project.encode_graph(graph), "inputs": self.state(),
                   "original": project.encode_graph(original) if original is not None else None}
        if mode == SETTINGS:
            method = self.simulation_method.currentIndex()
            config = replace(self.sumo_parameters.config(dynamic=method != 0), marginal=method == 2)
            sumo_adapter.validate_config(config)
            context["inputs"]["sumo_parameters"] = json.dumps(asdict(config), indent=2, ensure_ascii=False)
            installation = self.installation()
            if isinstance(demand, dict):
                demand = [(u, v, 0, config.duration, q) for (u, v), q in demand.items()]
            folder = mkdtemp(prefix="graphnet-sumo-")
            return context, lambda log, cancel: sumo_adapter.run(installation, graph, demand, config, folder,
                                                                  log=log, cancelled=cancel)
        if not isinstance(demand, dict):
            raise ValueError("Seleccione una lista o matriz OD para la asignación estática.")
        settings = {"method": self.methods.currentText(), "tolerance": number(self.tolerance.text()),
                    "max_iterations": int(self.iterations.text()), "criterion": self.criterion.currentData(),
                    "value_of_time": number(self.vot.text())}
        limit = int(self.limit.text()) if mode in {MODES[4], MODES[6], MODES[8]} else 20
        if not 1 <= limit <= 200 or not 1 <= settings["max_iterations"] <= 10000:
            raise ValueError("Use hasta 200 escenarios/incrementos y 10 000 iteraciones.")
        if mode in MODES[:2]:
            objective = "UE" if mode == MODES[0] else "SO"
            return context, lambda _, cancel: transport.assignment(graph, demand, objective=objective,
                                                                     prescribed=prescribed, cancelled=cancel, **settings)
        if mode == MODES[2]:
            return context, lambda _, cancel: transport.compare_optima(graph, demand, prescribed=prescribed,
                                                                         cancelled=cancel, **settings)
        if mode in MODES[3:5] and original is None:
            raise ValueError("Define la red original del ejercicio o elige un escenario guardado.")
        if mode == MODES[3]:
            return context, lambda _, cancel: transport.braess(original, graph, demand, cancelled=cancel, **settings)
        if mode == MODES[4]:
            originals = {d["id"] for _, _, _, d in project.graph_edges(original)}
            candidates = graph.edge_subgraph([(u, v, k) for u, v, k, d in project.graph_edges(graph) if d["id"] not in originals])
            size = int(self.combinations.text())
            return context, lambda _, cancel: transport.candidate_arcs(original, candidates, demand, combination_size=size,
                                                                         limit=limit, cancelled=cancel, **settings)
        if mode in MODES[5:7]:
            settings["method"] = "Todo o nada" if mode == MODES[5] else "Incremental"
            return context, lambda _, cancel: transport.assignment(graph, demand, increments=limit, cancelled=cancel, **settings)
        if mode == MODES[7]:
            dimension, arc = self.dimension.currentText(), self.arc.text().strip()
            values = [v.strip() for v in self.values.text().split(";") if v.strip()]
            if dimension != "Función personalizada":
                values = [number(v) for v in values]
            if not 1 <= len(values) <= 60:
                raise ValueError("Introduzca entre 1 y 60 valores para analizar.")
            modified = graph if original is not None and dimension == "Factor de demanda" else None
            return context, lambda log, cancel: experiments.sweep(original if modified is not None else graph, demand,
                        dimension, values, arc=arc, modified=modified, log=log, cancelled=cancel, **settings)
        if mode == MODES[8]:
            return context, lambda log, cancel: experiments.disruption(graph, demand, limit, log=log,
                                                                         cancelled=cancel, **settings)
        if mode == MODES[9]:
            if not demand:
                raise ValueError("Indique un par origen–destino para calcular flujo máximo.")
            source, target = next(iter(demand))

            def bottlenecks(*_):
                result = core.maximum_flow(graph, source, target)
                left, right = map(set, result["particion"])
                result["arcos del corte"] = [{"arco": d["id"], "origen": u, "destino": v,
                                              "capacidad [veh/h]": d.get("capacity", d.get("weight", 1))}
                                             for u, v, _, d in project.graph_edges(graph)
                                             if (u in left and v in right) or (not graph.is_directed() and v in left and u in right)]
                return result

            return context, bottlenecks
        return context, lambda *_: self.cost_curves(graph, demand, settings["value_of_time"])

    @staticmethod
    def cost_curves(graph, demand, vot):
        total = sum(demand.values())
        if total <= 0:
            raise ValueError("Indique una demanda positiva para fijar el dominio de la gráfica.")
        rows = []
        for _, _, _, data in project.graph_edges(graph):
            cost = transport.link_cost(data, vot)
            rows.extend({"arco": data["id"], "flujo [veh/h]": float(x), "costo [min eq.]": cost.time(x),
                         "marginal [min eq.]": cost.marginal(x)} for x in np.linspace(0, total, 41))
        return {"funciones de costo": rows}

    def run_analysis(self):
        active_source = self.network_source.currentData() is None and not (
            self.mode.currentText() in MODES[:3] and self.input.currentIndex() == 1)
        if self.worker is not None or (active_source and not self.editor.apply_pending()):
            return
        try:
            context, work = self.plan()
        except Exception as exc:
            self.error(exc)
            return
        self.log.clear()
        self.log.appendPlainText(context["mode"])
        self.tabs.setCurrentWidget(self.log)
        self.run_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.worker = Worker(work, self)
        self.worker.message.connect(self.log.appendPlainText)
        self.worker.done.connect(lambda result: self.accept_result(result, context))
        self.worker.failed.connect(self.error)
        self.worker.finished.connect(self.worker_finished)
        self.worker.start()

    def cancel(self):
        if self.worker:
            self.worker.cancelled.set()
            self.cancel_button.setEnabled(False)

    def worker_finished(self):
        if self.worker:
            self.worker.deleteLater()
        self.worker = None
        self.run_button.setEnabled(True)
        self.cancel_button.setEnabled(False)

    def accept_result(self, result, context):
        self.saved[context["mode"]] = {"result": result, "context": context}
        self.set_result(result, context)
        self.tabs.setCurrentWidget(self.output)
        self.status("Análisis terminado", 7000)

    def set_result(self, result, context):
        self.result, self.context = result, context
        self.frame.blockSignals(True)
        self.frame.clear()
        if result and "corridas" in result:
            run = result["corridas"][0]
            for start in sorted({r["inicio [s]"] for r in run["arcos por intervalo"]}):
                self.frame.addItem(f"{start:.0f} s", start)
        self.frame.blockSignals(False)
        self.playback.stop()
        self.play_button.setText("Reproducir")
        self.frame.setVisible(self.frame.count() > 0)
        self.play_button.setVisible(self.frame.count() > 1)
        if result is None:
            self.output.clear()
            self.update_network()
            self.series.series([], "", "", "")
            return
        displayed = report_summary(result, preview=True)
        if "Original" in result:
            displayed["Resumen de escenarios"] = [
                {"Escenario": title, "UE [min]": content["UE"]["tiempo medio [min]"],
                 "SO [min]": content["SO"]["tiempo medio [min]"], "PoA": content["PoA"]}
                for title, content in (("Original", result["Original"]), ("Modificada", result["Modificada"]))]
        category = "Microsimulación" if self.simulation else "Transporte y tránsito"
        self.output.setHtml(presentation.render_result(category, context["mode"], displayed, dark=self.network.dark))
        self.refresh_network()
        self.refresh_series()

    def toggle_playback(self):
        if self.playback.isActive():
            self.playback.stop()
            self.play_button.setText("Reproducir")
        elif self.frame.count() > 1:
            self.tabs.setCurrentWidget(self.network)
            self.playback.start()
            self.play_button.setText("Pausar")

    def next_interval(self):
        if self.frame.count():
            self.frame.setCurrentIndex((self.frame.currentIndex() + 1) % self.frame.count())

    def refresh_network(self):
        result, context = self.result, self.context
        if not result or not context:
            return
        graph = project.decode_graph(context["graph"])
        indicator = self.indicator.currentText()
        if "Original" in result:
            original = project.decode_graph(context["original"])
            rows = [result[k]["UE"]["arcos"] for k in ("Original", "Modificada")]
            self.network.network([original, graph], results=rows, indicator=indicator)
        elif "UE" in result:
            copies = [graph.copy(), graph.copy()]
            for item, label in zip(copies, ("Equilibrio del usuario (UE)", "Óptimo del sistema (SO)")):
                item.graph["name"] = label
            self.network.network(copies, results=[result[k]["arcos"] for k in ("UE", "SO")], indicator=indicator)
        elif "corridas" in result:
            run = result["corridas"][0]
            start = self.frame.currentData()
            rows = [row.copy() for row in run["arcos por intervalo"] if row["inicio [s]"] == start]
            for row in rows:
                row["cola [m]"] = max((q["cola [m]"] for q in run["colas"] if q["arco"] == row["arco"]
                                       and row["inicio [s]"] <= q["tiempo [s]"] < row["fin [s]"]), default=0)
            self.network.network([graph], results=[rows], indicator=indicator)
        else:
            highlighted = {(row["origen"], row["destino"]) for row in result.get("arcos del corte", [])}
            self.network.network([graph], results=[result.get("arcos", [])], highlighted=highlighted, indicator=indicator)

    def refresh_series(self):
        result = self.result or {}
        self.series.series([], "", "", "")
        if "funciones de costo" in result:
            rows = result["funciones de costo"]
            series = []
            for arc in dict.fromkeys(row["arco"] for row in rows):
                points = [r for r in rows if r["arco"] == arc]
                series.append((arc, [r["flujo [veh/h]"] for r in points], [r["costo [min eq.]"] for r in points]))
            self.series.series(series, "Funciones de costo", "Flujo [veh/h]", "Costo [min eq.]")
        elif "sensibilidad" in result:
            rows = result["sensibilidad"]
            dim = result["dimensión"]
            x = [r[dim] for r in rows]
            if dim == "Función personalizada":
                x = list(range(1, len(rows) + 1))
            if self.plot_kind.currentIndex() == 3:
                keys = ("UE original [min eq.]", "UE modificado [min eq.]") if "Índice de Braess" in rows[0] else (
                    ("costo total UE [veh·min eq./h]",) if dim == "Capacidad [veh/h]" else ("UE [min eq.]", "SO [min eq.]"))
                unit = "Costo total [veh·min eq./h]" if dim == "Capacidad [veh/h]" else "Costo medio [min eq.]"
                if dim == "Factor de demanda":
                    x = [r["demanda [veh/h]"] for r in rows]
                    dim = "Demanda [veh/h]"
            else:
                keys = ("Índice de Braess",) if "Índice de Braess" in rows[0] else ("PoA",)
                unit = "Razón de costos"
            self.series.series([(key, x, [r[key] for r in rows]) for key in keys], "Sensibilidad", dim, unit)
        elif "corridas" in result:
            for run in result["corridas"]:
                if run["asignación dinámica"]:
                    rows = run["asignación dinámica"]
                    self.series.series([(f"Corrida {run['corrida']}", [r["iteración"] for r in rows],
                                         [r["tiempo medio [s]"] for r in rows])], "Asignación dinámica",
                                       "Iteración", "Tiempo de viaje [s]")
                    return
            rows = result["corridas"][0]["arcos por intervalo"]
            networks = []
            for key in list(dict.fromkeys(r["arco"] for r in rows))[:15]:
                entries = [r for r in rows if r["arco"] == key]
                networks.append((key, [r["inicio [s]"] for r in entries], [r["flujo [veh/h]"] for r in entries]))
            self.series.series(networks, "Evolución del flujo", "Tiempo [s]", "Flujo [veh/h]")
        else:
            assignments = {}
            if "historial" in result:
                assignments[result["objetivo"]] = result
            elif "UE" in result:
                assignments = {key: result[key] for key in ("UE", "SO")}
            elif "Original" in result:
                assignments = {f"{name} · {key}": result[name][key] for name in ("Original", "Modificada")
                               for key in ("UE", "SO")}
            if assignments:
                mode = self.plot_kind.currentIndex()
                if mode in (1, 2):
                    field = "flujo [veh/h]" if mode == 1 else "tiempo [min]"
                    keys = {(r["origen"], r["destino"], tuple(r["ruta"])): i for a in assignments.values()
                            for i, r in enumerate(a["rutas"], 1)}
                    ids = {key: i for i, key in enumerate(keys, 1)}
                    series = [(label, [ids[r["origen"], r["destino"], tuple(r["ruta"])] for r in a["rutas"]],
                               [r[field] for r in a["rutas"]]) for label, a in assignments.items()]
                    self.series.series(series, "Comparación por ruta", "Ruta (índice)", field)
                elif mode == 3:
                    points = list(range(1, len(assignments) + 1))
                    series = [(label, [i], [a["tiempo medio [min]"]]) for i, (label, a) in zip(points, assignments.items())]
                    self.series.series(series, "Comparación de escenarios", "Escenario (índice)", "Tiempo medio [min]")
                else:
                    field = "objetivo" if mode == 4 else "brecha relativa"
                    series = [(label, [r["iteración"] for r in a["historial"]],
                               [r[field] for r in a["historial"]]) for label, a in assignments.items()]
                    self.series.series(series, "Convergencia de la asignación", "Iteración", field.capitalize())

    def export_latex(self):
        if self.result is None:
            self.error("Ejecute un análisis antes de exportar.")
            return
        if self.ask_report:
            details = self.ask_report("Informe científico")
        else:
            name, accepted = QInputDialog.getText(self, "Informe científico", "Nombre del informe")
            details = (name, self.metadata()) if accepted else None
        if details is not None:
            name, metadata = details
            try:
                result = report_summary(self.result)
                graph = project.decode_graph(self.context["graph"])
                a, labels = core.graph_to_matrix(graph)
                params = metadata.copy()
                params.update({k: v for k, v in self.context["inputs"].items()
                               if v and k not in {"sumo_parameters", "od_drafts", "local_graph", "local_original"}})
                if self.context["mode"] == SETTINGS:
                    params["Configuración SUMO"] = self.context["inputs"]["sumo_parameters"]
                additional = []
                if self.context.get("original"):
                    previous = project.decode_graph(self.context["original"])
                    mat, nodes = core.graph_to_matrix(previous)
                    additional.append((previous.graph.get("name", "Escenario original"), mat, nodes, previous.is_directed()))
                params["Red dirigida"] = "Sí" if graph.is_directed() else "No"
                body = reports.build_latex_report(
                    name=name, category="Microsimulación" if self.simulation else "Transporte y tránsito",
                    algorithm=self.context["mode"], description=methodology(self.context["mode"]),
                    input_help=("Demanda en veh/h e intervalos en segundos." if self.simulation
                                else "Flujos en veh/h y costos estáticos en minutos equivalentes."),
                    matrix=a, results=result, row_labels=labels, column_labels=labels, parameters=params,
                    additional_graphs=additional,
                )
                path = reports.write_report(name, body)
                self.status(f"Informe guardado en {path}", 12000)
            except (ValueError, OSError) as exc:
                self.error(exc)

    def export_csv(self):
        if self.result is None:
            self.error("Ejecute un análisis antes de exportar.")
            return
        tables = collect_tables(self.result)
        table, selected = QInputDialog.getItem(self, "Exportar resultados", "Tabla", list(tables), 0, False)
        if not selected:
            return
        name, _ = QFileDialog.getSaveFileName(self, "Exportar resultados", "resultados.csv", "CSV (*.csv)")
        if name:
            try:
                write_csv(name, tables[table])
                self.status(f"Resultados guardados en {name}", 8000)
            except (ValueError, OSError) as exc:
                self.error(exc)

    def export_plot(self):
        widget = self.tabs.currentWidget()
        plot = widget if isinstance(widget, Plot) else self.network
        name, _ = QFileDialog.getSaveFileName(self, "Exportar figura", "red.png", "Imagen (*.png *.svg)")
        if name:
            try:
                plot.figure.savefig(name, dpi=200)
            except (ValueError, OSError) as exc:
                self.error(exc)

    def export_sumo(self):
        if not self.result or "corridas" not in self.result:
            self.error("Ejecute una simulación antes de exportar.")
            return
        directory = QFileDialog.getExistingDirectory(self, "Exportar archivos SUMO")
        if directory:
            try:
                source = Path(self.result["red física"]).parent
                destination = Path(directory) / source.name
                shutil.copytree(source, destination)
                self.status(f"Red, rutas, configuraciones y resultados en {destination}", 12000)
            except OSError as exc:
                self.error(exc)


def methodology(mode):
    if mode == SETTINGS:
        return ("Los indicadores se obtienen de los archivos edgeData, tripinfo y vehroute de Eclipse SUMO. "
                "La asignación dinámica alterna duarouter y SUMO mediante duaIterate.py. "
                "Referencia: Eclipse SUMO, Dynamic User Assignment.")
    return ("Para UE se minimiza el potencial de Beckmann, suma de las integrales de t(x). Para SO se minimiza "
            "Z = suma de x por t(x), con costo marginal t(x) + x por t'(x). Cada par OD conserva su demanda. "
            "PoA = Z(UE)/Z(SO). En un modelo no atómico con costos afines no decrecientes la cota es 4/3. "
            "Para Braess se compara Z(UE) modificado con Z(UE) original. Referencias: Wardrop (1952), "
            "Beckmann, McGuire y Winsten (1956), Braess (1968), Roughgarden y Tardos (2002).")


def report_summary(result, preview=False):
    summary = {}
    for key, value in result.items():
        if key in ("historial", "contexto"):
            continue
        if isinstance(value, dict):
            summary[key] = report_summary(value, preview)
        elif isinstance(value, list) and value and isinstance(value[0], dict):
            limit = 35 if preview else 60
            summary[key] = [report_summary(row, preview) for row in value[:limit]]
            if len(value) > limit:
                summary[f"{key} · filas restantes (CSV)"] = len(value) - limit
        elif value is None and key == "convergencia":
            summary[key] = "Carga directa"
        elif value is False and key == "convergencia":
            summary[key] = "Tolerancia no alcanzada"
        else:
            summary[key] = value
    if "historial" in result:
        rows = result["historial"]
        selected = list(range(min(10, len(rows))))
        if len(rows) > 10:
            selected.append(len(rows) - 1)
        summary["Convergencia"] = [{k: v for k, v in rows[i].items() if k not in ("flujos", "costos")} for i in selected]
    return summary


def collect_tables(result, prefix=""):
    tables = {}
    scalars = []
    for key, value in result.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            tables.update(collect_tables(value, name + " / "))
        elif isinstance(value, list) and value and isinstance(value[0], dict):
            if all(not isinstance(item, dict) for row in value for item in row.values()):
                tables[name] = value
            else:
                for i, row in enumerate(value, 1):
                    tables.update(collect_tables(row, f"{name} {i} / "))
        else:
            scalars.append({"indicador": key, "valor": value})
    return {prefix + "Resumen": scalars, **tables} if scalars else tables


def write_csv(path, rows):
    columns = list(dict.fromkeys(k for row in rows for k in row))
    with open(path, "w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
                             for k, v in row.items()})

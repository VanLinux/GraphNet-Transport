"""Workspace navigation, project files and application preferences."""
from os import environ
from pathlib import Path
from platform import system

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QSettings, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontDatabase, QPalette, QWheelEvent
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QInputDialog, QLabel, QLineEdit, QMessageBox,
                               QStackedWidget, QTabBar, QTabWidget, QVBoxLayout, QWidget, QAbstractSpinBox,
                               QAbstractScrollArea, QDialog, QDialogButtonBox, QFrame, QFormLayout, QHBoxLayout, QPushButton,
                               QScrollArea, QSizePolicy, QSplitter)

from . import __author__, __version__, core, project, reports
from .graph_editor import GraphEditor, matrix_text
from .project_setup_ui import ProjectSetupDialog
from .transport_ui import MODES, SETTINGS, TransportPage, collect_tables, report_summary, write_csv
from .templates import SUMO
from .templates_ui import TemplatesPage

TRANSPORT_CATEGORIES = ("Equilibrio de transporte", "Redes intermodales")
REPOSITORY = "https://github.com/VanLinux/GraphNet-Transport"
CONTACT = "prof.benitezgh@gmail.com"
MANUAL_URL = ""  # URL de la página del manual cuando esté publicada.


class Workspace:
    def initialize_workspace(self, legacy):
        self._project_path = None
        self._metadata = {"Proyecto": "Proyecto sin título", "Analista": ""}
        self._graphs = {}
        self.preferences = QSettings("GraphNet", "Transport")
        self.legacy = legacy
        self._legacy_module = None
        self.graph_editor = GraphEditor(self.show_templates)
        self.transport = TransportPage(self.graph_editor, self.statusBar().showMessage, self.project_metadata,
                                       show_template=lambda key: self.show_templates(key, target=2),
                                       prepare_dialog=self.install_scroll_filters, ask_report=self.report_details)
        self.microsimulation = TransportPage(self.graph_editor, self.statusBar().showMessage,
                                             self.project_metadata, configure_sumo=self.sumo_preferences,
                                             show_template=lambda key: self.show_templates(key, target=3),
                                             prepare_dialog=self.install_scroll_filters, ask_report=self.report_details)
        self.transport.scenarios_changed.connect(self.refresh_simulation_networks)
        self.templates_page = TemplatesPage(self.use_template, self.statusBar().showMessage)
        self.graph_tabs = QTabWidget()
        self.graph_tabs.addTab(self.graph_editor, "Constructor")
        self.graph_tabs.addTab(legacy, "Algoritmos")
        self.transport_tabs = QTabWidget()
        self.transport_tabs.addTab(self.transport, "Resolución de ejercicios")
        self.graph_tabs.currentChanged.connect(self.load_constructor_when_needed)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.landing())
        self.stack.addWidget(self.graph_tabs)
        self.stack.addWidget(self.transport_tabs)
        self.stack.addWidget(self.microsimulation)
        self.stack.addWidget(self.templates_page)
        self.navigation = QTabBar()
        self.navigation.setObjectName("navigation")
        self.navigation.setExpanding(False)
        for title in ("Inicio y alcance", "Teoría de grafos", "Transporte y tránsito", "Microsimulación", "Plantillas"):
            self.navigation.addTab(title)
        self.navigation.currentChanged.connect(self.change_workspace)
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.navigation)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self._menu()
        self.change_workspace(0)
        self.set_theme(str(self.preferences.value("view/theme", "claro")) == "oscuro")
        self._clean_payload = project.json_safe(self.project_payload())

    @staticmethod
    def info_label(text, name=None):
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        if name:
            label.setObjectName(name)
        return label

    @staticmethod
    def set_link_color(link, dark):
        palette = link.palette()
        color = QColor("#9ad0d2" if dark else "#2a6065")
        palette.setColor(QPalette.ColorRole.Link, color)
        palette.setColor(QPalette.ColorRole.LinkVisited, color)
        link.setPalette(palette)

    def web_link(self, url, label):
        link = QLabel(f'<a href="{url}">{label}</a>')
        link.setObjectName("webLink")
        self.set_link_color(link, self.preferences.value("view/theme", "claro") == "oscuro")
        link.setOpenExternalLinks(True)
        link.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                     Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        return link

    def landing(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 14, 16, 16)
        card = QFrame()
        card.setObjectName("homeCard")
        content = QVBoxLayout(card)
        content.setContentsMargins(16, 14, 16, 16)
        content.setSpacing(9)
        content.addWidget(self.info_label("GraphNet Transport", "brand"))
        content.addWidget(self.info_label("Teoría de grafos y análisis de redes de transporte", "homeLabel"))
        content.addWidget(self.info_label("Herramienta libre para construir, analizar y simular redes."))

        facts = QFormLayout()
        facts.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        facts.setHorizontalSpacing(18)
        for name, value in (("Versión", __version__), ("Desarrollador", __author__),
                            ("Licencia", "GNU General Public License v3.0"), ("Plataforma actual", system())):
            facts.addRow(self.info_label(name, "homeLabel"), self.info_label(value))
        facts.addRow(self.info_label("Repositorio", "homeLabel"), self.web_link(REPOSITORY, "VanLinux/GraphNet-Transport"))
        content.addLayout(facts)

        self.project_summary = self.info_label("")
        self.update_project_summary()
        content.addWidget(self.project_summary)

        sections = (
            ("Alcance", (
                "Teoría de grafos. Construye redes mediante matrices y calcula caminos, flujos y circuitos.",
                "Transporte y tránsito. Resuelve asignación estática, principios de Wardrop y paradoja de Braess.",
                "Microsimulación. Compara escenarios viales con SUMO y asignación dinámica.",
            )),
            ("Flujo de trabajo", (
                "1. Abre la herramienta y captura los datos o importa una red compatible.",
                "2. Consulta Plantillas para ver el formato de cada archivo y ejemplos utilizables.",
                "3. Calcula o simula, revisa resultados y guarda el ejercicio o su informe.",
                "4. Registra el nombre del estudio y del analista en Proyecto → Datos del proyecto si los necesitas.",
            )),
            ("Supuestos y límites", (
                "La asignación estática usa demanda origen–destino para un periodo y costos separables por arco.",
                "SUMO requiere una red vial dirigida con geometría física. El peso matemático de un arco puede diferir del tiempo simulado.",
            )),
        )
        for heading, paragraphs in sections:
            content.addSpacing(3)
            content.addWidget(self.info_label(heading, "sectionTitle"))
            for paragraph in paragraphs:
                content.addWidget(self.info_label(paragraph))

        layout.addWidget(card)
        layout.addStretch()
        scroll = QScrollArea(widgetResizable=True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(page)
        return scroll

    def update_project_summary(self):
        project_name = self._metadata["Proyecto"]
        analyst = self._metadata["Analista"]
        self.project_summary.setText(f"{project_name} · {analyst}" if analyst else project_name)

    def prepare_project(self, *, focus_network=False):
        if not self.graph_editor.apply_pending():
            self.open_module(1, 0)
            return
        dialog = ProjectSetupDialog(self)
        if focus_network:
            dialog.sources.setFocus()
        self.install_scroll_filters(dialog)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            self._metadata = dialog.metadata()
            if dialog.graph_changed:
                self.graph_editor.kind.setCurrentText(dialog.matrix_kind.currentText())
                self.graph_editor.set_graph(dialog.graph)
            self._graphs = dialog.graphs
            self.transport.set_state(dialog.demand_inputs("transport"))
            self.microsimulation.set_state(dialog.demand_inputs("microsimulation"))
            self.refresh_simulation_networks()
            self.update_project_summary()
            self.statusBar().showMessage("Datos del proyecto preparados", 5000)
        finally:
            dialog.deleteLater()

    @staticmethod
    def manual_url():
        url = QUrl(environ.get("GRAPHNET_MANUAL_URL", MANUAL_URL).strip())
        return url if url.isValid() and url.scheme() == "https" and url.host() else None

    def about(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Acerca de GraphNet Transport")
        dialog.resize(495, 265)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        layout.addWidget(self.info_label(f"GraphNet Transport {__version__}", "aboutTitle"))
        layout.addWidget(self.info_label("Teoría de grafos y análisis de redes de transporte", "homeLabel"))
        layout.addWidget(self.info_label("Software libre para construir grafos, estudiar redes y simular tránsito con SUMO."))
        facts = QFormLayout()
        facts.addRow("Desarrollador", self.info_label(__author__))
        facts.addRow("Licencia", self.info_label("GNU GPL v3.0"))
        facts.addRow("Correo", self.web_link(f"mailto:{CONTACT}", CONTACT))
        facts.addRow("Repositorio", self.web_link(REPOSITORY, "VanLinux/GraphNet-Transport"))
        layout.addLayout(facts)
        buttons = QHBoxLayout()
        for text, handler in (
            ("Enviar correo", lambda: QDesktopServices.openUrl(QUrl(f"mailto:{CONTACT}"))),
            ("Copiar correo", lambda: QApplication.clipboard().setText(CONTACT)),
            ("Cerrar", dialog.accept),
        ):
            button = QPushButton(text)
            button.clicked.connect(handler)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _menu(self):
        manual = self.manual_url()
        menus = {
            "Archivo": (("Nuevo", self.new_project, "Ctrl+N"), ("Abrir…", self.open_project, "Ctrl+O"),
                        ("Guardar", self.save_project, "Ctrl+S"), ("Guardar como…", self.save_as, "Ctrl+Shift+S"),
                        ("Importar matriz CSV…", self.import_matrix), ("Importar red…", self.import_network),
                        ("Exportar matriz CSV…", self.export_matrix_file), ("Exportar GraphML…", self.export_graph_file),
                        ("Informe integral .tex…", self.integrated_report), ("Salir", self.close, "Ctrl+Q")),
            "Proyecto": (("Datos del proyecto…", self.prepare_project),
                         ("Gestión de grafos…", lambda: self.prepare_project(focus_network=True)),
                         ("Gestión de escenarios…", self.manage_scenarios),
                         ("Cargar caso demostrativo…", self.load_demonstration),
                         ("Simular", lambda: self.open_module(3))),
            "Vista": (("Modo oscuro", lambda: self.set_theme(True)), ("Modo claro", lambda: self.set_theme(False)),
                      ("Mostrar u ocultar controles", self.toggle_controls),
                      ("Maximizar o restaurar ventana", self.toggle_window, "F11")),
            "Ayuda": (("Manual", (lambda: QDesktopServices.openUrl(manual)) if manual else None),
                      ("Plantillas de archivos", self.show_templates),
                      ("Link Overleaf", lambda: QDesktopServices.openUrl(QUrl("https://www.overleaf.com/project"))),
                      ("Acerca de", self.about)),
        }
        for title, actions in menus.items():
            menu = self.menuBar().addMenu(title)
            for name, callback, *shortcut in actions:
                action = menu.addAction(name)
                if callback is None:
                    action.setEnabled(False)
                else:
                    action.triggered.connect(callback)
                if shortcut:
                    action.setShortcut(shortcut[0])

    def change_workspace(self, index):
        self.stack.setCurrentIndex(index)
        title = f"GraphNet Transport — v{__version__}"
        self.setWindowTitle(f"Inicio y alcance — {title}" if index == 0 else title)
        if index in (2, 3):
            self.refresh_simulation_networks()
        if index not in (1, 2):
            return
        target = self.graph_tabs if index == 1 else self.transport_tabs
        other = self.transport_tabs if index == 1 else self.graph_tabs
        if target.indexOf(self.legacy) < 0:
            other.removeTab(other.indexOf(self.legacy))
            target.addTab(self.legacy, "Algoritmos" if index == 1 else "Wardrop afín e intermodalidad")
        if self._legacy_module != index:
            self._legacy_module = index
            self.filter_categories(transport=index == 2)

    def open_module(self, index, tab=0):
        self.navigation.setCurrentIndex(index)
        if index in (1, 2):
            (self.graph_tabs if index == 1 else self.transport_tabs).setCurrentIndex(tab)

    def refresh_simulation_networks(self):
        for page in (self.transport, self.microsimulation):
            page.set_network_sources(self._graphs, self.transport.scenarios)

    def manage_scenarios(self):
        options = {"Guardar escenario": self.transport.add_scenario,
                   "Recuperar escenario": self.transport.restore_scenario,
                   "Quitar escenario": self.transport.remove_scenario}
        action, accepted = QInputDialog.getItem(self, "Gestión de escenarios", "Operación", list(options), 0, False)
        if accepted:
            options[action]()
            self.refresh_simulation_networks()

    def import_matrix(self):
        self.open_module(1)
        self.graph_editor.open_csv()

    def import_network(self):
        self.open_module(1)
        self.graph_editor.import_network()

    def show_templates(self, key=None, *, target=None):
        self.templates_page.target = target
        self.open_module(4)
        if key:
            self.templates_page.select(key)

    def use_template(self, entry, target=None):
        if any(page.worker is not None for page in (self.transport, self.microsimulation)):
            QMessageBox.information(self, "Análisis en curso", "Termina o cancela el análisis activo antes de cargar la plantilla.")
            return
        def load():
            kind = entry.kind
            if kind == "project":
                payload = project.loads(entry.content)
                if self.confirm_project_change():
                    self.apply_workspace(payload)
                    self._project_path = None
                    self.open_module(int(entry.destination))
                    self._clean_payload = project.json_safe(self.project_payload())
                return

            if (self.graph_editor.pending or project.json_safe(self.project_payload()) != self._initial_payload):
                choice = QMessageBox.question(self, "Usar plantilla",
                    "La plantilla reemplazará los datos de entrada de la herramienta correspondiente. ¿Continuar?")
                if choice != QMessageBox.StandardButton.Yes:
                    return
            if kind in {"matrix", "nodes", "edges", "graphml"}:
                graph, = entry.graphs()
                self.graph_editor.set_graph(graph)
                if kind == "matrix":
                    self.graph_editor.kind.setCurrentText(entry.destination)
                    self.graph_editor.tables.setCurrentWidget(self.graph_editor.matrix)
                elif kind in {"nodes", "edges"}:
                    self.graph_editor.tables.setCurrentWidget(getattr(self.graph_editor, kind))
                self.open_module(1)
            elif kind == "algorithm":
                self.open_module(1, 1)
                for i in range(self.category.count()):
                    self.category.setCurrentIndex(i)
                    task = self.task.findData(entry.destination)
                    if task >= 0:
                        self.task.setCurrentIndex(task)
                        break
                matrix = matrix_text(entry.content)
                if entry.destination == "dijkstra":
                    self.directed.setChecked(True)
                self._set_grid(matrix)
            elif kind == "parallel":
                self.open_module(2)
                self.transport.set_state({"mode": MODES[int(entry.destination)], "input": "Rutas paralelas",
                                          "parallel": entry.content, "parallel_demand": "400", "parallel_units": "veh/h"})
                self.transport.set_result(None, None)
            elif kind == "demand":
                target_index = 3 if entry.category == SUMO or target == 3 else 2
                self.open_module(target_index)
                page = self.microsimulation if target_index == 3 else self.transport
                page.set_state({"demand_mode": entry.destination, "demand": entry.content,
                                "demand_units": "veh/h", "input": "Red del constructor"})
                page.set_result(None, None)
            self.statusBar().showMessage(f"Plantilla cargada · {entry.name}", 5000)
        self._action(load)

    def load_demonstration(self):
        index = self.navigation.currentIndex()
        if index in (0, 4):
            choices = ("Teoría de grafos", "Paradoja de Braess", "Microsimulación SUMO")
            choice, accepted = QInputDialog.getItem(self, "Caso demostrativo", "Elija un caso", choices, 0, False)
            if not accepted:
                return
            index = choices.index(choice) + 1
            self.open_module(index)
            if index == 2:
                self.transport.mode.setCurrentText("Paradoja de Braess")

        if index in (2, 3):
            page = self.microsimulation if index == 3 else self.transport
            if (page.result is not None or page.local_graph or page.local_original
                    or page.demand.toPlainText() or page.parallel.toPlainText()):
                if QMessageBox.question(self, "Caso demostrativo", "¿Reemplazar los datos del ejercicio actual?") != QMessageBox.StandardButton.Yes:
                    return
        if index == 1 and (self.graph_editor.graph.number_of_edges() or self._result or self.graph_editor.pending):
            if QMessageBox.question(self, "Caso demostrativo", "¿Reemplazar los datos de grafos con el caso demostrativo?") != QMessageBox.StandardButton.Yes:
                return
        if index == 3:
            self.microsimulation.example()
        elif index == 2 and self.transport_tabs.currentWidget() is not self.legacy:
            self.transport.example()
        else:
            constructor_active = index == 1 and self.graph_tabs.currentWidget() is self.graph_editor
            if constructor_active:
                self.category.setCurrentIndex(0)
            self.load_example()
            if constructor_active:
                self.send_to_constructor()

    def load_constructor_when_needed(self, index):
        if index == self.graph_tabs.indexOf(self.legacy) and self._mode == "graph" and self._graph is None:
            self.use_constructor_graph()

    def project_metadata(self):
        return self._metadata.copy()

    def project_payload(self):
        self.graph_editor.rename_graph()
        return {"metadata": self.project_metadata(), "graph": project.encode_graph(self.graph_editor.graph),
                "graphs": self._graphs, "math": self.math_state(), "transport": self.transport.state(),
                "scenarios": self.transport.scenarios, "analysis": self.transport.saved,
                "current_analysis": {"result": self.transport.result, "context": self.transport.context},
                "microsimulation": {"inputs": self.microsimulation.state(), "analysis": self.microsimulation.saved,
                                    "result": self.microsimulation.result, "context": self.microsimulation.context},
                "visual": {"layout": self.graph_editor.layout.currentText(),
                           "labels": self.graph_editor.show_labels.isChecked(), "weights": self.graph_editor.show_weights.isChecked(),
                           "arrows": self.graph_editor.show_arrows.isChecked()}}

    def save_project(self):
        if self._project_path is None:
            return self.save_as()
        return self.write_project(self._project_path)

    def save_as(self):
        answer = self.document_details("Guardar proyecto")
        if answer is None:
            return False
        _, metadata = answer
        name, _ = QFileDialog.getSaveFileName(self, "Guardar proyecto", "proyecto.graph", "GraphNet (*.graph)")
        if name:
            path = Path(name)
            if path.suffix.lower() != ".graph":
                path = path.with_suffix(".graph")
            return self.write_project(path, metadata=metadata)
        return False

    def document_details(self, caption, *, report=False):
        dialog = QDialog(self)
        dialog.setWindowTitle(caption)
        form = QFormLayout(dialog)
        title = QLineEdit()
        name = QLineEdit(self._metadata["Proyecto"])
        analyst = QLineEdit(self._metadata["Analista"])
        if report:
            form.addRow("Nombre del informe", title)
        form.addRow("Proyecto (opcional)", name)
        form.addRow("Analista (opcional)", analyst)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        proceed = buttons.button(QDialogButtonBox.StandardButton.Ok)
        proceed.setText("Continuar")
        if report:
            proceed.setEnabled(False)
            title.textChanged.connect(lambda value: proceed.setEnabled(bool(value.strip())))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                return title.text().strip(), {"Proyecto": name.text().strip() or "Proyecto sin título",
                                              "Analista": analyst.text().strip()}
            return None
        finally:
            dialog.deleteLater()

    def report_details(self, caption):
        return self.document_details(caption, report=True)

    def write_project(self, path, *, metadata=None):
        if not self.graph_editor.apply_pending():
            self.open_module(1, 0)
            return False
        try:
            payload = self.project_payload()
            if metadata is not None:
                payload["metadata"] = metadata
            project.save(path, payload)
            if metadata is not None:
                self._metadata = metadata.copy()
                self.update_project_summary()
            self._project_path = Path(path)
            self._clean_payload = project.json_safe(payload)
            self.statusBar().showMessage(f"Proyecto guardado en {path}", 9000)
            return True
        except (OSError, ValueError, TypeError) as exc:
            QMessageBox.critical(self, "Guardar proyecto", str(exc))
            return False

    def confirm_project_change(self):
        if any(page.worker is not None for page in (self.transport, self.microsimulation)):
            QMessageBox.information(self, "Análisis en curso", "Termine o cancele el análisis activo.")
            return False
        if not self.graph_editor.pending and project.json_safe(self.project_payload()) == self._clean_payload:
            return True
        choice = QMessageBox.question(self, "Cambios en el proyecto", "¿Desea guardar los cambios del proyecto?",
                                      QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                                      | QMessageBox.StandardButton.Cancel)
        if choice == QMessageBox.StandardButton.Cancel:
            return False
        return choice == QMessageBox.StandardButton.Discard or self.save_project()

    def open_project(self):
        path, _ = QFileDialog.getOpenFileName(self, "Abrir proyecto o GraphML", "", "GraphNet / GraphML (*.graph *.graphml)")
        if not path or not self.confirm_project_change():
            return
        if Path(path).suffix.lower() == ".graphml":
            def import_existing():
                self.graph_editor.set_graph(core.load_graphml(path))
                self.open_module(1, 0)
            self._action(import_existing)
            return
        self._action(lambda: self.load_workspace(path))

    def load_workspace(self, path):
        payload = project.load(path)
        self.apply_workspace(payload)
        self._project_path = Path(path)
        self.open_module(1, 0)
        self._clean_payload = project.json_safe(self.project_payload())

    def apply_workspace(self, payload):
        self._metadata = payload["metadata"].copy()
        self.update_project_summary()
        self._graphs = payload.get("graphs", {}).copy()
        self.graph_editor.set_graph(project.decode_graph(payload["graph"]))
        self.transport.scenarios = payload.get("scenarios", {}).copy()
        inputs = payload.get("transport", {}).copy()
        analysis = payload.get("analysis", {}).copy()
        current = payload.get("current_analysis", {}).copy()
        simulation = payload.get("microsimulation", {}).copy()
        no_result = {"result": None, "context": None}
        if "microsimulation" not in payload:
            # The old interface kept both workflows in the same form and result panel.
            sim_record = analysis.pop(SETTINGS, {})
            simulation["analysis"] = {SETTINGS: sim_record} if sim_record else {}
            simulation.update(sim_record)
            if (current.get("context") or {}).get("mode") == SETTINGS:
                simulation.update(current)
                current = no_result
            simulation_inputs = (simulation.get("context") or {}).get("inputs", {}).copy()
            if inputs.get("mode") == SETTINGS or inputs.get("demand_mode") == "Intervalos SUMO":
                simulation_inputs.update(inputs)
                inputs.pop("demand", None)
                inputs.pop("demand_mode", None)
                if inputs.get("mode") == SETTINGS:
                    inputs.pop("mode")
            elif "sumo_parameters" in inputs:
                simulation_inputs["sumo_parameters"] = inputs["sumo_parameters"]
            simulation["inputs"] = simulation_inputs
        self.transport.saved = analysis
        self.transport.refresh_scenarios()
        self.refresh_simulation_networks()
        self.transport.set_state(inputs, reset=True)
        self.transport.set_result(**(current or no_result))
        self.microsimulation.set_state(simulation.get("inputs", {}), reset=True)
        self.microsimulation.saved = simulation.get("analysis", {}).copy()
        self.microsimulation.set_result(simulation.get("result"), simulation.get("context"))
        for key, widget in (("labels", self.graph_editor.show_labels), ("weights", self.graph_editor.show_weights),
                            ("arrows", self.graph_editor.show_arrows)):
            widget.setChecked(payload.get("visual", {}).get(key, True))
        self.graph_editor.layout.setCurrentText(payload.get("visual", {}).get("layout", "Circular"))
        self.restore_math_state(payload.get("math", {}))

    def new_project(self):
        if self.confirm_project_change():
            self.apply_workspace(self._initial_payload)
            self._project_path = None
            self._clean_payload = project.json_safe(self.project_payload())
            self.open_module(0)

    def export_matrix_file(self):
        if self.graph_tabs.currentWidget() is self.legacy and self.navigation.currentIndex() == 1:
            self.save_csv()
            return
        if not self.graph_editor.apply_pending():
            return
        filename, _ = QFileDialog.getSaveFileName(self, "Exportar matriz", "matriz.csv", "CSV (*.csv)")
        if filename:
            matrix, _, _ = project.matrix_from_graph(self.graph_editor.graph, self.graph_editor.kind.currentText())
            self._action(lambda: self.write_matrix(filename, matrix))

    @staticmethod
    def write_matrix(path, matrix):
        import csv
        import math
        with open(path, "w", newline="", encoding="utf-8") as file:
            csv.writer(file).writerows([float(x) if math.isfinite(x) else "" for x in row] for row in matrix)

    def export_graph_file(self):
        if not self.graph_editor.apply_pending():
            return
        filename, _ = QFileDialog.getSaveFileName(self, "Exportar red del proyecto", "red.graphml", "GraphML (*.graphml)")
        if filename:
            self._action(lambda: core.save_graphml(filename, self.graph_editor.graph))

    def integrated_report(self):
        if not self.graph_editor.apply_pending():
            return
        details = self.report_details("Informe integral")
        if details is not None:
            title, metadata = details
            def generate():
                matrix, nodes = core.graph_to_matrix(self.graph_editor.graph)
                analyses = {**self.transport.saved, **self.microsimulation.saved}
                result = {name: report_summary(item["result"]) for name, item in analyses.items()}
                for name, scenario in self.transport.scenarios.items():
                    if scenario.get("result"):
                        result[f"Escenario · {name}"] = report_summary(scenario["result"])
                result.update(self._math_results)
                diagrams = []
                seen = [project.encode_graph(self.graph_editor.graph)]
                for record in analyses.values():
                    context = record.get("context") or {}
                    for key in ("original", "graph"):
                        encoded = context.get(key)
                        if encoded is not None and encoded not in seen:
                            seen.append(encoded)
                            graph = project.decode_graph(encoded)
                            weights, labels = core.graph_to_matrix(graph)
                            diagrams.append((graph.name or record.get("mode", key), weights, labels, graph.is_directed()))
                tex = reports.build_latex_report(name=title, category="Proyecto", algorithm="Informe integral",
                    description="Resultados registrados de los análisis del proyecto.", input_help="Matriz de pesos del grafo activo.",
                    matrix=matrix, results=result, row_labels=nodes, column_labels=nodes, parameters=metadata,
                    additional_graphs=diagrams)
                path = reports.write_report(title, tex)
                self.statusBar().showMessage(f"Informe guardado en {path}", 12000)
            self._action(generate)

    def sumo_preferences(self):
        for key, label in (("bin", "Carpeta bin"), ("home", "SUMO_HOME"), ("python", "Intérprete Python para duaIterate.py")):
            initial = self.preferences.value("SUMO/" + key, "")
            value, accepted = QInputDialog.getText(self, "Configuración de SUMO", label, text=initial)
            if accepted:
                self.preferences.setValue("SUMO/" + key, value.strip())

    def toggle_controls(self):
        index = self.navigation.currentIndex()
        splitter = {2: self.transport.splitter, 3: self.microsimulation.splitter}.get(index)
        widget = splitter.widget(0) if splitter else None
        if index == 1:
            widget = self.legacy_controls if self.graph_tabs.currentWidget() is self.legacy else self.graph_editor.tables
        elif index == 2 and self.transport_tabs.currentWidget() is self.legacy:
            widget = self.legacy_controls
        if index == 4:
            widget = self.templates_page.findChild(QSplitter).widget(0)
        if widget:
            widget.setVisible(widget.isHidden())

    def toggle_window(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def set_theme(self, dark):
        self.preferences.setValue("view/theme", "oscuro" if dark else "claro")
        available = set(QFontDatabase.families())
        font_files = Path(__file__).parent / "fonts"
        for path in font_files.glob("*.otf"):
            QFontDatabase.addApplicationFont(str(path))
        available.update(QFontDatabase.families())
        family = next((name for name in ("CMU Serif", "Computer Modern", "Latin Modern Roman", "serif")
                       if name in available), "serif")
        QApplication.instance().setFont(QFont(family, 11))
        bg, panel, fg, outline, accent, action = (
            ("#282828", "#36312d", "#ebdbb2", "#665c54", "#458588", "#8f5297") if dark else
            ("#fbf6e8", "#fffaf0", "#3c3836", "#c9b99c", "#37696a", "#7c4584"))
        self.setStyleSheet(f"""
            QWidget {{ color: {fg}; background: {bg}; }}
            QLineEdit, QComboBox, QSpinBox, QHeaderView::section, QTextBrowser, QPlainTextEdit, QTableWidget {{
                color: {fg}; background: {panel}; border: 1px solid {outline}; padding: 3px;
                selection-background-color: {accent}; selection-color: white;
            }}
            QGroupBox {{ border: 1px solid {outline}; margin-top: 10px; padding-top: 3px; }}
            QGroupBox::title {{ subcontrol-origin: margin; left: 8px; }}
            QPushButton {{ border: 1px solid {outline}; border-radius: 3px; padding: 5px 9px; background: {panel}; }}
            QPushButton:hover, QMenu::item:selected, QTabBar::tab:selected {{ color: white; background: {accent}; }}
            QPushButton[advanced="true"] {{ color: white; background: {action}; }}
            QPushButton:disabled {{ color: {outline}; }}
            QTabBar::tab {{ background: {panel}; padding: 6px 13px; border: 1px solid {outline}; }}
            QTabBar#navigation::tab {{ background: {bg}; color: {fg}; border: 0; padding: 7px 13px; }}
            QTabBar#navigation::tab:selected {{ border-bottom: 3px solid {accent}; font-weight: bold; }}
            QFrame#homeCard {{ background: {panel}; border: 1px solid {outline}; border-radius: 6px; }}
            QFrame#homeCard QLabel {{ background: transparent; }}
            QLabel#brand {{ font-size: 25pt; font-weight: bold; }}
            QLabel#homeLabel {{ font-weight: bold; }}
            QLabel#sectionTitle {{ font-size: 15pt; font-weight: bold; }}
            QLabel#aboutTitle {{ font-size: 19pt; font-weight: bold; }}
        """)
        for link in self.findChildren(QLabel, "webLink"):
            self.set_link_color(link, dark)
        self.graph_editor.plot.repaint_theme(dark)
        for page in (self.transport, self.microsimulation):
            page.network.repaint_theme(dark)
            page.series.repaint_theme(dark)
        self.theory_plot.repaint_theme(dark)
        self.templates_page.plot.repaint_theme(dark)
        if self._result is not None:
            from . import presentation
            self.output.setHtml(presentation.render_result(self.category.currentText(), self.task.currentText(),
                                                           self._result, dark=dark))
        for page in (self.transport, self.microsimulation):
            if page.result is not None:
                page.set_result(page.result, page.context)

    def eventFilter(self, observed, event):
        if event.type() == QEvent.Type.Wheel:
            parent = observed.parentWidget()
            while parent is not None:
                if isinstance(parent, QAbstractScrollArea) and parent.verticalScrollBar().maximum() > 0:
                    bar = parent.verticalScrollBar()
                    position = QPointF(bar.mapFromGlobal(event.globalPosition().toPoint()))
                    vertical = QWheelEvent(position, event.globalPosition(), QPoint(0, event.pixelDelta().y()),
                                           QPoint(0, event.angleDelta().y()), event.buttons(), Qt.KeyboardModifier.NoModifier,
                                           event.phase(), event.inverted())
                    QCoreApplication.sendEvent(bar, vertical)
                    break
                parent = parent.parentWidget()
            event.accept()
            return True
        return super().eventFilter(observed, event)

    def install_scroll_filters(self, root=None):
        from .visuals import Plot
        root = self if root is None else root
        for kind in (QComboBox, QAbstractSpinBox, QTabBar, Plot):
            for control in root.findChildren(kind):
                control.installEventFilter(self)
                if isinstance(control, QComboBox):
                    control.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                    policy = control.sizePolicy()
                    policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
                    control.setSizePolicy(policy)
                    control.setMinimumWidth(75)
                    control.setToolTip(control.toolTip() or control.currentText())
                    if control.count() and control.toolTip() == control.currentText():
                        control.currentTextChanged.connect(control.setToolTip)
                if isinstance(control, QAbstractSpinBox):
                    for editor in control.findChildren(QLineEdit):
                        editor.installEventFilter(self)
        for area in root.findChildren(QAbstractScrollArea):
            area.viewport().installEventFilter(self)

    def export_theory_csv(self):
        if not self._result:
            self.statusBar().showMessage("Ejecute un cálculo para exportar resultados.", 5000)
            return
        tables = collect_tables(self._result)
        choice, accepted = QInputDialog.getItem(self, "Exportar resultados", "Tabla", list(tables), 0, False)
        if accepted:
            file, _ = QFileDialog.getSaveFileName(self, "Exportar resultados", "grafos.csv", "CSV (*.csv)")
            if file:
                self._action(lambda: write_csv(file, tables[choice]))

    def export_theory_plot(self):
        file, _ = QFileDialog.getSaveFileName(self, "Exportar figura", "grafo.png", "Imagen (*.png *.svg)")
        if file:
            self._action(lambda: self.theory_plot.figure.savefig(file, dpi=200))

    def closeEvent(self, event):
        if self.isVisible() and not self.confirm_project_change():
            event.ignore()
        else:
            super().closeEvent(event)

"""Workspace navigation, project files and application preferences."""
from pathlib import Path

from PySide6.QtCore import QEvent, QSettings, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFont, QFontDatabase
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QInputDialog, QLabel, QMessageBox,
                               QStackedWidget, QTabWidget, QVBoxLayout, QWidget, QAbstractSpinBox)

from . import __author__, __version__, core, project, reports
from .graph_editor import GraphEditor
from .transport_ui import TransportPage, collect_tables, report_summary, write_csv

TRANSPORT_CATEGORIES = ("Equilibrio de transporte", "Redes intermodales")


class Workspace:
    def initialize_workspace(self, legacy):
        self._project_path = None
        self._metadata = {"Proyecto": "Proyecto sin título", "Analista": ""}
        self._graphs = {}
        self.preferences = QSettings("GraphNet", "Transport")
        self.legacy = legacy
        self.graph_editor = GraphEditor()
        self.transport = TransportPage(self.graph_editor, self.statusBar().showMessage, self.project_metadata)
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
        self.selector = QComboBox()
        self.selector.addItems(["Inicio y alcance", "Teoría de grafos", "Transporte y tránsito"])
        self.selector.currentIndexChanged.connect(self.change_workspace)
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.addWidget(self.selector, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self._menu()
        self.set_theme(str(self.preferences.value("view/theme", "claro")) == "oscuro")
        self._clean_payload = project.json_safe(self.project_payload())

    def landing(self):
        page = QWidget()
        page.setObjectName("inicio")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(48, 32, 48, 32)
        title = QLabel("GraphNet Transport")
        title.setObjectName("brand")
        layout.addWidget(title)
        version = QLabel(f"Versión {__version__} · {__author__}")
        version.setObjectName("muted")
        layout.addWidget(version)
        paragraphs = (
            ("Inicio y alcance", "Laboratorio de teoría de grafos y análisis de redes de transporte y tránsito."),
            ("Teoría de grafos", "Construya grafos con matrices de adyacencia, incidencia o pesos. "
                                 "Analice estructura, caminos, flujos, circuitos y cadenas de Markov."),
            ("Transporte y tránsito", "Resuelva ejercicios de Wardrop, precio de la anarquía y paradoja de Braess. "
                                     "Compare escenarios, estudie redes viales y ejecute simulaciones con SUMO."),
            ("Alcance de los modelos", "La asignación estática usa costos separables y demanda por par OD. "
                                       "SUMO requiere una red física con geometría y condiciones de operación. "
                                       "Los ejemplos se cargan desde el área de trabajo correspondiente."),
        )
        for head, text in paragraphs:
            heading = QLabel(head)
            heading.setObjectName("section")
            label = QLabel(text)
            label.setWordWrap(True)
            layout.addSpacing(12)
            layout.addWidget(heading)
            layout.addWidget(label)
        layout.addStretch()
        return page

    def _menu(self):
        menus = {
            "Archivo": (("Nuevo proyecto", self.new_project, "Ctrl+N"), ("Abrir…", self.open_project, "Ctrl+O"),
                        ("Guardar", self.save_project, "Ctrl+S"), ("Guardar como…", self.save_as, "Ctrl+Shift+S"),
                        ("Importar CSV…", self.import_matrix_file), ("Importar GraphML…", self.import_graph_file),
                        ("Exportar matriz CSV…", self.export_matrix_file), ("Exportar GraphML…", self.export_graph_file),
                        ("Informe integral .tex…", self.integrated_report), ("Salir", self.close, "Ctrl+Q")),
            "Proyecto": (("Propiedades…", self.properties), ("Gestión de grafos", self.manage_graphs),
                         ("Gestión de escenarios", lambda: self.open_module(2, 0)),
                         ("Configuración del proyecto", lambda: self.open_module(2, 0))),
            "Vista": (("Modo claro", lambda: self.set_theme(False)), ("Modo oscuro", lambda: self.set_theme(True)),
                      ("Mostrar u ocultar controles", self.toggle_controls), ("Ajustar visualización", self.reset_view),
                      ("Maximizar o restaurar ventana", self.toggle_window, "F11")),
            "Herramientas": (("Configuración de SUMO…", self.sumo_preferences),
                             ("Comprobar SUMO", self.open_sumo_check)),
            "Ayuda": (("Link Overleaf", lambda: QDesktopServices.openUrl(QUrl("https://www.overleaf.com/project"))),
                      ("Acerca de", self.about)),
        }
        for title, actions in menus.items():
            menu = self.menuBar().addMenu(title)
            for name, callback, *shortcut in actions:
                action = menu.addAction(name)
                action.triggered.connect(callback)
                if shortcut:
                    action.setShortcut(shortcut[0])

    def change_workspace(self, index):
        self.stack.setCurrentIndex(index)
        if index == 0:
            return
        target = self.graph_tabs if index == 1 else self.transport_tabs
        other = self.transport_tabs if index == 1 else self.graph_tabs
        if target.indexOf(self.legacy) < 0:
            other.removeTab(other.indexOf(self.legacy))
            target.addTab(self.legacy, "Algoritmos" if index == 1 else "Wardrop afín e intermodalidad")
        self.filter_categories(transport=index == 2)

    def open_module(self, index, tab):
        self.selector.setCurrentIndex(index)
        (self.graph_tabs if index == 1 else self.transport_tabs).setCurrentIndex(tab)

    def load_constructor_when_needed(self, index):
        if index == self.graph_tabs.indexOf(self.legacy) and self._mode == "graph" and self._graph is None:
            self.use_constructor_graph()

    def project_metadata(self):
        return self._metadata.copy()

    def manage_graphs(self):
        if not self.graph_editor.apply_pending():
            return
        operations = ("Guardar grafo activo", "Recuperar grafo", "Quitar grafo guardado")
        action, accepted = QInputDialog.getItem(self, "Gestión de grafos", "Operación", operations, 0, False)
        if not accepted:
            return
        if action == operations[0]:
            default = self.graph_editor.graph.graph.get("name", "")
            name, accepted = QInputDialog.getText(self, "Guardar grafo", "Nombre", text=default)
            name = name.strip()
            if accepted and name:
                if name in self._graphs:
                    QMessageBox.information(self, "Gestión de grafos", "Elija un nombre que aún no exista.")
                    return
                payload = project.encode_graph(self.graph_editor.graph)
                payload["attributes"]["name"] = name
                self._graphs[name] = payload
                self.statusBar().showMessage(f"Grafo guardado: {name}", 7000)
        elif self._graphs:
            name, accepted = QInputDialog.getItem(self, "Gestión de grafos", "Grafo", list(self._graphs), 0, False)
            if accepted and action == operations[1]:
                self.graph_editor.set_graph(project.decode_graph(self._graphs[name]))
                self.open_module(1, 0)
            elif accepted:
                del self._graphs[name]

    def properties(self):
        for label in ("Proyecto", "Analista"):
            value, accepted = QInputDialog.getText(self, "Propiedades del proyecto", label, text=self._metadata[label])
            if accepted:
                self._metadata[label] = value.strip()

    def project_payload(self):
        self.graph_editor.rename_graph()
        return {"metadata": self.project_metadata(), "graph": project.encode_graph(self.graph_editor.graph),
                "graphs": self._graphs, "math": self.math_state(), "transport": self.transport.state(),
                "scenarios": self.transport.scenarios, "analysis": self.transport.saved,
                "current_analysis": {"result": self.transport.result, "context": self.transport.context},
                "visual": {"layout": self.graph_editor.layout.currentText(),
                           "labels": self.graph_editor.show_labels.isChecked(), "weights": self.graph_editor.show_weights.isChecked(),
                           "arrows": self.graph_editor.show_arrows.isChecked()}}

    def save_project(self):
        if self._project_path is None:
            return self.save_as()
        return self.write_project(self._project_path)

    def save_as(self):
        name, _ = QFileDialog.getSaveFileName(self, "Guardar proyecto", "proyecto.graph", "GraphNet (*.graph)")
        if name:
            path = Path(name)
            if path.suffix.lower() != ".graph":
                path = path.with_suffix(".graph")
            return self.write_project(path)
        return False

    def write_project(self, path):
        if not self.graph_editor.apply_pending():
            self.open_module(1, 0)
            return False
        try:
            payload = self.project_payload()
            project.save(path, payload)
            self._project_path = Path(path)
            self._clean_payload = project.json_safe(payload)
            self.statusBar().showMessage(f"Proyecto guardado en {path}", 9000)
            return True
        except (OSError, ValueError, TypeError) as exc:
            QMessageBox.critical(self, "Guardar proyecto", str(exc))
            return False

    def confirm_project_change(self):
        if self.transport.worker and self.transport.worker.isRunning():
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
        self._graphs = payload.get("graphs", {}).copy()
        self.graph_editor.set_graph(project.decode_graph(payload["graph"]))
        self.transport.scenarios = payload.get("scenarios", {}).copy()
        self.transport.saved = payload.get("analysis", {}).copy()
        self.transport.refresh_scenarios()
        self.transport.set_state(payload.get("transport", {}))
        self.transport.set_result(**payload.get("current_analysis", {"result": None, "context": None}))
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
            self.selector.setCurrentIndex(0)

    def import_matrix_file(self):
        if self.stack.currentWidget() is self.graph_tabs and self.graph_tabs.currentWidget() is self.legacy:
            self.open_csv()
        else:
            self.open_module(1, 0)
            self.graph_editor.open_csv()

    def import_graph_file(self):
        name, _ = QFileDialog.getOpenFileName(self, "Importar GraphML", "", "GraphML (*.graphml)")
        if name:
            def load():
                self.graph_editor.set_graph(core.load_graphml(name))
                self.open_module(1, 0)
            self._action(load)

    def export_matrix_file(self):
        if self.graph_tabs.currentWidget() is self.legacy and self.selector.currentIndex() == 1:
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
        title, accepted = QInputDialog.getText(self, "Informe integral", "Nombre del informe")
        if accepted:
            def generate():
                matrix, nodes = core.graph_to_matrix(self.graph_editor.graph)
                result = {name: report_summary(item["result"]) for name, item in self.transport.saved.items()}
                for name, scenario in self.transport.scenarios.items():
                    if scenario.get("result"):
                        result[f"Escenario · {name}"] = report_summary(scenario["result"])
                result.update(self._math_results)
                tex = reports.build_latex_report(name=title, category="Proyecto", algorithm="Informe integral",
                    description="Resultados registrados de los análisis del proyecto.", input_help="Matriz de pesos del grafo activo.",
                    matrix=matrix, results=result, row_labels=nodes, column_labels=nodes, parameters=self.project_metadata())
                path = reports.write_report(title, tex)
                self.statusBar().showMessage(f"Informe guardado en {path}", 12000)
            self._action(generate)

    def sumo_preferences(self):
        for key, label in (("bin", "Carpeta bin"), ("home", "SUMO_HOME"), ("python", "Intérprete Python para duaIterate.py")):
            initial = self.preferences.value("SUMO/" + key, "")
            value, accepted = QInputDialog.getText(self, "Configuración de SUMO", label, text=initial)
            if accepted:
                self.preferences.setValue("SUMO/" + key, value.strip())

    def open_sumo_check(self):
        self.open_module(2, 0)
        self.transport.mode.setCurrentText("Microsimulación SUMO")
        self.transport.check_sumo()

    def toggle_controls(self):
        if self.stack.currentIndex() == 1:
            widget = self.legacy_controls if self.graph_tabs.currentWidget() is self.legacy else self.graph_editor.tables
        elif self.stack.currentIndex() == 2:
            widget = self.transport.findChild(QWidget, "transport_controls")
        else:
            return
        if widget:
            widget.setVisible(not widget.isVisible())

    def reset_view(self):
        self.graph_editor.draw()
        self.transport.refresh_network()
        self.transport.refresh_series()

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
            QGroupBox {{ border: 1px solid {outline}; padding: 12px 8px 8px; margin-top: 12px; }}
            QGroupBox::title {{ subcontrol-origin: margin; left: 8px; }}
            QPushButton {{ border: 1px solid {outline}; border-radius: 3px; padding: 5px 9px; background: {panel}; }}
            QPushButton:hover, QMenu::item:selected, QTabBar::tab:selected {{ color: white; background: {accent}; }}
            QPushButton[advanced="true"] {{ color: white; background: {action}; }}
            QPushButton:disabled {{ color: {outline}; }}
            QTabBar::tab {{ background: {panel}; padding: 6px 13px; border: 1px solid {outline}; }}
            QLabel#brand {{ font-size: 34pt; font-weight: bold; }}
            QLabel#section {{ font-size: 16pt; font-weight: bold; }}
        """)
        self.graph_editor.plot.repaint_theme(dark)
        self.transport.network.repaint_theme(dark)
        self.transport.series.repaint_theme(dark)
        self.theory_plot.repaint_theme(dark)
        if self._result is not None:
            from . import presentation
            self.output.setHtml(presentation.render_result(self.category.currentText(), self.task.currentText(),
                                                           self._result, dark=dark))
        if self.transport.result is not None:
            self.transport.set_result(self.transport.result, self.transport.context)

    def eventFilter(self, observed, event):
        if isinstance(observed, (QComboBox, QAbstractSpinBox)) and event.type() == QEvent.Type.Wheel:
            event.ignore()
            return True
        return super().eventFilter(observed, event)

    def install_scroll_filters(self):
        for control in self.findChildren(QComboBox) + self.findChildren(QAbstractSpinBox):
            control.installEventFilter(self)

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

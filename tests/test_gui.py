import json
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
from graphnet_transport.gui import GROUPS, TASKS, MainWindow
from graphnet_transport import reports


def set_algorithm(window, group, algorithm):
    window.category.setCurrentText(group)
    window.task.setCurrentText(algorithm)


def test_categorized_ui_and_calculations(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QMessageBox, "critical", lambda _parent, _title, detail: pytest.fail(str(detail)))
    w = MainWindow()
    try:
        assert len(GROUPS) >= 7
        assert len(TASKS) >= 19
        assert not w.report_button.isEnabled()
        set_algorithm(w, "Caminos mínimos", "Dijkstra")
        assert w.source.isVisible() is False or not w.isVisible()  # window not shown
        assert "costos" in w.data_help.text()
        assert not w._result
        w.load_example()
        w.calculate()
        result = w._result
        assert result["costo"] == 5.0
        assert result["ruta"] == ["1", "3", "4"]
        assert w.report_button.isEnabled()
        assert "Recorrido obtenido" in w.output.toPlainText()
        assert "1" in w.output.toPlainText() and "3" in w.output.toPlainText()
        w.source.setText("2")
        assert not w.report_button.isEnabled()
        w.source.setText("1")
        w.calculate()
        assert w._result["costo"] == 5.0

        set_algorithm(w, "Estructura y matrices", "Conteo de caminos de longitud k")
        assert w.path_length.value() == 2
        assert w.zero_absent.isChecked()
        w.set_matrix([[0,1,1,0],[1,0,1,0],[1,1,0,1],[0,0,1,0]])
        w.directed.setChecked(False)
        w.source.setText("1")
        w.target.setText("4")
        w.calculate()
        assert w._result["total"] == 1
        assert "Longitud" in w.output.toPlainText() or "longitud" in w.output.toPlainText()
        w.counting_kind.setCurrentIndex(1)
        w.path_length.setValue(3)
        w.calculate()
        assert w._result["total"] == 1
        set_algorithm(w, "Caminos mínimos", "Dijkstra")
        w.directed.setChecked(True)
        w.set_matrix([[0,4,2,float('nan')],[float('nan'),0,1,5],
                      [float('nan'),float('nan'),0,3],[float('nan'),float('nan'),float('nan'),0]])
        set_algorithm(w, "Recorridos de grafos", "Análisis euleriano")
        w.calculate()
        assert w._result["euleriano"] is False
        assert "Euler" in w.output.toPlainText() or "euleriano" in w.output.toPlainText().lower()
        set_algorithm(w, "Recorridos de grafos", "Análisis hamiltoniano")
        w.calculate()
        assert w._result["hamiltoniano"] is False

        set_algorithm(w, "Cadenas de Markov", "Valores propios, estacionariedad y evolución")
        assert w.table.rowCount() == 2
        assert w.table.columnCount() == 2
        assert "fila" in w.data_help.text()
        w.load_example()
        w.calculate()
        result = w._result
        assert result["lambda_2"] == pytest.approx(0.7)
        assert result["converges_unique"] is True

        set_algorithm(w, "Optimización combinatoria", "Asignación óptima")
        w.set_matrix([[4,1,3],[2,0,5],[3,2,2]])
        w.columns.setValue(4)
        w.resize_matrix()
        assert w.table.rowCount() == 3
        assert w.table.columnCount() == 4
        w.table.setItem(0, 3, w.table.item(0, 0).clone())
        w.table.setItem(1, 3, w.table.item(1, 0).clone())
        w.table.setItem(2, 3, w.table.item(2, 0).clone())
        w.calculate()
        assert w._result["costo"] == 5.0

        set_algorithm(w, "Equilibrio de transporte", "Equilibrio de Wardrop: rutas paralelas")
        assert w.table.rowCount() == 2
        w.load_example()
        w.calculate()
        result = w._result
        assert sum(result["flujos"]) == pytest.approx(12)
        set_algorithm(w, "Caminos mínimos", "Dijkstra")
        assert w.table.rowCount() == 4
        assert w.table.columnCount() == 4
        w.calculate()
        assert w._result["costo"] == 5.0
    finally:
        w.close()


def test_export_latex_from_gui(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QMessageBox, "critical", lambda _parent, _title, detail: pytest.fail(str(detail)))
    w = MainWindow()
    try:
        set_algorithm(w, "Caminos mínimos", "Dijkstra")
        w.load_example()
        w.calculate()
        assert w.report_button.isEnabled()
        monkeypatch.setattr(QInputDialog, "getText", lambda *args: ("Camino óptimo #1", True))
        monkeypatch.setattr(reports, "default_report_dir", lambda: tmp_path)
        monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
        w.export_latex()
        created = tmp_path / "Camino_optimo_1.tex"
        assert created.exists()
        text = created.read_text(encoding="utf-8")
        assert "GraphNet Transport" in text
        assert "Dijkstra" in text
        assert "Desarrollador:" in text
        assert "Camino óptimo \\#1" in text
        assert "Caminos mínimos" in text
        w.export_latex()
        assert (tmp_path / "Camino_optimo_1_2.tex").exists()
    finally:
        w.close()


def test_workspace_braess_project_roundtrip(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QMessageBox, "critical", lambda _parent, _title, detail: pytest.fail(str(detail)))
    window = MainWindow()
    restored = MainWindow()
    try:
        assert window.navigation.tabText(window.navigation.currentIndex()) == "Inicio y alcance"
        assert window.graph_editor.graph.number_of_edges() == 0
        assert window.table.item(0, 1).text() == ""
        window.open_module(1, 0)
        window.graph_editor.import_matrix("0\t2\n0\t0")
        assert window.graph_editor.graph.number_of_edges("1", "2") == 2
        window.open_module(2, 0)
        window.transport.mode.setCurrentText("Paradoja de Braess")
        window.transport.example()
        context, work = window.transport.plan()
        result = work(lambda _: None, None)
        window.transport.accept_result(result, context)
        assert result["Paradoja"] is True
        assert "Resumen de escenarios" in window.transport.output.toPlainText()
        target = tmp_path / "Proyecto.graph"
        assert window.write_project(target)
        restored.load_workspace(target)
        assert restored.transport.result["Índice de Braess"] == pytest.approx(80 / 65)
        assert len(restored.transport.scenarios) == 1
        assert restored.graph_editor.graph.number_of_edges() == 5
        assert restored.project_payload()["metadata"] == window.project_payload()["metadata"]
    finally:
        window.close()
        restored.close()


def test_small_window_scroll_and_demo_menu(monkeypatch):
    monkeypatch.delenv("GRAPHNET_MANUAL_URL", raising=False)
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        window.resize(800, 480)
        window.show()
        assert window.graph_editor.graph.number_of_edges() == 0
        menus = {action.text(): action.menu() for action in window.menuBar().actions()}
        assert tuple(menus) == ("Archivo", "Proyecto", "Vista", "Ayuda")
        assert [action.text() for action in menus["Archivo"].actions() if ".tex" in action.text()] == [
            "Informe integral .tex…"
        ]
        assert [action.text() for action in menus["Proyecto"].actions()] == ["Cargar caso demostrativo…", "Simular"]
        assert [action.text() for action in menus["Vista"].actions()] == [
            "Modo oscuro", "Modo claro", "Maximizar o restaurar ventana"
        ]
        manual, *_ = menus["Ayuda"].actions()
        assert manual.text() == "Manual" and not manual.isEnabled()

        monkeypatch.setattr(QInputDialog, "getItem", lambda *args: ("Teoría de grafos", True))
        demo, simulate, *_ = menus["Proyecto"].actions()
        demo.trigger()
        assert window.graph_editor.graph.number_of_edges() > 0
        window.open_module(1, 1)
        app.processEvents()
        sidebar = window.legacy_controls
        sidebar.verticalScrollBar().setValue(0)
        assert sidebar.horizontalScrollBar().maximum() == 0
        assert sidebar.verticalScrollBar().maximum() > 0

        for widget, current in ((window.n, window.n.value), (window.task, window.task.currentIndex)):
            before = current()
            position = widget.rect().center()
            event = QWheelEvent(QPointF(position), QPointF(widget.mapToGlobal(position)),
                                QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton,
                                Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
            app.sendEvent(widget, event)
            assert current() == before
            assert sidebar.verticalScrollBar().value() > 0
            sidebar.verticalScrollBar().setValue(0)

        simulate.trigger()
        assert window.navigation.tabText(window.navigation.currentIndex()) == "Microsimulación"
        assert window.transport.mode.findText("Microsimulación SUMO") == -1
        assert not window.microsimulation.demand.toPlainText()
    finally:
        window.hide()
        window.close()


def test_microsimulation_uses_chosen_network_and_restores_legacy_projects(tmp_path, monkeypatch):
    from graphnet_transport import project, sumo_adapter, transport
    from graphnet_transport.transport_ui import SETTINGS, SIMULATION_METHODS

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        original, modified, _ = transport.classic_braess()
        window.graph_editor.set_graph(original)
        window._graphs["Red alternativa"] = project.encode_graph(modified)
        old_project = window.project_payload()
        del old_project["microsimulation"]
        old_project["transport"].update({
            "mode": SETTINGS, "demand_mode": "Intervalos SUMO", "demand": "O,D,0,420,600",
            "sumo_parameters": '{"duration": 600, "interval": 60, "iterations": 3, "marginal": true}',
        })
        saved = tmp_path / "original.graph"
        project.save(saved, old_project)
        window.load_workspace(saved)
        assert window.transport.mode.currentText() != SETTINGS
        assert not window.transport.demand.toPlainText()

        window.open_module(3)
        simulation = window.microsimulation
        assert simulation.simulation_method.currentText() == SIMULATION_METHODS[2]
        assert simulation.demand.toPlainText() == "O,D,0,420,600"
        simulation.network_source.setCurrentText("Grafo · Red alternativa")
        simulation.simulation_method.setCurrentIndex(1)
        monkeypatch.setattr(simulation, "installation", lambda: None)
        monkeypatch.setattr(sumo_adapter, "run", lambda installation, graph, demand, config, folder, **kwargs:
                            (graph.number_of_edges(), demand, config))
        context, run = simulation.plan()
        edges, demand, config = run(None, None)
        assert edges == modified.number_of_edges()
        assert demand == [("O", "D", 0, 420, 600)]
        assert config.iterations == 3 and not config.marginal
        assert context["inputs"]["network_source"] == "Grafo · Red alternativa"

        current = tmp_path / "actual.graph"
        assert window.write_project(current)
        window.load_workspace(current)
        window.open_module(3)
        assert simulation.network_source.currentText() == "Grafo · Red alternativa"
        assert simulation.simulation_method.currentText() == SIMULATION_METHODS[1]
    finally:
        window.close()


def test_project_preparation_accepts_or_discards_imports_and_saves(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QDialog, QFileDialog
    from graphnet_transport.project_setup_ui import ProjectSetupDialog

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    matrix = tmp_path / "red.csv"
    matrix.write_text("0,1\n0,0\n", encoding="utf-8")
    demand = tmp_path / "demanda.csv"
    demand.write_text("1,2,350\n", encoding="utf-8")
    project_file = tmp_path / "estudio.graph"

    def fill_setup(dialog, accepted):
        dialog.name.setText("Corredor escolar")
        dialog.analyst.setText("Analista de prueba")
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(matrix), "CSV"))
        dialog.import_matrix()
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(demand), "CSV"))
        dialog.import_demand(dialog.demand_fields["transport"][2])
        dialog.demand_fields["microsimulation"][0].setCurrentText("Intervalos SUMO")
        dialog.demand_fields["microsimulation"][2].setPlainText("1,2,0,300,180")
        if accepted:
            dialog.accept()
        else:
            dialog.reject()
        return dialog.result()

    try:
        monkeypatch.setattr(ProjectSetupDialog, "exec", lambda dialog: fill_setup(dialog, False))
        window.prepare_project()
        assert window.graph_editor.graph.number_of_edges() == 0
        assert not window.transport.demand.toPlainText()
        assert window.project_metadata()["Proyecto"] == "Proyecto sin título"

        monkeypatch.setattr(ProjectSetupDialog, "exec", lambda dialog: fill_setup(dialog, True))
        window.prepare_project()
        assert window.graph_editor.graph.has_edge("1", "2")
        assert window.transport.read_demand() == {("1", "2"): 350}
        assert window.microsimulation.read_demand() == [("1", "2", 0, 300, 180)]
        assert "Corredor escolar" in window.project_summary.text()

        assert window.write_project(project_file)
        window.load_workspace(project_file)
        assert window.project_metadata() == {"Proyecto": "Corredor escolar", "Analista": "Analista de prueba"}
        assert window.transport.read_demand() == {("1", "2"): 350}
    finally:
        window.close()


def test_help_opens_published_manual_and_contact(monkeypatch):
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QDialog, QPushButton

    app = QApplication.instance() or QApplication([])
    url = "https://example.org/software/manual"
    opened = []
    monkeypatch.setenv("GRAPHNET_MANUAL_URL", url)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda target: opened.append(target.toString()))
    window = MainWindow()

    def check_about(dialog):
        send = next(button for button in dialog.findChildren(QPushButton) if button.text() == "Enviar correo")
        send.click()
        return QDialog.DialogCode.Accepted

    try:
        actions = window.menuBar().actions()[-1].menu().actions()
        assert actions[0].isEnabled()
        actions[0].trigger()
        monkeypatch.setattr(QDialog, "exec", check_about)
        actions[-1].trigger()
        assert opened == [url, "mailto:prof.benitezgh@gmail.com"]
    finally:
        window.close()

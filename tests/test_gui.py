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
        monkeypatch.setattr(w, "report_details", lambda *args: ("Camino óptimo #1", w.project_metadata()))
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
        assert not restored.transport.scenarios
        assert restored.transport.original_network().number_of_edges() == 4
        assert restored.transport.selected_network().number_of_edges() == 5
        assert restored.graph_editor.graph.number_of_edges() == 2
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
        assert [action.text() for action in menus["Proyecto"].actions()] == [
            "Datos del proyecto…", "Gestión de grafos…", "Gestión de escenarios…", "Cargar caso demostrativo…", "Simular"
        ]
        assert [action.text() for action in menus["Vista"].actions()] == [
            "Modo oscuro", "Modo claro", "Mostrar u ocultar controles", "Maximizar o restaurar ventana"
        ]
        manual, *_ = menus["Ayuda"].actions()
        assert manual.text() == "Manual" and not manual.isEnabled()

        monkeypatch.setattr(QInputDialog, "getItem", lambda *args: ("Teoría de grafos", True))
        demo, simulate = menus["Proyecto"].actions()[-2:]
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


def test_template_preview_does_not_modify_project_and_open_braess(monkeypatch):
    from PySide6.QtWidgets import QPushButton
    from graphnet_transport.templates import CATALOG

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        assert not any(button.text() == "Preparar proyecto…" for button in window.stack.widget(0).findChildren(QPushButton))
        home = window.project_payload()
        help_menu = window.menuBar().actions()[-1].menu()
        next(action for action in help_menu.actions() if action.text() == "Plantillas de archivos").trigger()
        assert window.navigation.currentIndex() == 4
        window.templates_page.search.setText("Braess .graph")
        assert window.templates_page.template.key == "braess"
        window.templates_page.copy_content()
        assert app.clipboard().text() == CATALOG["braess"].content
        assert window.project_payload() == home
        window.templates_page.use_selected()
        assert window.navigation.currentIndex() == 2
        assert window.transport.mode.currentText() == "Paradoja de Braess"
        _, solve = window.transport.plan()
        result = solve(lambda message: None, None)
        assert result["Original"]["UE"]["tiempo medio [min]"] == pytest.approx(65)
        assert result["Modificada"]["SO"]["tiempo medio [min]"] == pytest.approx(64.6875)
        assert result["Modificada"]["UE"]["tiempo medio [min]"] == pytest.approx(80)
        assert result["Modificada"]["PoA"] == pytest.approx(80 / 64.6875)
        assert result["Modificada"]["UE"]["verificación"]["mayor error de demanda OD [veh/h]"] < 1e-6

        window.show_templates("adyacencia")
        monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
        window.templates_page.use_selected()
        assert window.graph_editor.graph.number_of_edges() == 5
        assert window.navigation.currentIndex() == 4
    finally:
        window.close()


def test_local_parallel_and_network_editor_workflows(monkeypatch):
    from graphnet_transport import project, transport
    from graphnet_transport.transport_ui import MODES

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    page = window.transport
    try:
        page.input.setCurrentText("Rutas paralelas")
        page.parallel.set_rows([["Norte", "afín", "10", "0.02", "", "", "", ""],
                                ["Sur", "constante", "15", "", "", "", "", ""]])
        page.parallel_demand.setText("400")
        _, solve = page.plan()
        ue = solve(lambda message: None, None)
        page.mode.setCurrentText(MODES[1])
        _, solve = page.plan()
        so = solve(lambda message: None, None)
        assert ue["rutas"][0]["nombre"] == "Norte"
        assert ue["rutas"][0]["flujo [veh/h]"] == pytest.approx(250)
        assert so["rutas"][0]["flujo [veh/h]"] == pytest.approx(125)

        original, modified, _ = transport.classic_braess()
        page.mode.setCurrentText(MODES[3])
        monkeypatch.setattr("graphnet_transport.transport_ui.edit_graph", lambda *args, **kwargs: original)
        page.edit_network(original=True)
        page.copy_original()
        monkeypatch.setattr("graphnet_transport.transport_ui.edit_graph", lambda *args, **kwargs: modified)
        page.edit_network()
        page.demand.setPlainText("O,D,4000")
        _, solve = page.plan()
        assert solve(lambda message: None, None)["Paradoja"] is True
        assert not page.scenarios
        assert project.decode_graph(page.local_original).number_of_edges() == 4
        assert window.graph_editor.graph.number_of_edges() == 0
    finally:
        window.close()


@pytest.mark.parametrize("key,iterations", [("proyecto-sumo", 0), ("asignacion-dinamica", 2)])
def test_sumo_template_runs_through_form(key, iterations, tmp_path, monkeypatch):
    from graphnet_transport.templates import CATALOG

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        window.use_template(CATALOG[key])
        page = window.microsimulation
        installation = page.installation()
        if not {"sumo", "netconvert", "duarouter"} <= set(installation.binaries) or (iterations and not installation.dua_script):
            pytest.skip("SUMO y sus ejecutables no están instalados")
        location = tmp_path / key
        location.mkdir()
        monkeypatch.setattr("graphnet_transport.transport_ui.mkdtemp", lambda **kwargs: str(location))
        page.sumo_parameters.fields["seed"].setText("29")
        context, solve = page.plan()
        assert json.loads(context["inputs"]["sumo_parameters"])["seed"] == 29
        out = solve(lambda message: None, None)
        result = out["corridas"][0]
        assert len(result["asignación dinámica"]) == iterations
        assert result["indicadores de corrida"]["completados"] > 0
    finally:
        window.close()

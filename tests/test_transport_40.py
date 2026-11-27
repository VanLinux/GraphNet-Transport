import math

import networkx as nx
import numpy as np
import pytest

from graphnet_transport import experiments, project, transport


def test_classic_braess_and_scan():
    original, modified, demand = transport.classic_braess()
    comparison = transport.braess(original, modified, demand)
    assert comparison["Paradoja"]
    assert comparison["variación UE [%]"] == pytest.approx(23.0769230769)
    assert comparison["Original"]["UE"]["tiempo medio [min]"] == pytest.approx(65)
    assert comparison["Original"]["SO"]["tiempo medio [min]"] == pytest.approx(65)
    assert comparison["Original"]["PoA"] == pytest.approx(1)
    assert comparison["Modificada"]["UE"]["tiempo medio [min]"] == pytest.approx(80)
    assert comparison["Modificada"]["SO"]["tiempo medio [min]"] == pytest.approx(64.6875)
    assert comparison["Modificada"]["PoA"] == pytest.approx(1.2367149758)
    result = transport.candidate_arcs(original, modified.edge_subgraph([("A", "B", "AB")]), demand)
    assert result["candidatos"][0]["Paradoja"]
    assert original.number_of_edges() == 4

    sweep = experiments.sweep(original, demand, "Factor de demanda", [1], modified=modified)
    assert sweep["rangos muestreados [veh/h]"] == [[4000, 4000]]
    cutoff = experiments.disruption(modified, demand, 5)
    assert len(cutoff["cierres"]) == 5


def test_od_conservation_methods_and_prescribed_shared_route():
    _, graph, _ = transport.classic_braess()
    demand = {("O", "D"): 4000, ("A", "D"): 600, ("O", "A"): 400}
    options = {("O", "D"): [("OA", "AD"), ("OB", "BD"), ("OA", "AB", "BD")]}
    for method in ("Todo o nada", "Incremental", "MSA", "Frank-Wolfe"):
        result = transport.assignment(graph, demand, method=method, prescribed=options)
        for pair, expected in demand.items():
            routes = [r for r in result["rutas"] if (r["origen"], r["destino"]) == pair]
            assert sum(r["flujo [veh/h]"] for r in routes) == pytest.approx(expected)
        for arc in result["arcos"]:
            routes = [r for r in result["rutas"] if arc["arco"] in r["ruta"]]
            assert sum(r["flujo [veh/h]"] for r in routes) == pytest.approx(arc["flujo [veh/h]"])
    with pytest.raises(ValueError, match="desconectado"):
        transport.assignment(graph, {("D", "O"): 10})
    with pytest.raises(ValueError, match="continua"):
        transport.assignment(graph, {("O", "D"): 100}, prescribed={("O", "D"): [("AD",)]})


def test_parallel_analytic_and_unattained_convergence():
    graph = nx.MultiDiGraph()
    graph.add_edge("O", "D", id="A", model="afín", t0=5, slope=2)
    graph.add_edge("O", "D", id="B", model="constante", t0=17)
    result = transport.compare_optima(graph, {("O", "D"): 10},
                                       prescribed={("O", "D"): [("A",), ("B",)]})
    assert result["UE"]["solución analítica afín"]["λ [min eq.]"] == pytest.approx(17)
    assert result["UE"]["arcos"][0]["flujo [veh/h]"] == pytest.approx(6)
    assert result["SO"]["arcos"][0]["flujo [veh/h]"] == pytest.approx(3)
    _, modified, demand = transport.classic_braess()
    result = transport.compare_optima(modified, demand, max_iterations=1, tolerance=1e-12)
    assert result["SO"]["convergencia"] is False
    assert result["PoA"] is None


def test_cost_forms_and_restricted_arithmetic():
    t = transport.link_cost({"model": "personalizada", "expression": "5+0.02*x^2+x/2", "toll": 6}, 60)
    assert t.time(10) == pytest.approx(18)
    assert t.marginal(10) == pytest.approx(27)
    assert t.integral(10) == pytest.approx(110 + 25 + 20/3)
    bpr = transport.link_cost({"model": "bpr", "t0": 10, "capacity": 100, "alpha": .15, "beta": 4})
    assert bpr.time(100) == pytest.approx(11.5)
    assert bpr.marginal(100) == pytest.approx(17.5)
    for expression in ("__import__('os')", "x-1", "x**0.5", "1/(1+x)", "x**33"):
        with pytest.raises(ValueError):
            transport.link_cost({"model": "personalizada", "expression": expression})


def test_matrix_graph_compatibility_and_project_roundtrip(tmp_path):
    graph = project.apply_matrix([[1, 2], [0, 0]], ["A", "B"], True, "Adyacencia")
    graph.graph["name"] = "Práctica"
    graph.nodes["A"].update(name="Estación A", x=.5, y=.4)
    graph["A"]["B"][next(iter(graph["A"]["B"]))].update(weight=0, capacity=350)
    assert graph.number_of_edges("A", "B") == 2
    assert nx.number_of_selfloops(graph) == 1
    incidence, nodes, edges = project.matrix_from_graph(graph, "Incidencia")
    restored = project.apply_matrix(incidence, nodes, True, "Incidencia", graph, edges)
    assert project.encode_graph(restored) == project.encode_graph(graph)
    low, labels, _ = project.matrix_from_graph(restored, "Pesos")
    assert low[0, 1] == 0 and math.isnan(low[1, 0])
    low[1, 0] = 3
    edited = project.apply_matrix(low, labels, True, "Pesos", restored)
    assert edited.number_of_edges("A", "B") == 2 and edited.has_edge("B", "A")
    assert any(d.get("capacity") == 350 for d in edited["A"]["B"].values())
    path = tmp_path / "proyecto.graph"
    project.save(path, {"graph": project.encode_graph(edited), "analysis": {"matriz": [[float("inf")]]}})
    recovered = project.load(path)
    assert project.encode_graph(project.decode_graph(recovered["graph"])) == project.encode_graph(edited)
    assert recovered["analysis"]["matriz"] == [["∞"]]

    undirected = project.apply_matrix([[0, 2], [2, 0]], ["A", "B"], False, "Adyacencia")
    assert not undirected.is_directed() and undirected.number_of_edges() == 2
    with pytest.raises(ValueError, match="simétrica"):
        project.apply_matrix(np.eye(2) + [[0, 1], [0, 0]], ["A", "B"], False, "Adyacencia")

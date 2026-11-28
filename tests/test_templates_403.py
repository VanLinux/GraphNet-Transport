from zipfile import ZipFile

import networkx as nx
import pytest

from graphnet_transport import core, project
from graphnet_transport.network_io import graph_from_file, graph_from_matrix, graph_table, matrix_text
from graphnet_transport.templates import CATALOG, write_bundle
from graphnet_transport.traffic_input import demand_records, parallel_graph


@pytest.mark.parametrize("entry", CATALOG.values(), ids=list(CATALOG))
def test_templates_roundtrip_in_real_readers(entry, tmp_path):
    path = tmp_path / entry.filename
    path.write_text(entry.content, encoding="utf-8")
    if entry.kind == "project":
        payload = project.load(path)
        assert project.loads(project.dumps(payload)) == payload
        assert project.encode_graph(graph_from_file(path)) == payload["graph"]
    elif entry.kind == "graphml":
        assert graph_from_file(path).number_of_edges() == 3
    elif entry.kind == "matrix":
        graph = graph_from_matrix(path.read_text(), entry.destination, nx.MultiDiGraph())
        assert len(graph) == 3 and graph.number_of_edges() == 3
        if entry.key == "pesos":
            assert next(iter(graph["1"]["3"].values()))["weight"] == 0
    elif entry.kind == "nodes":
        assert list(graph_table(path.read_text(), nx.MultiDiGraph(), "nodes")) == ["A", "B", "C"]
    elif entry.kind == "edges":
        nodes = graph_table(CATALOG["nodos"].content, nx.MultiDiGraph(), "nodes")
        assert graph_table(path.read_text(), nodes, "edges").number_of_edges() == 3
    elif entry.kind == "algorithm":
        matrix = matrix_text(path.read_text())
        if entry.destination == "markov":
            assert core.markov_analysis(matrix)["lambda_2"] == pytest.approx(0.7)
        elif entry.destination == "dijkstra":
            graph = core.matrix_to_graph(matrix)
            assert core.shortest_path(graph, "1", "3")["costo"] == 2
        else:
            assert core.assignment(matrix)["costo"] == 3
    elif entry.kind == "demand":
        assert demand_records(path.read_text(), entry.destination, "veh/h")
    elif entry.kind == "parallel":
        graph, demand, prescribed = parallel_graph(path.read_text(), "400", "veh/h")
        assert graph.number_of_edges() == 2
        assert demand[("O", "D")] == 400 and len(prescribed[("O", "D")]) == 2
    else:
        pytest.fail(f"Plantilla sin lector: {entry.key}")


def test_bundle_exact_contents(tmp_path):
    file = tmp_path / "plantillas.zip"
    write_bundle(file)
    with ZipFile(file) as archive:
        assert set(archive.namelist()) == {"LEEME.md", *(entry.archive_path for entry in CATALOG.values())}
        for entry in CATALOG.values():
            assert archive.read(entry.archive_path) == entry.content.encode("utf-8")
            assert entry.filename in archive.read("LEEME.md").decode()


def test_invalid_tables_preserve_graph():
    graph = graph_table("id,name\nA,Origen\nB,Destino\n", nx.MultiDiGraph(), "nodes")
    graph = graph_table("id,from,to,weight\na,A,B,0\n", graph, "edges")
    with pytest.raises(ValueError, match="Fila 2.*inexistente"):
        graph_table("id,from,to,weight\na,A,C,0\n", graph, "edges")
    assert graph.has_edge("A", "B", "a")
    with pytest.raises(ValueError, match="Fila 2, columna 2"):
        matrix_text("0,1\n1,error\n")

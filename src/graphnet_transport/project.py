"""Project persistence and lossless node/edge identities across editing views."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import networkx as nx
import numpy as np

SCHEMA = 1


def graph_edges(graph):
    if graph.is_multigraph():
        yield from graph.edges(keys=True, data=True)
    else:
        for u, v, data in graph.edges(data=True):
            yield u, v, None, data


def next_arc_id(used):
    n = 1
    while f"e{n}" in used:
        n += 1
    return f"e{n}"


def normalize(graph):
    """Accept legacy simple graphs and GraphML multigraph keys."""
    new = nx.MultiDiGraph() if graph.is_directed() else nx.MultiGraph()
    new.graph.update(graph.graph)
    new.add_nodes_from((str(k), data.copy()) for k, data in graph.nodes(data=True))
    used = set()
    for u, v, key, data in graph_edges(graph):
        attr = data.copy()
        identifier = str(attr.get("id", key if key is not None else "")).strip()
        if not identifier or identifier in used:
            identifier = next_arc_id(used)
        attr["id"] = identifier
        new.add_edge(str(u), str(v), key=identifier, **attr)
        used.add(identifier)
    return new


def graph_view(graph):
    """Use simple graphs when their edge endpoints already identify every arc."""
    if any(graph.number_of_edges(u, v) > 1 for u, v in graph.edges()):
        return graph
    return nx.DiGraph(graph) if graph.is_directed() else nx.Graph(graph)


def matrix_from_graph(graph, kind="Pesos"):
    labels = list(graph)
    if kind == "Incidencia":
        edges = list(graph_edges(graph))
        mat = np.zeros((len(labels), len(edges)), dtype=float)
        index = {node: i for i, node in enumerate(labels)}
        for col, (u, v, _, _) in enumerate(edges):
            if u == v:
                mat[index[u], col] = 2
            else:
                mat[index[u], col] = -1 if graph.is_directed() else 1
                mat[index[v], col] = 1
        return mat, labels, [data["id"] for _, _, _, data in edges]
    if kind == "Adyacencia":
        mat = nx.to_numpy_array(graph, nodelist=labels, weight=None)
    else:
        mat = np.full((len(labels), len(labels)), np.nan)
        index = {node: i for i, node in enumerate(labels)}
        for u, v, _, data in graph_edges(graph):
            i, j = index[u], index[v]
            weight = float(data.get("weight", 1))
            current = mat[i, j]
            mat[i, j] = min(current, weight) if math.isfinite(current) else weight
            if not graph.is_directed():
                mat[j, i] = mat[i, j]
    return mat, labels, labels


def apply_matrix(matrix, labels, directed, kind, previous=None, edge_labels=None):
    """Replace topology from a matrix while retaining attributes for surviving arcs."""
    if len(set(labels)) != len(labels) or any(not label.strip() for label in labels):
        raise ValueError("Los identificadores de nodo deben ser únicos.")
    a = np.asarray(matrix, dtype=float)
    if a.ndim != 2 or len(labels) != a.shape[0] or np.any(np.isinf(a)):
        raise ValueError("Revise las dimensiones y los valores de la matriz.")
    old = normalize(previous) if previous is not None else nx.MultiDiGraph()
    graph = nx.MultiDiGraph() if directed else nx.MultiGraph()
    graph.graph.update(old.graph)
    graph.add_nodes_from((label, old.nodes[label].copy() if label in old else {}) for label in labels)
    old_by_id = {data["id"]: (u, v, data) for u, v, _, data in graph_edges(old)}
    used = set(old_by_id)
    assigned = set()

    def add(u, v, weight=None, previous_data=None):
        data = {} if previous_data is None else previous_data.copy()
        if data.get("id") in assigned:
            data.pop("id")
        if "id" not in data:
            data["id"] = next_arc_id(used)
            used.add(data["id"])
        if weight is not None:
            data["weight"] = weight
        data.setdefault("weight", 1.0)
        assigned.add(data["id"])
        graph.add_edge(u, v, key=data["id"], **data)

    if kind == "Incidencia":
        if edge_labels is not None and (len(edge_labels) != a.shape[1] or len(set(edge_labels)) != len(edge_labels)):
            raise ValueError("Cada columna de incidencia requiere un identificador único.")
        for col in range(a.shape[1]):
            vector = np.nan_to_num(a[:, col])
            nodes = np.flatnonzero(vector)
            values = sorted(vector[nodes])
            if values == [2]:
                u = v = labels[nodes[0]]
            elif directed and values == [-1, 1]:
                u, v = labels[int(np.argmin(vector))], labels[int(np.argmax(vector))]
            elif not directed and values == [1, 1]:
                u, v = (labels[i] for i in nodes)
            else:
                raise ValueError(f"Columna {col + 1}: use -1/+1, 1/1 o un 2 para un lazo.")
            identifier = edge_labels[col] if edge_labels is not None else None
            previous_data = old_by_id[identifier][2] if identifier in old_by_id else None
            add(u, v, previous_data=previous_data)
        return graph

    if a.shape[0] != a.shape[1] or kind not in ("Adyacencia", "Pesos"):
        raise ValueError("La adyacencia y los pesos requieren matrices cuadradas.")
    if kind == "Adyacencia":
        a = np.nan_to_num(a)
        if np.any((a < 0) | (a > 1000) | (a != np.floor(a))) or a.sum() > 50_000 * (2 if not directed else 1):
            raise ValueError("Use hasta 1000 arcos por celda y hasta 50 000 en la red.")
    if not directed and not np.allclose(a, a.T, equal_nan=True):
        raise ValueError("Un grafo no dirigido requiere una matriz simétrica.")
    for i, u in enumerate(labels):
        for j in range(0 if directed else i, len(labels)):
            v = labels[j]
            value = a[i, j]
            if not math.isfinite(value):
                continue
            previous_arcs = list((old.get_edge_data(u, v) or {}).values())
            if old.is_directed() != directed and not directed and u != v:
                previous_arcs += list((old.get_edge_data(v, u) or {}).values())
            if kind == "Adyacencia":
                for k in range(int(value)):
                    prior = previous_arcs[k] if k < len(previous_arcs) else None
                    add(u, v, previous_data=prior)
            else:
                lowest = min(previous_arcs, key=lambda d: float(d.get("weight", 1)), default=None)
                for prior in previous_arcs or [None]:
                    add(u, v, float(value) if prior is lowest else None, previous_data=prior)
    return graph


def encode_graph(graph):
    graph = normalize(graph)
    return {
        "directed": graph.is_directed(), "attributes": graph.graph,
        "nodes": [{"id": k, "attributes": d} for k, d in graph.nodes(data=True)],
        "edges": [{"from": u, "to": v, "attributes": d} for u, v, _, d in graph_edges(graph)],
    }


def decode_graph(payload):
    if type(payload["directed"]) is not bool:
        raise ValueError("El tipo de grafo es inválido.")
    graph = nx.MultiDiGraph() if payload["directed"] else nx.MultiGraph()
    graph.graph.update(payload["attributes"])
    for node in payload["nodes"]:
        key = node["id"]
        if not isinstance(key, str) or not key.strip() or key in graph:
            raise ValueError("Los identificadores de nodos deben ser únicos y no vacíos.")
        graph.add_node(key, **node["attributes"])
    ids = set()
    for edge in payload["edges"]:
        u, v = edge["from"], edge["to"]
        data = edge["attributes"]
        key = data["id"]
        if u not in graph or v not in graph or not isinstance(key, str) or not key.strip() or key in ids:
            raise ValueError("Arco inválido en el proyecto.")
        graph.add_edge(u, v, key=key, **data)
        ids.add(key)
    return graph


def json_safe(value):
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return "∞" if value > 0 else "-∞" if value < 0 else None
    return value


def dumps(payload):
    return json.dumps(json_safe({"format": "GraphNet Transport", "schema": SCHEMA, **payload}),
                      allow_nan=False, ensure_ascii=False, indent=2) + "\n"


def save(path, payload):
    path = Path(path)
    document = dumps(payload)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            output.write(document)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def load(path):
    return loads(Path(path).read_text(encoding="utf-8-sig"))


def loads(text):
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Proyecto .graph inválido en la línea {exc.lineno}, columna {exc.colno}.") from exc
    try:
        return _validate_document(document)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("Proyecto .graph incompleto. Consulta la plantilla del formato nativo.") from exc


def _validate_document(document):
    if not isinstance(document, dict) or document.get("format") != "GraphNet Transport" or document.get("schema") != SCHEMA:
        raise ValueError("El archivo no contiene un proyecto GraphNet compatible.")
    decode_graph(document["graph"])
    if not isinstance(document.get("metadata", {}), dict):
        raise ValueError("Los datos administrativos del proyecto deben ser un objeto.")
    transport = document.get("transport", {})
    simulation = document.get("microsimulation", {}).get("inputs", {})
    for inputs in (transport, simulation):
        for field in ("local_graph", "local_original"):
            if inputs.get(field) is not None:
                decode_graph(inputs[field])
    for graph in document.get("graphs", {}).values():
        decode_graph(graph)
    for scenario in document.get("scenarios", {}).values():
        decode_graph(scenario["graph"])
    return document

"""Import/export of network attributes without changing the project schema."""
from pathlib import Path

import networkx as nx
import numpy as np

from . import project
from .csv_io import csv_text, number, rows_from_text

EDGE_FIELDS = (
    ("id", "ID"), ("from", "Origen"), ("to", "Destino"), ("name", "Nombre"), ("weight", "Peso"),
    ("model", "Función"), ("t0", "t₀ [min]"), ("slope", "Pendiente"), ("capacity", "Capacidad [veh/h]"),
    ("alpha", "α"), ("beta", "β"), ("expression", "Función en x"), ("money", "Costo monetario"),
    ("toll", "Peaje"), ("length_m", "Long. [m]"), ("speed_kmh", "Vel. libre [km/h]"),
    ("lanes", "Carriles"), ("priority", "Prioridad"), ("mode", "Modo"), ("transfer", "Transbordo"),
)
NODE_FIELDS = (("id", "ID"), ("name", "Nombre"), ("x_m", "x [m]"), ("y_m", "y [m]"), ("junction", "Tipo SUMO"))
TEXT_FIELDS = {"id", "from", "to", "name", "model", "expression", "mode", "junction", "transfer"}


def attribute_value(field, value, location):
    if field in TEXT_FIELDS:
        return value
    result = number(value, f"{location}, campo {field}")
    if not np.isfinite(result):
        raise ValueError(f"{location}, campo {field}: el valor debe ser finito.")
    return result


def matrix_text(text, delimiter=None):
    rows = rows_from_text(text, delimiter, keep_empty=True)
    if not rows:
        raise ValueError("Pegue o importe una matriz con datos.")
    width = len(rows[0])
    for i, row in enumerate(rows, 1):
        if len(row) != width:
            raise ValueError(f"Fila {i}: se esperaban {width} columnas y hay {len(row)}.")
    return [[number(v, f"Fila {i}, columna {j}") if v else np.nan for j, v in enumerate(row, 1)]
            for i, row in enumerate(rows, 1)]


def graph_from_matrix(text, kind, previous):
    rows = matrix_text(text)
    if max(len(rows), len(rows[0])) > 500:
        raise ValueError("La interfaz admite hasta 500 filas y columnas.")
    labels = list(previous)[:len(rows)]
    index = 1
    while len(labels) < len(rows):
        if str(index) not in labels:
            labels.append(str(index))
        index += 1
    return project.apply_matrix(rows, labels, previous.is_directed(), kind, previous)


def graph_from_file(path):
    """Extract the active graph from .graph or import a GraphML graph."""
    path = Path(path)
    if path.suffix.lower() == ".graph":
        return project.decode_graph(project.load(path)["graph"])
    if path.suffix.lower() == ".graphml":
        graph = project.normalize(nx.read_graphml(path))
        graph.graph.setdefault("name", path.stem)
        return graph
    raise ValueError("Seleccione una red .graph o .graphml.")


def graph_table(text, graph, kind):
    rows = rows_from_text(text)
    fields = dict(NODE_FIELDS if kind == "nodes" else EDGE_FIELDS)
    required = {"id"} if kind == "nodes" else {"id", "from", "to"}
    if not rows or len(rows[0]) != len(set(rows[0])) or not required <= set(rows[0]) <= fields.keys():
        raise ValueError(f"Encabezados requeridos: {', '.join(sorted(required))}. Campos válidos: {', '.join(fields)}.")
    headers, *records = rows
    if not records:
        raise ValueError("La tabla no contiene registros.")
    if len(records) > (500 if kind == "nodes" else 50_000):
        raise ValueError("La tabla supera el límite de 500 nodos o 50 000 arcos.")
    updated = project.normalize(graph)
    existing = ({k: dict(data) for k, data in updated.nodes(data=True)} if kind == "nodes" else
                {key: dict(data) for _, _, key, data in project.graph_edges(updated)})
    if kind == "edges":
        updated.remove_edges_from(list(updated.edges(keys=True)))
    identifiers = set()
    for i, row in enumerate(records, 2):
        if len(row) != len(headers):
            raise ValueError(f"Fila {i}: se esperaban {len(headers)} columnas.")
        values = dict(zip(headers, row))
        key = values.pop("id")
        if not key or key in identifiers:
            raise ValueError(f"Fila {i}: el identificador «{key}» está vacío o duplicado.")
        identifiers.add(key)
        attrs = existing.get(key, {})
        if kind == "edges":
            u, v = values.pop("from"), values.pop("to")
            if u not in updated or v not in updated:
                raise ValueError(f"Fila {i}: origen «{u}» o destino «{v}» inexistente. Carga primero los nodos.")
        for field, value in values.items():
            if value:
                attrs[field] = attribute_value(field, value, f"Fila {i}")
            else:
                attrs.pop(field, None)
        if kind == "nodes":
            updated.add_node(key, **attrs)
        else:
            attrs["id"] = key
            updated.add_edge(u, v, key=key, **attrs)
    if updated.number_of_nodes() > 500:
        raise ValueError("La red supera el límite de 500 nodos.")
    return updated


def graph_table_csv(graph, kind):
    fields = dict(NODE_FIELDS if kind == "nodes" else EDGE_FIELDS)
    if kind == "nodes":
        records = [dict(data, id=key) for key, data in graph.nodes(data=True)]
    else:
        records = [dict(data, **{"from": u, "to": v}) for u, v, _, data in project.graph_edges(project.normalize(graph))]
    return csv_text([list(fields), *[[row.get(field, "") for field in fields] for row in records]])

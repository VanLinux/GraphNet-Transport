"""Read user-entered demand and parallel-route cost functions."""
import math

import networkx as nx

from . import transport
from .csv_io import csv_text, number, rows_from_text

OD_HEADERS = {
    "Lista OD": ("Origen", "Destino", "Demanda"),
    "Matriz OD con encabezados": ("Origen/Destino", "Destino 1", "Destino 2"),
    "Intervalos SUMO": ("Origen", "Destino", "Inicio [s]", "Fin [s]", "Demanda"),
}
PARALLEL_FIELDS = ("ruta", "modelo", "t0", "pendiente", "capacidad", "alfa", "beta", "expresion")
PARALLEL_HEADERS = ("Ruta", "Modelo", "t₀ [min]", "Pendiente", "Capacidad [veh/h]", "α", "β", "Expresión")


def fixed_rows(text, width):
    rows = rows_from_text(text)
    for i, row in enumerate(rows, 1):
        if len(row) != width:
            raise ValueError(f"Fila {i}: se esperan {width} columnas; se encontraron {len(row)}.")
    return rows


def demand_records(text, mode, units):
    unit_factor = 60 if units == "veh/min" else 1
    if mode == "Matriz OD con encabezados":
        rows = rows_from_text(text)
        if not rows:
            return {}
        if len(rows) < 2 or len(rows[0]) < 2:
            raise ValueError("La matriz OD requiere una fila de destinos y una columna de orígenes.")
        destinations = rows[0][1:]
        origins = [row[0] for row in rows[1:]]
        if any(not key for key in origins + destinations) or len(set(origins)) != len(origins) or len(set(destinations)) != len(destinations):
            raise ValueError("Los encabezados OD deben contener identificadores no vacíos y únicos por eje.")
        records = []
        for i, row in enumerate(rows[1:], 2):
            if len(row) != len(rows[0]):
                raise ValueError(f"Fila {i}: hay una columna de más o de menos en la matriz OD.")
            records.extend((i, row[0], v, q) for v, q in zip(destinations, row[1:]) if q)
    elif mode == "Intervalos SUMO":
        result = []
        for i, (u, v, a, b, q) in enumerate(fixed_rows(text, 5), 1):
            quantity = transport.finite(number(q, f"Fila {i}, demanda") * unit_factor, f"Demanda de la fila {i}")
            start, end = number(a, f"Fila {i}, inicio"), number(b, f"Fila {i}, fin")
            if not u or not v or not 0 <= start < end or not math.isfinite(end):
                raise ValueError(f"Fila {i}: indica origen, destino y un intervalo finito con 0 ≤ inicio < fin.")
            result.append((u, v, start, end, quantity))
        return result
    else:
        records = [(i, *row) for i, row in enumerate(fixed_rows(text, 3), 1)]
    result = {}
    for i, u, v, q in records:
        if not u or not v:
            raise ValueError(f"Fila {i}: indica el origen y el destino.")
        quantity = transport.finite(number(q, f"Fila {i}, demanda") * unit_factor, f"Demanda de la fila {i}")
        result[u, v] = result.get((u, v), 0) + quantity
    return result


def parallel_rows(text):
    rows = rows_from_text(text)
    if rows and rows[0][0].lower() == "ruta":
        if tuple(cell.lower() for cell in rows.pop(0)) != PARALLEL_FIELDS:
            raise ValueError("Encabezado Wardrop esperado: " + ", ".join(PARALLEL_FIELDS))
    elif len(rows) == 2 and len(rows[0]) == len(rows[1]):
        # 4.0.2 persisted the two rows t₀ and slope without headers.
        try:
            for row in rows:
                for cell in row:
                    number(cell)
        except ValueError:
            pass
        else:
            rows = [[f"R{i}", "afín", a, b] for i, (a, b) in enumerate(zip(*rows), 1)]
    if any(len(row) < 3 or len(row) > len(PARALLEL_FIELDS) for row in rows):
        raise ValueError("Cada ruta necesita nombre, modelo y sus parámetros. Consulta la plantilla Wardrop.")
    return [row + [""] * (len(PARALLEL_FIELDS) - len(row)) for row in rows]


def parallel_csv(rows):
    return csv_text([PARALLEL_FIELDS, *rows])


def parallel_graph(text, demand, units):
    rows = parallel_rows(text)
    if not rows:
        raise ValueError("Introduce por lo menos una ruta con su función de costo.")
    graph = nx.MultiDiGraph(name="Rutas paralelas")
    prescribed = []
    seen = set()
    for i, (name, model, free, slope, capacity, alpha, beta, expression) in enumerate(rows, 1):
        if not name or name in seen:
            raise ValueError(f"Ruta de la fila {i}: el nombre está vacío o duplicado.")
        seen.add(name)
        model = (model or "afín").lower()
        if model != "personalizada" and not free:
            raise ValueError(f"Ruta {name}: indica el tiempo libre t₀ en minutos.")
        numeric = {"t0": free, "slope": slope, "capacity": capacity, "alpha": alpha, "beta": beta}
        attributes = {key: number(value, f"Ruta {name}, {key}") for key, value in numeric.items() if value}
        attributes.update(model=model, expression=expression)
        try:
            transport.link_cost(attributes)
        except ValueError as exc:
            raise ValueError(f"Ruta {name}: {exc}") from exc
        key = f"R{i}"
        graph.add_edge("O", "D", key=key, id=key, name=name, weight=attributes.get("t0", 0), **attributes)
        prescribed.append((key,))
    volume = transport.finite(number(demand, "Demanda total") * (60 if units == "veh/min" else 1), "Demanda total")
    return graph, {("O", "D"): volume}, {("O", "D"): prescribed}

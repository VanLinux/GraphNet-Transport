"""Sensitivity and disruption studies based on the static assignment solver."""
from itertools import islice
import math

import networkx as nx

from . import project, transport

DIMENSIONS = {"Capacidad [veh/h]": "capacity", "Tiempo libre [min]": "t0", "Velocidad [km/h]": "speed_kmh",
              "Alfa BPR": "alpha", "Beta BPR": "beta", "Costo monetario": "money", "Peaje": "toll",
              "Carriles": "lanes", "Función personalizada": "expression"}


def sweep(graph, demand, dimension, values, *, arc="", modified=None, log=lambda _: None, cancelled=None, **settings):
    if dimension != "Factor de demanda" and dimension not in DIMENSIONS:
        raise ValueError("Seleccione una dimensión de sensibilidad válida.")
    rows = []
    for value in values:
        if cancelled and cancelled.is_set():
            raise InterruptedError("Análisis cancelado.")
        if dimension == "Factor de demanda":
            factor = transport.finite(value, "Factor de demanda", 1e-12)
            scenario_demand = {key: q * factor for key, q in demand.items()}
            case = graph
        else:
            field = DIMENSIONS[dimension]
            case = graph.copy()
            match = next((d for _, _, _, d in project.graph_edges(case) if d["id"] == arc), None)
            if match is None:
                raise ValueError(f"Arco desconocido: {arc}.")
            match[field] = str(value) if field == "expression" else transport.finite(value, dimension)
            if field == "expression":
                match["model"] = "personalizada"
            if field == "speed_kmh":
                if not match.get("length_m") or float(value) <= 0:
                    raise ValueError("Se necesita una longitud física y una velocidad positiva para obtener t₀.")
                match["t0"] = 0.06 * float(match["length_m"]) / float(value)
            scenario_demand = demand
        log(f"{dimension} = {value}")
        if modified is not None:
            result = transport.braess(case, modified, scenario_demand, cancelled=cancelled, **settings)
            rows.append({dimension: value, "demanda [veh/h]": sum(scenario_demand.values()),
                         "UE original [min eq.]": result["Original"]["UE"]["costo medio [min eq.]"],
                         "UE modificado [min eq.]": result["Modificada"]["UE"]["costo medio [min eq.]"],
                         "Índice de Braess": result["Índice de Braess"], "Paradoja": result["Paradoja"]})
        else:
            result = transport.compare_optima(case, scenario_demand, cancelled=cancelled, **settings)
            rows.append({dimension: value, "demanda [veh/h]": sum(scenario_demand.values()),
                         "UE [min eq.]": result["UE"]["costo medio [min eq.]"],
                         "SO [min eq.]": result["SO"]["costo medio [min eq.]"],
                         "costo total UE [veh·min eq./h]": result["UE"]["costo total [veh·min eq./h]"],
                         "PoA": result["PoA"]})
    intervals = []
    for row in sorted(rows, key=lambda row: row["demanda [veh/h]"]) if modified is not None else ():
        if row["Paradoja"] is True:
            if not intervals or intervals[-1] is None:
                intervals.append([row["demanda [veh/h]"], row["demanda [veh/h]"]])
            else:
                intervals[-1][-1] = row["demanda [veh/h]"]
        elif intervals and intervals[-1] is not None:
            intervals.append(None)
    note = ("La sensibilidad de carriles conserva la capacidad estática indicada. Cambie capacidad para representar su efecto."
            if dimension == "Carriles" else
            "Los rangos de Braess agrupan niveles consecutivos de la muestra." if modified is not None else
            "Los resultados corresponden a los puntos evaluados.")
    return {"dimensión": dimension, "sensibilidad": rows, "rangos muestreados [veh/h]": [i for i in intervals if i], "nota": note}


def disruption(graph, demand, limit, *, log=lambda _: None, cancelled=None, **settings):
    if not graph.is_directed():
        raise ValueError("El cierre de arcos con demanda OD requiere una red dirigida.")
    baseline = transport.assignment(graph, demand, cancelled=cancelled, **settings)
    total = sum(demand.values())
    edges = list(project.graph_edges(graph))
    rows = []
    for u, v, key, attr in islice(edges, limit):
        if cancelled and cancelled.is_set():
            raise InterruptedError("Análisis cancelado.")
        case = graph.copy()
        case.remove_edge(u, v, key)
        connected = {pair: flow for pair, flow in demand.items() if flow > 0 and nx.has_path(case, *pair)}
        volume = sum(connected.values())
        log(f"Cierre del arco {attr['id']}")
        solved = transport.assignment(case, connected, cancelled=cancelled, **settings) if connected else None
        cost = solved["costo medio [min eq.]"] if solved else None
        increase = (cost - baseline["costo medio [min eq.]"]) if (
            math.isclose(volume, total) and baseline["convergencia"] and solved and solved["convergencia"]) else None
        rows.append({"arco cerrado": attr["id"], "demanda conectada [veh/h]": volume,
                     "demanda sin acceso [veh/h]": total - volume, "costo medio restante [min eq.]": cost,
                     "aumento UE [min eq.]": increase, "redundancia OD [%]": 100 * volume / total,
                     "componentes fuertes": nx.number_strongly_connected_components(case)})
    ranked = sorted(rows, key=lambda r: (r["demanda sin acceso [veh/h]"], r["aumento UE [min eq.]"] or 0), reverse=True)
    return {"referencia": baseline, "cierres": ranked,
            "criterio de criticidad": "Primero demanda sin acceso y luego incremento del costo UE.",
            "arcos existentes": len(edges),
            "arcos evaluados": len(rows), "nota": "Cada escenario representa el cierre individual de un arco."}

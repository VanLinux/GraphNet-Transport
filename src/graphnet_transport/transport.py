"""Static traffic assignment on separable, directed links with explicit route flows."""
from __future__ import annotations

import ast
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations, islice
import math
from time import perf_counter

import networkx as nx
import numpy as np

from . import core
from scipy.optimize import brentq


def finite(value, label, minimum=0):
    number = float(value)
    if not math.isfinite(number) or number < minimum:
        raise ValueError(f"{label} debe ser finito y mayor o igual a {minimum}.")
    return number


@dataclass(frozen=True)
class Cost:
    """A nonnegative sum of powers; positive exponents are at least one."""
    terms: tuple[tuple[float, float], ...]

    def time(self, flow):
        return sum(a * flow**n for a, n in self.terms)

    def integral(self, flow):
        return sum(a * flow**(n + 1) / (n + 1) for a, n in self.terms)

    def marginal(self, flow):
        return sum(a * (n + 1) * flow**n for a, n in self.terms)


def _positive_powers(expression):
    """Accept arithmetic on constants and monomials in x without evaluating Python."""
    if len(expression) > 250:
        raise ValueError("Máximo de 250 caracteres para una función personalizada.")
    root = ast.parse(expression.replace("^", "**"), mode="eval")

    def visit(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return {0: finite(node.value, "Coeficiente")}
        if isinstance(node, ast.Name) and node.id == "x":
            return {1: 1.0}
        if isinstance(node, ast.BinOp):
            left, right = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Add):
                return {n: left.get(n, 0) + right.get(n, 0) for n in left.keys() | right.keys()}
            if isinstance(node.op, ast.Mult):
                result = defaultdict(float)
                for n, a in left.items():
                    for m, b in right.items():
                        result[n + m] += a * b
                return dict(result)
            if isinstance(node.op, ast.Div) and set(right) == {0} and right[0] > 0:
                return {n: a / right[0] for n, a in left.items()}
            if isinstance(node.op, ast.Pow) and len(left) == 1 and set(right) == {0}:
                (n, a), = left.items()
                exponent = right[0]
                if exponent <= 32:
                    return {n * exponent: a**exponent}
        raise ValueError("Use sumas, productos y potencias de x con coeficientes no negativos.")

    result = visit(root.body)
    if any(n != 0 and not 1 <= n <= 32 for n in result):
        raise ValueError("Los exponentes deben ser cero o estar entre 1 y 32.")
    return tuple((finite(a, "Coeficiente"), n) for n, a in sorted(result.items()))


def link_cost(data, value_of_time=0):
    model = str(data.get("model", "constante")).lower()
    if model == "personalizada":
        try:
            terms = _positive_powers(str(data.get("expression", "")))
        except (SyntaxError, OverflowError) as exc:
            raise ValueError("Función personalizada inválida.") from exc
    else:
        free = finite(data.get("t0", data.get("weight", 1)), "Tiempo libre")
        terms = [(free, 0)]
        if model in {"afín", "afin", "potencial"}:
            power = finite(data.get("beta", 1), "Exponente", 1) if model == "potencial" else 1
            terms.append((finite(data.get("slope", 0), "Pendiente"), power))
        elif model == "bpr":
            capacity = finite(data.get("capacity", 0), "Capacidad")
            if capacity == 0:
                raise ValueError("La función BPR requiere capacidad positiva.")
            power = finite(data.get("beta", 4), "Exponente BPR", 1)
            terms.append((free * finite(data.get("alpha", 0.15), "Alfa") / capacity**power, power))
        elif model != "constante":
            raise ValueError(f"Función de costo desconocida: {model}")
    money = sum(finite(data.get(k, 0), k) for k in ("money", "toll"))
    if money and value_of_time <= 0:
        raise ValueError("Ingrese un valor del tiempo positivo para convertir cargos monetarios.")
    if money:
        terms = (*terms, (60 * money / value_of_time, 0))
    return Cost(tuple(terms))


def assignment(graph, demand, *, objective="UE", method="Frank-Wolfe", tolerance=1e-8,
               max_iterations=500, criterion="relative", increments=10, value_of_time=0,
               prescribed=None, cancelled=None):
    """demand maps node pairs to veh/h; prescribed maps pairs to allowed edge-ID paths."""
    if not graph.is_directed():
        raise ValueError("La asignación requiere arcos dirigidos. Modele ambos sentidos por separado.")
    if objective not in ("UE", "SO") or method not in ("Todo o nada", "Incremental", "MSA", "Frank-Wolfe"):
        raise ValueError("Seleccione un objetivo y método de asignación válidos.")
    if (criterion not in ("relative", "absolute") or not 0 < tolerance < 1
            or max_iterations < 1 or increments < 1):
        raise ValueError("Parámetros de convergencia inválidos. La tolerancia debe estar entre 0 y 1.")
    value_of_time = finite(value_of_time, "Valor del tiempo")
    start = perf_counter()
    graph = nx.MultiDiGraph(graph)
    links = {}
    for u, v, key, data in graph.edges(keys=True, data=True):
        identifier = str(data.get("id", key))
        if identifier in links:
            raise ValueError("Los identificadores de los arcos deben ser únicos en la red.")
        links[identifier] = (u, v, data)
    od = {}
    for (u, v), raw in demand.items():
        quantity = finite(raw, "Demanda")
        if quantity and (u == v or u not in graph or v not in graph):
            raise ValueError(f"Par OD inválido: {u} → {v}.")
        if quantity:
            od[u, v] = quantity
    if not od:
        raise ValueError("Introduzca al menos un par OD con demanda positiva.")
    if not links:
        raise ValueError("La red necesita arcos para asignar la demanda.")
    identifiers = list(links)
    index = {key: i for i, key in enumerate(identifiers)}
    costs = [link_cost(data, value_of_time) for _, _, data in links.values()]
    operational_costs = [link_cost({**data, "money": 0, "toll": 0}) for _, _, data in links.values()]
    choices = {}
    for (u, v), options in (prescribed or {}).items():
        if (u, v) not in od:
            continue
        choices[u, v] = []
        for option in options:
            route = tuple(option)
            stops = [u]
            for key in route:
                if key not in links or links[key][0] != stops[-1]:
                    raise ValueError(f"La ruta {route} no es continua a partir de {u}.")
                stops.append(links[key][1])
            if stops[-1] != v or len(set(stops)) != len(stops):
                raise ValueError(f"La ruta {route} debe ser un camino simple de {u} a {v}.")
            if route not in choices[u, v]:
                choices[u, v].append(route)
        if not choices[u, v]:
            raise ValueError(f"El par {u} → {v} necesita al menos una ruta.")

    def weights(flow, marginal=False):
        values = np.array([cost.marginal(x) if marginal else cost.time(x) for cost, x in zip(costs, flow)])
        if not np.all(np.isfinite(values)):
            raise ValueError("Los costos exceden la precisión numérica. Revise los datos y sus unidades.")
        return values

    def load(weight):
        simple = nx.DiGraph()
        simple.add_nodes_from(graph)
        for key, (u, v, _) in links.items():
            price = weight[index[key]]
            if not simple.has_edge(u, v) or price < simple[u][v]["weight"]:
                simple.add_edge(u, v, weight=price, identifier=key)
        trees, paths = {}, {}
        loaded = np.zeros(len(links))
        for (u, v), volume in od.items():
            if (u, v) in choices:
                route = min(choices[u, v], key=lambda r: sum(weight[index[key]] for key in r))
            else:
                if u not in trees:
                    trees[u] = nx.single_source_dijkstra_path(simple, u, weight="weight")
                if v not in trees[u]:
                    raise ValueError(f"El par OD {u} → {v} está desconectado.")
                nodes = trees[u][v]
                route = tuple(simple[a][b]["identifier"] for a, b in zip(nodes, nodes[1:]))
            paths[u, v, route] = volume
            for key in route:
                loaded[index[key]] += volume
        return loaded, paths

    def blend(target, fraction):
        for route in routes:
            routes[route] *= 1 - fraction
        for route, quantity in target.items():
            routes[route] = routes.get(route, 0) + fraction * quantity

    marginal = objective == "SO"
    flow = np.zeros(len(links))
    routes = {}
    history = []

    def step_info(iteration, gradient, target):
        total = float(flow @ weights(flow))
        absolute = max(0.0, float((flow - target) @ gradient))
        scale = float(flow @ gradient)
        relative = absolute / scale if scale else 0.0
        minimized = total if marginal else sum(cost.integral(x) for cost, x in zip(costs, flow))
        history.append({"iteración": iteration, "brecha relativa": relative, "brecha absoluta": absolute,
                        "objetivo": float(minimized), "costo total": total, "flujos": flow.tolist(),
                        "costos": weights(flow).tolist()})
        return relative if criterion == "relative" else absolute

    analytic = None
    if method in ("Frank-Wolfe", "MSA") and len(od) == len(choices) == 1:
        pair, options = next(iter(choices.items()))
        if all(len(route) == 1 for route in options):
            selected = [costs[index[route[0]]] for route in options]
            if all(all(exponent in (0, 1) for _, exponent in cost.terms) for cost in selected):
                free = [cost.time(0) for cost in selected]
                slopes = [sum(a for a, exponent in cost.terms if exponent == 1) for cost in selected]
                effective = [2 * b if marginal else b for b in slopes]
                solved = core.wardrop_parallel(free, effective, od[pair])
                for route, volume in zip(options, solved["flujos"]):
                    routes[pair[0], pair[1], route] = volume
                    flow[index[route[0]]] = volume
                gradient = weights(flow, marginal)
                target, _ = load(gradient)
                converged = step_info(0, gradient, target) <= tolerance
                analytic = {"condición": "a + b x = λ en rutas usadas" if not marginal else "a + 2 b x = λ en rutas usadas",
                            "conservación [veh/h]": sum(solved["flujos"]), "λ [min eq.]": solved["tiempo_equilibrio"],
                            "sustitución": [{"ruta": route[0], "a": a, "b": b, "flujo [veh/h]": x,
                                             "a + b x [min eq.]": a + b * x, "a + 2 b x [min eq.]": a + 2 * b * x}
                                            for route, a, b, x in zip(options, free, slopes, solved["flujos"])]}

    if analytic is not None:
        pass
    elif method in ("Todo o nada", "Incremental"):
        n = 1 if method == "Todo o nada" else increments
        for i in range(n):
            if cancelled is not None and cancelled.is_set():
                raise InterruptedError('Análisis cancelado.')
            target, target_routes = load(weights(flow, marginal))
            flow += target / n
            for route, volume in target_routes.items():
                routes[route] = routes.get(route, 0.0) + volume / n
            if i + 1 == n:
                gradient = weights(flow, marginal)
                target, _ = load(gradient)
                step_info(i + 1, gradient, target)
        converged = None
    else:
        flow, routes = load(weights(flow, marginal))
        converged = False
        for i in range(max_iterations + 1):
            if cancelled is not None and cancelled.is_set():
                raise InterruptedError('Análisis cancelado.')
            gradient = weights(flow, marginal)
            target, target_routes = load(gradient)
            if step_info(i, gradient, target) <= tolerance:
                converged = True
                break
            if i == max_iterations:
                break
            delta = target - flow
            if method == "MSA":
                fraction = 1 / (i + 2)
            elif float(delta @ weights(target, marginal)) <= 0:
                fraction = 1.0
            else:
                fraction = brentq(lambda a: float(delta @ weights(flow + a * delta, marginal)), 0, 1)
            flow = (1 - fraction) * flow + fraction * target
            blend(target_routes, fraction)

    final = history[-1]
    travel_times = [cost.time(x) for cost, x in zip(operational_costs, flow)]
    edge_rows = []
    for i, (key, (u, v, data)) in enumerate(links.items()):
        capacity = finite(data.get("capacity", 0), "Capacidad")
        edge_rows.append({"arco": key, "nombre": data.get("name", key), "origen": u, "destino": v,
                          "flujo [veh/h]": float(flow[i]), "tiempo [min]": float(travel_times[i]),
                          "costo [min eq.]": final["costos"][i], "capacidad [veh/h]": capacity,
                          "v/c": float(flow[i] / capacity) if capacity else None,
                          "costo marginal [min eq.]": float(costs[i].marginal(flow[i])),
                          "peaje marginal [min eq.]": float(costs[i].marginal(flow[i]) - final["costos"][i])})
    for (u, v), options in choices.items():
        for option in options:
            routes.setdefault((u, v, option), 0.0)
    total_demand = sum(od.values())
    _, shortest = load(weights(flow, marginal))
    minimum = {(u, v): sum(costs[index[k]].marginal(flow[index[k]]) if marginal else final["costos"][index[k]]
                           for k in route) for u, v, route in shortest}
    assigned = defaultdict(float)
    route_rows = [{"origen": u, "destino": v, "ruta": list(route),
                   "nombre": " → ".join(str(links[k][2].get("name", k)) for k in route), "flujo [veh/h]": volume,
                   "tiempo [min]": float(sum(travel_times[index[k]] for k in route)),
                   "costo [min eq.]": float(sum(final["costos"][index[k]] for k in route)),
                   "costo marginal [min eq.]": float(sum(edge_rows[index[k]]["costo marginal [min eq.]"] for k in route)),
                   "utilizada": volume > 0}
                  for (u, v, route), volume in routes.items() if volume > 0 or (u, v) in choices]
    max_used_gap = 0.0
    reconstructed = np.zeros(len(links))
    route_cost_key = "costo marginal [min eq.]" if marginal else "costo [min eq.]"
    for row in route_rows:
        pair = row["origen"], row["destino"]
        volume = row["flujo [veh/h]"]
        assigned[pair] += volume
        gap = max(0.0, row[route_cost_key] - minimum[pair])
        row["brecha al menor costo [min eq.]"] = gap
        if volume > 0:
            max_used_gap = max(max_used_gap, gap)
        for key in row["ruta"]:
            reconstructed[index[key]] += volume
    checks = {"mayor error de demanda OD [veh/h]": max(abs(assigned[pair] - q) for pair, q in od.items()),
              "mayor error de consistencia arco–ruta [veh/h]": float(np.max(np.abs(reconstructed - flow))),
              "flujo mínimo por arco [veh/h]": float(flow.min()),
              "mayor brecha de las rutas utilizadas [min eq.]": max_used_gap}
    return {"objetivo": objective, "método": method, "convergencia": converged, "tolerancia": tolerance,
            "criterio": criterion, "demanda [veh/h]": total_demand, "iteraciones": final["iteración"],
            "tiempo de cálculo [s]": perf_counter() - start, "brecha relativa": final["brecha relativa"],
            "costo total [veh·min eq./h]": final["costo total"],
            "costo medio [min eq.]": final["costo total"] / total_demand,
            "tiempo medio [min]": float(flow @ travel_times) / total_demand,
            "arcos": edge_rows, "rutas": route_rows, "historial": history, "verificación": checks,
            **({"solución analítica afín": analytic} if analytic else {})}


def _differences(ue, so, keys):
    before = {tuple(str(row[k]) for k in keys): row for row in ue}
    after = {tuple(str(row[k]) for k in keys): row for row in so}
    comparisons = []
    for identity in dict.fromkeys((*before, *after)):
        a, b = before.get(identity, {}), after.get(identity, {})
        delta = {"Δ flujo UE - SO [veh/h]": a.get("flujo [veh/h]", 0) - b.get("flujo [veh/h]", 0),
                 "Δ tiempo UE - SO [min]": a["tiempo [min]"] - b["tiempo [min]"] if a and b else None}
        comparisons.append({**dict(zip(keys, identity)), **delta})
    return comparisons


def compare_optima(graph, demand, **settings):
    ue = assignment(graph, demand, objective="UE", **settings)
    so = assignment(graph, demand, objective="SO", **settings)
    denominator = so["costo total [veh·min eq./h]"]
    usable = ue["convergencia"] is True and so["convergencia"] is True
    poa = ue["costo total [veh·min eq./h]"] / denominator if usable and denominator > 0 else None
    note = ("Solo interpretable cuando UE y SO cumplen el criterio de convergencia."
            if not usable else "El costo SO debe ser positivo para calcular el cociente." if poa is None else
            "Cociente de costos generalizados con la misma demanda y funciones de costo.")
    return {"UE": ue, "SO": so, "PoA": poa, "interpretación": note,
            "sobrecosto [%]": 100 * (poa - 1) if poa is not None else None,
            "diferencias por arco": _differences(ue["arcos"], so["arcos"], ("arco",)),
            "diferencias por ruta": _differences(ue["rutas"], so["rutas"], ("origen", "destino", "ruta"))}


def braess(original, modified, demand, *, comparison_tolerance=1e-5, **settings):
    before = compare_optima(original, demand, **settings)
    after = compare_optima(modified, demand, **settings)
    a = before["UE"]["costo total [veh·min eq./h]"]
    b = after["UE"]["costo total [veh·min eq./h]"]
    comparable = before["UE"]["convergencia"] is True and after["UE"]["convergencia"] is True
    index = b / a if a > 0 and comparable else None
    before_ids = {row["arco"] for row in before["UE"]["arcos"]}
    after_ids = {row["arco"] for row in after["UE"]["arcos"]}
    extension = before_ids < after_ids and all(
        u in modified and v in modified and modified.has_edge(u, v, k)
        and link_cost(modified[u][v][k], settings.get("value_of_time", 0)) ==
        link_cost(attr, settings.get("value_of_time", 0))
        for u, v, k, attr in nx.MultiDiGraph(original).edges(keys=True, data=True))
    return {"Original": before, "Modificada": after, "Índice de Braess": index,
            "variación UE [%]": 100 * (index - 1) if index is not None else None,
            "Paradoja": (extension and index > 1 + comparison_tolerance) if index is not None else None,
            "Ampliación de la red": extension}


def candidate_arcs(original, candidates, demand, *, combination_size=1, limit=30, **settings):
    """Compare explicit candidate additions, individually or in fixed-size subsets."""
    if combination_size < 1 or limit < 1 or combination_size > candidates.number_of_edges():
        raise ValueError("Configure un tamaño de combinación y límite compatibles con los candidatos.")
    edges = list(nx.MultiDiGraph(candidates).edges(keys=True, data=True))
    original = nx.MultiDiGraph(original)
    used = {str(d.get("id", k)) for _, _, k, d in original.edges(keys=True, data=True)}
    rows = []
    for subset in islice(combinations(edges, combination_size), limit):
        alternative = original.copy()
        candidate_ids = []
        for u, v, key, data in subset:
            identifier = str(data.get("id", key))
            if identifier in used or identifier in candidate_ids or alternative.has_edge(u, v, key):
                raise ValueError(f"El arco candidato {identifier} necesita un identificador único.")
            alternative.add_edge(u, v, key=key, **data)
            candidate_ids.append(identifier)
        result = braess(original, alternative, demand, **settings)
        rows.append({"arcos añadidos": candidate_ids, "Índice de Braess": result["Índice de Braess"],
                     "variación UE [%]": result["variación UE [%]"], "Paradoja": result["Paradoja"],
                     "SO modificado [min eq.]": result["Modificada"]["SO"]["costo medio [min eq.]"]})
    ranked = [row for row in rows if row["Índice de Braess"] is not None]
    best = min(ranked, key=lambda row: row["Índice de Braess"], default=None)
    return {"combinaciones posibles": math.comb(len(edges), combination_size),
            "combinaciones evaluadas": len(rows), "candidatos": rows, "menor costo UE": best}


def classic_braess():
    base = nx.MultiDiGraph(name="Red original")
    for u, v, key, free, slope in (("O", "A", "OA", 0, 0.01), ("A", "D", "AD", 45, 0),
                                  ("O", "B", "OB", 45, 0), ("B", "D", "BD", 0, 0.01)):
        base.add_edge(u, v, key=key, id=key, name=key, weight=free, model="afín", t0=free, slope=slope)
    modified = base.copy()
    modified.graph["name"] = "Red ampliada"
    modified.add_edge("A", "B", key="AB", id="AB", name="AB", weight=0, model="constante", t0=0)
    return base, modified, {("O", "D"): 4000.0}

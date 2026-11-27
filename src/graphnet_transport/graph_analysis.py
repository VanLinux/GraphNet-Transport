"""Additional graph analyses used by the desktop and the matrix constructor."""
from itertools import islice

import networkx as nx
import numpy as np

from . import core, project

STRUCTURAL = (
    ("Distancia topológica, radio y diámetro", "distances", "Distancias en número de arcos y grupos conexos."),
    ("Centralidades y espectro", "centralities", "Utiliza la topología de la red, con multiplicidad en el espectro."),
    ("Ciclos", "cycles", "Enumera ciclos hasta el límite indicado."),
)
SEARCH = (
    ("A*", "astar", "Indique origen y destino. Usa heurística nula si no se garantiza una cota admisible."),
    ("Búsqueda en anchura (BFS)", "bfs", "Indique el nodo inicial."),
    ("Búsqueda en profundidad (DFS)", "dfs", "Indique el nodo inicial."),
    ("Caminos alternativos", "alternatives", "Enumera caminos simples de menor costo hasta el límite indicado."),
)
FLOW = (
    ("Edmonds–Karp", "edmonds-karp", "Indique fuente y sumidero. Usa caminos aumentantes en anchura."),
    ("Ford–Fulkerson", "ford-fulkerson", "Usa Edmonds–Karp como regla de selección de caminos aumentantes."),
)


def run(graph, action, source, target, limit=20):
    simple = nx.DiGraph() if graph.is_directed() else nx.Graph()
    simple.add_nodes_from(graph)
    for u, v, _, data in project.graph_edges(graph):
        weight = float(data.get("weight", 1))
        if not simple.has_edge(u, v) or weight < simple[u][v]["weight"]:
            simple.add_edge(u, v, weight=weight)

    if action == "distances":
        groups = list(nx.strongly_connected_components(simple) if graph.is_directed()
                      else nx.connected_components(simple))
        full = dict(nx.all_pairs_shortest_path_length(simple))
        ecc = nx.eccentricity(simple, sp=full) if len(groups) == 1 else {}
        return {"componentes": [sorted(nodes) for nodes in groups], "distancias en arcos": full,
                "excentricidad": ecc, "radio": min(ecc.values(), default=None),
                "diámetro": max(ecc.values(), default=None),
                "nota": "El radio y diámetro globales requieren alcanzabilidad entre todos los pares."}
    if action == "centralities":
        adjacency = nx.to_numpy_array(graph, weight=None)
        eigenvalues, vectors = np.linalg.eig(adjacency)
        try:
            eigenvector = nx.eigenvector_centrality(simple, max_iter=1500)
        except nx.PowerIterationFailedConvergence:
            eigenvector = {"estado": "No convergió en 1500 iteraciones."}
        return {"grado": nx.degree_centrality(simple), "cercanía": nx.closeness_centrality(simple),
                "intermediación": nx.betweenness_centrality(simple), "vector propio": eigenvector,
                "PageRank": nx.pagerank(simple, max_iter=500), "agrupamiento": nx.clustering(simple),
                "valores propios": eigenvalues, "vectores propios (columnas)": vectors}
    if action == "cycles":
        iterator = nx.simple_cycles(graph)
        cycles = list(islice(iterator, limit + 1))
        return {"ciclos": cycles[:limit], "límite alcanzado": len(cycles) > limit}
    if action in ("edmonds-karp", "ford-fulkerson"):
        return core.maximum_flow(graph, source, target, flow_func=nx.algorithms.flow.edmonds_karp)
    if source not in simple:
        raise ValueError("El nodo inicial no existe.")
    if action in ("bfs", "dfs"):
        edges = list(nx.bfs_edges(simple, source) if action == "bfs" else nx.dfs_edges(simple, source))
        return {"orden": [source, *(v for _, v in edges)], "arcos visitados": edges}
    if target not in simple:
        raise ValueError("El destino no existe.")
    if any(data["weight"] < 0 for _, _, data in simple.edges(data=True)):
        raise ValueError("Use Bellman–Ford para redes con arcos de costo negativo.")
    if action == "astar":
        path = nx.astar_path(simple, source, target, weight="weight")
        return {"ruta": path, "costo": nx.path_weight(simple, path, "weight")}
    if action == "alternatives":
        paths = list(islice(nx.shortest_simple_paths(simple, source, target, weight="weight"), limit + 1))
        return {"ruta": paths[0], "caminos": [{"ruta": path, "costo": nx.path_weight(simple, path, "weight")}
                                              for path in paths[:limit]], "límite alcanzado": len(paths) > limit}
    raise ValueError(f"Análisis desconocido: {action}")

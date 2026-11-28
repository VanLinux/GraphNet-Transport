"""Offline files shared by preview, copy, download and direct loading."""
from dataclasses import asdict, dataclass
import io
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import networkx as nx

from . import project, sumo_adapter, transport
from .csv_io import csv_text, rows_from_text
from .network_io import graph_from_matrix, graph_table
from .traffic_input import PARALLEL_FIELDS


GRAPH = "Teoría de grafos"
TRAFFIC = "Transporte y tránsito"
SUMO = "Microsimulación"


@dataclass(frozen=True)
class Template:
    key: str
    category: str
    group: str
    name: str
    filename: str
    content: str
    tool: str
    details: str
    kind: str
    destination: str

    @property
    def extension(self):
        return Path(self.filename).suffix

    @property
    def archive_path(self):
        return f"{self.category}/{self.group}/{self.filename}"

    def graphs(self):
        if self.extension == ".graph":
            payload = project.loads(self.content)
            graphs = [project.decode_graph(payload["graph"])]
            original = payload.get("transport", {}).get("local_original")
            if original:
                graphs.insert(0, project.decode_graph(original))
            return graphs
        if self.extension == ".graphml":
            return [nx.parse_graphml(self.content)]
        if self.kind == "matrix":
            network = nx.MultiDiGraph(name=self.name)
            return [graph_from_matrix(self.content, self.destination, network)]
        if self.kind in {"nodes", "edges"}:
            network = nx.MultiDiGraph(name=self.name)
            if self.kind == "edges":
                network = graph_table(CATALOG["nodos"].content, network, "nodes")
            return [graph_table(self.content, network, self.kind)]
        return []

    def table(self):
        if self.extension == ".csv":
            return rows_from_text(self.content, keep_empty=self.kind in {"matrix", "algorithm"})
        graphs = self.graphs()
        if not graphs:
            return []
        rows = [["Red", "ID", "Origen", "Destino", "Peso", "Función"]]
        for graph in graphs:
            rows.extend((graph.name or self.name, data.get("id", k), a, b, data.get("weight", ""),
                         data.get("model", "")) for a, b, k, data in project.graph_edges(graph))
        return rows


def build_catalog():
    entries = []

    def add(key, category, group, name, extension, data, tool, details, kind, destination=""):
        entries.append(Template(key, category, group, name, f"{key}.{extension}", data, tool, details, kind, destination))

    for key, title, matrix, instructions in (
        ("adyacencia", "Adyacencia", [[0, 1, 1], [0, 0, 1], [0, 0, 0]],
         "Matriz cuadrada sin encabezados. Cero indica ausencia, un entero positivo indica el número de arcos. La diagonal admite lazos."),
        ("incidencia", "Incidencia", [[-1, -1, 0], [1, 0, -1], [0, 1, 1]],
         "Filas de nodos y columnas de arcos, sin encabezados. En grafos dirigidos, −1 sale del nodo y +1 llega. Usa dos +1 en aristas no dirigidas y 2 para un lazo."),
        ("pesos", "Pesos", [["", 2, 0], ["", "", 3], ["", "", ""]],
         "Matriz cuadrada sin encabezados. Una celda vacía indica ausencia. Cero es un peso válido, incluso en la diagonal."),
    ):
        add(key, GRAPH, "Matrices", f"Matriz de {title.lower()}", "csv", csv_text(matrix),
            f"Teoría de grafos → Constructor → {title}", instructions +
            " El archivo usa coma como separador. Los nodos se identifican por el orden de las filas.", "matrix", title)

    add("nodos", GRAPH, "Tablas de red", "Tabla de nodos", "csv",
        csv_text([("id", "name", "x_m", "y_m", "junction"), ("A", "Origen", 0, 0, "priority"),
                  ("B", "Intermedio", 150, 45, "priority"), ("C", "Destino", 300, 0, "priority")]),
        "Teoría de grafos → Constructor → Editar red → Importar nodos CSV",
        "id es obligatorio y único. name es la etiqueta. x_m, y_m son coordenadas opcionales en metros. junction es el tipo de intersección para SUMO. La importación agrega nodos o actualiza los que ya tienen el mismo ID.", "nodes")
    add("arcos", GRAPH, "Tablas de red", "Tabla de arcos", "csv",
        csv_text([("id", "from", "to", "name", "weight", "capacity", "length_m", "lanes", "speed_kmh"),
                  ("e1", "A", "B", "Acceso", 2, 800, 158, 1, 40), ("e2", "B", "C", "Salida", 3, 800, 158, 1, 40),
                  ("e3", "A", "C", "Enlace", 5, 900, 300, 1, 50)]),
        "Teoría de grafos → Constructor → Editar red → Importar arcos CSV",
        "id, from y to son obligatorios. Los extremos deben existir en la tabla de nodos. name es la etiqueta, weight el peso, capacity usa veh/h, length_m metros, lanes carriles y speed_kmh km/h. Cada arco paralelo necesita su propio ID.", "edges")

    base = nx.MultiDiGraph(name="Ejemplo dirigido")
    for u, v, key, weight in (("A", "B", "e1", 2), ("B", "C", "e2", 3), ("A", "C", "e3", 5)):
        base.add_edge(u, v, key=key, id=key, weight=weight)
    undirected = base.to_undirected()
    undirected.name = "Ejemplo no dirigido"
    multi = base.copy()
    multi.name = "Ejemplo con arcos paralelos"
    multi.add_edge("A", "B", key="paralelo", id="paralelo", weight=3)
    multi.add_edge("B", "B", key="lazo", id="lazo", weight=0)

    def native(key, category, group, title, graph, details, **state):
        payload = {"metadata": {"Proyecto": title, "Analista": ""}, "graph": project.encode_graph(graph), **state}
        tool = {GRAPH: 1, TRAFFIC: 2, SUMO: 3}[category]
        add(key, category, group, title, "graph", project.dumps(payload),
            f"Archivo → Abrir · {category}", details +
            " El esquema nativo conserva identificadores, atributos y campos del ejercicio. Usa Importar red si solo necesitas extraer el grafo activo.", "project", str(tool))

    for key, title, graph, detail in (
        ("grafo-dirigido", "Grafo dirigido", base, "Arcos orientados con peso en cada conexión."),
        ("grafo-no-dirigido", "Grafo no dirigido", undirected, "Aristas transitables en ambos sentidos."),
        ("multigrafo", "Multigrafo", multi, "Dos arcos entre A y B y un lazo en B con peso cero."),
    ):
        native(key, GRAPH, "Redes", title, graph, detail)
    intermodal = base.copy()
    intermodal.name = "Red intermodal"
    intermodal["A"]["B"]["e1"].update(mode="metro", transfer=False)
    intermodal["B"]["C"]["e2"].update(mode="autobus", transfer=True)
    add("red-intermodal", GRAPH, "Redes", "Red de intercambio intermodal", "graphml",
        "\n".join(nx.generate_graphml(intermodal, encoding="utf-8")) + "\n",
        "Teoría de grafos → Constructor → Editar red → Importar red",
        "GraphML es XML con IDs de nodos y arcos. Conserva los atributos primitivos del ejemplo: weight es numérico, mode texto y transfer booleano. Los parámetros y resultados del proyecto completo se guardan en .graph.", "graphml")
    add("markov", GRAPH, "Matrices", "Matriz de transición de Markov", "csv",
        csv_text([[0.8, 0.2], [0.1, 0.9]]),
        "Teoría de grafos → Algoritmos → Cadenas de Markov → Abrir CSV",
        "Matriz cuadrada sin encabezados. Cada número es una probabilidad entre cero y uno y cada fila suma uno.", "algorithm", "markov")
    add("caminos", GRAPH, "Matrices", "Caminos mínimos con pesos", "csv",
        csv_text([[0, 4, 2], ["", 0, 1], ["", "", 0]]),
        "Teoría de grafos → Algoritmos → Caminos mínimos → Abrir CSV",
        "Matriz de costos no negativos para Dijkstra. Sin encabezados. Vacío indica que no hay arco; la diagonal es cero.", "algorithm", "dijkstra")
    add("asignacion-combinatoria", GRAPH, "Matrices", "Asignación de agentes a tareas", "csv",
        csv_text([[4, 1, 3], [2, 0, 5]]),
        "Teoría de grafos → Algoritmos → Optimización combinatoria → Abrir CSV",
        "Matriz rectangular sin encabezados. Filas para agentes, columnas para tareas y costos numéricos en todas las celdas.",
        "algorithm", "assignment")
    add("lista-od", TRAFFIC, "Demanda", "Lista de pares OD", "csv", "O,D,4000\n",
        "Transporte y tránsito → Resolución de ejercicios → Archivos OD",
        "CSV sin encabezado. Orden obligatorio: ID de origen, ID de destino, demanda. Selecciona veh/h o veh/min en la herramienta. Los IDs deben existir en la red del ejercicio.", "demand", "Lista OD")
    add("matriz-od", TRAFFIC, "Demanda", "Matriz origen–destino", "csv", ",D,A\nO,4000,0\n",
        "Transporte y tránsito → Resolución de ejercicios → Archivos OD",
        "Encabezados obligatorios: destinos en la primera fila, orígenes en la primera columna y esquina superior izquierda vacía. Las celdas interiores indican demanda, cero o vacío indican ausencia.", "demand", "Matriz OD con encabezados")
    for key, title, slope in (("wardrop-ue", "Primer principio de Wardrop", 0.02),
                               ("wardrop-so", "Segundo principio de Wardrop", 0.04)):
        add(key, TRAFFIC, "Ejercicios", title, "csv",
            csv_text([PARALLEL_FIELDS, ("Norte", "afín", 10, slope, "", "", "", ""),
                      ("Sur", "afín", 15, 0.01, "", "", "", "")]),
            f"Transporte y tránsito → {title} → Rutas paralelas → Archivos de rutas",
            "ruta y modelo identifican la función. t0 está en min, pendiente en minutos por unidad de flujo para una función afín, capacidad en veh/h, alfa y beta son parámetros BPR o de potencia, y expresion admite sumas de potencias no negativas en x. Introduce la demanda total por separado, por ejemplo 400 veh/h.", "parallel", "0" if key.endswith("ue") else "1")

    original, modified, _ = transport.classic_braess()
    static = {"demand": "O,D,4000", "demand_mode": "Lista OD", "demand_units": "veh/h",
              "network_source": "Red activa del constructor"}
    native("red-transporte", TRAFFIC, "Redes", "Red con costos de transporte", original,
           "Arcos dirigidos con t0 en minutos, slope en minutos por unidad de flujo y latencias afines.", transport=static)
    native("braess", TRAFFIC, "Ejercicios", "Paradoja de Braess", modified,
           "Dos redes independientes para comparar UE y SO con 4000 veh/h. La modificada incorpora el arco A–B de costo cero.",
           transport={**static, "mode": "Paradoja de Braess", "local_original": project.encode_graph(original)})
    native("poa", TRAFFIC, "Ejercicios", "Precio de la anarquía", modified,
           "Compara UE y SO con la misma demanda y funciones, con el costo total en minutos equivalentes.",
           transport={**static, "mode": "Precio de la anarquía"})
    native("asignacion", TRAFFIC, "Ejercicios", "Asignación de tránsito", original,
           "Red dirigida y lista OD para el reparto incremental. Se puede seleccionar Todo o Nada, UE, SO y otros métodos desde el selector.",
           transport={**static, "mode": "Asignación incremental", "limit": "10"})

    physical = base.copy()
    physical.name = "Red vial demostrativa"
    for node, (x, y) in {"A": (0, 0), "B": (150, 80), "C": (300, 0)}.items():
        physical.nodes[node].update(x_m=x, y_m=y, junction="priority")
    for _, _, _, data in project.graph_edges(physical):
        data.update(length_m=170, lanes=1, speed_kmh=40, capacity=800)
    native("red-sumo", SUMO, "Redes", "Red vial para SUMO", physical,
           "Nodos con x_m e y_m en metros, arcos con length_m en metros, lanes y speed_kmh en km/h.")
    intervals = "A,C,0,240,350\nA,C,240,420,250\n"
    add("intervalos-sumo", SUMO, "Demanda", "Demanda vehicular temporal", "csv", intervals,
        "Microsimulación → Intervalos SUMO → Archivos OD",
        "Cinco columnas sin encabezados: origen, destino, inicio [s], fin [s], tasa de demanda. Los intervalos deben caber dentro de la duración de la corrida y tener fin mayor al inicio.", "demand", "Intervalos SUMO")
    for key, title, method, iterations in (
        ("proyecto-sumo", "Proyecto de microsimulación", "Simulación directa", 0),
        ("asignacion-dinamica", "Configuración de asignación dinámica", "Asignación dinámica (duaIterate.py)", 2),
    ):
        native(key, SUMO, "Ejercicios", title, physical,
               "Red física y demanda por intervalos, con duración, semilla, corrida y método ya configurados.",
               microsimulation={"inputs": {"demand": intervals, "demand_mode": "Intervalos SUMO",
                   "demand_units": "veh/h", "simulation_method": method,
                   "sumo_parameters": json.dumps(asdict(sumo_adapter.Simulation(duration=600, warmup=20,
                                                                                interval=60, iterations=iterations,
                                                                                defaults=False)))}})
    return {entry.key: entry for entry in entries}


CATALOG = build_catalog()


def reference_guide(entries):
    intro = ("# Referencia de plantillas GraphNet Transport\n\n"
             "Los CSV usan UTF-8, coma como separador y punto decimal en los ejemplos. "
             "Al pegar desde una hoja de cálculo se puede usar tabulación. Los archivos .graph "
             "abren proyectos completos, mientras Importar red extrae el grafo activo.\n\n")
    return intro + "\n".join(f"## {entry.name}\n\n- Ruta en el ZIP: `{entry.archive_path}`\n"
                              f"- Herramienta: {entry.tool}\n\n{entry.details}\n" for entry in entries)


def write_bundle(path, entries=None):
    entries = tuple(CATALOG.values() if entries is None else entries)
    buffer = io.BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for entry in entries:
            archive.writestr(entry.archive_path, entry.content)
        archive.writestr("LEEME.md", reference_guide(entries))
    Path(path).write_bytes(buffer.getvalue())

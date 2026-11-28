"""Convert explicitly parameterized road graphs and run the installed SUMO tools."""
from __future__ import annotations

from dataclasses import dataclass, field
import gzip
import importlib.util
import math
import os
from pathlib import Path
import shutil
import signal
import statistics
import subprocess
import sys
from threading import Event
import xml.etree.ElementTree as ET

import networkx as nx
from scipy.stats import t as student_t

from . import project
from .transport import finite

PROGRAMS = ("sumo", "netconvert", "duarouter", "sumo-gui", "marouter", "od2trips")


@dataclass(frozen=True)
class Installation:
    binaries: dict[str, str]
    home: Path | None
    python: str
    dua_script: Path | None
    modules: dict[str, bool]


def detect(directory="", home="", python=""):
    python = python or sys.executable
    package = importlib.util.find_spec("sumo")
    packaged = [Path(package.origin).parent] if package and package.origin else []
    homes = [Path(value).expanduser() for value in (home, os.environ.get("SUMO_HOME")) if value] + packaged
    candidates = ([Path(directory).expanduser()] if directory else []) + [p / "bin" for p in homes]
    central = Path.home() / "Software" / "SUMO" / ".venv"
    candidates += [Path(python).expanduser().parent, Path(sys.executable).parent, Path.home() / ".local/bin",
                   central / "bin", central / "Scripts", Path("/usr/bin")]
    binaries = {}
    for name in PROGRAMS:
        extensions = (".exe", "") if os.name == "nt" else ("",)
        existing = next((p / (name + suffix) for p in candidates for suffix in extensions
                         if (p / (name + suffix)).is_file() and os.access(p / (name + suffix), os.X_OK)), None)
        found = str(existing) if existing is not None else shutil.which(name)
        if found:
            binaries[name] = str(Path(found).absolute())
    if "sumo" in binaries:
        homes.append(Path(binaries["sumo"]).resolve().parent.parent)
    homes.append(Path(python).expanduser().parent.parent / "share" / "sumo")
    homes += [Path("/usr/share/sumo"), Path("/usr/local/share/sumo")]
    for prefix in (Path(python).expanduser().parent.parent, central):
        homes.extend(prefix.glob("lib/python*/site-packages/sumo"))
        homes.append(prefix / "Lib" / "site-packages" / "sumo")
    script = next((p / "tools/assign/duaIterate.py" for p in homes
                   if (p / "tools/assign/duaIterate.py").is_file()), None)
    selected_home = script.parents[2] if script else (homes[0] if homes else None)
    return Installation(binaries, selected_home, python, script,
                        {module: importlib.util.find_spec(module) is not None
                         for module in ("sumolib", "traci", "libsumo")})


def version(installation):
    if "sumo" not in installation.binaries:
        raise ValueError("No se encontró el ejecutable sumo. Indique su carpeta bin.")
    return subprocess.check_output([installation.binaries["sumo"], "--version"], encoding="utf-8",
                                   errors="replace", timeout=10).splitlines()[0]


@dataclass(frozen=True)
class Simulation:
    duration: int = 3600
    warmup: int = 0
    interval: int = 300
    seed: int = 50
    runs: int = 1
    iterations: int = 0
    marginal: bool = False
    defaults: bool = True
    vehicle_types: tuple[dict, ...] = field(default_factory=lambda: ({"id": "auto", "share": 1.0},))
    connections: tuple[tuple[str, str], ...] = ()
    animation: bool = False


def _xml(path, tree):
    ET.indent(tree)
    ET.ElementTree(tree).write(path, encoding="utf-8", xml_declaration=True)


def _physical(graph, demand, config, folder):
    if not graph.is_directed() or not len(graph):
        raise ValueError("SUMO requiere una red vial dirigida.")
    coords = nx.spring_layout(graph, seed=18, scale=300)
    nodes = ET.Element("nodes")
    edges = ET.Element("edges")
    node_ids, arc_ids, assumptions = {}, {}, []
    positions = {}

    def node(identifier, x, y, kind="priority"):
        ET.SubElement(nodes, "node", id=identifier, x=str(x), y=str(y), type=kind)

    for i, (key, data) in enumerate(graph.nodes(data=True)):
        if "x_m" in data and "y_m" in data:
            x, y = float(data["x_m"]), float(data["y_m"])
        elif config.defaults:
            x, y = coords[key]
            assumptions.append(f"{key}: coordenadas generadas [m].")
        else:
            raise ValueError(f"Faltan coordenadas físicas para el nodo {key}.")
        if not math.isfinite(x) or not math.isfinite(y):
            raise ValueError(f"Coordenadas no finitas en {key}.")
        k = f"n{i}"
        kind = data.get("junction", "priority")
        node(k, x, y, kind)
        node_ids[key] = k
        positions[key] = (x, y)

    for i, (u, v, key, data) in enumerate(project.graph_edges(graph)):
        arc = data.get("id", key)
        if u == v:
            raise ValueError(f"El lazo {arc} requiere dividirse en nodos físicos intermedios.")
        params = {}
        for name, unit, default in (("speed_kmh", "km/h", 40), ("lanes", "carriles", 1),
                                     ("length_m", "m", math.dist(positions[u], positions[v]))):
            if name in data:
                params[name] = finite(data[name], f"{arc}: {name}")
            elif config.defaults:
                params[name] = default
                assumptions.append(f"{arc}: {name} = {default:.3g} {unit}.")
            else:
                raise ValueError(f"Falta {name} para el arco {arc}.")
        length, speed, lanes = (params[name] for name in ("length_m", "speed_kmh", "lanes"))
        if min(length, speed, lanes) <= 0 or lanes != int(lanes):
            raise ValueError(f"Longitud, velocidad y carriles deben ser positivos en {arc}.")
        physical_id = f"a{i}"
        arc_ids[str(arc)] = physical_id
        ET.SubElement(edges, "edge", id=physical_id, attrib={"from": node_ids[u], "to": node_ids[v],
                      "length": str(length), "speed": str(speed / 3.6), "numLanes": str(int(lanes)),
                      "priority": str(int(data.get("priority", 1)))})
    source_edges, sink_edges = {}, {}
    for u, v, _, _, _ in demand:
        for key, terminals, origin in ((u, source_edges, True), (v, sink_edges, False)):
            if key not in node_ids:
                raise ValueError(f"Nodo OD desconocido: {key}.")
            if key in terminals:
                continue
            base_id = node_ids[key]
            terminal = ("in" if origin else "out") + base_id
            x, y = positions[key]
            node(terminal, x + (-60 if origin else 60), y + 36)
            start, end = (terminal, base_id) if origin else (base_id, terminal)
            terminals[key] = f"c{terminal}"
            ET.SubElement(edges, "edge", id=terminals[key], attrib={"from": start, "to": end, "length": "70",
                                                                   "numLanes": "2", "speed": "13.8888889"})
    if demand:
        assumptions.append("Conectores de acceso y salida OD de 70 m, dos carriles y 50 km/h. Sus tiempos forman parte del viaje.")
    _xml(folder / "nodos.nod.xml", nodes)
    _xml(folder / "arcos.edg.xml", edges)
    if config.connections:
        connections = ET.Element("connections")
        for a, b in config.connections:
            if a not in arc_ids or b not in arc_ids:
                raise ValueError(f"Conexión de arcos desconocida: {a} → {b}.")
            ET.SubElement(connections, "connection", attrib={"from": arc_ids[a], "to": arc_ids[b]})
        for edge in edges:
            edge_id = edge.attrib["id"]
            for other in edges:
                other_id = other.attrib["id"]
                if (edge_id.startswith("c") or other_id.startswith("c")) and edge.get("to") == other.get("from"):
                    if edge.get("from") != other.get("to"):
                        ET.SubElement(connections, "connection", attrib={"from": edge_id, "to": other_id})
        _xml(folder / "conexiones.con.xml", connections)
    return source_edges, sink_edges, {v: k for k, v in arc_ids.items()}, assumptions


def _demand_xml(folder, config, demand, source_edges, sink_edges, seed):
    import random
    rng = random.Random(seed)
    root = ET.Element("routes")
    types = config.vehicle_types
    probabilities = [finite(data.get("share", 0), "Proporción vehicular") for data in types]
    ids = [str(data.get("id", "")) for data in types]
    if not sum(probabilities) or any(not value for value in ids) or len(ids) != len(set(ids)):
        raise ValueError("La composición vehicular necesita identificadores únicos y proporciones positivas.")
    for data in types:
        ET.SubElement(root, "vType", {k: str(v) for k, v in data.items() if k != "share"})
    trips = []
    for u, v, begin, end, hourly in demand:
        if not 0 <= begin < end <= config.duration or u == v:
            raise ValueError("Revise los intervalos OD y los nodos de origen y destino.")
        volume = round(finite(hourly, "Demanda") * (end - begin) / 3600)
        if len(trips) + volume > 250_000:
            raise ValueError("La simulación admite hasta 250 000 viajes por corrida.")
        trips.extend((begin + (i + 0.5) * (end - begin) / volume, u, v) for i in range(volume))
    for i, (departure, u, v) in enumerate(sorted(trips)):
        ET.SubElement(root, "trip", id=f"v{i}", depart=f"{departure:.3f}",
                      attrib={"from": source_edges[u], "to": sink_edges[v],
                              "type": rng.choices(ids, weights=probabilities, k=1)[0]})
    _xml(folder / "viajes.trips.xml", root)
    return len(trips)


def _command(args, folder, environment, log, cancelled):
    log("$ " + " ".join(map(str, args)))
    options = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
               else {"start_new_session": True})
    logfile = folder / "graphnet-sumo.log"
    with logfile.open("a+", encoding="utf-8") as output:
        output.write("$ " + " ".join(map(str, args)) + "\n")
        output.flush()
        with subprocess.Popen(args, cwd=folder, env=environment, stdout=output, stderr=subprocess.STDOUT,
                              **options) as process:
            while process.poll() is None:
                if cancelled.wait(0.12):
                    if process.poll() is None:
                        if os.name == "nt":
                            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)],
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
                        else:
                            try:
                                os.killpg(process.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                    raise InterruptedError("Simulación cancelada.")
            if process.returncode:
                with logfile.open(encoding="utf-8", errors="replace") as failure:
                    failure.seek(max(0, logfile.stat().st_size - 1200))
                    excerpt = failure.read()
                raise RuntimeError(f"SUMO terminó con código {process.returncode}.\n{excerpt}")


def _read_records(path, tag):
    if path.is_file():
        yield from ET.parse(path).iter(tag)


def _metrics(folder, mapping, generated, warmup, graph):
    from_attrs = {data["id"]: data for _, _, _, data in project.graph_edges(graph)}
    trips = [row for row in _read_records(folder / "viajes.salida.xml", "tripinfo")
             if float(row.get("depart", -1)) >= warmup and float(row.get("arrival", -1)) >= 0]
    edge_rows = []
    for interval in _read_records(folder / "indicadores.xml", "interval"):
        begin, end = (float(interval.get(key)) for key in ("begin", "end"))
        for edge in interval.findall("edge"):
            if edge.get("id") in mapping:
                key = mapping[edge.get("id")]
                hourly = float(edge.get("entered", 0)) * 3600 / (end - begin)
                capacity = float(from_attrs[key].get("capacity", 0))
                edge_rows.append({"arco": key, "inicio [s]": begin, "fin [s]": end, "flujo [veh/h]": hourly,
                                  "densidad [veh/km]": float(edge.get("density", 0)),
                                  "velocidad [km/h]": 3.6 * float(edge.get("speed", 0)),
                                  "ocupación [%]": float(edge.get("occupancy", 0)),
                                  "tiempo [s]": float(edge.get("traveltime", 0)),
                                  "espera total [s]": float(edge.get("waitingTime", 0)),
                                  "v/c": hourly / capacity if capacity else None})
    queues = []
    for block in _read_records(folder / "colas.xml", "data"):
        for lane in block.iter("lane"):
            arc = mapping.get(lane.get("id", "").rsplit("_", 1)[0])
            if arc:
                queues.append({"arco": arc, "carril SUMO": lane.get("id"), "tiempo [s]": float(block.get("timestep", 0)),
                               "cola [m]": float(lane.get("queueing_length", 0))})
    routes = []
    for vehicle in _read_records(folder / "rutas.salida.xml", "vehicle"):
        route = vehicle.find("route")
        if route is not None:
            ids = [mapping[e] for e in route.get("edges", "").split() if e in mapping]
            routes.append({"vehículo": vehicle.get("id"), "salida [s]": float(vehicle.get("depart", 0)), "arcos": ids})
    statistics_row = {"programados": generated,
                      "insertados": sum(float(r.get("depart", -1)) >= 0 for r in _read_records(folder / "viajes.salida.xml", "tripinfo")),
                      "completados": sum(float(r.get("arrival", -1)) >= 0 for r in _read_records(folder / "viajes.salida.xml", "tripinfo")),
                      "completados después del calentamiento": len(trips)}
    for attribute, label in (("duration", "tiempo medio [s]"), ("waitingTime", "espera media [s]"),
                             ("timeLoss", "retraso medio [s]")):
        statistics_row[label] = statistics.mean(float(row.get(attribute, 0)) for row in trips) if trips else None
    return {"indicadores de corrida": statistics_row, "arcos por intervalo": edge_rows, "colas": queues, "rutas": routes}


def validate_config(config):
    limits = {"duration": (1, 2_000_000_000), "warmup": (0, 2_000_000_000), "interval": (1, 2_000_000_000),
              "runs": (1, 30), "iterations": (0, 100), "seed": (0, 2_000_000_000)}
    for field, (lo, hi) in limits.items():
        value = getattr(config, field)
        if type(value) is not int or not lo <= value <= hi:
            raise ValueError(f"{field}: introduce un entero entre {lo} y {hi}.")
    if not config.warmup < config.duration or config.interval > config.duration:
        raise ValueError("El precalentamiento debe ser menor que la duración y el intervalo no puede excederla.")
    if not all(type(getattr(config, field)) is bool for field in ("defaults", "animation", "marginal")):
        raise ValueError("defaults, animation y marginal deben ser booleanos.")
    if (not isinstance(config.vehicle_types, (list, tuple)) or not config.vehicle_types
            or not all(isinstance(item, dict) for item in config.vehicle_types)):
        raise ValueError("vehicle_types debe ser una lista de parámetros de vehículos.")
    if (not isinstance(config.connections, (list, tuple))
            or not all(isinstance(pair, (list, tuple)) and len(pair) == 2
                       and all(isinstance(edge, str) and edge.strip() for edge in pair) for pair in config.connections)):
        raise ValueError("connections debe contener pares de identificadores de arco.")


def run(installation, graph, demand, config, folder, *, log=print, cancelled=None):
    """Create the physical network once and run independent seeds or DUA replications."""
    validate_config(config)
    demand = list(demand)
    if not demand or not any(q > 0 for _, _, _, _, q in demand):
        raise ValueError("Ingrese demanda positiva para simular.")
    if config.iterations and installation.dua_script is None:
        raise ValueError("No se encontró tools/assign/duaIterate.py. Configure SUMO_HOME.")
    missing = {"netconvert", "duarouter", "sumo"} - installation.binaries.keys()
    if missing:
        raise ValueError("Faltan ejecutables de SUMO: " + ", ".join(sorted(missing)))
    graph = project.normalize(graph)
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    cancelled = cancelled or Event()
    environment = os.environ.copy()
    if installation.home:
        environment["SUMO_HOME"] = str(installation.home)
    for name in ("sumo", "duarouter"):
        environment[f"{name.upper()}_BINARY"] = installation.binaries[name]
    source, sink, mapping, assumptions = _physical(graph, demand, config, folder)
    net = [installation.binaries["netconvert"], "-n", "nodos.nod.xml", "-e", "arcos.edg.xml", "-o", "red.net.xml"]
    if config.connections:
        net += ["-x", "conexiones.con.xml"]
    _command(net, folder, environment, log, cancelled)
    runs = []
    for i in range(config.runs):
        location = folder / f"corrida-{i + 1:02}"
        location.mkdir()
        seed = config.seed + i
        log(f"Corrida {i + 1}/{config.runs} · semilla {seed}")
        generated = _demand_xml(location, config, demand, source, sink, seed)
        network = folder / "red.net.xml"
        route_path = location / "red.rou.xml"
        dynamic = []
        if config.iterations:
            command = [installation.python, str(installation.dua_script), "-n", str(network), "-t", "viajes.trips.xml",
                       "-e", str(config.duration), "-l", str(config.iterations), "-a", str(config.interval)]
            if config.marginal:
                command += ["--marginal-cost"]
            command += ["sumo--seed", str(seed), "duarouter--seed", str(seed)]
            _command(command, location, environment, log, cancelled)
            outputs = sorted(location.glob("[0-9][0-9][0-9]/tripinfo_*.xml"))
            for entry in outputs:
                durations = [float(row.get("duration")) for row in _read_records(entry, "tripinfo")
                             if float(row.get("depart", -1)) >= config.warmup]
                dynamic.append({"iteración": int(entry.parent.name), "completados": len(durations),
                                "tiempo medio [s]": statistics.mean(durations) if durations else None})
            candidates = sorted(location.glob("[0-9][0-9][0-9]/iteration_*.sumocfg"))
            if not candidates:
                raise RuntimeError("duaIterate.py terminó sin producir una configuración final.")
            final = candidates[-1]
            routes = ET.parse(final).find(".//route-files")
            route = final.parent / routes.attrib["value"] if routes is not None else None
            if route is None or not route.is_file():
                raise RuntimeError("No se encontraron las rutas finales de duaIterate.py.")
            if route.suffix == ".gz":
                with gzip.open(route, "rb") as source_route, route_path.open("wb") as converted:
                    shutil.copyfileobj(source_route, converted)
            else:
                shutil.copyfile(route, route_path)
        else:
            _command([installation.binaries["duarouter"], "-n", str(network), "-r", "viajes.trips.xml",
                      "-o", route_path.name, "--seed", str(seed)], location, environment, log, cancelled)
        extra = ET.Element("additional")
        ET.SubElement(extra, "edgeData", id="graphnet", file="indicadores.xml", begin=str(config.warmup),
                      period=str(config.interval), excludeEmpty="true")
        _xml(location / "indicadores.add.xml", extra)
        cfg = ET.Element("configuration")
        inputs = ET.SubElement(cfg, "input")
        for tag, val in (("net-file", "../red.net.xml"), ("route-files", route_path.name),
                         ("additional-files", "indicadores.add.xml")):
            ET.SubElement(inputs, tag, value=val)
        ET.SubElement(ET.SubElement(cfg, "time"), "end", value=str(config.duration))
        ET.SubElement(ET.SubElement(cfg, "random_number"), "seed", value=str(seed))
        _xml(location / "simulacion.sumocfg", cfg)
        cmd = [installation.binaries["sumo"], "-c", "simulacion.sumocfg", "--no-step-log",
               "--tripinfo-output", "viajes.salida.xml", "--tripinfo-output.write-unfinished",
               "--queue-output", "colas.xml", "--queue-output.period", str(config.interval),
               "--queue-output.skip-empty", "--vehroute-output", "rutas.salida.xml",
               "--summary-output", "resumen.xml", "--summary-output.period", str(config.interval)]
        if config.animation:
            cmd += ["--fcd-output", "animacion.xml", "--device.fcd.period", str(max(1, config.interval // 10))]
        _command(cmd, location, environment, log, cancelled)
        runs.append({"corrida": i + 1, "semilla": seed, "configuración": str(location / "simulacion.sumocfg"),
                     "asignación dinámica": dynamic, **_metrics(location, mapping, generated, config.warmup, graph)})
    aggregate = []
    for label in runs[0]["indicadores de corrida"]:
        values = [r["indicadores de corrida"][label] for r in runs if r["indicadores de corrida"][label] is not None]
        if values:
            n = len(values)
            mean = statistics.mean(values)
            sd = statistics.stdev(values) if n > 1 else None
            delta = float(student_t.ppf(0.975, n - 1)) * sd / math.sqrt(n) if sd is not None else None
            aggregate.append({"indicador": label, "n": n, "media": mean, "desviación estándar": sd,
                              "IC 95 % inferior": mean - delta if delta is not None else None,
                              "IC 95 % superior": mean + delta if delta is not None else None})
    return {"versión SUMO": version(installation), "supuestos": assumptions, "corridas": runs,
            "estadística": aggregate, "red física": str(folder / "red.net.xml"),
            "nota": "La estabilidad de tiempos de viaje en DUA no certifica equilibrio ni óptimo dinámico."}

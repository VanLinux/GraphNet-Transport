"""Scientific plots and an editable graph view embedded in Qt."""
from collections import defaultdict
import math
from pathlib import Path

from matplotlib import colormaps, font_manager, rcParams

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.colors import Normalize
from matplotlib.figure import Figure
from matplotlib.patches import FancyArrowPatch
import networkx as nx

from .project import graph_edges

_FONT_FILE = Path(__file__).parent / "fonts" / "lmroman10-regular.otf"
if _FONT_FILE.is_file():
    font_manager.fontManager.addfont(str(_FONT_FILE))
    rcParams["font.family"] = font_manager.FontProperties(fname=_FONT_FILE).get_name()
    rcParams["axes.unicode_minus"] = False


class Plot(FigureCanvasQTAgg):
    def __init__(self):
        figure = Figure(figsize=(5, 3.5), layout="constrained")
        super().__init__(figure)
        self.dark = False
        self.draw_function = None
        self._positions = None
        self._drag = None
        self._move = None
        self.mpl_connect("scroll_event", self.zoom)
        self.mpl_connect("button_press_event", self.pick)
        self.mpl_connect("button_release_event", self.drop)

    @property
    def palette(self):
        return ("#282828", "#ebdbb2", "#83a598", "#b8bb26") if self.dark else (
            "#fbf7ef", "#3c3836", "#427b72", "#076678")

    def repaint_theme(self, dark):
        self.dark = dark
        if self.draw_function:
            self.draw_function()

    def _axes(self, count=1):
        background, foreground, _, _ = self.palette
        self.figure.clear()
        self.figure.set_facecolor(background)
        self.figure.set_edgecolor(background)
        axes = self.figure.subplots(1, count, squeeze=False).ravel()
        for ax in axes:
            ax.set_facecolor(background)
            ax.tick_params(colors=foreground)
            ax.xaxis.label.set_color(foreground)
            ax.yaxis.label.set_color(foreground)
            ax.title.set_color(foreground)
            for spine in ax.spines.values():
                spine.set_color(foreground)
        return axes

    def network(self, graphs, *, results=None, highlighted=(), layout="Circular",
                labels=True, weights=True, arrows=True, indicator="flujo [veh/h]", move=None):
        self.draw_function = lambda: self.network(graphs, results=results, highlighted=highlighted, layout=layout,
                                                  labels=labels, weights=weights, arrows=arrows,
                                                  indicator=indicator, move=move)
        self._positions = None
        self._move = move
        axes = self._axes(len(graphs))
        _, fg, neutral, highlight = self.palette
        all_rows = [list(rows) for rows in results] if results else [[] for _ in graphs]
        values = [row[indicator] for rows in all_rows for row in rows
                  if isinstance(row.get(indicator), (int, float))]
        maximum = max(values, default=1) or 1
        minimum = min(0, min(values, default=0))
        scale = Normalize(minimum, maximum) if maximum != minimum else Normalize(0, 1)
        cmap = colormaps["GnBu" if not self.dark else "PuBuGn_r"]
        for graph, rows, ax in zip(graphs, all_rows, axes):
            ax.set_axis_off()
            ax.set_title(graph.graph.get("name", "Grafo"))
            if not graph:
                continue
            if len(graph) > 150 or graph.number_of_edges() > 400:
                ax.text(0.5, 0.5, "La vista interactiva admite 150 nodos y 400 arcos.", color=fg,
                        ha="center", va="center", transform=ax.transAxes)
                continue
            positions = nx.spring_layout(graph, seed=17, weight=None) if layout == "Fuerzas" else nx.circular_layout(graph)
            for key, data in graph.nodes(data=True):
                if "x" in data and "y" in data:
                    positions[key] = (float(data["x"]), float(data["y"]))
            if len(graphs) == 1:
                self._positions = ax, positions
            rows_by_arc = {str(row["arco"]): row for row in rows if "arco" in row}
            groups = defaultdict(list)
            for u, v, key, data in graph_edges(graph):
                groups[frozenset((u, v))].append((u, v, key, data))
            flow_max = max((r.get("flujo [veh/h]", 0) for r in rows), default=0)
            for group in groups.values():
                for i, (u, v, key, data) in enumerate(group):
                    x, y = positions[u]
                    xx, yy = positions[v]
                    record = rows_by_arc.get(str(data.get("id", key)), {})
                    val = record.get(indicator)
                    if val is None:
                        color = highlight if (u, v) in highlighted or (not graph.is_directed() and (v, u) in highlighted) else neutral
                    else:
                        color = cmap(scale(val))
                    flow = record.get("flujo [veh/h]", 0)
                    weight = 1.25 + 4 * (flow / flow_max if flow_max else 0)
                    direction = 1 if group[0][:2] == (u, v) else -1
                    curve = direction * (i - (len(group) - 1) / 2) * 0.32
                    if u == v:
                        offset = 0.06 * i
                        x, xx, yy = x - 0.033 - offset, x + 0.033 + offset, y + 0.035
                        curve = -2.4
                    edge = FancyArrowPatch((x, y), (xx, yy), color=color, linewidth=weight, zorder=2,
                                           arrowstyle="-|>" if graph.is_directed() and arrows else "-",
                                           shrinkA=7 if u != v else 0, shrinkB=8 if u != v else 0,
                                           mutation_scale=11, connectionstyle=f"arc3,rad={curve}")
                    ax.add_patch(edge)
                    name = data.get("name", data.get("id", "")) if labels else ""
                    value = f"{val:.4g}" if isinstance(val, (int, float)) else (
                        f"{float(data.get('weight', 1)):.4g}" if weights else "")
                    if name or value:
                        xd, yd = xx - x, yy - y
                        lx, ly = (x + xx) / 2 + curve * yd / 2, (y + yy) / 2 - curve * xd / 2
                        if u == v:
                            ly = y + 0.14 + 0.08 * i
                        ax.text(lx, ly, " ".join(x for x in (str(name), value) if x), color=fg, fontsize=8,
                                ha="center", va="center", zorder=3, bbox={"facecolor": self.palette[0],
                                                                           "alpha": 0.8, "edgecolor": "none", "pad": 0.7})
            xs, ys = zip(*positions.values())
            ax.scatter(xs, ys, color=neutral, s=128, zorder=4)
            if labels:
                for k, (x, y) in positions.items():
                    ax.annotate(graph.nodes[k].get("name", k), (x, y), xytext=(0, 10), textcoords="offset points",
                                color=fg, fontsize=10, ha="center", weight="bold", zorder=5)
            ax.margins(0.24)
            ax.set_aspect("equal", adjustable="datalim")
        if values:
            from matplotlib.cm import ScalarMappable
            bar = self.figure.colorbar(ScalarMappable(norm=scale, cmap=cmap), ax=list(axes), shrink=0.75)
            bar.set_label(indicator, color=fg)
            bar.ax.tick_params(colors=fg)
        self.draw_idle()

    def series(self, series, title, xlabel, ylabel):
        self.draw_function = lambda: self.series(series, title, xlabel, ylabel)
        self._positions = None
        ax, = self._axes()
        _, fg, first, second = self.palette
        for i, (label, x, y) in enumerate(series):
            ax.plot(x, [math.nan if val is None else val for val in y], label=label,
                    color=(first, second, "#b16286", "#d65d0e")[i % 4], marker="." if len(x) < 70 else None)
        ax.set(title=title, xlabel=xlabel, ylabel=ylabel)
        ax.grid(alpha=0.2)
        if series:
            ax.legend(facecolor=self.palette[0], labelcolor=fg)
        self.draw_idle()

    def zoom(self, event):
        if not self._positions or event.inaxes is not self._positions[0] or event.xdata is None:
            return
        ax = event.inaxes
        factor = 0.82 if event.button == "up" else 1 / 0.82
        for values, center, setter in ((ax.get_xlim(), event.xdata, ax.set_xlim),
                                        (ax.get_ylim(), event.ydata, ax.set_ylim)):
            setter(*(center + (value - center) * factor for value in values))
        self.draw_idle()

    def pick(self, event):
        self._drag = None
        if not self._positions or not self._move or event.inaxes is not self._positions[0] or event.button != 1:
            return
        ax, positions = self._positions
        for name, pos in positions.items():
            if math.dist(ax.transData.transform(pos), (event.x, event.y)) < 14:
                self._drag = name
                break

    def drop(self, event):
        if self._drag is not None and self._positions and event.inaxes is self._positions[0] and event.xdata is not None:
            self._move(self._drag, event.xdata, event.ydata)
        self._drag = None

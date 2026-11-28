"""Searchable offline input templates with read-only previews."""
from pathlib import Path
from unicodedata import combining, normalize

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QPushButton, QSplitter, QTabWidget, QTableWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .graph_editor import fill
from .templates import CATALOG, write_bundle
from .visuals import Plot


def searchable(text):
    return "".join(char for char in normalize("NFD", text.casefold()) if not combining(char))


class TemplatesPage(QWidget):
    def __init__(self, use_template, status):
        super().__init__()
        self.use_template = use_template
        self.status = status
        self.template = None
        self.items = {}
        self.target = None

        library = QWidget()
        left = QVBoxLayout(library)
        self.search = QLineEdit(placeholderText="Filtrar por nombre, categoría o formato")
        self.search.textChanged.connect(self.filter)
        left.addWidget(self.search)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Plantilla", "Formato"])
        self.tree.currentItemChanged.connect(self.change_selection)
        self.tree.setIndentation(14)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        left.addWidget(self.tree, 1)
        groups = {}
        for entry in CATALOG.values():
            if entry.category not in groups:
                groups[entry.category] = QTreeWidgetItem(self.tree, [entry.category])
            category = groups[entry.category]
            key = (entry.category, entry.group)
            if key not in groups:
                groups[key] = QTreeWidgetItem(category, [entry.group])
            item = QTreeWidgetItem(groups[key], [entry.name, entry.extension])
            item.setData(0, Qt.ItemDataRole.UserRole, entry.key)
            item.setToolTip(0, entry.name)
            self.items[entry.key] = item
        self.tree.expandAll()

        preview = QWidget()
        right = QVBoxLayout(preview)
        self.title = QLabel(wordWrap=True)
        self.title.setObjectName("sectionTitle")
        right.addWidget(self.title)
        self.tabs = QTabWidget()
        self.description = QPlainTextEdit(readOnly=True)
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.content = QPlainTextEdit(readOnly=True, lineWrapMode=QPlainTextEdit.LineWrapMode.NoWrap)
        self.plot = Plot()
        for widget, title in ((self.description, "Descripción"), (self.table, "Tabla"),
                              (self.content, "Contenido del archivo"), (self.plot, "Grafo")):
            self.tabs.addTab(widget, title)
        right.addWidget(self.tabs, 1)

        self.download = QPushButton("Descargar plantilla")
        self.copy = QPushButton("Copiar contenido")
        self.use = QPushButton("Usar plantilla")
        all_button = QPushButton("Descargar todas")
        for row in ((self.download, self.copy), (self.use, all_button)):
            actions = QHBoxLayout()
            for button in row:
                actions.addWidget(button)
            actions.addStretch()
            right.addLayout(actions)
        self.download.clicked.connect(self.save)
        self.copy.clicked.connect(self.copy_content)
        self.use.clicked.connect(self.use_selected)
        all_button.clicked.connect(self.save_all)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.addWidget(library)
        split.addWidget(preview)
        split.setSizes([280, 650])
        split.setStretchFactor(1, 1)
        layout = QVBoxLayout(self)
        layout.addWidget(split)
        self.tree.setCurrentItem(next(iter(self.items.values())))

    def change_selection(self, item, previous):
        del previous
        key = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        self.template = CATALOG.get(key)
        for button in (self.download, self.copy, self.use):
            button.setEnabled(self.template is not None)
        if self.template is None:
            self.title.setText("Selecciona una plantilla")
            self.description.clear()
            self.content.clear()
            fill(self.table, [])
            self.tabs.setTabVisible(1, False)
            self.tabs.setTabVisible(2, False)
            self.tabs.setTabVisible(3, False)
            return
        entry = self.template
        self.title.setText(f"{entry.name} · {entry.filename}")
        self.description.setPlainText(f"{entry.tool}\n\n{entry.details}\n\nArchivo en UTF-8.")
        self.content.setPlainText(entry.content)
        rows = entry.table()
        fill(self.table, rows)
        graphs = entry.graphs()
        self.tabs.setTabVisible(1, bool(rows))
        self.tabs.setTabVisible(2, True)
        self.tabs.setTabVisible(3, bool(graphs))
        if graphs:
            self.plot.network(graphs)

    def filter(self, text):
        query = searchable(text).split()
        current = self.tree.currentItem()
        visible = []
        for key, item in self.items.items():
            entry = CATALOG[key]
            terms = searchable(f"{entry.name} {entry.category} {entry.group} {entry.filename}")
            visible_item = all(word in terms for word in query)
            item.setHidden(not visible_item)
            if visible_item:
                visible.append(item)
        root = self.tree.invisibleRootItem()
        for i in range(root.childCount()):
            category = root.child(i)
            for j in range(category.childCount()):
                group = category.child(j)
                group.setHidden(all(group.child(k).isHidden() for k in range(group.childCount())))
            category.setHidden(all(category.child(j).isHidden() for j in range(category.childCount())))
        if query:
            self.tree.expandAll()
        if current not in visible:
            self.tree.setCurrentItem(visible[0] if visible else None)

    def select(self, key):
        if key in self.items:
            self.search.clear()
            self.tree.setCurrentItem(self.items[key])
            self.tree.scrollToItem(self.items[key])
            self.tabs.setCurrentIndex(0)

    def save(self):
        entry = self.template
        if entry is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Descargar plantilla", entry.filename, f"Archivo (*{entry.extension})")
        if path:
            target = Path(path)
            if target.suffix.lower() != entry.extension:
                target = target.with_name(target.name + entry.extension)
            try:
                target.write_bytes(entry.content.encode("utf-8"))
                self.status(f"Plantilla guardada en {target}", 5000)
            except OSError as exc:
                QMessageBox.warning(self, "Descargar plantilla", str(exc))

    def copy_content(self):
        if self.template:
            QApplication.clipboard().setText(self.template.content)
            self.status("Contenido de la plantilla copiado", 5000)

    def use_selected(self):
        if self.template:
            self.use_template(self.template, self.target)

    def save_all(self):
        path, _ = QFileDialog.getSaveFileName(self, "Descargar todas", "plantillas-graphnet.zip", "ZIP (*.zip)")
        if path:
            target = Path(path)
            if target.suffix.lower() != ".zip":
                target = target.with_name(target.name + ".zip")
            try:
                write_bundle(target)
                self.status(f"Biblioteca guardada en {target}", 5000)
            except OSError as exc:
                QMessageBox.warning(self, "Descargar plantillas", str(exc))

"""Editable form for the parameters implemented by the SUMO adapter."""
from dataclasses import asdict, replace
import json
import math

from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget)

from .csv_io import number
from .sumo_adapter import Simulation, validate_config
from .tabular import CsvTable


class SimulationForm(QWidget):
    numeric_fields = (
        ("duration", "Duración [s]", 1, 2_000_000_000), ("warmup", "Precalentamiento [s]", 0, 2_000_000_000),
        ("interval", "Intervalo de evaluación [s]", 1, 2_000_000_000), ("seed", "Semilla", 0, 2_000_000_000),
        ("runs", "Corridas", 1, 30), ("iterations", "Iteraciones dinámicas", 0, 100),
    )

    def __init__(self):
        super().__init__()
        self.extras = Simulation()
        self.invalid_text = None
        self.fields = {}
        self.form = QFormLayout(self)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        for name, label, lower, upper in self.numeric_fields:
            field = QLineEdit()
            field.setValidator(QIntValidator(lower, upper, field))
            self.fields[name] = field
            self.form.addRow(label, field)
        self.defaults = QCheckBox("Estimar geometría si faltan datos")
        self.animation = QCheckBox("Guardar trayectorias para animación")
        self.form.addRow(self.defaults)
        self.form.addRow(self.animation)
        advanced = QPushButton("Vehículos, conexiones y JSON…")
        advanced.setProperty("advanced", True)
        advanced.clicked.connect(self.edit_advanced)
        self.form.addRow(advanced)
        self.load_config(self.extras)

    def set_dynamic(self, enabled):
        field = self.fields["iterations"]
        self.form.setRowVisible(field, enabled)
        if enabled and field.text() in ("0", ""):
            field.setText("10")

    def config(self, *, dynamic=None):
        if self.invalid_text is not None:
            raise ValueError("Corrige la configuración JSON guardada en «Vehículos, conexiones y JSON».")
        values = {}
        for name, label, lower, upper in self.numeric_fields:
            text = self.fields[name].text()
            if not text or not lower <= int(text) <= upper:
                raise ValueError(f"{label}: introduce un entero entre {lower} y {upper}.")
            values[name] = int(text)
        if dynamic is False:
            values["iterations"] = 0
        elif dynamic is True and not values["iterations"]:
            raise ValueError("La asignación dinámica requiere al menos una iteración.")
        return replace(self.extras, **values, defaults=self.defaults.isChecked(), animation=self.animation.isChecked())

    def load_config(self, config):
        self.extras = config
        self.invalid_text = None
        for name, field in self.fields.items():
            field.setText(str(getattr(config, name)))
        self.defaults.setChecked(config.defaults)
        self.animation.setChecked(config.animation)

    def toPlainText(self):
        if self.invalid_text is not None:
            return self.invalid_text
        data = asdict(self.extras)
        data.update({name: int(field.text()) if field.text() else "" for name, field in self.fields.items()})
        data.update(defaults=self.defaults.isChecked(), animation=self.animation.isChecked())
        return json.dumps(data, indent=2, ensure_ascii=False)

    def setPlainText(self, text):
        try:
            config = Simulation(**json.loads(text))
            validate_config(config)
            self.load_config(config)
        except (TypeError, ValueError):
            self.invalid_text = text

    def edit_advanced(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Configuración avanzada SUMO")
        dialog.resize(570, 430)
        layout = QVBoxLayout(dialog)
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)
        fields = ("id", "share", "vClass", "length", "minGap", "maxSpeed", "accel", "decel")
        vehicles = CsvTable(("ID", "Proporción", "Clase SUMO", "Longitud [m]", "Distancia mínima [m]",
                             "Vel. máxima [m/s]", "Acel. [m/s²]", "Desacel. [m/s²]"))
        vehicles.set_rows([[record.get(key, "") for key in fields] for record in self.extras.vehicle_types
                           if isinstance(record, dict)])
        tabs.addTab(vehicles, "Vehículos")
        connections = CsvTable(("Arco de origen", "Arco de destino"))
        connections.set_rows(list(self.extras.connections))
        connections.setToolTip("Vacía: netconvert deduce conexiones. Al indicar pares se usan los arcos indicados.")
        tabs.addTab(connections, "Conexiones")
        editor = QPlainTextEdit(self.toPlainText())
        tabs.addTab(editor, "JSON avanzado")
        if self.invalid_text is not None:
            tabs.setCurrentWidget(editor)
        error = QLabel()
        error.setWordWrap(True)
        layout.addWidget(error)
        vehicles.on_error = connections.on_error = lambda exc: error.setText(str(exc))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(buttons)
        previous_json = editor.toPlainText()
        previous_vehicles = vehicles.toPlainText()
        previous_connections = connections.toPlainText()

        def apply():
            try:
                json_changed = editor.toPlainText() != previous_json
                tables_changed = (vehicles.toPlainText() != previous_vehicles or
                                  connections.toPlainText() != previous_connections)
                if json_changed and tables_changed:
                    raise ValueError("Edita el JSON o las tablas en una sola operación.")
                if json_changed or not tables_changed:
                    config = Simulation(**json.loads(editor.toPlainText()))
                else:
                    config = self.config()
                    existing = {data["id"]: data for data in config.vehicle_types}
                    types = []
                    for i, row in enumerate(vehicles.rows(), 1):
                        key = row[0]
                        data = {k: v for k, v in existing.get(key, {}).items() if k not in fields}
                        for field, value in zip(fields, row):
                            if value:
                                data[field] = value if field in ("id", "vClass") else number(value, f"Fila {i}, {field}")
                        types.append(data)
                    config = replace(config, vehicle_types=tuple(types), connections=tuple(tuple(row) for row in connections.rows()))
                validate_config(config)
                identifiers = [item.get("id") for item in config.vehicle_types]
                shares = [float(item.get("share", 0)) for item in config.vehicle_types]
                if (not all(isinstance(k, str) and k.strip() for k in identifiers)
                        or len(identifiers) != len(set(identifiers))
                        or not all(math.isfinite(v) and v >= 0 for v in shares) or not sum(shares)):
                    raise ValueError("Los vehículos necesitan IDs únicos y proporciones no negativas con suma positiva.")
            except (ValueError, TypeError, KeyError) as exc:
                error.setText(f"Configuración inválida · {exc}")
                return
            self.load_config(config)
            dialog.accept()

        buttons.accepted.connect(apply)
        buttons.rejected.connect(dialog.reject)
        dialog.exec()

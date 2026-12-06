"""Captura y vista previa del reparto sin mutar el proyecto abierto."""

from collections import defaultdict
from dataclasses import replace
from math import isclose

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from hcnet.domain.calculations import CalculationError, calculate_intersection
from hcnet.domain.lane_distribution import (
    FRACTION_TOLERANCE,
    METHOD_LABELS,
    lane_movements,
    lane_usage,
)
from hcnet.domain.models import IntersectionProject, LaneAllocation
from hcnet.ui.charts import IntersectionSketch


def metric(value: float | None, digits: int = 1, *, grouped: bool = False) -> str:
    return "—" if value is None else format(value, f"{',' if grouped else ''}.{digits}f")


class SharedLanesDialog(QDialog):
    def __init__(self, project: IntersectionProject, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Configurar carriles compartidos")
        self.resize(1000, 670)
        self.project = project
        self.profiles = {group: moves.copy() for group, moves in project.lane_allocations.items()}
        self.moves = lane_movements(project)
        self.uses = lane_usage(self.moves)
        self.branch = QComboBox()
        self.movement = QComboBox()
        self.method = QComboBox()
        self.units = QComboBox()
        self.source = QComboBox()
        self.split = QCheckBox("Confirmar aforo parcial independiente si el O–D aparece repetido")
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.validation = QLabel()
        self.validation.setWordWrap(True)
        self.preview = QLabel()
        self.preview.setWordWrap(True)
        self._building = False
        self._current_units = "percent"
        self._cells: dict[int, QDoubleSpinBox] = {}
        for name in project.active_branches:
            self.branch.addItem(f"{name.code} · {name.approach_label}", name.code)
        for key in ("balanced", "uniform", "manual"):
            self.method.addItem(METHOD_LABELS[key], key)
        self.units.addItem("Porcentaje del movimiento", "percent")
        self.units.addItem("Aforo por carril (veh/h)", "volume")
        for source in ("Observado", "Escenario teórico", "Manual sin aforo declarado"):
            self.source.addItem(source)

        self.lanes = QTableWidget(0, 6)
        self.lanes.setHorizontalHeaderLabels(
            ["Carril", "Movimientos permitidos", "Operación del carril",
             "Reparto o aforo", "Demanda total", "Fase · Capacidad · X"],
        )
        self.lanes.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.lanes.verticalHeader().hide()
        header = self.lanes.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel,
        )
        self.apply = self.buttons.button(QDialogButtonBox.StandardButton.Apply)
        self.apply.setText("Aplicar")
        self.buttons.rejected.connect(self.reject)
        self.apply.clicked.connect(self.accept)

        form = QFormLayout()
        for label, widget in (
            ("Ramal", self.branch), ("Movimiento", self.movement), ("Método", self.method),
            ("Captura manual en", self.units), ("Procedencia", self.source),
        ):
            form.addRow(label, widget)
        form.addRow(self.split)
        sketch = IntersectionSketch(compact=True)
        sketch.set_project(project)
        header_layout = QHBoxLayout()
        header_layout.addLayout(form, 3)
        header_layout.addWidget(sketch, 1)
        layout = QVBoxLayout(self)
        layout.addLayout(header_layout)
        layout.addWidget(self.summary)
        layout.addWidget(self.lanes, 1)
        layout.addWidget(self.validation)
        layout.addWidget(self.preview)
        layout.addWidget(self.buttons)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._preview)
        self.branch.currentIndexChanged.connect(self._load_branch)
        self.movement.currentIndexChanged.connect(self._load_movement)
        self.method.currentIndexChanged.connect(self._edited)
        self.source.currentIndexChanged.connect(self._edited)
        self.split.toggled.connect(self._edited)
        self.units.currentIndexChanged.connect(self._convert_units)
        self._load_branch()
        for row in range(self.branch.count()):
            if any(code == self.branch.itemData(row) and len(turns) > 1
                   for (code, _), turns in self.uses.items()):
                self.branch.setCurrentIndex(row)
                break

    def _load_branch(self) -> None:
        code = self.branch.currentData()
        self.movement.blockSignals(True)
        self.movement.clear()
        for move in self.moves:
            if move.group.origin_branch == code and "/" not in move.demand.destination:
                self.movement.addItem(
                    f"{code} → {move.demand.destination} · fase {move.group.signal_phase} · "
                    f"{move.group.identifier}", move,
                )
        self.movement.blockSignals(False)
        self._load_movement()

    def _load_movement(self) -> None:
        self._building = True
        branch = self.project.branch(self.branch.currentData())
        if branch is None:
            self._building = False
            return
        move = self.movement.currentData()
        profile = (
            self.profiles.get(move.key[0], {}).get(move.key[1], LaneAllocation())
            if move else LaneAllocation()
        )
        self.method.setCurrentIndex(max(0, self.method.findData(profile.method)))
        self._current_units = "volume" if profile.reference_volume is not None else "percent"
        self.units.setCurrentIndex(self.units.findData(self._current_units))
        self.source.setCurrentText(profile.source or "Manual sin aforo declarado")
        self.split.setChecked(profile.confirmed_split)
        self.lanes.clearContents()
        self.lanes.setRowCount(branch.inbound_lanes)
        self._cells = {}
        for i in range(1, branch.inbound_lanes + 1):
            users = self.uses.get((branch.code, i), [])
            kinds = {m.group.signal_phase for m in users}
            classification = (
                "Compartido entre fases" if len(kinds) > 1 else
                "Compartido en una fase" if len(users) > 1 else
                "Exclusivo" if users else "Sin asignar"
            )
            text = "; ".join(f"→ {m.demand.destination} F{m.group.signal_phase} "
                             f"({m.demand.operation.lower()})" for m in users)
            for col, value in enumerate((str(i), text, classification)):
                self.lanes.setItem(i - 1, col, QTableWidgetItem(value))
            if move and i in move.lanes:
                control = QDoubleSpinBox()
                control.setDecimals(6)
                control.setRange(0, 1e9)
                fraction = profile.shares.get(i, 0) if profile.shares else 1 / len(move.lanes)
                scale = profile.reference_volume if self._current_units == "volume" else 100
                control.setValue(fraction * scale)
                control.setKeyboardTracking(False)
                control.valueChanged.connect(self._edited)
                self.lanes.setCellWidget(i - 1, 3, control)
                self._cells[i] = control
        self._building = False
        self._show_edit_state()
        self._preview()

    def _show_edit_state(self) -> None:
        move = self.movement.currentData()
        manual = bool(move and self.method.currentData() == "manual")
        self.method.setEnabled(move is not None)
        self.split.setEnabled(move is not None)
        self.source.setEnabled(manual)
        self.units.setEnabled(manual and move.demand.volume > 0)
        for control in self._cells.values():
            control.setEnabled(manual)

    def _convert_units(self) -> None:
        if self._building:
            return
        move = self.movement.currentData()
        if not move or move.demand.volume <= 0:
            return
        units = self.units.currentData()
        factor = move.demand.volume / 100
        self._building = True
        for box in self._cells.values():
            box.setValue(box.value() * (factor if units == "volume" else 1 / factor))
        self._current_units = units
        self._building = False
        self._edited()

    def _edited(self) -> None:
        move = self.movement.currentData()
        if self._building or move is None:
            return
        self._show_edit_state()
        identifier, destination = move.key
        method = self.method.currentData()
        confirmation = self.split.isChecked()
        profile = LaneAllocation(method=method, confirmed_split=confirmation)
        if method == "manual":
            volume = self._current_units == "volume" and move.demand.volume > 0
            scale = move.demand.volume if volume else 100.0
            profile = replace(profile, shares={
                i: box.value() / scale for i, box in self._cells.items()
            }, source=self.source.currentText(), reference_volume=scale if volume else None)
        if profile == LaneAllocation():
            if identifier in self.profiles:
                self.profiles[identifier].pop(destination, None)
                if not self.profiles[identifier]:
                    del self.profiles[identifier]
        else:
            self.profiles.setdefault(identifier, {})[destination] = profile
        self.timer.start(130)
        self._validate_manual()

    def _validate_manual(self) -> bool:
        invalid = []
        for move in self.moves:
            profile = self.profiles.get(move.key[0], {}).get(move.key[1])
            if not profile or profile.method != "manual":
                continue
            total = sum(profile.shares.values())
            if (
                not set(profile.shares) <= set(move.lanes)
                or not all(0 <= p <= 1 for p in profile.shares.values())
                or not isclose(total, 1, rel_tol=0, abs_tol=FRACTION_TOLERANCE)
                or (profile.reference_volume is not None and not isclose(
                    profile.reference_volume, move.demand.volume, rel_tol=FRACTION_TOLERANCE,
                    abs_tol=FRACTION_TOLERANCE,
                ))
            ):
                invalid.append(f"{move.label} · suma {100 * total:.3f} %")
        self.validation.setText("Corrige aforo y elegibilidad: " + "; ".join(invalid)
                                if invalid else "")
        self.apply.setEnabled(not invalid)
        return not invalid

    def _preview(self) -> None:
        code = self.branch.currentData()
        move = self.movement.currentData()
        if code is None:
            return
        branch = self.project.branch(code)
        for i in range(branch.inbound_lanes):
            for col in (4, 5):
                self.lanes.setItem(i, col, QTableWidgetItem("—"))
        members = [m for m in self.moves if m.group.origin_branch == code]
        total = sum(m.demand.volume for m in members)
        self.summary.setText(f"Ramal {code} · {branch.inbound_lanes} carriles físicos · "
                             f"{total:,.1f} veh/h observados")
        if not self._validate_manual():
            self.preview.setText("El reparto manual debe completar 100 % del aforo del movimiento.")
            return
        try:
            result = calculate_intersection(replace(self.project, lane_allocations=self.profiles))
        except CalculationError as exc:
            self.preview.setText("Vista previa: " + exc.messages[0])
            return
        by_lane = defaultdict(float)
        allocations = {}
        for row in result.lane_distribution:
            if row.origin == code:
                by_lane[row.lane] += row.observed
                if move and (row.group_id, row.destination) == move.key:
                    allocations[row.lane] = row.fraction
        if self.method.currentData() != "manual":
            self._building = True
            scale = move.demand.volume if move and self._current_units == "volume" else 100
            for i, control in self._cells.items():
                if i in allocations:
                    control.setValue(allocations[i] * scale)
            self._building = False
        for i in range(1, branch.inbound_lanes + 1):
            self.lanes.setItem(i - 1, 4, QTableWidgetItem(f"{by_lane[i]:.1f} veh/h"))
            service = [f"F{r.phase}: {r.capacity:.1f} veh/h · {r.saturation:.3f}"
                       + (" †" if r.conditional else "") for r in result.physical_lanes
                       if r.origin == code and r.lane == i]
            self.lanes.setItem(i - 1, 5, QTableWidgetItem(" | ".join(service) or "—"))
        self.preview.setText("Automático y uniforme son estimaciones. † Cota sin bloqueo entre "
                             "fases. Los carriles exclusivos sin reparto explícito conservan "
                             "el cálculo por grupo.")

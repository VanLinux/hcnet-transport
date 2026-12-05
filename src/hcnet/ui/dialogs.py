"""Diálogos de edición y metadatos."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from hcnet.domain.calibration import empirical_multiplier
from hcnet.domain.models import IntersectionProject, LaneGroupInput, MovementInput, SignalHeadInput
from hcnet.domain.signals import active_group, head_problems, synchronize_heads
from hcnet.ui.calibration import CalibrationDialog


def _double_spin(
    minimum: float,
    maximum: float,
    decimals: int,
    step: float,
    suffix: str = "",
) -> QDoubleSpinBox:
    field = QDoubleSpinBox()
    field.setRange(minimum, maximum)
    field.setDecimals(decimals)
    field.setSingleStep(step)
    field.setSuffix(suffix)
    field.setKeyboardTracking(False)
    return field


class LaneGroupDialog(QDialog):
    """Formulario completo para un grupo de carriles."""

    def __init__(
        self,
        group: LaneGroupInput | None = None,
        cycle_length_s: float = 90.0,
        project: IntersectionProject | None = None,
        parent: QWidget | None = None,
        *,
        origin: str = "A",
    ) -> None:
        super().__init__(parent)
        self._source = group or LaneGroupInput(
            volume_veh_h=0, origin_branch=origin, destination_branches=(), approach="",
        )
        self._legacy = group is not None and not group.movements
        self._use_demand = not self._legacy
        self._route_origin = ""
        self._route_controls = {}
        self._saved_routes: dict[tuple[str, str], MovementInput] = {}
        for move in self._source.movements:
            self._saved_routes[self._source.origin_branch, move.destination] = move
        if self._legacy and len(self._source.destination_branches) == 1:
            dest = self._source.destination_branches[0]
            self._saved_routes[self._source.origin_branch, dest] = MovementInput(
                dest, self._source.volume_veh_h, self._source.peak_hour_factor,
                self._source.heavy_vehicles_percent,
            )
        self._cycle_length_s = cycle_length_s
        self._has_geometry = project is not None
        self._project = project or IntersectionProject(cycle_length_s=cycle_length_s)
        self.setWindowTitle("Grupo de carriles")
        self.setModal(True)
        available = self.screen().availableGeometry()
        self.resize(min(690, available.width() - 24), min(650, available.height() - 50))
        self._build_ui()
        self._set_values(self._source)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(12)

        title = QLabel("Datos del grupo de carriles")
        title.setObjectName("pageTitle")
        root.addWidget(title)
        subtitle = QLabel(
            "Define la demanda, geometría y ajustes operacionales. "
            "Los factores avanzados son adimensionales."
        )
        subtitle.setObjectName("pageSubtitle")
        subtitle.setWordWrap(True)
        root.addWidget(subtitle)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._basic_tab(), "Datos básicos")
        self.tabs.addTab(self._adjustments_tab(), "Avanzado")
        self.tabs.addTab(self._notes_tab(), "Notas")
        root.addWidget(self.tabs, 1)
        calibration = QPushButton("Factores de ajuste y calibración…")
        calibration.clicked.connect(self._open_calibration)
        root.addWidget(calibration)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Guardar grupo")
        buttons.button(QDialogButtonBox.StandardButton.Save).setObjectName("primaryButton")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self._accept_if_valid)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _basic_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        identity = QGroupBox("Origen, destino y carriles")
        identity_form = QFormLayout(identity)
        self.origin = QComboBox()
        for branch in self._project.active_branches:
            self.origin.addItem(branch.label, branch.code)
        self.destinations = QListWidget()
        self.destinations.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.destinations.setMaximumHeight(92)
        self.destinations.itemSelectionChanged.connect(self._show_active_demand)
        self.lane_indices = QListWidget()
        self.lane_indices.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.lane_indices.setMaximumHeight(92)
        self.phase = QSpinBox()
        self.phase.setRange(1, 16)
        identity_form.addRow("Ramal de origen:", self.origin)
        identity_form.addRow("Ramal(es) de destino:", self.destinations)
        identity_form.addRow("Carril(es) de entrada:", self.lane_indices)
        if not self._project.phases:
            identity_form.addRow("Fase semafórica:", self.phase)
        self.origin.currentIndexChanged.connect(self._refresh_route_options)
        layout.addWidget(identity)

        demand_box = QGroupBox("Demanda y señal")
        demand_form = QFormLayout(demand_box)
        self.volume = _double_spin(0, 20000, 1, 10, " veh/h")
        self.green = _double_spin(0.1, 600, 1, 1, " s")
        self.green.setToolTip(
            f"Debe ser menor que la longitud de ciclo actual ({self._cycle_length_s:.1f} s)."
        )
        self.phf = _double_spin(0.01, 1.0, 3, 0.01)
        if not self._project.phases:
            demand_form.addRow("Verde efectivo, g:", self.green)
        self.route_forms = QVBoxLayout()
        demand_form.addRow(self.route_forms)
        if self._legacy and len(self._source.destination_branches) > 1:
            notice = QLabel(
                f"Aforo histórico del grupo: {self._source.volume_veh_h:g} veh/h. "
                "Distribúyelo entre los movimientos al guardar."
            )
            notice.setWordWrap(True)
            demand_form.addRow(notice)
        layout.addWidget(demand_box)

        operation_box = QGroupBox("Recorrido y cola")
        operation_form = QFormLayout(operation_box)
        self.free_speed = _double_spin(1, 180, 1, 5, " km/h")
        self.approach_length = _double_spin(1, 10000, 1, 10, " m")
        self.vehicle_spacing = _double_spin(3, 20, 2, 0.5, " m/veh")
        operation_form.addRow("Velocidad de flujo libre:", self.free_speed)
        operation_form.addRow("Longitud de aproximación:", self.approach_length)
        operation_form.addRow("Espaciamiento medio en cola:", self.vehicle_spacing)
        layout.addWidget(operation_box)

        base_box = QGroupBox("Condiciones base")
        base_form = QFormLayout(base_box)
        self.s0 = _double_spin(500, 3000, 0, 50, " pc/h/carril")
        self.heavy = _double_spin(0, 100, 1, 1, " %")
        self.heavy_equivalency = _double_spin(1, 5, 2, 0.1)
        self.width = _double_spin(2.4, 4.8, 2, 0.1, " m")
        self.grade = _double_spin(-10, 10, 2, 0.5, " %")
        base_form.addRow("Flujo de saturación base, s₀:", self.s0)
        base_form.addRow("Vehículos pesados:", self.heavy)
        base_form.addRow("Equivalencia de pesados, Eₜ:", self.heavy_equivalency)
        base_form.addRow("Ancho de carril:", self.width)
        base_form.addRow("Pendiente (+ ascenso):", self.grade)
        layout.addWidget(base_box)
        layout.addStretch()
        return _scrollable(page)

    def _adjustments_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        saturation = QGroupBox("Ajustes del flujo de saturación")
        form = QFormLayout(saturation)
        self.f_lu = _double_spin(0.05, 1.5, 3, 0.01)
        self.parking = _double_spin(0, 1000, 1, 1, " maniobras/h")
        self.buses = _double_spin(0, 1000, 1, 1, " bloqueos/h")
        self.f_area = _double_spin(0.05, 1.5, 3, 0.01)
        self.f_turn = _double_spin(0.05, 1.5, 3, 0.01)
        form.addRow("Utilización de carriles, fLU:", self.f_lu)
        form.addRow("Estacionamiento, Nm:", self.parking)
        form.addRow("Paradas/bloqueos de autobús, Nb:", self.buses)
        form.addRow("Tipo de área, fa:", self.f_area)
        form.addRow("Ajuste por giro, fturn:", self.f_turn)
        layout.addWidget(saturation)

        delay = QGroupBox("Ajustes de demora")
        delay_form = QFormLayout(delay)
        self.progression = _double_spin(0.05, 1.5, 3, 0.05)
        self.k_factor = _double_spin(0.01, 1.5, 3, 0.05)
        self.i_factor = _double_spin(0.01, 1.5, 3, 0.05)
        self.d3 = _double_spin(0, 3600, 2, 1, " s/veh")
        delay_form.addRow("Progresión, PF:", self.progression)
        delay_form.addRow("Demora incremental, k:", self.k_factor)
        delay_form.addRow("Filtrado aguas arriba, I:", self.i_factor)
        delay_form.addRow("Demora por cola inicial, d₃:", self.d3)
        layout.addWidget(delay)

        note = QLabel(
            "HCNet calcula fw, fHV, fg, fp y fbb. Los factores fLU, fa y fturn "
            "deben obtenerse del estudio y de la metodología aplicable. d₃ se introduce "
            "directamente; esta versión no la estima."
        )
        note.setObjectName("infoBanner")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch()
        return _scrollable(page)

    def _notes_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        label = QLabel("Supuestos, fuente de los datos o decisiones de agrupamiento:")
        label.setWordWrap(True)
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText(
            "Ejemplo: volumen obtenido mediante aforo de 15 min; giro derecho compartido…"
        )
        layout.addWidget(label)
        layout.addWidget(self.notes, 1)
        return page

    def _set_values(self, group: LaneGroupInput) -> None:
        origin_index = self.origin.findData(group.origin_branch)
        self.origin.setCurrentIndex(origin_index)
        self._refresh_route_options()
        _select_list_data(self.destinations, {
            m.destination for m in group.movements if m.enabled
        } if group.movements else set(group.destination_branches))
        self._show_active_demand()
        _select_list_data(self.lane_indices, set(group.lane_indices))
        self.phase.setValue(group.signal_phase)
        self.volume.setValue(group.volume_veh_h)
        self.green.setValue(group.effective_green_s)
        self.phf.setValue(group.peak_hour_factor)
        self.s0.setValue(group.base_saturation_flow_pc_h_ln)
        self.heavy.setValue(group.heavy_vehicles_percent)
        self.heavy_equivalency.setValue(group.heavy_vehicle_equivalency)
        self.width.setValue(group.lane_width_m)
        self.grade.setValue(group.grade_percent)
        self.f_lu.setValue(group.lane_utilization_factor)
        self.parking.setValue(group.parking_maneuvers_h)
        self.buses.setValue(group.bus_blockages_h)
        self.f_area.setValue(group.area_type_factor)
        self.f_turn.setValue(group.turn_factor)
        self.progression.setValue(group.progression_factor)
        self.k_factor.setValue(group.incremental_delay_factor)
        self.i_factor.setValue(group.upstream_filtering_factor)
        self.d3.setValue(group.initial_queue_delay_s_veh)
        self.free_speed.setValue(group.free_flow_speed_kmh)
        self.approach_length.setValue(group.approach_length_m)
        self.vehicle_spacing.setValue(group.average_vehicle_spacing_m)
        self.notes.setPlainText(group.notes)

    def _refresh_route_options(self) -> None:
        origin = self.origin.currentData()
        if self._route_origin:
            for move in self._movement_values():
                self._saved_routes[self._route_origin, move.destination] = move
        selected_destinations = set(_selected_list_data(self.destinations))
        selected_lanes = set(_selected_list_data(self.lane_indices))

        self.destinations.blockSignals(True)
        self.destinations.clear()
        self._route_origin = str(origin)
        while self.route_forms.count():
            self.route_forms.takeAt(0).widget().deleteLater()
        self._route_controls = {}
        source = self._project.branch(str(origin))
        for branch in self._project.active_branches:
            if branch.code == origin:
                continue
            angle = (branch.azimuth - source.azimuth) % 360 - 180 if source else 0
            arrow, direction = ("↑", "Directo") if abs(angle) <= 30 else (
                ("↰", "Izquierda") if angle < 0 else ("↱", "Derecha")
            )
            item = QListWidgetItem(f"{arrow}  {origin} → {branch.label} · {direction}")
            item.setData(Qt.ItemDataRole.UserRole, branch.code)
            self.destinations.addItem(item)
            panel = QGroupBox(f"{arrow}  {origin} → {branch.code}")
            form = QFormLayout(panel)
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            move = self._saved_routes.get((str(origin), branch.code), MovementInput(
                branch.code, phf=self._source.peak_hour_factor,
                heavy_percent=self._source.heavy_vehicles_percent, enabled=False,
            ))
            volume = _double_spin(0, 20000, 1, 10, " veh/h")
            phf = _double_spin(0.01, 1, 3, 0.01)
            heavy = _double_spin(0, 100, 1, 1, " %")
            operation = QComboBox()
            operation.addItems(["Protegido", "Permisivo"])
            volume.setValue(move.volume)
            phf.setValue(move.phf)
            heavy.setValue(move.heavy_percent)
            operation.setCurrentText(move.operation)
            form.addRow("Aforo:", volume)
            form.addRow("PHF:", phf)
            form.addRow("Pesados (resto: ligeros):", heavy)
            form.addRow("Operación:", operation)
            self._route_controls[branch.code] = (panel, volume, phf, heavy, operation)
            self.route_forms.addWidget(panel)
            if move.enabled:
                selected_destinations.add(branch.code)
        _select_list_data(self.destinations, selected_destinations)
        self.destinations.blockSignals(False)
        self._show_active_demand()

        self.lane_indices.clear()
        branch = self._project.branch(str(origin))
        lane_count = branch.inbound_lanes if branch is not None else 1
        for lane in range(1, lane_count + 1):
            item = QListWidgetItem(f"Carril {lane}")
            item.setData(Qt.ItemDataRole.UserRole, lane)
            self.lane_indices.addItem(item)
        _select_list_data(self.lane_indices, selected_lanes)

    def _show_active_demand(self) -> None:
        selected = set(_selected_list_data(self.destinations))
        for code, (panel, *_) in self._route_controls.items():
            panel.setVisible(code in selected)

    def _movement_values(self) -> tuple[MovementInput, ...]:
        selected = set(_selected_list_data(self.destinations))
        return tuple(
            MovementInput(code, volume.value(), phf.value(), heavy.value(),
                          code in selected, operation.currentText())
            for code, (_, volume, phf, heavy, operation) in self._route_controls.items()
        )

    def lane_group(self) -> LaneGroupInput:
        origin = str(self.origin.currentData())
        destinations = tuple(str(value) for value in _selected_list_data(self.destinations))
        lanes = tuple(int(value) for value in _selected_list_data(self.lane_indices))
        branch = self._project.branch(origin)
        approach = self._source.approach
        if branch and (
            self._has_geometry or not approach.strip() or origin != self._source.origin_branch
        ):
            approach = branch.approach_label
        movement = (
            self._source.movement
            if destinations == self._source.destination_branches
            else f"{origin} → {'/'.join(destinations)}"
        )
        return replace(
            self._source,
            origin_branch=origin,
            destination_branches=destinations,
            lane_indices=lanes,
            signal_phase=self.phase.value(),
            approach=approach,
            movement=movement,
            volume_veh_h=self.volume.value(),
            lanes=len(lanes),
            effective_green_s=self.green.value(),
            peak_hour_factor=self.phf.value(),
            base_saturation_flow_pc_h_ln=self.s0.value(),
            heavy_vehicles_percent=self.heavy.value(),
            heavy_vehicle_equivalency=self.heavy_equivalency.value(),
            lane_width_m=self.width.value(),
            grade_percent=self.grade.value(),
            lane_utilization_factor=self.f_lu.value(),
            parking_maneuvers_h=self.parking.value(),
            bus_blockages_h=self.buses.value(),
            area_type_factor=self.f_area.value(),
            turn_factor=self.f_turn.value(),
            progression_factor=self.progression.value(),
            incremental_delay_factor=self.k_factor.value(),
            upstream_filtering_factor=self.i_factor.value(),
            initial_queue_delay_s_veh=self.d3.value(),
            free_flow_speed_kmh=self.free_speed.value(),
            approach_length_m=self.approach_length.value(),
            average_vehicle_spacing_m=self.vehicle_spacing.value(),
            notes=self.notes.toPlainText().strip(),
            movements=self._movement_values() if self._use_demand else self._source.movements,
        )

    def _open_calibration(self) -> None:
        group = self.lane_group()
        try:
            if not group.lane_indices:
                raise ValueError("Selecciona al menos un carril de entrada.")
            dialog = CalibrationDialog(group, self)
        except ValueError as exc:
            QMessageBox.warning(self, "Revisa el grupo", str(exc))
            return
        if dialog.exec():
            self._source = replace(
                self._source, empirical_factors=dialog.group.empirical_factors,
                field_calibration=dialog.group.field_calibration,
            )

    def _accept_if_valid(self) -> None:
        problems = []
        group = self.lane_group()
        if self.origin.currentIndex() < 0:
            problems.append("Selecciona un ramal de origen activo.")
        try:
            empirical_multiplier(
                group.lane_indices, group.empirical_factors, group.field_calibration,
            )
        except ValueError as exc:
            problems.append(str(exc))
        if not _selected_list_data(self.destinations) and not self._source.movements:
            problems.append("Selecciona al menos un ramal de destino.")
        if not _selected_list_data(self.lane_indices):
            problems.append("Selecciona al menos un carril de entrada.")
        if not self._project.phases and self._cycle_length_s > 0 and (
            self.green.value() >= self._cycle_length_s
        ):
            problems.append(
                f"El verde efectivo debe ser menor que el ciclo ({self._cycle_length_s:.1f} s)."
            )
        if self._legacy and self._source.volume_veh_h > 0 and not any(
            m.enabled and m.volume > 0 for m in self._movement_values()
        ):
            problems.append("Distribuye el aforo histórico entre los movimientos habilitados.")
        if problems:
            QMessageBox.warning(self, "Datos incompletos", "\n".join(problems))
            return
        self._use_demand = True
        self.accept()


class SignalHeadDialog(QDialog):
    """Configura ubicación, tipo, fase y movimientos de un semáforo."""

    SIGNAL_TYPES = (
        "Vehicular circular",
        "Flecha direccional",
        "Peatonal",
        "Ciclista",
        "Intermitente",
    )

    def __init__(
        self,
        project: IntersectionProject,
        head: SignalHeadInput | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._project = project
        names = {item.name for item in project.signal_heads}
        number = next(i for i in range(1, len(names) + 2) if f"Semáforo {i}" not in names)
        first_group = next((g for g in project.lane_groups if active_group(g)), None)
        self._source = head or SignalHeadInput(
            name=f"Semáforo {number}",
            branch_code=first_group.origin_branch if first_group else "A",
            signal_phase=first_group.signal_phase if first_group else 1,
        )
        self.setWindowTitle("Configuración del semáforo")
        available = self.screen().availableGeometry()
        self.resize(min(560, available.width() - 24), min(520, available.height() - 50))

        root = QVBoxLayout(self)
        title = QLabel("Cabeza o grupo semafórico")
        title.setObjectName("pageTitle")
        root.addWidget(title)
        description = QLabel(
            "Indica dónde está instalado, qué indicación muestra y cuáles movimientos controla."
        )
        description.setObjectName("pageSubtitle")
        description.setWordWrap(True)
        root.addWidget(description)

        box = QGroupBox("Datos del semáforo")
        form = QFormLayout(box)
        self.name = QLineEdit()
        self.control_group = QLineEdit()
        self.control_group.setPlaceholderText("Opcional, p. ej. S1")
        self.branch = QComboBox()
        for branch in project.active_branches:
            self.branch.addItem(branch.label, branch.code)
        self.signal_type = QComboBox()
        self.signal_type.addItems(self.SIGNAL_TYPES)
        self.phase = QSpinBox()
        self.phase.setRange(1, max(
            [16, self._source.signal_phase] + [g.signal_phase for g in project.lane_groups]
        ))
        form.addRow("Nombre:", self.name)
        form.addRow("Grupo de control:", self.control_group)
        form.addRow("Ubicación (ramal):", self.branch)
        form.addRow("Tipo:", self.signal_type)
        form.addRow("Fase:", self.phase)
        root.addWidget(box)

        movements_box = QGroupBox("Movimientos controlados")
        movements_layout = QVBoxLayout(movements_box)
        self.movements = QListWidget()
        self.movements.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        for group in project.lane_groups:
            item = QListWidgetItem(group.label)
            item.setData(Qt.ItemDataRole.UserRole, group.identifier)
            self.movements.addItem(item)
        movements_layout.addWidget(self.movements)
        root.addWidget(movements_box, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Guardar semáforo")
        buttons.accepted.connect(self._accept_if_valid)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self.name.setText(self._source.name)
        self.control_group.setText(self._source.control_group)
        self.branch.setCurrentIndex(self.branch.findData(self._source.branch_code))
        self.branch.currentIndexChanged.connect(self._filter_movements)
        self.phase.valueChanged.connect(self._filter_movements)
        self.signal_type.currentIndexChanged.connect(self._filter_movements)
        self.movements.itemSelectionChanged.connect(self._filter_movements)
        self.signal_type.setCurrentText(self._source.signal_type)
        self.phase.setValue(self._source.signal_phase)
        known = {g.identifier for g in project.lane_groups}
        missing = set(self._source.controlled_group_ids) - known
        for identifier in sorted(missing):
            item = QListWidgetItem(f"Movimiento eliminado ({identifier}). Desmarca para retirarlo.")
            item.setData(Qt.ItemDataRole.UserRole, identifier)
            self.movements.addItem(item)
        _select_list_data(self.movements, set(self._source.controlled_group_ids))
        self._filter_movements()

    def signal_head(self) -> SignalHeadInput:
        return replace(
            self._source,
            name=self.name.text().strip(),
            control_group=self.control_group.text().strip(),
            branch_code=str(self.branch.currentData()),
            signal_type=self.signal_type.currentText(),
            signal_phase=self.phase.value(),
            controlled_group_ids=tuple(str(value) for value in _selected_list_data(self.movements)),
        )

    def _filter_movements(self, *_args) -> None:
        groups = {group.identifier: group for group in self._project.lane_groups}
        for row in range(self.movements.count()):
            item = self.movements.item(row)
            group = groups.get(item.data(Qt.ItemDataRole.UserRole))
            valid = (
                group is not None and active_group(group)
                and group.signal_phase == self.phase.value()
            )
            if valid and self.signal_type.currentIndex() in (0, 1):
                valid = group.origin_branch == self.branch.currentData()
            flags = item.flags()
            if valid or item.isSelected():
                item.setFlags(flags | Qt.ItemFlag.ItemIsEnabled)
            else:
                item.setFlags(flags & ~Qt.ItemFlag.ItemIsEnabled)

    def _accept_if_valid(self) -> None:
        head = self.signal_head()
        problems = head_problems(self._project, head)
        if not head.controlled_group_ids:
            problems.append("Selecciona al menos un movimiento controlado.")
        if problems:
            QMessageBox.warning(self, "Revisa el semáforo", "\n".join(problems))
            return
        self.accept()


def confirm_head_changes(parent, project, groups):
    try:
        heads = synchronize_heads(project, groups)
    except ValueError as exc:
        QMessageBox.warning(parent, "Revisa la semaforización", str(exc))
        return None
    changes = [
        f"{new.name}: fase {old.signal_phase} → {new.signal_phase}"
        for old, new in zip(project.signal_heads, heads, strict=True)
        if old.signal_phase != new.signal_phase
    ]
    if changes and QMessageBox.question(
        parent, "Actualizar fases de los semáforos",
        "La edición cambia la fase de estas cabezas. ¿Aplicar el cambio?\n\n" + "\n".join(changes),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    ) != QMessageBox.StandardButton.Yes:
        return None
    return heads


def _selected_list_data(widget: QListWidget) -> list[object]:
    return [item.data(Qt.ItemDataRole.UserRole) for item in widget.selectedItems()]


def _select_list_data(widget: QListWidget, values: set[object]) -> None:
    for index in range(widget.count()):
        item = widget.item(index)
        item.setSelected(item.data(Qt.ItemDataRole.UserRole) in values)


def _scrollable(content: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(content)
    return area

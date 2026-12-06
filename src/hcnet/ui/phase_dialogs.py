"""Campos reutilizados para editar una fase y revisar un programa recuperado."""

from dataclasses import replace

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLabel,
)

from hcnet.domain.models import IntersectionProject, PhaseInput
from hcnet.domain.signals import EFFECTIVE_SOURCES, effective_time, recorded_greens


class PhaseFields(QGroupBox):
    changed = Signal()

    def __init__(
        self, project: IntersectionProject, number: int, original: PhaseInput | None = None,
    ) -> None:
        super().__init__(f"Fase {number}")
        self.project, self.number = project, number
        recorded = recorded_greens(project, number)
        explanation = ""
        if original is None:
            yellow = project.yellow_time_s
            red = project.all_red_time_s
            loss = project.signal_lost_time_s
            if len(recorded) == 1:
                green = recorded[0] + loss - yellow - red
                original = PhaseInput(number, max(0, green), yellow, red, "loss", lost_time=loss)
                explanation = (
                    "G propuesto = g + l − Y − R. Comprueba los intervalos antes de aplicar."
                )
            elif recorded:
                original = PhaseInput(number, 0, yellow, red, "declared")
                explanation = (
                    "Los movimientos tienen verdes efectivos distintos. Indica los intervalos "
                    "reales y confirma el efectivo aplicable, o calcula g con una pérdida "
                    "justificada."
                )
            else:
                original = PhaseInput(number, project.minimum_green_s, yellow, red, "loss")
                explanation = "Sin g previo. Se muestra el verde mínimo como punto de partida."
        elif original.effective_source == "legacy":
            explanation = (
                "Programa heredado. El cálculo anterior usaba g = G. Selecciona y confirma "
                "otra interpretación si los tiempos efectivos son distintos."
            )
        self.record = QLabel(
            "g registrado en los movimientos: "
            + (", ".join(f"{g:g} s" for g in recorded) if recorded else "sin dato")
            + (f"\n{explanation}" if explanation else "")
        )
        self.record.setWordWrap(True)

        form = QFormLayout(self)
        form.addRow(self.record)
        self.green = self._spin(form, "Verde real G (s)", original.green, 600)
        self.green.setSpecialValueText("Sin capturar")
        self.yellow = self._spin(form, "Amarillo Y (s)", original.yellow, 30)
        self.red = self._spin(form, "Todo rojo R (s)", original.all_red, 30)
        self.mode = QComboBox()
        for mode, label in EFFECTIVE_SOURCES.items():
            if mode != "legacy" or original.effective_source == "legacy":
                self.mode.addItem(label, mode)
        self.mode.setCurrentIndex(max(0, self.mode.findData(original.effective_source)))
        form.addRow("Procedencia de g", self.mode)
        reference = original.effective_value
        if reference is None and len(recorded) == 1:
            reference = recorded[0]
        self.effective = self._spin(form, "Verde efectivo g (s)", reference or 0, 600)
        self.effective.setSpecialValueText("Sin capturar")
        self.loss = self._spin(
            form, "Pérdida efectiva l (s)",
            project.signal_lost_time_s if original.lost_time is None else original.lost_time, 600,
        )
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        form.addRow(self.summary)
        for widget in (self.green, self.yellow, self.red, self.effective, self.loss):
            widget.valueChanged.connect(self._update)
        self.mode.currentIndexChanged.connect(self._update)
        self._update()

    @staticmethod
    def _spin(form: QFormLayout, label: str, value: float, maximum: int) -> QDoubleSpinBox:
        field = QDoubleSpinBox()
        field.setDecimals(3)
        field.setRange(0, maximum)
        field.setValue(value)
        field.setKeyboardTracking(False)
        form.addRow(label, field)
        return field

    def value(self) -> PhaseInput:
        mode = self.mode.currentData()
        phase = PhaseInput(self.number, self.green.value(), self.yellow.value(), self.red.value())
        return replace(
            phase, effective_source=mode,
            effective_value=self.effective.value() if mode in {"measured", "declared"} else None,
            lost_time=self.loss.value() if mode == "loss" else None,
        )

    def issue(self) -> str:
        phase = self.value()
        if phase.green <= 0 or phase.green < self.project.minimum_green_s or phase.yellow <= 0:
            return f"Captura G ≥ {self.project.minimum_green_s:g} s y Y > 0."
        try:
            effective_time(phase, self.project.signal_lost_time_s)
        except ValueError as exc:
            return str(exc)
        return ""

    def _update(self) -> None:
        mode = self.mode.currentData()
        self.effective.setEnabled(mode in {"measured", "declared"})
        self.loss.setEnabled(mode == "loss")
        phase = self.value()
        problem = self.issue()
        if problem:
            self.summary.setText(problem)
        else:
            green = effective_time(phase, self.project.signal_lost_time_s)
            self.summary.setText(
                f"Duración física {phase.duration:g} s · g analítico {green:g} s · "
                f"l efectiva {phase.duration - green:g} s."
            )
        self.changed.emit()

"""Controles compartidos por los análisis de transporte público."""

from math import isfinite

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from hcnet.ui.transit_layout import AdaptiveColumns


def label(text, name="pageSubtitle"):
    widget = QLabel(text)
    widget.setObjectName(name)
    widget.setWordWrap(True)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def scroll(page):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(page)
    return area


def row(*widgets, wrap=True):
    if wrap:
        bar = AdaptiveColumns(*widgets, stretches=(0,) * len(widgets))
        bar.columns.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return bar
    bar = QWidget()
    layout = QHBoxLayout(bar)
    layout.setContentsMargins(0, 0, 0, 0)
    for widget in widgets:
        layout.addWidget(widget)
    layout.addStretch()
    return bar


def button(title, action):
    widget = QPushButton(title)
    widget.clicked.connect(action)
    return widget


def table(headers, *, editable=True):
    widget = QTableWidget(0, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    widget.horizontalHeader().setMinimumSectionSize(75)
    header = widget.horizontalHeader()
    for index, title in enumerate(headers):
        widget.setColumnWidth(index, max(132, header.fontMetrics().horizontalAdvance(title) + 25))
    widget.verticalHeader().setDefaultSectionSize(29)
    widget.setMinimumHeight(155)
    if not editable:
        widget.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    return widget


def read_table(widget):
    data = []
    for i in range(widget.rowCount()):
        values = []
        for j in range(widget.columnCount()):
            cell = widget.item(i, j)
            values.append(cell.text().strip() if cell else "")
        if any(values):
            data.append(values)
    return data


def show_number(value):
    return str(value) if value is not None else ""


def fill_table(widget, rows):
    previous = widget.blockSignals(True)
    widget.setRowCount(len(rows))
    for i, record in enumerate(rows):
        for j in range(widget.columnCount()):
            value = record[j] if j < len(record) else None
            widget.setItem(i, j, QTableWidgetItem(show_number(value)))
    widget.blockSignals(previous)


def numeric(value, title, *, default=None):
    if value == "" or value is None:
        if default is not None:
            return default
        raise ValueError(f"Captura {title.lower()}.")
    try:
        result = float(str(value).strip().replace(",", "."))
    except ValueError as exc:
        raise ValueError(f"Revisa el valor de {title.lower()}.") from exc
    if not isfinite(result):
        raise ValueError(f"{title} debe ser finito.")
    return result


def integer(value, title, *, default=None):
    result = numeric(value, title, default=default)
    if result != int(result):
        raise ValueError(f"{title} debe ser entero.")
    return int(result)


def intervals(text):
    return tuple(
        numeric(x.strip(), "Intervalo observado")
        for x in text.replace("\n", ";").split(";")
        if x.strip()
    )


class Form(QWidget):
    def __init__(self, specs, edited, *, second_column=()):
        super().__init__()
        self.controls = {}
        self.forms = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        columns = (QWidget(), QWidget()) if second_column else (QWidget(),)
        forms = []
        for column in columns:
            form = QFormLayout(column)
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            forms.append(form)
        layout.addWidget(
            AdaptiveColumns(*columns, minimum_width=780) if second_column else columns[0]
        )
        for key, title, initial, tip in specs:
            if isinstance(initial, tuple):
                widget = QComboBox()
                widget.addItems(initial)
                widget.currentIndexChanged.connect(lambda *_: edited())
            elif isinstance(initial, bool):
                widget = QCheckBox()
                widget.setChecked(initial)
                widget.toggled.connect(lambda *_: edited())
            else:
                widget = QLineEdit()
                widget.setText(show_number(initial))
                widget.textChanged.connect(lambda *_: edited())
            widget.setToolTip(tip or title)
            widget.setAccessibleName(title)
            self.controls[key] = widget
            form = forms[int(key in second_column)]
            form.addRow(title, widget)
            self.forms[key] = form

    def value(self, key):
        widget = self.controls[key]
        if isinstance(widget, QComboBox):
            return widget.currentText()
        if isinstance(widget, QCheckBox):
            return widget.isChecked()
        return widget.text().strip()

    def values(self):
        return {key: self.value(key) for key in self.controls}

    def number(self, key, default=None):
        widget = self.controls[key]
        return numeric(self.value(key), widget.accessibleName(), default=default)

    def whole(self, key, default=None):
        widget = self.controls[key]
        return integer(self.value(key), widget.accessibleName(), default=default)

    def set_values(self, values):
        for key, value in values.items():
            widget = self.controls.get(key)
            if isinstance(widget, QComboBox):
                widget.setCurrentText(value)
            elif isinstance(widget, QCheckBox):
                widget.setChecked(bool(value))
            elif isinstance(widget, QLineEdit):
                widget.setText(show_number(value))

    def visible(self, keys, visible):
        for key in keys:
            self.forms[key].setRowVisible(self.controls[key], visible)


class TransitPlot(QWidget):
    colors = ("#197eaa", "#e17634", "#43976b", "#b35eaa")
    padding = 12

    def __init__(self):
        super().__init__()
        self.setMinimumWidth(240)
        self.setMinimumHeight(230)
        self.charts = []

    def set_charts(self, charts):
        self.charts = [
            {**chart, "series": {
                name: points for name, points in chart["series"].items() if points
            }}
            for chart in charts if any(chart.get("series", {}).values())
        ]
        self.setVisible(bool(self.charts))
        self._adjust_height()
        self.update()

    def _header(self, chart, width, metrics):
        """Mide las líneas antes de reservar el área de trazado."""
        pad = self.padding
        usable = max(1, width - 2 * pad)
        text_rows = [chart["title"]]
        if chart["y"] != chart["title"]:
            text_rows.append(chart["y"])
        rows = []
        y = pad
        flags = Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft
        for value in text_rows:
            h = metrics.boundingRect(0, 0, int(usable), 10000, int(flags), value).height()
            rows.append((QRectF(pad, y, usable, h), value))
            y += h + 5
        legend = []
        x = pad
        row_height = metrics.height() + 6
        for i, name in enumerate(chart["series"]):
            name = metrics.elidedText(name, Qt.TextElideMode.ElideRight, int(usable - 25))
            entry_width = metrics.horizontalAdvance(name) + 34
            if x > pad and x + entry_width > width - pad:
                x = pad
                y += row_height
            legend.append((x, y, name, self.colors[i % len(self.colors)]))
            x += entry_width
        return rows, legend, y + row_height + 8

    def _adjust_height(self):
        metrics = QFontMetrics(self.font())
        minimum = sum(
            self._header(chart, self.width(), metrics)[2] + 135 + 3 * metrics.height()
            for chart in self.charts
        )
        self.setMinimumHeight(max(230, minimum))

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._adjust_height()

    def paintEvent(self, _event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        ink = palette.text().color()
        painter.fillRect(self.rect(), palette.base())
        fm = painter.fontMetrics()
        headers = [self._header(chart, self.width(), fm) for chart in self.charts]
        extra = max(0, self.height() - self.minimumHeight()) / max(1, len(headers))
        offset = 0
        for chart, (rows, legend, top) in zip(self.charts, headers, strict=True):
            pad = self.padding
            series = chart["series"]
            xmax = max(x for values in series.values() for x, _ in values) or 1
            bars = chart.get("bars")
            xmax += 0.5 if bars else 0
            ymin = min(0, min(y for values in series.values() for _, y in values))
            ymax = max(y for values in series.values() for _, y in values)
            ymax = ymax if ymax > ymin else ymin + 1
            labels = [f"{ymin + i / 4 * (ymax - ymin):.3g}" for i in range(5)]
            left = pad + max(map(fm.horizontalAdvance, labels)) + 10
            right = pad + fm.horizontalAdvance(f"{xmax:.3g}") / 2
            area = QRectF(left, offset + top, max(1, self.width() - left - right), 135 + extra)
            painter.setPen(ink)
            for rect, value in rows:
                painter.drawText(rect.translated(0, offset), Qt.TextFlag.TextWordWrap, value)
            for x, y, name, color in legend:
                y += offset
                painter.setPen(QPen(QColor(color), 2))
                painter.drawLine(QPointF(x, y + fm.height()/2), QPointF(x+15, y+fm.height()/2))
                painter.setPen(ink)
                painter.drawText(QPointF(x + 20, y + fm.ascent()), name)
            for i, value in enumerate(labels):
                y = area.bottom() - i * area.height() / 4
                painter.setPen(QPen(palette.mid().color(), 0.7))
                painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
                painter.setPen(ink)
                painter.drawText(QRectF(pad, y-fm.height()/2, left-pad-8, fm.height()),
                                 Qt.AlignmentFlag.AlignRight, value)
            tick_width = max(fm.horizontalAdvance(f"{i*xmax/4:.3g}") for i in range(5)) + 12
            count = max(1, min(4, int(area.width() / tick_width)))
            if not bars:
                for i in range(count+1):
                    value = i * xmax / count
                    x = area.left() + i * area.width() / count
                    rect = QRectF(x-tick_width/2, area.bottom()+5, tick_width, fm.height())
                    rect.moveLeft(max(pad, min(rect.left(), self.width()-pad-tick_width)))
                    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, f"{value:.3g}")
            painter.save()
            painter.setClipRect(area.adjusted(-2, -2, 2, 2))
            baseline = area.bottom() + ymin * area.height() / (ymax-ymin)
            for i, (name, points) in enumerate(series.items()):
                color = QColor(self.colors[i % len(self.colors)])
                painter.setPen(QPen(color, 2))
                painter.setBrush(color)
                positions = [
                    QPointF(area.left() + x * area.width() / xmax,
                            area.bottom() - (y - ymin) * area.height() / (ymax - ymin))
                    for x, y in points
                ]
                if bars:
                    bar_width = min(60, area.width() / (max(1, len(series)) * 3))
                    for point in positions:
                        painter.drawRect(QRectF(point.x()-bar_width/2, min(point.y(), baseline),
                                                bar_width, abs(baseline-point.y())))
                elif name not in chart.get("markers", []):
                    for a, b in zip(positions, positions[1:], strict=False):
                        painter.drawLine(a, b)
                for point in positions:
                    painter.drawEllipse(point, 2, 2)
            painter.restore()
            painter.setPen(ink)
            xlabel = fm.elidedText(chart["x"], Qt.TextElideMode.ElideRight, int(area.width()))
            painter.drawText(QRectF(left, area.bottom()+fm.height()+9, area.width(), fm.height()),
                             Qt.AlignmentFlag.AlignCenter, xlabel)
            offset = area.bottom() + 3 * fm.height()
        painter.end()


class ResultPanel(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.title = label("", "sectionTitle")
        self.notes = label("")
        self.metrics = table(("Indicador", "Resultado"), editable=False)
        self.metrics.verticalHeader().hide()
        self.metrics.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.metrics.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        self.plot = TransitPlot()
        self.tables = QVBoxLayout()
        layout.addWidget(self.title)
        layout.addWidget(self.notes)
        layout.addWidget(AdaptiveColumns(self.metrics, self.plot, minimum_width=880))
        layout.addLayout(self.tables)
        layout.addStretch()
        self.show_record(None)

    def show_record(self, record):
        while self.tables.count():
            widget = self.tables.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        self.metrics.setVisible(bool(record and record.get("metrics")))
        if not record:
            self.title.setText("Resultados pendientes")
            self.notes.setText("Captura los datos y pulsa Calcular.")
            self.plot.set_charts([])
            return
        self.title.setText(record["title"])
        self.notes.setText("\n".join(record.get("notes", [])))
        fill_table(self.metrics, list(record.get("metrics", {}).items()))
        count = len(record.get("metrics", {}))
        self.metrics.setMinimumHeight(min(380, max(80, count * 29 + 28)))
        self.plot.set_charts(record.get("charts", []))
        for name, headers, rows in record.get("tables", []):
            self.tables.addWidget(label(name, "sectionTitle"))
            widget = table(headers, editable=False)
            fill_table(widget, rows)
            self.tables.addWidget(widget)

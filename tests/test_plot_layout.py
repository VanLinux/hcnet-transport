import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication

from hcnet import __version__
from hcnet.ui.styles import set_ui_font
from hcnet.ui.transit_forms import TransitPlot
from hcnet.ui.updates import AboutDialog
from hcnet.updates import Release, version_tuple


def test_plot_legend_wraps_and_fits():
    app = QApplication.instance() or QApplication([])
    set_ui_font()
    plot = TransitPlot()
    chart = {
        "title": "Demora ponderada de control (s/veh)",
        "y": "Demora ponderada de control (s/veh)",
        "x": "Carril",
        "series": {f"Acceso {i}/1": [[i, i * 300]] for i in range(1, 13)},
        "bars": True,
    }
    plot.set_charts([chart])
    fm = QFontMetrics(plot.font())
    for width in (260, 880):
        plot.resize(width, plot.minimumHeight())
        plot.show()
        app.processEvents()
        rows, legend, top = plot._header(chart, width, fm)
        assert len(rows) == 1
        assert rows[-1][0].bottom() < legend[0][1]
        assert max(y + fm.height() for _, y, _, _ in legend) < top
        assert all(x + 20 + fm.horizontalAdvance(name) < width for x, _, name, _ in legend)
        for a, b in zip(legend, legend[1:], strict=False):
            if a[1] == b[1]:
                assert a[0] + 20 + fm.horizontalAdvance(a[2]) < b[0]
        assert not plot.grab().isNull()
    plot.close()


def test_update_dialog_messages():
    app = QApplication.instance() or QApplication([])
    dialog = AboutDialog(None, "HCNet")
    dialog.show()
    dialog.show_result(Release((version_tuple(__version__)[0] + 1, 0, 0), "v4.0.0"), "")
    assert dialog.download.isVisible()
    assert "Nueva actualización disponible" in dialog.status.text()
    dialog.show_result(Release(version_tuple(__version__), f"v{__version__}"), "")
    assert "última versión" in dialog.status.text()
    assert not dialog.download.isVisible()
    dialog.show_result(None, "Sin conexión")
    assert dialog.status.text() == "Sin conexión"
    dialog.close()
    app.processEvents()

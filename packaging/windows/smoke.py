"""Prueba el programa y el motor de simulación desde el directorio instalado."""

import os
import sys
import tempfile
import tomllib
from pathlib import Path
from threading import Event, Timer

from PySide6.QtGui import QFontInfo, QIcon
from PySide6.QtWidgets import QApplication

from hcnet import __version__
from hcnet.domain.sample import demonstration_project
from hcnet.io.project import export_general_tex, load_project, save_project
from hcnet.simulation.options import DEFAULT_FLEET, SimulationOptions, locate_sumo
from hcnet.simulation.runner import SimulationCancelled, _command, simulate
from hcnet.ui.main_window import MainWindow
from hcnet.ui.updates import AboutDialog
from hcnet.updates import Release, version_tuple


def main() -> None:
    source = Path(__file__).resolve().parents[2] / "pyproject.toml"
    with source.open("rb") as manifest:
        expected_version = tomllib.load(manifest)["project"]["version"]
    assert __version__ == expected_version, (__version__, expected_version)
    print(f"Versión instalada: {__version__}", flush=True)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    installation = Path(sys.executable).parent.parent
    os.environ["SUMO_HOME"] = str(installation / "sumo")
    binaries = locate_sumo()
    assert binaries == (
        installation / "sumo" / "bin" / "sumo.exe",
        installation / "sumo" / "bin" / "netconvert.exe",
    ), binaries

    app = QApplication([])
    window = MainWindow()
    window.show()
    app.processEvents()
    assert window.workspaces.currentWidget() is window.scope_tab
    assert QFontInfo(window.font()).family() == "CMU Serif"
    assert not QIcon(str(installation / "HCNet.ico")).pixmap(32, 32).isNull()
    dialog = AboutDialog(window, "HCNet Transport")
    dialog.show()
    dialog.show_result(Release(version_tuple(__version__), f"v{__version__}"), "")
    assert "última versión" in dialog.status.text()
    dialog.show_result(Release((99, 0, 0), "v99.0.0"), "")
    assert dialog.download.isVisible() and "99.0.0" in dialog.status.text()
    dialog.show_result(None, "Sin conexión")
    assert not dialog.download.isVisible()
    dialog.close()

    window.load_demo()
    assert window.calculate(switch_tab=False)
    assert window.last_result.lane_groups
    assert window.last_transit_result.service_frequency_bus_h > 0
    assert window.optimize_signal_plan()
    window._select_workspace("roundabout")
    for index in (0, 4, 6):
        window.roundabout_engineering.load_case(index)
        assert window.roundabout_engineering.run_current()
    window._select_workspace("transit")
    for index in (0, 1):
        window.transit_tab.engineering.load_demonstration(index)
        assert window.transit_tab.engineering.run_current()
    app.processEvents()
    with tempfile.TemporaryDirectory() as work:
        saved = save_project(window._project_from_ui(), Path(work) / "estudio integral.hcnet")
        restored = load_project(saved)
        assert restored.scenarios
        assert restored.roundabout_engineering and restored.transit_engineering
        document = export_general_tex(restored, Path(work) / "estudio.tex")
        assert document.is_file()
    window.dirty = False
    window.close()
    print("Arranque, tipografía e icono verificados.", flush=True)

    project = demonstration_project()
    options = SimulationOptions(duration=240, warmup=30, runs=1, seed=42)
    result = simulate(project, options, DEFAULT_FLEET, binaries, Event())
    assert "1.28.0" in result["sumo"] and result["runs"][0]["seed"] == 42, result["sumo"]
    with tempfile.TemporaryDirectory() as work:
        directory = Path(work)
        saved = save_project(project, directory / "Proyecto de prueba.hcnet")
        assert load_project(saved) == project
        cancel = Event()
        timer = Timer(0.3, cancel.set)
        timer.start()
        try:
            _command([sys.executable, "-c", "import time; time.sleep(30)"], directory, cancel)
        except SimulationCancelled:
            pass
        else:
            raise AssertionError("La cancelación no detuvo el proceso.")
        finally:
            timer.cancel()
            timer.join()
    print("Microsimulación SUMO, persistencia .hcnet y cancelación verificadas.")


if __name__ == "__main__":
    main()

"""Diagnóstico local sin copiar datos del proyecto ni rutas personales."""

import logging
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtWidgets import QMessageBox, QWidget

from hcnet import __version__


def log_exception(operation: str, error: BaseException) -> str:
    location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
    root = Path(location)
    directory = root / "logs"
    path = directory / "diagnostico.log"
    frames = "\n".join(
        f"  {Path(frame.filename).name}:{frame.lineno} en {frame.name}"
        for frame in traceback.extract_tb(error.__traceback__)
    )
    details = f"HCNet {__version__} · {operation}\n{frames}\n{type(error).__name__}"
    logger = logging.getLogger("hcnet.diagnostico.local")
    logger.propagate = False
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if not logger.handlers:
            handler = RotatingFileHandler(path, maxBytes=262_144, backupCount=2, encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            logger.addHandler(handler)
        logger.error("%s", details)
    except OSError:
        return details + "\nNo se pudo guardar el registro local."
    return details + "\nRegistro local de la aplicación: logs/diagnostico.log"


def show_diagnostic(parent: QWidget, title: str, message: str, details: str) -> None:
    dialog = QMessageBox(QMessageBox.Icon.Warning, title, message, parent=parent)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setDetailedText(details)
    dialog.exec()

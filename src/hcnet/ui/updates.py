"""Diálogo de información y comprobación manual de actualizaciones."""

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout

from hcnet import __version__
from hcnet.updates import ConnectionError, UpdateError, fetch_latest, version_tuple


class _Signals(QObject):
    result = Signal(object, str)


class _Check(QRunnable):
    def __init__(self):
        super().__init__()
        self.signals = _Signals()

    def run(self):
        try:
            self.signals.result.emit(fetch_latest(), "")
        except ConnectionError:
            self.signals.result.emit(
                None, "No fue posible verificar las actualizaciones. "
                "Comprueba tu conexión a Internet e inténtalo nuevamente."
            )
        except UpdateError:
            self.signals.result.emit(
                None, "No fue posible consultar las versiones disponibles. Inténtalo más tarde."
            )


class AboutDialog(QDialog):
    def __init__(self, parent, description):
        super().__init__(parent)
        self.setWindowTitle("Acerca de HCNet Transport")
        self.setMinimumWidth(400)
        layout = QVBoxLayout(self)
        info = QLabel(description)
        info.setWordWrap(True)
        layout.addWidget(info)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.hide()
        layout.addWidget(self.status)
        self.check = QPushButton("Buscar actualizaciones")
        self.check.clicked.connect(self.search)
        layout.addWidget(self.check)
        self.download = QPushButton("Ir a la descarga")
        self.download.hide()
        layout.addWidget(self.download)
        self.url = ""
        self.download.clicked.connect(self.open_download)
        close = QPushButton("Cerrar")
        close.clicked.connect(self.accept)
        layout.addWidget(close)

    @Slot()
    def search(self):
        self.check.setEnabled(False)
        self.download.hide()
        self.status.setText("Consultando las publicaciones de GitHub…")
        self.status.show()
        task = _Check()
        task.signals.result.connect(self.show_result)
        QThreadPool.globalInstance().start(task)

    @Slot(object, str)
    def show_result(self, release, error):
        self.check.setEnabled(True)
        self.download.hide()
        self.status.show()
        if error:
            self.status.setText(error)
        elif release.version > version_tuple(__version__):
            self.status.setText(
                f"Nueva actualización disponible.\nVersión instalada: {__version__}\n"
                f"Versión disponible: {release.label}\n"
                "Puedes instalar la nueva versión sin desinstalar la anterior."
            )
            self.url = release.url
            self.download.show()
        else:
            self.status.setText("Tienes instalada la última versión disponible de HCNet Transport.")

    @Slot()
    def open_download(self):
        if not QDesktopServices.openUrl(QUrl(self.url)):
            self.status.setText(f"No se pudo abrir el navegador. Visita {self.url}")

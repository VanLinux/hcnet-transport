"""Arranca HCNet con el motor SUMO que lo acompaña."""

import ctypes
import os
import sys
from pathlib import Path


def main() -> int:
    install_dir = Path(sys.executable).resolve().parent.parent
    os.environ["SUMO_HOME"] = str(install_dir / "sumo")
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VanLinux.HCNetTransport")
    try:
        from hcnet.app import main as start

        return start()
    except Exception as error:
        ctypes.windll.user32.MessageBoxW(
            0, f"No se pudo iniciar HCNet Transport.\n\n{error}", "HCNet Transport", 0x10,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())

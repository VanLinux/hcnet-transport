"""Aplica el paquete de HCNet sin borrar datos ajenos al instalador.

Se ejecuta con el Python recién extraído por NSIS, fuera de la instalación.
El diario y las copias viven en el mismo volumen que los archivos de destino.
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import stat
import sys
from pathlib import Path, PurePosixPath

MANIFEST = ".hcnet-installed.json"
TRANSACTION = ".hcnet-update"
KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\VanLinux.HCNetTransport"
TOP_FILES = {"HCNet Transport.exe", "HCNet.ico", "Desinstalar.exe", MANIFEST}
TOP_DIRS = {"runtime", "sumo", "Licencias", "Fuentes del instalador"}


class InstallError(Exception):
    pass


class Busy(InstallError):
    pass


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d+\.\d+\.\d+", value):
        raise InstallError("Versión de instalación desconocida.")
    return tuple(map(int, value.split(".")))


def safe_relative(value):
    if not isinstance(value, str):
        raise InstallError("Ruta administrada inválida.")
    p = PurePosixPath(value)
    if (
        not p.parts or str(p) != value or p.is_absolute() or ".." in p.parts
        or any(not part or part[-1] in " ." or re.search(r'[\\:*?"<>|]', part)
               for part in p.parts)
        or (len(p.parts) == 1 and value not in TOP_FILES)
        or (len(p.parts) > 1 and p.parts[0] not in TOP_DIRS)
    ):
        raise InstallError(f"Ruta administrada inválida: {value}")
    return Path(*p.parts)


def ordinary(path):
    """Rechaza enlaces simbólicos y puntos de reanálisis, inclusive junctions."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise InstallError(f"No se admite un enlace en la instalación: {path}")


def checked(root, name):
    path = root
    for part in safe_relative(name).parts:
        path = path / part
        ordinary(path)
    return path


def read_json(path):
    ordinary(path)
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    temporary = path.with_suffix(".tmp")
    ordinary(temporary)
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def files(data):
    result = set(data["files"])
    for name in result:
        safe_relative(name)
    if len({name.casefold() for name in result}) != len(result):
        raise InstallError("Rutas duplicadas en el inventario.")
    if not TOP_FILES <= result:
        raise InstallError("Inventario incompleto.")
    return result


def running(root):
    """Identifica ejecutables por ruta completa, sin terminar procesos."""
    if sys.platform != "win32":
        return []
    from ctypes import wintypes as w

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    class Entry(ctypes.Structure):
        _fields_ = [
            ("dwSize", w.DWORD), ("cntUsage", w.DWORD), ("th32ProcessID", w.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", w.DWORD),
            ("cntThreads", w.DWORD), ("th32ParentProcessID", w.DWORD),
            ("pcPriClassBase", w.LONG), ("dwFlags", w.DWORD), ("szExeFile", w.WCHAR * 260),
        ]

    kernel.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = w.HANDLE
    kernel.Process32FirstW.argtypes = [w.HANDLE, ctypes.POINTER(Entry)]
    kernel.Process32NextW.argtypes = [w.HANDLE, ctypes.POINTER(Entry)]
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [
        w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD),
    ]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        raise InstallError("No se pudo comprobar si HCNet está abierto.")
    active = []
    entry = Entry()
    entry.dwSize = ctypes.sizeof(entry)
    prefix = os.path.normcase(str(root)) + os.sep
    try:
        more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        if not more:
            raise InstallError("No se pudo enumerar los procesos.")
        while more:
            handle = kernel.OpenProcess(0x1000, False, entry.th32ProcessID)
            if handle:
                try:
                    buffer = ctypes.create_unicode_buffer(32768)
                    count = w.DWORD(len(buffer))
                    if kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(count)):
                        image = os.path.normcase(buffer.value)
                        if image.startswith(prefix):
                            active.append(entry.szExeFile)
                finally:
                    kernel.CloseHandle(handle)
            more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    return active


def assert_closed(root):
    if running(root):
        raise Busy("HCNet o una simulación sigue abierta. Guarda tu trabajo y cierra HCNet.")


def recover(root, transaction):
    """Revierte una transacción que no llegó a confirmar su inventario."""
    ordinary(transaction)
    journal = transaction / "journal.json"
    if not journal.exists():
        # No se modificó ningún archivo: el diario siempre se escribe antes de moverlos.
        if any(p.name != "journal.tmp" for p in transaction.iterdir()):
            raise InstallError(f"Recuperación manual necesaria: {transaction}")
        shutil.rmtree(transaction)
        return
    data = read_json(journal)
    old, new = set(data["old"]), set(data["new"])
    for name in old | new:
        checked(root, name)
    if not data.get("committed"):
        backup = transaction / "backup"
        ordinary(backup)
        for name in sorted(old | new, reverse=True):
            saved = checked(backup, name)
            target = checked(root, name)
            if saved.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(saved, target)
            elif name in new - old and target.is_file():
                target.unlink()
    backup = transaction / "backup"
    if backup.exists():
        shutil.rmtree(backup)
    (transaction / "replacement").unlink(missing_ok=True)
    (transaction / "journal.tmp").unlink(missing_ok=True)
    journal.unlink()
    transaction.rmdir()


def apply(root, staged, registered_version):
    root = root.absolute()
    if root == Path(root.anchor):
        raise InstallError("Elige una carpeta de instalación, no la raíz del disco.")
    for parent in (root, *root.parents):
        ordinary(parent)
    incoming = read_json(staged / MANIFEST)
    new = files(incoming)
    target_version = version(incoming["version"])
    if registered_version and version(registered_version) > target_version:
        raise InstallError("Ya tienes una versión más reciente de HCNet Transport.")
    assert_closed(root)
    transaction = root / TRANSACTION
    if transaction.exists():
        recover(root, transaction)
    installed = root / MANIFEST
    if installed.exists():
        previous = read_json(installed)
        if version(previous["version"]) > target_version:
            raise InstallError("Ya tienes una versión más reciente de HCNet Transport.")
        old = files(previous)
    elif registered_version:
        # Inventarios exactos de los ejecutables históricos publicados.
        history = read_json(staged / "Fuentes del instalador" / "legacy-files.json")
        if registered_version not in history["versions"]:
            raise InstallError("La instalación anterior requiere una migración manual.")
        old = set(history["common"]) | set(history["versions"][registered_version])
    else:
        old = set()
    for name in old | new:
        destination = checked(root, name)
        if destination.exists():
            if not destination.is_file() or name not in old:
                raise InstallError(f"Se conservará el archivo ajeno al instalador: {destination}")
        if name in new and not checked(staged, name).is_file():
            raise InstallError(f"Falta un componente del instalador: {name}")

    old = {name for name in old if checked(root, name).is_file()}
    root.mkdir(parents=True, exist_ok=True)
    transaction.mkdir()
    journal = transaction / "journal.json"
    write_json(journal, {"old": sorted(old), "new": sorted(new), "committed": False})
    try:
        assert_closed(root)
        # Primero se retira el lanzador. Los archivos anteriores permanecen recuperables.
        ordered = sorted(old, key=lambda name: (name != "HCNet Transport.exe", name))
        for name in ordered:
            path = checked(root, name)
            if path.exists():
                saved = checked(transaction / "backup", name)
                saved.parent.mkdir(parents=True, exist_ok=True)
                os.replace(path, saved)
        # El lanzador se publica al final. El diario impide abrirlo durante la operación.
        for name in sorted(new, key=lambda name: (name == "HCNet Transport.exe", name)):
            destination = checked(root, name)
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary = transaction / "replacement"
            shutil.copy2(checked(staged, name), temporary)
            os.replace(temporary, destination)
        write_json(journal, {"old": sorted(old), "new": sorted(new), "committed": True})
    except BaseException:
        recover(root, transaction)
        raise
    recover(root, transaction)
    for directory in sorted({checked(root, p).parent for p in old-new},
                            key=lambda p: len(p.parts), reverse=True):
        while directory != root:
            try:
                directory.rmdir()
            except OSError:
                break
            directory = directory.parent


def main():
    root, staged, error_log = map(Path, sys.argv[1:4])
    try:
        import winreg

        previous = ""
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as key:
                previous = winreg.QueryValueEx(key, "DisplayVersion")[0]
                location = winreg.QueryValueEx(key, "InstallLocation")[0]
                if os.path.normcase(os.path.abspath(location)) != os.path.normcase(
                    os.path.abspath(root)
                ):
                    raise InstallError("La actualización debe usar la carpeta registrada.")
        except FileNotFoundError:
            if previous:
                raise InstallError("Registro de instalación incompleto.") from None
        apply(root, staged, previous)
        return 0
    except (InstallError, OSError, ValueError, KeyError, TypeError) as error:
        error_log.write_text(str(error), encoding="utf-16")
        return 2 if isinstance(error, Busy) else 1


if __name__ == "__main__":
    sys.exit(main())

"""Construye el instalador de Windows x64."""

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import tomllib
from collections import deque
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

from PySide6.QtCore import QBuffer, QIODevice, QRectF
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

HERE = Path(__file__).resolve().parent
PYTHON = "python-3.13.17-embed-amd64.zip"
QT = "pyside6_essentials-6.11.3-cp310-abi3-win_amd64.whl"
SHIBOKEN = "shiboken6-6.11.3-cp310-abi3-win_amd64.whl"
SUMO = "sumo-win64-1.28.0.zip"
CHECKSUMS = {
    PYTHON: "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38",
    QT: "ea61687d2c27f8cc7a851c259481be1001dbffa3bebacea4491d9905e7a5d0cf",
    SHIBOKEN: "1d38919492d08417b7579ad077bc81110d05183d21eb21d66316bc556140a8a3",
    SUMO: "822aa9c57a07a895200d536fd2b3fe8785e36baa9b97ecbe75688e08a636fb8e",
}
QT_PLUGINS = (
    "platforms/qwindows.dll",
    "platforms/qoffscreen.dll",
    "iconengines/qsvgicon.dll",
    "imageformats/qico.dll",
    "imageformats/qjpeg.dll",
    "imageformats/qsvg.dll",
    "styles/qmodernwindowsstyle.dll",
)


def extract_file(archive: ZipFile, name: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with archive.open(name) as source, path.open("wb") as destination:
        shutil.copyfileobj(source, destination)


def extract_binaries(archive: ZipFile, prefix: str, required: list[str], dest: Path) -> None:
    """Incluye las DLL que importan los binarios y que vienen con su proveedor."""
    libraries = {
        PurePosixPath(entry).name.lower(): entry.removeprefix(prefix)
        for entry in archive.namelist()
        if entry.startswith(prefix)
        and PurePosixPath(entry).parent.as_posix() == prefix.rstrip("/")
        and entry.lower().endswith(".dll")
    }
    pending = deque(required)
    copied: set[str] = set()
    while pending:
        filename = pending.popleft()
        if filename in copied:
            continue
        path = dest / filename
        extract_file(archive, prefix + filename, path)
        copied.add(filename)
        headers = subprocess.check_output(["objdump", "-p", str(path)], text=True)
        for dependency in re.findall(r"DLL Name: (\S+)", headers):
            name = libraries.get(dependency.lower())
            if name is not None:
                pending.append(name)


def stage_runtime(downloads: Path, source: Path, payload: Path) -> None:
    runtime = payload / "runtime"
    with ZipFile(downloads / PYTHON) as archive:
        archive.extractall(runtime)
    (runtime / "python313._pth").write_bytes(b"python313.zip\r\n.\r\npackages\r\n")
    packages = runtime / "packages"
    shutil.copytree(
        source / "src" / "hcnet", packages / "hcnet",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    shutil.copy2(HERE / "iniciar_hcnet.pyw", runtime)
    with ZipFile(downloads / SHIBOKEN) as archive:
        archive.extractall(packages)
    with ZipFile(downloads / QT) as archive:
        for path in archive.namelist():
            if path.endswith("/"):
                continue
            if path.startswith("pyside6_essentials-") or (
                path.startswith("PySide6/") and path.endswith((".py", "/qt.conf"))
            ):
                extract_file(archive, path, packages / path)
        binaries = [
            "QtCore.pyd", "QtGui.pyd", "QtWidgets.pyd", "QtSvg.pyd",
            *(f"plugins/{plugin}" for plugin in QT_PLUGINS),
        ]
        extract_binaries(archive, "PySide6/", binaries, packages / "PySide6")


def stage_sumo(downloads: Path, payload: Path) -> None:
    prefix = "sumo-win64-1.28.0/"
    root = payload / "sumo"
    with ZipFile(downloads / SUMO) as archive:
        extract_binaries(archive, f"{prefix}bin/", ["sumo.exe", "netconvert.exe"], root / "bin")
        for entry in archive.namelist():
            name = entry.removeprefix(prefix)
            if entry.startswith(prefix) and not entry.endswith("/") and (
                name.startswith("data/") or name in {"LICENSE", "NOTICE.md", "AUTHORS"}
            ):
                extract_file(archive, entry, root / name)
        extract_file(
            archive, f"{prefix}docs/userdoc/Libraries_Licenses.html",
            root / "Libraries_Licenses.html",
        )


def make_icon(source: Path, icon: Path, banner: Path) -> None:
    svg = QSvgRenderer(str(source))
    if not svg.isValid():
        raise ValueError(f"No se pudo abrir {source}")
    sizes = (16, 24, 32, 48, 64, 128, 256)
    directory = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    images = bytearray()
    for size in sizes:
        image = QImage(size, size, QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        svg.render(painter)
        painter.end()
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not image.save(buffer, "PNG"):
            raise ValueError("No se pudo generar el icono de HCNet.")
        frame = bytes(buffer.data())
        offset = 6 + 16 * len(sizes) + len(images)
        directory.extend(struct.pack(
            "<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(frame), offset,
        ))
        images.extend(frame)
    icon.write_bytes(directory + images)

    image = QImage(164, 314, QImage.Format.Format_RGB888)
    image.fill(0xFFEAEDF1)
    painter = QPainter(image)
    svg.render(painter, QRectF(21, 96, 122, 122))
    painter.end()
    if not image.save(str(banner)):
        raise ValueError("No se pudo generar la imagen del instalador.")


def build_launcher(version: str, zig: Path, payload: Path) -> None:
    fields = f"{version}.0".replace(".", ",")
    resources = f"""// Recursos de HCNet Transport
#pragma code_page(65001)
1 ICON "payload/HCNet.ico"
1 24 "{(HERE / 'application.manifest').as_posix()}"
1 VERSIONINFO
FILEVERSION {fields}
PRODUCTVERSION {fields}
FILEOS 0x40004
FILETYPE 1
BEGIN
  BLOCK "StringFileInfo"
  BEGIN
    BLOCK "040904B0"
    BEGIN
      VALUE "CompanyName", "VanLinux\\0"
      VALUE "FileDescription", "HCNet Transport\\0"
      VALUE "ProductName", "HCNet Transport\\0"
      VALUE "FileVersion", "{version}\\0"
      VALUE "ProductVersion", "{version}\\0"
    END
  END
  BLOCK "VarFileInfo"
  BEGIN
    VALUE "Translation", 0x0409, 1200
  END
END
"""
    work = payload.parent
    (work / "launcher.rc").write_text(resources, encoding="utf-8")
    subprocess.run([zig, "rc", "/folauncher.res", "launcher.rc"], cwd=work, check=True)
    subprocess.run(
        [
            zig, "cc", "-target", "x86_64-windows-gnu", "-municode",
            "-Wl,--subsystem,windows", "-Os", "-s",
            HERE / "launcher.c", "launcher.res", "-o", payload / "HCNet Transport.exe",
        ],
        cwd=work, check=True,
    )


def installer_inventory(payload: Path, version: str) -> None:
    """Genera el inventario de los archivos que administra el instalador."""
    manifest = ".hcnet-installed.json"
    names = sorted({
        p.relative_to(payload).as_posix() for p in payload.rglob("*") if p.is_file()
    } | {manifest, "Desinstalar.exe"})
    (payload / manifest).write_text(
        json.dumps({"version": version, "files": names}, ensure_ascii=False), encoding="utf-8",
    )
    # La desinstalación tampoco elimina carpetas de forma recursiva.
    lines = [f'Delete "$INSTDIR\\{name.replace("/", chr(92))}"' for name in names]
    dirs = {
        parent for name in names for parent in PurePosixPath(name).parents if str(parent) != "."
    }
    lines.extend(
        f'RMDir "$INSTDIR\\{str(parent).replace("/", chr(92))}"'
        for parent in sorted(dirs, key=lambda p: (-len(p.parts), str(p)))
    )
    (payload.parent / "uninstall-files.nsh").write_text("\n".join(lines), encoding="utf-8")


def build(args: argparse.Namespace) -> None:
    project = tomllib.loads((args.source / "pyproject.toml").read_text(encoding="utf-8"))
    version = project["project"]["version"]
    for filename, expected in CHECKSUMS.items():
        with (args.downloads / filename).open("rb") as archive:
            if hashlib.file_digest(archive, "sha256").hexdigest() != expected:
                raise ValueError(f"La suma SHA-256 de {filename} no coincide.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="hcnet-payload-", dir=args.output.parent) as work:
        payload = Path(work) / "payload"
        stage_runtime(args.downloads, args.source, payload)
        stage_sumo(args.downloads, payload)
        licenses = payload / "Licencias"
        licenses.mkdir()
        shutil.copy2(args.source / "LICENSE", licenses / "HCNet-GPL-3.0.txt")
        shutil.copy2(args.downloads / "LGPL-3.0.txt", licenses)
        shutil.copy2(HERE / "COMPONENTES.txt", licenses)
        shutil.copytree(
            HERE, payload / "Fuentes del instalador",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        banner = Path(work) / "banner.bmp"
        make_icon(args.source / "src/hcnet/resources/hcnet.svg", payload / "HCNet.ico", banner)
        build_launcher(version, args.zig, payload)
        installer_inventory(payload, version)
        size = sum(file.stat().st_size for file in payload.rglob("*") if file.is_file())
        option = "/" if os.name == "nt" else "-"
        subprocess.run(
            [
                args.makensis, f"{option}V3", f"{option}DVERSION={version}",
                f"{option}DFILE_VERSION={version}.0", f"{option}DPAYLOAD={payload}",
                f"{option}DOUTPUT={args.output}", f"{option}DBANNER={banner}",
                f"{option}DUNINSTALL_FILES={payload.parent / 'uninstall-files.nsh'}",
                f"{option}DSIZE_KIB={(size + 1023) // 1024}", HERE / "installer.nsi",
            ],
            check=True,
        )


def main() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=HERE.parents[1])
    for argument in ("downloads", "output", "zig", "makensis"):
        parser.add_argument(f"--{argument}", type=Path, required=True)
    args = parser.parse_args()
    for name, value in vars(args).items():
        setattr(args, name, value.resolve())
    build(args)


if __name__ == "__main__":
    main()

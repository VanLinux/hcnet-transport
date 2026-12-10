"""Consulta explícita de publicaciones estables de HCNet para Windows."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

REPOSITORY = "VanLinux/hcnet-transport"
API = f"https://api.github.com/repos/{REPOSITORY}/releases"
RELEASES = f"https://github.com/{REPOSITORY}/releases"
VERSION = re.compile(r"v?(\d+)\.(\d+)\.(\d+)\Z")


class UpdateError(Exception):
    """No se pudo determinar una publicación válida."""


class ConnectionError(UpdateError):
    """No se pudo establecer la conexión."""


@dataclass(frozen=True)
class Release:
    version: tuple[int, int, int]
    tag: str

    @property
    def label(self) -> str:
        return ".".join(map(str, self.version))

    @property
    def url(self) -> str:
        return f"{RELEASES}/tag/{self.tag}"


def version_tuple(value: str) -> tuple[int, int, int]:
    match = VERSION.fullmatch(value)
    if not match:
        raise ValueError(f"Versión no reconocida: {value}")
    return tuple(map(int, match.groups()))


def available_release(item: dict) -> Release | None:
    tag = item.get("tag_name")
    if item.get("draft") is not False or item.get("prerelease") is not False:
        return None
    if not isinstance(tag, str) or not tag.startswith("v"):
        return None
    try:
        release = Release(version_tuple(tag), tag)
    except ValueError:
        return None
    if tag != f"v{release.label}":
        return None
    name = f"HCNet_Transport_{release.label}_Windows11_x64.exe"
    assets = item.get("assets")
    if not isinstance(assets, list):
        return None
    for asset in assets:
        if (isinstance(asset, dict) and asset.get("name") == name
                and asset.get("state") == "uploaded"
                and isinstance(asset.get("size"), int) and asset["size"] > 0
                and asset.get("browser_download_url") == f"{RELEASES}/download/{tag}/{name}"):
            return release
    return None


def fetch_latest(*, timeout: float = 15, opener=urlopen) -> Release:
    """Consulta páginas completas; no anuncia éxito a partir de datos parciales."""
    deadline = time.monotonic() + timeout
    latest = None
    page = 1
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            request = Request(
                f"{API}?per_page=100&page={page}",
                headers={"Accept": "application/vnd.github+json", "User-Agent": "HCNet-Transport"},
            )
            with opener(request, timeout=min(5, remaining)) as response:
                data = json.loads(response.read(8_000_001))
            if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
                raise UpdateError("Respuesta inesperada de GitHub.")
            for row in data:
                candidate = available_release(row)
                if candidate and (latest is None or candidate.version > latest.version):
                    latest = candidate
            if len(data) < 100:
                break
            page += 1
    except HTTPError as error:
        raise UpdateError("No fue posible consultar GitHub.") from error
    except (URLError, TimeoutError, OSError) as error:
        raise ConnectionError("No fue posible conectar con GitHub.") from error
    except (ValueError, TypeError, UnicodeError) as error:
        raise UpdateError("Respuesta inesperada de GitHub.") from error
    if latest is None:
        raise UpdateError("No se encontró una versión estable con instalador disponible.")
    return latest

import importlib.util
import json
from pathlib import Path

import pytest

script = Path(__file__).resolve().parents[1] / "packaging/windows/update_install.py"
spec = importlib.util.spec_from_file_location("update_install", script)
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


def payload(directory, version, names):
    directory.mkdir()
    names = set(names) | installer.TOP_FILES
    for name in names - {installer.MANIFEST}:
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(version)
    (directory / installer.MANIFEST).write_text(
        json.dumps({"version": version, "files": sorted(names)})
    )
    return directory


def test_transaction_preserves_unmanaged_and_removes_obsolete(tmp_path):
    root = payload(tmp_path / "old", "3.7.1", ["runtime/obsolete.dll", "runtime/shared.dll"])
    stage = payload(tmp_path / "stage", "3.7.2", ["runtime/shared.dll", "sumo/new.dll"])
    personal = root / "runtime/mis datos.hcnet"
    personal.write_text("estudio")
    installer.apply(root, stage, "3.7.1")
    assert personal.read_text() == "estudio"
    assert not (root / "runtime/obsolete.dll").exists()
    assert (root / "runtime/shared.dll").read_text() == "3.7.2"
    assert not (root / installer.TRANSACTION).exists()
    installer.apply(root, stage, "3.7.2")
    assert personal.read_text() == "estudio"


def test_failed_write_rolls_back(tmp_path, monkeypatch):
    root = payload(tmp_path / "old", "3.7.1", ["runtime/previous.dll"])
    stage = payload(tmp_path / "stage", "3.7.2", ["runtime/new.dll"])
    copy = installer.shutil.copy2

    def fail(source, target):
        if source.name == "new.dll":
            raise OSError("disk full")
        return copy(source, target)

    monkeypatch.setattr(installer.shutil, "copy2", fail)
    with pytest.raises(OSError, match="disk full"):
        installer.apply(root, stage, "3.7.1")
    assert (root / "runtime/previous.dll").read_text() == "3.7.1"
    assert (root / "HCNet Transport.exe").read_text() == "3.7.1"
    assert not (root / "runtime/new.dll").exists()
    assert not (root / installer.TRANSACTION).exists()


def test_busy_downgrade_and_collision_leave_files_intact(tmp_path, monkeypatch):
    root = payload(tmp_path / "old", "3.7.1", ["runtime/existing.dll"])
    stage = payload(tmp_path / "stage", "3.7.2", ["runtime/new.dll"])
    before = (root / "HCNet Transport.exe").read_bytes()
    with pytest.raises(installer.InstallError, match="más reciente"):
        installer.apply(root, stage, "3.7.3")
    monkeypatch.setattr(installer, "running", lambda _: ["pythonw.exe"])
    with pytest.raises(installer.Busy):
        installer.apply(root, stage, "3.7.1")
    monkeypatch.setattr(installer, "running", lambda _: [])
    personal = root / "runtime/new.dll"
    personal.write_text("personal")
    with pytest.raises(installer.InstallError, match="ajeno"):
        installer.apply(root, stage, "3.7.1")
    assert personal.read_text() == "personal"
    assert (root / "HCNet Transport.exe").read_bytes() == before


def test_interrupted_install_recovers(tmp_path):
    root = payload(tmp_path / "old", "3.7.1", ["runtime/old.dll"])
    stage = payload(tmp_path / "stage", "3.7.2", ["runtime/new.dll"])
    transaction = root / installer.TRANSACTION
    backup = transaction / "backup/runtime"
    backup.mkdir(parents=True)
    (root / "runtime/old.dll").replace(backup / "old.dll")
    (root / "runtime/new.dll").write_text("unfinished")
    installer.write_json(transaction / "journal.json", {
        "old": ["runtime/old.dll"], "new": ["runtime/new.dll"], "committed": False,
    })
    installer.apply(root, stage, "3.7.1")
    assert (root / "runtime/new.dll").read_text() == "3.7.2"
    assert not (root / "runtime/old.dll").exists()
    assert not transaction.exists()


@pytest.mark.parametrize("path", ["../file", "runtime/../../x", "C:/a", "runtime/a:b", ""])
def test_rejects_unsafe_inventory_path(path):
    with pytest.raises(installer.InstallError):
        installer.safe_relative(path)

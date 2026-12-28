"""`geoservice init`: the files a new instance starts from (CLIM-2387)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from open_geo_service import cli, config
from open_geo_service.instance_init import PLUGIN_KINDS


@pytest.fixture
def folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _init() -> int | str | None:
    with pytest.raises(SystemExit) as stopped:
        cli.main(["init"])
    return stopped.value.code


def _files(folder: Path) -> dict[str, bytes | None]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes() if path.is_file() else None for path in folder.rglob("*")
    }


def test_init_writes_an_instance_and_a_second_run_changes_nothing(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _init() == 0

    written = _files(folder)
    assert {"geoservice.yaml", ".env", ".gitignore", "plugins/README.md"} <= written.keys()
    assert {f"plugins/{kind}" for kind in PLUGIN_KINDS} <= written.keys()
    assert written[".gitignore"] == b".venv/\ndata/\n.env\n"
    # Every setting is commented out, so a new instance runs on the defaults.
    env = (folder / ".env").read_text(encoding="utf-8")
    assert all(not line or line.startswith("#") for line in env.splitlines())
    capsys.readouterr()

    assert _init() == 0
    assert _files(folder) == written
    assert capsys.readouterr().out.count("Skipped") == 4


def test_init_leaves_existing_files_and_adds_missing_gitignore_lines(folder: Path) -> None:
    (folder / "geoservice.yaml").write_text("id: mine\n", encoding="utf-8")
    (folder / ".env").write_text("PORT=8080\n", encoding="utf-8")
    (folder / ".gitignore").write_text("/data\n*.log", encoding="utf-8")  # no newline at the end
    (folder / "plugins").mkdir()

    assert _init() == 0

    assert (folder / "geoservice.yaml").read_text(encoding="utf-8") == "id: mine\n"
    assert (folder / ".env").read_text(encoding="utf-8") == "PORT=8080\n"
    assert (folder / ".gitignore").read_text(encoding="utf-8") == "/data\n*.log\n.venv/\n.env\n"
    assert list((folder / "plugins").iterdir()) == []


def test_a_new_instance_covers_the_example_extent(
    folder: Path, monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    assert _init() == 0
    monkeypatch.setenv("GEOSERVICE_CONFIG", str(folder / "geoservice.yaml"))
    monkeypatch.setattr(config, "_cache", None)

    extent = client.get("/extent").json()
    assert extent["name"] == "Sierra Leone"
    assert extent["bbox"] == [-13.5, 6.9, -10.1, 10.0]
    assert config.get_config()["extent"]["country_code"] == "SLE"
    assert config.get_data_dir() == folder / "data"

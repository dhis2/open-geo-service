"""Write the files a new instance starts from (`geoservice init`).

The templates are package data, since the repository's `.env.example` and
`geoservice.yaml.example` are not installed.
"""

from __future__ import annotations

from collections.abc import Callable
from importlib import resources
from pathlib import Path

PLUGIN_KINDS = ("rasters", "vectors", "tables", "processes", "workflows", "exports")
IGNORED = (".venv/", "data/", ".env")


def write_instance_files(folder: Path, report: Callable[[str], None]) -> None:
    """Write `geoservice.yaml`, `.env`, `.gitignore` and `plugins/` in *folder*, telling *report* of each.

    What exists is left alone, except that `.gitignore` gets the lines it lacks, so a second run
    changes nothing.
    """
    _write_new(folder / "geoservice.yaml", "geoservice.yaml.template", report)
    _write_new(folder / ".env", "env.template", report)
    _ignore(folder / ".gitignore", report)
    plugins = folder / "plugins"
    if plugins.exists():
        report("Skipped plugins/ (it already exists)")
        return
    for kind in PLUGIN_KINDS:
        (plugins / kind).mkdir(parents=True)
    (plugins / "README.md").write_text(_template("plugins_readme.md"), encoding="utf-8", newline="\n")
    report("Wrote plugins/")


def _template(name: str) -> str:
    return (resources.files(__name__) / "templates" / name).read_text(encoding="utf-8")


def _write_new(path: Path, template: str, report: Callable[[str], None]) -> None:
    try:
        with path.open("x", encoding="utf-8", newline="\n") as file:
            file.write(_template(template))
    except FileExistsError:
        report(f"Skipped {path.name} (it already exists)")
    else:
        report(f"Wrote {path.name}")


def _ignore(path: Path, report: Callable[[str], None]) -> None:
    """Add the lines of `IGNORED` that *path* lacks; `/data` and `data` count as `data/`."""
    existed = path.exists()
    text = path.read_text(encoding="utf-8") if existed else ""
    present = {line.strip().strip("/") for line in text.splitlines()}
    missing = [line for line in IGNORED if line.strip("/") not in present]
    if not missing:
        report(f"Skipped {path.name} (it already has every line)")
        return
    with path.open("a", encoding="utf-8", newline="\n") as file:
        file.write("\n" if text and not text.endswith("\n") else "")
        file.writelines(f"{line}\n" for line in missing)
    report(f"Added {', '.join(missing)} to {path.name}" if existed else f"Wrote {path.name}")

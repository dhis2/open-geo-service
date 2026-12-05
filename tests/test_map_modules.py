"""The map viewer's JavaScript modules (`open_geo_service/static/map/`), tested in Node and served by GeoService."""

import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_TESTS = Path(__file__).parent / "js"


def test_the_modules_pass_their_node_tests() -> None:
    """Node's own test runner, so the modules need no build step or JavaScript dependencies."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is not installed")
    result = subprocess.run(
        [node, "--test", *sorted(str(path) for path in _TESTS.glob("*.test.mjs"))],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_viewer_imports_the_modules_it_is_served_with(client: TestClient) -> None:
    page = client.get("/map").text

    assert 'from "/map/catalog.js"' in page
    assert 'from "/map/dimensions.js"' in page
    assert 'from "/map/tables.js"' in page
    response = client.get("/map/catalog.js")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/javascript")
    assert response.headers["cache-control"] == "no-cache"
    assert "export async function fetchCatalog(root)" in response.text
    assert client.get("/map/package.js").status_code == 404
    assert client.get("/map/..%2Fcatalog.js").status_code == 404

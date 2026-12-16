"""PR-001 structure tests: the app imports, /health works, and every
module from the monorepo blueprint is importable as a package."""

import importlib

import pytest
from fastapi.testclient import TestClient

from synkra_civic import __version__
from synkra_civic.main import app

MODULES = [
    "tenancy",
    "identity",
    "audit",
    "cases",
    "workflow",
    "evidence",
    "notifications",
    "field",
    "geo",
    "admin",
    "integrations",
]


@pytest.mark.parametrize("module", MODULES)
def test_module_is_importable(module: str) -> None:
    importlib.import_module(f"synkra_civic.modules.{module}")


def test_shared_package_is_importable() -> None:
    importlib.import_module("synkra_civic.shared")


def test_health_endpoint() -> None:
    client = TestClient(app)
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_version_is_set() -> None:
    assert __version__

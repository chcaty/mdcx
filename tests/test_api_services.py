import json
from unittest.mock import Mock

import pytest

from mdcx.config.manager import ConfigManager
from mdcx.core.commands import UnsupportedSite

pytest.importorskip("fastapi")

from fastapi import FastAPI
from fastapi.testclient import TestClient

from mdcx.server.api.v1 import config, legacy
from mdcx.server.api.v1.dependencies import get_scrapes, get_settings


@pytest.fixture
def api(tmp_path, monkeypatch):
    settings = ConfigManager(
        mark_file=tmp_path / "active",
        default_path=tmp_path / "current.json",
        compute=lambda config: Mock(source=config),
    )
    scrapes = Mock()
    monkeypatch.setattr(legacy, "SAFE_DIRS", [tmp_path])
    app = FastAPI()
    app.include_router(config.router)
    app.include_router(legacy.router)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_scrapes] = lambda: scrapes
    with TestClient(app) as client:
        yield client, settings, scrapes


def test_configuration_roundtrip(api, tmp_path):
    client, settings, _ = api
    params = {"name": "alt"}
    assert client.post("/config/create", params=params).status_code == 200
    assert isinstance(json.loads((tmp_path / "alt.json").read_text("utf8")), dict)
    assert client.post("/config/create", params=params).status_code == 400
    response = client.post("/config/switch", params=params)
    assert response.status_code == 200
    assert response.json()["errors"] == []
    assert settings.path == tmp_path / "alt.json"
    assert client.delete("/config/", params=params).status_code == 400
    data = client.get("/config/").json()
    data["thread_number"] = 3
    assert client.put("/config/", json=data).status_code == 200
    assert settings.computed.source is settings.config
    assert settings.config.thread_number == 3
    assert json.loads(settings.path.read_text("utf8"))["thread_number"] == 3


def test_scrape_endpoints_keep_request_shapes_and_path_checks(api, tmp_path):
    client, _, scrapes = api
    assert client.post("/legacy/scrape").json() == {"message": "Scraping started."}
    scrapes.start.assert_called_once_with()
    file = tmp_path / "OAE-320.mp4"
    body = {"path": str(file), "url": "https://example.org/OAE-320"}
    response = client.post("/legacy/scrape/single", json=body)
    assert response.json() == {"message": "Single file scraping started."}
    scrapes.single.assert_called_once_with(file, body["url"])
    scrapes.single.reset_mock()
    denied = dict(body, path=str(tmp_path.parent / "outside.mp4"))
    assert client.post("/legacy/scrape/single", json=denied).status_code == 403
    scrapes.single.assert_not_called()
    scrapes.single.side_effect = UnsupportedSite("Unsupported URL")
    assert client.post("/legacy/scrape/single", json=body).status_code == 400


def test_openapi_hides_injected_dependencies(api):
    client, _, _ = api
    schema = client.get("/openapi.json").json()["paths"]
    assert schema["/legacy/scrape"]["post"]["operationId"] == "startScrape"
    assert not schema["/legacy/scrape/single"]["post"].get("parameters")
    assert [p["name"] for p in schema["/config/switch"]["post"]["parameters"]] == ["name"]

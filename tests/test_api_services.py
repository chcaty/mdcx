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
    scrapes.start.return_value = scrapes.single.return_value = None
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


def test_http_controls_only_targeted_batch(api):
    from concurrent.futures import Future

    from mdcx.core.control import BatchHandle
    from mdcx.models.flags import _Flags

    client, _, scrapes = api
    a, b = [
        BatchHandle(Mock(id=key), _Flags(total_count=count), Mock(), Future())
        for count, key in enumerate(["a", "b"], 1)
    ]
    scrapes.start.side_effect = [a, b]
    for handle in (a, b):
        reply = client.post("/legacy/scrape")
        assert reply.headers["X-MDCx-Batch-Id"] == handle.id
    url = "/legacy/scrape/batches/"
    assert client.get(url + "b").json()["total"] == 2
    for action in ("pause", "resume", "cancel"):
        assert client.post(url + "a/" + action).status_code == 200
        getattr(a.control, action).assert_called_once_with()
        getattr(b.control, action).assert_not_called()
    a.future.set_result(None)
    assert client.get(url + "a").status_code == 404
    assert client.get(url + "b").status_code == 200
    b.future.set_result(None)


@pytest.mark.asyncio
async def test_websocket_result_and_progress_tagged_by_batch(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock

    from mdcx.server.signals import ServerSignals, websocket_manager

    send = AsyncMock()
    monkeypatch.setattr(websocket_manager, "broadcast", send)
    sink = ServerSignals("unique", loop=asyncio.get_running_loop())
    await asyncio.to_thread(sink.exec_set_processbar.emit, 45)
    await asyncio.to_thread(sink.show_log_text, "done")
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert send.await_count == 2
    assert all(item.args[0].data["batch_id"] == "unique" for item in send.await_args_list)


@pytest.mark.asyncio
async def test_request_snapshot_does_not_overwrite_running_settings(tmp_path):
    settings = ConfigManager(
        mark_file=tmp_path / "active", default_path=tmp_path / "config.json", compute=lambda c: Mock()
    )
    original = settings.config
    settings.config.thread_time = 33
    settings.save()
    settings.config.thread_time = 22
    service = await get_scrapes(settings)
    assert service.current is None
    assert settings.config is original and settings.config.thread_time == 22

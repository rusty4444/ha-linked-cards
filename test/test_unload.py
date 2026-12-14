"""Tests for the template API after the integration is unloaded or reloaded."""
import asyncio
import importlib
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

sys.path.insert(0, str(Path(__file__).parent.parent))
for _name in (
    "homeassistant", "homeassistant.components", "homeassistant.config_entries",
    "homeassistant.core", "homeassistant.helpers", "homeassistant.helpers.storage",
    "aiohttp", "aiohttp.web",
):
    sys.modules.setdefault(_name, MagicMock())


class _HomeAssistantView:
    """Plain base class so the views keep their real methods."""


_http = MagicMock()
_http.HomeAssistantView = _HomeAssistantView
sys.modules["homeassistant.components.http"] = _http
sys.modules.pop("custom_components.linked_cards", None)
lc = importlib.import_module("custom_components.linked_cards")


def _hass():
    hass = SimpleNamespace(data={}, http=MagicMock(), bus=MagicMock())
    hass.http.async_register_static_paths = AsyncMock()
    return hass


def _setup(hass, monkeypatch, stored=None):
    store = MagicMock()
    store.async_load = AsyncMock(return_value=stored)
    store.async_save = AsyncMock()
    monkeypatch.setattr(lc, "Store", lambda *a, **k: store)
    asyncio.run(lc.async_setup_entry(hass, MagicMock()))
    return store


class _View:
    """Stand-in for HomeAssistantView's response helpers."""

    def json(self, result, status_code=200):
        return ("json", status_code, result)

    def json_message(self, message, status_code=200):
        return ("message", status_code, message)


def _request(hass, payload=None, admin=False, raises=None):
    request = MagicMock()
    request.app = {"hass": hass}
    request.get = lambda key: SimpleNamespace(is_admin=admin) if key == "hass_user" else None
    if raises is not None:
        request.json = AsyncMock(side_effect=raises)
    else:
        request.json = AsyncMock(return_value=payload)
    return request


def _call(fn, *args):
    return asyncio.run(fn(_View(), *args))


def test_views_return_503_after_unload(monkeypatch):
    hass = _hass()
    _setup(hass, monkeypatch, {"templates": {"a": {"card": {"type": "tile"}}}})
    asyncio.run(lc.async_unload_entry(hass, MagicMock()))

    assert _call(lc.LinkedCardsTemplatesView.get, _request(hass))[1] == 503
    assert _call(lc.LinkedCardsTemplateView.get, _request(hass), "a")[1] == 503
    payload = {"card": {"type": "tile"}}
    assert _call(lc.LinkedCardsTemplateView.post, _request(hass, payload, admin=True), "a")[1] == 503
    assert _call(lc.LinkedCardsTemplateView.delete, _request(hass, admin=True), "a")[1] == 503


def test_reload_registers_http_views_once(monkeypatch):
    hass = _hass()
    _setup(hass, monkeypatch)
    asyncio.run(lc.async_unload_entry(hass, MagicMock()))
    _setup(hass, monkeypatch)

    assert hass.http.register_view.call_count == 2  # two views, registered once
    assert hass.http.async_register_static_paths.await_count == 1
    result = _call(lc.LinkedCardsTemplatesView.get, _request(hass))
    assert result[1] == 200


def test_deeply_nested_post_is_rejected_not_crashed(monkeypatch):
    hass = _hass()
    _setup(hass, monkeypatch)
    request = _request(hass, admin=True, raises=RecursionError("too deep"))
    result = _call(lc.LinkedCardsTemplateView.post, request, "a")
    assert result[1] == 400


def test_deep_payload_rejected_before_serialising():
    payload = {"card": {"type": "tile"}, "variables": {}}
    node = payload["variables"]
    for _ in range(5000):
        node["x"] = {}
        node = node["x"]
    try:
        lc._validate_template(payload)
        assert False, "Should have raised"
    except ValueError as err:
        assert "nested" in str(err)

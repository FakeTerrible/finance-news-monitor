import pytest
import requests

from tools.http_client import HttpClientError, get_json, get_text, post_json


class FakeResponse:
    def __init__(self, payload=None, error=None, content=None):
        self._payload = payload
        self._error = error
        self.content = content if content is not None else b""

    def raise_for_status(self):
        if self._error is not None:
            raise self._error

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def test_get_json_passes_params_and_returns_payload(monkeypatch):
    captured = {}

    def fake_get(url, *, params=None, headers=None, timeout=None):
        captured.update(url=url, params=params, headers=headers, timeout=timeout)
        return FakeResponse({"code": "1"})

    monkeypatch.setattr(requests, "get", fake_get)
    assert get_json("https://example.com/api", params={"a": 1}, timeout=5) == {"code": "1"}
    assert captured == {
        "url": "https://example.com/api",
        "params": {"a": 1},
        "headers": None,
        "timeout": 5,
    }


def test_http_error_is_wrapped(monkeypatch):
    monkeypatch.setattr(
        requests, "get", lambda url, **kw: FakeResponse(error=requests.HTTPError("403"))
    )
    with pytest.raises(HttpClientError, match="403"):
        get_json("https://example.com/api")


def test_invalid_json_is_wrapped(monkeypatch):
    monkeypatch.setattr(
        requests, "get", lambda url, **kw: FakeResponse(payload=ValueError("bad json"))
    )
    with pytest.raises(HttpClientError, match="bad json"):
        get_json("https://example.com/api")


def test_get_text_decodes_utf8_and_passes_headers(monkeypatch):
    captured = {}

    def fake_get(url, *, params=None, headers=None, timeout=None):
        captured.update(url=url, headers=headers, timeout=timeout)
        return FakeResponse(content="财联社电报".encode("utf-8"))

    monkeypatch.setattr(requests, "get", fake_get)
    assert get_text("https://example.com/page", headers={"User-Agent": "test"}, timeout=7) == "财联社电报"
    assert captured == {
        "url": "https://example.com/page",
        "headers": {"User-Agent": "test"},
        "timeout": 7,
    }


def test_get_text_http_error_is_wrapped(monkeypatch):
    monkeypatch.setattr(
        requests, "get", lambda url, **kw: FakeResponse(error=requests.HTTPError("403"))
    )
    with pytest.raises(HttpClientError, match="403"):
        get_text("https://example.com/page")


def test_get_text_invalid_utf8_is_wrapped(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda url, **kw: FakeResponse(content=b"\xff\xfe"))
    with pytest.raises(HttpClientError, match="UTF-8"):
        get_text("https://example.com/page")


def test_post_json_passes_body_and_returns_payload(monkeypatch):
    captured = {}

    def fake_post(url, *, json=None, headers=None, timeout=None):
        captured.update(url=url, json=json, headers=headers, timeout=timeout)
        return FakeResponse({"data": [1]})

    monkeypatch.setattr(requests, "post", fake_post)
    body = {"pageNum": 1}
    assert post_json("https://example.com/api", json_body=body, headers={"H": "1"}) == {"data": [1]}
    assert captured == {
        "url": "https://example.com/api",
        "json": body,
        "headers": {"H": "1"},
        "timeout": 10.0,
    }


def test_post_json_http_error_is_wrapped(monkeypatch):
    monkeypatch.setattr(
        requests, "post", lambda url, **kw: FakeResponse(error=requests.HTTPError("500"))
    )
    with pytest.raises(HttpClientError, match="500"):
        post_json("https://example.com/api", json_body={})


def test_post_json_invalid_json_is_wrapped(monkeypatch):
    monkeypatch.setattr(
        requests, "post", lambda url, **kw: FakeResponse(payload=ValueError("bad json"))
    )
    with pytest.raises(HttpClientError, match="bad json"):
        post_json("https://example.com/api", json_body={})

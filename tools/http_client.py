"""与业务无关的 HTTP JSON / 文本客户端。

公开接口：
- HttpClientError：HTTP 请求或响应解析失败
- get_json：发起 GET 并返回解析后的 JSON
- get_text：发起 GET 并返回按 UTF-8 解码的文本
- post_json：发起 POST JSON 并返回解析后的 JSON
"""

from __future__ import annotations

from typing import Any

import requests

__all__ = ["HttpClientError", "get_json", "get_text", "post_json"]


class HttpClientError(Exception):
    """HTTP 请求或响应解析失败。"""


def _get_response(
    url: str,
    *,
    params: dict[str, Any] | None,
    headers: dict[str, str] | None,
    timeout: float,
) -> requests.Response:
    try:
        response = requests.get(url, params=params, headers=headers, timeout=timeout)
        response.raise_for_status()
        return response
    except requests.RequestException as exc:
        raise HttpClientError(f"GET {url} 失败: {exc}") from exc


def get_json(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> Any:
    response = _get_response(url, params=params, headers=headers, timeout=timeout)
    try:
        return response.json()
    except ValueError as exc:
        raise HttpClientError(f"GET {url} 的响应不是合法 JSON: {exc}") from exc


def get_text(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> str:
    response = _get_response(url, params=params, headers=headers, timeout=timeout)
    try:
        return response.content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HttpClientError(f"GET {url} 的响应不是合法 UTF-8 文本: {exc}") from exc


def post_json(
    url: str,
    *,
    json_body: dict[str, Any],
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> Any:
    try:
        response = requests.post(url, json=json_body, headers=headers, timeout=timeout)
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        raise HttpClientError(f"POST {url} 失败: {exc}") from exc

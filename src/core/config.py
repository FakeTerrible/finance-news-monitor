"""配置加载与校验。

公开接口：
- DEFAULT_CONFIG_PATH / LOCAL_OVERRIDE_PATH：默认配置路径
- SourceConfig / StorageConfig / AnalysisConfig / AppConfig：配置数据模型
- load_config：读取并校验配置，返回不可变的 AppConfig
"""

from __future__ import annotations

import json
from collections.abc import Mapping as MappingABC
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from src.core.models import SourceKind

__all__ = [
    "DEFAULT_CONFIG_PATH",
    "LOCAL_OVERRIDE_PATH",
    "SourceConfig",
    "StorageConfig",
    "AnalysisConfig",
    "AppConfig",
    "load_config",
]

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = _PROJECT_ROOT / "config/settings.json"
LOCAL_OVERRIDE_PATH = _PROJECT_ROOT / "config/local.json"

_REQUIRED_SOURCES = frozenset({"cls", "eastmoney", "official"})
_TOP_LEVEL_KEYS = frozenset(
    {"poll_interval_seconds", "sources", "storage", "analysis"}
)
_MIN_POLL_SECONDS = 10


def _require_mapping(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{name} 必须是 JSON 对象")
    return value


def _require_int(value: Any, name: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} 必须是不小于 {minimum} 的整数")
    return value


def _require_nonempty_str(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} 必须是非空字符串")
    return value


def _resolve_path(base_dir: Path, value: Any, name: str) -> Path:
    text = _require_nonempty_str(value, name)
    path = Path(text)
    return path if path.is_absolute() else (base_dir / path).resolve()


@dataclass(frozen=True)
class SourceConfig:
    enabled: bool
    endpoint: str
    endpoints: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise ValueError("sources.*.enabled 必须是布尔值")
        if not isinstance(self.endpoint, str):
            raise ValueError("sources.*.endpoint 必须是字符串")
        if not isinstance(self.endpoints, MappingABC):
            raise ValueError("sources.*.endpoints 必须是 JSON 对象")
        for name, url in self.endpoints.items():
            _require_nonempty_str(name, "sources.*.endpoints 键")
            if not isinstance(url, str):
                raise ValueError("sources.*.endpoints.* 必须是字符串")
            if self.enabled and not url.strip():
                raise ValueError("启用的消息源必须配置非空 endpoints 值")
        if self.enabled and not (
            self.endpoint.strip() or any(url.strip() for url in self.endpoints.values())
        ):
            raise ValueError("启用的消息源必须配置非空 endpoint 或 endpoints")


@dataclass(frozen=True)
class StorageConfig:
    db_path: Path
    retention_days: int

    def __post_init__(self) -> None:
        if not isinstance(self.db_path, Path) or not str(self.db_path).strip():
            raise ValueError("storage.db_path 必须是非空路径")
        _require_int(self.retention_days, "storage.retention_days", 1)


@dataclass(frozen=True)
class AnalysisConfig:
    lexicon_path: Path
    mapping_path: Path
    rule_version: str

    def __post_init__(self) -> None:
        if not isinstance(self.lexicon_path, Path) or not str(self.lexicon_path).strip():
            raise ValueError("analysis.lexicon_path 必须是非空路径")
        if not isinstance(self.mapping_path, Path) or not str(self.mapping_path).strip():
            raise ValueError("analysis.mapping_path 必须是非空路径")
        _require_nonempty_str(self.rule_version, "analysis.rule_version")


@dataclass(frozen=True)
class AppConfig:
    poll_interval_seconds: int
    sources: Mapping[SourceKind, SourceConfig]
    storage: StorageConfig
    analysis: AnalysisConfig

    def __post_init__(self) -> None:
        _require_int(self.poll_interval_seconds, "poll_interval_seconds", _MIN_POLL_SECONDS)
        if set(self.sources) != _REQUIRED_SOURCES:
            raise ValueError(f"sources 必须且只能包含 {sorted(_REQUIRED_SOURCES)}")
        if any(not isinstance(v, SourceConfig) for v in self.sources.values()):
            raise ValueError("sources 的值必须是 SourceConfig")


def load_config(path: str | Path | None = None) -> AppConfig:
    """读取 JSON 配置并校验。path 为 None 时 local.json 整体替代 settings.json。"""
    if path is None:
        candidate = LOCAL_OVERRIDE_PATH if LOCAL_OVERRIDE_PATH.is_file() else DEFAULT_CONFIG_PATH
    else:
        candidate = Path(path)
    if not candidate.is_file():
        raise FileNotFoundError(f"配置文件不存在: {candidate}")

    base_dir = candidate.resolve().parent
    try:
        data = json.loads(candidate.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"配置文件 JSON 解析失败: {candidate} ({exc})") from exc
    if not isinstance(data, dict):
        raise ValueError("配置根节点必须是 JSON 对象")
    unknown = set(data) - _TOP_LEVEL_KEYS
    if unknown:
        raise ValueError(f"配置包含未知顶层字段: {sorted(unknown)}")

    sources_raw = _require_mapping(data.get("sources"), "sources")
    missing = _REQUIRED_SOURCES - set(sources_raw)
    extra = set(sources_raw) - _REQUIRED_SOURCES
    if missing or extra:
        raise ValueError(
            f"sources 必须且只能包含 {sorted(_REQUIRED_SOURCES)}，"
            f"缺失 {sorted(missing)}，多余 {sorted(extra)}"
        )
    sources: dict[SourceKind, SourceConfig] = {}
    for name in sorted(_REQUIRED_SOURCES):
        item = _require_mapping(sources_raw[name], f"sources.{name}")
        endpoints_raw = _require_mapping(
            item.get("endpoints", {}), f"sources.{name}.endpoints"
        )
        sources[name] = SourceConfig(
            enabled=item.get("enabled"),
            endpoint=item.get("endpoint"),
            endpoints=MappingProxyType(dict(endpoints_raw)),
        )

    storage_raw = _require_mapping(data.get("storage"), "storage")
    storage = StorageConfig(
        db_path=_resolve_path(base_dir, storage_raw.get("db_path"), "storage.db_path"),
        retention_days=storage_raw.get("retention_days"),
    )

    analysis_raw = _require_mapping(data.get("analysis"), "analysis")
    analysis = AnalysisConfig(
        lexicon_path=_resolve_path(base_dir, analysis_raw.get("lexicon_path"), "analysis.lexicon_path"),
        mapping_path=_resolve_path(base_dir, analysis_raw.get("mapping_path"), "analysis.mapping_path"),
        rule_version=_require_nonempty_str(analysis_raw.get("rule_version"), "analysis.rule_version"),
    )

    return AppConfig(
        poll_interval_seconds=data.get("poll_interval_seconds"),
        sources=MappingProxyType(sources),
        storage=storage,
        analysis=analysis,
    )

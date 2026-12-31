"""情绪词典与股票/板块映射表加载与校验。

公开接口：TermRule、StockRef、Lexicon、load_lexicon
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from src.core.config import AnalysisConfig

__all__ = ["TermRule", "StockRef", "Lexicon", "load_lexicon"]


@dataclass(frozen=True)
class TermRule:
    term: str
    weight: float


@dataclass(frozen=True)
class StockRef:
    code: str
    name: str
    sectors: tuple[str, ...]


@dataclass(frozen=True)
class Lexicon:
    version: str
    bullish: tuple[TermRule, ...]
    bearish: tuple[TermRule, ...]
    negations: tuple[str, ...]
    sector_keywords: Mapping[str, tuple[str, ...]]
    stocks: tuple[StockRef, ...]


def _read_json(path: Path, name: str) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"{name} 文件不存在: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{name} JSON 解析失败: {path} ({exc})") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{name} 根节点必须是 JSON 对象")
    return data


def _nonempty_str(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} 必须是非空字符串")
    return value


def _parse_terms(raw: Any, name: str) -> tuple[TermRule, ...]:
    if not isinstance(raw, list):
        raise ValueError(f"{name} 必须是数组")
    rules: list[TermRule] = []
    seen: set[str] = set()
    for idx, item in enumerate(raw):
        field = f"{name}[{idx}]"
        if not isinstance(item, dict):
            raise ValueError(f"{field} 必须是对象")
        term = _nonempty_str(item.get("term"), f"{field}.term")
        if term in seen:
            raise ValueError(f"{field}.term 重复: {term!r}")
        seen.add(term)
        weight = item.get("weight")
        if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not 0.0 <= weight <= 1.0:
            raise ValueError(f"{field}.weight 必须在 0.0~1.0 之间")
        rules.append(TermRule(term=term, weight=float(weight)))
    return tuple(rules)


def _parse_str_list(raw: Any, name: str, *, allow_empty: bool = False) -> tuple[str, ...]:
    if not isinstance(raw, list):
        raise ValueError(f"{name} 必须是数组")
    values = tuple(_nonempty_str(item, f"{name}[{i}]") for i, item in enumerate(raw))
    if not allow_empty and not values:
        raise ValueError(f"{name} 不能为空")
    return values


def _parse_sector_keywords(raw: Any) -> Mapping[str, tuple[str, ...]]:
    if not isinstance(raw, dict):
        raise ValueError("sector_keywords 必须是对象")
    result: dict[str, tuple[str, ...]] = {}
    for sector, keywords in raw.items():
        sector = _nonempty_str(sector, "sector_keywords 键")
        result[sector] = _parse_str_list(keywords, f"sector_keywords.{sector}")
    return MappingProxyType(result)


def _parse_stocks(raw: Any) -> tuple[StockRef, ...]:
    if not isinstance(raw, list):
        raise ValueError("stocks 必须是数组")
    stocks: list[StockRef] = []
    seen: set[str] = set()
    for idx, item in enumerate(raw):
        field = f"stocks[{idx}]"
        if not isinstance(item, dict):
            raise ValueError(f"{field} 必须是对象")
        code = _nonempty_str(item.get("code"), f"{field}.code")
        if len(code) != 6 or not code.isdigit():
            raise ValueError(f"{field}.code 必须为 6 位数字: {code!r}")
        if code in seen:
            raise ValueError(f"{field}.code 重复: {code!r}")
        seen.add(code)
        name = _nonempty_str(item.get("name"), f"{field}.name")
        sectors = _parse_str_list(item.get("sectors"), f"{field}.sectors")
        stocks.append(StockRef(code=code, name=name, sectors=sectors))
    return tuple(stocks)


def load_lexicon(config: AnalysisConfig) -> Lexicon:
    """加载并校验词典与映射表，要求两文件版本号一致。"""
    lex_data = _read_json(config.lexicon_path, "词典")
    map_data = _read_json(config.mapping_path, "股票映射表")
    version = _nonempty_str(lex_data.get("version"), "词典.version")
    map_version = _nonempty_str(map_data.get("version"), "股票映射表.version")
    if version != map_version:
        raise ValueError(f"词典与映射表版本不一致: {version!r} != {map_version!r}")
    return Lexicon(
        version=version,
        bullish=_parse_terms(lex_data.get("bullish"), "bullish"),
        bearish=_parse_terms(lex_data.get("bearish"), "bearish"),
        negations=_parse_str_list(lex_data.get("negations"), "negations", allow_empty=True),
        sector_keywords=_parse_sector_keywords(lex_data.get("sector_keywords")),
        stocks=_parse_stocks(map_data.get("stocks")),
    )

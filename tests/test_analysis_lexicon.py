import json
from pathlib import Path

import pytest

from src.analysis.lexicon import Lexicon, load_lexicon
from src.core.config import AnalysisConfig, load_config

ROOT = Path(__file__).resolve().parent.parent


def lex_data(**overrides):
    data = {
        "version": "1.0.0",
        "bullish": [{"term": "中标", "weight": 0.8}],
        "bearish": [{"term": "处罚", "weight": 0.9}],
        "negations": ["未"],
        "sector_keywords": {"半导体": ["芯片"]},
    }
    data.update(overrides)
    return data


def map_data(**overrides):
    data = {
        "version": "1.0.0",
        "stocks": [{"code": "688981", "name": "中芯国际", "sectors": ["半导体"]}],
    }
    data.update(overrides)
    return data


def write_pair(tmp_path, lex, mapping):
    (tmp_path / "lexicon.json").write_text(json.dumps(lex, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "mapping.json").write_text(json.dumps(mapping, ensure_ascii=False), encoding="utf-8")
    return AnalysisConfig(
        lexicon_path=tmp_path / "lexicon.json",
        mapping_path=tmp_path / "mapping.json",
        rule_version="1.0.0",
    )


def test_load_shipped_lexicon_and_mapping():
    cfg = load_config(ROOT / "config/settings.json")
    lex = load_lexicon(cfg.analysis)
    assert isinstance(lex, Lexicon)
    assert lex.version == "1.0.0"
    assert len(lex.bullish) == 12
    assert len(lex.bearish) == 12
    assert len(lex.stocks) == 12
    assert lex.stocks[0].code == "600519"
    assert lex.stocks[0].name == "贵州茅台"
    with pytest.raises(TypeError):
        lex.sector_keywords["白酒"] = ()


def test_version_mismatch_raises(tmp_path):
    cfg = write_pair(tmp_path, lex_data(version="1.0.0"), map_data(version="2.0.0"))
    with pytest.raises(ValueError, match="版本不一致"):
        load_lexicon(cfg)


def test_missing_file_raises(tmp_path):
    cfg = write_pair(tmp_path, lex_data(), map_data())
    cfg.lexicon_path.unlink()
    with pytest.raises(FileNotFoundError):
        load_lexicon(cfg)


@pytest.mark.parametrize("bad_lex", [
    {"version": ""},
    {"bullish": "not-a-list"},
    {"bullish": [{"term": "中标", "weight": 1.5}]},
    {"bullish": [{"term": "中标", "weight": True}]},
    {"bullish": [{"term": "中标", "weight": 0.8}, {"term": "中标", "weight": 0.5}]},
    {"sector_keywords": {"": ["芯片"]}},
    {"sector_keywords": {"半导体": []}},
])
def test_invalid_lexicon_raises(tmp_path, bad_lex):
    data = lex_data(**bad_lex)
    cfg = write_pair(tmp_path, data, map_data())
    with pytest.raises(ValueError):
        load_lexicon(cfg)


@pytest.mark.parametrize("bad_map", [
    {"stocks": "bad"},
    {"stocks": [{"code": "12345", "name": "A", "sectors": ["半导体"]}]},
    {"stocks": [{"code": "688981", "name": "", "sectors": ["半导体"]}]},
    {"stocks": [{"code": "688981", "name": "A", "sectors": []}]},
    {"stocks": [
        {"code": "688981", "name": "A", "sectors": ["半导体"]},
        {"code": "688981", "name": "B", "sectors": ["半导体"]},
    ]},
])
def test_invalid_mapping_raises(tmp_path, bad_map):
    cfg = write_pair(tmp_path, lex_data(), map_data(**bad_map))
    with pytest.raises(ValueError):
        load_lexicon(cfg)

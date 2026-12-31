import json
from pathlib import Path

import pytest

import src.core.config as config_module
from src.core.config import DEFAULT_CONFIG_PATH, AppConfig, load_config


def base_data():
    return {
        "poll_interval_seconds": 30,
        "sources": {
            "cls": {"enabled": True, "endpoint": "https://example.com/cls"},
            "eastmoney": {"enabled": False, "endpoint": ""},
            "official": {"enabled": False, "endpoint": ""},
        },
        "storage": {"db_path": "data/news.db", "retention_days": 30},
        "analysis": {
            "lexicon_path": "config/lexicon.json",
            "mapping_path": "config/stock_mapping.json",
            "rule_version": "1.0.0",
        },
    }


def write_config(directory: Path, data, name: str = "settings.json") -> Path:
    path = directory / name
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def test_load_config_resolves_relative_paths_against_config_dir(tmp_path):
    path = write_config(tmp_path, base_data())
    cfg = load_config(path)
    assert isinstance(cfg, AppConfig)
    assert cfg.poll_interval_seconds == 30
    assert cfg.sources["cls"].enabled is True
    assert cfg.storage.db_path == (tmp_path / "data/news.db").resolve()
    assert cfg.analysis.lexicon_path == (tmp_path / "config/lexicon.json").resolve()
    assert cfg.analysis.mapping_path == (tmp_path / "config/stock_mapping.json").resolve()
    assert cfg.analysis.rule_version == "1.0.0"


def test_load_config_keeps_absolute_paths(tmp_path):
    data = base_data()
    data["storage"]["db_path"] = str(tmp_path / "abs.db")
    cfg = load_config(write_config(tmp_path, data))
    assert cfg.storage.db_path == (tmp_path / "abs.db").resolve()


def test_sources_mapping_is_immutable(tmp_path):
    cfg = load_config(write_config(tmp_path, base_data()))
    with pytest.raises(TypeError):
        cfg.sources["cls"] = None


def test_default_paths_anchor_to_project_root(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert DEFAULT_CONFIG_PATH.is_file()
    assert load_config(DEFAULT_CONFIG_PATH).poll_interval_seconds == 30


def test_local_json_replaces_settings_entirely(tmp_path, monkeypatch):
    settings = write_config(tmp_path, base_data(), "settings.json")
    local = tmp_path / "local.json"
    monkeypatch.setattr(config_module, "DEFAULT_CONFIG_PATH", settings)
    monkeypatch.setattr(config_module, "LOCAL_OVERRIDE_PATH", local)

    local_data = base_data()
    local_data["poll_interval_seconds"] = 60
    write_config(tmp_path, local_data, "local.json")
    assert load_config().poll_interval_seconds == 60

    # 整体替代而非合并：local.json 缺少必填字段时应报错
    write_config(tmp_path, {"poll_interval_seconds": 60}, "local.json")
    with pytest.raises(ValueError):
        load_config()

    # 显式指定路径时绕过 local.json
    assert load_config(settings).poll_interval_seconds == 30


def test_missing_config_raises_file_not_found(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "not_exists.json")


def test_invalid_json_raises_value_error(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{broken", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON 解析失败"):
        load_config(path)


@pytest.mark.parametrize("mutate", [
    lambda d: d.update({"unknown_key": 1}),
    lambda d: d.update({"poll_interval_seconds": 9}),
    lambda d: d.update({"poll_interval_seconds": True}),
    lambda d: d.update({"poll_interval_seconds": "30"}),
    lambda d: d["sources"].pop("cls"),
    lambda d: d["sources"].update({"extra": {"enabled": False, "endpoint": ""}}),
    lambda d: d["sources"]["cls"].update({"enabled": 1}),
    lambda d: d["sources"]["cls"].update({"enabled": True, "endpoint": ""}),
    lambda d: d["storage"].update({"retention_days": 0}),
    lambda d: d["storage"].update({"db_path": "  "}),
    lambda d: d["analysis"].update({"rule_version": ""}),
    lambda d: d["analysis"].update({"lexicon_path": ""}),
    lambda d: d["sources"]["official"].update({"enabled": True, "endpoints": {"szse": ""}}),
    lambda d: d["sources"]["official"].update({"endpoints": "not-a-dict"}),
    lambda d: d["sources"]["official"].update({"endpoints": {"": "https://example.com"}}),
    lambda d: d["sources"]["official"].update({"endpoints": {"szse": 123}}),
])
def test_invalid_config_raises_value_error(tmp_path, mutate):
    data = base_data()
    mutate(data)
    with pytest.raises(ValueError):
        load_config(write_config(tmp_path, data))


def test_poll_interval_min_boundary(tmp_path):
    data = base_data()
    data["poll_interval_seconds"] = 9
    with pytest.raises(ValueError, match="poll_interval_seconds 必须是不小于 10 的整数"):
        load_config(write_config(tmp_path, data))

    data["poll_interval_seconds"] = 10
    assert load_config(write_config(tmp_path, data)).poll_interval_seconds == 10


def test_endpoints_allow_multi_endpoint_source(tmp_path):
    data = base_data()
    data["sources"]["official"] = {
        "enabled": True,
        "endpoint": "",
        "endpoints": {
            "szse": "https://example.com/szse",
            "sse": "https://example.com/sse",
        },
    }
    cfg = load_config(write_config(tmp_path, data))
    assert dict(cfg.sources["official"].endpoints) == {
        "szse": "https://example.com/szse",
        "sse": "https://example.com/sse",
    }
    with pytest.raises(TypeError):
        cfg.sources["official"].endpoints["szse"] = "https://example.com/other"


def test_shipped_settings_json_loads():
    repo_root = Path(__file__).resolve().parent.parent
    cfg = load_config(repo_root / "config/settings.json")
    assert cfg.poll_interval_seconds == 30
    assert cfg.storage.retention_days == 3
    assert set(cfg.sources) == {"cls", "eastmoney", "official"}
    assert all(s.enabled for s in cfg.sources.values())
    assert all(s.endpoint or s.endpoints for s in cfg.sources.values())
    assert set(cfg.sources["official"].endpoints) == {"szse", "sse"}

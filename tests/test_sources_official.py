import logging
from datetime import datetime, timezone

import pytest

import src.sources.official as official_module
from src.core.config import SourceConfig
from src.core.models import build_message_id
from src.sources.base import SourceError
from src.sources.official import OfficialSource
from tools.http_client import HttpClientError

CONFIG = SourceConfig(
    enabled=True,
    endpoint="",
    endpoints={
        "szse": "https://www.szse.cn/api/disc/announcement/annList",
        "sse": "https://query.sse.com.cn/security/stock/queryCompanyBulletin.do",
    },
)
NOW = datetime(2026, 12, 27, 5, 20, tzinfo=timezone.utc)
SZSE_TIME = "2026-12-26 00:00:00"
SSE_TIME = "2026-12-25 16:43:32"


def szse_item(
    item_id="c00881c0-5e2d-4fa1-899c-fc75e0e14305",
    title="新兴铸管：关于召开2026年第五次临时股东会的提示性公告",
    publish_time=SZSE_TIME,
    attach_path="/disc/disk03/finalpage/2026-12-26/32d57e3a.PDF",
    attach_format="PDF",
):
    return {
        "id": item_id,
        "annId": 1225747752,
        "title": title,
        "content": None,
        "publishTime": publish_time,
        "attachPath": attach_path,
        "attachFormat": attach_format,
        "secCode": ["000778"],
        "secName": ["新兴铸管"],
    }


def sse_item(
    title="河南中原高速公路股份有限公司关于申请统一注册债务融资工具的公告",
    url="/disclosure/listedinfo/announcement/c/new/2026-12-26/600020_20261226_JKFL.pdf",
    adddate=SSE_TIME,
    ssedate="2026-12-26",
):
    return {
        "TITLE": title,
        "SECURITY_CODE": "600020",
        "SECURITY_NAME": "中原高速",
        "SSEDATE": ssedate,
        "ADDDATE": adddate,
        "URL": url,
        "BULLETIN_TYPE": "其它",
    }


def szse_payload(items=None):
    return {"announceCount": 4831938, "data": items if items is not None else [szse_item()]}


def sse_payload(items=None):
    return {"pageHelp": {"total": 3077391, "data": items if items is not None else [sse_item()]}}


def patch_clients(monkeypatch, *, post_fn=None, get_fn=None):
    monkeypatch.setattr(
        official_module,
        "post_json",
        post_fn or (lambda url, **kw: szse_payload()),
    )
    monkeypatch.setattr(
        official_module,
        "get_json",
        get_fn or (lambda url, **kw: sse_payload()),
    )


def test_fetch_merges_szse_and_sse_and_passes_params(monkeypatch):
    captured = {}
    post_calls = []

    def fake_post(url, **kw):
        post_calls.append(url)
        captured["post"] = kw
        return szse_payload([szse_item(), szse_item(item_id="other-id", title="另一条公告")])

    def fake_get(url, **kw):
        captured["get"] = kw
        return sse_payload()

    patch_clients(monkeypatch, post_fn=fake_post, get_fn=fake_get)
    items = OfficialSource(CONFIG).fetch()
    assert len(items) == 3

    assert items[0].source_id == "c00881c0-5e2d-4fa1-899c-fc75e0e14305"
    assert items[0].title.startswith("新兴铸管")
    assert items[0].content == ""
    assert items[0].published_at == datetime(2026, 12, 26, 0, 0, 0)
    assert items[0].url == "https://disc.static.szse.cn/download/disc/disk03/finalpage/2026-12-26/32d57e3a.PDF"
    assert items[0].raw["secCode"] == ["000778"]

    assert items[2].source_id == sse_item()["URL"]
    assert items[2].content == ""
    assert items[2].published_at == datetime(2026, 12, 25, 16, 43, 32)
    assert items[2].url is None
    assert items[2].raw["SECURITY_CODE"] == "600020"

    assert captured["post"]["json_body"] == {
        "channelCode": ["listedNotice_disc"],
        "pageSize": 20,
        "pageNum": 1,
    }
    assert "Referer" in captured["post"]["headers"]
    assert captured["get"]["params"]["pageHelp.pageSize"] == "20"
    assert "Referer" in captured["get"]["headers"]
    assert post_calls == [CONFIG.endpoints["szse"]]


def test_fetch_messages_end_to_end(monkeypatch):
    patch_clients(monkeypatch)
    msgs = OfficialSource(CONFIG).fetch_messages(now=NOW)
    assert len(msgs) == 2
    assert all(m.source == "official" and m.fetched_at == NOW for m in msgs)
    assert msgs[0].id == build_message_id("official", szse_item()["id"])
    assert msgs[0].published_at == datetime(2026, 12, 25, 16, 0, tzinfo=timezone.utc)
    assert msgs[1].id == build_message_id("official", sse_item()["URL"])
    assert msgs[1].published_at == datetime(2026, 12, 25, 8, 43, 32, tzinfo=timezone.utc)


def test_sse_falls_back_to_date_when_adddate_missing(monkeypatch):
    patch_clients(monkeypatch, get_fn=lambda url, **kw: sse_payload([sse_item(adddate=None)]))
    items = OfficialSource(CONFIG).fetch()
    assert items[1].published_at == datetime(2026, 12, 26, 0, 0, 0)


@pytest.mark.parametrize("overrides", [
    {"attach_format": "XLS"},
    {"attach_path": "relative/path.PDF"},
    {"attach_path": None},
])
def test_szse_url_only_for_pdf_absolute_path(monkeypatch, overrides):
    patch_clients(monkeypatch, post_fn=lambda url, **kw: szse_payload([szse_item(**overrides)]))
    assert OfficialSource(CONFIG).fetch()[0].url is None


def test_bad_items_skipped_with_warning(monkeypatch, caplog):
    patch_clients(
        monkeypatch,
        post_fn=lambda url, **kw: szse_payload([
            {"id": "bad", "title": "缺时间"},
            szse_item(),
        ]),
        get_fn=lambda url, **kw: sse_payload([
            {"TITLE": "缺路径", "ADDDATE": SSE_TIME},
            sse_item(),
        ]),
    )
    with caplog.at_level(logging.WARNING, logger="src.sources.official"):
        items = OfficialSource(CONFIG).fetch()
    assert len(items) == 2
    assert caplog.text.count("跳过无法解析的") == 2


def test_one_exchange_failure_does_not_block_other(monkeypatch, caplog):
    patch_clients(
        monkeypatch,
        post_fn=lambda url, **kw: (_ for _ in ()).throw(HttpClientError("深交所超时")),
    )
    with caplog.at_level(logging.WARNING, logger="src.sources.official"):
        items = OfficialSource(CONFIG).fetch()
    assert len(items) == 1
    assert items[0].source_id == sse_item()["URL"]
    assert "深交所超时" in caplog.text


def test_all_exchanges_failed_raises_source_error(monkeypatch):
    def fail(url, **kw):
        raise HttpClientError("网络不可用")

    patch_clients(monkeypatch, post_fn=fail, get_fn=fail)
    with pytest.raises(SourceError, match="全部子源失败"):
        OfficialSource(CONFIG).fetch()


@pytest.mark.parametrize("post_payload,get_payload", [
    ({"data": "bad"}, sse_payload()),
    (szse_payload(), {"pageHelp": {"data": None}}),
    (["not", "a", "dict"], sse_payload()),
])
def test_bad_response_shape_is_reported(monkeypatch, caplog, post_payload, get_payload):
    patch_clients(
        monkeypatch,
        post_fn=lambda url, **kw: post_payload,
        get_fn=lambda url, **kw: get_payload,
    )
    with caplog.at_level(logging.WARNING, logger="src.sources.official"):
        items = OfficialSource(CONFIG).fetch()
    assert len(items) == 1
    assert "子源失败" in caplog.text


def test_single_endpoint_falls_back_to_szse_protocol(monkeypatch):
    single = SourceConfig(enabled=True, endpoint=CONFIG.endpoints["szse"])
    patch_clients(monkeypatch)
    items = OfficialSource(single).fetch()
    assert len(items) == 1
    assert items[0].source_id == szse_item()["id"]


def test_no_endpoint_raises_source_error():
    empty = SourceConfig(enabled=False, endpoint="")
    with pytest.raises(SourceError, match="未配置端点"):
        OfficialSource(empty).fetch()


def test_empty_lists(monkeypatch):
    patch_clients(
        monkeypatch,
        post_fn=lambda url, **kw: szse_payload([]),
        get_fn=lambda url, **kw: sse_payload([]),
    )
    assert OfficialSource(CONFIG).fetch() == []

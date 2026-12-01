# -*- coding: utf-8 -*-
"""看板 server 冒烟测试：线程内起 HTTPServer，验证静态页、SQLite 接口与 CSV 导出。"""
import json
import os
import sys
import threading
import urllib.request
from functools import partial
from http.server import HTTPServer
from pathlib import Path
from urllib.parse import quote

import pytest

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "sample_data"
sys.path.insert(0, str(ROOT / "src"))

from fanqie_index import web as W


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    db = tmp_path_factory.mktemp("db") / "web_test.db"
    srv = HTTPServer(("127.0.0.1", 0), partial(W.Handler, data_dir=str(SAMPLE), db_path=str(db)))
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield port
    srv.shutdown()


def _get(port, path):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as r:
        return r.status, r.read()


def test_index_html(server):
    st, body = _get(server, "/")
    assert st == 200 and b"<html" in body
    text = body.decode("utf-8")
    assert "新书雷达" in text
    assert "过滤成名作家" in text
    assert "dateMode" in text or "segDateMode" in text


def test_static_assets(server):
    st, body = _get(server, "/static/style.css")
    assert st == 200 and b"--bg" in body
    st, body = _get(server, "/static/app.js")
    assert st == 200
    js = body.decode("utf-8")
    assert "daily_delta" in js and "start_date" in js and "exclude_established" in js


def test_api_meta(server):
    st, body = _get(server, "/api/meta")
    d = json.loads(body)
    assert d["available"] is True
    assert d["last_date"] == "2026-09-06"
    assert d["books"] > 0 and d["rank_rows"] > 0
    assert d["default_max_works"] == 2
    assert d["default_min_old_reads"] == 10000


def test_api_dates(server):
    st, body = _get(server, "/api/dates")
    d = json.loads(body)
    assert "2026-09-06" in d["dates"]


def test_api_platforms(server):
    st, body = _get(server, "/api/platforms")
    d = json.loads(body)
    names = {p["name"] for p in d["items"]}
    assert {"fanqie", "qimao"} <= names
    qm = next(p for p in d["items"] if p["name"] == "qimao")
    assert qm["metric_label"] == "热度"


def test_api_books(server):
    st, body = _get(server, "/api/books?channel=female&rank=new&top=50")
    d = json.loads(body)
    assert d["count"] > 0
    b = d["items"][0]
    for key in ("book_id", "title", "author", "reads", "daily_reads_delta", "author_status", "rank_pos"):
        assert key in b
    assert isinstance(d["categories"], list) and d["categories"]
    # 单日快照：无前日基线，日增量为 null
    assert all(x["daily_reads_delta"] is None for x in d["items"])


def test_api_books_pagination_and_filters(server):
    st, body = _get(server, "/api/books?channel=female&rank=new&top=3")
    d = json.loads(body)
    assert d["count"] == 3
    st, body = _get(server, "/api/books?channel=female&rank=new&status=serial&top=5")
    d2 = json.loads(body)
    assert all("连载" in (x.get("status") or "") or not x.get("status") for x in d2["items"]) or d2["count"] == 0


def test_api_book_detail(server):
    st, body = _get(server, "/api/books?channel=female&rank=new&top=1")
    bid = json.loads(body)["items"][0]["book_id"]
    st, body = _get(server, f"/api/book?book_id={bid}")
    d = json.loads(body)
    assert d["available"] is True
    assert d["item"]["intro"]
    assert len(d["item"]["history"]) >= 1
    st, body = _get(server, "/api/book?book_id=9999999999")
    assert json.loads(body)["available"] is False


def test_api_trend_single_day(server):
    st, body = _get(server, "/api/trend?channel=female&rank=new")
    d = json.loads(body)
    # 示例数据只有单日快照 → available=False + hint；接口结构完整
    assert d["available"] is False and d["hint"]
    assert "available" in d


def test_api_heat(server):
    st, body = _get(server, "/api/heat?channel=female&rank=new&top=5")
    d = json.loads(body)
    assert d["count"] > 0 and d["items"]
    assert "avg_daily_delta" in d["items"][0]


def test_api_find(server):
    st, body = _get(server, "/api/books?channel=female&rank=new&top=1")
    name = json.loads(body)["items"][0]["title"][:2]
    st, body = _get(server, "/api/find?q=" + quote(name))
    d = json.loads(body)
    assert d["count"] >= 1


def test_api_export_csv(server):
    st, body = _get(server, "/api/export?channel=female&rank=new&top=10")
    text = body.decode("utf-8-sig")
    assert "书名" in text and "日增量" in text and "指标类型" in text
    assert text.count("\n") >= 2


def test_api_bad_date_returns_400(server):
    req = urllib.request.Request(f"http://127.0.0.1:{server}/api/books?date=" + quote("坏日期"))
    with pytest.raises(urllib.error.HTTPError) as ei:
        urllib.request.urlopen(req, timeout=10)
    assert ei.value.code == 400


def test_scrape_stop_no_task(server):
    req = urllib.request.Request(f"http://127.0.0.1:{server}/api/scrape/stop", method="POST", data=b"")
    with urllib.request.urlopen(req, timeout=10) as r:
        d = json.loads(r.read())
    assert d["ok"] is True


def test_api_enrich_status(server):
    st, body = _get(server, "/api/enrich/status")
    d = json.loads(body)
    assert d["running"] is False
    assert "logs" in d and "progress" in d


def test_enrich_stop_no_task(server):
    req = urllib.request.Request(f"http://127.0.0.1:{server}/api/enrich/stop", method="POST", data=b"")
    with urllib.request.urlopen(req, timeout=10) as r:
        d = json.loads(r.read())
    assert d["ok"] is True

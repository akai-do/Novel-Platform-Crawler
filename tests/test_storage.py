# -*- coding: utf-8 -*-
"""STORAGE / ANALYSIS 阶段一测试：迁移、单日与区间日增量、成名作家过滤、作者档案与 CSV。"""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "sample_data"
sys.path.insert(0, str(ROOT / "src"))

from fanqie_index import analysis as AN
from fanqie_index import storage as ST


@pytest.fixture()
def conn(tmp_path):
    c = ST.connect(db_path=tmp_path / "test.db")
    yield c
    c.close()


def _book(bid, title, author, reads, **kw):
    b = {
        "book_id": bid,
        "title": title,
        "author": author,
        "reads": reads,
        "category": kw.get("category", "古风世情"),
        "url": f"https://fanqienovel.com/page/{bid}",
        "intro": kw.get("intro", ""),
        "tags": kw.get("tags", []),
        "status": kw.get("status", "连载中"),
        "rating": kw.get("rating"),
        "rank_pos": kw.get("rank_pos", 1),
    }
    return b


def test_parse_reads():
    assert ST.parse_reads("24.1万") == 241000
    assert ST.parse_reads("1.2亿") == 120000000
    assert ST.parse_reads(3000) == 3000
    assert ST.parse_reads("186293") == 186293
    assert ST.parse_reads(None) == 0


def test_normalize_date_formats():
    assert ST.normalize_date("2026-11-29") == "2026-11-29"
    assert ST.normalize_date("2026/11/29") == "2026-11-29"
    assert ST.normalize_date("20261129") == "2026-11-29"
    assert ST.normalize_date("2026年11月29日") == "2026-11-29"
    assert ST.normalize_date("11月29日", default_year=2026) == "2026-11-29"
    assert ST.normalize_date("") == ""
    with pytest.raises(ValueError):
        ST.normalize_date("下周三")


def test_migrate_sample_dir(conn):
    res = ST.migrate_json_dir(conn, SAMPLE)
    assert res["files"] >= 3 and res["rows"] > 0
    st = ST.stats(conn)
    assert st["available"] is True
    assert st["last_date"] == "2026-09-06"
    # 再次迁移：已导入且 mtime 未变 → 不重复导入
    again = ST.migrate_json_dir(conn, SAMPLE)
    assert again["files"] == 0


def test_single_day_no_baseline(conn):
    ST.upsert_rank_snapshot(conn, "fanqie", "female", "new", "2026-11-01", [
        _book("1", "书甲", "作者甲", "1000"),
        _book("2", "书乙", "作者乙", "500", rank_pos=2),
    ])
    res = ST.query_books(conn, target_date="2026-11-01", exclude_established=True)
    assert res["mode"] == "day" and res["date"] == "2026-11-01"
    assert res["prev_date"] == ""
    assert res["count"] == 2
    for it in res["items"]:
        assert it["daily_reads_delta"] is None
        assert it["is_exact_daily"] is False


def test_exact_daily_delta(conn):
    ST.upsert_rank_snapshot(conn, "fanqie", "female", "new", "2026-11-28", [
        _book("1", "书甲", "作者甲", "1000", rank_pos=2),
        _book("2", "书乙", "作者乙", "500", rank_pos=1),
    ])
    ST.upsert_rank_snapshot(conn, "fanqie", "female", "new", "2026-11-29", [
        _book("1", "书甲", "作者甲", "1600", rank_pos=1),
        _book("2", "书乙", "作者乙", "620", rank_pos=2),
    ])
    res = ST.query_books(conn, target_date="2026-11-29", sort="daily_delta")
    assert res["prev_date"] == "2026-11-28"
    by_id = {b["book_id"]: b for b in res["items"]}
    a = by_id["1"]
    assert a["daily_reads_delta"] == 600 and a["is_exact_daily"] is True
    assert a["delta_days"] == 1
    assert a["delta_pos"] == 1  # 从第 2 名升到第 1 名
    assert res["items"][0]["book_id"] == "1"  # 日增量排序第一


def test_average_delta_across_gap(conn):
    ST.upsert_rank_snapshot(conn, "fanqie", "female", "new", "2026-11-27", [
        _book("9", "书丙", "作者丙", "1000"),
    ])
    ST.upsert_rank_snapshot(conn, "fanqie", "female", "new", "2026-11-29", [
        _book("9", "书丙", "作者丙", "1600"),
    ])
    res = ST.query_books(conn, target_date="2026-11-29")
    it = res["items"][0]
    assert it["reads_delta"] == 600
    assert it["delta_days"] == 2
    assert it["daily_reads_delta"] == 300
    assert it["is_exact_daily"] is False


def test_range_query(conn):
    ST.upsert_rank_snapshot(conn, "fanqie", "female", "new", "2026-11-27", [
        _book("9", "书丙", "作者丙", "1000", rank_pos=3),
    ])
    ST.upsert_rank_snapshot(conn, "fanqie", "female", "new", "2026-11-28", [
        _book("9", "书丙", "作者丙", "1300", rank_pos=2),
    ])
    ST.upsert_rank_snapshot(conn, "fanqie", "female", "new", "2026-11-29", [
        _book("9", "书丙", "作者丙", "1900", rank_pos=1),
    ])
    res = ST.query_books(conn, start_date="2026-11-27", end_date="2026-11-29")
    assert res["mode"] == "range"
    it = res["items"][0]
    assert it["reads_delta"] == 900
    assert it["daily_reads_delta"] == 450  # 900 / 2 天
    assert it["days_on_rank"] == 3
    assert it["best_pos"] == 1
    assert it["first_date"] == "2026-11-27" and it["last_date"] == "2026-11-29"


def test_qimao_metric_label(conn):
    ST.upsert_rank_snapshot(conn, "qimao", "female", "new", "2026-12-01", [
        _book("q1", "七猫书", "七猫作者", "76000"),
    ])
    res = ST.query_books(conn, platform="qimao", target_date="2026-12-01")
    it = res["items"][0]
    assert it["metric_label"] == "热度"
    assert it["platform_label"] == "七猫"


def test_author_filter(conn):
    ST.upsert_author(conn, "fanqie", "大神甲", author_id="a1", is_signed_god=True, badge="金番作家")
    ST.upsert_author(conn, "fanqie", "老作者乙", works_count=5)
    ST.upsert_author(conn, "fanqie", "万读丙", works_count=1, max_old_reads=120000)
    # 纯新人：作品 1 本、无老书
    ST.upsert_author(conn, "fanqie", "新人丁", works_count=1, max_old_reads=3000)

    books = [
        _book("101", "大神新书", "大神甲", "8000"),
        _book("102", "老手新书", "老作者乙", "7000"),
        _book("103", "万读新书", "万读丙", "6000"),
        _book("104", "新人新书", "新人丁", "5000"),
        _book("105", "未核验新书", "神秘戊", "4000"),
    ]
    ST.upsert_rank_snapshot(conn, "fanqie", "male", "new", "2026-11-29", books)

    kept = ST.query_books(conn, channel="male", target_date="2026-11-29", exclude_established=True)
    assert {b["book_id"] for b in kept["items"]} == {"104", "105"}
    assert kept["filtered_established"] == 3

    all_books = ST.query_books(conn, channel="male", target_date="2026-11-29", exclude_established=False)
    assert all_books["count"] == 5

    statuses = {b["book_id"]: b["author_status"] for b in all_books["items"]}
    assert statuses["101"] == "established"
    assert statuses["104"] == "rookie"
    assert statuses["105"] == "pending"


def test_max_works_threshold_configurable(conn):
    ST.upsert_author(conn, "fanqie", "三本作者", works_count=3)
    ST.upsert_rank_snapshot(conn, "fanqie", "female", "new", "2026-11-29", [
        _book("201", "三本作者新书", "三本作者", "1000"),
    ])
    # N=2（默认）：3 本 > 2 → 过滤
    strict = ST.query_books(conn, target_date="2026-11-29", exclude_established=True, max_works=2)
    assert strict["count"] == 0
    # N=3：3 本并不大于 3 → 保留
    loose = ST.query_books(conn, target_date="2026-11-29", exclude_established=True, max_works=3)
    assert loose["count"] == 1


def test_book_detail_and_history(conn):
    ST.upsert_rank_snapshot(conn, "fanqie", "female", "new", "2026-11-28", [
        _book("301", "详情书", "详情作者", "1000", rating=7.5, tags=["穿越", "系统"]),
    ])
    ST.upsert_rank_snapshot(conn, "fanqie", "female", "new", "2026-11-29", [
        _book("301", "详情书", "详情作者", "1500", rating=8.0, tags=["穿越", "系统"]),
    ])
    d = ST.get_book_detail(conn, "301")
    assert d is not None
    assert d["title"] == "详情书"
    assert d["rating"] == 8.0
    assert d["tags"] == ["穿越", "系统"]
    assert len(d["history"]) == 2
    assert d["history"][1]["daily_reads_delta"] == 500


def test_category_and_tag_filters(conn):
    ST.upsert_rank_snapshot(conn, "fanqie", "female", "new", "2026-11-29", [
        _book("401", "古风书", "作者甲", "1000", category="古风世情", tags=["穿越", "系统"]),
        _book("402", "现言书", "作者乙", "900", category="现言脑洞", tags=["豪门"]),
    ])
    by_cat = ST.query_books(conn, target_date="2026-11-29", category="古风世情")
    assert [b["book_id"] for b in by_cat["items"]] == ["401"]
    by_tag = ST.query_books(conn, target_date="2026-11-29", tag="豪门")
    assert [b["book_id"] for b in by_tag["items"]] == ["402"]


def test_csv_export(conn):
    ST.upsert_rank_snapshot(conn, "fanqie", "female", "new", "2026-11-28", [
        _book("501", "导出书", "导出作者", "1000"),
    ])
    ST.upsert_rank_snapshot(conn, "fanqie", "female", "new", "2026-11-29", [
        _book("501", "导出书", "导出作者", "1300"),
    ])
    res = ST.query_books(conn, target_date="2026-11-29")
    text = AN.books_to_csv(res["items"])
    assert text.startswith("﻿")
    assert "书名" in text and "日增量" in text and "指标类型" in text
    assert "导出书" in text and "+300" not in text and "300" in text


def test_trend_analysis():
    now = [
        {"book_id": "1", "title": "甲", "reads": 1600, "rank_pos": 1},
        {"book_id": "2", "title": "乙", "reads": 500, "rank_pos": 2},
    ]
    prev = [
        {"book_id": "1", "title": "甲", "reads": 1000, "rank_pos": 2},
        {"book_id": "3", "title": "丙", "reads": 800, "rank_pos": 1},
    ]
    t = AN.trend(now, prev, days_diff=2)
    assert [e["title"] for e in t["entered"]] == ["乙"]
    assert [d["title"] for d in t["dropped"]] == ["丙"]
    m = {x["book_id"]: x for x in t["moved"]}["1"]
    assert m["delta_pos"] == 1
    assert m["daily_reads_delta"] == 300  # 600 / 2 天
    assert t["summary"]["days_diff"] == 2

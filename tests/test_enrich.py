# -*- coding: utf-8 -*-
"""详情/作者补全解析与编排测试（全部离线，注入假 fetcher）。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fanqie_index import enrich as EN
from fanqie_index import storage as ST


@pytest.fixture()
def conn(tmp_path):
    c = ST.connect(db_path=tmp_path / "test.db")
    yield c
    c.close()


def test_parse_book_info():
    data = {
        "bookId": "1",
        "bookName": "测试书",
        "authorName": "作者甲",
        "authorId": "a1",
        "abstract": "简介\n第二行",
        "creationStatus": "1",
        "wordNumber": "250000",
        "readCount": "12345",
        "lastPublishTime": "1700000000",
        "thumbUri": "https://img/cover.jpg",
        "categoryV2": [
            {"Name": "古风世情", "MainCategory": True},
            {"Name": "穿越", "MainCategory": False},
            {"Name": "系统", "MainCategory": False},
        ],
    }
    d = EN.parse_book_info(data)
    assert d["title"] == "测试书"
    assert d["author"] == "作者甲" and d["author_id"] == "a1"
    assert d["category"] == "古风世情"
    assert d["tags"] == ["穿越", "系统"]
    assert d["status"] == "连载中"
    assert d["word_count"] == 250000
    assert d["read_count"] == 12345
    assert d["last_publish_time"] == 1700000000
    assert "\n" not in d["intro"]
    assert d["rating"] is None


def test_parse_book_info_rating_when_present():
    d = EN.parse_book_info({"bookId": "2", "bookName": "x", "score": "8.6"})
    assert d["rating"] == 8.6
    d2 = EN.parse_book_info({"bookId": "3", "bookName": "y", "creationStatus": "0"})
    assert d2["status"] == "完结"


def test_parse_author_html():
    html = """
    <div class="first"><h1 class="title font-x">大神甲</h1><div class="mark">番茄大神作家</div></div>
    <div class="right">
      <div class="first"><div>作品总字数</div><div class="bottom"><span class="big font-x">4,076,710</span><span class="unit">字</span></div></div>
      <div class="second"><div>粉丝数</div><div class="bottom"><span class="big font-x">123,546</span><span class="unit">人</span></div></div>
      <div class="third"><div>创作天数</div><div class="bottom"><span class="big font-x">1,931</span><span class="unit">天</span></div></div>
    </div>
    <div class="author-wroks"><div class="header-title">全部作品（3）</div>
      <div class="book-item"><div class="content">
        <h2 class="title"><a href="/page/111" class="font-x">书一</a></h2>
        <div class="status font-x">已完结<!-- -->·穿越·系统</div>
      </div><div class="right"><div><span class="big font-x">28.6</span><span class="text1">万<!-- -->字</span></div></div></div>
      <div class="book-item"><div class="content">
        <h2 class="title"><a href="/page/222" class="font-x">书二</a></h2>
        <div class="status font-x">连载中<!-- -->·豪门</div>
      </div><div class="right"><div><span class="big font-x">101.5</span><span class="text1">万<!-- -->字</span></div></div></div>
    </div>
    """
    p = EN.parse_author_html(html, author_id="a1")
    assert p["author_name"] == "大神甲"
    assert p["badge"] == "番茄大神作家"
    assert p["is_signed_god"] is True
    assert p["works_count"] == 3
    assert p["fans_count"] == 123546
    assert p["total_words"] == 4076710
    assert p["creation_days"] == 1931
    assert len(p["works"]) == 2
    assert p["works"][0] == {"book_id": "111", "title": "书一", "status": "已完结",
                             "tags": ["穿越", "系统"], "word_count": 286000}
    assert p["works"][1]["word_count"] == 1015000


def test_ordinary_signed_author_is_not_god():
    html = '<div class="first"><h1 class="title">普通作者</h1><div class="mark">番茄签约作家</div></div>'
    p = EN.parse_author_html(html)
    assert p["is_signed_god"] is False


def test_parse_author_pua_encoded():
    # 作者页字体加密：chr(58344 + index) 映射，先整体 decode 再解析
    from fanqie_index import scraper as SCR
    seq = SCR._CHAR_SEQUENCE
    enc = lambda s: "".join(chr(58344 + seq.index(c)) if c in seq else c for c in s)
    html = f'<div class="first"><h1 class="title">{enc("大神甲")}</h1><div class="mark">{enc("番茄大神作家")}</div></div>'
    p = EN.parse_author_html(html)
    assert p["author_name"] == "大神甲"
    assert p["badge"] == "番茄大神作家"


def _book(bid, title, author, author_id, reads):
    return {
        "book_id": bid, "title": title, "author": author, "author_id": author_id,
        "reads": reads, "category": "古风世情",
        "url": f"https://fanqienovel.com/page/{bid}",
    }


def test_run_enrichment_end_to_end(conn):
    ST.upsert_rank_snapshot(conn, "fanqie", "female", "new", "2026-11-29", [
        _book("101", "甲的新书", "作者甲", "a1", "500"),
        _book("102", "乙的新书", "作者乙", "a2", "300"),
    ])

    details = {
        "101": {"book_id": "101", "title": "甲的新书", "author": "作者甲", "author_id": "a1",
                "category": "古风世情", "tags": ["穿越"], "word_count": 300000, "read_count": 500,
                "status": "连载中"},
        "102": {"book_id": "102", "title": "乙的新书", "author": "作者乙", "author_id": "a2",
                "category": "古风世情", "tags": ["系统"], "word_count": 120000, "read_count": 300,
                "status": "连载中"},
        "201": {"book_id": "201", "title": "甲的老书", "author": "作者甲", "author_id": "a1",
                "read_count": 15000, "word_count": 800000},
        "202": {"book_id": "202", "title": "甲的老书二", "author": "作者甲", "author_id": "a1",
                "read_count": 100, "word_count": 200000},
    }
    calls = {"books": [], "authors": []}

    def book_fetcher(bid):
        calls["books"].append(bid)
        return dict(details[bid])

    profiles = {
        "a1": {"author_id": "a1", "author_name": "作者甲", "badge": "番茄签约作家",
               "is_signed_god": False, "works_count": 3, "fans_count": 100,
               "total_words": 1000000, "creation_days": 500,
               "works": [{"book_id": "101"}, {"book_id": "201"}, {"book_id": "202"}]},
        "a2": {"author_id": "a2", "author_name": "作者乙", "badge": "", "is_signed_god": False,
               "works_count": 1, "fans_count": 10, "total_words": 120000, "creation_days": 30,
               "works": [{"book_id": "102"}]},
    }

    def author_fetcher(aid):
        calls["authors"].append(aid)
        return dict(profiles[aid])

    stats = EN.run_enrichment(
        conn, target_date="2026-11-29", max_books=10,
        detail_delay=0, author_delay=0,
        detail_ttl_days=3, author_ttl_days=14,
        max_old_probes=5, min_old_reads=10000,
        book_fetcher=book_fetcher, author_fetcher=author_fetcher,
    )
    assert stats["books_fetched"] == 2 and stats["authors_fetched"] == 2
    # 老书探测：甲先命中 201（1.5 万读）即提前结束，不再抓 202
    assert "201" in calls["books"] and "202" not in calls["books"]

    a1 = conn.execute("SELECT * FROM authors WHERE author_id = 'a1'").fetchone()
    assert a1["works_count"] == 3 and a1["max_old_reads"] == 15000
    assert a1["is_signed_god"] == 0 and a1["badge"] == "番茄签约作家"

    book = conn.execute("SELECT * FROM books WHERE book_id = '101'").fetchone()
    assert book["word_count"] == 300000 and book["read_count"] == 500
    assert "穿越" in book["tags_json"]

    kept = ST.query_books(conn, target_date="2026-11-29", exclude_established=True)
    assert {b["book_id"] for b in kept["items"]} == {"102"}
    assert kept["filtered_established"] == 1

    all_books = ST.query_books(conn, target_date="2026-11-29", exclude_established=False)
    statuses = {b["book_id"]: b["author_status"] for b in all_books["items"]}
    assert statuses["101"] == "established" and statuses["102"] == "rookie"


def test_cached_detail_not_refetched(conn):
    ST.upsert_rank_snapshot(conn, "fanqie", "female", "new", "2026-11-29", [
        _book("301", "缓存书", "作者丙", "a3", "100"),
    ])
    calls = []

    def book_fetcher(bid):
        calls.append(bid)
        return {"book_id": bid, "title": "缓存书", "author": "作者丙", "author_id": "a3",
                "read_count": 100, "word_count": 10000}

    def author_fetcher(aid):
        return {"author_id": aid, "author_name": "作者丙", "badge": "", "is_signed_god": False,
                "works_count": 1, "works": [{"book_id": "301"}]}

    EN.run_enrichment(conn, target_date="2026-11-29", detail_delay=0, author_delay=0,
                      book_fetcher=book_fetcher, author_fetcher=author_fetcher)
    assert calls == ["301"]
    # 第二次：详情与作者都在缓存期内 → 不再请求
    stats = EN.run_enrichment(conn, target_date="2026-11-29", detail_delay=0, author_delay=0,
                              book_fetcher=book_fetcher, author_fetcher=author_fetcher)
    assert calls == ["301"]
    assert stats["books_fetched"] == 0 and stats["authors_fetched"] == 0

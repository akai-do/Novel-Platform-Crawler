# -*- coding: utf-8 -*-
"""采集器离线解析测试（不发起网络请求）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fanqie_index import scraper as SCR


def test_decode_text():
    assert SCR.decode_text(chr(SCR._START_CODE + 0)) == "D"
    assert SCR.decode_text(chr(SCR._START_CODE + 1)) == "在"
    # 范围外的普通字符原样保留
    assert SCR.decode_text("普通文本ABC") == "普通文本ABC"
    assert SCR.decode_text("") == ""


def test_parse_state():
    html = '<script>window.__INITIAL_STATE__ = {"rank": {"book_list": [{"book_name": "书名"}]}};</script>'
    state = SCR._parse_state(html)
    assert state["rank"]["book_list"][0]["book_name"] == "书名"
    assert SCR._parse_state("<html>无状态</html>") == {}


def test_extract_books_and_categories():
    state = {
        "rank": {
            "category_list": [
                {"category_id": "1", "category_name": "古风世情"},
                {"categoryId": "2", "categoryName": "现言脑洞"},
            ],
            "book_list": [{"book_name": "书甲"}, {"book_name": "书乙"}],
        }
    }
    assert [c["name"] for c in SCR._extract_categories(state)] == ["古风世情", "现言脑洞"]
    assert len(SCR._extract_books(state)) == 2


def test_normalize_book_full_fields():
    raw = {
        "book_name": "测试书名",
        "author": "测试作者",
        "author_id": "a123",
        "reading_count": "24.1万",
        "abstract": "简介\n第二行",
        "thumbUri": "https://img/cover.jpg",
        "book_id": "7001",
        "creationStatus": 1,
        "score": "8.6",
        "tags": ["穿越", "系统"],
        "chapters": 120,
    }
    b = SCR._normalize_book(raw, category="古风世情", rank_pos=3)
    assert b["title"] == "测试书名"
    assert b["author"] == "测试作者" and b["author_id"] == "a123"
    assert b["reads"] == "24.1万"
    assert b["rating"] == 8.6
    assert b["tags"] == ["穿越", "系统"]
    assert b["book_id"] == "7001" and b["bookid"] == "7001"
    assert b["url"] == "https://fanqienovel.com/page/7001"
    assert b["status"] == "连载中"
    assert b["chapters"] == 120
    assert b["rank_pos"] == 3 and b["category"] == "古风世情"
    assert "\n" not in b["intro"]


def test_normalize_book_id_from_url():
    b = SCR._normalize_book({"book_name": "仅链接", "url": "https://fanqienovel.com/page/8888"})
    assert b["book_id"] == "8888"
    assert b["rating"] is None and b["tags"] == []


def test_normalize_book_rank_fields():
    raw = {
        "bookName": "榜单书",
        "uid": "author-9",
        "readCount": "186293",
        "currentPos": 7,
        "wordNumber": "200000",
        "creationStatus": 1,
        "categoryV2": [
            {"Name": "豪门总裁", "MainCategory": True},
            {"Name": "现代言情", "MainCategory": False},
            {"Name": "大小姐", "MainCategory": False},
        ],
    }
    b = SCR._normalize_book(raw, category="", rank_pos=1)
    assert b["book_id"] == "" and b["author_id"] == "author-9"
    assert b["reads"] == "186293"
    assert b["rank_pos"] == 7  # 优先使用榜单 currentPos
    assert b["category"] == "豪门总裁"
    assert "现代言情" in b["tags"] and "大小姐" in b["tags"]
    assert b["word_count"] == 200000
    assert b["status"] == "连载中"


def test_rank_configs_default_new():
    new_cfgs = [c for c in SCR.RANK_CONFIGS if c["rank"] == "new"]
    assert {c["channel"] for c in new_cfgs} == {"female", "male"}
    assert all(c["type"] == 1 for c in new_cfgs)

# -*- coding: utf-8 -*-
"""多平台适配器测试：七猫榜单/详情/作者解析、注册表与平台调度（全部离线）。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fanqie_index import platforms
from fanqie_index.platforms import qimao as QM


RANK_ROW = {
    "book_id": "13674141",
    "title": "我医武双绝，体内有尊神农鼎",
    "book_url": "https://www.qimao.com/shuku/13674141/",
    "author": "月辰",
    "author_url": "https://www.qimao.com/zuozhe/%E6%9C%88%E8%BE%B0_14/",
    "category1_name": "都市",
    "category2_name": "都市高武",
    "is_over": "0",
    "words_num": "23.09万字",
    "intro": "简介第一行\n第二行",
    "image_link": "https://img/cover.jpg",
    "number": "7.6",
    "unit": "万",
}


def test_registry_contains_platforms():
    names = {p["name"] for p in platforms.list_platforms()}
    assert {"fanqie", "qimao"} <= names
    assert platforms.get_adapter("qimao").metric_label == "热度"
    assert platforms.get_adapter("fanqie").metric_label == "在读"


def test_parse_rank_row():
    b = QM.parse_rank_row(RANK_ROW, "male", 3)
    assert b["book_id"] == "13674141"
    assert b["title"] == RANK_ROW["title"]
    assert b["author"] == "月辰"
    assert b["author_id"] == "月辰_14"
    assert b["category"] == "都市高武"
    assert b["tags"] == ["都市", "都市高武"]
    assert b["status"] == "连载中"
    assert b["word_count"] == 230900
    assert b["reads"] == 76000
    assert b["reads_raw"] == "7.6万热度"
    assert b["rank_pos"] == 3
    assert "\n" not in b["intro"]


def test_parse_rank_row_over():
    row = dict(RANK_ROW, is_over="1", number="3", unit="")
    b = QM.parse_rank_row(row, "female", 1)
    assert b["status"] == "完结"
    assert b["reads"] == 3


BOOK_HTML = """
<div class="book-detail-info">
  <div class="wrap-pic"><img src="https://img/cover.jpg"></div>
  <div class="title clearfix"><span class="txt">我医武双绝，体内有尊神农鼎</span>
    <span class="score">9.2<em>分</em></span></div>
  <div class="tags-wrap">
    <em class="qm-tag">连载中</em>
    <em class="qm-tag"><em>签约作品</em></em>
    <em class="qm-tag"><a href="/shuku/a-203/">都市</a></em>
    <em class="qm-tag"><a href="/shuku/a-203-219/">都市高武</a></em>
  </div>
  <div class="statistics-wrap">
    <span class="txt"><em>23.09</em>万字</span>
    <span class="txt"><em>4</em>万次阅读</span>
    <span class="txt"><em>8.6</em>万累计人气值</span>
  </div>
  <div class="update-info"><span class="update-time">2026-12-01 09:06:02</span></div>
  <div class="author-information">
    <div class="author-name"><a href="https://www.qimao.com/zuozhe/%E6%9C%88%E8%BE%B0_14/">月辰</a></div>
    <ul class="author-works-data-list">
      <li class="author-works-data-list-item"><div class="num"><em>2</em>本</div><div class="desc">作品总数</div></li>
      <li class="author-works-data-list-item"><div class="num"><em>302.41</em>万</div><div class="desc">累计字数</div></li>
      <li class="author-works-data-list-item"><div class="num"><em>592</em>天</div><div class="desc">创作天数</div></li>
    </ul>
  </div>
  <div class="book-introduction"><p>半月前，我是修罗杀神……</p></div>
  <div>作品目录 110章</div>
</div>
"""


def test_parse_book_html():
    d = QM.parse_book_html(BOOK_HTML, book_id="13674141")
    assert d["title"] == "我医武双绝，体内有尊神农鼎"
    assert d["rating"] == 9.2
    assert d["status"] == "连载中"
    assert d["tags"] == ["都市", "都市高武"]
    assert d["word_count"] == 230900
    assert d["read_count"] == 40000
    assert d["popularity"] == 86000
    assert d["author"] == "月辰"
    assert d["author_id"] == "月辰_14"
    assert d["author_works_count"] == 2
    assert d["author_total_words"] == 3024100
    assert d["author_creation_days"] == 592
    assert d["chapters"] == 110
    assert d["last_publish_time"] > 0
    assert d["intro"].startswith("半月前")
    assert d["cover"] == "https://img/cover.jpg"


AUTHOR_HTML = """
<div class="author-name"><a href="#">明婳</a></div>
<div class="author-desc-txt">超人气网络作家、七猫原创签约作者。</div>
<div class="author-statistics"><ul class="author-works-data-list big">
  <li class="author-works-data-list-item"><div class="num"><em>3</em>本</div><div class="desc">作品总数</div></li>
  <li class="author-works-data-list-item"><div class="num"><em>1071.91</em>万</div><div class="desc">累计字数</div></li>
  <li class="author-works-data-list-item"><div class="num"><em>1775</em>天</div><div class="desc">创作天数</div></li>
</ul></div>
<a href="https://www.qimao.com/shuku/222767/">离婚后她惊艳了世界</a>
<a href="https://www.qimao.com/shuku/11656746/">离婚后她惊艳了世界番外</a>
<script>author_level:"888"</script>
"""


def test_parse_author_html():
    p = QM.parse_author_html(AUTHOR_HTML, author_id="明婳_14")
    assert p["author_name"] == "明婳"
    assert p["is_signed_god"] is True   # author_level=888 / 超人气
    assert p["works_count"] == 3
    assert p["total_words"] == 10719100
    assert p["creation_days"] == 1775
    assert [w["book_id"] for w in p["works"]] == ["222767", "11656746"]
    assert p["profile_url"].endswith("/zuozhe/明婳_14/")


def test_ordinary_qimao_author_not_god():
    html = '<div class="author-name"><a>新人甲</a></div><div class="author-desc-txt">七猫原创签约作者。</div>'
    p = QM.parse_author_html(html, author_id="新人甲_14")
    assert p["is_signed_god"] is False
    assert p["badge"] == "七猫签约作者"


def test_qimao_adapter_rank_pagination(monkeypatch):
    payload = {"data": {"table_data": [RANK_ROW, dict(RANK_ROW, book_id="2", title="第二本")], "page_data": {"count": "100"}}}
    calls = []

    def fake_fetch(url, timeout=20):
        calls.append(url)
        return json.dumps(payload, ensure_ascii=False)

    monkeypatch.setattr(QM, "_fetch", fake_fetch)
    monkeypatch.setattr(QM, "wait_or_stop", lambda seconds, ev: False)
    adapter = QM.QimaoAdapter()
    books = adapter.fetch_rank_books("male", "new", limit=2)
    assert len(books) == 2
    assert books[1]["rank_pos"] == 2
    assert "rank_type=2" in calls[0] and "is_girl=0" in calls[0]

    books_f = adapter.fetch_rank_books("female", "hot", limit=1)
    assert len(books_f) == 1
    assert "rank_type=1" in calls[-1] and "is_girl=1" in calls[-1]

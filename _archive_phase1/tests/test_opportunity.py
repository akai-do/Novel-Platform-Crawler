# -*- coding: utf-8 -*-
"""机会雷达测试：用合成语料验证「需求/供给/组合空白」的语义，不依赖真实榜单。

造一批书，让：
  - 「苟道」「魔门」各自高频、但从不同框，且都没进书名 → 组合空白
  - 「系统」「重生」总是一起进书名 → 红海组合
  - 「剑冢」高频且进书名 → 高供给
跑完断言排序与象限，防止以后改算法把判断改反。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fanqie_index import opportunity as OP


def _b(title, intro, reads=100_000):
    return {"title": title, "intro": intro, "reads": reads,
            "category": "玄幻", "date": "20260906", "book_id": title}


def _corpus():
    books = []
    # 20 本：简介里有苟道，书名没有
    for i in range(20):
        books.append(_b(f"外门杂役{i}", "苟道修仙，稳健长生，绝不冒头。"))
    # 20 本：简介里有魔门，书名没有
    for i in range(20):
        books.append(_b(f"山门弟子{i}", "魔门传承，长生不灭，血海深仇。"))
    # 20 本：书名同时有系统+重生（已写烂的组合）
    for i in range(20):
        books.append(_b(f"系统重生第{i}世", "系统重生，一路无敌。"))
    # 20 本：书名只有系统
    for i in range(20):
        books.append(_b(f"系统签到{i}", "系统签到，每日奖励。"))
    # 20 本：书名有剑冢（自动挖词用的新词，不在词表里）
    # 左右搭配要多样，否则边界熵会把「剑冢」当成固定短语的碎片丢掉
    patterns = ["剑冢守墓人", "夜守剑冢", "剑冢深处", "镇守剑冢"]
    for i in range(20):
        books.append(_b(f"{patterns[i % 4]}{i}", "剑冢深处，默默无闻。"))
    return books


def test_focus_word_is_hot_but_not_in_title():
    r = OP.opportunity_radar(_corpus(), focus=["苟道", "魔门"])
    rows = {w["word"]: w for w in r["focus"]}
    assert rows["苟道"]["any_count"] == 20
    assert rows["苟道"]["title_count"] == 0
    assert rows["苟道"]["demand"] > 0
    assert rows["苟道"]["gap"] > 0
    # 没进书名 → 供给为 0
    assert rows["苟道"]["saturation"] == 0


def test_focus_pair_flags_gap_when_never_together():
    r = OP.opportunity_radar(_corpus(), focus=["苟道", "魔门"])
    assert len(r["focus_pairs"]) == 1
    p = r["focus_pairs"][0]
    assert p["both_any"] == 0
    assert p["combo_rate"] == 0
    assert p["zone"] == "gap"
    assert p["gap_score"] > 0


def test_combined_pair_is_red_ocean_not_gap():
    r = OP.opportunity_radar(_corpus(), focus=["系统", "重生"])
    p = r["focus_pairs"][0]
    assert p["both_any"] == 20
    assert p["combo_rate"] == 1.0
    assert p["zone"] == "combo"
    assert p["gap_score"] == 0
    # 头部作品把两个词都写进书名了（语料里所有书在读相同）
    assert p["both_title_head"] == 20


def test_gap_pairs_rank_above_combo_pairs():
    r = OP.opportunity_radar(_corpus(), top_pairs=40)
    zones = [p["zone"] for p in r["pairs"]]
    assert "gap" in zones and "combo" in zones
    first_combo = zones.index("combo")
    last_gap = len(zones) - 1 - zones[::-1].index("gap")
    assert last_gap < first_combo


def test_word_cloud_zone_and_size():
    r = OP.opportunity_radar(_corpus(), focus=["苟道"])
    words = {w["word"]: w for w in r["words"]}
    assert "苟道" in words
    assert words["苟道"]["zone"] == "opportunity"
    assert 0.9 <= words["苟道"]["size"] <= 2.6
    # 系统进书名 → 落在高供给区
    assert words["系统"]["saturation"] >= r["cuts"]["saturation"]


def test_missing_focus_word_is_reported_not_invented():
    r = OP.opportunity_radar(_corpus(), focus=["不存在的词"])
    row = next(w for w in r["focus"] if w["word"] == "不存在的词")
    assert row["any_count"] == 0
    assert row["zone"] == "missing"
    assert r["focus_pairs"] == []


def test_auto_discovered_new_word():
    r = OP.opportunity_radar(_corpus())
    found = {d["word"] for d in r["discovered"]}
    assert "剑冢" in found
    # 自动挖出的词也要能进词云
    assert any(w["word"] == "剑冢" for w in r["words"])


def test_empty_corpus_is_safe():
    r = OP.opportunity_radar([], focus=["苟道"])
    assert r["corpus"]["books"] == 0
    assert r["words"] == [] and r["pairs"] == []

# -*- coding: utf-8 -*-
"""榜单分析：题材热度聚合、多日趋势差分与 CSV 导出。

纯 Python 标准库，零第三方依赖。
"""
from __future__ import annotations

import csv
import io
import sqlite3
from datetime import date

from . import storage as ST


def _key(b: dict) -> str:
    """书目主键：book_id 优先，缺失回退 title。"""
    bid = str(b.get("book_id") or "").strip()
    return bid if bid else (b.get("title") or "").strip()


def category_heat(books: list[dict]) -> list[dict]:
    """题材热度聚合：按在读总量排序，同时统计平均日增量。"""
    by_cat: dict[str, list[dict]] = {}
    for b in books:
        by_cat.setdefault(b.get("category") or "未分类", []).append(b)
    stats = []
    for name, bs in by_cat.items():
        tr = sum(int(b.get("reads") or 0) for b in bs)
        deltas = [int(b["daily_reads_delta"]) for b in bs if b.get("daily_reads_delta") is not None]
        avg_delta = round(sum(deltas) / len(deltas)) if deltas else None
        stats.append({
            "category": name,
            "count": len(bs),
            "total_reads": tr,
            "avg_reads": int(tr / len(bs)) if bs else 0,
            "avg_daily_delta": avg_delta,
        })
    stats.sort(key=lambda x: -x["total_reads"])
    return stats


def trend(now_books: list[dict], prev_books: list[dict], days_diff: int = 1) -> dict:
    """多日趋势差分：对比两个时间点的同一榜单，计算进榜/出榜/名次变化与日增量。"""
    now = {_key(b): (int(b.get("rank_pos") or (i + 1)), b) for i, b in enumerate(now_books)}
    prev = {_key(b): (int(b.get("rank_pos") or (i + 1)), b) for i, b in enumerate(prev_books)}
    span = max(1, int(days_diff or 1))

    entered, dropped, moved = [], [], []
    for k, (np_, b) in now.items():
        nb = int(b.get("reads") or 0)
        if k not in prev:
            entered.append({
                "title": b.get("title"),
                "book_id": b.get("book_id"),
                "author": b.get("author", ""),
                "now_pos": np_,
                "reads": nb,
            })
        else:
            pp_, pb = prev[k]
            delta_r = nb - int(pb.get("reads") or 0)
            moved.append({
                "title": b.get("title"),
                "book_id": b.get("book_id"),
                "author": b.get("author", ""),
                "prev_pos": pp_,
                "now_pos": np_,
                "delta_pos": pp_ - np_,
                "reads": nb,
                "delta_reads": delta_r,
                "daily_reads_delta": round(delta_r / span),
            })

    for k, (pp_, b) in prev.items():
        if k not in now:
            dropped.append({
                "title": b.get("title"),
                "book_id": b.get("book_id"),
                "author": b.get("author", ""),
                "prev_pos": pp_,
                "prev_reads": int(b.get("reads") or 0),
            })

    moved.sort(key=lambda x: -x["daily_reads_delta"])
    entered.sort(key=lambda x: -x["reads"])
    dropped.sort(key=lambda x: -x["prev_reads"])

    return {
        "entered": entered,
        "dropped": dropped,
        "moved": moved,
        "summary": {
            "now_count": len(now),
            "prev_count": len(prev),
            "entered": len(entered),
            "dropped": len(dropped),
            "moved": len(moved),
            "days_diff": span,
        },
    }


def build_trend_from_db(
    conn: sqlite3.Connection,
    platform: str = "fanqie",
    channel: str = "female",
    rank_type: str = "new",
    target_date: str = "",
    top: int = 30,
) -> dict:
    """从 SQLite 读取指定日期与前一次快照，生成榜单动静分析。"""
    dates = ST.list_dates(conn, platform=platform, channel=channel, rank_type=rank_type)
    if target_date:
        norm = ST.normalize_date(target_date)
        dates = [d for d in dates if d <= norm]
    if len(dates) < 2:
        return {
            "available": False,
            "hint": "趋势与日增量对比需要至少两天的同榜快照（今日已采 1 天，明天再采即可对比）",
        }
    now_d, prev_d = dates[0], dates[1]
    days_diff = max(1, (date.fromisoformat(now_d) - date.fromisoformat(prev_d)).days)

    now_res = ST.query_books(
        conn, platform=platform, channel=channel, rank_type=rank_type,
        target_date=now_d, exclude_established=False, sort="pos", limit=top,
    )
    prev_res = ST.query_books(
        conn, platform=platform, channel=channel, rank_type=rank_type,
        target_date=prev_d, exclude_established=False, sort="pos", limit=top,
    )
    return {
        "available": True,
        "now_date": now_d,
        "prev_date": prev_d,
        **trend(now_res["items"], prev_res["items"], days_diff=days_diff),
    }


def books_to_csv(items: list[dict]) -> str:
    """将查询结果导出为带 UTF-8 BOM 的 CSV 文本（兼容 Windows Excel 直接打开）。"""
    buf = io.StringIO()
    buf.write("﻿")
    writer = csv.writer(buf)
    writer.writerow([
        "平台", "频道", "榜单", "日期", "名次", "书名", "作者", "作者状态",
        "分类", "评分", "指标类型", "指标值", "日增量", "累计阅读", "字数", "追更人数", "追更日增量",
        "标签", "状态", "简介", "链接",
    ])
    for b in items:
        delta_r = b.get("daily_reads_delta")
        delta_f = b.get("daily_follow_delta")
        writer.writerow([
            b.get("platform", ""),
            "女频" if b.get("channel") == "female" else "男频" if b.get("channel") == "male" else b.get("channel", ""),
            "新书榜" if b.get("rank_type") == "new" else b.get("rank_type", ""),
            b.get("date", ""),
            b.get("rank_pos", ""),
            b.get("title", ""),
            b.get("author", ""),
            b.get("author_reason", ""),
            b.get("category", ""),
            b.get("rating") if b.get("rating") is not None else "",
            b.get("metric_label", "在读"),
            b.get("reads", 0),
            delta_r if delta_r is not None else "",
            b.get("read_count") if b.get("read_count") else "",
            b.get("word_count") if b.get("word_count") else "",
            b.get("follow_count") if b.get("follow_count") is not None else "",
            delta_f if delta_f is not None else "",
            "|".join(b.get("tags") or []),
            b.get("status", ""),
            (b.get("intro") or "").replace("\r", " ").replace("\n", " "),
            b.get("url", ""),
        ])
    return buf.getvalue()

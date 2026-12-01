# -*- coding: utf-8 -*-
"""Novel Radar 本地看板：零依赖静态页 + SQLite JSON/CSV 接口（标准库 http.server）。

启动：
  python -m fanqie_index.web --data ./data --port 8401
  fanqie-radar-web --port 8401
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
import threading
import time
from functools import partial
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import analysis as AN
from . import storage as ST

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parents[2]
WEB_DIR = ROOT / "web"

_CT = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".ico": "image/x-icon",
}


def _norm_channel(channel: str) -> str:
    ch = (channel or "").strip().lower()
    if ch in ("女频", "female"):
        return "female"
    if ch in ("男频", "male"):
        return "male"
    if ch in ("all", "全部", ""):
        return ""
    return ch


def _norm_rank(rank: str) -> str:
    rk = (rank or "new").strip().lower()
    if rk in ("新书", "新书榜", "new"):
        return "new"
    if rk in ("阅读", "阅读榜", "read"):
        return "read"
    if rk in ("大热", "大热榜", "hot"):
        return "hot"
    if rk in ("all", "全部"):
        return ""
    return rk


def _rank_for_platform(rank: str, platform: str) -> str:
    """七猫的「阅读榜」对应大热榜（rank_type=hot）。"""
    if rank == "read" and platform == "qimao":
        return "hot"
    return rank


def _open_conn(data_dir: str | Path | None = None, db_path: str | Path | None = None):
    conn = ST.connect(db_path=db_path, data_dir=data_dir)
    ST.ensure_migrated(conn, data_dir=data_dir)
    return conn


def _query_from_qs(conn, q: dict) -> dict:
    platform = (q.get("platform", "fanqie") or "").strip()
    if platform == "all":
        platform = ""
    channel = _norm_channel(q.get("channel", "female"))
    rank_type = _rank_for_platform(_norm_rank(q.get("rank", "new")), platform)
    exclude_raw = q.get("exclude_established", "1")
    exclude_established = exclude_raw not in ("0", "false", "False", "no")
    return ST.query_books(
        conn,
        platform=platform,
        channel=channel,
        rank_type=rank_type,
        target_date=q.get("date", ""),
        start_date=q.get("start_date", ""),
        end_date=q.get("end_date", ""),
        category=q.get("category", ""),
        q=q.get("q", ""),
        tag=q.get("tag", ""),
        status=q.get("status", ""),
        min_reads=int(q.get("min_reads", 0) or 0),
        exclude_established=exclude_established,
        max_works=int(q.get("max_works", ST.DEFAULT_MAX_AUTHOR_WORKS) or ST.DEFAULT_MAX_AUTHOR_WORKS),
        min_old_reads=int(q.get("min_old_reads", ST.DEFAULT_MIN_OLD_READS) or ST.DEFAULT_MIN_OLD_READS),
        sort=q.get("sort", "daily_delta"),
        limit=int(q.get("top", 300) or 300),
    )


def _api_meta(q: dict, data_dir=None, db_path=None) -> dict:
    with contextlib.closing(_open_conn(data_dir, db_path)) as conn:
        st = ST.stats(conn, db_path=ST.resolve_db_path(db_path, data_dir))
        st["default_max_works"] = ST.DEFAULT_MAX_AUTHOR_WORKS
        st["default_min_old_reads"] = ST.DEFAULT_MIN_OLD_READS
        return st


def _api_dates(q: dict, data_dir=None, db_path=None) -> dict:
    platform = (q.get("platform", "fanqie") or "").strip()
    if platform == "all":
        platform = ""
    channel = _norm_channel(q.get("channel", ""))
    rank_type = _rank_for_platform(_norm_rank(q.get("rank", "new")), platform)
    with contextlib.closing(_open_conn(data_dir, db_path)) as conn:
        dates = ST.list_dates(conn, platform=platform, channel=channel, rank_type=rank_type)
        return {"count": len(dates), "dates": dates}


def _api_books(q: dict, data_dir=None, db_path=None) -> dict:
    with contextlib.closing(_open_conn(data_dir, db_path)) as conn:
        res = _query_from_qs(conn, q)
        platform = (q.get("platform", "fanqie") or "").strip()
        if platform == "all":
            platform = ""
        channel = _norm_channel(q.get("channel", "female"))
        rank_type = _rank_for_platform(_norm_rank(q.get("rank", "new")), platform)
        res["categories"] = ST.list_categories(conn, platform=platform, channel=channel, rank_type=rank_type)
        return res


def _api_book(q: dict, data_dir=None, db_path=None) -> dict:
    bid = (q.get("book_id") or "").strip()
    if not bid:
        return {"available": False, "hint": "book_id 必填"}
    platform = (q.get("platform", "fanqie") or "fanqie").strip()
    max_works = int(q.get("max_works", ST.DEFAULT_MAX_AUTHOR_WORKS) or ST.DEFAULT_MAX_AUTHOR_WORKS)
    min_old = int(q.get("min_old_reads", ST.DEFAULT_MIN_OLD_READS) or ST.DEFAULT_MIN_OLD_READS)
    with contextlib.closing(_open_conn(data_dir, db_path)) as conn:
        detail = ST.get_book_detail(conn, bid, platform=platform, max_works=max_works, min_old_reads=min_old)
        if detail is None:
            return {"available": False, "hint": "未在数据库中找到该书"}
        return {"available": True, "item": detail}


def _api_heat(q: dict, data_dir=None, db_path=None) -> dict:
    with contextlib.closing(_open_conn(data_dir, db_path)) as conn:
        res = _query_from_qs(conn, {**q, "top": 1000})
        heat = AN.category_heat(res["items"])
        top = int(q.get("top", 20) or 20)
        return {"count": len(res["items"]), "items": heat[:top]}


def _api_trend(q: dict, data_dir=None, db_path=None) -> dict:
    platform = (q.get("platform", "fanqie") or "fanqie").strip()
    channel = _norm_channel(q.get("channel", "female")) or "female"
    rank_type = _rank_for_platform(_norm_rank(q.get("rank", "new")), platform) or "new"
    target_date = q.get("date", "")
    top = int(q.get("top", 30) or 30)
    with contextlib.closing(_open_conn(data_dir, db_path)) as conn:
        return AN.build_trend_from_db(
            conn,
            platform=platform,
            channel=channel,
            rank_type=rank_type,
            target_date=target_date,
            top=top,
        )


def _api_find(q: dict, data_dir=None, db_path=None) -> dict:
    kw = (q.get("q") or "").strip()
    if not kw:
        return {"count": 0, "items": []}
    with contextlib.closing(_open_conn(data_dir, db_path)) as conn:
        res = ST.query_books(
            conn,
            platform="",
            channel="",
            rank_type="",
            q=kw,
            exclude_established=False,
            sort="reads",
            limit=int(q.get("limit", 20) or 20),
        )
        return {"count": res["count"], "items": res["items"]}


# ── 扫榜采集状态管理 ──────────────────────────────────────────────
_SCRAPE_STATE = {
    "running": False,
    "stopping": False,
    "logs": [],
    "started_at": 0.0,
    "finished_at": 0.0,
    "error": "",
    "total_cats": 0,
    "done_cats": 0,
    "total_books": 0,
}
_SCRAPE_LOCK = threading.Lock()
_SCRAPE_STOP_EVENT = threading.Event()

_ENRICH_STATE = {
    "running": False,
    "stopping": False,
    "logs": [],
    "started_at": 0.0,
    "finished_at": 0.0,
    "error": "",
    "total": 0,
    "done": 0,
}
_ENRICH_LOCK = threading.Lock()
_ENRICH_STOP_EVENT = threading.Event()


def _api_platforms(q: dict, data_dir=None, db_path=None) -> dict:
    from .platforms import list_platforms
    return {"items": list_platforms()}


def _scrape_thread(limit: int, sleep_sec: float, gender: str, rank: str,
                   target_date: str, platform: str, data_dir, db_path):
    """后台采集线程。"""
    try:
        from . import scraper as SCR

        def on_log(msg: str) -> None:
            with _SCRAPE_LOCK:
                _SCRAPE_STATE["logs"].append(msg)
                m = re.search(r"\((\d+)/(\d+)\)", msg)
                if m:
                    _SCRAPE_STATE["done_cats"] = int(m.group(1))
                    _SCRAPE_STATE["total_cats"] = int(m.group(2))
                m2 = re.search(r"(\d+)\s*本", msg)
                if m2 and "完成" not in msg:
                    _SCRAPE_STATE["total_books"] += int(m2.group(1))

        SCR.run_scraper(
            limit=limit,
            sleep_sec=sleep_sec,
            gender_filter=gender,
            rank_filter=rank or "new",
            target_date=target_date,
            db_path=db_path,
            data_dir=data_dir,
            stop_event=_SCRAPE_STOP_EVENT,
            on_log=on_log,
            platform=platform or "fanqie",
        )
    except Exception as e:
        with _SCRAPE_LOCK:
            _SCRAPE_STATE["error"] = f"{type(e).__name__}: {e}"
            _SCRAPE_STATE["logs"].append(f"✗ 错误: {e}")
    finally:
        with _SCRAPE_LOCK:
            _SCRAPE_STATE["running"] = False
            _SCRAPE_STATE["stopping"] = False
            _SCRAPE_STATE["finished_at"] = time.time()


def _api_scrape_status(q: dict, data_dir=None, db_path=None) -> dict:
    with _SCRAPE_LOCK:
        return {
            "running": _SCRAPE_STATE["running"],
            "stopping": _SCRAPE_STATE["stopping"],
            "logs": list(_SCRAPE_STATE["logs"][-80:]),
            "log_count": len(_SCRAPE_STATE["logs"]),
            "started_at": _SCRAPE_STATE["started_at"],
            "finished_at": _SCRAPE_STATE["finished_at"],
            "error": _SCRAPE_STATE["error"],
            "progress": {
                "total_cats": _SCRAPE_STATE["total_cats"],
                "done_cats": _SCRAPE_STATE["done_cats"],
                "total_books": _SCRAPE_STATE["total_books"],
            },
        }


def _enrich_thread(date: str, max_books: int, channel: str, rank: str,
                   refresh_days: int, force: bool, platform: str, data_dir, db_path) -> None:
    """后台详情/作者补全线程（platform=all 时依次补全）。"""
    try:
        from . import enrich as EN

        def on_log(msg: str) -> None:
            with _ENRICH_LOCK:
                _ENRICH_STATE["logs"].append(msg)
                m = re.search(r"\((\d+)/(\d+)\)", msg)
                if m:
                    _ENRICH_STATE["done"] = int(m.group(1))
                    _ENRICH_STATE["total"] = int(m.group(2))

        platforms = ["fanqie", "qimao"] if platform == "all" else [platform or "fanqie"]
        with contextlib.closing(_open_conn(data_dir, db_path)) as conn:
            for plat in platforms:
                if _ENRICH_STOP_EVENT.is_set():
                    break
                EN.run_enrichment(
                    conn,
                    platform=plat,
                    target_date=date,
                    channel=channel,
                    rank_type=rank or "new",
                    max_books=max_books,
                    detail_ttl_days=refresh_days,
                    author_ttl_days=max(refresh_days, 7),
                    force=force,
                    stop_event=_ENRICH_STOP_EVENT,
                    on_log=on_log,
                )
    except Exception as e:
        with _ENRICH_LOCK:
            _ENRICH_STATE["error"] = f"{type(e).__name__}: {e}"
            _ENRICH_STATE["logs"].append(f"✗ 错误: {e}")
    finally:
        with _ENRICH_LOCK:
            _ENRICH_STATE["running"] = False
            _ENRICH_STATE["stopping"] = False
            _ENRICH_STATE["finished_at"] = time.time()


def _api_enrich_status(q: dict, data_dir=None, db_path=None) -> dict:
    with _ENRICH_LOCK:
        return {
            "running": _ENRICH_STATE["running"],
            "stopping": _ENRICH_STATE["stopping"],
            "logs": list(_ENRICH_STATE["logs"][-80:]),
            "log_count": len(_ENRICH_STATE["logs"]),
            "started_at": _ENRICH_STATE["started_at"],
            "finished_at": _ENRICH_STATE["finished_at"],
            "error": _ENRICH_STATE["error"],
            "progress": {
                "total_cats": _ENRICH_STATE["total"],
                "done_cats": _ENRICH_STATE["done"],
                "total_books": 0,
            },
        }


_ROUTES = {
    "/api/meta": _api_meta,
    "/api/platforms": _api_platforms,
    "/api/dates": _api_dates,
    "/api/books": _api_books,
    "/api/book": _api_book,
    "/api/heat": _api_heat,
    "/api/trend": _api_trend,
    "/api/find": _api_find,
    "/api/scrape/status": _api_scrape_status,
    "/api/enrich/status": _api_enrich_status,
}


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, data_dir=None, db_path=None, **kw):
        self.data_dir = data_dir
        self.db_path = db_path
        super().__init__(*args, **kw)

    def log_message(self, *a):
        pass

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8", extra_headers: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        try:
            if path in ("/", "/index.html"):
                return self._static("index.html")
            if path.startswith("/static/"):
                return self._static(path[len("/static/"):])
            if path == "/api/export":
                with contextlib.closing(_open_conn(self.data_dir, self.db_path)) as conn:
                    res = _query_from_qs(conn, {**qs, "top": 1000})
                csv_text = AN.books_to_csv(res["items"])
                fname = f"novel_new_ranks_{res['date'] or 'all'}.csv"
                return self._send(
                    200,
                    csv_text.encode("utf-8"),
                    "text/csv; charset=utf-8",
                    {"Content-Disposition": f'attachment; filename="{fname}"'},
                )
            if path in _ROUTES:
                out = json.dumps(
                    _ROUTES[path](qs, data_dir=self.data_dir, db_path=self.db_path),
                    ensure_ascii=False,
                )
                return self._send(200, out.encode("utf-8"))
            return self._send(404, b'{"error":"not found"}')
        except ValueError as e:
            self._send(400, json.dumps({"error": str(e)}, ensure_ascii=False).encode("utf-8"))
        except Exception as e:
            self._send(500, json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False).encode("utf-8"))

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/scrape":
                with _SCRAPE_LOCK, _ENRICH_LOCK:
                    if _SCRAPE_STATE["running"]:
                        return self._send(409, '{"error":"已有采集任务在运行"}'.encode("utf-8"))
                    if _ENRICH_STATE["running"]:
                        return self._send(409, '{"error":"补全任务正在运行，请稍后再采集"}'.encode("utf-8"))
                    _SCRAPE_STOP_EVENT.clear()
                    _SCRAPE_STATE["running"] = True
                    _SCRAPE_STATE["stopping"] = False
                    _SCRAPE_STATE["logs"] = []
                    _SCRAPE_STATE["error"] = ""
                    _SCRAPE_STATE["started_at"] = time.time()
                    _SCRAPE_STATE["finished_at"] = 0.0
                    _SCRAPE_STATE["total_cats"] = 0
                    _SCRAPE_STATE["done_cats"] = 0
                    _SCRAPE_STATE["total_books"] = 0

                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                params = json.loads(body) if body else {}
                limit = int(params.get("limit", 30))
                sleep_sec = float(params.get("sleep", 1.5))
                gender = params.get("gender", "")
                rank = params.get("rank", "new")
                target_date = params.get("date", "")
                platform = params.get("platform", "fanqie") or "fanqie"

                t = threading.Thread(
                    target=_scrape_thread,
                    args=(limit, sleep_sec, gender, rank, target_date, platform,
                          self.data_dir, self.db_path),
                    daemon=True,
                )
                t.start()
                return self._send(200, '{"ok":true,"msg":"采集已启动"}'.encode("utf-8"))

            if path == "/api/scrape/stop":
                with _SCRAPE_LOCK:
                    if not _SCRAPE_STATE["running"]:
                        return self._send(200, '{"ok":true,"msg":"当前无运行中任务"}'.encode("utf-8"))
                    _SCRAPE_STATE["stopping"] = True
                _SCRAPE_STOP_EVENT.set()
                return self._send(200, '{"ok":true,"msg":"正在停止采集"}'.encode("utf-8"))

            if path == "/api/enrich":
                with _ENRICH_LOCK, _SCRAPE_LOCK:
                    if _ENRICH_STATE["running"]:
                        return self._send(409, '{"error":"已有补全任务在运行"}'.encode("utf-8"))
                    if _SCRAPE_STATE["running"]:
                        return self._send(409, '{"error":"采集任务正在运行，请稍后再补全"}'.encode("utf-8"))
                    _ENRICH_STOP_EVENT.clear()
                    _ENRICH_STATE["running"] = True
                    _ENRICH_STATE["stopping"] = False
                    _ENRICH_STATE["logs"] = []
                    _ENRICH_STATE["error"] = ""
                    _ENRICH_STATE["started_at"] = time.time()
                    _ENRICH_STATE["finished_at"] = 0.0
                    _ENRICH_STATE["total"] = 0
                    _ENRICH_STATE["done"] = 0

                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                params = json.loads(body) if body else {}
                target_date = params.get("date", "")
                max_books = max(1, min(int(params.get("max_books", 60)), 500))
                channel = params.get("channel", "")
                rank = params.get("rank", "new")
                refresh_days = max(0, int(params.get("refresh_days", 3)))
                force = bool(params.get("force", False))
                platform = params.get("platform", "fanqie") or "fanqie"
                rank = _rank_for_platform(_norm_rank(rank), platform)

                t = threading.Thread(
                    target=_enrich_thread,
                    args=(target_date, max_books, channel, rank, refresh_days, force,
                          platform, self.data_dir, self.db_path),
                    daemon=True,
                )
                t.start()
                return self._send(200, '{"ok":true,"msg":"补全已启动"}'.encode("utf-8"))

            if path == "/api/enrich/stop":
                with _ENRICH_LOCK:
                    if not _ENRICH_STATE["running"]:
                        return self._send(200, '{"ok":true,"msg":"当前无运行中任务"}'.encode("utf-8"))
                    _ENRICH_STATE["stopping"] = True
                _ENRICH_STOP_EVENT.set()
                return self._send(200, '{"ok":true,"msg":"正在停止补全"}'.encode("utf-8"))

            return self._send(404, b'{"error":"not found"}')
        except Exception as e:
            self._send(500, json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False).encode("utf-8"))

    def _static(self, rel: str):
        target = (WEB_DIR / rel).resolve()
        if not str(target).startswith(str(WEB_DIR.resolve())) or not target.is_file():
            return self._send(404, b"not found")
        ctype = _CT.get(target.suffix, "application/octet-stream")
        self._send(200, target.read_bytes(), ctype)


def main() -> None:
    ap = argparse.ArgumentParser(description="Novel Radar 本地看板（SQLite + 零依赖 HTTP）")
    ap.add_argument("--data", default=os.environ.get("FANQIE_INDEX_DATA_DIRS", ""), help="数据目录（含 JSON 快照与 SQLite 库）")
    ap.add_argument("--db", default="", help="SQLite 数据库文件路径（默认 <data>/novel_radar.db）")
    ap.add_argument("--port", type=int, default=8401, help="监听端口")
    ap.add_argument("--host", default="127.0.0.1", help="监听地址")
    a = ap.parse_args()

    data_dir = a.data.split(os.pathsep)[0] if a.data else None
    db_path = a.db or None
    with contextlib.closing(_open_conn(data_dir, db_path)) as conn:
        st = ST.stats(conn, db_path=ST.resolve_db_path(db_path, data_dir))

    handler = partial(Handler, data_dir=data_dir, db_path=db_path)
    httpd = HTTPServer((a.host, a.port), handler)
    url = f"http://{a.host}:{a.port}"
    print(f"📊 新书雷达看板已启动：{url}  （Ctrl+C 退出）")
    print(f"   数据库：{st['db_path']}（{st['books']} 本书 / {st['date_count']} 天快照）")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")


if __name__ == "__main__":
    main()

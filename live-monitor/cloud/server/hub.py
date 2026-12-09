# -*- coding: utf-8 -*-
"""
LiveMonitor 中心端 hub
仅 Python 标准库：ThreadingHTTPServer + sqlite3 + SSE。
POST /api/report 需 X-Token；dashboard 只读不校验。
"""
import json
import os
import sys
import time
import sqlite3
import threading
import queue
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
DB_PATH = os.path.join(BASE_DIR, "monitor.db")
STATIC_DIR = os.path.join(BASE_DIR, "static")

DEFAULT_CONFIG = {"host": "0.0.0.0", "port": 8787, "token": "livemonitor"}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception:
            pass
    else:
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(DEFAULT_CONFIG, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
    return cfg


CFG = load_config()
TOKEN = CFG["token"]

# 内存状态：key -> latest report（含 ts_server、online）
STATE = {}
STATE_LOCK = threading.Lock()

# 每台最近事件（看板直接用），key -> [ {ts,type,reason} ]
RECENT_EVENTS = {}
RECENT_LOCK = threading.Lock()
# 上一轮无响应窗口，避免每秒重复写事件
PREV_HUNG = {}
# 上次记录 stall 的时间，持续卡顿最多每分钟记一条
PREV_STALL_TS = {}

SAMPLE_INTERVAL = 5.0  # 每台机器每 5 秒落库一条样本


def machine_key(r):
    return (r.get("room", "") or "") + "|" + (r.get("host", "") or "")


def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS samples(
            ts INTEGER, machine TEXT, cpu REAL, mem REAL,
            gpu_util REAL, vram_used_mb REAL, vram_total_mb REAL)"""
    )
    cols = {r[1] for r in conn.execute("PRAGMA table_info(samples)")}
    for name, typ in (
        ("net_up_mbps", "REAL"), ("net_down_mbps", "REAL"),
        ("ping_ms", "REAL"), ("loss_pct", "REAL"),
        ("obs_fps", "REAL"), ("obs_skipped", "INTEGER"),
    ):
        if name not in cols:
            conn.execute(f"ALTER TABLE samples ADD COLUMN {name} {typ}")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS events(
            ts INTEGER, machine TEXT, type TEXT, reason TEXT)"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_samples_machine_ts ON samples(machine, ts)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_events_machine_ts ON events(machine, ts)")
    conn.commit()
    conn.close()


def cleanup_db():
    """启动/每小时清理过期行。samples 7 天，events 30 天。"""
    now = int(time.time() * 1000)
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.execute("DELETE FROM samples WHERE ts < ?", (now - 7 * 86400 * 1000,))
        conn.execute("DELETE FROM events WHERE ts < ?", (now - 30 * 86400 * 1000,))
        conn.commit()
        conn.close()
    except Exception:
        pass


def db_write(sql, args):
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.execute(sql, args)
        conn.commit()
        conn.close()
    except Exception:
        pass


def db_query(sql, args=()):
    try:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.execute(sql, args)
        rows = cur.fetchall()
        conn.close()
        return rows
    except Exception:
        return []


# 落库节流：machine -> 上次落库 ts
LAST_SAMPLE_TS = {}
LAST_SAMPLE_LOCK = threading.Lock()


def maybe_sample(key, r):
    ts = r.get("ts", int(time.time() * 1000))
    with LAST_SAMPLE_LOCK:
        last = LAST_SAMPLE_TS.get(key, 0)
        if ts - last >= SAMPLE_INTERVAL * 1000:
            LAST_SAMPLE_TS[key] = ts
            do_sample = True
        else:
            do_sample = False
    if do_sample:
        gpu = r.get("gpu") or {}
        net = r.get("net") or {}
        obs = r.get("obs") or {}
        db_write(
            "INSERT INTO samples(ts,machine,cpu,mem,gpu_util,vram_used_mb,vram_total_mb,"
            "net_up_mbps,net_down_mbps,ping_ms,loss_pct,obs_fps,obs_skipped) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ts, key,
             r.get("cpu", 0.0), r.get("mem", 0.0),
             float(gpu.get("util", 0.0)),
             float(gpu.get("mem_used_mb", 0.0)),
             float(gpu.get("mem_total_mb", 0.0)),
             float(net.get("up_mbps") or 0), float(net.get("down_mbps") or 0),
             float(net.get("ping_ms") or 0), float(net.get("loss_pct") or 0),
             float(obs.get("fps") or 0), int(obs.get("output_skipped") or 0)),
        )


def push_recent_events(key, items):
    if not items:
        return
    with RECENT_LOCK:
        lst = RECENT_EVENTS.setdefault(key, [])
        lst.extend(items)
        del lst[:-10]


def write_event(ts, key, etype, reason):
    db_write(
        "INSERT INTO events(ts,machine,type,reason) VALUES(?,?,?,?)",
        (ts, key, etype, reason),
    )
    push_recent_events(key, [{"ts": ts, "type": etype, "reason": reason}])


def handle_report(r):
    key = machine_key(r)
    ts = r.get("ts", int(time.time() * 1000))
    r["ts_server"] = int(time.time() * 1000)
    r["online"] = True
    with STATE_LOCK:
        STATE[key] = r
    maybe_sample(key, r)

    # 采集端上报的进程存活等事件
    for e in (r.get("events") or [])[:20]:
        write_event(int(e.get("ts", ts)), key,
                    str(e.get("type", "event")), str(e.get("reason", "")))

    # stall 持续期间最多每分钟记一条，避免刷屏
    if r.get("stall") == 1:
        last = PREV_STALL_TS.get(key, 0)
        if ts - last > 60000:
            write_event(ts, key, "stall", r.get("stall_reason", ""))
            PREV_STALL_TS[key] = ts
    hung = r.get("hung") or []
    prev_hung = PREV_HUNG.get(key, set())
    fresh_hung = [h for h in hung if h not in prev_hung]
    if fresh_hung:
        write_event(ts, key, "hung", "; ".join(fresh_hung))
    PREV_HUNG[key] = set(hung)



def build_state():
    now = int(time.time() * 1000)
    out = []
    with STATE_LOCK:
        items = list(STATE.items())
    for key, r in items:
        online = (now - r.get("ts_server", 0)) <= 5000
        rr = dict(r)
        rr["online"] = online
        rr["machine"] = key
        with RECENT_LOCK:
            rr["recent_events"] = list(RECENT_EVENTS.get(key, []))[-5:]
        out.append(rr)
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "LiveMonitorHub/1.0"

    def _send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path, ctype):
        try:
            with open(path, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except FileNotFoundError:
            self.send_error(404)

    def log_message(self, fmt, *args):
        pass  # 不刷屏

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/api/state":
            self._send_json(build_state())
            return

        if path == "/api/stream":
            self._handle_sse()
            return

        if path == "/api/history":
            machine = (qs.get("machine") or [""])[0]
            minutes = int((qs.get("minutes") or ["60"])[0])
            since = int(time.time() * 1000) - minutes * 60 * 1000
            rows = db_query(
                "SELECT ts,cpu,mem,gpu_util,vram_used_mb,vram_total_mb FROM samples "
                "WHERE machine=? AND ts>=? ORDER BY ts ASC",
                (machine, since),
            )
            data = [{"ts": r[0], "cpu": r[1], "mem": r[2],
                     "gpu_util": r[3], "vram_used_mb": r[4], "vram_total_mb": r[5]}
                    for r in rows]
            self._send_json(data)
            return

        if path == "/api/events":
            machine = (qs.get("machine") or [""])[0]
            limit = int((qs.get("limit") or ["50"])[0])
            if machine:
                rows = db_query(
                    "SELECT ts,machine,type,reason FROM events WHERE machine=? "
                    "ORDER BY ts DESC LIMIT ?",
                    (machine, limit),
                )
            else:
                rows = db_query(
                    "SELECT ts,machine,type,reason FROM events ORDER BY ts DESC LIMIT ?",
                    (limit,),
                )
            data = [{"ts": r[0], "machine": r[1], "type": r[2], "reason": r[3]} for r in rows]
            self._send_json(data)
            return

        # 静态文件
        if path == "/":
            self._send_file(os.path.join(STATIC_DIR, "index.html"), "text/html; charset=utf-8")
            return
        safe = path.lstrip("/").replace("..", "")
        self._send_file(os.path.join(STATIC_DIR, safe), self._ctype(path))
        return

    def _ctype(self, path):
        if path.endswith(".html"):
            return "text/html; charset=utf-8"
        if path.endswith(".js"):
            return "application/javascript; charset=utf-8"
        if path.endswith(".css"):
            return "text/css; charset=utf-8"
        return "application/octet-stream"

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/remove":
            try:
                length = int(self.headers.get("Content-Length", 0))
                key = str((json.loads(self.rfile.read(length).decode("utf-8")) or {}).get("machine", ""))
                if not key:
                    self._send_json({"error": "machine required"}, 400)
                    return
                db_write("DELETE FROM samples WHERE machine=?", (key,))
                db_write("DELETE FROM events WHERE machine=?", (key,))
                with STATE_LOCK:
                    STATE.pop(key, None)
                with RECENT_LOCK:
                    RECENT_EVENTS.pop(key, None)
                PREV_STALL_TS.pop(key, None)
                PREV_HUNG.pop(key, None)
                self._send_json({"ok": True})
            except Exception as e:
                self._send_json({"error": str(e)}, 400)
            return
        if parsed.path != "/api/report":
            self._send_json({"error": "not found"}, 404)
            return
        if self.headers.get("X-Token") != TOKEN:
            self._send_json({"error": "unauthorized"}, 401)
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = self.rfile.read(length)
            r = json.loads(data.decode("utf-8"))
            handle_report(r)
            self._send_json({"ok": True})
        except Exception as e:
            self._send_json({"error": str(e)}, 400)

    def _handle_sse(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        try:
            last_beat = time.time()
            while True:
                data = json.dumps(build_state(), ensure_ascii=False)
                self.wfile.write(("data: " + data + "\n\n").encode("utf-8"))
                self.wfile.flush()
                if time.time() - last_beat >= 15:
                    self.wfile.write(b": heartbeat\n\n")
                    self.wfile.flush()
                    last_beat = time.time()
                time.sleep(1.0)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            pass


def periodic_cleanup():
    while True:
        time.sleep(3600)
        cleanup_db()


def main():
    init_db()
    cleanup_db()
    t = threading.Thread(target=periodic_cleanup, daemon=True)
    t.start()
    host = CFG["host"]
    port = int(CFG["port"])
    srv = ThreadingHTTPServer((host, port), Handler)
    print(f"LiveMonitor hub listening on {host}:{port}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        print("hub stopped")


if __name__ == "__main__":
    main()

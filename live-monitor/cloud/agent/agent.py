# -*- coding: utf-8 -*-
"""
LiveMonitor 采集端 agent
每 1 秒采集本机状态并 POST 到中心端 /api/report。
纯 Python + psutil + ctypes + subprocess(nvidia-smi)。
"""
import json
import os
import re
import sys
import time
import socket
import ctypes
import queue
import threading
import logging
import logging.handlers
import subprocess
import urllib.request
import urllib.error
import statistics

import psutil

# ---------- 路径解析：按 exe / 脚本所在目录 ----------
def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

BASE_DIR = app_dir()
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
LOG_PATH = os.path.join(BASE_DIR, "agent.log")
STOP_FLAG = os.path.join(BASE_DIR, "stop.flag")
DASHBOARD_URL = "https://monitor.chaociyuanshidai.com/"
VERSION = "1.0.2"

# 运行状态，供托盘图标和设置窗口读取
AGENT_CFG = {}
CFG_LOCK = threading.Lock()
STATE_LOCK = threading.Lock()
LAST_OK = 0.0
STOP_EVENT = threading.Event()

DEFAULT_CONFIG = {
    "hub_url": "http://127.0.0.1:8787",
    "token": "livemonitor",
    "room": "",
    "label": "",
    "watch_procs": [],
    "net_targets": [["223.5.5.5", 53], ["114.114.114.114", 53]],
}

# ---------- 日志（滚动 <2MB，不刷屏） ----------
def setup_logger():
    logger = logging.getLogger("agent")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    h = logging.handlers.RotatingFileHandler(
        LOG_PATH, maxBytes=2 * 1024 * 1024, backupCount=1, encoding="utf-8"
    )
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(h)
    return logger

log = setup_logger()


def load_config():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8-sig") as f:
                cfg = json.load(f)
            merged = dict(DEFAULT_CONFIG)
            merged.update(cfg)
            return merged
        except Exception as e:
            log.warning("config 读取失败，使用默认值: %s", e)
            return dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_CONFIG, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log.warning("config 写入失败: %s", e)
    return dict(DEFAULT_CONFIG)


def save_config(cfg):
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)


# ---------- GPU ----------
def read_gpu():
    """调用 nvidia-smi 读取 GPU，找不到则返回 None。"""
    try:
        out = subprocess.run(
            ["nvidia-smi",
             "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3,
            creationflags=(subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0),
        )
        if out.returncode != 0:
            return None
        line = out.stdout.strip().splitlines()[0] if out.stdout.strip() else ""
        if not line:
            return None
        parts = [p.strip() for p in line.split(",")]
        def num(s):
            try:
                return int(float(s))
            except (ValueError, TypeError):
                return 0
        return {
            "name": parts[0],
            "util": num(parts[1]),
            "mem_used_mb": num(parts[2]),
            "mem_total_mb": num(parts[3]),
            "temp": num(parts[4]),
            "power": num(parts[5]),
        }
    except FileNotFoundError:
        return None
    except Exception:
        return None


# ---------- 每进程 GPU 占用（PDH GPU Engine 计数器） ----------
class _PDH_VALUE(ctypes.Structure):
    _fields_ = [("CStatus", ctypes.c_ulong), ("doubleValue", ctypes.c_double)]


class _PDH_ITEM(ctypes.Structure):
    _fields_ = [("szName", ctypes.c_wchar_p), ("FmtValue", _PDH_VALUE)]


class GPUProcsPoller(threading.Thread):
    PDH_FMT_DOUBLE = 0x00000200

    def __init__(self, interval=3.0, top_n=5):
        super().__init__(daemon=True)
        self.interval = interval
        self.top_n = top_n
        self._lock = threading.Lock()
        self._data = []

    def snapshot(self):
        with self._lock:
            return list(self._data)

    def run(self):
        try:
            from ctypes import wintypes
            pdh = ctypes.WinDLL("pdh")
            pdh.PdhOpenQueryW.argtypes = [wintypes.LPCWSTR, ctypes.c_size_t,
                                          ctypes.POINTER(wintypes.HANDLE)]
            pdh.PdhAddEnglishCounterW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR,
                                                  ctypes.c_size_t, ctypes.POINTER(wintypes.HANDLE)]
            pdh.PdhCollectQueryData.argtypes = [wintypes.HANDLE]
            pdh.PdhGetFormattedCounterArrayW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                         ctypes.POINTER(wintypes.DWORD),
                                                         ctypes.POINTER(wintypes.DWORD),
                                                         ctypes.c_void_p]
            query, counter = wintypes.HANDLE(), wintypes.HANDLE()
            if pdh.PdhOpenQueryW(None, 0, ctypes.byref(query)) != 0:
                return
            if pdh.PdhAddEnglishCounterW(query, r"\GPU Engine(*)\Utilization Percentage",
                                         0, ctypes.byref(counter)) != 0:
                return
        except Exception:
            return

        while True:
            try:
                pdh.PdhCollectQueryData(query)
                size, count = wintypes.DWORD(0), wintypes.DWORD(0)
                pdh.PdhGetFormattedCounterArrayW(counter, self.PDH_FMT_DOUBLE,
                                                 ctypes.byref(size), ctypes.byref(count), None)
                if size.value:
                    buf = ctypes.create_string_buffer(size.value)
                    if pdh.PdhGetFormattedCounterArrayW(counter, self.PDH_FMT_DOUBLE,
                                                        ctypes.byref(size), ctypes.byref(count),
                                                        buf) == 0:
                        totals = {}
                        for i in range(count.value):
                            it = ctypes.cast(buf, ctypes.POINTER(_PDH_ITEM))[i]
                            parts = (it.szName or "").split("_")
                            if len(parts) < 2:
                                continue
                            try:
                                pid = int(parts[1])
                            except ValueError:
                                continue
                            v = it.FmtValue.doubleValue
                            if v > 0 and pid > 4:
                                totals[pid] = totals.get(pid, 0.0) + v
                        rows = []
                        for pid, v in totals.items():
                            try:
                                name = psutil.Process(pid).name()
                            except Exception:
                                continue
                            rows.append({"name": name, "pid": pid,
                                         "gpu": round(min(v, 100.0), 1)})
                        rows.sort(key=lambda x: x["gpu"], reverse=True)
                        with self._lock:
                            self._data = rows[:self.top_n]
            except Exception:
                pass
            time.sleep(self.interval)


# ---------- GPU 后台轮询（nvidia-smi 偶尔卡住，不阻塞主循环） ----------
class GPUPoller(threading.Thread):
    def __init__(self, interval=2.0):
        super().__init__(daemon=True)
        self.interval = interval
        self._lock = threading.Lock()
        self._data = None

    def snapshot(self):
        with self._lock:
            return dict(self._data) if self._data else None

    def run(self):
        while True:
            data = read_gpu()
            with self._lock:
                self._data = data
            time.sleep(self.interval)


# ---------- 顶层窗口 hung 检测 ----------
def enum_hung_windows(max_n=5):
    user32 = ctypes.windll.user32
    hung = []

    def cb(hwnd, lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        title_len = user32.GetWindowTextLengthW(hwnd)
        if title_len == 0:
            return True
        title_buf = ctypes.create_unicode_buffer(title_len + 1)
        user32.GetWindowTextW(hwnd, title_buf, title_len + 1)
        title = title_buf.value
        if not title:
            return True
        if user32.IsHungAppWindow(hwnd):
            pid = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            hung.append(f"{title}({pid.value})")
        return True

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return hung[:max_n]


# ---------- 网络质量（TCP 探测 + 网卡速率） ----------
class NetSampler:
    def __init__(self, targets, interval=5.0):
        self.targets = [(str(h), int(p)) for h, p in (targets or [])][:4]
        self.interval = interval
        self._last_io = None
        self._last_t = None
        self._history = []  # (ok_count, total)
        self._last_sample = 0.0
        self._cache = None

    def sample(self):
        now = time.time()
        if self._cache is not None and now - self._last_sample < self.interval:
            return self._cache

        up_mbps = down_mbps = 0.0
        try:
            io = psutil.net_io_counters()
            if self._last_io and now > self._last_t:
                dt = now - self._last_t
                up_mbps = (io.bytes_sent - self._last_io.bytes_sent) * 8.0 / dt / 1e6
                down_mbps = (io.bytes_recv - self._last_io.bytes_recv) * 8.0 / dt / 1e6
            self._last_io, self._last_t = io, now
        except Exception:
            pass

        pings = []
        ok = 0
        for host, port in self.targets:
            t0 = time.perf_counter()
            try:
                s = socket.create_connection((host, port), timeout=1.0)
                s.close()
                ok += 1
                pings.append((time.perf_counter() - t0) * 1000.0)
            except Exception:
                pass

        total = len(self.targets) or 1
        self._history.append((ok, total))
        self._history = self._history[-12:]  # 最近 60 秒
        all_ok = sum(h[0] for h in self._history)
        all_total = sum(h[1] for h in self._history)

        self._cache = {
            "up_mbps": round(up_mbps, 1),
            "down_mbps": round(down_mbps, 1),
            "ping_ms": int(statistics.median(pings)) if pings else None,
            "loss_pct": round((1 - all_ok / all_total) * 100, 1) if all_total else 0.0,
        }
        self._last_sample = now
        return self._cache


# ---------- 进程采集（CPU 差分 + 监听进程存活） ----------
# 固定盯这几个角色，运营不用填任何进程名。
WATCH_ROLES = [
    ("直播伴侣", ["伴侣", "mediasdk"]),
    ("OBS", ["obs64", "obs32", "obs"]),
    ("Studio One", ["studio one"]),
]


def _proc_match(target, name):
    t = (target or "").strip().lower()
    n = (name or "").strip().lower()
    if not t or not n:
        return False
    tb = t[:-4] if t.endswith(".exe") else t
    nb = n[:-4] if n.endswith(".exe") else n
    return tb == nb or (len(tb) >= 3 and tb in nb)


def _role_match(name, patterns):
    nb = (name or "").strip().lower()
    if nb.endswith(".exe"):
        nb = nb[:-4]
    for p in patterns:
        p = p.lower()
        if nb == p:
            return True
        if not p.isascii() and p and p in nb:
            return True
        if p.isascii() and len(p) >= 4 and nb.startswith(p):
            return True
    return False


def _title_match(title, patterns):
    """看窗口标题，和任务管理器一个思路：OBS 标题带 OBS，伴侣标题带伴侣。"""
    t = (title or "").strip()
    if not t:
        return False
    tl = t.lower()
    tokens = set(re.split(r"[^a-z0-9]+", tl))
    for p in patterns:
        p = p.lower()
        if not p:
            continue
        if p.isascii():
            if p in tokens:
                return True
            if len(p) >= 4 and p in tl:
                return True
        elif p in t:
            return True
    return False


# 一个角色可能对应多个进程（如 直播伴侣 + MediaSDK_Server），合并成一条统计

def _watch_entry(name, hits, seen):
    return {
        "name": name,
        "proc": " + ".join(dict.fromkeys(h["name"] for h in hits)),
        "running": bool(hits),
        "pid": hits[0]["pid"] if hits else 0,
        "cpu": round(sum(h["cpu"] for h in hits), 2),
        "rss_mb": sum(h["rss_mb"] for h in hits),
        "count": len(hits),
        "seen": seen,
    }


class ProcSampler:
    def __init__(self):
        self._last = None
        self._ever_seen = set()

    def sample(self, watch_procs, top_n=5):
        procs = []
        snap = {}
        try:
            for p in psutil.process_iter(["pid", "name", "cpu_times", "memory_info"]):
                try:
                    info = p.info
                    pid = info["pid"]
                    name = info["name"] or ""
                    ct = info["cpu_times"]
                    mem = info["memory_info"]
                    rss_mb = int(mem.rss / (1024 * 1024))
                    snap[pid] = (name, ct, rss_mb)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
        except Exception:
            pass

        cpu_by_pid = {}
        if self._last is not None:
            for pid, (name, ct, rss_mb) in snap.items():
                prev = self._last.get(pid)
                if prev and prev[1] is not None and ct is not None:
                    d_user = (ct.user or 0) - (prev[1].user or 0)
                    d_sys = (ct.system or 0) - (prev[1].system or 0)
                    cpu_by_pid[pid] = d_user + d_sys
        self._last = snap

        own = os.path.basename(sys.executable).lower()
        for pid, (name, ct, rss_mb) in snap.items():
            low = (name or "").lower()
            if pid <= 0 or low == "system idle process" or low == own or low == "livemonitoragent.exe":
                continue
            procs.append({
                "name": name,
                "pid": pid,
                "cpu": round(cpu_by_pid.get(pid, 0.0), 2),
                "rss_mb": rss_mb,
            })

        procs.sort(key=lambda x: x["cpu"], reverse=True)
        top = procs[:top_n]

        titles = {}
        try:
            for pid, t in _enum_windows():
                titles.setdefault(pid, t)
        except Exception:
            pass

        watch = []
        for role, patterns in WATCH_ROLES:
            hits = [p for p in procs
                    if _role_match(p["name"], patterns)
                    or _title_match(titles.get(p["pid"], ""), patterns)]
            if hits:
                self._ever_seen.add(role)
            watch.append(_watch_entry(role, hits, role in self._ever_seen))
        for wp in watch_procs:
            hits = [p for p in procs if _proc_match(wp, p["name"])]
            if hits:
                self._ever_seen.add(wp.lower())
            watch.append(_watch_entry(wp, hits, wp.lower() in self._ever_seen))

        return top, watch


# ---------- 磁盘 ----------
def disk_usage():
    try:
        u = psutil.disk_usage("C:\\")
        return round(u.free / (1024 ** 3), 2), round(u.total / (1024 ** 3), 2)
    except Exception:
        return 0.0, 0.0


def _enum_windows():
    """返回 [(pid, 窗口标题)]，只含有可见且有标题的顶层窗口。"""
    u32 = ctypes.windll.user32
    out = []

    def collect(hwnd, lparam):
        try:
            if u32.IsWindowVisible(hwnd):
                n = u32.GetWindowTextLengthW(hwnd)
                if n > 0:
                    buf = ctypes.create_unicode_buffer(n + 1)
                    u32.GetWindowTextW(hwnd, buf, n + 1)
                    pid = ctypes.c_ulong()
                    u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    out.append((pid.value, buf.value))
        except Exception:
            pass
        return True

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    u32.EnumWindows(WNDENUMPROC(collect), 0)
    return out


def _file_description(path):
    """exe 的「文件说明」，就是任务管理器显示的友好名。"""
    if not path:
        return ""
    try:
        ver = ctypes.WinDLL("version")
        size = ver.GetFileVersionInfoSizeW(path, None)
        if not size:
            return ""
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(path, 0, size, buf):
            return ""
        r = ctypes.c_void_p()
        ln = ctypes.c_uint()
        if not ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation",
                                  ctypes.byref(r), ctypes.byref(ln)) or not ln.value:
            return ""
        pair = ctypes.cast(r, ctypes.POINTER(ctypes.c_ushort * 2)).contents
        sub = "\\StringFileInfo\\%04x%04x\\FileDescription" % (pair[0], pair[1])
        if ver.VerQueryValueW(buf, sub, ctypes.byref(r), ctypes.byref(ln)) and ln.value:
            return ctypes.wstring_at(r.value, ln.value).rstrip("\x00")
    except Exception:
        pass
    return ""


def list_visible_apps():
    """像任务管理器「应用」那样：返回 [(显示名, exe 名)]。"""
    skip = {"explorer.exe", "TextInputHost.exe", "LiveMonitorAgent.exe",
            "ApplicationFrameHost.exe"}
    counts = {}
    try:
        for p in psutil.process_iter(["name"]):
            n = (p.info.get("name") or "").lower()
            if n:
                counts[n] = counts.get(n, 0) + 1
    except Exception:
        pass
    apps = {}
    for pid, _title in _enum_windows():
        try:
            p = psutil.Process(pid)
            name = p.name() or ""
            if not name or name in skip:
                continue
            try:
                desc = _file_description(p.exe())
            except Exception:
                desc = ""
        except Exception:
            continue
        key = name.lower()
        if key not in apps:
            apps[key] = {"exe": name,
                         "desc": desc or os.path.splitext(name)[0],
                         "count": 0}
        apps[key]["count"] += 1
    rows = []
    for v in apps.values():
        n = counts.get(v["exe"].lower(), v["count"])
        label = v["desc"] + (" (%d)" % n if n > 1 else "")
        rows.append((label, v["exe"]))
    rows.sort(key=lambda r: r[0].lower())
    return rows


# ---------- 设置窗口（--settings 单独进程） ----------
def run_settings():
    import tkinter as tk
    from tkinter import ttk, messagebox

    cfg = load_config()
    root = tk.Tk()
    root.title("LiveMonitor 采集端设置")
    root.geometry("380x430")
    root.resizable(False, False)
    root.attributes("-topmost", True)

    frame = ttk.Frame(root, padding=18)
    frame.pack(fill="both", expand=True)

    ttk.Label(frame, text="房间号 / 房名").grid(row=0, column=0, sticky="w", pady=(0, 4))
    room_var = tk.StringVar(value=cfg.get("room", ""))
    room_entry = ttk.Entry(frame, textvariable=room_var, width=34)
    room_entry.grid(row=1, column=0, sticky="we", pady=(0, 12))

    ttk.Label(frame, text="备注名（选填，同房间多台时区分用）").grid(row=2, column=0, sticky="w", pady=(0, 4))
    label_var = tk.StringVar(value=cfg.get("label", ""))
    ttk.Entry(frame, textvariable=label_var, width=34).grid(row=3, column=0, sticky="we", pady=(0, 12))

    ttk.Label(frame, text="额外要盯的程序（直播伴侣 / OBS / Studio One 已自动盯）").grid(
        row=4, column=0, sticky="w", pady=(0, 4))
    picker = ttk.Frame(frame)
    picker.grid(row=5, column=0, sticky="we", pady=(0, 8))
    app_list = tk.Listbox(picker, selectmode="multiple", height=6, exportselection=False)
    scroll = ttk.Scrollbar(picker, orient="vertical", command=app_list.yview)
    app_list.config(yscrollcommand=scroll.set)
    app_list.pack(side="left", fill="both", expand=True)
    scroll.pack(side="right", fill="y")
    rows = list(list_visible_apps())
    listed = set(exe.lower() for _label, exe in rows)
    for w in cfg.get("watch_procs") or []:
        if w.lower() not in listed:
            rows.append((w, w))
            listed.add(w.lower())
    for label, _exe in rows:
        app_list.insert("end", label)
    chosen = set(w.lower() for w in (cfg.get("watch_procs") or []))
    for i, (_label, exe) in enumerate(rows):
        if exe.lower() in chosen:
            app_list.selection_set(i)
    row_exes = [exe for _label, exe in rows]

    hint = ttk.Label(frame, text="保存后 1 秒内生效，不用重启。", foreground="#6b7280")
    hint.grid(row=6, column=0, sticky="w", pady=(2, 12))

    btns = ttk.Frame(frame)
    btns.grid(row=7, column=0, sticky="e")

    def save():
        room = room_var.get().strip()
        if not room:
            messagebox.showwarning("还差一步", "房间号要填，看板上靠它区分机器。")
            return
        new_cfg = load_config()
        new_cfg["room"] = room
        new_cfg["label"] = label_var.get().strip()
        picked = [row_exes[i] for i in app_list.curselection() if i < len(row_exes)]
        new_cfg["watch_procs"] = picked
        save_config(new_cfg)
        hint.config(text="已保存，采集端正在使用新设置。", foreground="#4c9a70")
        root.after(900, root.destroy)

    ttk.Button(btns, text="取消", command=root.destroy).pack(side="left", padx=(0, 8))
    ttk.Button(btns, text="保存", command=save).pack(side="left")

    frame.columnconfigure(0, weight=1)

    def open_dashboard():
        import webbrowser
        webbrowser.open(DASHBOARD_URL)

    ttk.Button(frame, text="打开监控看板", command=open_dashboard).grid(row=8, column=0, sticky="w", pady=(8, 0))

    room_entry.focus_set()
    root.mainloop()


# ---------- 托盘图标 ----------
try:
    import pystray
    from PIL import Image, ImageDraw
except Exception:
    pystray = None


def _tray_image(color):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((6, 6, 58, 58), fill=color)
    d.ellipse((24, 24, 40, 40), fill=(255, 255, 255, 230))
    return img


def _is_online():
    return LAST_OK > 0 and (time.time() - LAST_OK) <= 10


def _open_settings_process():
    exe = sys.executable
    if getattr(sys, "frozen", False):
        args = [exe, "--settings"]
    else:
        args = [exe, os.path.abspath(__file__), "--settings"]
    subprocess.Popen(
        args, close_fds=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _menu_text(item):
    online = _is_online()
    with CFG_LOCK:
        room = (AGENT_CFG.get("room") or "未设置房号")
    return ("● 在线 · " if online else "○ 离线 · ") + room


def run_tray():
    def quit_app(icon, item=None):
        STOP_EVENT.set()
        icon.stop()

    def open_dashboard(icon, item=None):
        import webbrowser
        webbrowser.open(DASHBOARD_URL)

    menu = pystray.Menu(
        pystray.MenuItem(_menu_text, None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("设置房号 / 备注…", lambda icon, item: _open_settings_process()),
        pystray.MenuItem("打开监控看板", open_dashboard),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("退出", quit_app),
    )
    icon = pystray.Icon("LiveMonitor", _tray_image((150, 150, 150, 255)), "LiveMonitor", menu)

    with CFG_LOCK:
        AGENT_CFG.update(load_config())

    threading.Thread(target=main, daemon=True).start()

    def updater():
        while not STOP_EVENT.is_set():
            online = _is_online()
            color = (76, 154, 112, 255) if online else (150, 150, 150, 255)
            try:
                icon.icon = _tray_image(color)
                with CFG_LOCK:
                    room = AGENT_CFG.get("room") or "未设置房号"
                icon.title = "LiveMonitor · %s · %s" % ("在线" if online else "离线", room)
                icon.update_menu()
            except Exception:
                pass
            time.sleep(2)

    threading.Thread(target=updater, daemon=True).start()

    with CFG_LOCK:
        need_setup = not (AGENT_CFG.get("room") or "").strip()
    if need_setup:
        threading.Timer(1.0, _open_settings_process).start()

    icon.run()


# ---------- 主循环 ----------
def main():
    cfg = load_config()
    hub_url = cfg["hub_url"].rstrip("/")
    token = cfg["token"]
    host = socket.gethostname()
    global AGENT_CFG, LAST_OK
    with CFG_LOCK:
        AGENT_CFG = dict(cfg)
        room = AGENT_CFG.get("room", "")
        label = AGENT_CFG.get("label", "")
    watch_procs = cfg.get("watch_procs", [])
    last_cfg_mtime = os.path.getmtime(CONFIG_PATH) if os.path.exists(CONFIG_PATH) else 0.0

    sampler = ProcSampler()
    net = NetSampler(cfg.get("net_targets") or [])
    gpu_poller = GPUPoller()
    gpu_poller.start()
    gpu_procs_poller = GPUProcsPoller()
    gpu_procs_poller.start()

    pending = queue.Queue(maxsize=300)
    prev_watch = {}
    top_procs, watch = [], []
    last_proc_ts = 0.0

    last_loop = time.time()
    started_at = last_loop
    log.info("agent 启动 host=%s room=%s hub=%s", host, room, hub_url)

    while True:
        if STOP_EVENT.is_set() or os.path.exists(STOP_FLAG):
            try:
                os.remove(STOP_FLAG)
            except Exception:
                pass
            log.info("收到 stop.flag，退出")
            break

        try:
            mtime = os.path.getmtime(CONFIG_PATH)
            if mtime > last_cfg_mtime:
                last_cfg_mtime = mtime
                new_cfg = load_config()
                with CFG_LOCK:
                    AGENT_CFG.clear()
                    AGENT_CFG.update(new_cfg)
                watch_procs = new_cfg.get("watch_procs") or watch_procs
        except Exception:
            pass

        with CFG_LOCK:
            room = AGENT_CFG.get("room", "") or ""
            label = AGENT_CFG.get("label", "") or ""

        now = time.time()
        interval = (now - last_loop) * 1000.0
        last_loop = now
        stall = 1 if (now - started_at > 10 and interval > 3000) else 0

        cpu = psutil.cpu_percent(interval=None)
        vm = psutil.virtual_memory()
        mem = vm.percent
        mem_used_mb = int(vm.used / (1024 * 1024))
        mem_total_mb = int(vm.total / (1024 * 1024))
        dfree, dtotal = disk_usage()
        gpu = gpu_poller.snapshot()
        if now - last_proc_ts >= 3:
            top_procs, watch = sampler.sample(watch_procs)
            last_proc_ts = now
        hung = enum_hung_windows()
        netstats = net.sample()

        # 进程存活变化 → 事件
        events = []
        ts = int(time.time() * 1000)
        for w in watch:
            name = w["name"]
            was = prev_watch.get(name)
            if was is not None:
                if was and not w["running"]:
                    events.append({"ts": ts, "type": "proc_down", "reason": name})
                elif not was and w["running"]:
                    events.append({"ts": ts, "type": "proc_up", "reason": name})
            prev_watch[name] = w["running"]

        stall_reason = ""
        if stall:
            if gpu and gpu["mem_total_mb"] and gpu["mem_used_mb"] / gpu["mem_total_mb"] >= 0.92:
                stall_reason = "VRAM_FULL"
            elif mem >= 90:
                stall_reason = "HIGH_MEM"
            elif cpu >= 90:
                stall_reason = "CPU_PEAK"
            else:
                stall_reason = "UNKNOWN"

        report = {
            "ts": ts,
            "ver": VERSION,
            "host": host,
            "room": room,
            "label": label,
            "cpu": cpu,
            "mem": mem,
            "mem_used_mb": mem_used_mb,
            "mem_total_mb": mem_total_mb,
            "disk_free_gb": dfree,
            "disk_total_gb": dtotal,
            "gpu": gpu,
            "gpu_procs": gpu_procs_poller.snapshot(),
            "procs": top_procs,
            "watch": watch,
            "hung": hung,
            "stall": stall,
            "stall_reason": stall_reason,
            "net": netstats,
            "events": events,
        }

        to_send = [report]
        while len(to_send) < 11:
            try:
                to_send.append(pending.get_nowait())
            except queue.Empty:
                break

        send_ok = False
        for item in to_send:
            try:
                data = json.dumps(item, ensure_ascii=False).encode("utf-8")
                req = urllib.request.Request(
                    hub_url + "/api/report", data=data,
                    headers={"Content-Type": "application/json", "X-Token": token},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=3) as resp:
                    resp.read()
                send_ok = True
            except Exception:
                try:
                    pending.put_nowait(item)
                except queue.Full:
                    pass
                if item is report:
                    send_ok = False
        if send_ok:
            LAST_OK = time.time()
        else:
            log.debug("上报失败，已入队")

        STOP_EVENT.wait(1.0)


def _acquire_single_instance():
    if os.name != "nt":
        return True
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, "Local\\LiveMonitorAgent")
    if not handle:
        return True
    if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        return False
    return True


if __name__ == "__main__":
    if "--settings" in sys.argv:
        run_settings()
    elif not _acquire_single_instance():
        pass
    else:
        try:
            run_tray() if pystray is not None else main()
        except KeyboardInterrupt:
            pass
        except Exception:
            import traceback
            try:
                with open(os.path.join(BASE_DIR, "crash.log"), "a", encoding="utf-8") as f:
                    f.write(time.strftime("%Y-%m-%d %H:%M:%S\n"))
                    f.write(traceback.format_exc() + "\n")
            except Exception:
                pass

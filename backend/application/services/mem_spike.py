from __future__ import annotations
import json
import os
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any
from application.services import native_mem

# 采样周期(秒)。1s 是能覆盖 45s 级暴涨的最粗粒度 —— 再粗就会像之前那样跨过去
_SAMPLE_S = 1.0
# 环形缓冲长度:900 条 × 1s = 15 分钟上下文(暴涨前 15 分钟足够看出前因)
_RING = 900
# 触发阈值:单进程私有提交绝对值(MB)
_SPIKE_ABS_MB = 1200.0
# 触发阈值:相对最近 60s 低点的涨幅(MB)
_SPIKE_JUMP_MB = 400.0
# 判定「低点」的回看秒数
_SPIKE_JUMP_WINDOW_S = 60
# 两次落盘的最小间隔(秒):暴涨可能反复抖动,不要写出一堆文件
_COOLDOWN_S = 120.0
# 最多保留多少份证据文件(超出删最旧),避免把用户磁盘写满
_MAX_DUMPS = 20
# Tauri 的 identifier:应用日志目录由它决定
_APP_ID = "com.frank.symbix"

_lock = threading.Lock()
_ring: deque[dict[str, Any]] = deque(maxlen=_RING)
_started = False
_stop = threading.Event()
_thread: threading.Thread | None = None
_last_dump_at = 0.0
# 最近一次暴涨的信息,供前端取(取到后自己把渲染侧遥测补进来)
_last_spike: dict[str, Any] | None = None
# spike_id -> 前端追加的遥测
_client_traces: dict[str, list[dict[str, Any]]] = {}


def _log_dir() -> Path:
    """证据文件目录。

    优先跟 `backend.log` 放同一目录 —— 用户只需去一个地方找证据。
    Windows 上就是 `%LOCALAPPDATA%\\com.frank.symbix\\logs`,与 Tauri 的
    `app_log_dir()` 一致。拿不到时退到 `<data_root>/logs`。
    """
    env = os.environ.get("SYMBIX_LOG_DIR")
    if env:
        cand = Path(env).expanduser()
    else:
        local = os.environ.get("LOCALAPPDATA")
        cand = Path(local) / _APP_ID / "logs" if local else None
    if cand is not None:
        try:
            cand.mkdir(parents=True, exist_ok=True)
            return cand
        except OSError:
            pass
    from Symbix_sdk.app_paths import data_root

    d = Path(data_root()) / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sample() -> dict[str, Any]:
    """采一帧:本应用全部 WebView2 进程(含 GPU/浏览器进程,便于对照)。"""
    procs = native_mem.sample_webview_processes(renderers_only=False)
    return {
        "t": round(time.time(), 3),
        "total_mb": round(sum(p["private_mb"] for p in procs), 1),
        "procs": [
            {
                "pid": p["pid"],
                "type": p.get("proc_type") or "?",
                "rid": p.get("renderer_id"),
                "private_mb": round(p["private_mb"], 1),
                "ws_mb": round(p.get("ws_mb", 0), 1),
                # 峰值是不可回落的证据:暴涨自己还回去后,只有它还记得「涨过」
                "peak_ws_mb": round(p.get("peak_ws_mb", 0), 1),
                "peak_private_mb": round(p.get("peak_private_mb", 0), 1),
            }
            for p in procs
        ],
    }


def _detect(frame: dict[str, Any]) -> dict[str, Any] | None:
    """判断这一帧是否构成暴涨,是则返回触发原因。"""
    now = frame["t"]
    for p in frame["procs"]:
        if p["type"] != "renderer":
            continue
        if p["private_mb"] >= _SPIKE_ABS_MB:
            return {
                "reason": "abs",
                "pid": p["pid"],
                "rid": p["rid"],
                "private_mb": p["private_mb"],
            }
        # 相对最近窗口的低点涨幅
        base: float | None = None
        for old in _ring:
            if old["t"] < now - _SPIKE_JUMP_WINDOW_S:
                continue
            for q in old["procs"]:
                if q["pid"] != p["pid"]:
                    continue
                if base is None or q["private_mb"] < base:
                    base = q["private_mb"]
        if base is not None and p["private_mb"] - base >= _SPIKE_JUMP_MB:
            return {
                "reason": "jump",
                "pid": p["pid"],
                "rid": p["rid"],
                "private_mb": p["private_mb"],
                "base_mb": round(base, 1),
            }
    return None


def _dump(spike: dict[str, Any]) -> Path:
    """把环形缓冲整体落盘,返回文件路径。"""
    with _lock:
        frames = list(_ring)
        traces = _client_traces.get(spike["id"], [])
    # 关键补充:总量曲线只能告诉你「涨到 4GB」,分不清是「一整块 4GB 的巨型
    # 分配」还是「几百万个 500KB 的小块」。地址空间分桶一采就能定案。
    pid = spike.get("trigger", {}).get("pid")
    va = None
    if pid:
        try:
            va = native_mem.va_map(int(pid))
        except Exception as e:
            va = {"error": str(e)}
    payload = {
        "id": spike["id"],
        "at": spike["at"],
        "trigger": spike["trigger"],
        "sample_interval_s": _SAMPLE_S,
        "va_map": va,
        "frames": frames,
        "client_traces": traces,
    }
    path = _log_dir() / f"mem-spike-{int(spike['at'])}-{spike['id']}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    _rotate()
    return path


def _rotate() -> None:
    """只保留最近 _MAX_DUMPS 份证据。"""
    files = sorted(_log_dir().glob("mem-spike-*.json"), key=lambda p: p.stat().st_mtime)
    for old in files[: max(0, len(files) - _MAX_DUMPS)]:
        try:
            old.unlink()
        except OSError:
            pass


def _loop() -> None:
    global _last_dump_at, _last_spike
    while not _stop.is_set():
        try:
            frame = _sample()
            with _lock:
                trigger = _detect(frame)
                _ring.append(frame)
            if trigger and time.time() - _last_dump_at >= _COOLDOWN_S:
                _last_dump_at = time.time()
                spike = {
                    "id": uuid.uuid4().hex[:8],
                    "at": time.time(),
                    "trigger": trigger,
                }
                try:
                    path = _dump(spike)
                    print(
                        f"[mem] 检测到内存暴涨({trigger['reason']} "
                        f"pid={trigger['pid']} {trigger['private_mb']:.0f}MB),"
                        f"证据已写入 {path.name}",
                        flush=True,
                    )
                except Exception as e:
                    print(f"[mem] 证据落盘失败(不影响主流程): {e}", flush=True)
                with _lock:
                    _last_spike = spike
        except Exception:
            # 采样器绝不能把后端带崩
            pass
        _stop.wait(_SAMPLE_S)


def start() -> None:
    """启动采样线程(重复调用无副作用)。"""
    global _started, _thread
    if _started or not _is_windows():
        return
    _started = True
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="mem-spike", daemon=True)
    _thread.start()


def _is_windows() -> bool:
    import sys

    return sys.platform == "win32"


def stop() -> None:
    """停止采样线程(退出时调用)。"""
    global _started
    _stop.set()
    _started = False


def last_spike() -> dict[str, Any] | None:
    """最近一次暴涨信息;没有则 None。

    Returns:
        {id, at, trigger} —— 前端取到后应把渲染侧遥测 POST 回来
    """
    with _lock:
        return dict(_last_spike) if _last_spike else None


def add_client_trace(spike_id: str, payload: dict[str, Any]) -> bool:
    """前端把渲染侧遥测补进指定暴涨的证据里。

    Args:
        spike_id: last_spike() 返回的 id
        payload: 前端遥测(自由结构,原样存)
    Returns:
        是否收下(spike_id 未知时返回 False)
    """
    with _lock:
        if not _last_spike or _last_spike["id"] != spike_id:
            return False
        bucket = _client_traces.setdefault(spike_id, [])
        bucket.append({"recv_at": round(time.time(), 3), **payload})
        # 只留最近 20 次补录,防止前端刷爆内存
        del bucket[:-20]
    # 已经落盘过的证据要跟着更新,否则遥测只活在内存里
    try:
        stakes = [p for p in _log_dir().glob(f"mem-spike-*-{spike_id}.json")]
        for path in stakes:
            data = json.loads(path.read_text(encoding="utf-8"))
            data["client_traces"] = bucket
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return True


def dump_now(reason: str = "manual") -> dict[str, Any]:
    """立刻落盘一份当前缓冲(调试/手动取证用)。"""
    spike = {"id": uuid.uuid4().hex[:8], "at": time.time(), "trigger": {"reason": reason}}
    path = _dump(spike)
    return {"id": spike["id"], "file": str(path), "frames": len(_ring)}


def snapshot() -> dict[str, Any]:
    """当前缓冲概况(调试用)。"""
    with _lock:
        frames = len(_ring)
        last = _ring[-1] if _ring else None
        return {"frames": frames, "last": last, "spike": _last_spike}

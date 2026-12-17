
import time

from fastapi import APIRouter
from pydantic import BaseModel

from application.services import native_mem, mem_spike

router = APIRouter(prefix="/api/diagnostics", tags=["diagnostics"])

# 同一个窗口 5 分钟内只留一行,避免刷屏把日志撑爆(本身也是在防磁盘）
_REPORT_INTERVAL_SEC = 300.0
_last_report: dict[str, float] = {}


class ClientMemory(BaseModel):
    """前端一次采样。"""

    window: str = ""
    heap_mb: float = 0.0
    # 存活的 Blob URL 数。renderer 私有内存涨而 JS 堆不涨时,这个数会先露馅
    blobs: int = 0
    nodes: int = 0
    messages: int = 0
    uptime_min: float = 0.0
    # 附加标签(如 fallback=1 表示 rAF 兜底激活中),原样进日志
    tags: str = ""
    # 该窗口页面的 performance.timeOrigin/1000 (epoch 秒)。原生内存归因靠它:
    # renderer 进程创建时刻比页面加载早几十到几百毫秒,按时间就近就能对上窗口。
    born_at: float = 0.0


@router.post("/client-memory")
def client_memory(payload: ClientMemory) -> dict:
    """收一条前端内存采样,写日志,并回该窗口 renderer 的原生内存。

    返回值里的 `native_mb` 是哨兵真正要看的数字(0 表示采不到,非 Windows 或
    进程刚起)。`logged` 只表示这次有没有落日志(有频控)。
    """
    key = payload.window or "unknown"
    now = time.time()
    # 原生内存每次都要采:前端拿它做阈值判断,不能受日志频控影响
    native = None
    try:
        native = native_mem.attribute_window(
            native_mem.sample_webview_processes(renderers_only=True), payload.born_at
        )
    except Exception as e:  # 诊断不能反过来弄坏主流程
        print(f"[mem] native sample failed: {e}", flush=True)
    native_mb = round(native["private_mb"], 1) if native else 0.0

    last = _last_report.get(key, 0.0)
    if now - last < _REPORT_INTERVAL_SEC:
        return {"logged": False, "native_mb": native_mb}
    _last_report[key] = now
    suffix = f" {payload.tags}" if payload.tags else ""
    print(
        f"[mem] window={key} heap={payload.heap_mb:.0f}MB "
        f"native={native_mb:.0f}MB "
        f"blobs={payload.blobs} nodes={payload.nodes} messages={payload.messages} "
        f"uptime={payload.uptime_min:.0f}min{suffix}",
        flush=True,
    )
    return {"logged": True, "native_mb": native_mb}


@router.get("/native-mem")
def native_mem_snapshot(born_at: float = 0.0) -> dict:
    """本应用 WebView2 进程的原生内存快照。

    Args:
        born_at: 可选。传了就额外回 `native_mb`/`pid` —— 那是**该窗口** renderer
            的私有提交（哨兵 30s 轮询就调这个参数形式）。
    Returns:
        {total_mb, processes, native_mb?, pid?}
    """
    procs = native_mem.sample_webview_processes(renderers_only=True)
    out: dict = {
        "total_mb": round(sum(p["private_mb"] for p in procs), 1),
        "processes": [
            {
                "pid": p["pid"],
                "renderer_id": p["renderer_id"],
                "proc_type": p.get("proc_type"),
                "private_mb": round(p["private_mb"], 1),
                "ws_mb": round(p["ws_mb"], 1),
                # 峰值不可回落:暴涨自己还回去后只有它还记得「涨过」
                "peak_private_mb": round(p.get("peak_private_mb", 0), 1),
                "peak_ws_mb": round(p.get("peak_ws_mb", 0), 1),
                "created_at": round(p["created_at"], 1),
            }
            for p in procs
        ],
    }
    if born_at > 0:
        # 带缓存:同一窗口只要认对过一次就一直认它,直到那个 pid 消失。
        # 启动时多个 renderer 可能差不到 1s 创建,裸时间对齐全靠猜。
        me = native_mem.attribute_cached(procs, born_at)
        out["native_mb"] = round(me["private_mb"], 1) if me else 0.0
        out["pid"] = me["pid"] if me else 0
        # confidence: high=cached/5s 内对齐; medium=时间差偏大; low=退化匹配
        out["confidence"] = me.get("confidence") if me else None
    return out


@router.get("/display-state")
def display_state() -> dict:
    """当前显示器电源状态('on' | 'off' | 'dimmed')。

    前端渲染循环暂停/恢复主要靠 SSE 的 display 事件;这个端点用于
    renderer 重载等场景下主动同步一次初始状态。
    """
    from application.services.display_state import get_display_state

    return {"state": get_display_state()}


@router.get("/mem-spike")
def mem_spike_last() -> dict:
    """最近一次内存暴涨。

    前端渲染侧遥测(渲染帧数 vs 提交帧数、合成层数)只有前端看得到，
    而后端 1s 采样器只能看到进程级数字。两边靠这个端点对齐：
    前端轮询到这里有新暴涨，就把自己那段时间的遥测 POST 回 /mem-spike/trace。

    Returns:
        {spike: {id, at, trigger} | null}
    """
    return {"spike": mem_spike.last_spike()}


class ClientTrace(BaseModel):
    """前端在暴涨时段采到的渲染侧遥测。"""

    spike_id: str = ""
    # 这段时间的帧统计：提交了多少帧、rAF 来了多少帧、最长停顿
    trace: dict = {}


@router.post("/mem-spike/trace")
def mem_spike_trace(payload: ClientTrace) -> dict:
    """把前端遥测补进对应暴涨的证据文件。"""
    ok = mem_spike.add_client_trace(payload.spike_id, payload.trace)
    return {"ok": ok}


@router.post("/mem-spike/dump")
def mem_spike_dump() -> dict:
    """手动落盘一份当前缓冲（排查时可以随时抓一手）。"""
    return mem_spike.dump_now("manual")


@router.get("/mem-spike/status")
def mem_spike_status() -> dict:
    """采样器当前状态(确认它在跑)。"""
    return mem_spike.snapshot()


@router.get("/va-map")
def va_map(pid: int) -> dict:
    """把指定进程的提交内存按单块大小分桶。

    用途:总量曲线分不清「一整块几 GB 的失控缓冲区」和「几百万个几百 KB
    的表面堆积」—— 这两种形状的修法完全不同,这里一采就能定案。

    Args:
        pid: 目标进程(先调 /native-mem 拿 renderer pid)
    Returns:
        {total_mb, regions, type_mb, buckets, biggest}
    """
    return native_mem.va_map(pid)

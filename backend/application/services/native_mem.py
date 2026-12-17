from __future__ import annotations

import sys
import time
from typing import Any

# Toolhelp 快照里我们只关心这个进程名:WebView2 的浏览器/GPU/渲染进程都叫它
_WEBVIEW_EXE = "msedgewebview2.exe"
# 宿主进程名(安装版)。开发版是 python.exe 拉起的,故只在找不到时才用进程树兜底
_HOST_EXE = "symbix.exe"
# 创建时间对齐容差:渲染进程先于页面加载创建,实测差 10~300ms;
# 给到 5s 足够宽,又不会把相邻两轮的窗口错配到一起
_BORN_TOLERANCE_S = 5.0
# 归因失败后的**退化容差**:窗口的 renderer 可能比页面早几十秒启动(启动时预热、
# 或者 renderer 在窗口关闭后被下一个窗口复用)。只用 5s 会让 native_mb 静默变 0,
# 哨兵的 900/1500MB 双阈值就永久失效 —— 这是 2026-12-13 那次 4.25GB 暴涨没被
# 任何日志捕获的直接原因。所以退化区间给到 10 分钟,但只在**够不到 5s 的精确
# 匹配**时才启用,并且结果里带上 confidence 让调用方能判断可信度。
_BORN_FALLBACK_S = 600.0
# 启动时 6 个 WebView2 进程创建时间挤在 0.3s 内(browser/gpu/utility/renderer 一起起来),
# 单靠时间对齐会错配到 GPU 进程。必须用命令行区分 renderer。
_RENDERER_TAG = "--type=renderer"
# 本应用的 WebView2 私有数据目录片段。归属判定就靠它 —— 这是最硬的证据:
# 本机同时跑着 Windows 小组件、clash-verge 等一堆 WebView2 应用,
# 靠进程名/进程树都会混进来(历史上那份「4440MB 暴涨」假证据就是这么来的)。
_USER_DATA_TAG = "com.frank.symbix"


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes as _wt

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _psapi = ctypes.WinDLL("psapi", use_last_error=True)

    _TH32CS_SNAPPROCESS = 0x00000002
    _MAX_PATH = 260
    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _PROCESS_VM_READ = 0x0010
    # TOKEN 无关;GetProcessMemoryInfo 用 PROCESS_QUERY_LIMITED_INFORMATION + VM_READ 即可

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", _wt.DWORD),
            ("cntUsage", _wt.DWORD),
            ("th32ProcessID", _wt.DWORD),
            ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
            ("th32ModuleID", _wt.DWORD),
            ("cntThreads", _wt.DWORD),
            ("th32ParentProcessID", _wt.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", _wt.DWORD),
            ("szExeFile", ctypes.c_wchar * _MAX_PATH),
        ]

    class _PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
        _fields_ = [
            ("cb", _wt.DWORD),
            ("PageFaultCount", _wt.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
            ("PrivateUsage", ctypes.c_size_t),
        ]

    class _FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", _wt.DWORD), ("dwHighDateTime", _wt.DWORD)]

    _kernel32.CreateToolhelp32Snapshot.restype = _wt.HANDLE
    _kernel32.CreateToolhelp32Snapshot.argtypes = [_wt.DWORD, _wt.DWORD]
    _kernel32.Process32FirstW.argtypes = [_wt.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    _kernel32.Process32NextW.argtypes = [_wt.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    _kernel32.OpenProcess.restype = _wt.HANDLE
    _kernel32.OpenProcess.argtypes = [_wt.DWORD, _wt.BOOL, _wt.DWORD]
    _kernel32.CloseHandle.argtypes = [_wt.HANDLE]
    _kernel32.GetProcessTimes.argtypes = [
        _wt.HANDLE,
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
    ]
    _psapi.GetProcessMemoryInfo.argtypes = [
        _wt.HANDLE,
        ctypes.POINTER(_PROCESS_MEMORY_COUNTERS_EX),
        _wt.DWORD,
    ]

    # ── 读进程命令行 ──
    # 用 ntdll 的 NtQueryInformationProcess(ProcessCommandLineInformation),
    # 比 WMI/COM 快一个数量级,也不需要新依赖。
    _ntdll = ctypes.WinDLL("ntdll")
    _PROCESS_CMD_LINE_INFO = 60

    class _UNICODE_STRING(ctypes.Structure):
        _fields_ = [
            ("Length", _wt.USHORT),
            ("MaximumLength", _wt.USHORT),
            ("Buffer", ctypes.c_void_p),
        ]

    def _cmdline(pid: int) -> str:
        """取进程完整命令行;取不到时返回空串。"""
        handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ""
        try:
            size = _wt.ULONG(0)
            _ntdll.NtQueryInformationProcess(
                handle, _PROCESS_CMD_LINE_INFO, None, 0, ctypes.byref(size)
            )
            need = size.value or 8192
            buf = ctypes.create_string_buffer(need)
            status = _ntdll.NtQueryInformationProcess(
                handle, _PROCESS_CMD_LINE_INFO, buf, need, ctypes.byref(size)
            )
            if status != 0:
                return ""
            us = _UNICODE_STRING.from_buffer(buf)
            if not us.Buffer or not us.Length:
                return ""
            return ctypes.wstring_at(us.Buffer, us.Length // 2)
        except Exception:
            return ""
        finally:
            _kernel32.CloseHandle(handle)

    def _proc_type(cmdline: str) -> str:
        """命令行里的 --type=xxx(renderer/gpu-process/utility/空=浏览器进程)。"""
        for tok in cmdline.split():
            if tok.startswith("--type="):
                return tok.split("=", 1)[1] or "unknown"
        return "browser"

    # ── 虚拟地址空间分桶 ──
    # GetProcessMemoryInfo 只给总量,分不清「一整块 4GB」和「几百万个 500KB 小块」,
    # 而这两种形状指向完全不同的原因:前者是失控的单个缓冲区,后者是每帧/每次
    # 事件堆下来的表面。VirtualQueryEx 走一遍地址空间就能分开,纯 ctypes 零依赖。
    _MEM_COMMIT = 0x1000
    _MEM_PRIVATE = 0x20000
    _MEM_MAPPED = 0x40000
    _MEM_IMAGE = 0x1000000
    # 用户态上限(64 位进程可用到 0x7FFF_FFFF_FFFF,留点余量)
    _VA_LIMIT = 0x7FFFFFFF0000
    _VA_MAX_REGIONS = 4_000_000

    class _MEMORY_BASIC_INFORMATION64(ctypes.Structure):
        _fields_ = [
            ("BaseAddress", ctypes.c_ulonglong),
            ("AllocationBase", ctypes.c_ulonglong),
            ("AllocationProtect", _wt.DWORD),
            ("__alignment1", _wt.DWORD),
            ("RegionSize", ctypes.c_ulonglong),
            ("State", _wt.DWORD),
            ("Protect", _wt.DWORD),
            ("Type", _wt.DWORD),
            ("__alignment2", _wt.DWORD),
        ]

    _kernel32.VirtualQueryEx.argtypes = [
        _wt.HANDLE,
        ctypes.c_void_p,
        ctypes.POINTER(_MEMORY_BASIC_INFORMATION64),
        ctypes.c_size_t,
    ]
    _kernel32.VirtualQueryEx.restype = ctypes.c_size_t

    def va_map(pid: int, top_n: int = 10) -> dict[str, Any]:
        """把一个进程的提交内存按「单块大小」分桶。

        Args:
            pid: 目标进程
            top_n: 返回前 N 大区块
        Returns:
            {total_mb, regions, type_mb, buckets, biggest};取不到时 {"error": ...}
        """
        handle = _kernel32.OpenProcess(
            _PROCESS_QUERY_LIMITED_INFORMATION | _PROCESS_VM_READ, False, pid
        )
        if not handle:
            return {"error": f"OpenProcess failed err={ctypes.get_last_error()}"}
        mbi = _MEMORY_BASIC_INFORMATION64()
        size_mbi = ctypes.sizeof(mbi)
        addr = 0
        total = 0.0
        count = 0
        type_mb: dict[str, float] = {}
        # 桶:(类型, 大小档) → [块数, 总 MB]
        buckets: dict[str, list[float]] = {}
        biggest: list[tuple[float, int, int, int]] = []
        type_names = {_MEM_PRIVATE: "private", _MEM_MAPPED: "mapped", _MEM_IMAGE: "image"}
        try:
            while addr < _VA_LIMIT and count < _VA_MAX_REGIONS:
                got = _kernel32.VirtualQueryEx(
                    handle, ctypes.c_void_p(addr), ctypes.byref(mbi), size_mbi
                )
                if not got:
                    break
                span = mbi.RegionSize
                if span == 0:
                    break
                if mbi.State == _MEM_COMMIT:
                    mb = span / 1048576.0
                    total += mb
                    count += 1
                    tname = type_names.get(mbi.Type, str(mbi.Type))
                    type_mb[tname] = type_mb.get(tname, 0.0) + mb
                    band = (
                        ">=64MB" if mb >= 64
                        else "1-64MB" if mb >= 1
                        else "64KB-1MB" if mb >= 0.0625
                        else "<64KB"
                    )
                    b = buckets.setdefault(f"{tname}/{band}", [0, 0.0])
                    b[0] += 1
                    b[1] += mb
                    if len(biggest) < 64 or mb > biggest[-1][0]:
                        biggest.append((mb, mbi.Type, mbi.Protect, mbi.BaseAddress))
                        biggest.sort(reverse=True)
                        del biggest[top_n:]
                addr += span
        except Exception as exc:  # 进程正在退出时会中途失败
            return {"error": f"{exc!r}", "total_mb": round(total, 1), "regions": count}
        finally:
            _kernel32.CloseHandle(handle)
        return {
            "total_mb": round(total, 1),
            "regions": count,
            "truncated": count >= _VA_MAX_REGIONS,
            "type_mb": {k: round(v, 1) for k, v in type_mb.items()},
            "buckets": {k: {"n": int(v[0]), "mb": round(v[1], 1)} for k, v in buckets.items()},
            "biggest": [
                {
                    "mb": round(mb, 2),
                    "type": type_names.get(t, str(t)),
                    "protect": hex(p),
                    "base": hex(a),
                }
                for mb, t, p, a in biggest
            ],
        }

    def _renderer_client_id(cmdline: str) -> int | None:
        """取 --renderer-client-id;不是 renderer 进程返回 None。"""
        if _RENDERER_TAG not in cmdline:
            return None
        for tok in cmdline.split():
            if tok.startswith("--renderer-client-id="):
                try:
                    return int(tok.split("=", 1)[1])
                except ValueError:
                    return None
        return None

    def _filetime_to_epoch(ft: _FILETIME) -> float:
        """FILETIME(100ns since 1601) → Unix epoch 秒。"""
        ticks = (ft.dwHighDateTime << 32) | ft.dwLowDateTime
        return ticks / 1e7 - 11644473600.0

    def _snapshot() -> list[dict[str, Any]]:
        """枚举全部进程:(pid, ppid, exe 名)。"""
        out: list[dict[str, Any]] = []
        snap = _kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
        if snap == _wt.HANDLE(-1).value or not snap:
            return out
        try:
            entry = _PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            ok = _kernel32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                out.append(
                    {
                        "pid": int(entry.th32ProcessID),
                        "ppid": int(entry.th32ParentProcessID),
                        "exe": (entry.szExeFile or "").lower(),
                    }
                )
                ok = _kernel32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            _kernel32.CloseHandle(snap)
        return out

    def _proc_stats(pid: int) -> dict[str, float] | None:
        """单个进程的私有提交(MB)/工作集(MB)/创建时刻(epoch 秒)。"""
        handle = _kernel32.OpenProcess(
            _PROCESS_QUERY_LIMITED_INFORMATION | _PROCESS_VM_READ, False, pid
        )
        if not handle:
            return None
        try:
            counters = _PROCESS_MEMORY_COUNTERS_EX()
            counters.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS_EX)
            if not _psapi.GetProcessMemoryInfo(
                handle, ctypes.byref(counters), counters.cb
            ):
                return None
            created = _FILETIME()
            exited = _FILETIME()
            kernel = _FILETIME()
            user = _FILETIME()
            if not _kernel32.GetProcessTimes(
                handle,
                ctypes.byref(created),
                ctypes.byref(exited),
                ctypes.byref(kernel),
                ctypes.byref(user),
            ):
                return None
            return {
                "private_mb": counters.PrivateUsage / (1024 * 1024),
                "ws_mb": counters.WorkingSetSize / (1024 * 1024),
                # 峰值工作集/峰值提交是**不可回落**的:暴涨持续 45s 就自己还回去了,
                # 3s 一次的轮询都可能错过当前值。峰值能证伪「它曾经涨过」。
                "peak_ws_mb": counters.PeakWorkingSetSize / (1024 * 1024),
                "peak_private_mb": counters.PeakPagefileUsage / (1024 * 1024),
                "created_at": _filetime_to_epoch(created),
            }
        finally:
            _kernel32.CloseHandle(handle)

else:  # pragma: no cover - 非 Windows 平台直接空实现

    def _snapshot() -> list[dict[str, Any]]:
        return []

    def _proc_stats(pid: int) -> dict[str, float] | None:
        return None

    def _cmdline(pid: int) -> str:
        return ""

    def _renderer_client_id(cmdline: str) -> int | None:
        return None

    def _proc_type(cmdline: str) -> str:
        return "unknown"

    def va_map(pid: int, top_n: int = 10) -> dict[str, Any]:
        """非 Windows 平台占位。"""
        return {"error": "unsupported platform"}


def _our_root_pids(procs: list[dict[str, Any]]) -> set[int]:
    """找出本应用宿主进程的 pid。

    **不可靠**，只作为辅助信号 —— 真正的归属判定在 sample_webview_processes
    里用 --user-data-dir 做（见那里的注释，之前就是这条兜底把 Windows 小组件、
    clash-verge 的 renderer 当成自己的了）。
    """
    return {p["pid"] for p in procs if p["exe"] == _HOST_EXE}


def _descendants(all_pids: list[dict[str, Any]], roots: set[int]) -> set[int]:
    """广度优先收集 roots 的所有后代 pid。"""
    children: dict[int, list[int]] = {}
    for p in all_pids:
        children.setdefault(p["ppid"], []).append(p["pid"])
    seen: set[int] = set()
    queue = list(roots)
    while queue:
        pid = queue.pop()
        for child in children.get(pid, ()):
            if child in seen or child in roots:
                continue
            seen.add(child)
            queue.append(child)
    return seen


def _webview_pids(all_procs: list[dict[str, Any]]) -> set[int]:
    """找出属于**本应用**的 WebView2 进程 pid。

    归属只用 --user-data-dir 匹配（它写着 identifier: com.frank.symbix），
    因为本机常时跑着多个 WebView2 应用，进程名和进程树都不可靠。
    进程树只作为**补充条件**：user-data-dir 对不上但确实是宿主后代的也算 ——
    用于 dev 模式下数据目录不同的情况，但不会把外部应用招进来。
    """
    roots = _our_root_pids(all_procs)
    tree = (_descendants(all_procs, roots) | roots) if roots else set()
    mine: set[int] = set()
    for p in all_procs:
        if p["exe"] != _WEBVIEW_EXE:
            continue
        cmdline = _cmdline(p["pid"])
        by_data_dir = _USER_DATA_TAG in cmdline
        if by_data_dir or p["pid"] in tree:
            mine.add(p["pid"])
    return mine


def sample_webview_processes(renderers_only: bool = False) -> list[dict[str, Any]]:
    """列出本应用 WebView2 进程的原生内存占用。

    Args:
        renderers_only: 只保留窗口渲染进程(带 --type=renderer 的)。
            内存归因到窗口时**必须**用它 —— 启动时 browser/gpu/utility/renderer
            创建时间挤在 0.3s 内,只靠时间会错配到 GPU 进程。
    Returns:
        每项 {pid, proc_type, private_mb, ws_mb, peak_ws_mb, peak_private_mb,
        created_at, renderer_id};取不到统计信息的进程被跳过。
    """
    if not sys.platform == "win32":
        return []
    all_procs = _snapshot()
    if not all_procs:
        return []
    mine = _webview_pids(all_procs)
    out: list[dict[str, Any]] = []
    for p in all_procs:
        if p["exe"] != _WEBVIEW_EXE or p["pid"] not in mine:
            continue
        stats = _proc_stats(p["pid"])
        if not stats:
            continue
        # 命令行解析稍贵,只在本应用的少量 WebView2 进程上做
        cmdline = _cmdline(p["pid"])
        renderer_id = _renderer_client_id(cmdline)
        if renderers_only and renderer_id is None:
            continue
        out.append(
            {
                "pid": p["pid"],
                "renderer_id": renderer_id,
                "proc_type": _proc_type(cmdline),
                **stats,
            }
        )
    out.sort(key=lambda x: x["created_at"])
    return out


def attribute_window(procs: list[dict[str, Any]], born_at: float) -> dict[str, Any] | None:
    """按创建时间把某个窗口的页面对齐到它的 renderer 进程。

    两级匹配:
    1. 精确:页面加载时刻落在进程创建后 5s 内 —— 正常路径,置信度 high;
    2. 退化:允许 10 分钟内的最近一个(窗口预热 / renderer 复用)—— confidence=low。
       只在前一级完全落空时才用,避免把邻居窗口认成自己。

    Args:
        procs: sample_webview_processes(renderers_only=True) 的结果
        born_at: 窗口页面的 performance.timeOrigin 对应的 epoch 秒
    Returns:
        该窗口的渲染进程(额外带 confidence 字段);对齐失败返回 None。
    """
    if not procs or born_at <= 0:
        return None
    # 页面的 timeOrigin 必然晚于承载它的 renderer 创建时间(进程先起,再加载页面)
    near = [
        p
        for p in procs
        if p.get("renderer_id") is not None
        and 0 <= born_at - p["created_at"] <= _BORN_TOLERANCE_S
    ]
    if near:
        # 5s 窗口内若有多个候选,取**最接近**的而不是最大的 —— 取最大会让
        # 同轮启动的邻居窗口互相冒充,日志里 native 数字就失去意义了。
        best = min(near, key=lambda p: born_at - p["created_at"])
        gap = born_at - best["created_at"]
        # 页面 timeOrigin 只比 renderer 创建晚 10~300ms;过大的 gap 说明
        # 真正那个进程已经不在了(窗口重载/进程被杀),只能算「猜中」
        return {**best, "confidence": "high" if gap <= 0.6 else "medium"}

    loose = [
        p
        for p in procs
        if p.get("renderer_id") is not None
        and 0 <= born_at - p["created_at"] <= _BORN_FALLBACK_S
    ]
    if loose:
        best = min(loose, key=lambda p: born_at - p["created_at"])
        return {**best, "confidence": "low"}
    return None


def total_private_mb() -> float:
    """本应用 WebView2 进程私有提交合计(MB)。"""
    return sum(p["private_mb"] for p in sample_webview_processes())


def now_epoch() -> float:
    return time.time()


# ---- 窗口 -> renderer pid 的归因缓存 ----
# born_at 是页面加载时刻,同一窗口每次采样都一样,天然适合当键。
# 为什么必须缓存:启动时多个 renderer 可能差不到 1s 创建,光看时间分不清
# 「哪个是桌宠窗、哪个是聊天窗」;但同一个窗口只要认对一次,后面就一直认它,
# 直到那个 pid 消失(窗口重载/进程被杀)。这样既消除了歧义,又比反复按时间
# 猜更稳 —— 之前的「同轮邻居互相冒充」就是这么来的。
_attributed: dict[float, int] = {}


def attribute_cached(
    procs: list[dict[str, Any]], born_at: float
) -> dict[str, Any] | None:
    """带缓存的归属:同一个 born_at 复用上次认定的 pid,但 pid 还活着才复用。

    Args:
        procs: sample_webview_processes(renderers_only=True) 的结果
        born_at: 窗口页面的 performance.timeOrigin(epoch 秒)
    Returns:
        同 attribute_window,额外可能带 cached=True
    """
    if not procs or born_at <= 0:
        return None
    key = round(born_at, 3)
    pid = _attributed.get(key)
    if pid is not None:
        for p in procs:
            if p["pid"] == pid:
                return {**p, "confidence": "cached", "cached": True}
        # pid 不在了(窗口重载/进程被杀)—— 缓存作废,重新对齐
        _attributed.pop(key, None)
    me = attribute_window(procs, born_at)
    if me is not None:
        _attributed[key] = me["pid"]
        # 窗口多了会无限涨;清掉最旧的(最多留 32 个,远超实际窗口数)
        if len(_attributed) > 32:
            for old in sorted(_attributed)[: len(_attributed) - 32]:
                _attributed.pop(old, None)
    return me

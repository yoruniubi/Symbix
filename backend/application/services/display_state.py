from __future__ import annotations

import ctypes
import threading
import uuid
from collections.abc import Callable
from typing import Any

# 显示器电源状态:off=已关闭 dimmed=变暗 on=正常
DisplayState = str

GUID_CONSOLE_DISPLAY_STATE = "6FE69556-704A-47A0-8F24-C28D936FDA47"  # 0=off 1=on 2=dimmed
GUID_MONITOR_POWER_ON = "02731015-4510-4A26-8BC6-4F7D5C0F9C9A"  # 0=off 1=on

_state_lock = threading.Lock()
_state: DisplayState = "on"
_watcher: "_DisplayWatcher | None" = None


def get_display_state() -> DisplayState:
    """返回当前显示器状态('on' | 'off' | 'dimmed')。"""
    with _state_lock:
        return _state


def _set_display_state(state: DisplayState) -> None:
    global _state
    with _state_lock:
        _state = state


def state_from_setting(guid: str, value: int) -> DisplayState | None:
    """把电源广播的 (GUID, 值) 映射为显示状态;不认识的 GUID 返回 None。

    Args:
        guid: 广播携带的电源设置 GUID(大写规范形式)
        value: POWERBROADCAST_SETTING.Data 的第一个字节

    Returns:
        'on' | 'off' | 'dimmed',未知 GUID 返回 None
    """
    if guid == GUID_CONSOLE_DISPLAY_STATE:
        return {0: "off", 1: "on", 2: "dimmed"}.get(value, "on")
    if guid == GUID_MONITOR_POWER_ON:
        return "on" if value else "off"
    return None


class _DisplayWatcher:
    """message-only 窗口 + 电源通知,独立守护线程运行消息泵。"""

    def __init__(self, on_change: Callable[[DisplayState], None]) -> None:
        self._on_change = on_change
        self._thread: threading.Thread | None = None
        self._hwnd: int = 0
        self._handles: list[Any] = []
        self._ready = threading.Event()

    def start(self) -> bool:
        """启动监听线程;非 Windows 或初始化失败返回 False。"""
        if self._thread is not None:
            return True
        try:
            import ctypes.wintypes as wintypes
        except (ImportError, ValueError):
            return False
        self._wintypes = wintypes
        self._thread = threading.Thread(target=self._run, name="display-state", daemon=True)
        self._thread.start()
        return self._ready.wait(timeout=5.0) and self._hwnd != 0

    def stop(self) -> None:
        """请求退出消息泵(线程安全,可重复调用)。"""
        hwnd, thread = self._hwnd, self._thread
        if hwnd and thread is not None:
            WM_CLOSE = 0x0010
            ctypes.windll.user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            thread.join(timeout=3.0)
        self._thread = None
        self._hwnd = 0

    # ---- 内部:以下均在监听线程执行 ----

    def _run(self) -> None:
        wt = self._wintypes
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        WNDPROC = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t, wt.HWND, ctypes.c_uint, wt.WPARAM, wt.LPARAM
        )
        self._wndproc_ref = WNDPROC(self._wndproc)  # 防 GC

        # x64 下必须显式声明参数类型:HWND_MESSAGE(-3)作为父窗口、大指针
        # lParam 等都依赖正确的位数转换,否则建窗失败/回调抛 OverflowError
        kernel32.GetModuleHandleW.restype = wt.HMODULE
        kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
        user32.RegisterClassW.restype = wt.ATOM
        user32.RegisterClassW.argtypes = [ctypes.c_void_p]
        user32.CreateWindowExW.restype = wt.HWND
        user32.CreateWindowExW.argtypes = [
            wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wt.HWND, ctypes.c_void_p, wt.HINSTANCE, ctypes.c_void_p,
        ]
        user32.DefWindowProcW.restype = ctypes.c_ssize_t
        user32.DefWindowProcW.argtypes = [wt.HWND, ctypes.c_uint, wt.WPARAM, wt.LPARAM]
        user32.DestroyWindow.restype = wt.BOOL
        user32.DestroyWindow.argtypes = [wt.HWND]
        user32.PostQuitMessage.restype = None
        user32.PostQuitMessage.argtypes = [ctypes.c_int]
        user32.GetMessageW.restype = ctypes.c_int
        user32.GetMessageW.argtypes = [ctypes.c_void_p, wt.HWND, ctypes.c_uint, ctypes.c_uint]
        user32.TranslateMessage.argtypes = [ctypes.c_void_p]
        user32.DispatchMessageW.argtypes = [ctypes.c_void_p]
        user32.UnregisterClassW.restype = wt.ATOM
        user32.UnregisterClassW.argtypes = [wt.LPCWSTR, wt.HINSTANCE]
        user32.RegisterPowerSettingNotification.restype = ctypes.c_void_p
        user32.RegisterPowerSettingNotification.argtypes = [wt.HWND, ctypes.c_void_p, wt.DWORD]
        user32.UnregisterPowerSettingNotification.restype = wt.BOOL
        user32.UnregisterPowerSettingNotification.argtypes = [ctypes.c_void_p]

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [
                ("style", ctypes.c_uint),
                ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wt.HINSTANCE),
                ("hIcon", wt.HICON),
                ("hCursor", ctypes.c_void_p),
                ("hbrBackground", wt.HBRUSH),
                ("lpszMenuName", wt.LPCWSTR),
                ("lpszClassName", wt.LPCWSTR),
            ]

        class MSG(ctypes.Structure):
            _fields_ = [
                ("hwnd", wt.HWND),
                ("message", ctypes.c_uint),
                ("wParam", wt.WPARAM),
                ("lParam", wt.LPARAM),
                ("time", wt.DWORD),
                ("pt", wt.POINT),
            ]

        cls_name = "SymbixDisplayStateWnd"
        wc = WNDCLASSW()
        wc.style = 0
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = kernel32.GetModuleHandleW(None)
        wc.lpszClassName = cls_name
        if not user32.RegisterClassW(ctypes.byref(wc)):
            self._ready.set()
            return

        # 不可见的顶层窗口:WM_POWERBROADCAST 只投递给顶层窗口,
        # message-only 窗口收不到广播;不调用 ShowWindow 则无任务栏项、不抢焦点
        WS_POPUP = 0x80000000
        self._hwnd = user32.CreateWindowExW(
            0, cls_name, cls_name, WS_POPUP, 0, 0, 0, 0,
            None, None, wc.hInstance, None,
        )
        if not self._hwnd:
            self._ready.set()
            return

        # 订阅两类电源通知(任一失败不致命,另一类仍可用)
        for guid_str in (GUID_CONSOLE_DISPLAY_STATE, GUID_MONITOR_POWER_ON):
            guid_bytes = uuid.UUID(guid_str).bytes_le
            handle = user32.RegisterPowerSettingNotification(
                self._hwnd, guid_bytes, 0  # DEVICE_NOTIFY_WINDOW_HANDLE
            )
            if handle:
                self._handles.append(handle)

        self._ready.set()

        msg = MSG()
        # GetMessageW 返回 0 = WM_QUIT,-1 = 错误
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        for handle in self._handles:
            user32.UnregisterPowerSettingNotification(handle)
        self._handles.clear()
        user32.DestroyWindow(self._hwnd)
        user32.UnregisterClassW(cls_name, wc.hInstance)
        self._hwnd = 0

    def _wndproc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        """窗口过程:处理电源广播与关闭消息,其余交回 DefWindowProc。"""
        WM_POWERBROADCAST = 0x0218
        PBT_POWERSETTINGCHANGE = 0x8013
        WM_CLOSE = 0x0010
        WM_DESTROY = 0x0002
        if msg == WM_POWERBROADCAST and wparam == PBT_POWERSETTINGCHANGE:
            state = self._parse_setting(lparam)
            if state is not None:
                _set_display_state(state)
                try:
                    self._on_change(state)
                except Exception:
                    pass
            return 1  # 已处理(应用程序应返回 TRUE)
        if msg == WM_CLOSE:
            ctypes.windll.user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            ctypes.windll.user32.PostQuitMessage(0)
            return 0
        return ctypes.windll.user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _parse_setting(self, lparam: int) -> DisplayState | None:
        """从 LPARAM(POWERBROADCAST_SETTING*)解析出显示状态。"""
        wt = self._wintypes

        class POWERBROADCAST_SETTING(ctypes.Structure):
            _fields_ = [
                ("PowerSetting", ctypes.c_ubyte * 16),
                ("DataLength", wt.DWORD),
                ("Data", ctypes.c_ubyte * 1),
            ]

        try:
            setting = ctypes.cast(lparam, ctypes.POINTER(POWERBROADCAST_SETTING)).contents
            raw = bytes(setting.PowerSetting)
            guid = str(uuid.UUID(bytes_le=raw)).upper()
            value = setting.Data[0] if setting.DataLength >= 1 else 1
        except Exception:
            return None
        return state_from_setting(guid, value)


def start_display_watcher(publish: Callable[[DisplayState], None] | None = None) -> bool:
    """启动显示器状态监听。

    Args:
        publish: 状态变化回调(在监听线程调用),入参为新状态;
                 通常由调用方包一层 call_soon_threadsafe 再发 SSE。

    Returns:
        是否成功启动(非 Windows / 初始化失败为 False)
    """
    global _watcher
    if _watcher is not None:
        return True

    def _handle_change(state: DisplayState) -> None:
        if publish is not None:
            publish(state)

    watcher = _DisplayWatcher(_handle_change)
    if not watcher.start():
        return False
    _watcher = watcher
    print(f"[display] watcher started (state={get_display_state()})")
    return True


def stop_display_watcher() -> None:
    """停止监听线程(应用退出时调用)。"""
    global _watcher
    if _watcher is not None:
        _watcher.stop()
        _watcher = None
        print("[display] watcher stopped")

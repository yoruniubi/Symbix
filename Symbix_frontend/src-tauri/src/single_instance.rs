//! 单实例保护:同一用户会话下只允许跑一个 Symbix。
//!
//! 背景:桌宠没有标题栏,用户从开始菜单/桌面快捷方式/安装器「立即运行」多次点开
//! 时看不到「已经在跑了」,结果叠出好几个桌宠、好几个托盘图标、好几组 WebView2
//! 进程(每组 ~50MB renderer)。后端因为有端口探测(`backend::choose_port`)会
//! 被第二个实例「接管」而不重复拉起,所以后端没炸,炸的是前端这份窗口。
//!
//! 做法是 Windows 两个内核对象,不引第三方依赖:
//! - **命名 Mutex** 判「是否已有实例」:`CreateMutexW` 后看 `GetLastError` 是不是
//!   `ERROR_ALREADY_EXISTS`。互斥体随进程退出由系统自动释放(不带
//!   `WAIT_ABANDONED` 也安全),不会像锁文件那样留下僵尸锁。
//! - **命名事件**唤「已有实例把窗口露出来」:第二个实例 `SetEvent` 后立刻退出,
//!   第一个实例有个后台线程在 `WaitForSingleObject`,收到就把桌宠显出来并抬到前面。
//
//! 非 Windows 平台(开发机 mac/linux)直接放行 —— Tauri 只在桌面端跑,且那边
//! 双击不会像 Windows 那样频繁误触,不值得为它引 zbus/D-Bus。

/// 互斥体名。带 `Local\` 前缀 = 只在当前登录会话内生效,
/// 这样同一台机器的不同用户各开一个互不打扰(和 Windows 多数桌面应用一致)。
#[cfg(target_os = "windows")]
const MUTEX_NAME: &str = "Local\\com.frank.symbix.single-instance";

/// 唤起事件名。`Local\` 与上面保持一致。
#[cfg(target_os = "windows")]
const SHOW_EVENT_NAME: &str = "Local\\com.frank.symbix.show-pet";

/// 单实例判定的结果。
pub enum Guard {
    /// 当前进程是唯一实例,继续正常启动
    Primary,
    /// 已有实例在跑,本进程应当立刻退出(且已通知对方显示窗口)
    Secondary,
}

/// 尝试取得单实例所有权。
///
/// **不返回互斥体句柄是故意的**:`HANDLE` 是 `Copy` 且没有 `Drop` impl,不调
/// `CloseHandle` 就永远不会被关。我们不关它 → 互斥体活到进程退出,由系统回收。
/// 反过来,如果有人在这里补一个 `CloseHandle`,保护会当场失效(下一个实例
/// 会以为自己是第一个)。
///
/// 判定为「已有实例」时会等很短时间再确认一次:应用内更新的 `relaunch()` 是
/// 「先启动新进程、旧进程随后退出」的顺序,新进程若抢在旧进程释放互斥体之前
/// 判重就会把自己当第二个而退出 —— 表现是「更新完应用打不开」。旧进程一退出
/// 互斥体就被系统回收,重试几百毫秒即可接管。
#[cfg(target_os = "windows")]
pub fn acquire() -> Guard {
    use windows::core::HSTRING;
    use windows::Win32::Foundation::{CloseHandle, GetLastError, ERROR_ALREADY_EXISTS};
    use windows::Win32::System::Threading::CreateMutexW;

    /// 重试窗口:覆盖 `relaunch()` 场景下新旧进程的重叠期。3 轮 × 120ms ≈ 360ms,
    /// 真实重复双击时的唤起延迟用户感知不到。
    const REAP_RETRIES: u32 = 3;
    const REAP_INTERVAL: std::time::Duration = std::time::Duration::from_millis(120);

    let name = HSTRING::from(MUTEX_NAME);
    for attempt in 0..REAP_RETRIES {
        // bInitialOwner=false:只要「存在」这个语义,不需要真的持有所有权
        let handle = unsafe { CreateMutexW(None, false, &name) };
        let handle = match handle {
            Ok(h) if !h.is_invalid() => h,
            // 拿不到互斥体(极端情况:权限/资源不足):宁可按主实例继续跑,
            // 也不要因为保护机制失败让用户完全打不开应用
            _ => return Guard::Primary,
        };

        let already = unsafe { GetLastError() } == ERROR_ALREADY_EXISTS;
        if !already {
            // 故意不 CloseHandle:句柄随进程存活,见函数注释
            return Guard::Primary;
        }

        // 指向的是对方创建的同一个互斥体,自己这份用不上,先关掉
        unsafe {
            let _ = CloseHandle(handle);
        }

        // 不是最后一轮就等一下再看:对方可能正在退出(relaunch)
        if attempt + 1 < REAP_RETRIES {
            std::thread::sleep(REAP_INTERVAL);
        }
    }

    // 确认对方一直活着:戳一下让它显示窗口,然后本进程退出
    signal_show();
    Guard::Secondary
}

/// 通知已在跑的实例把桌宠显示出来。
///
/// 事件由主实例在 `setup` 里创建,存在一个很短的时间窗口:主实例刚开始启动、
/// 还没来得及建事件时,第二个实例就可能走到这里。此时 `OpenEventW` 会失败,
/// 若直接退出就变成「点了快捷方式没任何反应」。所以重试一小会儿:
/// 主实例建完事件后就能收到。
#[cfg(target_os = "windows")]
fn signal_show() {
    use windows::core::HSTRING;
    use windows::Win32::Foundation::CloseHandle;
    use windows::Win32::System::Threading::{OpenEventW, SetEvent, EVENT_MODIFY_STATE};

    const TRIES: u32 = 10;
    const RETRY_DELAY: std::time::Duration = std::time::Duration::from_millis(100);

    let name = HSTRING::from(SHOW_EVENT_NAME);
    for attempt in 0..TRIES {
        // 只打开、不创建:事件归主实例所有,我们只负责戳它一下
        if let Ok(ev) = unsafe { OpenEventW(EVENT_MODIFY_STATE, false, &name) } {
            unsafe {
                let _ = SetEvent(ev);
                let _ = CloseHandle(ev);
            }
            return;
        }
        // 最后一次失败就不再等了,反正本进程马上退出
        if attempt + 1 < TRIES {
            std::thread::sleep(RETRY_DELAY);
        }
    }
    eprintln!("[single-instance] 未能唤起已有窗口(对方可能还在启动),本次启动直接退出");
}

/// 起一个后台线程等「第二个实例的唤起请求」,收到就把桌宠显示并置前。
///
/// `show` 在后台线程里执行,内部只调 Tauri 的窗口 API(线程安全),
/// 不碰任何 `!Send` 的裸指针。
#[cfg(target_os = "windows")]
pub fn spawn_show_listener<F>(show: F)
where
    F: Fn() + Send + 'static,
{
    use core::ffi::c_void;
    use windows::core::HSTRING;
    use windows::Win32::Foundation::{CloseHandle, HANDLE, WAIT_OBJECT_0};
    use windows::Win32::System::Threading::{CreateEventW, WaitForSingleObject, INFINITE};

    // 事件必须在起线程之前建好:否则第二个实例可能在窗口期里 SetEvent 失败。
    let name = HSTRING::from(SHOW_EVENT_NAME);
    let event = unsafe { CreateEventW(None, false, false, &name) }.ok();
    let event = match event {
        Some(h) if !h.is_invalid() => h,
        _ => {
            eprintln!("[single-instance] 唤起事件创建失败,第二个实例将只会静默退出");
            return;
        }
    };

    // HANDLE 内部是裸指针,不是 Send,不能直接进线程;只把地址以 isize 带进去
    // 再还原(与 pet_zorder 同一手法)。句柄由本进程持有,线程活多久它就有效多久。
    let raw = event.0 as isize;
    let spawned = std::thread::Builder::new()
        .name("single-instance-listen".into())
        .spawn(move || {
            let event = HANDLE(raw as *mut c_void);
            // 自动重置事件:每次 SetEvent 唤醒一次,处理完再等下一下
            loop {
                let r = unsafe { WaitForSingleObject(event, INFINITE) };
                if r != WAIT_OBJECT_0 {
                    // 句柄失效等异常:退出线程,不影响主流程
                    break;
                }
                show();
            }
            unsafe {
                let _ = CloseHandle(event);
            }
        });

    if let Err(e) = spawned {
        eprintln!("[single-instance] 监听线程启动失败: {e}");
    }
}

// ---------------- 非 Windows:开发机直接放行 ----------------

#[cfg(not(target_os = "windows"))]
pub fn acquire() -> Guard {
    Guard::Primary
}

#[cfg(not(target_os = "windows"))]
pub fn spawn_show_listener<F>(_show: F)
where
    F: Fn() + Send + 'static,
{
}

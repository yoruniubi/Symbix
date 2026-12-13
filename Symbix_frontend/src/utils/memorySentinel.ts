/**
 * 内存哨兵。
 *
 * 实测:应用长时间运行后,WebView2 的 renderer 私有内存能涨到 6 GB 级
 * (两个窗口各 6.3 GB,pagefile 被顶到 11.5 GB)。Chromium 侧没有可以硬性限制
 * JS heap 的开关,所以只能自己看着:
 *
 * 1. 定期采样(heap / DOM 节点数 / 消息条数),每 5 分钟报一条到后端日志 ——
 *    下次出问题就有增长曲线可看,能定位到是哪个窗口在涨;
 * 2. 越过警戒线就提示用户,越过硬线就在安全时机自动重载当前 webview。
 *
 * 自动重载是安全的:会话正文已经双写(localStorage + 后端 Markdown 存档),
 * 重载只会丢掉还没落盘的流式片段,所以 `canReload()` 为 false(正在对话)时绝不动手。
 */

/** 前端一条采样。 */
export interface MemorySample {
  window: string
  heapMB: number
  /** 存活的 Blob URL 数。JS 堆不涨但 renderer 私有内存涨时，这里会涨。 */
  blobs: number
  nodes: number
  messages: number
  uptimeMin: number
  /** 附加标签(如 fallback=1),原样进日志;空串表示无 */
  tags: string
  /** 该窗口 renderer 的原生私有内存(MB);0/undefined 表示这次没采到或没启用原生采样 */
  nativeMB?: number
}

/**
 * 原生内存(MB)。从后端拿 —— JS 读不到自己进程的私有提交。
 *
 * 这是整个哨兵的关键：`performance.memory` 永远停在几十 MB，真正涨到 GB 级的是
 * renderer 的**原生私有提交**。按 JS 堆设 1200/2500MB 的阈值等于永不触发。
 */
async function fetchNativeMB(url: string, bornAt: number): Promise<number> {
  try {
    // 用 GET 而不是复用 POST 上报：上报有 5 分钟频控（按 window 键去重），
    // 探针若走同一条路会把真正的采样挤掉，日志里就只剩 heap=0 的探针行。
    const res = await fetch(`${url}?born_at=${bornAt}`)
    if (!res.ok) return 0
    const data = (await res.json()) as { native_mb?: number }
    return typeof data.native_mb === 'number' ? data.native_mb : 0
  } catch {
    // 后端没起来 / 端口未知时静默：诊断不能反过来制造噪音
    return 0
  }
}

/** 哨兵最近一次采到的本窗口原生内存(MB)。调试用(控制台读) */
export const nativeMBState = { value: 0 }

export interface MemorySentinelOptions {
  /** 窗口标识,进日志用 */
  window: string
  /** 当前消息条数(可选,用于判断是否和 DOM 一起涨) */
  messages?: () => number
  /** 软提示阈值(MB),默认 1200 */
  warnMB?: number
  /** 硬线阈值(MB),默认 2500 */
  hardMB?: number
  /** 越软线时回调(有 10 分钟冷却) */
  onWarn?: (sample: MemorySample) => void
  /** 越硬线时回调(有 2 分钟冷却) */
  onHard?: (sample: MemorySample) => void
  /** 返回 false 时绝不自动重载 —— 正在流式对话时必须为 false */
  canReload?: () => boolean
  /** 越硬线后是否自动重载,默认 true */
  autoReload?: boolean
  /** 采样周期(ms),默认 30s;测试时注入小值 */
  intervalMs?: number
  /** 上报周期(ms),默认 5min;<= 0 表示不上报 */
  reportMs?: number
  /** 重载前的等待(ms),默认 1500;给提示留出显示时间 */
  reloadDelayMs?: number
  /** 采样上报地址;留空则不上报(测试与独立窗口用) */
  reportUrl?: string
  /** 每次采样时追加的标签(如 rAF 兜底状态),原样进日志 */
  tags?: () => string
  /** 从后端取本窗口原生内存(MB)的地址;留空则不看原生内存 */
  nativeUrl?: string
  /** 后端内存暴涨探测端点(返回最近的 spike id);留空则不上报证据 */
  spikeUrl?: string
  /** 把本窗口的渲染遥测补进证据文件的地址 */
  spikeTraceUrl?: string
  /** 取最近一段渲染遥测(由页面提供,哨兵不认识 Pixi) */
  getRenderTrace?: () => Record<string, unknown>
  /** 遥测已成功上报后的清理回调 */
  clearRenderTrace?: () => void
}

const SAMPLE_MS = 30_000
const REPORT_MS = 5 * 60_000
const WARN_COOLDOWN_MS = 10 * 60_000
const HARD_COOLDOWN_MS = 2 * 60_000
/** 原生内存软线/硬线(MB)。WC 的自主预算约 1.5GB,过 1GB 就该回收了 */
const NATIVE_WARN_MB = 900
const NATIVE_HARD_MB = 1500

/** 采一次样。`performance.memory` 只有 Chromium 有,拿不到就退化成 0。 */
/**
 * 活着的 Blob URL 计数。
 *
 * renderer 私有内存涨、但 `performance.memory.usedJSHeapSize` 纹丝不动，
 * 说明漏的东西在 C++ 侧 —— Blob（图片/SVG/音频字节）正是这一类：
 * JS 里只留一个短字符串 URL，实际字节由浏览器进程持有，JS 堆看不见。
 * 所以这个数字比堆大小更能反映「有没有漏 Blob」。
 *
 * 包装 createObjectURL / revokeObjectURL 是唯一的观测手段（浏览器不暴露
 * 已注册 Blob 列表）。标记直接打在 URL 构造器自身上，而不是 window 上：
 * 只要换成另一个 URL 窗口（测试替身、同进程另一个 realm），就会自动重新包装。
 */
const BLOB_PROBE = '__symbixBlobProbeInstalled'
/** 当前存活的 Blob URL。只放活着的：重复 revoke 查不到就忽略，不会减穿也不会无限涨。 */
const liveBlobUrls = new Set<string>()

function installBlobProbe(): void {
  try {
    const hook = URL as unknown as Record<string, unknown>
    if (hook[BLOB_PROBE]) return
    const origCreate = URL.createObjectURL.bind(URL)
    const origRevoke = URL.revokeObjectURL.bind(URL)
    URL.createObjectURL = ((obj: Blob | MediaSource) => {
      const url = origCreate(obj)
      liveBlobUrls.add(url)
      return url
    }) as typeof URL.createObjectURL
    URL.revokeObjectURL = ((url: string) => {
      // 只减真的还活着的；重复 revoke 同一个 URL 不会把计数减穿
      liveBlobUrls.delete(url)
      origRevoke(url)
    }) as typeof URL.revokeObjectURL
    hook[BLOB_PROBE] = true
  } catch {
    /* 非浏览器环境 / 不允许改写 URL 时静默：观测功能不能反过来弄坏应用 */
  }
}

export function sampleMemory(windowName: string, messages: number = 0, tags: string = ''): MemorySample {
  const perf = performance as Performance & {
    memory?: { usedJSHeapSize: number }
  }
  const heap = perf.memory?.usedJSHeapSize
  installBlobProbe()
  let nodes = 0
  try {
    nodes = document.getElementsByTagName('*').length
  } catch {
    // 非浏览器环境(单测)没有 document —— 采样本身不该抛
  }
  return {
    window: windowName,
    heapMB: heap ? heap / (1024 * 1024) : 0,
    blobs: liveBlobUrls.size,
    nodes,
    messages,
    uptimeMin: Math.round(performance.now() / 60_000),
    tags,
  }
}

/**
 * 启动哨兵。返回停止函数(组件卸载或窗口关闭时调用)。
 *
 * Args:
 *   opts: 见 MemorySentinelOptions
 * Returns:
 *   () => void —— 停止采样
 */
export function startMemorySentinel(opts: MemorySentinelOptions): () => void {
  const {
    window: windowName,
    messages,
    warnMB = 1200,
    hardMB = 2500,
    onWarn,
    onHard,
    canReload = () => true,
    autoReload = true,
    intervalMs = SAMPLE_MS,
    reportMs = REPORT_MS,
    reloadDelayMs = 1500,
    reportUrl = '',
    tags,
    nativeUrl = '',
    spikeUrl = '',
    spikeTraceUrl = '',
    getRenderTrace,
    clearRenderTrace,
  } = opts

  let lastWarn = 0
  let lastHard = 0
  let lastReport = 0
  let warnedHeap = 0
  let warnedNative = 0
  /** 已经上报过遥测的 spike id:同一场暴涨只补一次 */
  let reportedSpike = ''
  // 重入保护:tick 现在要等一次本机 HTTP 往返,若慢于采样间隔会叠着跑
  let running = false
  // 本窗口页面加载的绝对时刻:原生内存归因靠它跟 renderer 进程创建时间对齐
  const bornAt = performance.timeOrigin / 1000

  // 一开始就装，别等到第一次采样——否则启动到首次 tick 之间建的 Blob 会漏计
  installBlobProbe()

  const tick = async () => {
    if (running) return
    running = true
    try {
      await sampleOnce()
    } finally {
      running = false
    }
  }

  const sampleOnce = async () => {
    const s = sampleMemory(windowName, messages ? messages() : 0, tags ? tags() : '')
    const now = Date.now()

    // heap 拿不到时(0)只能靠上报的曲线看 DOM 节点增长,不做阈值判断
    if (s.heapMB > 0 && s.heapMB > hardMB && now - lastHard > HARD_COOLDOWN_MS) {
      lastHard = now
      onHard?.(s)
      if (autoReload && canReload()) {
        // 数据已双写,重载是安全的;给回调留出弹提示的时间
        window.setTimeout(() => window.location.reload(), reloadDelayMs)
        return
      }
    } else if (s.heapMB > 0 && s.heapMB > warnMB && now - lastWarn > WARN_COOLDOWN_MS) {
      // 只在明显继续增长时才重复提醒,避免每次都弹
      if (s.heapMB > warnedHeap * 1.25) {
        warnedHeap = s.heapMB
        lastWarn = now
        onWarn?.(s)
      }
    }

    if (reportUrl && reportMs > 0 && now - lastReport > reportMs) {
      lastReport = now
      void reportSample(reportUrl, s, bornAt)
    }

    // —— 原生内存兜底 ——
    // 这一段才是真正防「吃穿 8GB」的那个。JS 堆几十年也到不了阈值，
    // 而 renderer 的私有提交会。重不重载只看这里的数字。
    if (nativeUrl) {
      const nativeMB = await fetchNativeMB(nativeUrl, bornAt)
      if (nativeMB > 0) {
        nativeMBState.value = nativeMB
        const isHard = nativeMB > NATIVE_HARD_MB
        const isWarn = nativeMB > NATIVE_WARN_MB
        if (isHard && now - lastHard > HARD_COOLDOWN_MS) {
          lastHard = now
          onHard?.({ ...s, nativeMB })
          if (autoReload && canReload()) {
            // 原生内存不会因为“等一会”而回落；这里必须真动手
            window.setTimeout(() => window.location.reload(), reloadDelayMs)
            return
          }
        } else if (isWarn && now - lastWarn > WARN_COOLDOWN_MS) {
          // 同上，只在明显继续涨时才再提醒
          if (nativeMB > warnedNative * 1.25) {
            warnedNative = nativeMB
            lastWarn = now
            onWarn?.({ ...s, nativeMB })
          }
        }
      }
    }

    // —— 暴涨现场补录 ——
    // 后端 1s 采样器负责落盘进程级证据,但「为什么涨」只有页面自己知道。
    // 暴涨会自己回落且只持续几十秒,所以不能等越线才采:遥测一直在采,
    // 这里只是把后端判定为暴涨的那段时间补进去。
    await reportSpikeTrace()
  }

  /** 把渲染遥测补进后端刚记下的那场暴涨。 */
  const reportSpikeTrace = async () => {
    if (!spikeUrl || !spikeTraceUrl || !getRenderTrace) return
    const spike = await fetchSpike(spikeUrl)
    if (!spike || spike === reportedSpike) return
    reportedSpike = spike
    try {
      await fetch(spikeTraceUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          spike_id: spike,
          trace: { window: windowName, born_at: bornAt, ...getRenderTrace() },
        }),
      })
      clearRenderTrace?.()
    } catch {
      // 证据补录失败不能影响哨兵本身
    }
  }

  tick()
  const timer = window.setInterval(() => { void tick() }, intervalMs)
  return () => window.clearInterval(timer)
}

/** 取后端最近一次内存暴涨的 id;没有则返回空串。
 *
 * 走 GET 且失败静默:探测不能反过来制造噪音。
 */
async function fetchSpike(url: string): Promise<string> {
  try {
    const res = await fetch(url)
    if (!res.ok) return ''
    const data = (await res.json()) as { spike?: { id?: string } | null }
    return data.spike?.id || ''
  } catch {
    return ''
  }
}

/** 上报一条采样到后端日志。失败静默 —— 诊断功能不能反过来制造噪音。 */
async function reportSample(url: string, s: MemorySample, bornAt: number): Promise<void> {
  try {
    await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        window: s.window,
        heap_mb: Math.round(s.heapMB),
        blobs: s.blobs,
        nodes: s.nodes,
        messages: s.messages,
        uptime_min: s.uptimeMin,
        tags: s.tags,
        born_at: bornAt,
      }),
    })
  } catch {
    /* 后端没起来 / 端口未知时静默 */
  }
}

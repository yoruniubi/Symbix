import { Ticker } from 'pixi.js'

export interface TickerResilienceOptions {
  /** 多久没推进就判定 rAF 停摆(ms)。默认 400,约 24 帧 */
  stallMs?: number
  /** 兜底逻辑推进间隔(ms)。默认 1000/60,动画时间轴按此频率推进 */
  fallbackMs?: number
  /** 检查间隔(ms)。默认 500,只看是否停摆,不需要太频繁 */
  probeMs?: number
  /** 兜底期间首次真实渲染的间隔(ms)。默认 250 */
  renderGapStartMs?: number
  /** 兜底期间真实渲染的最大间隔(ms)。默认 8000 */
  renderGapMaxMs?: number
}

export interface TickerResilienceHandle {
  /** 是否正处于「手动驱动」状态(便于排查/测试) */
  readonly isFallback: () => boolean
  /** 当前渲染退避间隔(ms);不在兜底时为 0。进日志采样用 */
  readonly currentRenderGap: () => number
  /** 熄屏等场景整体暂停:停探测、退兜底,不再驱动任何帧(配合 app.ticker.stop) */
  suspend: () => void
  /** 从暂停恢复:重置基准并重启探测 */
  resume: () => void
  /** 解绑监听与定时器 */
  stop: () => void
}

/**
 * 给 ticker 装上 rAF 停摆兜底。
 *
 * 背景:窗口被遮挡时 WebView2 停止投递 rAF(document.hidden 仍是 false),
 * Pixi ticker 停摆;更糟的是某些情况下遮挡结束后 rAF 也不恢复,动画一直
 * 冻结到用户拖动窗口为止。
 *
 * 历史教训(2026-11-30 内存爆炸的根因):旧版兜底检测到停摆后用 setInterval
 * 以 60Hz 调 ticker.update() —— 那等于对被遮挡的透明窗口做全速 WebGL 渲染,
 * Chromium 每帧堆一张无人消费的原生合成表面(实测 ~0.5MB/帧 → 34MB/s),
 * 47 分钟就把 renderer 撑到 4GB OOM;且 AnimatedSprite 挂在 Ticker.shared 上,
 * 旧版根本没推它,渲染出来的永远是同一帧静止画面。
 *
 * 现在的策略:
 * 1. 动画时间轴照常推进 —— 每帧推 Ticker.shared(纯 JS,零渲染成本),
 *    动画状态始终是新的;
 * 2. 真实渲染指数退避(250ms 起步,每次翻倍,封顶 8s)—— 保留「踢醒合成器、
 *    让 rAF 恢复自愈」和「低频刷新画面」两个职责,但遮挡期间的渲染开销
 *    从 34MB/s 降到 ~0.07MB/s;
 * 3. 自然帧一回来就交还浏览器,退避同步重置。
 *
 * Args:
 *   ticker: Pixi 的 ticker(`app.ticker`)
 *   options: 阈值配置,一般不用改
 *
 * Returns:
 *   TickerResilienceHandle: 可用于查询状态与解绑
 */
export function installTickerResilience(
  ticker: Ticker,
  options: TickerResilienceOptions = {},
): TickerResilienceHandle {
  const stallMs = options.stallMs ?? 400
  const fallbackMs = options.fallbackMs ?? 1000 / 60
  const probeMs = options.probeMs ?? 500
  const renderGapStartMs = options.renderGapStartMs ?? 250
  const renderGapMaxMs = options.renderGapMaxMs ?? 8000

  let lastProgress = performance.now()
  /** 当前这一帧是不是我们自己手动驱动的 */
  let drivenByUs = false
  let fallback = false
  let disposed = false
  /** 熄屏暂停中:探测与兜底全部停用,渲染循环由外部(app.ticker.stop)负责 */
  let suspended = false
  /** 距上次真实渲染的时间与当前退避间隔(ms) */
  let lastRender = 0
  let renderGap = renderGapStartMs
  let probeTimer: ReturnType<typeof setInterval> | null = null

  const onTick = () => {
    if (suspended) return
    // 自然帧回来了 → 退出兜底,还给 rAF
    if (fallback && !drivenByUs) {
      fallback = false
      renderGap = renderGapStartMs
      stopDrive()
      console.info('[pet] rAF 已恢复,交回浏览器驱动')
    }
    lastProgress = performance.now()
    drivenByUs = false
  }

  let driveTimer: ReturnType<typeof setInterval> | null = null

  function startDrive() {
    if (driveTimer !== null) return
    renderGap = renderGapStartMs
    lastRender = performance.now()
    // 注:用 setInterval 而非 rAF。遮挡只停 rAF 不停定时器(document.hidden
    // 仍为 false,不触发后台节流),所以这个定时器在遮挡期间照常跑。
    driveTimer = setInterval(() => {
      if (disposed) return
      const now = performance.now()
      // 动画时间轴全速推进(纯 JS):AnimatedSprite 挂在 Ticker.shared 上,
      // 不推它的话兜底期间帧都不走,渲染出来永远是同一帧
      if (ticker !== Ticker.shared) Ticker.shared.update(now)
      // 真实渲染指数退避:遮挡中的透明窗每帧渲染都会堆一张无人消费的
      // 原生合成表面,渲染只保留「踢醒合成器」和「低频刷新」两个职责
      if (now - lastRender >= renderGap) {
        lastRender = now
        renderGap = Math.min(renderGap * 2, renderGapMaxMs)
        drivenByUs = true
        ticker.update(now)
      }
    }, fallbackMs)
  }

  function stopDrive() {
    if (driveTimer !== null) {
      clearInterval(driveTimer)
      driveTimer = null
    }
  }

  ticker.add(onTick)

  // 窗口从最小化/隐藏恢复时重置基准,避免刚恢复就被判定成停摆而抖一下;
  // 若此刻正在兜底,立即补一帧并重置退避 —— 用户大概率正看着窗口,
  // 别让宠物僵到下一个退避点才动
  const onVisibility = () => {
    if (suspended) return
    if (!document.hidden) {
      lastProgress = performance.now()
      if (fallback && driveTimer !== null) {
        renderGap = renderGapStartMs
        lastRender = performance.now()
        drivenByUs = true
        ticker.update(performance.now())
      }
    }
  }
  document.addEventListener('visibilitychange', onVisibility)
  window.addEventListener('focus', onVisibility)

  function startProbe() {
    if (probeTimer !== null || disposed) return
    probeTimer = setInterval(() => {
      if (disposed || suspended) return
      if (document.hidden) {
        // 页面本来就不可见,不动画是正常的,不触发兜底
        lastProgress = performance.now()
        return
      }
      if (!fallback && performance.now() - lastProgress >= stallMs) {
        fallback = true
        console.warn('[pet] 检测到 rAF 停摆(窗口被遮挡?),切到手动驱动保持动画')
        startDrive()
      }
    }, probeMs)
  }
  startProbe()

  return {
    isFallback: () => fallback,
    currentRenderGap: () => (fallback ? renderGap : 0),
    suspend() {
      if (disposed || suspended) return
      suspended = true
      // 退兜底 + 停探测:暂停期间不驱动任何帧,渲染循环交给外部停启
      fallback = false
      renderGap = 0
      stopDrive()
      if (probeTimer !== null) {
        clearInterval(probeTimer)
        probeTimer = null
      }
    },
    resume() {
      if (disposed || !suspended) return
      suspended = false
      // 重置基准,避免把暂停时长误判成停摆而抖一下
      lastProgress = performance.now()
      startProbe()
    },
    stop() {
      disposed = true
      fallback = false   // 解绑后 isFallback() 不应再报 true
      renderGap = 0
      stopDrive()
      if (probeTimer !== null) clearInterval(probeTimer)
      document.removeEventListener('visibilitychange', onVisibility)
      window.removeEventListener('focus', onVisibility)
      ticker.remove(onTick)
    },
  }
}

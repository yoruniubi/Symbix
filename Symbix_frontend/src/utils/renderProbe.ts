/**
 * 渲染侧遥测环形缓冲。
 *
 * 后端 `mem_spike.py` 的 1s 采样器能看到「某个 renderer 私有提交涨到 4GB」,
 * 但看不到**为什么** —— 是合成器在堆积无人消费的表面,还是纹理没释放,
 * 还是 rAF 还在全速跑。这些只有页面自己知道,而且必须在暴涨**发生的那几十秒**
 * 里就在采。
 *
 * 所以这里做一个小环形缓冲:1s 采一次极廉价的数字(渲染帧率 / 兜底状态 /
 * canvas 尺寸 / dpr / 可见性),只占几十 KB 内存。等后端报出暴涨时,前端把
 * 这一段遥测补进证据文件,两边时间轴一对齐就能定案。
 */

export interface RenderTelemetry {
  /** 采样时刻(相对页面加载的秒数,和后端 epoch 靠 recv 对齐) */
  t: number
  /** ticker 实测渲染帧率(0 表示完全不渲染) */
  fps: number
  /** rAF 是否停摆(兜底驱动中) */
  fallback: boolean
  /** 兜底时的渲染退避间隔(ms),非兜底为 0 */
  renderGap: number
  /** 渲染循环是否被整体暂停(熄屏/内存止血) */
  paused: boolean
  /** canvas 后备缓冲的实际像素尺寸 */
  canvasW: number
  canvasH: number
  /** devicePixelRatio */
  dpr: number
  /** document.visibilityState */
  visible: boolean
  /** 当前动画状态名(idle/coding/...) */
  state: string
  /** 当前画布上被切换过的纹理数量(Pixi texture 引用计数快照) */
  textures: number
}

/** 采样周期:与后端一致,1s */
const PROBE_MS = 1000
/** 缓冲长度:180 条 = 3 分钟上下文 */
const RING = 180
/** 事件缓冲长度 */
const EVENT_RING = 200

/** 一次离散事件(状态切换 / 换肤 / 建窗 ...)。
 * 帧遥测只能看到「1s 内发生了什么」,但暴涨往往是一两个具体动作引发的,
 * 必须知道那一秒里到底调了什么。 */
export interface RenderEvent {
  /** 相对页面加载的秒数 */
  t: number
  /** 事件类型 */
  kind: string
  /** 附带上文(状态名/路径/事件类型) */
  detail?: string
}

export interface RenderProbe {
  /** 开始 1s 采样;返回停止函数 */
  start: () => () => void
  /** 取最近一段遥测快照(不消费) */
  snapshot: () => RenderTelemetry[]
  /** 记一个离散事件(与帧遥测同一时间基准) */
  mark: (kind: string, detail?: string) => void
  /** 取最近一段事件快照 */
  events: () => RenderEvent[]
  /** 清空缓冲(把一段证据发走之后调) */
  clear: () => void
}

/**
 * 建一个渲染遥测探针。
 *
 * Args:
 *   collect: 每次采样时由页面自己提供当前状态(探针不认识 Pixi)
 * Returns:
 *   RenderProbe
 */
export function createRenderProbe(
  collect: () => Omit<RenderTelemetry, 't'>,
): RenderProbe {
  const ring: RenderTelemetry[] = []
  const evRing: RenderEvent[] = []
  let timer: ReturnType<typeof setInterval> | null = null
  const t0 = performance.now()
  const rel = () => +((performance.now() - t0) / 1000).toFixed(2)

  const push = () => {
    try {
      ring.push({ t: rel(), ...collect() })
      // 固定窗口,不用 shift 的 O(n):超出就整体截断
      if (ring.length > RING) ring.splice(0, ring.length - RING)
    } catch {
      // 遥测不能反过来弄坏渲染
    }
  }

  return {
    start() {
      if (timer !== null) return () => {}
      push()
      timer = setInterval(push, PROBE_MS)
      return () => {
        if (timer !== null) {
          clearInterval(timer)
          timer = null
        }
      }
    },
    snapshot: () => ring.slice(),
    mark(kind: string, detail?: string) {
      try {
        evRing.push({ t: rel(), kind, detail })
        if (evRing.length > EVENT_RING) evRing.splice(0, evRing.length - EVENT_RING)
      } catch {
        // 同上
      }
    },
    events: () => evRing.slice(),
    clear() {
      ring.length = 0
      evRing.length = 0
    },
  }
}

/** 把一段遥测压成紧凑摘要:证据文件里最有用的是峰值,不必存 180 行原始数据。 */
export function summarizeTrace(
  frames: RenderTelemetry[],
  events: RenderEvent[] = [],
): Record<string, unknown> {
  if (frames.length === 0) return { frames: 0 }
  let maxFps = 0
  let minFps = Number.POSITIVE_INFINITY
  let fallbackFrames = 0
  let pausedFrames = 0
  let maxGap = 0
  const states = new Set<string>()
  for (const f of frames) {
    if (!f.paused) {
      maxFps = Math.max(maxFps, f.fps)
      minFps = Math.min(minFps, f.fps)
    }
    if (f.fallback) fallbackFrames++
    if (f.paused) pausedFrames++
    maxGap = Math.max(maxGap, f.renderGap)
    states.add(f.state)
  }
  const first = frames[0]
  const last = frames[frames.length - 1]
  return {
    frames: frames.length,
    span_s: +(last.t - first.t).toFixed(1),
    fps_max: maxFps,
    fps_min: minFps === Number.POSITIVE_INFINITY ? 0 : minFps,
    fallback_frames: fallbackFrames,
    paused_frames: pausedFrames,
    max_render_gap_ms: maxGap,
    states: Array.from(states),
    canvas: { w: last.canvasW, h: last.canvasH },
    dpr: last.dpr,
    visible_frames: frames.filter((f) => f.visible).length,
    textures: last.textures,
    // 原始序列保留尾部 60 条:暴涨前后的形状比统计量更能说话
    tail: frames.slice(-60),
    // 离散事件:那一秒到底调了什么
    events: events.slice(-120),
  }
}

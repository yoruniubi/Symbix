<template>
  <div class="pet-root">
    <div class="pet-container">
      <canvas
        ref="canvasRef"
        class="pet-canvas"
        @click="handlePetClick"
        @mousedown="onCanvasMousedown"
        @mouseenter="onPetMouseEnter"
      />
      <div class="btn-col">
        <n-tooltip placement="right" trigger="hover">
            <template #trigger>
              <button class="icon-btn" @click="openChatWindow" :aria-label="$t('home.chat')">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>
                </svg>
              </button>
            </template>
            {{ $t('home.chat') }}
          </n-tooltip>

        <n-tooltip placement="right" trigger="hover">
          <template #trigger>
            <button class="icon-btn" @click="openSkinWindow" :aria-label="$t('home.skin')">
              <svg width="18" height="18" viewBox="0 0 1024 1024" fill="currentColor">
                <path d="M752.8 143.2c3.2 0 6.3 1.3 8.5 3.5L955.6 341c5.5 5.5 5.5 14.3 0 19.8L864 452.5l-96-96V895H448v1H256V357.5l-96 96-91.6-91.6c-5.5-5.5-5.5-14.3 0-19.8L263 147.5c2.3-2.3 5.3-3.5 8.5-3.5H351c33.4 26.9 92.6 64 164.6 64 72.1 0 131.4-37.2 164.8-64.2l72.3-0.6h0.1z m0-64h-0.6l-83.8 0.7c-7.6 0.1-15 2.8-20.7 7.8-19.6 17-71.3 56.3-132.1 56.3-60.6 0-112.3-39.1-132-56.2-5.8-5.1-13.3-7.8-21-7.8h-91c-20.2 0-39.5 8-53.7 22.3L23.1 296.8c-30.5 30.5-30.5 79.8 0 110.3L128 512c8.8 8.8 20.4 13.3 32 13.3s23.2-4.4 32-13.3v416c0 17.7 14.3 32 32 32h288v-1h288c17.7 0 32-14.3 32-32V511c8.8 8.8 20.4 13.3 32 13.3s23.2-4.4 32-13.3l104.8-104.8c30.5-30.5 30.5-79.8 0-110.3L806.5 101.5c-14.2-14.2-33.6-22.3-53.7-22.3z"/>
              </svg>
            </button>
          </template>
          {{ $t('home.skin') }}
        </n-tooltip>

        <n-tooltip placement="right" trigger="hover">
          <template #trigger>
            <button class="icon-btn" @click="openJournalWindow" :aria-label="$t('home.journal')">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                <path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/>
                <path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/>
              </svg>
            </button>
          </template>
          {{ $t('home.journal') }}
        </n-tooltip>

        <n-tooltip placement="right" trigger="hover">
          <template #trigger>
            <button class="icon-btn" @click="openSettingWindow" :aria-label="$t('home.settings')">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                <circle cx="12" cy="12" r="3"/>
                <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>
              </svg>
            </button>
          </template>
          {{ $t('home.settings') }}
        </n-tooltip>
      </div>
    </div>

    <!-- 对话气泡 -->
    <Transition name="bubble">
      <div v-if="bubbleText" class="speech-bubble">{{ bubbleText }}</div>
    </Transition>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue'
import { startMemorySentinel, nativeMBState } from '@/utils/memorySentinel'
import { createRenderProbe, summarizeTrace } from '@/utils/renderProbe'
import { installTickerResilience, type TickerResilienceHandle } from '../composables/useTickerResilience'
import { useRouter } from 'vue-router'
import { getCurrentWindow } from '@tauri-apps/api/window'
import { WebviewWindow } from '@tauri-apps/api/webviewWindow'
import { listen, type UnlistenFn } from '@tauri-apps/api/event'
import { Application, Texture, AnimatedSprite, TextureSource, Assets, Ticker } from 'pixi.js'
import { createPetFrameGetter } from '@/utils/petFrameCache'
import { createDanmakuQueue } from '@/utils/danmakuQueue'
import { useI18n } from 'vue-i18n'
import { speak, assetUrl, waitBackendReady } from '@/utils/backend'
import { fitsSheetContract, SHEET_COLS, SHEET_FRAME_H, SHEET_FRAME_W, SHEET_MIN_ROWS } from '@/utils/petSheet'
import {
  PET_FRAME_SEQUENCES,
  PET_LOOP_STATES,
  PET_ROWS,
  petProgressFrameIndex,
  resolvePetState,
  type PetState,
} from '@/utils/petRows'
import { useReadAloud } from '@/composables/useReadAloud'

const { t } = useI18n()
const router = useRouter()
const { readAloud } = useReadAloud()
const appWindow = getCurrentWindow()

// ---- 状态 ----
const bubbleText = ref('')

const hello_list = [t('home.petGreeting'), t('home.petGreetingWelcome'), t('home.petGreetingHelp'), t('home.petGreetingChat')]
const greeting = hello_list[Math.floor(Math.random() * hello_list.length)]

// ---- 桌宠模式 ----
type PetMode = 'work' | 'relax'
const petMode = ref<PetMode>((localStorage.getItem('petMode') as PetMode) || 'relax')

function togglePetMode() {
  // 第三按钮已改为手账;工作/休闲模式保留在 localStorage,不再提供切换入口。
}

async function snapToBottomRight() {
  try {
    if (!(window as any).__TAURI_INTERNALS__) return
    const { PhysicalPosition, getCurrentWindow } = await import('@tauri-apps/api/window')
    const win = getCurrentWindow()

    try {
      const { availableMonitors } = await import('@tauri-apps/api/window')
      const monitors = await availableMonitors()
      if (monitors.length > 0) {
        const primary = monitors[0]
        const factor = primary.scaleFactor || 1
        const screenW = primary.size.width / factor
        const screenH = primary.size.height / factor
        const winSize = await win.outerSize()
        const w = winSize.width / factor
        const h = winSize.height / factor
        const px = Math.round(Math.max(0, screenW - w - 16) * factor)
        const py = Math.round(Math.max(0, screenH - h - 48) * factor)
        await win.setPosition(new PhysicalPosition(px, py))
        return
      }
    } catch { /* fallthrough */ }

    const screenW = window.screen.availWidth
    const screenH = window.screen.availHeight
    const { width: w, height: h } = (await win.outerSize()) || { width: 250, height: 240 }
    const scale = await win.scaleFactor().catch(() => 1)
    const px = Math.round((screenW - w / scale - 20) * scale)
    const py = Math.round((screenH - h / scale - 20) * scale)
    await win.setPosition(new PhysicalPosition(px, py))
  } catch { /* silent */ }
}

// ---- PixiJS ----
const canvasRef = ref<HTMLCanvasElement>()
const FRAME_W = 192
const FRAME_H = 208

// 帧纹理按 (source, 行, 帧数, 序列) 缓存复用 —— 详见 utils/petFrameCache.ts
const getFrames = createPetFrameGetter(FRAME_W, FRAME_H)
// Pixi 默认 ticker 是 60Hz;动画速度应以 ticker 频率为基准,否则会出现动作忽快忽慢。
const TICKER_FPS = 60
// 渲染帧率上限。桌宠动画本身只有 4.5~8 FPS,却按 60 FPS 向一个 280×260 的
// 透明窗口提交(Win10 无硬 accel 时是走 GDI 合成),多出来的帧纯属浪费:
// 实测暴涨速率 ~83MB/s 约等于“整窗合成表面 × 60fps”的量级。
// 限到 15 FPS 留足够余量(高于最快的 8 FPS),实测渲染次数降到 1/4,
// 而动画累计时间不变 —— Pixi 的 deltaTime 按真实耗时算,动作速度不受影响。
const RENDER_MAX_FPS = 15
// 按动作分级控制速度,避免统一降速后单帧停留太久。
const STATE_FPS = {
  // idle 是持续循环的 6 帧动作;6 FPS 会让每一帧停留过久,看起来像卡顿。
  // 提高到 10 FPS 后仍保留像素动画的节奏,但帧间过渡更连贯。
  idle: 5.5,
  waving: 6,
  jumping: 6.5,
  failed: 4.5,
  progress: 6,
  coding: 4.5,
  patrol: 8,
  runningRight: 8,
  runningLeft: 8,
} as const

// 一次性动作播完后留一点"落地/回神"的时间,避免立刻硬切到 idle。
const ACTION_SETTLE_MS: Partial<Record<PetState, number>> = {
  waving: 220,
  jumping: 320,
  failed: 520,
  coding: 700,
}
// 思考先停一下再开始,让"收到任务 → 回神 → 思考"更自然。
const ACTION_START_DELAY_MS: Partial<Record<PetState, number>> = {
  coding: 480,
}

// 行契约见 utils/petRows.ts(8 列 × 9 行,语义按 Codex 官方 Row Contract)。
const ROWS = PET_ROWS

function isLoopState(state: PetState) {
  return PET_LOOP_STATES.has(state) || (state === 'coding' && agentThinking)
}

function animationSpeedFor(state: PetState) {
  return STATE_FPS[state] / TICKER_FPS
}


let app: Application | null = null
let sprite: AnimatedSprite | null = null
let baseSource: TextureSource | null = null
/** 上一次 Assets.load 实际用的 URL(带 cache-bust)。
 *
 * 卸载必须用这个而不是原始 path —— Pixi 按完整 URL 做缓存 key,
 * 用不带 `?_t=` 的 path 去 unload 只会卸载一个不存在的 key,
 * 旧贴图就永久留在 Assets.cache 里,每切一次皮肤多留一整张图集。
 */
let loadedAssetUrl: string | null = null
// 渲染侧遥测(1s 一次,只存数字)。暴涨只持续几十秒,前端必须在那段时间
// 就在采 —— 事后补采不到任何东西。
const renderProbe = createRenderProbe(() => {
  const canvas = canvasRef.value
  return {
    fps: app?.ticker.FPS ?? 0,
    fallback: tickerGuard?.isFallback() ?? false,
    renderGap: tickerGuard?.currentRenderGap() ?? 0,
    paused: renderPaused || renderStopped,
    canvasW: canvas?.width ?? 0,
    canvasH: canvas?.height ?? 0,
    dpr: window.devicePixelRatio || 1,
    visible: document.visibilityState === 'visible',
    state: currentState,
    textures: sprite?.textures.length ?? 0,
  }
})
// rAF 停摆兜底(桌宠窗被完全遮挡时 WebView2 会停投 rAF,导致动画冻住)
let tickerGuard: TickerResilienceHandle | null = null
/** 熄屏暂停中(display 事件驱动),采样里带 paused=1 便于排查 */
let renderPaused = false
/** 内存止血:渲染循环被关掉,等内存回落或用户重载后恢复 */
let renderStopped = false
/** 止血恢复定时器 */
let memoryReliefTimer: ReturnType<typeof setTimeout> | null = null
/** 遥测采样定时器停止函数 */
let stopRenderProbe: (() => void) | null = null

// ---- 熄屏渲染暂停(2026-12-01 内存爆炸修复) ----
// 熄屏(连接待机)但系统未被完全挂起时(如有音频在播),60fps 渲染循环继续向
// 已停止消费的显示管线提交帧,每帧在原生合成层残留 ~25KB,长时间可累积到
// OOM。后端监听 Windows 电源广播,经 SSE 推 display 事件;这里据此停/启渲染。
function suspendPetRender() {
  if (renderPaused) return
  renderPaused = true
  tickerGuard?.suspend()
  Ticker.shared.stop()
  app?.ticker.stop()
  console.info('[pet] 显示器已关闭,暂停渲染循环')
}

function resumePetRender() {
  // 内存止血期间不许任何 display 事件把渲染循环重新拉起来
  if (renderStopped) return
  if (!renderPaused) return
  renderPaused = false
  Ticker.shared.start()
  app?.ticker.start()
  tickerGuard?.resume()
  console.info('[pet] 显示器已恢复,继续渲染循环')
}

function applyDisplayState(state?: string) {
  if (state === 'off' || state === 'dimmed') suspendPetRender()
  else if (state === 'on') resumePetRender()
}

// ---- 内存止血 ----
// 哨兵报原生内存越硬线时不再只 warn:直接把渲染循环关掉。
// 桌宠是常驻窗口,重载会打断正在播的动作、重置位置,动静太大;但光 warn 又
// 等于眼看着 4GB 级暴涨撞穿系统内存 —— 2026-12-13 峰值 4.25GB 时用户毫无感觉。
//
// 折中:先停渲染 (停的是循环不是窗口,宠物停在最后一帧不会消失),
// 过 30s 再采一次原生内存:回落了就自己恢复 —— 实测那种暴涨 45s 就能自己
// 还回去,永久停会让桌宠白白僵死;没回落就继续停着,并在气泡上提醒重启。
const RELIEF_RECHECK_MS = 30_000
/** 恢复阈值:低于原生软线才算真的回落了 */
const RELIEF_RESUME_MB = 900

function stopPetRenderForMemory(nativeMB: number): void {
  if (renderStopped) {
    // 已经在止血中,又越线了一次:重排一次复查,别让第一次的定时器过期后无人工
    scheduleMemoryReliefCheck()
    return
  }
  renderStopped = true
  tickerGuard?.stop()
  tickerGuard = null
  Ticker.shared.stop()
  app?.ticker.stop()
  showBubble(t('home.memoryGuard'), 6000)
  console.warn(`[pet] 内存过高(${nativeMB.toFixed(0)}MB),已停止渲染循环;30s 后复查`)
  scheduleMemoryReliefCheck()
}

/** 安排一次“内存回落就恢复渲染”的复查。 */
function scheduleMemoryReliefCheck(): void {
  if (memoryReliefTimer) clearTimeout(memoryReliefTimer)
  memoryReliefTimer = setTimeout(() => {
    memoryReliefTimer = null
    if (!renderStopped) return
    // nativeMBState 由哨兵(10s 一次)持续刷新:这里只看它是否已经掉下来
    const now = nativeMBState.value
    if (now > 0 && now <= RELIEF_RESUME_MB) {
      renderStopped = false
      // 兜底守卫在止血时被 stop 掉了,重建一份;纹理/精灵都还在,不用重载图集
      if (app) tickerGuard = installTickerResilience(app.ticker)
      // 熄屏暂停可能和止血撞在一起:那种情况下不能把渲染循环重新拉起来,
      // 否则黑屏中又开始全速喂帧,正好回到当初漏内存的老路。
      // 重建的 guard 是全新的,得重新挂上暂停状态。
      if (renderPaused) tickerGuard?.suspend()
      else {
        Ticker.shared.start()
        app?.ticker.start()
      }
      console.info(`[pet] 内存已回落(${now.toFixed(0)}MB),恢复渲染循环`)
    } else {
      console.warn(`[pet] 内存仍高(${now.toFixed(0)}MB),继续停渲染;请重启 Symbix`)
      // 没回落就继续盯着 —— 那种暴涨也会突然自己还回去
      scheduleMemoryReliefCheck()
    }
  }, RELIEF_RECHECK_MS)
}

let currentState: PetState = 'idle'
let actionStartTimer: ReturnType<typeof setTimeout> | null = null
let actionSettleTimer: ReturnType<typeof setTimeout> | null = null
// 行 7(patrol)在窗口内就地走两步，不移动窗口。
let patrolTimer: ReturnType<typeof setTimeout> | null = null
let actionToken = 0
// Agent 正在处理请求时,coding(行 8 敲键盘)必须循环播放,直到收到完成/错误/中止状态。
let agentThinking = false

/**
 * Agent 侧触发的循环动作(running / waiting 等)必须有上限。
 * 这类动作语义上是「拖拽奔跑 / 被抱起」的常驻循环,本应由本地 dragSession 驱动;
 * 一旦被远程事件打开又无人收尾,就会永远循环,把 thinking / idle 等状态机动作挤掉。
 */
const REMOTE_LOOP_MAX_MS = 3000
let remoteLoopTimer: ReturnType<typeof setTimeout> | null = null

function clearRemoteLoopTimer() {
  if (remoteLoopTimer != null) {
    clearTimeout(remoteLoopTimer)
    remoteLoopTimer = null
  }
}

/**
 * 拖拽奔跑(Windows / Tauri 要点):
 * 1. startDragging() 的 Promise 会立刻 resolve,不能当"拖拽结束"
 * 2. 进入原生拖拽后 webview 常立刻收到 pointerup,也不能靠它结束
 * 3. 正确做法:真正发生窗口位移才进入 running;位移停顿一段时间再回 idle
 */
let dragSession = false
let dragMoved = false
let suppressNextClick = false
let lastDragX: number | null = null
let lastDragY: number | null = null
let dragDir: 'left' | 'right' | null = null
let dragScaleFactor = 1
let lastJumpTime = 0
let unlistenMoved: (() => void) | null = null
let dragWatchTimer: ReturnType<typeof setInterval> | null = null
let lastMoveAt = 0
let sessionStartAt = 0

const DRAG_DIR_THRESHOLD = 3 // 逻辑像素:超过才算"在拖"
const DRAG_STOP_MS = 120 // 停顿 → 先停奔跑动画(会话保持,便于继续拖再跑)
const DRAG_STALE_MS = 1800 // 很久无位移 → 兜底结束会话(Windows 常丢真实 pointerup)
const CLICK_IDLE_MS = 400 // 按下后几乎没动 → 当点击,结束会话
const EARLY_POINTER_UP_MS = 300 // startDragging 后这段内的 pointerup 一律忽略

function clearDragWatch() {
  if (dragWatchTimer != null) {
    clearInterval(dragWatchTimer)
    dragWatchTimer = null
  }
}

function detachPointerEndListeners() {
  window.removeEventListener('pointerup', onGlobalPointerEnd, true)
  window.removeEventListener('mouseup', onGlobalPointerEnd, true)
  window.removeEventListener('pointercancel', onGlobalPointerEnd, true)
  window.removeEventListener('blur', onGlobalPointerEnd, true)
}

function attachPointerEndListeners() {
  detachPointerEndListeners()
  // capture:尽量在被吞掉前收到松手;真实松手用于立刻停跑
  window.addEventListener('pointerup', onGlobalPointerEnd, true)
  window.addEventListener('mouseup', onGlobalPointerEnd, true)
  window.addEventListener('pointercancel', onGlobalPointerEnd, true)
  window.addEventListener('blur', onGlobalPointerEnd, true)
}

function isRunningState(state: PetState = currentState) {
  return state === 'runningRight' || state === 'runningLeft'
}

function endDragSession(opts: { backToIdle: boolean; swallowClick: boolean }) {
  if (!dragSession && !dragWatchTimer) return
  dragSession = false
  clearDragWatch()
  detachPointerEndListeners()
  lastDragX = null
  lastDragY = null
  dragDir = null
  if (opts.swallowClick || dragMoved) suppressNextClick = true
  const wasRunning = isRunningState()
  dragMoved = false
  // onMoved 监听保持常驻,不在每次会话结束时拆掉
  if (opts.backToIdle && wasRunning) playState('idle', false)
}

function onGlobalPointerEnd() {
  if (!dragSession) return
  // Windows:startDragging 后立刻 pointerup,绝不能结束会话(否则轮询/位移检测全废)
  const sinceStart = performance.now() - sessionStartAt
  if (sinceStart < EARLY_POINTER_UP_MS) return
  // 已真正拖动过:松手 → idle;纯点击:交给 click / 超时
  if (!dragMoved) return
  endDragSession({ backToIdle: true, swallowClick: true })
}

function onDragPosition(xLogical: number, yLogical?: number) {
  if (!dragSession) return
  const x = Math.round(xLogical)

  if (lastDragX == null) {
    lastDragX = x
    lastDragY = yLogical != null ? Math.round(yLogical) : null
    return
  }

  const dx = x - lastDragX
  const adx = Math.abs(dx)
  let ady = 0
  if (yLogical != null) {
    const y = Math.round(yLogical)
    ady = Math.abs(y - (lastDragY ?? y))
    lastDragY = y
  }

  // 小抖动:吸收进基准,避免假位移
  if (adx < DRAG_DIR_THRESHOLD && ady < DRAG_DIR_THRESHOLD) {
    if (adx > 0) lastDragX = x
    return
  }

  lastDragX = x
  lastMoveAt = performance.now()
  dragMoved = true
  suppressNextClick = true

  // 垂直位移为主 → 跳跃(间隔 350ms, 且跳跃动画未播完时不再重触)
  if (ady >= adx && ady >= DRAG_DIR_THRESHOLD) {
    const now = performance.now()
    if (currentState !== 'jumping' && now - lastJumpTime >= 350) {
      lastJumpTime = now
      playState('jumping', true)
    }
    return
  }

  // 水平位移为主 → 奔跑
  if (adx >= DRAG_DIR_THRESHOLD) {
    const nextDir: 'left' | 'right' = dx > 0 ? 'right' : 'left'
    if (nextDir !== dragDir || !isRunningState()) {
      dragDir = nextDir
      playState(nextDir === 'right' ? 'runningRight' : 'runningLeft', false)
    }
  }
}

function startDragWatch() {
  clearDragWatch()
  lastMoveAt = performance.now()
  let polling = false

  // 50ms 轮询 outerPosition:onMoved 在部分 Windows 场景会漏事件
  dragWatchTimer = setInterval(() => {
    if (!dragSession) {
      clearDragWatch()
      return
    }
    if (polling) {
      checkDragIdle()
      return
    }
    polling = true
    void (async () => {
      try {
        const pos = await appWindow.outerPosition()
        if (dragSession) onDragPosition(pos.x / dragScaleFactor, pos.y / dragScaleFactor)
      } catch {
        // ignore
      } finally {
        polling = false
        if (dragSession) checkDragIdle()
      }
    })()
  }, 50)
}

function checkDragIdle() {
  if (!dragSession) return
  const idleFor = performance.now() - lastMoveAt
  if (dragMoved) {
    // 只停动画,不结束会话:按住鼠标停一下再拖,应能继续跑
    if (idleFor >= DRAG_STOP_MS && isRunningState()) {
      playState('idle', false)
      dragDir = null
    }
    // 兜底:很久无位移且收不到 pointerup 时结束
    if (idleFor >= DRAG_STALE_MS) {
      endDragSession({ backToIdle: true, swallowClick: true })
    }
  } else if (idleFor >= CLICK_IDLE_MS) {
    // 按下后几乎没移动:结束会话,保留 click
    endDragSession({ backToIdle: false, swallowClick: false })
  }
}

async function ensureDragMovedListener() {
  if (unlistenMoved) return
  try {
    unlistenMoved = await appWindow.onMoved(({ payload }) => {
      if (!dragSession) return
      // 拖动期间不要每个窗口位移事件都异步查询 scaleFactor;复用会话开始时
      // 缓存的比例,避免事件堆积导致方向判断和动画切换一卡一卡。
      onDragPosition(payload.x / dragScaleFactor)
    })
  } catch (e) {
    console.warn('onMoved listen failed:', e)
  }
}

async function onCanvasMousedown(e: MouseEvent) {
  // 工作模式下禁止拖动
  if (petMode.value === 'work') return
  if (e.button !== 0) return

  // 新会话:不立刻播奔跑,等窗口真的位移
  endDragSession({ backToIdle: false, swallowClick: false })
  dragSession = true
  dragMoved = false
  suppressNextClick = false
  dragDir = null
  lastDragX = null
  lastDragY = null
  sessionStartAt = performance.now()
  lastMoveAt = sessionStartAt

  dragScaleFactor = await appWindow.scaleFactor().catch(() => window.devicePixelRatio || 1)
  await ensureDragMovedListener()
  attachPointerEndListeners()
  startDragWatch()

  try {
    // 不要 await 当结束信号:Windows 上几乎立刻 resolve
    void appWindow.startDragging()
  } catch (err) {
    console.warn('startDragging failed:', err)
    endDragSession({ backToIdle: true, swallowClick: false })
  }
}




/** 像素风皮肤放大时必须 nearest 采样,否则会被插值糊掉;平滑矢量皮肤保持 linear */
function applyPetScaleMode(style?: string | null) {
  if (!baseSource) return
  try {
    baseSource.scaleMode = style === 'pixel' ? 'nearest' : 'linear'
  } catch (e) {
    console.warn('[pet] set scaleMode failed:', e)
  }
}

/**
 * 从 localStorage 推断某个 spritesheet 的画风:
 * 先查 customPets 里记住的皮肤(切换时写入),再查最近一次 petSwitchSignal。
 * 查不到 = 老数据 → 按平滑矢量处理。
 */
function currentPetStyle(preview: string): string | null {
  try {
    const saved = JSON.parse(localStorage.getItem('customPets') || '[]')
    const hit = Array.isArray(saved) ? saved.find((p: any) => p?.preview === preview) : null
    if (hit?.style) return hit.style
    const signal = JSON.parse(localStorage.getItem('petSwitchSignal') || 'null')
    if (signal?.spritesheetPath === preview && signal.style) return signal.style
  } catch { /* ignore */ }
  return null
}

function playStateNow(state: PetState, returnToIdle: boolean, token: number) {
  if (!sprite || !baseSource) return
  // 同一循环动作不要重开,否则拖拽中反复 set textures 会看起来只闪一帧
  if (state === currentState && isLoopState(state) && sprite.playing) {
    return
  }
  currentState = state
  const def = ROWS[state]
  sprite.textures = getFrames(
    baseSource as TextureSource,
    def.row,
    def.frames,
    PET_FRAME_SEQUENCES[state],
  )
  sprite.animationSpeed = animationSpeedFor(state)
  sprite.loop = isLoopState(state)
  // 清掉上一个一次性动作的回调,避免旧动作完成时抢先把新动作切回 idle。
  sprite.onComplete = undefined
  // 更换 textures 后显式从第 0 帧开始播放。仅设置 textures 不保证 Pixi
  // 在所有版本/场景下仍会继续推进帧,尤其是上一个动作刚刚结束时。
  sprite.gotoAndPlay(0)

  if (returnToIdle && !sprite.loop) {
    const playing = state
    sprite.onComplete = () => {
      // 仅当仍是本次动作时回 idle,并留出一个短暂的自然停顿。
      if (currentState !== playing || token !== actionToken) return
      const settleMs = ACTION_SETTLE_MS[playing] ?? 0
      actionSettleTimer = setTimeout(() => {
        actionSettleTimer = null
        if (currentState === playing && token === actionToken) playState('idle', false)
      }, settleMs)
    }
  }
}

function playState(state: PetState, returnToIdle = true) {
  if (!sprite || !baseSource) return
  const token = ++actionToken
  // 任何新的状态切换都作废上一个远程循环动作的到期回调,避免它稍后抢状态。
  clearRemoteLoopTimer()
  if (actionStartTimer) {
    clearTimeout(actionStartTimer)
    actionStartTimer = null
  }
  if (actionSettleTimer) {
    clearTimeout(actionSettleTimer)
    actionSettleTimer = null
  }

  const delay = ACTION_START_DELAY_MS[state] ?? 0
  if (delay > 0 && state !== currentState) {
    // 思考前保持 idle,但不重置 idle 的当前帧,避免突然闪回第一帧。
    if (!isLoopState(currentState)) {
      currentState = 'idle'
      const idleDef = ROWS.idle
      sprite.textures = getFrames(baseSource as TextureSource, idleDef.row, idleDef.frames)
      sprite.animationSpeed = animationSpeedFor('idle')
      sprite.loop = true
      sprite.play()
    }
    actionStartTimer = setTimeout(() => {
      actionStartTimer = null
      if (token === actionToken) playStateNow(state, returnToIdle, token)
    }, delay)
    return
  }
  playStateNow(state, returnToIdle, token)
}

function patrolOnce() {
  if (!sprite || !baseSource || dragSession || agentThinking) return
  playState('patrol', false)
  if (patrolTimer) clearTimeout(patrolTimer)
  patrolTimer = setTimeout(() => {
    patrolTimer = null
    // 只有还在巡逻、没被别的动作或对话抢走时才收尾
    if (currentState === 'patrol') playState(agentThinking ? 'coding' : 'idle', false)
  }, 4000 + Math.random() * 3000)
}

// 鼠标扫到桌宠时挥个手：只在待机、没在拖、工作模式关掉，作为轻量的「我在呢」反馈。
function onPetMouseEnter() {
  if (petMode.value === 'work') return
  if (currentState === 'idle' && !dragSession) {
    playState('waving')
  }
}

function handlePetClick() {
  // 拖拽结束后紧随的 click 不触发,避免拖完立刻 jump
  if (suppressNextClick || dragMoved) {
    suppressNextClick = false
    return
  }
  // 若仍在会话但未真正拖动:当作点击
  if (dragSession && !dragMoved) {
    endDragSession({ backToIdle: false, swallowClick: false })
  }
  // 工作模式下只播气泡+waving,不做激进交互
  if (petMode.value === 'work') {
    playState('waving')
    showBubble(t('home.workingDnd'), 2500)
    return
  }
  // 点击时所有动作都可触发,包括 coding(敲键盘)
  const clickPool = ['waving', 'jumping', 'failed', 'coding'] as const
  playState(clickPool[Math.floor(Math.random() * clickPool.length)])
  showBubble(greeting)
}

function showBubble(text: string, duration = 3000) {
  if (!text) return
  bubbleText.value = text
  if (bubbleClearTimer) clearTimeout(bubbleClearTimer)
  bubbleClearTimer = setTimeout(() => {
    bubbleText.value = ''
    bubbleClearTimer = null
  }, duration)
}

// ---- 后端桌宠事件(emit_pet_action → /pet/events SSE)----
const BACKEND_URL = 'http://127.0.0.1:8000'

let petEventAbort: AbortController | null = null
let petEventReconnectTimer: ReturnType<typeof setTimeout> | null = null
let bubbleClearTimer: ReturnType<typeof setTimeout> | null = null
let lastRemoteActionId = ''

function applyRemotePetAction(payload: {
  id?: string
  action?: string
  bubble?: string
  loop?: boolean
  source?: string
}) {
  // 定时任务通知:开关打开时才朗读其摘要(bubble)
  if ((payload.source === 'schedule' || payload.action === 'scheduled_job') && payload.bubble && readAloud.value) {
    speak(payload.bubble)
  }
  // 工作模式下忽略远程动作(仅接收 bubble 消息)
  if (petMode.value === 'work') {
    if (payload.bubble) showBubble(payload.bubble, 3200)
    return
  }
  if (payload.id && payload.id === lastRemoteActionId) return
  if (payload.id) lastRemoteActionId = payload.id

  // 拖爪奔跑优先,避免远程 idle 打断
  if (dragSession && dragMoved) return

  const state = resolvePetState(payload.action)
  if (!state) {
    // 未知 action 但有气泡时仍展示,避免定时任务等自定义事件消息丢失
    if (payload.bubble) showBubble(payload.bubble, 3200)
    else console.warn('[pet] unknown action:', payload.action)
    return
  }
  // patrol（行 7）：原地走两步当动作展示；
  if (state === 'patrol') {
    patrolOnce()
    if (payload.bubble) showBubble(payload.bubble, 3200)
    return
  }
  // 远程循环动作(running 系)要限时收尾:放完就回 idle,
  // 思考中则回到 coding,保证状态机最终有主;一次性的表情动作播完自然回 idle。
  // idle 本身就是休息态,不加限时。
  const returnToIdle = !isLoopState(state)
  playState(state, returnToIdle)
  if (isLoopState(state) && state !== 'idle') {
    remoteLoopTimer = setTimeout(() => {
      remoteLoopTimer = null
      if (currentState !== state) return
      playState(agentThinking ? 'coding' : 'idle', false)
    }, REMOTE_LOOP_MAX_MS)
  }
  if (payload.bubble) showBubble(payload.bubble, 3200)
}

type AgentStatus = 'thinking' | 'complete' | 'error' | 'idle'

function applyAgentStatus(payload: { status?: AgentStatus; bubble?: string }) {
  const status = payload.status
  if (!status) return

  if (status === 'thinking') {
    agentThinking = true
    // false:不要在 coding 播完后回 idle,由后续状态事件结束本次循环。
    playState('coding', false)
    if (payload.bubble) showBubble(payload.bubble, 2200)
    return
  }

  agentThinking = false
  if (status === 'complete') {
    playState('jumping', true)
    showBubble(payload.bubble || t('chat.complete'), 2600)
  } else if (status === 'error') {
    playState('failed', true)
    showBubble(payload.bubble || t('chat.errorOccurred'), 2800)
  } else {
    playState('idle', false)
    if (payload.bubble) showBubble(payload.bubble, 2200)
  }
}

let unlistenAgentStatus: UnlistenFn | null = null
let unlistenAgentProgress: UnlistenFn | null = null
let progressRestoreTimer: ReturnType<typeof setTimeout> | null = null

/**
 * 工具进度 → progress 行(行 6 就是 Codex 契约里的进度条 0/20/40/60/80/100%)。
 * 只停在一帧上展示一会,然后回到 coding / idle,不做循环。
 */
function applyAgentProgress(payload: { completed?: number; total?: number }) {
  if (!sprite || !baseSource) return
  if (petMode.value === 'work') return
  if (dragSession && dragMoved) return
  const completed = Number(payload?.completed ?? 0)
  if (!Number.isFinite(completed) || completed <= 0) return

  const idx = petProgressFrameIndex(completed)
  const def = ROWS.progress
  currentState = 'progress'
  if (progressRestoreTimer) {
    clearTimeout(progressRestoreTimer)
    progressRestoreTimer = null
  }
  sprite.textures = getFrames(baseSource as TextureSource, def.row, def.frames, [idx])
  sprite.animationSpeed = animationSpeedFor('progress')
  sprite.loop = false
  sprite.onComplete = undefined
  sprite.gotoAndStop(0)

  // 进度条只在工具切换的瞬间闪一下,不能抢住主动作
  progressRestoreTimer = setTimeout(() => {
    progressRestoreTimer = null
    if (currentState !== 'progress') return
    playState(agentThinking ? 'coding' : 'idle', false)
  }, 1200)
}

function parseSseChunk(buffer: string): { events: Array<{ event: string; data: string }>; rest: string } {
  const events: Array<{ event: string; data: string }> = []
  const parts = buffer.split('\n\n')
  const rest = parts.pop() ?? ''
  for (const block of parts) {
    if (!block.trim()) continue
    let event = 'message'
    const dataLines: string[] = []
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) event = line.slice(6).trim()
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim())
      // 忽略 id: / :comment
    }
    if (dataLines.length) events.push({ event, data: dataLines.join('\n') })
  }
  return { events, rest }
}

async function connectPetEvents() {
  // 已有连接则先断
  stopPetEvents()
  petEventAbort = new AbortController()
  const signal = petEventAbort.signal

  const run = async () => {
    try {
      const res = await fetch(`${BACKEND_URL}/pet/events?replay=0`, {
        method: 'GET',
        headers: { Accept: 'text/event-stream' },
        signal,
      })
      if (!res.ok || !res.body) {
        throw new Error(`pet events HTTP ${res.status}`)
      }
      const reader = res.body.getReader()
      const decoder = new TextDecoder('utf-8')
      let buf = ''
      // 每次(重)连都同步一次显示状态:若熄屏期间发生重连,重连后不会重放
      // display 事件,不同步的话 Home 会恢复渲染进虚空
      void fetch(`${BACKEND_URL}/api/diagnostics/display-state`)
        .then((r) => (r.ok ? r.json() : null))
        .then((d: any) => {
          if (d?.state) applyDisplayState(d.state)
        })
        .catch(() => {})
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buf += decoder.decode(value, { stream: true })
        const { events, rest } = parseSseChunk(buf)
        buf = rest
        for (const ev of events) {
          let payload: any = null
          try {
            payload = JSON.parse(ev.data)
          } catch {
            continue
          }
          const type = payload?.type || ev.event
          if (type === 'pet_action') {
            applyRemotePetAction(payload)
          } else if (type === 'display') {
            // 后端电源广播:显示器开/关 → 暂停/恢复渲染循环(防熄屏渲染泄漏)
            applyDisplayState(payload.state)
          } else if (type === 'danmaku' || type === 'proactive') {
            // 弹幕窗按需创建:先入队再建窗,建好/挂载后统一投递。
            // 窗口屏上清空后会自己 close()(见 DanmakuWindow 的 scheduleIdleClose),
            // 下一条弹幕来了在这里再建一次。
            void pushDanmaku(payload)
          }
          // pet_hello / pet_heartbeat 忽略
        }
      }
      // 正常结束也重连
      if (!signal.aborted) schedulePetReconnect()
    } catch (e: any) {
      if (signal.aborted) return
      console.warn('[pet] events disconnected, retry...', e?.message || e)
      schedulePetReconnect()
    }
  }
  void run()
}

function schedulePetReconnect() {
  if (petEventReconnectTimer) clearTimeout(petEventReconnectTimer)
  petEventReconnectTimer = setTimeout(() => {
    petEventReconnectTimer = null
    void connectPetEvents()
  }, 2000)
}

function stopPetEvents() {
  if (petEventAbort) {
    petEventAbort.abort()
    petEventAbort = null
  }
  if (petEventReconnectTimer) {
    clearTimeout(petEventReconnectTimer)
    petEventReconnectTimer = null
  }
}

async function hangAround()
{

}


async function revealWindow(win: WebviewWindow): Promise<boolean> {
  try {
    // 强制还原(不依赖 isMinimized 查询结果,避免权限/状态误判)
    try { await win.unminimize() } catch (e) {
      console.warn('unminimize failed:', e)
    }
    try { await win.show() } catch (e) {
      console.warn('show failed:', e)
    }
    try { await win.setFocus() } catch (e) {
      console.warn('setFocus failed:', e)
    }
    // 任务栏闪烁提示(即使前台抢焦点被系统拦截也能看见)
    try {
      const { UserAttentionType } = await import('@tauri-apps/api/window')
      await win.requestUserAttention(UserAttentionType.Informational)
    } catch {}
    return true
  } catch (e) {
    console.warn('revealWindow failed, will recreate:', e)
    return false
  }
}

async function openOrCreateWindow(
  label: string,
  options: {
    url: string
    title: string
    width: number
    height: number
  },
) {
  try {
    const existing = await WebviewWindow.getByLabel(label)
    if (existing) {
      const ok = await revealWindow(existing)
      if (ok) return
      // 旧窗口已失效,尝试关闭后重建
      try { await existing.close() } catch {}
    }
    new WebviewWindow(label, {
      url: options.url,
      title: options.title,
      width: options.width,
      height: options.height,
      resizable: true,
      decorations: false,
      transparent: true,
      center: true,
    })
  } catch (e) {
    console.error(`Error opening window '${label}':`, e)
    // 最后兜底:直接新建
    try {
      new WebviewWindow(label, {
        url: options.url,
        title: options.title,
        width: options.width,
        height: options.height,
        resizable: true,
        decorations: false,
        transparent: true,
        center: true,
      })
    } catch (e2) {
      console.error(`Failed to create window '${label}':`, e2)
    }
  }
}

async function openChatWindow() {
  await openOrCreateWindow('chat', {
    url: '/chat-window',
    title: t('home.windowChat'),
    width: 900,
    height: 700,
  })
}

async function openSkinWindow() {
  await openOrCreateWindow('skin', {
    url: '/skin',
    title: t('home.windowSkin'),
    width: 400,
    height: 500,
  })
}

async function openSettingWindow() {
  await openOrCreateWindow('setting', {
    url: '/setting',
    title: t('home.windowSetting'),
    width: 600,
    height: 650,
  })
}

async function openJournalWindow() {
  await openOrCreateWindow('journal', {
    url: '/journal',
    title: t('home.windowJournal'),
    width: 420,
    height: 620,
  })
}

// ---- 全屏弹幕窗口(透明 + 鼠标点击穿透) ----
// 在最大的显示器上铺满,alwaysOnTop + skipTaskbar + focusable=false,
// 创建后再 setIgnoreCursorEvents(true),点击直接穿透到桌面/其他窗口。
//
// ⚠️ 按需创建(不再开机就建):这个窗口是全屏透明,只要它存在且可见,
// 合成器就得为整块屏幕维持一层透明合成层 —— 一个像素都没有也照占。
// 之前是开机建一次、空闲只 hide,renderer 还是常驻,实测整窗能涨到 8GB 级。
// 现在改成「有弹幕才建窗,屏上清空就 close()」,见 DanmakuWindow 的 scheduleIdleClose。
//
// 建窗是异步的(探测显示器 + new WebviewWindow),而弹幕事件可能连着来。不加锁
// 的话两个并发调用会各自 getByLabel 拿到 null,然后各建一个 —— Tauri 会拒绕
// 同 label 的第二个,但日志里会多一条失败,而且真正那个窗可能刚建好就被后来
// 的 close 逻辑误杀。这里用 inflight 串起来,同一时刻只允许一个在建。
let danmakuCreating: Promise<void> | null = null

/** 弹幕事件的转发队列(队列语义 + ready 门控的细节见 utils/danmakuQueue.ts)。
 *  为什么需要它:窗口从 new WebviewWindow() 到挂上 listener 有几百毫秒,
 *  这期间 emitTo() 不报错、只是静默丢包,所以必须等窗口主动回 ready 才能下发。 */
const danmakuQueue = createDanmakuQueue({
  windowExists: async () => !!(await WebviewWindow.getByLabel('danmaku')),
  emit: async (payload) => {
    const { emitTo } = await import('@tauri-apps/api/event')
    await emitTo('danmaku', 'danmaku-push', payload)
  },
})

async function ensureDanmakuWindow() {
  if (danmakuCreating) return danmakuCreating
  danmakuCreating = createDanmakuWindow()
  try {
    await danmakuCreating
  } finally {
    danmakuCreating = null
  }
}

/** 等窗口在 Tauri 侧真正就绪。
 *  光等 'tauri://created' 的话,创建失败(只发 'tauri://error')时这个 Promise
 *  永不 settle,会连带把 pushDanmaku 卡住。所以拿超时和 error 一起竞速。
 */
function waitWindowCreated(win: WebviewWindow, timeoutMs: number): Promise<void> {
  return new Promise((resolve) => {
    let settled = false
    const done = () => {
      if (settled) return
      settled = true
      window.clearTimeout(timer)
      resolve()
    }
    const timer = window.setTimeout(done, timeoutMs)
    void win.once('tauri://created', done).catch(done)
    void win.once('tauri://error', done).catch(done)
  })
}

async function createDanmakuWindow() {
  try {
    // 先检查后端配置:弹幕总开关关闭则不创建
    try {
      const res = await fetch('http://127.0.0.1:8000/danmaku/config')
      if (res.ok) {
        const data = await res.json()
        if (data.config?.enabled === false) return
      }
    } catch { /* 后端不可达时按开启处理 */ }
    const existing = await WebviewWindow.getByLabel('danmaku')
    if (existing) {
      return
    }
    // 马上要新建:listener 还没挂,'danmaku-ready' 之前发什么都丢
    danmakuQueue.markLost()
    const { availableMonitors } = await import('@tauri-apps/api/window')
    let mw = 0
    let mh = 0
    let mx = 0
    let my = 0
    try {
      const monitors = await availableMonitors()
      if (monitors.length) {
        // 选面积最大的显示器,物理像素 / scaleFactor 换成逻辑像素
        for (const m of monitors) {
          const w = m.size.width / (m.scaleFactor || 1)
          const h = m.size.height / (m.scaleFactor || 1)
          if (w * h > mw * mh) {
            mw = w
            mh = h
            mx = m.position.x / (m.scaleFactor || 1)
            my = m.position.y / (m.scaleFactor || 1)
          }
        }
      }
    } catch { /* fallthrough */ }
    if (!mw || !mh) {
      mw = window.screen.width
      mh = window.screen.height
    }
    const win = new WebviewWindow('danmaku', {
      url: '/danmaku',
      title: 'Danmaku',
      x: mx,
      y: my,
      width: mw,
      height: mh,
      transparent: true,
      decorations: false,
      alwaysOnTop: true,
      skipTaskbar: true,
      focusable: false,
      resizable: false,
      shadow: false,
    })
    // 创建后双保险:穿透 + 不可聚焦。
    // 刚 new 出来的瞬间窗口可能还没在 Tauri 侧注册好,此时调 window 相关 API
    // 会报 `window not found`(日志里确实抓到过)。所以等 created 事件再调。
    // 必须带超时和 error 竞速:创建失败时只会发 'tauri://error',
    // 光等 created 会把 pushDanmaku 永久卡住。
    await waitWindowCreated(win, 3000)
    try {
      await win.setIgnoreCursorEvents(true)
      await win.setFocusable(false)
    } catch (e) {
      console.warn('[danmaku] setIgnoreCursorEvents failed:', e)
    }
  } catch (e) {
    console.warn('[danmaku] window create failed:', e)
  }
}

// ---- 弹幕事件转发 ----
// 弹幕窗改成按需创建后,它自己那份 SSE 已经没必要了:
//   · 它一挂载就去连,但触发建窗的那条事件早过去了 → 必然丢;
//   · 空闲弹幕 10 分钟才一条,丢一条等于这次搭话白搭;
//   · 每个常住窗口一条 SSE = 多一份长连接 + 多一份解析开销。
// 所以改成:Home(常驻) 做唯一消费者,通过 Tauri event 转给弹幕窗。
//
/** 把一条弹幕事件送给弹幕窗;窗口不在就先建 */
async function pushDanmaku(payload: any) {
  // 每轮对话结束后端都会发 complete / error,而完成/失败这两种反馈
  // Home 已经通过 agent-status 气泡给过了(applyAgentStatus)。
  // 之前这里不分种类一律建全屏窗,结果日志里 window=danmaku 上报 559 次、
  // 每轮对话都要克隆一个全屏透明 alwaysOnTop 的 renderer(〜50MB)再 45s 后销毁 ——
  // 这是最确定的一个内存 churn 源。
  // 所以:窗已存在就照常转发(零成本);不存在就只用桌宠气泡表达,不建窗。
  const kind = String(payload?.kind || '')
  const isRoundEnd = kind === 'complete' || kind === 'error'
  if (isRoundEnd) {
    const existing = await WebviewWindow.getByLabel('danmaku')
    if (!existing) {
      const text = String(payload?.text || '').trim()
      if (text) showBubble(text, 3200)
      return
    }
  }
  await ensureDanmakuWindow()
  await danmakuQueue.push(payload)
}

/** 根据配置关闭弹幕窗(仅总开关) */
async function closeDanmakuWindow() {
  try {
    const win = await WebviewWindow.getByLabel('danmaku')
    if (win) await win.close()
  } catch (e) {
    console.warn('[danmaku] window close failed:', e)
  }
}

let unlistenDanmakuCfg: UnlistenFn | null = null
let unlistenDanmakuReady: UnlistenFn | null = null
let unlistenProactiveChat: UnlistenFn | null = null

// 点击弹幕窗里的主动搭话气泡 → 打开聊天窗,并把搭话内容作为开场上下文
// 正在补发的搭话内容:同一条被重复触发时只跑一次,避免插两条一样的气泡
let proactiveInFlight = ''
async function openChatFromProactive(payload: { text?: string; memory?: string }) {
  // 同一条搭话可能被重复触发(双击 / 两路事件 / 聊天窗重建)时只跑一次;
  // 内容相同才合并,不同内容(连点两个气泡)仍然各走各的。
  const line0 = String(payload.text || '').trim()
  if (line0 && line0 === proactiveInFlight) return
  proactiveInFlight = line0
  try {
    const { emit, listen: listenEv } = await import('@tauri-apps/api/event')
    await openChatWindow()
    const seed = {
      text: payload.text || '',
      memory: payload.memory || '',
      ts: Date.now(),
    }
    // 聊天窗刚建时可能还没注册监听,所以隔一段时间重发几次。
    // 但重发不能变成「多插几条」:聊天窗处理完会回 ack(带同一个 ts),收到就停;
    // 聊天窗侧另有同 ts 去重做兜底(见 ChatWindow.vue)。
    let acked = false
    let unlistenAck: UnlistenFn | null = null
    try {
      unlistenAck = await listenEv<{ ts?: number }>('proactive-seed-ack', (ev) => {
        if (ev.payload?.ts === seed.ts) acked = true
      })
    } catch (e) {
      console.warn('[proactive] ack listen failed:', e)
    }
    try {
      for (const delay of [300, 900, 1800]) {
        if (acked) break
        await new Promise((r) => setTimeout(r, delay))
        if (acked) break
        await emit('proactive-chat-seed', seed).catch(() => undefined)
      }
    } finally {
      unlistenAck?.()
    }
  } finally {
    if (proactiveInFlight === line0) proactiveInFlight = ''
  }
}

// ---- 皮肤切换 ----
let unlistenPetSwitched: UnlistenFn | null = null
let onPetStorage: ((e: StorageEvent) => void) | null = null
let lastPetSwitchKey = ''
/** 上次真正处理换肤的时间。三条信号连发，靠它 + key 一起去重。 */
let lastPetSwitchAt = 0
/** 连发窗口：emit / emitTo / storage 基本同一瞬间发出，给足 1.5s 余量。 */
const SKIN_SWITCH_DEDUP_MS = 1500

/**
 * 带退避的重试(0.6s / 1.2s)。
 *
 * 打包版后端是独立进程,冷启动那几秒 fetch 会直接抛 `TypeError: Failed to fetch`;
 * Pixi 的 Assets 失败后会丢掉 promise 缓存,所以原样再来一次就行,不用换 URL。
 */
async function loadWithRetry<T>(load: () => Promise<T>, tries = 3): Promise<T> {
  let lastErr: unknown
  for (let i = 0; i < tries; i++) {
    try {
      return await load()
    } catch (e) {
      lastErr = e
      if (i < tries - 1) await new Promise((r) => setTimeout(r, 600 * (i + 1)))
    }
  }
  throw lastErr
}

/** 换肤代数令牌。
 *
 * loadPetTexture 是 async 的，而 SkinWindow 一次换肤会连发多条信号、用户也可能
 * 连点。没有令牌时，两个并发的 load 会互相踩：后进来的那次把 loadedAssetUrl
 * 改成自己，先前那次醒来后又把 sprite.textures 覆回旧图集，同时还可能去
 * unload 一个正在被 sprite 引用的 source —— 图集引用丢失，GPU 纹理永远回收不掉。
 *
 * 做法：每次调用领一个自增号；await 回来后号不是最新的就直接丢弃自己
 * （并卸载自己刚载进来的那张，避免白占内存），绝不碰全局状态。
 */
let textureLoadSeq = 0

async function loadPetTexture(spritesheetPath: string) {
  if (!app || !sprite) return

  // 规范化路径(Assets.load 需要 / 开头或完整 URL)
  let path = spritesheetPath || ''
  if (path && !path.startsWith('http') && !path.startsWith('/')) {
    path = '/' + path
  }
  // 加 cache-bust,避免同路径换图后 Pixi 命中旧缓存
  const cacheBust = path.includes('?') ? `&_t=${Date.now()}` : `?_t=${Date.now()}`
  const loadPath = `${assetUrl(path)}${cacheBust}`

  // 领令牌：这一轮的编号。await 回来后若已不是最新，说明有更新的换肤请求
  // 还在路上或已生效，本轮必须整体作废（见下方 mySeq !== textureLoadSeq 判断）。
  const mySeq = ++textureLoadSeq

  // 先记下旧的,稍后再卸载 —— 必须等 sprite 换到新纹理之后才能销毁旧的
  const prevAssetUrl = loadedAssetUrl
  const prevSource = baseSource

  // 加载新纹理(后端刚起来时前几次会 Failed to fetch,重试几次)
  const texture = await loadWithRetry(() => Assets.load<Texture>(loadPath))

  // 载入期间又有更新的换肤请求 → 本轮作废。
  // 但刚载进来的这张图集已经进了 Pixi 缓存，必须自己收掉，否则就是纯粹的泄漏。
  if (mySeq !== textureLoadSeq) {
    try {
      await Assets.unload(loadPath).catch(() => undefined)
    } catch { /* 收不掉也不该影响那次真正生效的换肤 */ }
    const staleSource = texture.source as TextureSource
    if (staleSource && !staleSource.destroyed) {
      try { staleSource.destroy() } catch { /* 已销毁过就跳过 */ }
    }
    return
  }

  baseSource = texture.source as TextureSource
  loadedAssetUrl = loadPath
  applyPetScaleMode(currentPetStyle(path))

  // 重建 sprite textures 并回到 idle(先把引用切走,再去销毁旧图集)
  sprite.textures = getFrames(baseSource as TextureSource, ROWS.idle.row, ROWS.idle.frames)
  sprite.animationSpeed = animationSpeedFor('idle')
  sprite.loop = true
  sprite.gotoAndPlay(0)
  currentState = 'idle'

  // 卸载旧纹理。必须用带 cache-bust 的完整 URL:
  // 用原始 path 会去 unload 一个不存在的 key,Pixi 静默返回,旧图集永久驻留。
  //
  // 顺序很关键:Pixi 的 Assets.unload 会 texture.destroy(true) → 连同
  // TextureSource 一起销毁(TextureSource.unload 里遍历 _gpuData 调 destroy)。
  // 若此时 sprite 还指着旧纹理,渲染器下一帧就会拿着已销毁的 source 去画。
  // 所以放在换完 sprite.textures 之后。
  // 到这里 sprite 已经指向新图集，旧图集可以安全释放。
  // 但若在这之前又有更新的换肤生效了（mySeq 过期），旧图集可能已被那次接管，
  // 再 unload 就会把正在用的纹理销毁掉 —— 所以先看令牌。
  if (prevAssetUrl && prevAssetUrl !== loadPath && mySeq === textureLoadSeq) {
    try {
      await Assets.unload(prevAssetUrl).catch(() => undefined)
    } catch { /* 卸载失败不该影响换肤本身 */ }
    // 旧 source 上的子纹理由 petFrameCache 的 WeakMap 持有,source 没了整批可回收;
    // 这里再显式 destroy 一次,兜住 Assets 已被别处清过的情形。
    if (prevSource && prevSource !== baseSource && !prevSource.destroyed) {
      try { prevSource.destroy() } catch { /* 已销毁过就跳过 */ }
    }
  }
}

async function onPetSwitched(payload: {
  petId: string
  petFolder: string
  spritesheetPath: string
  displayName: string
  style?: 'pixel' | 'smooth'
}) {
  const key = `${payload.petId}|${payload.spritesheetPath}`
  // 去重:SkinWindow 一次换肤会连发最多三条信号
  // (emit 全局 + emitTo(main) + localStorage petSwitchSignal),每条都会走到这里。
  // 不去重的话一次换肤要跑 2~3 遍 Assets.unload + Assets.load(新图集),
  // 即无谓的 GPU 纹理与解码位图重建 —— 在「纹理泄漏」这件事上等于把偶发变常态。
  //
  // 只拦「同一皮肤 且 距上次处理不超过 SKIN_SWITCH_DEDUP_MS」的连发;
  // 用户过一会儿手动再点同一个皮肤,仍然要能生效。
  const now = Date.now()
  if (key && key === lastPetSwitchKey && now - lastPetSwitchAt < SKIN_SWITCH_DEDUP_MS) {
    console.log('[pet] 换肤去重,忽略连发的同一 key:', key)
    return
  }
  lastPetSwitchKey = key
  lastPetSwitchAt = now
  console.log('[pet] pet-switched received:', payload)
  try {
    await loadPetTexture(payload.spritesheetPath)
    applyPetScaleMode(payload.style)
    if (payload.petId) {
      try { localStorage.setItem('currentPetId', payload.petId) } catch { /* ignore */ }
    }
    showBubble(t('home.skinSwitched', { name: payload.displayName || payload.petId }), 2000)
  } catch (e: any) {
    console.error('[pet] failed to switch pet texture:', e)
    // 切换失败时回退到内置 frieren，避免桌宠卡住
    if (payload.spritesheetPath !== '/codex_pet/frieren/spritesheet.webp') {
      try {
        await loadPetTexture('/codex_pet/frieren/spritesheet.webp')
        try { localStorage.setItem('currentPetId', 'frieren') } catch { /* ignore */ }
      } catch { /* 彻底失败只能提示 */ }
    }
    showBubble(t('home.skinSwitchFailed'), 2500)
  }
}


// ---- 生命周期 ----
onMounted(async () => {
  if (!canvasRef.value) return
  app = new Application()
  await app.init({
    canvas: canvasRef.value,
    width: FRAME_W,
    height: FRAME_H * 1.1,
    backgroundAlpha: 0,
    resolution: window.devicePixelRatio || 1,
    autoDensity: true,
  })
  // 限帧:桌面动画只需 4.5~8 FPS,按 60 FPS 向透明窗口提交纯属浪费,
  // 也是「合成表面堆积」最快的路径。限到 15 FPS 渲染次数降到 1/4,动画不变。
  app.ticker.maxFPS = RENDER_MAX_FPS

  // WebGL 上下文丢失守护:GPU 进程在系统内存压力下崩溃/重置时上下文会被逐出,
  // PIXI 只处理自己主动 force 的丢失(真实丢失不恢复),画布会永久黑掉 ——
  // 表现为「桌宠突然消失,手动刷新才回来」。丢失后 5s 未恢复就自动重载窗口
  // (位置在 localStorage、SSE 自动重连、熄屏状态建连即同步,重载是安全的)。
  let ctxRestoreTimer: number | null = null
  canvasRef.value.addEventListener('webglcontextlost', () => {
    console.warn('[pet] WebGL context lost, waiting for restore...')
    if (ctxRestoreTimer) clearTimeout(ctxRestoreTimer)
    ctxRestoreTimer = window.setTimeout(() => {
      console.warn('[pet] WebGL context not restored in 5s, reloading window')
      window.location.reload()
    }, 5000)
  })
  canvasRef.value.addEventListener('webglcontextrestored', () => {
    console.warn('[pet] WebGL context restored')
    if (ctxRestoreTimer) {
      clearTimeout(ctxRestoreTimer)
      ctxRestoreTimer = null
    }
  })

  // 读取上次保存的皮肤，默认 frieren
  let spritesheetPath = '/codex_pet/frieren/spritesheet.webp'
  try {
    const savedPetId = localStorage.getItem('currentPetId')
    // 旧版默认内置 '02'/'01' 现已废弃，回退到 frieren
    if (savedPetId && savedPetId !== '02' && savedPetId !== '01') {
      const savedPetsStr = localStorage.getItem('customPets')
      if (savedPetsStr) {
        const savedPets = JSON.parse(savedPetsStr)
        const found = savedPets.find((p: any) => p.id === savedPetId)
        if (found && found.preview) {
          // 旧目录分家前路径 /pet/xxx → /codex_pet/xxx(customPets 存的都是导入的 codex 桌宠)
          spritesheetPath = found.preview.startsWith('/pet/')
            ? found.preview.replace(/^\/pet\//, '/codex_pet/')
            : found.preview
        }
      }
    }
  } catch { /* fallback to default */ }

  // 端口早于「后端真的在监听」就交给前端了:先等它就绪,否则第一发贴图请求
  // 会撞上连接拒绝(表现就是桌宠空白 + console 里 Failed to fetch)
  await waitBackendReady()

  let texture: Texture | null = null
  // 记下初次加载用的 URL:不记的话第一次换肤时 unload 会因
  // loadedAssetUrl 为 null 而跳过,这张图集就永远留在 Pixi 缓存里。
  let initialAssetUrl = ''
  try {
    initialAssetUrl = assetUrl(spritesheetPath)
    texture = await loadWithRetry(() => Assets.load<Texture>(initialAssetUrl))
    // 尺寸不符同样会「加载成功」,但切出来是错位马赛克 —— 当作失败回退,不把坏皮肤播出去
    if (!fitsSheetContract(texture.width, texture.height)) {
      throw new Error(
        `尺寸 ${texture.width}x${texture.height} 不符切片契约 ` +
          `${SHEET_FRAME_W * SHEET_COLS}x${SHEET_FRAME_H * SHEET_MIN_ROWS}`,
      )
    }
  } catch (e) {
    // 加载失败（旧导入皮肤损坏/格式不支持/尺寸不符），回退到内置 frieren
    console.warn(`[pet] 加载 ${spritesheetPath} 失败，回退到 frieren`, e)
    spritesheetPath = '/codex_pet/frieren/spritesheet.webp'
    try { localStorage.setItem('currentPetId', 'frieren') } catch { /* ignore */ }
    initialAssetUrl = assetUrl(spritesheetPath)
    texture = await loadWithRetry(() => Assets.load<Texture>(initialAssetUrl)).catch(
      (e2) => {
        // 连内置皮肤都拿不到(后端没起来/资源缺失)。这里绝不能抛:onMounted 后面还有
        // ticker 兜底、桌宠 SSE、弹幕窗口要装,抛出去它们就全不执行了
        console.error('[pet] 内置皮肤也加载失败，桌面暂时留空:', e2)
        showBubble(t('home.skinLoadFailed'), 3000)
        return null
      },
    )
  }

  if (texture) {
    baseSource = texture.source as TextureSource
    // 与 loadPetTexture 对齐:初次加载也必须登记,否则首张图集卸载不掉
    loadedAssetUrl = initialAssetUrl
    applyPetScaleMode(currentPetStyle(spritesheetPath))
    const frames = getFrames(baseSource as TextureSource, ROWS.idle.row, ROWS.idle.frames)
    sprite = new AnimatedSprite(frames)
    sprite.animationSpeed = animationSpeedFor('idle')
    sprite.scale.set(1)
    sprite.loop = true
    sprite.play()

    app.stage.addChild(sprite)
  }
  // 遮挡时 WebView2 会停止投递 rAF → Pixi ticker 停摆 → 动画卡住。装一层兜底:
  // 检测到停摆就手动按 60Hz 推进 ticker,帧回来了再交还浏览器。
  tickerGuard = installTickerResilience(app.ticker)
  // 渲染遥测:暴涨现场只能在这几十秒里采到,提前开着
  stopRenderProbe = renderProbe.start()

  // 订阅后端 emit_pet_action → SSE,驱动远程动作(建连时会同步一次显示状态)
  void connectPetEvents()
  // 全屏弹幕窗不再开机就建：它是全屏透明 + alwaysOnTop，建着就得养一个
  // renderer（实测能涨到 8GB 量级）。改成「后端推来弹幕事件才建窗」（见
  // connectPetEvents 的 danmaku 分支），窗口屏上清空后自己 close()。

  // 监听弹幕开关变化:总开关关闭时关窗（开启时不用建，等下一条事件）
  try {
    unlistenDanmakuCfg = await listen<{ config?: { enabled?: boolean } }>(
      'danmaku-config-changed',
      (event) => {
        const enabled = event.payload?.config?.enabled
        if (enabled === false) {
          void closeDanmakuWindow()
        }
      },
    )
  } catch (e) {
    console.warn('[danmaku] config listen failed:', e)
  }

  // 弹幕窗挂载完成 → 把建窗期间暂存的事件补发。窗口可能有多个、
  // 也可能反复重建,所以这个监听必须常驻。
  try {
    unlistenDanmakuReady = await listen('danmaku-ready', () => {
      void danmakuQueue.markReady()
    })
  } catch (e) {
    console.warn('[danmaku] ready listen failed:', e)
  }

  // 主动搭话气泡被点击 → 打开聊天窗并带入上下文
  try {
    unlistenProactiveChat = await listen<{ text?: string; memory?: string }>(
      'proactive-open-chat',
      (event) => void openChatFromProactive(event.payload || {}),
    )
  } catch (e) {
    console.warn('[proactive] open-chat listen failed:', e)
  }

  // 聊天窗口通过 Tauri event 广播 Agent 生命周期,避免 thinking 动作只播放一遍。
  try {
    unlistenAgentStatus = await listen<{ status?: AgentStatus; bubble?: string }>(
      'agent-status',
      (event) => applyAgentStatus(event.payload),
    )
  } catch (e) {
    console.warn('[pet] failed to listen agent-status:', e)
  }

  // 工具进度 → 进度条行(行 6)。聊天窗每完成一个工具调用广播一次。
  try {
    unlistenAgentProgress = await listen<{ completed?: number; total?: number }>(
      'agent-progress',
      (event) => applyAgentProgress(event.payload || {}),
    )
  } catch (e) {
    console.warn('[pet] failed to listen agent-progress:', e)
  }

  // 订阅皮肤切换事件(Tauri 跨窗口)
  try {
    const { listen } = await import('@tauri-apps/api/event')
    unlistenPetSwitched = await listen<{
      petId: string
      petFolder: string
      spritesheetPath: string
      displayName: string
      style?: 'pixel' | 'smooth'
    }>('pet-switched', (event) => {
      void onPetSwitched(event.payload)
    })
  } catch (e) {
    console.warn('[pet] failed to listen pet-switched event:', e)
  }

  // 兜底:同源多 webview 的 localStorage 信号(skin 窗写入 petSwitchSignal)
  onPetStorage = (e: StorageEvent) => {
    if (e.key !== 'petSwitchSignal' || !e.newValue) return
    try {
      const payload = JSON.parse(e.newValue)
      if (payload?.spritesheetPath) {
        void onPetSwitched({
          petId: payload.petId || '',
          petFolder: payload.petFolder || '',
          spritesheetPath: payload.spritesheetPath,
          displayName: payload.displayName || payload.petId || '',
          style: payload.style,
        })
      }
    } catch (err) {
      console.warn('[pet] invalid petSwitchSignal:', err)
    }
  }
  window.addEventListener('storage', onPetStorage)
})

// 桌宠窗是常驻的,同样只在这里装哨兵。它不自动重载 —— 重载会打断
// 正在播的动作、把桌宠位置重置,动静太大;但越硬线时要真动手(停渲染保命),
// 否则 4GB 级暴涨会直接撞穿系统内存 —— 2026-12-13 就发生过:峰值 4.25GB
// 但哨兵只会 console.warn,用户毫无感觉。
let stopMemorySentinel: (() => void) | null = null
onMounted(() => {
  stopMemorySentinel = startMemorySentinel({
    window: 'home',
    autoReload: false,
    reportUrl: `${BACKEND_URL}/api/diagnostics/client-memory`,
    // 原生内存:JS 堆永远几十 MB,真正涨到 GB 级的是 renderer 私有提交。
    nativeUrl: `${BACKEND_URL}/api/diagnostics/native-mem`,
    // 采样加快到 10s:原生暴涨只持续几十秒,30s 一次会整段跨过去
    // (2026-12-13 那次 4.25GB 就是这样变成“从没发生过”的)
    intervalMs: 10_000,
    // 暴涨时才采得到现场:后端 1s 采样器会落盘证据,前端负责把那段渲染
    // 遥测补进去 —— 两边的数字只有时间轴对上才能定案。
    spikeUrl: `${BACKEND_URL}/api/diagnostics/mem-spike`,
    spikeTraceUrl: `${BACKEND_URL}/api/diagnostics/mem-spike/trace`,
    getRenderTrace: () => summarizeTrace(renderProbe.snapshot()),
    clearRenderTrace: () => renderProbe.clear(),
    // rAF 兜底激活中带 fallback=1;熄屏暂停中带 paused=1,便于日志指认
    tags: () => {
      const parts: string[] = []
      if (renderPaused) parts.push('paused=1')
      if (renderStopped) parts.push('stopped=1')
      if (tickerGuard?.isFallback()) parts.push('fallback=1')
      return parts.join(' ')
    },
    onWarn: () => console.warn('[mem] home 窗口内存偏高,建议重启 Symbix'),
    onHard: (sample) => {
      console.warn('[mem] home 窗口内存过高,停止渲染自保')
      stopPetRenderForMemory(sample.nativeMB ?? 0)
    },
  })
})

onUnmounted(() => {
  stopMemorySentinel?.()
  stopMemorySentinel = null
  stopRenderProbe?.()
  stopRenderProbe = null
  if (memoryReliefTimer) {
    clearTimeout(memoryReliefTimer)
    memoryReliefTimer = null
  }
  if (patrolTimer) {
    clearTimeout(patrolTimer)
    patrolTimer = null
  }
  stopPetEvents()
  if (bubbleClearTimer) {
    clearTimeout(bubbleClearTimer)
    bubbleClearTimer = null
  }
  endDragSession({ backToIdle: false, swallowClick: false })
  if (unlistenMoved) {
    unlistenMoved()
    unlistenMoved = null
  }
  if (unlistenPetSwitched) {
    unlistenPetSwitched()
    unlistenPetSwitched = null
  }
  if (unlistenDanmakuCfg) {
    unlistenDanmakuCfg()
    unlistenDanmakuCfg = null
  }
  if (unlistenDanmakuReady) {
    unlistenDanmakuReady()
    unlistenDanmakuReady = null
  }
  if (unlistenProactiveChat) {
    unlistenProactiveChat()
    unlistenProactiveChat = null
  }
  if (unlistenAgentStatus) {
    unlistenAgentStatus()
    unlistenAgentStatus = null
  }
  if (unlistenAgentProgress) {
    unlistenAgentProgress()
    unlistenAgentProgress = null
  }
  if (progressRestoreTimer) {
    clearTimeout(progressRestoreTimer)
    progressRestoreTimer = null
  }
  if (onPetStorage) {
    window.removeEventListener('storage', onPetStorage)
    onPetStorage = null
  }
  tickerGuard?.stop()
  tickerGuard = null
  app?.destroy(false)
})



</script>

<style scoped>
.pet-container {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.pet-root {
  width: 100vw;
  height: 100vh;
  background: transparent;
  position: relative;
  display: flex;
  align-items: flex-end;
  justify-content: center;
}

.pet-canvas {
  image-rendering: pixelated;
  cursor: pointer;
  position: relative;
  z-index: 1;
}

/* 气泡 */
.speech-bubble {
  position: absolute;
  bottom: calc(FRAME_H * 1.2px + 16px);
  left: 50%;
  transform: translateX(-50%);
  background: var(--bg-elevated);
  color: var(--text-primary);
  font-size: 13px;
  padding: 8px 14px;
  border-radius: var(--radius-lg, 12px);
  max-width: 240px;
  z-index: 10;
  border: 1px solid var(--accent-border);
  box-shadow: var(--shadow-md, 0 4px 12px rgba(0, 0, 0, 0.18));
  display: -webkit-box;
  -webkit-box-orient: vertical;
  line-clamp: 3;
  -webkit-line-clamp: 3;
  overflow: hidden;
  line-height: 1.45;
}
.speech-bubble::after {
  content: '';
  position: absolute;
  bottom: -6px;
  left: 50%;
  transform: translateX(-50%);
  width: 10px;
  height: 6px;
  background: var(--bg-elevated);
  clip-path: polygon(0 0, 100% 0, 50% 100%);
}

/* 右侧按钮列 */
.btn-col {
  display: flex;
  flex-direction: column;
  gap: 8px;
  position: relative;
  z-index: 10;
}

.icon-btn {
  width: 38px;
  height: 38px;
  border-radius: 50%;
  border: 1px solid var(--border);
  background: var(--activity-bar-bg);
  color: var(--accent-300, #F7A85B);
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: all var(--duration-fast, 120ms) var(--ease-standard, ease);
  pointer-events: auto;
  position: relative;
  z-index: 10;
}
.icon-btn:hover {
  background: var(--bg-elevated);
  color: var(--accent-500, #EF6B6E);
  border-color: var(--accent-border);
}
.icon-btn.danger:hover {
  background: rgba(211, 85, 90, 0.15);
  color: var(--error, #D3555A);
  border-color: rgba(211, 85, 90, 0.4);
}

/* 模式按钮 - 统一风格,颜色继承 icon-btn 默认 accent 色 */
.mode-btn {
  transition: all var(--duration-fast, 120ms) var(--ease-standard, ease);
}
.mode-btn:hover {
  background: var(--bg-elevated);
}

/* 气泡过渡动画 */
.bubble-enter-active, .bubble-leave-active { transition: all 0.25s ease; }
.bubble-enter-from, .bubble-leave-to { opacity: 0; transform: translateX(-50%) translateY(6px); }
</style>

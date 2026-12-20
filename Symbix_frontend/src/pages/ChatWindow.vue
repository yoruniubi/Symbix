<template>
  <div class="layout">
    <TitleBar />

    <ChatActivityBar
      :active-panel="activePanel"
      @toggle="togglePanel"
    />
    <div class="sidebar-container">
      <!-- Skill Panel -->
      <SkillPanel
        :active-panel="activePanel"
        :skill-list="skillList"
        :skill-tool-list="skillToolList"
        :refreshing="refreshingSkill"
        @update:active-panel="activePanel = $event"
        @open-add-chooser="openAddChooser"
        @remove-skill="removeSkill"
        @refresh-skill-list="refreshSkillList"
      />

      <NativeToolsPanel
        :active-panel="activePanel"
        :native-tool-list="nativeToolList"
        @update:active-panel="activePanel = $event"
      />

      <McpPanel
        :active-panel="activePanel"
        :mcp-server-groups="mcpServerGroups"
        :mcp-tool-list="mcpToolList"
        :expanded-mcp-servers="expandedMcpServers"
        :mcp-status-map="mcpStatusMap"
        :refreshing="refreshingMcp"
        @update:active-panel="activePanel = $event"
        @open-add-chooser="openAddChooser"
        @toggle-mcp-server="toggleMcpServer"
        @remove-mcp="removeMcp"
        @authorize-mcp="authorizeMcp"
        @refresh="handleMcpRefresh"
      />

      <!-- 文件浏览器:浏览本地文件 -->
      <FilePanel
        :active-panel="activePanel"
        @update:active-panel="activePanel = $event"
      />

      <!-- Checkpoint 时间线:Agents 行为回溯 -->
      <CheckpointPanel
        :active-panel="activePanel"
        :active-session-id="activeSessionId"
        @update:active-panel="activePanel = $event"
      />

      <ToolsRiskPanel
        :active-panel="activePanel"
        :active-session-id="activeSessionId"
        :native-tool-list="nativeToolList"
        :skill-tool-list="skillToolList"
        :mcp-tool-list="mcpToolList"
        :mcp-server-groups="mcpServerGroups"
        @update:active-panel="activePanel = $event"
      />

      <JobSchedulePanel
        :active-panel="activePanel"
        @update:active-panel="activePanel = $event"
        @ask-agent="handleAskAgent"
      />

      <!-- Session List (underneath, always present) -->
      <SessionList
        :sessions="sessions"
        :active-session-id="activeSessionId"
        @new-chat="newChat"
        @load-session="loadSession"
        @delete-session="deleteSession"
        @rename-session="renameSession"
      />
    </div>

    <!-- Main Chat Area -->
    <div class="chat-area">
      <!-- Welcome Screen -->
      <ChatWelcome
        v-if="messages.length === 0"
        :greeting="greeting"
        @quick-send="sendQuick"
      />

      <!-- Message List -->
      <div class="message-list" ref="messageListRef" v-else>
        <!-- 更早的历史默认**不挂载**（v-if），只留一行「展开」按钮。
             一条消息实测约 230 个 DOM 节点（工具卡片 + SVG 图标 + 代码块），
             50 轮就是 1 万多个节点、且随对话无限增长 —— 这是聊天窗内存随
             对话次数线性上涨的主因。点一下按钮就能把这批重新挂回来。
             v-for + v-if 不能写在同一个元素上，所以用 template 包一层。 -->
        <button
          v-if="hiddenHistoryCount > 0"
          class="history-collapsed-bar"
          type="button"
          @click="revealAllHistory"
        >
          {{ t('chat.revealHistory', { n: hiddenHistoryCount }) }}
        </button>
        <template v-for="(msg, idx) in messages" :key="msg.uid ?? idx">
          <ChatMessage
            v-if="idx >= historyCutoff"
            :msg="msg"
            :final="!(loading && msg.role === 'assistant' && idx === messages.length - 1)"
            :preview="idx >= messages.length - PREVIEW_TAIL"
            :read-aloud="readAloud"
            v-show="!hideDuringLoading(msg)"
            @edit="onMsgEdit(msg, $event)"
            @approve="onMsgApprove(msg, $event)"
            @answer="onMsgAnswer(msg, $event)"
            @retry="onMsgRetry(msg)"
            @speak="onMsgSpeak(msg)"
          />
        </template>
        <div v-if="loading && messages[messages.length - 1]?.role === 'assistant'"
            v-show="hideDuringLoading(messages[messages.length - 1])"
            class="loading-row">
          <div class="loading-bubble">
            <span class="loading-dot"></span>
            <span class="loading-dot"></span>
            <span class="loading-dot"></span>
          </div>
        </div>
      </div>

      <!-- Alert -->
      <n-alert v-if="!hasApiKey" type="warning" style="margin-bottom: 12px;" closable>
        {{ $t('chat.noApiKey') }}
      </n-alert>

      <!-- token 用量:最近一轮 + 本会话累计,hover 看明细;点按钮看日/周/月汇总 -->
      <!-- 注意:末轮明细(lastUsage)与累计(sessionUsage)任一存在就显示,切回老会话只有累计也不至于整行消失 -->
      <div v-if="usageLine || usageSessionLine" class="usage-line" :title="usageDetail">
        <span class="usage-main">{{ usageLine }}</span>
        <span v-if="usageSessionLine" class="usage-session">{{ usageSessionLine }}</span>
        <button class="usage-detail-btn" @click="showUsageModal = true">
          {{ $t('chat.usageDetailBtn') }}
        </button>
      </div>

      <!-- Chat Input -->
      <ChatInput
        ref="chatInputRef"
        :loading="loading"
        :model-options="modelOptions"
        :current-model="currentModel"
        :session-id="activeSessionId"
        @send="sendMessage"
        @update:model="setModel"
        @stop="handleStopGeneration"
        @reserve-session="pendingSessionId = $event"
        @queued="handleQueuedMessage"
      />
    </div>

    <!-- 添加 Skill 弹窗:GitHub 安装 / 自定义创建 -->
    <AddSkillModal
      :show="showAddSkillModal"
      :creating="creatingSkill"
      :mode="skillAddMode"
      :form="skillForm"
      @update:show="showAddSkillModal = $event"
      @update:mode="skillAddMode = $event"
      @submit="submitCreateSkill"
    />
    <UsageDetailModal v-model:show="showUsageModal" />

    <!-- 添加 MCP 弹窗:远程 URL / 本地 npm -->
    <AddMcpModal
      :show="showAddMcpModal"
      :installing="installingMcp"
      :oauth-waiting="oauthWaiting"
      :mode="mcpAddMode"
      :form="mcpForm"
      @update:show="showAddMcpModal = $event"
      @update:mode="mcpAddMode = $event"
      @submit="submitInstallMcp"
      />

  </div>
</template>

<script setup lang="ts">
import SkillPanel from '@/components/panels/SkillPanel.vue'
import McpPanel from '@/components/panels/McpPanel.vue'
import FilePanel from '@/components/panels/FilePanel.vue'
import NativeToolsPanel from '@/components/panels/NativeToolsPanel.vue'
import CheckpointPanel from '@/components/panels/CheckpointPanel.vue'
import ToolsRiskPanel from '@/components/panels/ToolsRiskPanel.vue'
import JobSchedulePanel from '@/components/panels/JobSchedulePanel.vue'
import ChatActivityBar from '@/components/ChatActivityBar.vue'
import { ref, computed, nextTick, onMounted, onBeforeUnmount, watch } from 'vue'
import { useMessage } from 'naive-ui'
import TitleBar from '@/components/TitleBar.vue'
import SessionList from '@/components/SessionList.vue'
import ChatMessage from '@/components/ChatMessage.vue'
import ChatInput from '@/components/ChatInput.vue'
import { fmtTokens } from '@/utils/tokenFmt'
import ChatWelcome from '@/components/ChatWelcome.vue'
import AddSkillModal from '@/components/AddSkillModal.vue'
import UsageDetailModal from '@/components/UsageDetailModal.vue'
import AddMcpModal from '@/components/AddMcpModal.vue'
import { useSettings } from '@/composables/useSettings'
import { useUpdateCheck } from '@/composables/useUpdateCheck'
import { useApiClient } from '@/composables/useApiClient'
import { fetch } from '@tauri-apps/plugin-http'
import { useI18n } from 'vue-i18n'
const { t } = useI18n()
const messageUi = useMessage()
const { settings, loadSettings, saveSettings, syncFromBackend, backendHasKey } = useSettings()
const { startupCheck } = useUpdateCheck()
const { fetchModels, chatCompletion } = useApiClient()
const hello_list = [t('home.petGreeting'), t('home.petGreetingWelcome'), t('home.petGreetingHelp'), t('home.petGreetingChat'), t('home.petGreetingList')]
const greeting = hello_list[Math.floor(Math.random() * hello_list.length)]
import { useChatStore, mapBackendSteps, clampToolResult, clampToolArguments, TOOL_ARGS_KEEP } from '@/composables/useChatStore'
import { parseSessionMarkdown } from '@/utils/sessionMarkdown'
import { startMemorySentinel } from '@/utils/memorySentinel'
import { notifyTaskComplete } from '@/composables/useNotify'
import { safeLog } from '@/utils/logMask'
import { feedSpeechSentence, flushSpeechSentence, replaySpeak, speakStart, stopSpeak } from '@/utils/backend'
import { useReadAloud } from '@/composables/useReadAloud'
import { emit as emitTauri } from '@tauri-apps/api/event'
import { listen as listenTauri } from '@tauri-apps/api/event'
const { messages, sessions, hydrated, hydrateSessions, activeSessionId, persistError, persistSessions, getActiveSession } = useChatStore()
/** 只有最近这么多条消息加载图片预览;更早的关掉,避免几百个 Blob 常驻内存 */
const PREVIEW_TAIL = 16

/** 默认挂载最近多少条消息，更早的不挂载（只用一行按钮代表）。
 *
 *  为什么要有：一条消息实测约 230 个 DOM 节点（工具卡片、SVG 图标、代码块、
 *  产物卡片……），而消息列表从不虚拟化。50 轮对话下来 1 万多个节点常驻，
 *  DOM 的内存大头记在 Blink 的 C++ 侧，`performance.memory` 只看 JS 堆，
 *  所以哨兵日志里 heap 一直 20~45MB 很健康，实际内存却在涨。
 *
 *  30 条足够覆盖正常回看的需求（约 7 屏），超出的折起来。 */
const HISTORY_TAIL = 30

/** 用户点了「展开更早的」之后置 true，本会话内不再折叠 */
const historyExpanded = ref(false)

/** 已经确认折叠到的位置（只增不减）。
 *
 *  为什么不直接用 messages.length - HISTORY_TAIL：那个值每来一条新消息就 +1，
 *  于是最老的一条会被悄悄卸载。用户正往上翻着历史看，头顶的内容就会凭空
 *  消失、整屏上移 —— 这比多占点内存难受得多。
 *  所以这里用一个「冻结」的下标：只有确认用户正贴着底部时才推进它。 */
const historyCutoffLocked = ref(0)

/** 第一条「要挂载」的消息下标：小于它的一律不渲染 */
const historyCutoff = computed(() =>
  historyExpanded.value ? 0 : historyCutoffLocked.value,
)

/** 有多少条被折叠掉了（0 表示不显示那条按钮） */
const hiddenHistoryCount = computed(() => historyCutoff.value)

/** 用户是不是贴着底部（留 80px 容差，避免平滑滚动途中误判） */
function isNearBottom(): boolean {
  const el = messageListRef.value
  if (!el) return true
  return el.scrollHeight - el.scrollTop - el.clientHeight < 80
}

/** 在「用户没在看上面」的前提下推进折叠。
 *
 *  调用点：消息数变化后。用户滚上去了就一动不动，等他回到底部再收。 */
function syncHistoryCutoff() {
  if (historyExpanded.value) return
  // 人还在上面看历史：这一轮先不折，否则他眼前的内容会突然少一截
  if (!isNearBottom()) return
  const want = Math.max(0, messages.value.length - HISTORY_TAIL)
  if (want > historyCutoffLocked.value) historyCutoffLocked.value = want
}

/** 展开全部历史。展开瞬间 scrollHeight 会暴涨，滚到底部免得停在中间。 */
function revealAllHistory() {
  historyExpanded.value = true
  void nextTick(() => scrollToBottom(true))
}

// 消息条数变了（新消息 / 切会话 / 删除）就重算一次折叠位置。
// 放在 watch 而非 computed 里，是为了能读 isNearBottom()（要访问真实 DOM）。
watch(
  () => messages.value.length,
  () => {
    void nextTick(() => syncHistoryCutoff())
  },
  { immediate: true },
)

// 切会话必须把折叠状态清零：否则上一个会话的 cutoff 会被带到新会话上，
// 而新会话消息更少 —— 结果整个对话被折叠成一行「展开更早的」按钮。
watch(activeSessionId, () => {
  historyExpanded.value = false
  historyCutoffLocked.value = 0
  void nextTick(() => syncHistoryCutoff())
})
const loading = ref(false)
const messageListRef = ref<HTMLElement | null>(null)
const abortController = ref<AbortController | null>(null)
const pendingSessionId = ref<string>('')
/** 排队的插话:流结束/无流可注入时存这里,轮末自动作为下一条消息发出 */
const queuedMessages = ref<string[]>([])
const { readAloud } = useReadAloud()
let userAborted = false

/** SSE 静默超过这么多秒:文案从「正在生成」换成「已等待 Ns」 */
const STREAM_IDLE_SOFT_SEC = 20

const STREAM_IDLE_HARD_SEC = 1800


function toolResultFailed(content: unknown): boolean {
  const text = typeof content === 'string' ? content.trim() : ''
  if (!text) return false
  return /^(?:\[?Error\]?\b|工具执行异常|工具执行失败)/i.test(text)
}

function watchStreamIdle(
  onTick: (sec: number) => void,
  onStall: () => void,
): { touch: () => void; stop: () => void } {
  let sec = 0
  const timer = window.setInterval(() => {
    sec += 1
    onTick(sec)
    if (sec >= STREAM_IDLE_HARD_SEC) {
      clearInterval(timer)
      onStall()
    }
  }, 1000)
  return {
    touch: () => {
      sec = 0
      onTick(0)
    },
    stop: () => clearInterval(timer),
  }
}
let ttsStreaming = false
interface Skill {
  name: string
  display_name: string
  description: string
  trigger_keywords: string[]
}

const skillList = ref<Skill[]>([])
const skillToolList = ref<any[]>([])
const activePanel = ref<'files' | 'skill' | 'mcp' | 'native_tools' | 'checkpoint' | 'risk' | 'jobs' | null>(null)
const modelOptions = ref<{ label: string; value: string }[]>([])
const currentModel = ref('gpt-4o-mini')
const mcpConfigData = ref<any>(null)
const mcpToolList = ref<{ type: string; function: { name: string; description: string; parameters: any } }[]>([])
const mcpServerGroups = ref<{ server_id: string; tool_count: number; tools: any[]; error?: string; url?: string }[]>([])
const expandedMcpServers = ref<Set<string>>(new Set())
const nativeToolList = ref<{ type: string; function: { name: string; description: string; parameters: any } }[]>([])
// 用于给聊天输入框预填内容(定时任务面板的「让 Agent 帮我建」)
const chatInputRef = ref<any>(null)

// ── token 用量(后端 done 事件带的估算值;仅展示,不参与业务)──
interface TokenUsage {
  system: number
  tools: number
  history: number
  output: number
  prompt: number
  total: number
  tool_count: number
  message_count: number
  estimated: boolean
  upstream?: { prompt_tokens?: number; completion_tokens?: number; total_tokens?: number }
}
const lastUsage = ref<TokenUsage | null>(null)
const sessionUsage = ref({ prompt: 0, output: 0, calls: 0, tools: 0 })

const usageLine = computed(() => {
  const u = lastUsage.value
  if (!u) return ''
  return t('chat.usageLine', { up: fmtTokens(u.prompt), down: fmtTokens(u.output), tools: fmtTokens(u.tools) })
})

const usageSessionLine = computed(() => {
  const s = sessionUsage.value
  if (!s.calls) return ''
  return t('chat.usageSession', { up: fmtTokens(s.prompt), down: fmtTokens(s.output), calls: s.calls })
})

const usageDetail = computed(() => {
  const u = lastUsage.value
  if (!u) return ''
  const lines = [
    t('chat.usageDetailSystem', { n: u.system }),
    t('chat.usageDetailTools', { n: u.tools, count: u.tool_count, msgs: u.message_count }),
    t('chat.usageDetailHistory', { n: u.history }),
    t('chat.usageDetailOutput', { n: u.output }),
    t('chat.usageDetailTotal', {
      n: u.total, up: sessionUsage.value.prompt, down: sessionUsage.value.output, calls: sessionUsage.value.calls,
    }),
  ]
  const up = u.upstream
  if (up && (up.prompt_tokens || up.completion_tokens || up.total_tokens)) {
    lines.push(t('chat.usageDetailUpstream', {
      p: up.prompt_tokens ?? '-', c: up.completion_tokens ?? '-', t: up.total_tokens ?? '-',
    }))
  }
  return lines.join('\n')
})

/**
 * 切回会话时从后端 usage 库还原 usage 行(末轮明细 + 会话累计)。
 * 后端没记录(功能上线前的老会话)则静默保持空 —— usage 行不显示。
 */
async function restoreUsage(sessionId: string): Promise<void> {
  try {
    const res = await fetch(`${BACKEND_URL}/usage/session?session_id=${encodeURIComponent(sessionId)}`)
    if (!res.ok) return
    // 响应回来时用户可能已切走,只认当前会话的数据
    if (activeSessionId.value !== sessionId) return
    const data = await res.json()
    const last = data?.last as TokenUsage | null
    const total = data?.total as { prompt: number; output: number; calls: number } | null
    if (last && typeof last.total === 'number' && last.total > 0) lastUsage.value = last
    if (total && total.calls > 0) {
      sessionUsage.value = {
        prompt: total.prompt || 0,
        output: total.output || 0,
        tools: (last?.tools as number) || 0,
        calls: total.calls || 0,
      }
    }
  } catch { /* 静默:恢复失败只影响展示 */ }
}

/** 记一轮用量:最近一轮明细 + 会话累计(切换会话时清零) */
function recordUsage(usage?: TokenUsage | null) {
  if (!usage) return
  // 只认后端 build_usage_payload 的四块估算(prompt/output/tools 都是数字)。
  // 上游原始 usage(prompt_tokens/completion_tokens)形状不同,当真会显示成 ↑0 ↓0。
  if (typeof usage.prompt !== 'number' && typeof usage.tools !== 'number') return
  lastUsage.value = usage
  sessionUsage.value = {
    prompt: sessionUsage.value.prompt + (usage.prompt || 0),
    output: sessionUsage.value.output + (usage.output || 0),
    tools: usage.tools || sessionUsage.value.tools,
    calls: sessionUsage.value.calls + 1,
  }
}

function resetUsage() {
  lastUsage.value = null
  sessionUsage.value = { prompt: 0, output: 0, calls: 0, tools: 0 }
}
// 前端没填密钥但后端 providers.json 有 → 不报警(后端会自动兜底用它的 key)
const hasApiKey = computed(() => !!settings.value.apiKey || backendHasKey.value)

// 添加 Skill / MCP 弹窗
const showAddSkillModal = ref(false)
// token 用量弹窗
const showUsageModal = ref(false)
const showAddMcpModal = ref(false)
/** OAuth 浏览器授权等待中(弹窗内显示提示) */
const oauthWaiting = ref(false)
const creatingSkill = ref(false)
const installingMcp = ref(false)
const skillAddMode = ref<'github' | 'custom'>('github')
const mcpAddMode = ref<'raw' | 'remote'>('raw')
const mcpStatusMap = ref<Record<string, { status: string; tools_count?: number; error?: string; transport?: string }>>({})
const refreshingMcp = ref(false)
const refreshingSkill = ref(false)
// MCP 连接状态 5 分钟周期检测定时器（静默刷新；仅在"由 OK 变 OFFLINE"时 toast 一次）
const MCP_CHECK_INTERVAL = 5 * 60 * 1000
let mcpCheckTimer: ReturnType<typeof setInterval> | null = null
const skillForm = ref({
  skill_name: '',
  display_name: '',
  description: '',
  purpose: '',
  instructions: '',
  repo_url: '',
  branch: '',
  overwrite: false,
  cli_package: '',
})
const mcpForm = ref({
  server_id: '',
  package_name: '',
  argsText: '',
  url: '',
  transport: 'streamable_http',
  apiKey: '',
  headersText: '',
  rawJson: '',
})

/**
 * 定时任务面板的「让 Agent 帮我建」:关掉面板、把模板话预填进聊天输入框。
 * 只填不发 —— 用户自己补完再按发送。
 */
function handleAskAgent(draft: string) {
  activePanel.value = null
  nextTick(() => chatInputRef.value?.fillText?.(draft))
}

function openAddChooser(kind: 'skill' | 'mcp') {
  if (kind === 'skill') {
    skillAddMode.value = 'github'
    showAddSkillModal.value = true
  } else {
    mcpAddMode.value = 'raw'
    showAddMcpModal.value = true
  }
}

/**
 * 静默拉取 MCP 连接状态。
 * - silent=true（定时/手动刷新默认）：不弹 toast，只在"从 connected 变成非 connected"
 *   时才 toast 一次，避免周期打扰。
 * - silent=false：复用原 toast 语义，用于首次加载出错时提示开发调试。
 */
async function refreshMcpStatus(silent = true) {
  const prevStatus: Record<string, string> = {}
  for (const [id, info] of Object.entries(mcpStatusMap.value)) {
    prevStatus[id] = info?.status || ''
  }
  try {
    const res = await fetch(`${BACKEND_URL}/mcp/test`)
    if (!res.ok) return
    const data = await res.json()
    mcpStatusMap.value = data.servers || {}
    if (silent) {
      // 仅在"由 OK 变 OFFLINE/error"时提示一次
      for (const [id, info] of Object.entries(mcpStatusMap.value)) {
        const was = prevStatus[id]
        const now: string = (info as any)?.status || ''
        if (was === 'connected' && now && now !== 'connected') {
          messageUi.warning(t('mcpPanel.silentOffline', { id }))
        }
      }
    }
  } catch {}
}

/** MCP 面板刷新按钮处理：转图标，同步刷新 server/tool 列表与状态。 */
async function handleMcpRefresh() {
  if (refreshingMcp.value) return
  refreshingMcp.value = true
  try {
    await refreshMcpPanel(false) // 手动刷新，显示 toast
  } finally {
    refreshingMcp.value = false
  }
}

async function removeMcp(serverId: string) {
  try {
    const res = await fetch(`${BACKEND_URL}/mcp/servers/${encodeURIComponent(serverId)}`, { method: 'DELETE' })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) throw new Error(data.detail || data.message || `HTTP ${res.status}`)
    messageUi.success(data.message || t('mcpPanel.removeSuccess', { serverId }))
    await refreshMcpPanel()
  } catch (e: any) {
    messageUi.error(t('mcpPanel.removeFail', { msg: e.message || e }))
  }
}

async function authorizeMcp(serverId: string) {
  try {
    const res = await fetch(`${BACKEND_URL}/mcp/oauth/authorize/${encodeURIComponent(serverId)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) throw new Error(data.detail || data.message || `HTTP ${res.status}`)
    messageUi.info(data.message || t('mcpPanel.authorizePrompt'))
    // 浏览器授权需要用户操作,轮询等待后台任务完成
    oauthWaiting.value = true
    const pollResult = await waitOauthConnect(serverId)
    oauthWaiting.value = false
    if (pollResult === 'ok') {
      messageUi.success(t('addMcpModal.oauthDone'))
    } else {
      messageUi.warning(t('addMcpModal.oauthError', { msg: pollResult || t('mcpPanel.statusOffline') }))
    }
    await refreshMcpPanel()
  } catch (e: any) {
    messageUi.error(t('mcpPanel.authorizeFail', { msg: e.message || e }))
  }
}

async function removeSkill(skillName: string) {
  try {
    const res = await fetch(`${BACKEND_URL}/skills/${encodeURIComponent(skillName)}`, { method: 'DELETE' })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) throw new Error(data.detail || data.message || `HTTP ${res.status}`)
    messageUi.success(data.message || t('skillPanel.deleteSuccess', { name: skillName }))
    await refreshSkillList()
  } catch (e: any) {
    messageUi.error(t('skillPanel.deleteFail', { msg: e.message || e }))
  }
}



// localStorage 只有 5MB,长会话撞线会让历史悄无声息地存不进去。
// 这里只提示一次(直到恢复正常),避免每轮刷屏。
let persistWarned = false
watch(persistError, (err) => {
  if (!err) {
    persistWarned = false
    return
  }
  if (persistWarned) return
  persistWarned = true
  messageUi.warning(t('chat.persistFailed'), { duration: 8000 })
})

// 监听 settings 变化,同步 currentModel
watch(() => settings.value.model, (newModel) => {
  if (newModel) currentModel.value = newModel
}, { immediate: true })

// 自动持久化 sessions 到 localStorage。
//
// 两个坑叠在一起,曾把 home 窗拖到 4GB 以上(VA 分桶实测 5000+ 个 1.8MB 块):
// 1) 这是 deep watch。流式期间每个 delta 都会改 msg.content → 每个 delta 触发一次
//    JSON.stringify(整份会话列表)。长会话(带 steps / 网页 HTML 结果)一份就 1.8MB,
//    上游慢输出时能到十几次/秒,纯分配 20MB+/s。
// 2) localStorage 同源跨窗口共享。每次 setItem,Chromium 都要把新值作为
//    StorageEvent.newValue 广播给同源的其他 webview —— home 窗注册了 storage
//    监听,于是它什么都没干,却被塞进一串 1.8MB 的字符串。
// 所以这里改成:debounce + 流式期间不落盘,一轮结束再统一写一次。
const PERSIST_DEBOUNCE_MS = 1200
/** 流式期间最长不落盘时间:一轮跑几分钟时万一崩了也不至于丢光 */
const PERSIST_MAX_WAIT_MS = 15_000
let persistTimer: ReturnType<typeof setTimeout> | null = null
let lastPersistAt = Date.now()

function cancelPendingPersist() {
  if (persistTimer !== null) {
    clearTimeout(persistTimer)
    persistTimer = null
  }
}

watch(sessions, () => {
  // 会话还没从 IndexedDB 读回来:此时的 sessions 是空数组,写盘会把历史冲掉
  if (!hydrated.value) return
  cancelPendingPersist()
  persistTimer = setTimeout(() => {
    persistTimer = null
    // 还在流式:只有距上次落盘超过 PERSIST_MAX_WAIT_MS 才真的写
    if (loading.value && Date.now() - lastPersistAt < PERSIST_MAX_WAIT_MS) return
    lastPersistAt = Date.now()
    persistSessions()
  }, PERSIST_DEBOUNCE_MS)
}, { deep: true })

// 流式结束时立刻补一次,不等 debounce
watch(loading, (now, before) => {
  if (before && !now) {
    cancelPendingPersist()
    lastPersistAt = Date.now()
    // 会话还没读回来时写盘会把历史冲掉
    if (hydrated.value) persistSessions()
  }
})

onMounted(async () => {
  loadSettings()
  // 后端 providers.json 里已有配置时补齐前端空缺(baseUrl/model),密钥不回传
  await syncFromBackend()
  // 版本更新：自动检查放在聊天窗（正常尺寸窗口），发现新版开独立更新窗口；
  // 桌宠主窗(280x260 透明)和弹幕窗不参与
  void startupCheck()
  currentModel.value = settings.value.model || 'gpt-4o-mini'

  // 会话内容存在 IndexedDB,读回来是异步的 —— 必须先等它,否则下面
  // 挑会话时 sessions 还是空的,冷启动会看到空历史。
  await hydrateSessions()

  // 冷启动 / 窗口重建后 messages 是空的,恢复上次正在看的那个会话。
  // activeSessionId 已落盘,但会话可能被删了 —— 那种情况清掉它(否则之后发消息
  // 会往一个不存在的 session 里写),再退到最近一个会话。
  let restoredSession = false
  if (!messages.value.length) {
    const wanted = activeSessionId.value
      ? sessions.value.find(s => s.id === activeSessionId.value)
      : null
    if (!wanted && activeSessionId.value) activeSessionId.value = null
    const target = wanted || sessions.value[0]
    if (target) {
      // loadSession 内部已经 syncPendingApprovals 过一次,别重复发请求
      loadSession(target.id)
      restoredSession = true
    }
  }
  // 冷启动恢复的会话同样可能带着过期审批卡
  if (!restoredSession && activeSessionId.value) void syncPendingApprovals(activeSessionId.value)
  // 尝试获取模型列表
  if (settings.value.apiKey && settings.value.baseUrl) {
    try {
      const models = await fetchModels(settings.value.apiKey, settings.value.baseUrl)
      modelOptions.value = models.map(m => ({ label: m, value: m }))
    } catch { /* silent */ }
  }
  if (modelOptions.value.length === 0 && currentModel.value) {
    modelOptions.value = [{ label: currentModel.value, value: currentModel.value }]
  }

  // 检测是否有从 SkinWindow 传来的预设皮肤生成消息
  // 新窗口：从 localStorage 反序列化读取；老已开窗口：Tauri 事件補发
  consumeSkinGenFromLS()

  // Tauri 事件监听：现有窗口收不到 onMounted，需事件補发
  // listen 一次：handler 立即生效，Promise 返回值 = UnlistenFn
  listenTauri<any>('skin-gen-request', (event: any) => {
    handleSkinGenPayload(event.payload)
  }).then((un) => {
    unlistenSkinGen = un
  }).catch(() => {})

  // 主动搭话气泡点击 → Home 打开本窗口并补发种子:把搭话内容作为「它先开口」的
  // assistant 气泡进会话,输入框留空由用户自己接话(那是它说的话,不该替用户开口)
  listenTauri<any>('proactive-chat-seed', (event: any) => {
    const seed = event.payload || {}
    const line = String(seed.text || '').trim()
    if (!line) return
    // Home 侧不知道本窗什么时候才注册好监听,所以同一个种子会重发几次(带同一个 ts)。
    // 这里只认第一次:否则一次点击会插入好几条一模一样的搭话气泡。
    const ts = Number(seed.ts) || 0
    if (ts && ts === lastProactiveSeedTs) {
      ackProactiveSeed(ts)
      return
    }
    if (ts) lastProactiveSeedTs = ts
    // 兜底去重:窗口在重发窗口期内被重建(计数器归零)、或同一条搭话被点两次时,ts 挡不住。
    // 只要「最后一条就是这句搭话」且是刚插的,就不再插第二条(30s 外允许同句重复出现)。
    const lastMsg = messages.value[messages.value.length - 1]
    if (
      lastMsg && lastMsg.role === 'assistant' && lastMsg.proactive
      && String(lastMsg.content || '').trim() === line
      && Date.now() - lastProactivePushAt < 30000
    ) {
      ackProactiveSeed(ts)
      return
    }
    // 无活跃会话时先建一个,保证气泡有落点且后续用户发言归入同一会话
    if (!activeSessionId.value) {
      const newId = crypto.randomUUID()
      pendingSessionId.value = ''
      sessions.value.unshift({
        id: newId,
        title: line.slice(0, 20).replace(/[\\/:*?"<>|]/g, '') || t('chat.newChatTitle'),
        messages: [],
        titleGenerated: false,
      })
      activeSessionId.value = newId
    }
    messages.value.push({
      role: 'assistant',
      content: line,
      uid: crypto.randomUUID(),
      proactive: true,   // 标记为搭话气泡(非回复),前端可按需区分样式
    })
    lastProactivePushAt = Date.now()
    // 必须把 messages 回写进 session:侧边历史列表读的是 session.messages,
    // 只 persistSessions() 会把「只有一条搭话」的会话存成空会话(点进去是欢迎页)。
    const active = sessions.value.find(s => s.id === activeSessionId.value)
    if (active) active.messages = [...messages.value]
    persistSessions()
    ackProactiveSeed(ts)
    void nextTick(() => scrollToBottom())
    // 同步写进后端会话记忆:否则用户接话时模型不知道它刚说过这句
    fetch(`${BACKEND_URL}/companion/proactive/seed`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: activeSessionId.value, text: line }),
    }).catch(() => {})
  }).then((un) => {
    unlistenProactiveSeed = un
  }).catch(() => {})

  // 启动 MCP 连接状态周期检测（5 分钟一次，静默刷新）
  refreshMcpStatus(true)
  mcpCheckTimer = setInterval(() => refreshMcpStatus(true), MCP_CHECK_INTERVAL)
})

// 长时间开着这个窗口,renderer 的堆会一路涨(实测到 GB 级)。
// 越线先提示,再往上就在「没有正在流式对话」时自动重载 —— 会话正文已双写
// (localStorage + 后端 Markdown),重载不会丢已落盘的内容。
let stopMemorySentinel: (() => void) | null = null
onMounted(() => {
  stopMemorySentinel = startMemorySentinel({
    window: 'chat',
    messages: () => messages.value.length,
    canReload: () => !loading.value,
    reportUrl: `${BACKEND_URL}/api/diagnostics/client-memory`,
    // 只看原生私有提交做阈值判断 —— JS 堆这个窗口也就几十 MB，
    // 之前按堆设的 1200/2500MB 永远不会触发，等于没有兜底。
    nativeUrl: `${BACKEND_URL}/api/diagnostics/native-mem`,
    onWarn: () => messageUi.warning(t('chat.memoryHigh'), { duration: 10000 }),
    onHard: () => messageUi.warning(t('chat.memoryCritical'), { duration: 8000 }),
  })
})

onBeforeUnmount(() => {
  cancelPendingPersist()
  stopMemorySentinel?.()
  stopMemorySentinel = null
  if (mcpCheckTimer) {
    clearInterval(mcpCheckTimer)
    mcpCheckTimer = null
  }
  if (unlistenSkinGen) {
    unlistenSkinGen()
    unlistenSkinGen = null
  }
  if (unlistenProactiveSeed) {
    unlistenProactiveSeed()
    unlistenProactiveSeed = null
  }
})
async function refreshSkillList() {
  if (refreshingSkill.value) return
  refreshingSkill.value = true
  try {
    const res = await fetch('http://127.0.0.1:8000/skills', {
      method: 'GET',
      headers: { 'Content-Type': 'application/json' },
    })
    if (res.ok) {
      const data = await res.json()
      skillList.value = data.skills || []
      messageUi.success(t('skillPanel.refreshSuccess'))
    } else {
      messageUi.error(t('skillPanel.fetchFail', { status: res.status }))
    }
  } catch (err: any) {
    console.error('获取Skill列表失败:', err)
    messageUi.error(t('skillPanel.fetchFailDetail', { msg: err.message || err }))
  }
  // 同时刷新 skill 工具列表
  try {
    const res = await fetch('http://127.0.0.1:8000/skills/tools')
    if (res.ok) {
      const data = await res.json()
      skillToolList.value = data.tools || []
    }
  } catch {}
  refreshingSkill.value = false
}
/**
 * 面板数据请求:统一超时 + HTTP 状态检查。
 *
 * 原来各分支直接 `await fetch(...)` 再 `res.json()`:
 * 接口 404/500 时 data.skills 是 undefined,列表被清空且没有任何提示
 * (用户只看到「列表刷不出来」);后端或系统代理卡住时 fetch 不返回,
 * 面板会一直空白。
 */
async function fetchPanelJson<T = any>(path: string, timeoutMs = 8000): Promise<T | null> {
  try {
    const res = await fetch(path, { signal: AbortSignal.timeout(timeoutMs) })
    if (!res.ok) {
      console.warn(`[panel] ${path} → HTTP ${res.status}`)
      return null
    }
    return (await res.json()) as T
  } catch (err) {
    console.warn(`[panel] ${path} 请求失败:`, err)
    return null
  }
}

async function togglePanel(panel: 'files' | 'skill' | 'mcp' | 'native_tools' | 'checkpoint' | 'risk' | 'jobs') {
  console.log('🟡 togglePanel called', panel)
  // 如果当前已经是激活状态,点击则是关闭,不需要请求
  if (activePanel.value === panel) {
    activePanel.value = null
    return
  }

  activePanel.value = panel

  // 根据打开的面板动态请求后端 FastAPI
  if (panel === 'skill') {
    // 对应你的 FastAPI: @app.get("/skills")
    const data = await fetchPanelJson('http://127.0.0.1:8000/skills')
    if (data?.skills) {
      skillList.value = data.skills
    } else {
      messageUi.error(t('skillPanel.fetchFailShort'))
    }
  } else if (panel === 'native_tools') {
    const data = await fetchPanelJson('http://127.0.0.1:8000/native/tools')
    if (data?.tools) {
      nativeToolList.value = data.tools
    } else {
      messageUi.error(t('nativeToolsPanel.fetchFail'))
    }
  } else if (panel === 'mcp') {
    const cfg = await fetchPanelJson('http://127.0.0.1:8000/mcp/config')
    if (cfg) {
      mcpConfigData.value = cfg
    } else {
      messageUi.error(t('mcpPanel.fetchConfigFail'))
    }
    const mcpTools = await fetchPanelJson('http://127.0.0.1:8000/mcp/tools', 15000)
    if (mcpTools?.tools) mcpToolList.value = mcpTools.tools
    // 按 server 分组获取 + 状态
    await refreshMcpPanel()
  } else if (panel === 'risk') {
    // 风险面板需要全部真实工具全集(native + skill + mcp),先预取再交给面板
    try {
      const res = await fetch('http://127.0.0.1:8000/native/tools')
      if (res.ok) {
        const data = await res.json()
        nativeToolList.value = data.tools || []
      }
    } catch (err) {
      console.log('预取 Native 工具失败:', err)
    }
    try {
      const res = await fetch('http://127.0.0.1:8000/skills/tools')
      if (res.ok) {
        const data = await res.json()
        skillToolList.value = data.tools || []
      }
    } catch (err) {
      console.log('预取 Skill 工具失败:', err)
    }
    try {
      const res = await fetch('http://127.0.0.1:8000/mcp/tools')
      if (res.ok) {
        const data = await res.json()
        mcpToolList.value = data.tools || []
      }
    } catch (err) {
      console.log('预取 MCP 工具失败:', err)
    }
    await refreshMcpPanel()
  }
}


function toggleMcpServer(serverId: string) {
  const s = new Set(expandedMcpServers.value)
  if (s.has(serverId)) {
    s.delete(serverId)
  } else {
    s.add(serverId)
  }
  expandedMcpServers.value = s
}
function handleStopGeneration() {
  userAborted = true
  // 打断当前播放的句子级朗读队列(清空未播句子 + 停当前音频)
  stopSpeak()
  if (abortController.value) {
    abortController.value.abort()
    abortController.value = null
  }
  loading.value = false
  publishAgentStatus('idle', t('chat.stopGenerate'))
}

/** 下面 5 个是给模板用的稳定引用。
 *
 * 模板里写成 @edit="handleEditMessage(idx, $event)" 这种内联形式，每次父组件
 * 重渲染都会为每条消息新建闭包 —— 闭包身份变了，子组件的 handler prop 就变了，
 * 即使 msg 没动也会整条重渲染。对话几十轮后，每来一个新 token 就要把 50 条
 * 消息的子组件全部重跑一遍，同时把旧闭包留给 GC。
 * 改成传固定函数后，只有 msg 真正变化的子组件才会更新。
 *
 * idx 由消息对象反查，不用 msg.uid —— 历史会话从磁盘读回的消息没有 uid 字段。
 */
function idxOf(msg: any): number {
  return messages.value.indexOf(msg)
}

function onMsgEdit(msg: any, newText: string) {
  const i = idxOf(msg)
  if (i >= 0) handleEditMessage(i, newText)
}

function onMsgApprove(msg: any, approved: boolean) {
  const i = idxOf(msg)
  if (i >= 0) void approveTool(i, approved)
}

function onMsgAnswer(msg: any, answer: string) {
  const i = idxOf(msg)
  if (i >= 0) void answerQuestion(i, answer)
}

function onMsgRetry(msg: any) {
  const i = idxOf(msg)
  if (i >= 0) handleRetryMessage(i)
}

function onMsgSpeak(msg: any) {
  const i = idxOf(msg)
  if (i >= 0) speakAgain(i)
}

function handleEditMessage(idx: number, newText: string) {
  // 截断到该消息位置,替换为新文本并重新发送
  messages.value.splice(idx)
  loading.value = false
  sendMessage(newText, [])
}

/** 重播该条回复的朗读（设置里开了「朗读回复」才有按钮），不受流式朗读队列影响 */
function speakAgain(idx: number) {
  const msg = messages.value[idx]
  if (!msg) return
  void replaySpeak(String(msg.content || ''))
}

/** 重试 assistant 回复:找到对应 user 消息,截断后重新发送 */
function handleRetryMessage(idx: number) {
  if (loading.value) return
  if (idx <= 0 || messages.value[idx]?.role !== 'assistant') return

  // 向前找到触发该回复的 user 消息
  let userIdx = idx - 1
  while (userIdx >= 0 && messages.value[userIdx].role !== 'user') {
    userIdx--
  }
  if (userIdx < 0) return

  const userText = messages.value[userIdx].content
  const assistantMsg = messages.value[idx]
  const supersededRoundId = (assistantMsg as any).roundId || ''
  // 从 user 消息起截断(含 assistant 及之后),由 sendMessage 重新推入
  messages.value.splice(userIdx)
  loading.value = false
  if (abortController.value) {
    abortController.value.abort()
    abortController.value = null
  }
  sendMessage(userText, [], supersededRoundId)
}

function setModel(model: string) {
  currentModel.value = model
  saveSettings({ model })
  // 同步到后端 providers.json 的 default provider(只改 model,不碰 api_key/base/systemPrompt):
  // 让 generate_title / 记忆压缩 / 记忆提取 / 定时任务等非流式后台链路也能用最新模型。
  void fetch(`${BACKEND_URL}/providers/default/model`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model }),
  }).then((res) => {
    if (!res.ok) {
      console.warn('[chat] sync model to backend failed:', res.status)
    }
  }).catch((e) => {
    console.warn('[chat] sync model to backend error:', e)
  })
}

function newChat() {
  // 清空当前对话区;真正创建会话在首次 sendMessage 时
  messages.value = []
  activeSessionId.value = null
  resetUsage()
}

/**
 * 本地缓存空了 → 从后端的 Markdown 存档把正文捞回来。
 *
 * localStorage 只有 5MB,长会话带 steps/result 很容易撞线;一旦写失败或被清,
 * 会话壳子还在(sessions 里)但 messages 是空的。而每轮结束都往 history_list
 * 落过一份 .md,那是唯一不会随缓存清理而丢的全文。只恢复 role + content ——
 * steps / 审批卡没进存档,也不假装有。
 */
async function restoreSessionFromBackend(id: string) {
  try {
    const res = await fetch(`${BACKEND_URL}/api/markdown?session_id=${encodeURIComponent(id)}`)
    if (!res.ok) return
    const data = await res.json()
    const restored = parseSessionMarkdown(String(data?.content || ''))
    if (!restored.length) return
    const session = sessions.value.find(s => s.id === id)
    // 期间可能已经恢复过 / 用户已经发了新消息,别覆盖
    if (!session || session.messages.length) return
    session.messages = restored
    persistSessions()
    if (activeSessionId.value === id) {
      messages.value = [...restored]
      void nextTick(() => scrollToBottom(true))
    }
    messageUi.info(t('chat.restoredFromBackend'))
  } catch {
    // 兜底失败就算了:恢复不了也只是维持现状,不该再弹一个错误打扰用户
  }
}

function loadSession(id: string) {
  const session = sessions.value.find(s => s.id === id)
  if (!session) return
  activeSessionId.value = id
  messages.value = [...session.messages]
  if (!session.messages.length) void restoreSessionFromBackend(id)
  resetUsage()
  restoreUsage(id)
  // 历史消息里可能残留早已失效的 approval_id(后端重启后挂起态就没了),
  // 先和后端对账,把过期卡片标成「已失效」,别留一个点了必然报错的按钮。
  void syncPendingApprovals(id)
  // markstream-vue 是异步批量渲染,内容高度可能渲染完成才稳定。
  // 用短暂延迟 + 多帧重试,确保切会话后能真正到底(而不是停在中间)。
  scrollToBottom()
  setTimeout(() => scrollToBottom(true), 120)
  setTimeout(() => scrollToBottom(true), 350)
  setTimeout(() => scrollToBottom(true), 800)
}

async function deleteSession(id: string) {
  const idx = sessions.value.findIndex(s => s.id === id)
  if (idx < 0) return
  const session = sessions.value[idx]
  const isActive = activeSessionId.value === id

  // 关键：如果正在删的是当前活动会话且后台仍在上一次请求中，必须先终止该请求。
  // 否则后端 SSE 还在跑，前端 message 删了但流式回调还在 push message，造成“看到鬼”现象。
  if (isActive && loading.value) {
    handleStopGeneration()
  }

  sessions.value.splice(idx, 1)
  if (isActive) {
    messages.value = []
    activeSessionId.value = null
  }

  // 按 session id 删除后端 Markdown
  try {
    await fetch(`${BACKEND_URL}/api/delete_markdown`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: id, title: session.title }),
    })
  } catch (err) {
    console.error('删除 MD 文件失败:', err)
  }
}

async function renameSession(id: string, newTitle: string) {
  const session = sessions.value.find(s => s.id === id)
  if (!session || !newTitle.trim()) return
  const oldTitle = session.title
  session.title = newTitle.trim()
  session.titleGenerated = true // 用户手动改过,不再自动生成
  try {
    await fetch(`${BACKEND_URL}/api/rename_session`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: id, title: session.title, old_title: oldTitle }),
    })
  } catch (err) {
    console.error('重命名失败:', err)
  }
}

function sendQuick(text: string) {
  sendMessage(text, [])
}

// ── SkinWindow 跨窗口生成桌宠──────────────────────────────────
/** 将 base64 dataURL 转成 File，上传 /upload，返回 attachments 所需的 {path, name} 数组 */
async function uploadRefImage(ref: { dataUrl: string; name: string; mime: string }): Promise<any[]> {
  const res = await fetch(ref.dataUrl)
  const blob = await res.blob()
  const file = new File([blob], ref.name || 'ref.png', { type: ref.mime || blob.type })
  const form = new FormData()
  form.append('files', file, file.name)
  // 皮肤生成跨窗口上传:优先当前会话;无会话时预留一个 id,建会话时复用
  let sid = activeSessionId.value || pendingSessionId.value
  if (!sid) {
    sid = crypto.randomUUID()
    pendingSessionId.value = sid
  }
  form.append('session_id', sid)
  const resp = await fetch(`${BACKEND_URL}/upload`, { method: 'POST', body: form })
  if (!resp.ok) throw new Error(`upload HTTP ${resp.status}`)
  const data = await resp.json()
  const meta = data?.uploaded?.[0]
  if (!meta || meta.status !== 'ok') throw new Error(meta?.message || 'upload failed')
  return [{ path: meta.path, name: meta.filename || file.name, mime: meta.mime || file.type }]
}

// 用于跨窗口事件取消订阅
let unlistenSkinGen: (() => void) | null = null
let unlistenProactiveSeed: (() => void) | null = null
// 已处理过的搭话种子 ts:同一个种子被重发时只认第一次
let lastProactiveSeedTs = 0
// 上一次真插入搭话气泡的时间:窗口重发期间被重建时计数器会归零,ts 去重失效,
// 用「最后一条就是同一句话 + 刚插入不久」做内容级兜底
let lastProactivePushAt = 0


/** 处理 SkinWindow 传过来的皮肤生成请求 payload（发一条预设消息给 AI） */
async function handleSkinGenPayload(payload: any) {
  if (!payload || !payload.message) return
  // 超过 5 分钟丢弃，防陈旧请求随事件重放
  if (payload.ts && Date.now() - payload.ts > 5 * 60 * 1000) return
  let files: any[] = []
  // 兼容两种载体:新格式为对象 {dataUrl,name,mime},旧格式为纯 dataUrl 字符串
  const ref = payload.refImage
  const refObj = (ref && typeof ref === 'object')
    ? ref
    : (typeof ref === 'string' && ref ? { dataUrl: ref, name: 'ref.png', mime: 'image/png' } : null)
  if (refObj?.dataUrl) {
    try {
      files = await uploadRefImage(refObj)
    } catch (e) {
      console.warn('[chat] 上传参考图失败,仅发送文本:', e)
    }
  }
  // 延迟一帧保证 ChatInput 等子组件已挂载
  setTimeout(() => sendMessage(payload.message, files), 300)
}

/** 新窗口路径：从 localStorage 读 pendingSkinGen 并清空。老窗口不走这条，走 Tauri事件。 */
function consumeSkinGenFromLS() {
  try {
    const raw = localStorage.getItem('pendingSkinGen')
    if (!raw) return
    localStorage.removeItem('pendingSkinGen')
    const payload = JSON.parse(raw)
    if (payload?.message) handleSkinGenPayload(payload)
  } catch (e) {
    console.warn('[chat] 读取 pendingSkinGen 失败:', e)
  }
}

const BACKEND_URL = 'http://127.0.0.1:8000'

type AgentStatus = 'thinking' | 'complete' | 'error' | 'idle'

function publishAgentStatus(status: AgentStatus, bubble?: string) {
  void emitTauri('agent-status', { status, bubble }).catch((error) => {
    // 浏览器开发模式没有 Tauri event 总线时,聊天本身仍应正常工作。
    console.debug('[agent-status] event unavailable:', error)
  })
}

/** 工具完成数 → Home 的进度条行(行 6),每多一个工具调用往前一格。 */
function publishAgentProgress(completed: number) {
  void emitTauri('agent-progress', { completed }).catch((error) => {
    console.debug('[agent-progress] event unavailable:', error)
  })
}

/** 告诉 Home「这条搭话种子已经入会话了」,让它停止重发(见 Home.openChatFromProactive)。 */
function ackProactiveSeed(ts: number) {
  if (!ts) return
  void emitTauri('proactive-seed-ack', { ts }).catch(() => {})
}

/**
 * 加载期间是否隐藏某条 assistant 消息。
 * 仅当消息为真空内容(无文本、无工具步骤、无思维过程、无审批待处理)时隐藏,
 * 避免 Agent 场景下模型先调工具不输出文本时,step cards / reasoning 被一起藏掉。
 */
function hideDuringLoading(msg: any): boolean {
  if (!loading.value) return false
  if (msg.role !== 'assistant') return false
  if (msg.content && msg.content.trim() !== '') return false
  if (msg.approval_id) return false
  if (msg.pending_question) return false
  const steps = msg.steps
  if (Array.isArray(steps) && steps.length > 0) return false
  const r = msg.reasoning
  if (typeof r === 'string' ? r.trim().length > 0 : !!r) return false
  return true
}

/** 思考流保留上限（字符）。超出后只留尾部，开头补省略标记。 */
const REASONING_KEEP = 12000

/**
 * 把过长思考文本裁到 REASONING_KEEP 以内，保留尾部。
 * 仅用于展示，不影响发给模型的内容（那边由后端 clamp）。
 */
function capReasoning(text: string): string {
  if (text.length <= REASONING_KEEP) return text
  return `...(前部思考已省略)\n${text.slice(-REASONING_KEEP)}`
}

/**
 * 把局部聚合数组 steps 与 msg.steps 对齐，并返回 msg.steps。
 *
 * 旧写法是 `msg.steps = steps.map(s => ({...s, arguments: clamp(...)}))`，
 * 每收到一个 SSE 事件就**整包重建**所有 step 对象：
 *   1. 产生 O(N²) 的量级的临时对象（N=已发生工具调用数）
 *   2. msg.steps 每次换新引用 → 所有 ToolStepCard 全部重渲染
 *   3. 重建出的新对象与局部 steps 里的不是同一个 → 只能整包替换来保持同步
 * 现在只改需要改的字段，数组引用不变，Vue 按字段级依赖重新渲染。
 *
 * @param steps 局部聚合数组（与 msg.steps 共享元素引用）
 * @param msg 当前消息对象
 * @param touched 刚被修改的元素；未传则只做引用对齐（不重建对象）
 */
function syncSteps(steps: any[], msg: any): any[] {
  // 必须换一个新数组引用才能触发 msg.steps 的 setter → ChatMessage 的 prop 变更。
  // 只复制数组（引用），不 clone 每个对象，相比旧版
  // `steps.map(s => ({...s, ...}))` 少了 N 个对象分配。
  msg.steps = steps.slice()
  return steps
}

/**
 * 就地修改一个 step 并把它换成浅拷贝。
 *
 * 为什么要克隆：ChatMessage 里 `:step="s"` 传的是对象本身，
 * 若直接改字段而不换对象引用，子组件 props 不变 → 不会重渲染（界面不更新）。
 * 克隆只针对**刚被改动的这一个** step，其余步骤保持原引用不变，
 * 因此只有这一张卡片重渲染，而不是整包 N 张。
 *
 * @param steps 局部聚合数组
 * @param target 要修改的 step 对象（steps 中的元素）
 * @param patch 要覆盖的字段
 * @returns 新数组（已同步到 msg.steps）
 */
function patchStep(steps: any[], target: any, patch: Record<string, any>): any[] {
  const idx = steps.indexOf(target)
  if (idx < 0) {
    // target 可能是 msg.steps 里的 reactive proxy(和 steps 不是同一批引用,
    // indexOf 找不到)。按 id/name 兜底定位,找不到就放弃 —— 常见于
    // delegate_progress 先于 tool_call 到达时,此时 step 尚不存在,更新无意义。
    const byId = steps.findIndex((s: any) => target && s && (s.id && s.id === target.id || (!s.id && s.name && s.name === target.name)))
    if (byId < 0) return steps
    steps[byId] = { ...steps[byId], ...patch }
    return steps
  }
  steps[idx] = { ...target, ...patch }
  return steps
}

/** 排队:ChatInput 在流不可注入时转来；轮末(loading 变 false)合并成一条自动发送 */
function handleQueuedMessage(text: string) {
  if (!text) return
  // 攒着而不是覆盖:连续插两句时前一句不该被吃掉
  if (!queuedMessages.value.includes(text)) queuedMessages.value.push(text)
  messageUi.success(t('chatInput.injectFallbackQueued'))
}

async function sendMessage(text: string, files: any[], supersededRoundId?: string) {
  console.log('=== sendMessage 开始(SSE 流式)===')
  safeLog('settings:', settings.value)

  let displayContent = text
  const ready = (files || []).filter((f: any) => f && (f.path || f.name))
  if (ready.length > 0) {
    const fileNames = ready.map((f: any) => `[文件: ${f.name || f.filename || 'file'}]`).join(' ')
    displayContent = text ? `${fileNames}\n${text}` : fileNames
  }

  messages.value.push({ role: 'user', content: displayContent, uid: crypto.randomUUID() })

  // 新对话首轮:创建带 UUID 的 session,并激活
  if (!activeSessionId.value) {
    // 优先复用上传/发声时预留的会话 id,保证附件目录归属一致并随会话删除级联清理
    const newId = pendingSessionId.value || crypto.randomUUID()
    pendingSessionId.value = ''
    const title = displayContent.slice(0, 20).replace(/[\\/:*?"<>|]/g, '') || t('chat.newChatTitle')
    sessions.value.unshift({
      id: newId,
      title,
      messages: [...messages.value],
      titleGenerated: false,
    })
    activeSessionId.value = newId
  } else {
    const session = sessions.value.find(s => s.id === activeSessionId.value)
    if (session) session.messages = [...messages.value]
  }

  const currentSessionId = activeSessionId.value!

  loading.value = true
  publishAgentStatus('thinking', t('chat.thinking'))
  await nextTick()
  scrollToBottom()
  let assistantMsgIndex = -1
  let streamAbortedByTimeout = false
  let idleWatch: { touch: () => void; stop: () => void } | null = null
  const stopIdleWatch = () => {
    idleWatch?.stop()
    idleWatch = null
  }
  try {
    assistantMsgIndex = messages.value.push({
      role: 'assistant', content: '', uid: crypto.randomUUID(),
    }) - 1
    const assistantMsg = messages.value[assistantMsgIndex] as any

    // 不打断正常的慢任务,只把「已经等了多久」显示出来;超过硬阈值才收尾
    idleWatch = watchStreamIdle(
      (sec) => { assistantMsg.idleSec = sec >= STREAM_IDLE_SOFT_SEC ? sec : 0 },
      () => {
        streamAbortedByTimeout = true
        stopIdleWatch()
        if (abortController.value) abortController.value.abort()
      },
    )

    const attachments = ready.map((f: any) => ({
      path: f.path || '',
      filename: f.name || f.filename || '',
      name: f.name || f.filename || '',
      mime: f.mime || f.type || '',
      type: f.mime || f.type || '',
      size: f.size || 0,
    }))
    const requestBody = {
      message: text || '',
      session_id: currentSessionId,
      system_prompt: settings.value.systemPrompt || '',
      api_key: settings.value.apiKey || '',
      api_base: settings.value.baseUrl || '',
      model: settings.value.model || currentModel.value,
      use_mcp: true,
      attachments,
      superseded_round_id: supersededRoundId || undefined,
    }

    abortController.value = new AbortController()
    userAborted = false // 开始新请求时重置中断标志
    const response = await fetch(`${BACKEND_URL}/chat/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(requestBody),
      signal: abortController.value.signal,
    })

    if (!response.ok) {
      const errText = await response.text()
      throw new Error(`HTTP ${response.status}: ${errText}`)
    }

    // ─── 读取 SSE 流 ────────────────────────────────────────
    const reader = response.body!.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    let done = false
    const steps: any[] = []
    const toolCallAcc: Record<string, string> = {} // tool-call id → args 累积

    while (!done) {
      const { value, done: readerDone } = await reader.read()
      if (readerDone) break
      // 只要后端还有任何字节流动(含心跳/工具结果),就说明没卡住
      idleWatch?.touch()
      buffer += decoder.decode(value, { stream: true })

      // 按行解析 SSE
      const lines = buffer.split('\n')
      buffer = lines.pop() || '' // 保留不完整的最后一行

      let currentEventType = ''
      for (const line of lines) {
        if (line.startsWith('event: ')) {
          currentEventType = line.slice(7).trim()
          continue
        }
        if (line.startsWith('data: ')) {
          const dataStr = line.slice(6)
          if (dataStr === '[DONE]') {
            done = true
            break
          }
          try {
            const evt = JSON.parse(dataStr)
            handleSSEEvent(evt, currentEventType, assistantMsg, steps, toolCallAcc)
          } catch {
            // 跳过无法解析的数据
          }
          currentEventType = ''
        }
      }

      // 如果是 await_approval 之后就 break
      if (assistantMsg.approval_id) {
        done = true
        break
      }
    }

    stopIdleWatch()
    loading.value = false
    abortController.value = null
    // 同步当前会话消息,避免侧边栏停留在旧内容
    const active = sessions.value.find(s => s.id === currentSessionId)
    if (active) active.messages = [...messages.value]
    // 排队的插话:本轮跑完自动作为下一条消息发出
    if (queuedMessages.value.length && !assistantMsg.approval_id) {
      const q = queuedMessages.value.join('\n')
      queuedMessages.value = []
      setTimeout(() => sendMessage(q, []), 200)
    }
    await saveSessionToLocalMarkdown()
    // 流式结束且不在等待审批时，触发任务完成提醒
    if (!assistantMsg.approval_id) {
      publishAgentStatus('complete')
      const preview = (assistantMsg.content || '').slice(0, 80).replace(/\s+/g, ' ')
      void notifyTaskComplete({
        title: 'Symbix · 任务完成',
        body: preview || '我在这里，任务已经完成啦~',
      })
      // 朗读开关打开时:流式句子已在 delta 阶段逐句播放,这里只把剩余尾巴送出去
      if (ttsStreaming) {
        flushSpeechSentence()
      }
      ttsStreaming = false
    }

  } catch (e: any) {
    stopIdleWatch()
    loading.value = false
    abortController.value = null
    // 流异常/中断时同步打断句子级朗读,避免残留队列继续播旧回复
    stopSpeak()
    ttsStreaming = false
    // 静默超时是我们自己 abort 的,别当成「用户点了停止」:要说清楚发生了什么
    if (streamAbortedByTimeout) {
      streamAbortedByTimeout = false
      userAborted = false
      publishAgentStatus('error', t('chat.errorOccurred'))
      if (assistantMsgIndex !== -1 && !messages.value[assistantMsgIndex]?.content) {
        messages.value.splice(assistantMsgIndex, 1)
      } else if (assistantMsgIndex !== -1) {
        messages.value[assistantMsgIndex].content +=
          `\n\n[错误] ${t('chat.streamStalled', { n: STREAM_IDLE_HARD_SEC })}`
      }
      messageUi.error(t('chat.streamStalled', { n: STREAM_IDLE_HARD_SEC }))
      return
    }
    // 检查是否是用户主动中断(通过标志位或 AbortError 兼容不同浏览器)
    if (userAborted || e.name === 'AbortError' || e.code === 20 || e.message?.includes('abort') || e.message?.includes('fetch')) {
      console.log('=== 流被用户中断 ===')
      userAborted = false
      publishAgentStatus('idle', t('chat.stopGenerate'))
      if (assistantMsgIndex !== -1 && !messages.value[assistantMsgIndex]?.content) {
        messages.value.splice(assistantMsgIndex, 1)
      }
      return
    }
    console.error('=== 流式异常 ===', e)
    userAborted = false
    publishAgentStatus('error', t('chat.errorOccurred'))
    if (assistantMsgIndex !== -1 && !messages.value[assistantMsgIndex]?.content) {
      messages.value.splice(assistantMsgIndex, 1)
    } else if (assistantMsgIndex !== -1) {
      messages.value[assistantMsgIndex].content += `\n\n[错误] ${e.message}`
    }
    messageUi.error(t('chat.requestFail', { msg: e.message }))
  } finally {
    // 兜底:不管这轮是正常结束、用户中断、超时还是报错,都把 messages 落回 session。
    // 之前只在正常路径回写,中断时会丢掉整条 assistant 回复。
    const session = sessions.value.find(s => s.id === currentSessionId)
    if (session) {
      session.messages = [...messages.value]
      persistSessions()
    }
  }
}


/**
 * 处理单条 SSE 事件,更新 assistant 消息。
 */
function handleSSEEvent(
  evt: any,
  eventType: string,
  msg: any,
  steps: any[],
  toolCallAcc: Record<string, string>,
) {
  const type = evt.type || eventType

  switch (type) {
    case 'delta':
      msg.content += evt.content || ''
      // 重试已出内容:撤掉「正在重新生成」提示
      msg.retryHint = ''
      // 句子级朗读:首段 delta 时开启本轮回合,之后逐句喂入 TTS 队列
      if (readAloud.value && evt.content) {
        if (!ttsStreaming) {
          ttsStreaming = true
          speakStart()
        }
        feedSpeechSentence(evt.content)
      }
      nextTick(() => scrollToBottom())
      break

    case 'reasoning':
      // 思考流只用于卡片里折叠展示，没必要无限累积：
      // 一个长任务可以产出几十万字的推理，全部拼进 msg.reasoning 后
      // 每次 localStorage 序列化 / 会话快照都要重新转一次。
      // 只保留尾部（用户实际会看的部分），前面的丢弃。
      msg.reasoning = capReasoning((msg.reasoning || '') + (evt.content || ''))
      break

    case 'user_injected': {
      // 运行中插话已被后端消费:把用户的话即时上屏,跟上任务进度
      msg.injected = msg.injected || []
      msg.injected.push(evt.text || '')
      nextTick(() => scrollToBottom())
      break
    }

    case 'tool_call': {
      const id = evt.id || ''
      const name = evt.name || ''
      const argsChunk = evt.arguments || ''
      // 同一工具调用的参数可能跨多个 SSE 事件,按 id 聚合。
      const key = id || `name:${name}`
      if (toolCallAcc[key] === undefined) toolCallAcc[key] = ''
      // 参数只用于卡片展示(前端展示上限是 TOOL_ARGS_KEEP),
      // 超限后不再追加 —— 否则 write_file 这种整篇文件当参数流上来的调用
      // 会把几十 MB 字符串一直持到本轮结束。
      if (toolCallAcc[key].length < TOOL_ARGS_KEEP * 2) {
        toolCallAcc[key] += argsChunk
      }

      const found = steps.find((s: any) =>
        (id && s.id === id) || (!id && s._toolKey === key),
      )
      if (found) {
        patchStep(steps, found, { arguments: clampToolArguments(toolCallAcc[key]) })
      } else {
        steps.push({ id, _toolKey: key, name, arguments: clampToolArguments(toolCallAcc[key]), status: 'pending' })
      }
      syncSteps(steps, msg)
      nextTick(() => scrollToBottom())
      break
    }

    case 'tool_result': {
      // 拒绝审批的 tool_result 带 approved:false → 标 rejected，否则会覆盖掉 steps 事件里的 rejected 状态。
      // 工具返回错误(如 create_file 撞到「文件已存在」)也必须标 error 而不是 done：
      // 否则这一步会被后续产物卡片当成「真的写盘了」，点预览直接 404。
      const status = evt.approved === false
        ? 'rejected'
        : (toolResultFailed(evt.content) ? 'error' : 'done')
      const target = steps.find((s: any) => s.id === evt.id)
      if (target) {
        patchStep(steps, target, {
          result: clampToolResult(evt.content || ''),
          status,
          progress: undefined, // 子 Agent 完成,清除进行中的进度文案
        })
      } else {
        steps.push({
          id: evt.id || '',
          name: evt.name || '(result)',
          arguments: '',
          result: clampToolResult(evt.content || ''),
          status,
        })
      }
      syncSteps(steps, msg)
      if (status === 'done') {
        publishAgentProgress(steps.filter((s: any) => s.status === 'done').length)
      }
      nextTick(() => scrollToBottom())
      break
    }

    case 'delegate_progress': {
      // 子 Agent(delegate_task / delegate_tasks)执行期间的后台进度:更新对应 step 卡片的进度文案
      const roleKey = evt.agent_role ? `chat.delegateRole_${evt.agent_role}` : ''
      const roleLabel = roleKey ? t(roleKey) : t('chat.toolDelegateTask')
      const target = steps.find((s: any) => s.name === evt.name) ||
        msg.steps?.find((s: any) => s.name === evt.name)
      if (target) {
        if (evt.total) {
          // 批量扇出:显示「几路并行、已完成几路」
          const vars = {
            done: evt.done ?? 0,
            total: evt.total,
            role: roleLabel,
            tool: evt.tool || '',
          }
          patchStep(steps, target, {
            progress: evt.phase === 'tool_start'
              ? t('chat.delegateBatchUsingTool', vars)
              : t('chat.delegateBatchThinking', vars),
          })
        } else {
          patchStep(steps, target, {
            progress: evt.phase === 'tool_start'
              ? t('chat.delegateUsingTool', { role: roleLabel, tool: evt.tool || '' })
              : t('chat.delegateThinking', { role: roleLabel }),
          })
        }
        syncSteps(steps, msg)
      }
      break
    }

    case 'steps': {
      // 用后端完整 steps 重建 msg.steps,同时同步局部聚合数组 —
      // 否则后续 tool_result 在旧局部数组里找不到 target,会 push 孤儿 step(参数为空)。
      const mapped = mapBackendSteps(evt.steps || [], undefined)
      msg.steps = mapped
      steps.length = 0
      steps.push(...mapped)
      nextTick(() => scrollToBottom())
      break
    }

    case 'await_approval':
      msg.approval_id = evt.approval_id
      msg.risk_level = evt.risk_level  // 新增:保存风险等级
      msg.risk_reason = evt.risk_reason  // 新增:保存风险原因
      if (msg.steps && msg.steps.length > 0) {
        // 优先按 id 精确匹配;找不到再回退到 name(且排除已拒绝/已完成的 step),
        // 避免同名工具多轮出现时误标旧 step 为待审批。
        let pendingStep = msg.steps.find((s: any) => evt.tool?.id && s.id === evt.tool.id)
        if (!pendingStep) pendingStep = msg.steps.find((s: any) =>
          s.name === evt.tool?.name && s.status !== 'rejected' && s.status !== 'done',
        )
        if (pendingStep) pendingStep.status = 'awaiting_approval'
      }
      // 发送通知提醒用户审批
      notifyTaskComplete({
        title: t('chat.approvalNotifyTitle'),
        body: t('chat.approvalNotifyBody', { tool: evt.tool?.name || t('chat.unknownTool') }),
        forceDesktop: true,
      })
      break

    case 'await_input':
      // 交互型工具(ask_clarifying_question)提问卡:复用 approval 挂起机制,
      // 用户点选项/输入回答后调 /chat/approve 传 answer 续跑。
      msg.approval_id = evt.input_id
      msg.pending_question = {
        question: evt.question || '',
        suggestions: Array.isArray(evt.suggestions) ? evt.suggestions : [],
        // options 带描述/点击行为(approve/reject/fill),卡片优先用它渲染选项列表
        options: Array.isArray(evt.options) ? evt.options : [],
        context: evt.context || '',
        // kind==='plan' → 渲染成待办清单确认卡(propose_plan 工具)
        kind: evt.kind || '',
      }
      msg.risk_level = undefined
      msg.risk_reason = undefined
      if (msg.steps && msg.steps.length > 0) {
        let pendingStep = msg.steps.find((s: any) => evt.tool?.id && s.id === evt.tool.id)
        if (!pendingStep) pendingStep = msg.steps.find((s: any) =>
          s.name === evt.tool?.name && s.status !== 'rejected' && s.status !== 'done',
        )
        if (pendingStep) pendingStep.status = 'awaiting_approval'
      }
      notifyTaskComplete({
        title: evt.kind === 'plan' ? t('chat.planConfirm') : t('chat.askNotifyTitle'),
        body: evt.question || t('chat.unknownTool'),
        forceDesktop: true,
      })
      break

    case 'round_id':
      // 后端通知本轮 checkpoint round_id；重试时带上作为 superseded_round_id
      msg.roundId = evt.round_id || ''
      break

    case 'done':
      if (evt.content && evt.content !== msg.content) msg.content = evt.content
      if (evt.reasoning) msg.reasoning = evt.reasoning
      // 后端本轮自动判决的执行模式(reactive / plan_solve):聊天页据此显示角标
      if (evt.act_mode) msg.act_mode = evt.act_mode
      // 本轮真实落盘的文件(磁盘快照 diff)。比靠 steps 推准:
      // Agent 用终端命令写盘也能覆盖,也不再误判命令里提到的输入文件。
      if (Array.isArray(evt.file_changes)) msg.fileChanges = evt.file_changes
      // token 用量(后端估算,不是每轮都有:审批挂起/报错轮的 done 也带)
      recordUsage(evt.usage)
      msg.retryHint = ''
      break

    case 'content_reset':
      // 上游连接中断重试:清空已渲染文本;同时打断本次朗读(重新生成时从头播)
      stopSpeak()
      ttsStreaming = false
      msg.content = ''
      msg.reasoning = ''
      // 留一行提示,解释内容为什么突然没了
      msg.retryHint = evt.reason || 'unknown'
      nextTick(() => scrollToBottom())
      break

    case 'error':
      msg.content += `\n\n[错误] ${evt.content || ''}`
      break
  }
}
// 将当前 Session 保存为本地 MD 文件
async function saveSessionToLocalMarkdown() {
  if (messages.value.length === 0 || !activeSessionId.value) return

  try {
    await fetch(`${BACKEND_URL}/api/save_markdown`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: activeSessionId.value,
        title: messages.value[0].content.slice(0, 20).replace(/[\\/:*?"<>|]/g, '') || 'untitled',
        history: messages.value.map(m => ({ role: m.role, content: m.content })),
      }),
    })
    console.log('历史记录已保存为 Markdown')

    // 新会话首次保存后,异步生成 AI 标题
    const session = sessions.value.find(s => s.id === activeSessionId.value)
    if (session && !session.titleGenerated) {
      tryGenerateTitle(session.id)
    }
  } catch (err) {
    console.error('保存 MD 文件失败:', err)
  }
}

/** 异步调用后端 AI 生成标题 */
async function tryGenerateTitle(sessionId: string) {
  const session = sessions.value.find(s => s.id === sessionId)
  if (!session || session.titleGenerated) return

  // 取对话前 3 轮作为上下文
  const recent = session.messages.slice(0, 6).map(m => `${m.role}: ${m.content.slice(0, 200)}`).join('\n')
  try {
    const res = await fetch(`${BACKEND_URL}/api/generate_title`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: sessionId,
        context: recent,
        model: settings.value.model || currentModel.value,
        api_base: settings.value.baseUrl || '',
        api_key: settings.value.apiKey || '',
      }),
    })
    if (res.ok) {
      const data = await res.json()
      if (data.title) {
        session.title = data.title
        session.titleGenerated = true
      }
    }
  } catch (err) {
    console.error('生成标题失败:', err)
  }
}

async function refreshMcpPanel(silent = true) {
  try {
    const res = await fetch('http://127.0.0.1:8000/mcp/config')
    if (res.ok) mcpConfigData.value = await res.json()
  } catch {}
  try {
    const res = await fetch('http://127.0.0.1:8000/mcp/tools')
    if (res.ok) {
      const data = await res.json()
      mcpToolList.value = data.tools || []
    }
  } catch {}
  try {
    const res = await fetch('http://127.0.0.1:8000/mcp/tools/by_server')
    if (res.ok) {
      const data = await res.json()
      mcpServerGroups.value = data.servers || []
      // 合并配置中尚未连接的 server
      const cfgServers = mcpConfigData.value?.mcpServers || {}
      // 已连接的分组也补上 url(MCP 面板据此显示 OAuth 授权按钮,仅远程服务)
      for (const g of mcpServerGroups.value) {
        const cfg = cfgServers[g.server_id]
        if (cfg && cfg.url) g.url = cfg.url
      }
      for (const id of Object.keys(cfgServers)) {
        if (!mcpServerGroups.value.find(g => g.server_id === id)) {
          const cfg = cfgServers[id]
          mcpServerGroups.value.push({ server_id: id, tool_count: 0, tools: [], error: t('mcpPanel.statusOffline'), url: cfg?.url })
        }
      }
      expandedMcpServers.value.clear()
      if (mcpServerGroups.value.length > 0) {
        expandedMcpServers.value.add(mcpServerGroups.value[0].server_id)
      }
    }
  } catch {}
  await refreshMcpStatus(silent)
  // 手动刷新时显示成功提示
  if (!silent) {
    messageUi.success(t('mcpPanel.refreshSuccess'))
  }
}

async function submitCreateSkill() {
  creatingSkill.value = true
  try {
    if (skillAddMode.value === 'github') {
      const cliPackage = skillForm.value.cli_package.trim()
      if (cliPackage) {
        // 直接安装名称(npx skills add <name>,无 npx 时降级 SDK 内置 bun.exe)
        const resPack = await fetch(`${BACKEND_URL}/skills/install/cli`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            package: cliPackage,
            skill_name: skillForm.value.skill_name.trim(),
            overwrite: !!skillForm.value.overwrite,
          }),
        })
        if (!resPack.ok) {
          let detail = `HTTP ${resPack.status}`
          try {
            const err = await resPack.json()
            detail = err.detail || err.message || detail
          } catch {
            detail = await resPack.text() || detail
          }
          throw new Error(detail)
        }
        const dataPack = await resPack.json()
        messageUi.success(dataPack.message || 'Skill 安装成功')
      } else {
        const repo = skillForm.value.repo_url.trim()
        if (!repo) {
          messageUi.warning('请填写 GitHub 仓库地址或直接安装名称')
          return
        }
        const res = await fetch(`${BACKEND_URL}/skills/install/github`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            repo_url: repo,
            skill_name: skillForm.value.skill_name.trim(),
            branch: skillForm.value.branch.trim(),
            overwrite: !!skillForm.value.overwrite,
          }),
        })
        if (!res.ok) {
          let detail = `HTTP ${res.status}`
          try {
            const err = await res.json()
            detail = err.detail || err.message || detail
          } catch {
            detail = await res.text() || detail
          }
          throw new Error(detail)
        }
        const data = await res.json()
        messageUi.success(data.message || 'Skill 安装成功')
      }
    } else {
      const name = skillForm.value.skill_name.trim()
      if (!name) {
        messageUi.warning('请填写 Skill 名称')
        return
      }
      const res = await fetch(`${BACKEND_URL}/skills/create`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          skill_name: name,
          display_name: skillForm.value.display_name.trim(),
          description: skillForm.value.description.trim(),
          purpose: skillForm.value.purpose.trim(),
          instructions: skillForm.value.instructions.trim(),
          overwrite: !!skillForm.value.overwrite,
        }),
      })
      if (!res.ok) {
        let detail = `HTTP ${res.status}`
        try {
          const err = await res.json()
          detail = err.detail || err.message || detail
        } catch {
          detail = await res.text() || detail
        }
        throw new Error(detail)
      }
      const data = await res.json()
      messageUi.success(data.message || `Skill '${name}' 已创建`)
    }
    showAddSkillModal.value = false
    skillForm.value = {
      skill_name: '', display_name: '', description: '', purpose: '', instructions: '',
      repo_url: '', branch: '', overwrite: false, cli_package: '',
    }
    await refreshSkillList()
  } catch (e: any) {
    messageUi.error(`安装/创建失败:${e.message || e}`)
  } finally {
    creatingSkill.value = false
  }
}

/**
 * 轮询 OAuth 连接状态(浏览器授权期间前端等待)。
 * 返回 'ok'(连接成功)或错误消息字符串。
 * 轮询中会保持弹窗打开并显示浏览器授权提示。
 */
async function waitOauthConnect(serverId: string): Promise<string> {
  // 每 2s 轮询一次,最多 150s(与后端任务超时一致)
  const maxAttempts = 75
  for (let i = 0; i < maxAttempts; i++) {
    await new Promise((r) => setTimeout(r, 2000))
    try {
      const res = await fetch(`${BACKEND_URL}/mcp/oauth/status/${encodeURIComponent(serverId)}`)
      if (!res.ok) continue
      const st = await res.json().catch(() => ({}))
      if (st.status === 'ok') return 'ok'
      if (st.status === 'error') return st.message || 'OAuth authorization failed'
      // 仍在 authorizing/connecting,继续等
    } catch {
      // 网络抖动,继续
    }
  }
  return 'OAuth authorization timeout'
}

async function submitInstallMcp() {
  installingMcp.value = true
  try {
    if (mcpAddMode.value === 'raw') {
      // 粘贴 JSON 模式：配置 JSON 本身含 server_id，外层 server_id 输入框不必填
      const rawText = mcpForm.value.rawJson.trim()
      if (!rawText) {
        messageUi.warning(t('addMcpModal.needRawJson'))
        return
      }
      let parsed: any
      try {
        parsed = JSON.parse(rawText)
      } catch (e: any) {
        messageUi.warning(t('addMcpModal.invalidJson', { msg: e.message || e }))
        return
      }
      // 接受三种写法:
      // (1) 直接 {"server_xxx": {"command": ...}}
      // (2) {"mcpServers": {"server_xxx": {...}}}
      // (3) {"mcpServers": {...}, "mcp_api_key": {"server_xxx": "sk-..."}}
      const servers = parsed?.mcpServers && typeof parsed.mcpServers === 'object'
        ? parsed.mcpServers
        : (parsed?.mcpServers === undefined ? parsed : {})
      if (!servers || typeof servers !== 'object' || Array.isArray(servers) || Object.keys(servers).length === 0) {
        messageUi.warning(t('addMcpModal.needServers'))
        return
      }
      const mcpApiKeys = parsed?.mcp_api_key && typeof parsed.mcp_api_key === 'object'
        ? parsed.mcp_api_key
        : undefined
      const res = await fetch(`${BACKEND_URL}/mcp/servers/raw`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ servers, mcp_api_key: mcpApiKeys }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.detail || data.message || `HTTP ${res.status}`)
      // 后端返回 {results: [{server_id, status, connected, message}, ...]}
      const results = data?.results || []
      const okCount = results.filter((r: any) => r.status === 'ok').length
      const savedCount = results.filter((r: any) => r.status === 'saved').length
      const errCount = results.filter((r: any) => r.status === 'error').length
      if (errCount === results.length) {
        throw new Error(results.map((r: any) => `${r.server_id}: ${r.message}`).join('; '))
      }
      if (okCount && !errCount) messageUi.success(t('addMcpModal.addedN', { n: okCount }))
      else if (errCount) messageUi.warning(t('addMcpModal.partialWarn', { ok: okCount, saved: savedCount, err: errCount }))
      else messageUi.warning(t('addMcpModal.allSavedWarn') )
    } else {
      const serverId = mcpForm.value.server_id.trim()
      if (!serverId) {
        messageUi.warning(t('addMcpModal.needServerId'))
        return
      }
      // 远程 URL 模式:支持 streamable_http(默认)/ sse,可选 API Key(Bearer)或自定义 headers
      const url = mcpForm.value.url.trim()
      if (!url) {
        messageUi.warning(t('addMcpModal.needUrl'))
        return
      }
      let headers: Record<string, string> = {}
      const ht = mcpForm.value.headersText.trim()
      if (ht) {
        try {
          headers = JSON.parse(ht)
        } catch {
          messageUi.warning(t('addMcpModal.needHeadersJson'))
          return
        }
      }
      const res = await fetch(`${BACKEND_URL}/mcp/servers`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          server_id: serverId,
          url,
          transport: mcpForm.value.transport || 'streamable_http',
          headers,
          api_key: mcpForm.value.apiKey.trim(),
        }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.detail || data.message || `HTTP ${res.status}`)
      // OAuth 场景:后端返回 oauth_pending,浏览器窗口已弹出,需要轮询授权结果
      if (data.status === 'oauth_pending') {
        // 等待后台 OAuth 任务完成(浏览器登录 -> 自动连接)
        oauthWaiting.value = true
        const pollResult = await waitOauthConnect(serverId)
        oauthWaiting.value = false
        if (pollResult === 'ok') {
          messageUi.success(t('addMcpModal.oauthDone'))
        } else {
          messageUi.warning(t('addMcpModal.oauthError', { msg: pollResult || t('mcpPanel.statusOffline') }))
          showAddMcpModal.value = false
          mcpForm.value = { server_id: '', package_name: '', argsText: '', url: '', transport: 'streamable_http', apiKey: '', headersText: '', rawJson: '' }
          await refreshMcpPanel()
          return
        }
      } else if (data.connected) messageUi.success(data.message || t('mcpPanel.addSuccess'))
      else messageUi.warning(data.message || t('mcpPanel.addSaved'))
    }
    showAddMcpModal.value = false
    mcpForm.value = { server_id: '', package_name: '', argsText: '', url: '', transport: 'streamable_http', apiKey: '', headersText: '', rawJson: '' }
    await refreshMcpPanel()
  } catch (e: any) {
    oauthWaiting.value = false
    messageUi.error(t('mcpPanel.addFail', { msg: e.message || e }))
  } finally {
    installingMcp.value = false
  }
}


/** 审批挂起态只活在后端内存里:「点击时 410/404」与「对账发现已不在列表」都走这里 */
class ApprovalExpiredError extends Error {}

/** 把一条消息的审批/提问标成不可续跑:卡片改为展示原因,不再给按钮 */
function markApprovalExpired(msg: any) {
  if (!msg) return
  msg.approval_expired = true
  msg.approval_pending = false
  msg.approval_id = undefined
  for (const step of msg.steps || []) {
    if (step.status === 'awaiting_approval') {
      step.status = 'skipped'
      step.result = t('chat.approvalExpiredNote')
    }
  }
}

/** 与后端对账:把 localStorage 里残留的、后端已经不认的审批卡标成已失效 */
async function syncPendingApprovals(sid: string | null) {
  if (!sid) return
  let ids: string[] = []
  try {
    const res = await fetch(`${BACKEND_URL}/chat/pending?session_id=${encodeURIComponent(sid)}`)
    if (!res.ok) return
    const data = await res.json()
    ids = Array.isArray(data?.ids) ? data.ids : []
  } catch {
    return // 后端没起来时不能误判,保留卡片原样
  }
  if (activeSessionId.value !== sid) return // 已经又切走了,别改别的会话
  const alive = new Set(ids)
  for (const msg of messages.value as any[]) {
    if (msg?.approval_id && !alive.has(msg.approval_id)) markApprovalExpired(msg)
  }
}

// 工具审批:用户在 ChatMessage 卡片点击 同意/拒绝 后回调
async function approveTool(msgIdx: number, approved: boolean, answer: string = '') {
  const msg: any = messages.value[msgIdx]
  if (!msg || !msg.approval_id) return
  if (msg.approval_expired === true) return
  // 后端会在第一次请求开始时移除 pending 记录;双击会导致第二次请求得到
  // 404,虽然第一次工具实际上已经执行成功。先在前端锁住当前审批卡片。
  if (msg.approval_pending === true) return
  const approvalId = msg.approval_id
  // 乐观更新:立即清除审批状态(工具会瞬间执行完),显示"生成中"状态
  userAborted = false // 开始审批请求时重置中断标志
  msg.approval_pending = false
  msg.approval_id = undefined
  msg.pending_question = undefined
  msg.generating = true
  loading.value = true
  publishAgentStatus('thinking', approved ? t('chat.continueProcessing') : t('chat.processingResult'))
  // 审批通过后要真的跑那个工具(可能几十秒到几分钟),同样是静默窗口,照样装看门狗
  msg.idleSec = 0
  const idleWatch = watchStreamIdle(
    (sec) => { msg.idleSec = sec >= STREAM_IDLE_SOFT_SEC ? sec : 0 },
    () => {
      if (abortController.value) abortController.value.abort()
      messageUi.error(t('chat.streamStalled', { n: STREAM_IDLE_HARD_SEC }))
    },
  )
  try {
    const res = await fetch(`${BACKEND_URL}/chat/approve`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        approval_id: approvalId,
        approve: approved,
        answer,
        session_id: activeSessionId.value || 'default',
        system_prompt: settings.value.systemPrompt || '',
        api_key: settings.value.apiKey || '',
        api_base: settings.value.baseUrl || '',
        model: settings.value.model || currentModel.value,
      }),
      signal: abortController.value?.signal,
    })
    if (!res.ok) {
      // 410(新)/404(旧后端)都是「挂起态已经没了」,属于不可续跑,别当普通报错
      if (res.status === 410 || res.status === 404) {
        markApprovalExpired(msg)
        throw new ApprovalExpiredError()
      }
      throw new Error(`HTTP ${res.status}`)
    }

    // 后端现在返回 SSE 流，逐字渲染回复（避免审批后干等）
    const reader = res.body!.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    let done = false
    const steps = msg.steps ? [...msg.steps] : []
    const toolCallAcc: Record<string, string> = {}

    while (!done) {
      const { value, done: readerDone } = await reader.read()
      if (readerDone) break
      idleWatch.touch()
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() || ''
      let currentEventType = ''
      for (const line of lines) {
        if (line.startsWith('event: ')) {
          currentEventType = line.slice(7).trim()
          continue
        }
        if (line.startsWith('data: ')) {
          const dataStr = line.slice(6)
          if (dataStr === '[DONE]') { done = true; break }
          try {
            const evt = JSON.parse(dataStr)
            handleSSEEvent(evt, currentEventType, msg, steps, toolCallAcc)
          } catch { /* skip */ }
          currentEventType = ''
        }
      }
    }

    idleWatch.stop()
    loading.value = false
    abortController.value = null
    msg.generating = false
    msg.approval_pending = false
    // 审批后续流也走句子级朗读:结尾把剩余尾巴送完
    if (ttsStreaming) flushSpeechSentence()
    ttsStreaming = false
    if (!msg.approval_id) {
      publishAgentStatus('complete', approved ? t('chat.complete') : t('chat.processedDone'))
      await saveSessionToLocalMarkdown()
      const preview = (msg.content || '').slice(0, 80).replace(/\s+/g, ' ')
      void notifyTaskComplete({
        title: 'Symbix · 任务完成',
        body: preview || '审批已通过,任务完成啦~',
      })
    } else {
      // 又出现新的审批请求，保持生成中状态
      msg.generating = false
    }

  } catch (e: any) {
    idleWatch.stop()
    loading.value = false
    msg.generating = false
    // 审批流异常/中断:同步打断句子级朗读,避免残留队列
    stopSpeak()
    ttsStreaming = false
    // 如果是重复请求,第一次通常已经完成了工具执行;不要让旧审批按钮继续
    // 可点击并再次提交同一个已经消费的 approval_id。
    if (msg.approval_id === approvalId) msg.approval_id = undefined
    msg.approval_pending = false

    if (e instanceof ApprovalExpiredError) {
      publishAgentStatus('idle', t('chat.approvalExpired'))
      messageUi.error(t('chat.approvalExpiredNote'))
      return
    }
    // 检查是否是用户主动中断（通过标志位或 AbortError 兼容不同浏览器）
    if (userAborted || e.name === 'AbortError' || e.code === 20 || e.message?.includes('abort') || e.message?.includes('fetch')) {
      console.log('=== 审批请求被用户中断 ===')
      userAborted = false
      publishAgentStatus('idle', t('chat.stopGenerate'))
      return
    }
    
    publishAgentStatus('error', t('chat.approvalFailed'))
    console.error(t('chat.approvalFailed'), e)
    messageUi.error(t('chat.approvalFailedDetail', { msg: e.message }))
  } finally {
    // 同 sendMessage:审批后的续流中断/超时也要把已生成内容落盘
    const session = sessions.value.find(s => s.id === activeSessionId.value)
    if (session) {
      session.messages = [...messages.value]
      persistSessions()
    }
  }
}

/** 提问卡:用户点选项或提交自定义回答。 */
async function answerQuestion(msgIdx: number, answer: string) {
  if (!answer || !answer.trim()) return
  // 直接在 approveTool 里传 answer → 后端 /chat/approve 会把它注入为工具结果
  await approveTool(msgIdx, true, answer.trim())
}


function scrollToBottom(instant: boolean = false) {
  if (messageListRef.value) {
    const el = messageListRef.value
    // 显式 behavior 覆盖 CSS 的 scroll-behavior:smooth,
    // 避免多次重试/新增消息时从旧位置平滑动画导致停在中间
    el.scrollTo({ top: el.scrollHeight, behavior: instant ? 'auto' : 'smooth' })
  }
}
</script>

<style scoped>
.layout {
  display: flex;
  height: 100vh;
  box-sizing: border-box; /* include titlebar padding so bottom isn't clipped */
  background: var(--bg-app);
  color: var(--text-primary);
  padding-top: 32px;
  overflow: hidden;
  min-height: 0;
}
.layout > .activity-bar,
.layout > .sidebar-container,
.layout > .chat-area {
  min-height: 0;
  height: 100%;
  align-self: stretch;
}


/* ---- Sidebar Container ---- */
.sidebar-container {
  position: relative;
  flex-shrink: 0;
  height: 100%;
  min-height: 0;
  align-self: stretch;
}


/* ---- Chat Area ---- */
.chat-area {
  flex: 1;
  display: flex;
  flex-direction: column;
  padding: 18px 24px 16px;
  overflow: hidden;
  min-width: 0;
  min-height: 0;
  height: 100%;
  box-sizing: border-box;
}
/* Keep ChatInput fully visible at the bottom */
.chat-area > :deep(.input-container) {
  flex: 0 0 auto;
  position: relative;
  z-index: 2;
}

/* token 用量一行小字:最近一轮 + 本会话累计,hover 看明细 */
.usage-line {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 0 4px 4px;
  font-size: 11px;
  line-height: 1.4;
  color: var(--text-muted, var(--text-secondary));
  opacity: 0.75;
  cursor: help;
  user-select: none;
}
.usage-line .usage-main {
  font-variant-numeric: tabular-nums;
}
.usage-line .usage-session {
  opacity: 0.7;
}
.usage-detail-btn {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 3px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-full);
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 1.5;
  cursor: pointer;
  transition: all var(--duration-fast) var(--ease-standard);
}
.usage-detail-btn:hover {
  border-color: var(--accent-500);
  color: var(--accent-500);
  background: var(--accent-soft);
}


/* ---- Message List ---- */
/* 被折叠掉的历史：一行轻量按钮，代替几十条消息的几百个 DOM 节点 */
.history-collapsed-bar {
  flex: 0 0 auto;
  align-self: center;
  margin: 6px 0 2px;
  padding: 6px 16px;
  border: 1px dashed var(--border-subtle, rgba(128, 128, 128, 0.35));
  border-radius: var(--radius-full, 999px);
  background: transparent;
  color: var(--text-muted, var(--text-secondary));
  font-size: 12px;
  line-height: 1.4;
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease;
}
.history-collapsed-bar:hover {
  background: var(--surface-hover, rgba(128, 128, 128, 0.08));
  border-color: var(--accent-500, #ef6b6e);
  color: var(--text-primary);
}

.message-list {
  flex: 1 1 auto;
  min-height: 0; /* critical: shrink so input is not pushed off-screen */
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-right: 4px;
  padding-bottom: 16px;
  scroll-behavior: smooth;
}

.message-list::-webkit-scrollbar {
  width: 5px;
}
.message-list::-webkit-scrollbar-track {
  background: transparent;
}
.message-list::-webkit-scrollbar-thumb {
  background: var(--scrollbar);
  border-radius: 3px;
}
.message-list::-webkit-scrollbar-thumb:hover {
  background: var(--scrollbar-hover);
}

/* ---- Loading ---- */
.loading-row {
  display: flex;
  justify-content: flex-start;
  margin: 4px 0;
}
.loading-bubble {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 12px 18px;
  border-radius: var(--radius-md, 8px);
  border-bottom-left-radius: 4px;
  background: var(--bg-elevated);
  border: 1px solid var(--border);
}
.loading-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent-500, #EF6B6E);
  animation: bounce 1.4s ease-in-out infinite;
}
.loading-dot:nth-child(1) { animation-delay: 0s; }
.loading-dot:nth-child(2) { animation-delay: 0.2s; }
.loading-dot:nth-child(3) { animation-delay: 0.4s; }
@keyframes bounce {
  0%, 80%, 100% { transform: scale(0.6); opacity: 0.4; }
  40% { transform: scale(1); opacity: 1; }
}
</style>

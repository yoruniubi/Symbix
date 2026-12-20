import { ref, watch } from 'vue'

/**
 * 工具返回原文在内存里保留的上限（字符）。
 *
 * 为什么必须在**写入时**截、而不是只靠显示层 `truncateResult()`：
 * 显示层只截了给用户看的那 800 字，完整原文照样整份存在 `step.result` 里。
 * 一个 `browser_snapshot` / `read_file` 的返回常常几万到几百万字符，
 * 累计几十轮后光这一项就能把 renderer 顶到几百 MB —— 而用户其实永远只能看到前 800 字。
 * 所以真正占用内存的这份要当场封顶，尾巴上标明被截了多少，便于日后回溯。
 */
export const TOOL_RESULT_KEEP = 4000

/** 截断标记尾缀。带上它是为了幂等 —— 再次 clamp 时能认出「这条已经截过了」。 */
const RESULT_CUT_MARK = '... [已截断'
const ARGS_CUT_MARK = '... [参数过长已截断'

/** 把工具返回原文压到保留上限内（幂等，短文本原样返回）。 */
export function clampToolResult(raw: string): string {
  if (typeof raw !== 'string' || raw.length <= TOOL_RESULT_KEEP) return raw
  // 已截过就直接还回去：否则第二轮会把尾部的截断说明自己再截一次，
  // 叠成「已截断 N 字... [已截断 M 字]」，而每次 map 都会调一次。
  if (raw.indexOf(RESULT_CUT_MARK) !== -1) return raw
  const cut = raw.length - TOOL_RESULT_KEEP
  return `${raw.slice(0, TOOL_RESULT_KEEP)}\n\n${RESULT_CUT_MARK} ${cut} 字，仅保留前 ${TOOL_RESULT_KEEP} 字]`
}

/**
 * 工具参数的上限（字符）。
 *
 * 参数比返回值更容易被无视：`write_file` / `create_file` 会把**整个文件内容**
 * 当参数流上来，一个几百 KB 的源码文件就是几百 KB 字符串常驻。
 * 而参数区在界面上默认是折起来的，用户几乎不会看全文 ——
 * 所以保留开头足以判断「它要干什么」，后面直接丢掉。
 */
export const TOOL_ARGS_KEEP = 2000

/** 把工具参数压到保留上限内（幂等）。 */
export function clampToolArguments(raw: string): string {
  if (typeof raw !== 'string' || raw.length <= TOOL_ARGS_KEEP) return raw
  if (raw.indexOf(ARGS_CUT_MARK) !== -1) return raw
  const cut = raw.length - TOOL_ARGS_KEEP
  return `${raw.slice(0, TOOL_ARGS_KEEP)}\n${ARGS_CUT_MARK} ${cut} 字]`
}

export interface ToolCallStep {
  id: string
  name: string
  arguments: string
  result?: string
  status: 'pending' | 'awaiting_approval' | 'approved' | 'rejected' | 'done' | 'skipped'
  need_approval?: boolean
  progress?: string
}

/** 一轮里某个文件的磁盘变更（后端 artifact_tracker 的 diff 结果）。 */
export interface FileChange {
  /** 绝对路径（Windows 反斜杠，已被 normcase） */
  path: string
  op: 'create' | 'edit' | 'delete'
  /** 变更后的字节数；delete 时是删除前的字节数 */
  size?: number
}

export interface Message {
  /**
   * 稳定唯一 id，仅前端用，不传给后端。
   *
   * 消息列表不能拿数组下标当 :key：handleEditMessage / handleRetryMessage 会
   * splice 截断中间的若干条，下标整体前移 → Vue 会错位复用同位置的旧组件，
   * 旧组件的 onUnmounted 不触发，它持有的 Blob URL / Audio 就永远不释放。
   *
   * 懒生成：历史会话从磁盘读回来的消息没有这个字段（后端不存它），
   * 渲染时用 `msg.uid ?? idx` 兜底；新建的消息一律挂上。
   */
  uid?: string
  role: 'user' | 'assistant'
  content: string
  reasoning?: string
  steps?: ToolCallStep[]
  /**
   * 本轮真正落盘 / 改掉 / 删掉的文件（后端轮末磁盘快照 diff 得出）。
   *
   * 替代「靠工具名 + 正则扫参数」的产物推断：Agent 用终端命令写盘时那个办法
   * 会漏，命令里提到的输入文件又会被误当产物。这里只认磁盘上真变了的东西。
   */
  fileChanges?: FileChange[]
  approval_id?: string
  /** 审批/提问已失效(后端重启或挂起态被清理):卡片只展示原因,不再可点 */
  approval_expired?: boolean
  /** 上游中断重试中:非空时前端显示「正在重新生成」提示(内容已清空重来) */
  retryHint?: string
  /** 本轮后端自动判决的执行模式(reactive / plan_solve):聊天页据此显示角标 */
  act_mode?: string
  /** 主动搭话开场气泡(宠物先说的话,点击弹幕气泡后进入会话的那条) */
  proactive?: boolean
  /** 运行中插话:任务进行中补充的话,按顺序原样上屏(带「插话」徽标) */
  injected?: string[]
}

export interface Session {
  id: string
  title: string
  messages: Message[]
  /** 是否已用 AI 生成过标题（避免重复请求） */
  titleGenerated?: boolean
}

const CHAT_STORE_KEY = 'symbix_chat_sessions'
/** 当前会话 id 也要落盘:否则 webview 一重载就回到 null,聊天区空白而侧栏还在 */
const CHAT_ACTIVE_KEY = 'symbix_active_session'

/**
 * 会话内容的落盘介质:IndexedDB(而不是 localStorage)。
 *
 * 为什么必须换:localStorage 每次写入,Chromium 都会把 `newValue` 广播给同源
 * 所有 webview(StorageEvent)。home / 弹幕 / 设置窗压根不用会话数据,却要各自
 * 新分配一份 1.8MB 的字符串 —— 上游慢输出时一轮里要写十几次,V8
 * LargeObjectSpace 被这些一次性大字符串灌满,renderer 内存脉冲式冲到 GB 级。
 * IndexedDB 的写入既不跨窗口广播,也没有 5MB 上限,还是异步落盘不阻塞主线程。
 */
const IDB_NAME = 'symbix_chat'
const IDB_VERSION = 1
const IDB_SESSIONS = 'sessions'
/** 迁移标记:'1' = 旧 localStorage 数据已经搬进 IDB,不必再搬 */
const IDB_MIGRATED_KEY = 'symbix_chat_idb_migrated'

/** 落盘的会话记录:多存一个序号,IDB 按主键排序读回来,靠它还原「新→旧」顺序 */
type StoredSession = Session & { _seq?: number }

let dbPromise: Promise<IDBDatabase> | null = null

function openDb(): Promise<IDBDatabase> {
  if (dbPromise) return dbPromise
  const p = new Promise<IDBDatabase>((resolve, reject) => {
    if (typeof indexedDB === 'undefined') {
      reject(new Error('IndexedDB 不可用'))
      return
    }
    const req = indexedDB.open(IDB_NAME, IDB_VERSION)
    req.onupgradeneeded = () => {
      const db = req.result
      if (!db.objectStoreNames.contains(IDB_SESSIONS)) {
        db.createObjectStore(IDB_SESSIONS, { keyPath: 'id' })
      }
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error || new Error('IndexedDB 打开失败'))
    req.onblocked = () => reject(new Error('IndexedDB 被其它窗口占用'))
  })
  dbPromise = p
  // 打开失败不要把失败的 promise 永久缓存住(下次还可能成功)
  p.catch(() => { dbPromise = null })
  return p
}

/** 等事务真正 commit(而不是等单条请求 success)。 */
function txDone(tx: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve()
    tx.onerror = () => reject(tx.error || new Error('IndexedDB 事务失败'))
    tx.onabort = () => reject(tx.error || new Error('IndexedDB 事务被中止'))
  })
}

async function idbReadAll(): Promise<Session[]> {
  const db = await openDb()
  const tx = db.transaction(IDB_SESSIONS, 'readonly')
  const req = tx.objectStore(IDB_SESSIONS).getAll()
  const rows = await new Promise<StoredSession[]>((resolve, reject) => {
    req.onsuccess = () => resolve((req.result as StoredSession[]) || [])
    req.onerror = () => reject(req.error || new Error('读取会话失败'))
  })
  // IDB 按主键(id)排序返回,顺序是乱的,得靠 _seq 还原
  rows.sort((a, b) => (a._seq ?? 0) - (b._seq ?? 0))
  return rows.map((s) => {
    const { _seq, ...rest } = s
    return normalizeSession(rest)
  })
}

async function idbWriteAll(list: Session[]): Promise<void> {
  const db = await openDb()
  const tx = db.transaction(IDB_SESSIONS, 'readwrite')
  const store = tx.objectStore(IDB_SESSIONS)
  // 先清再写:被删掉的会话不会「删了又回来」
  store.clear()
  list.forEach((s, i) => store.put({ ...s, _seq: i }))
  await txDone(tx)
}

async function idbClear(): Promise<void> {
  const db = await openDb()
  const tx = db.transaction(IDB_SESSIONS, 'readwrite')
  tx.objectStore(IDB_SESSIONS).clear()
  await txDone(tx)
}

/** 补齐旧数据缺的字段(没有 id 的补 UUID)。 */
function normalizeSession(s: any): Session {
  return {
    ...s,
    id: s?.id || crypto.randomUUID(),
    title: s?.title || '新对话',
    messages: s?.messages || [],
    titleGenerated: !!s?.titleGenerated,
  }
}

function loadPersistedSessions(): Session[] {
  try {
    const raw = localStorage.getItem(CHAT_STORE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw) as any[]
    return parsed.map(normalizeSession)
  } catch {
    return []
  }
}

/**
 * 持久化失败的原因(空串 = 正常)。
 *
 * localStorage 只有 5MB,长会话带 steps/result 很容易撞线。以前这里是无条件
 * `catch {}`,写失败完全无声 —— 用户看到的是「历史突然没了」,却没有任何提示。
 * 现在把失败原因暴露出去,由聊天页弹一次警告。
 */
const persistError = ref<string>('')

/**
 * 持久化软预算(字符) —— 只在 IndexedDB 不可用、退回 localStorage 时才生效。
 *
 * localStorage 上限约 5M(Chromium 按 UTF-16 算,2 字节/字符),一份长会话
 * 带 steps/result 实测能到 1.8M 字符。一旦撞线就是整份写不进去,用户看到的是
 * 「历史突然没了」,所以退回 localStorage 时要先降级再写。
 */
const PERSIST_BUDGET_CHARS = 2_000_000

/** 降级一档:把步骤 result 正文换成占位(完整历史后端还有一份)。 */
function stripStepResults(list: Session[]): Session[] {
  return list.map((s) => ({
    ...s,
    messages: (s.messages || []).map((m) => {
      if (!m?.steps?.length) return m
      return {
        ...m,
        steps: m.steps.map((st) =>
          typeof st?.result === 'string' && st.result.length > 120
            ? { ...st, result: `... [结果正文未持久化,原 ${st.result.length} 字]` }
            : st,
        ),
      }
    }),
  }))
}

/** 降级二档:从最老的会话开始丢,直到能塞进预算(至少留最新的一个)。 */
function dropOldestUntilFits(list: Session[]): Session[] {
  const kept: Session[] = []
  let size = 2
  for (let i = list.length - 1; i >= 0; i--) {
    const one = JSON.stringify(list[i]).length + 1
    // 只留一个时即使超预算也要留,否则历史会彻底空白
    if (kept.length && size + one > PERSIST_BUDGET_CHARS) break
    kept.unshift(list[i])
    size += one
  }
  return kept
}

function saveSessionsToLocal(sessions: Session[]) {
  try {
    let payload = JSON.stringify(sessions)
    let degrade = ''
    if (payload.length > PERSIST_BUDGET_CHARS) {
      const noResults = stripStepResults(sessions)
      payload = JSON.stringify(noResults)
      degrade = 'results'
      if (payload.length > PERSIST_BUDGET_CHARS) {
        payload = JSON.stringify(dropOldestUntilFits(noResults))
        degrade = 'sessions'
      }
    }
    localStorage.setItem(CHAT_STORE_KEY, payload)
    persistError.value = ''
    if (degrade) {
      console.warn(`[chat] 会话持久化已降级(${degrade}),${payload.length} 字符`)
    }
  } catch (e) {
    persistError.value = e instanceof Error ? e.message : String(e)
    console.error('[chat] 会话持久化失败(localStorage 可能已满):', e)
  }
}

const messages = ref<Message[]>([])
// 惰性加载:路由是静态 import 的,ChatWindow 一被引入就会跑模块顶层。
// 把会话读取提到顶层意味着 home / 弹幕 / 设置窗启动时都白解析一份完整
// 会话列表(长会话下 JSON.parse 出来的对象比原字符串还大好几倍),而这些窗口
// 压根用不到 —— 现在更彻底:连 IndexedDB 都不打开,谁用谁调 hydrateSessions()。
const sessions = ref<Session[]>([])
/** 会话是否已经从 IndexedDB 读回。写盘要等它为 true,否则会用空数组把历史冲掉 */
const hydrated = ref(false)
/** IndexedDB 不可用时退回 localStorage 旧路径 */
let useLocalFallback = false
let hydratePromise: Promise<void> | null = null

/**
 * 一次性把旧 localStorage 里的会话搬进 IndexedDB。
 *
 * 故意**不删**旧的 symbix_chat_sessions:万一要回滚到旧版本,历史还在。
 * 它不再被写入,所以也不会再产生跨窗口广播。
 */
async function migrateLocalToIdb(): Promise<void> {
  let done = ''
  try {
    done = localStorage.getItem(IDB_MIGRATED_KEY) || ''
  } catch {}
  if (done === '1') return
  const old = loadPersistedSessions()
  if (old.length) {
    await idbWriteAll(old)
    console.log(`[chat] 已把 ${old.length} 个会话从 localStorage 迁移到 IndexedDB`)
  }
  try {
    localStorage.setItem(IDB_MIGRATED_KEY, '1')
  } catch {}
}

/** 读回全部会话(幂等:多次调用共用同一个 promise)。 */
export function hydrateSessions(): Promise<void> {
  if (hydratePromise) return hydratePromise
  hydratePromise = (async () => {
    try {
      await migrateLocalToIdb()
      sessions.value = await idbReadAll()
    } catch (e) {
      useLocalFallback = true
      console.warn('[chat] IndexedDB 不可用,回退 localStorage:', e)
      sessions.value = loadPersistedSessions()
    }
    hydrated.value = true
  })()
  return hydratePromise
}

/** 写盘入口:优先 IndexedDB,不可用时退回 localStorage。 */
function saveSessions(list: Session[]) {
  // 还没水合完就写 = 拿空数组冲掉历史
  if (!hydrated.value) return
  if (useLocalFallback) {
    saveSessionsToLocal(list)
    return
  }
  let plain: Session[]
  try {
    // 结构化克隆拿不了 Vue 的响应式 Proxy(DataCloneError),先 JSON 化一次。
    // 这一步只发生在写入方(聊天窗)自己的堆里,不再跨窗口广播。
    plain = JSON.parse(JSON.stringify(list)) as Session[]
  } catch (e) {
    persistError.value = e instanceof Error ? e.message : String(e)
    return
  }
  idbWriteAll(plain).then(
    () => {
      persistError.value = ''
    },
    (e) => {
      persistError.value = e instanceof Error ? e.message : String(e)
      console.error('[chat] 会话写入 IndexedDB 失败:', e)
    },
  )
}

function loadPersistedActiveId(): string | null {
  try {
    return localStorage.getItem(CHAT_ACTIVE_KEY) || null
  } catch {
    return null
  }
}

/** 当前激活会话 id，null 表示尚未绑定会话（欢迎页 / 新对话未发消息） */
const activeSessionId = ref<string | null>(loadPersistedActiveId())

// 模块级单例,整个应用生命周期只需一个 watcher
watch(activeSessionId, (id) => {
  try {
    if (id) localStorage.setItem(CHAT_ACTIVE_KEY, id)
    else localStorage.removeItem(CHAT_ACTIVE_KEY)
  } catch {}
})

/**
 * 把后端 /chat 返回的 steps 数组映射成前端 ToolCallStep[]。
 */
export function mapBackendSteps(
  rawSteps: any[],
  pendingTool?: any,
): ToolCallStep[] {
  const steps: ToolCallStep[] = []
  for (const s of rawSteps || []) {
    if (s.type === 'tool_call') {
      steps.push({
        id: s.id,
        name: s.name,
        arguments: clampToolArguments(typeof s.arguments === 'string' ? s.arguments : JSON.stringify(s.arguments ?? {})),
        need_approval: !!s.need_approval,
        status: pendingTool && pendingTool.id === s.id ? 'awaiting_approval' : 'pending',
      })
    } else if (s.type === 'tool_calls') {
      for (const tc of s.tool_calls || []) {
        steps.push({
          id: tc.id,
          name: tc.name,
          arguments: clampToolArguments(typeof tc.arguments === 'string' ? tc.arguments : JSON.stringify(tc.arguments ?? {})),
          need_approval: false,
          status: 'pending',
        })
      }
    } else if (s.type === 'tool_result') {
      const target = steps.find(st => st.id === s.tool_call_id || st.id === s.id)
      if (target) {
        target.result = clampToolResult(typeof s.content === 'string'
          ? s.content
          : (typeof s.output === 'string' ? s.output : JSON.stringify(s.content ?? s.output ?? '')))
        target.status = s.approved === false ? 'rejected' : 'done'
      } else {
        steps.push({
          id: s.tool_call_id || s.id || '',
          name: s.name || '(结果)',
          arguments: '',
          result: clampToolResult(typeof s.content === 'string' ? s.content : JSON.stringify(s.content ?? '')),
          status: s.approved === false ? 'rejected' : 'done',
        })
      }
    }
  }
  return steps
}

export function useChatStore() {
  // 立刻起读(不阻塞 setup);聊天窗在 onMounted 里再 await 一次拿结果
  void hydrateSessions()

  function persistSessions() {
    saveSessions(sessions.value)
  }

  function findSessionIndex(id: string): number {
    return sessions.value.findIndex(s => s.id === id)
  }

  function getActiveSession(): Session | null {
    if (!activeSessionId.value) return null
    return sessions.value.find(s => s.id === activeSessionId.value) || null
  }

  async function clearAllSessions() {
    sessions.value = []
    messages.value = []
    activeSessionId.value = null
    try {
      localStorage.removeItem(CHAT_STORE_KEY)
      localStorage.removeItem(CHAT_ACTIVE_KEY)
    } catch {}
    try {
      await idbClear()
    } catch (e) {
      console.warn('[chat] 清空 IndexedDB 会话失败:', e)
    }
  }

  return {
    messages,
    sessions,
    hydrated,
    hydrateSessions,
    persistError,
    activeSessionId,
    persistSessions,
    findSessionIndex,
    getActiveSession,
    clearAllSessions,
  }
}
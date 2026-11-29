import sqlite3
import re
import json
import asyncio
from typing import Optional, Any
from threading import Lock
from datetime import datetime, timezone

import jieba
from rank_bm25 import BM25Okapi


# ═══════════════════════════════════════════════════════════════════
# 停用词表（中文常用 + 英文常用）
# ═══════════════════════════════════════════════════════════════════

_STOP_WORDS: set[str] = {
    # 中文
    "的", "了", "在", "是", "我", "有", "和", "就", "不", "人", "都", "一",
    "一个", "上", "也", "很", "到", "说", "要", "去", "你", "会", "着",
    "没有", "看", "好", "自己", "这", "他", "她", "它", "们", "那", "些",
    "什么", "怎么", "如何", "为什么", "因为", "所以", "但是", "然而",
    "可以", "这个", "那个", "如果", "的话", "吧", "吗", "呢", "啊", "嘛",
    "哦", "嗯",
    "被", "把", "让", "从", "对", "与", "或", "且", "向",
    "已", "还", "又", "再", "能", "能够", "应该", "可能", "可以",
    "多", "少", "更", "最", "非常", "比较", "特别", "相当", "有点",
    "已经", "正在", "将要", "曾经", "一直", "总是", "偶尔", "经常",
    "需要", "想要", "希望", "觉得", "认为", "知道", "了解", "明白",
    "比如", "例如", "包括", "除了", "另外", "此外", "然后", "接着",
    "目前", "现在", "当时", "刚才", "最近", "以前", "以后", "将来",
    "今天", "明天", "昨天", "今年", "去年", "明年",
    "关于", "对于", "至于", "按照", "根据", "经过", "通过",
    "里面", "外面", "上面", "下面", "前面", "后面",
    "时候", "地方", "东西", "事情", "情况", "关系", "问题",
    # 英文
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "having", "do", "does", "did", "doing",
    "will", "would", "could", "should", "may", "might", "must", "shall",
    "can", "just", "not", "no", "nor",
    "and", "or", "but", "if", "else", "when", "where", "which", "who",
    "whom", "this", "that", "these", "those", "it", "its", "all", "each",
    "every", "both", "few", "more", "most", "other", "some", "such",
    "only", "own", "same", "so", "than", "too", "very",
    "about", "above", "after", "again", "against", "below", "between",
    "by", "for", "from", "in", "into", "of", "off", "on", "out",
    "over", "through", "to", "under", "up", "with",
    "here", "there", "now", "then", "also", "however", "therefore",
    "my", "your", "his", "her", "our", "their", "me", "him", "us", "them",
    "am", "at", "as", "because", "before", "during", "since", "while",
    "let", "go", "we", "you", "he", "she", "they", "what",
}

# 合法 category 枚举
_VALID_CATEGORIES: set[str] = {
    "identity", "preference", "habit", "goal", "constraint", "other",
}

# 跨会话自动注入时放行的类别。
# identity/preference 放在哪个对话里都成立(「用户在做 X 项目」「偏好中文回答」),
# 而 habit/goal/constraint/other 是强场景绑定的过程细节 —— 别的项目/别的任务的细节
# 自动冒到当前对话里就是「跨对话串味」。这类改由 search_memories 工具按需显式查。
_CROSS_SESSION_INJECT_CATEGORIES: set[str] = {"identity", "preference"}

# 注入块的使用纪律:BM25 只有词面,分不清「同一个词、不同项目」,
# 所以必须明确告诉模型「这是背景,无关就别提」,否则它会把别处的场景当成本轮上下文。
_MEMORY_INJECT_HEADER = "[用户长期记忆 · 仅作背景参考]"
_MEMORY_INJECT_DISCIPLINE = (
    "以下片段按字面关联从历史对话里挑出,可能来自**其他对话或其他项目**,不代表当前上下文。\n"
    "只有当它与用户当前的问题直接相关时才使用它;若无关,不要主动提起,也不要把它"
    "当成当前任务的设定 —— 尤其不要用记忆里的项目名/文件名/场景去替用户设定或猜测当前在做什么。\n"
    "用户没明说当前在做什么时,直接问用户,不要拿记忆里的项目名去指代「这个项目」。\n"
    "需要其他历史细节时,用 `search_memories` 工具主动查。"
)


# ═══════════════════════════════════════════════════════════════════
# Extraction prompt
# ═══════════════════════════════════════════════════════════════════

EXTRACTION_PROMPT = """你是一个记忆提取器。阅读以下对话片段，提取其中关于用户的持久性事实。

规则：
1. 每条事实必须是独立的、原子的一句话（一条只包含一个信息点）
2. 只提取持久性信息：身份、偏好、习惯、目标、约束条件
3. 忽略临时性内容：情绪状态、单次任务细节、寒暄
4. 如果没有值得记录的内容，输出空数组
5. 只输出 JSON，不要任何解释性文字

**不要提取**下面这些（它们不是持久事实，写进库里只会变成噪音）：
- 任务请求/待办：「希望给项目添加 STT 功能」「需要某本书的电子教材」——做完就失效。
  除非用户明确说「记住我喜欢/我习惯…」，否则不记。
- 进度快照：「当前进度为第 2 天」「已完成第一部分」——进度天然会过时，
  断线续跑靠的是会话摘要，不是长期记忆。
- 一次性的操作细节：「某网站有 60 字符上限」「正在调研某个包名是否被占用」。
- 你猜测的规律：只记用户明说的、或对话里反复出现的；单次出现的行为不要归纳成「习惯」。

判断标准：这条记忆在**三个月后**还成立吗？到时还用得上吗？
两个问题有一个答不准，就不要记。

对话片段：
{chunk}

输出格式：
[
  {"content": "用户是软件工程师", "category": "identity"},
  {"content": "用户偏好简洁的代码注释", "category": "preference"}
]"""


# ═══════════════════════════════════════════════════════════════════
# Decision prompt
# ═══════════════════════════════════════════════════════════════════

DECISION_PROMPT = """以下是一条新提取的候选事实，以及库中可能相关的已有记忆。

新事实: "{content}" (类别: {category})

已有相关记忆:
{similar_formatted}

请判断应该执行的操作：
- ADD: 新事实独立成立，与已有记忆不冲突，新增一条
- UPDATE: 新事实是对某条已有记忆的更新/修正，标注要更新哪条（target_id）
- DELETE: 新事实使某条已有记忆过时/不再成立，标注废弃哪条（target_id）
- NONE: 新事实与已有记忆重复，无需任何操作

**重复的判定**（这是最容易判错的）：两条记忆说的是**同一件事**吗？
只是措辞或详略不同（如「电脑CPU是i5-12500H」vs「工作电脑为i5-12500H（12核16线程）」）
不算新事实 —— 新表述没有新增信息时选 NONE；明显更完整/更准确时选 UPDATE
（target_id 填旧记忆的 id，旧条目会被标记废弃）。
拿不准时选 NONE：宁可漏存，也不要存重。

只输出JSON: {"action": "ADD|UPDATE|DELETE|NONE", "target_id": 数字或null, "reason": "一句话说明原因"}"""


# ═══════════════════════════════════════════════════════════════
# Consolidation prompt（定期整理：去重 + 清理过时）
# ═══════════════════════════════════════════════════════════════

CONSOLIDATION_PROMPT = """你在整理一个用户的长期记忆库。今天是 {today}。
下面是库中的 {count} 条记忆，格式为「id|类别|创建日期|内容」。请逐条审查，找出两类问题：

1. duplicate（重复）：两条或多条记忆说的是**同一件事**，只是措辞或详略不同。
   保留信息最完整的一条，其余标为 duplicate 并用 keep_id 指向保留的那条。
2. stale（过时）：记忆描述的状态已不再成立 —— 任务已完成、计划已改变、
   进度快照已失效、一次性细节已无意义。

审查要点：
- 身份类（姓名、学校、专业、技术栈、设备型号）几乎总是保留，除非与其他条重复
- 偏好类（喜欢简洁、偏好中文）通常长期成立
- 「正在做X」「计划做X」「当前进度为第N天」类最容易过时，重点审查：
  创建日期久远且明显是短期任务的，倾向判 stale
- 拿不准就保留。宁可漏删，不可误删 —— 误删一条真实偏好比多留一条噪音严重得多

记忆列表：
{listing}

只输出 JSON（没有问题就输出空数组）：
[
  {"id": 12, "verdict": "duplicate", "keep_id": 11, "reason": "与11重复"},
  {"id": 20, "verdict": "stale", "reason": "教材已获取，此事已完成"}
]"""


# ═══════════════════════════════════════════════════════════════════
# MemoryStore
# ═══════════════════════════════════════════════════════════════════

class MemoryStore:
    """原子记忆存储 + BM25 + 字符 n-gram 检索。

    与 ConversationMemory 共用同一个 db 文件，
    但操作独立的 memories 表。
    """

    def __init__(
        self,
        db_path: str,
        llm_client: Any,                # SymbixClient 实例（用于调 LLM）
        extraction_model: str = "gpt-4o-mini",
        default_user_id: str = "default",
    ):
        self.db_path = db_path
        self.llm_client = llm_client
        # 仅作最后兜底：正常情况下 _resolve_model 会跟随用户当前选的模型
        self.model = extraction_model or ""
        self.default_user_id = default_user_id

        self._stop_words = _STOP_WORDS.copy()
        self._conn: Optional[sqlite3.Connection] = None
        self._lock = Lock()

        # BM25 索引缓存：{user_id: (bm25, ids, contents, categories, sessions)}
        self._bm25_cache: dict[str, tuple] = {}

    def _resolve_model(self, override: Optional[str] = None) -> str:
        """决定后台记忆链路用哪个模型。

        回退顺序：显式 override → 当前 active provider 的模型 → 构造时的兜底值。
        之前直接退回硬编码的 gpt-4o-mini，在自定义中转网关上会 503 model_not_found，
        而失败只写进控制台日志 → 记忆永远是空的。
        """
        if override:
            return override
        registry = getattr(self.llm_client, "registry", None)
        try:
            active = registry.get_active() if registry is not None else None
        except Exception:
            active = None
        return (getattr(active, "model", "") or self.model or "")

    # ═══════════════════════════════════════════════════════════════
    # 分词 / 文本预处理
    # ═══════════════════════════════════════════════════════════════

    def tokenize(self, text: str) -> list[str]:
        """jieba 分词 + 停用词过滤，返回有意义词条的列表。

        中文用 jieba 精确模式；英文/数字按单词边界切分。
        过滤单字符、纯标点、停用词。
        """
        if not text:
            return []

        tokens: list[str] = []

        # 中文分词
        chinese_chars = re.findall(r'[\u4e00-\u9fff\u3400-\u4dbf]+', text)
        for chunk in chinese_chars:
            tokens.extend(jieba.lcut(chunk, cut_all=False))

        # 英文/数字分词
        non_chinese = re.sub(r'[\u4e00-\u9fff\u3400-\u4dbf]+', ' ', text)
        eng_tokens = re.findall(r'[a-zA-Z0-9_]+', non_chinese)
        tokens.extend(t.lower() for t in eng_tokens if len(t) >= 2)

        # 停用词过滤 + 短词过滤
        result: list[str] = []
        for t in tokens:
            stripped = t.strip().lower()
            if not stripped or len(stripped) <= 1:
                continue
            if stripped in self._stop_words:
                continue
            result.append(stripped)

        return result

    def char_ngrams(self, text: str, n: int = 2) -> set[str]:
        """字符级 n-gram 集合，不依赖分词器。

        任意文本（中英文混合）按字符滑动窗口切 n-gram。
        """
        if not text or n < 1:
            return set()

        text = text.strip()
        if len(text) < n:
            return {text}

        grams: set[str] = set()
        for i in range(len(text) - n + 1):
            gram = text[i:i + n]
            if gram.strip():
                grams.add(gram)

        return grams

    def ngram_similarity(self, a: str, b: str, n: int = 2) -> float:
        """Jaccard 相似度：|A ∩ B| / |A ∪ B|，基于字符 n-gram。

        作为 BM25 无法匹配时的兜底相似度。
        """
        if not a or not b:
            return 0.0

        set_a = self.char_ngrams(a, n)
        set_b = self.char_ngrams(b, n)

        if not set_a or not set_b:
            return 0.0

        intersection = len(set_a & set_b)
        union = len(set_a | set_b)

        return intersection / union if union > 0 else 0.0

    # ═══════════════════════════════════════════════════════════════
    # SQLite 连接管理
    # ═══════════════════════════════════════════════════════════════

    def _ensure_conn(self) -> sqlite3.Connection:
        """延迟初始化 SQLite 连接,线程安全。首次连接时创建 memories 表。"""
        if self._conn is None:
            with self._lock:
                if self._conn is None:
                    self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
                    self._conn.execute("PRAGMA journal_mode=WAL")
                    self._conn.execute("PRAGMA foreign_keys=ON")
                    # memories 表(长期记忆)。之前只连库不建表,
                    # run_pipeline INSERT 会直接 no such table → 补上。
                    self._conn.execute("""
                        CREATE TABLE IF NOT EXISTS memories (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            user_id TEXT NOT NULL DEFAULT 'default',
                            content TEXT NOT NULL,
                            category TEXT NOT NULL DEFAULT 'other',
                            tokens TEXT NOT NULL DEFAULT '',
                            status TEXT NOT NULL DEFAULT 'active',
                            superseded_by INTEGER,
                            source_session_id TEXT,
                            confidence REAL DEFAULT 1.0,
                            access_count INTEGER NOT NULL DEFAULT 0,
                            created_at TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        )
                    """)
                    self._conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_mem_user_status ON memories(user_id, status)"
                    )
                    # 提取游标：记录每个会话「已提取到哪条消息」。
                    # 没有它的话，超过阈值的会话每轮都会把最近的消息重复提取一遍。
                    self._conn.execute("""
                        CREATE TABLE IF NOT EXISTS memory_cursors (
                            session_id TEXT PRIMARY KEY,
                            last_message_id INTEGER NOT NULL DEFAULT 0,
                            updated_at TEXT NOT NULL
                        )
                    """)
                    self._conn.commit()
        return self._conn

    # ══════════════════════════════════════════════════════════════
    # 提取游标（增量提取）
    # ══════════════════════════════════════════════════════════════

    def get_extraction_cursor(self, session_id: str) -> int:
        """返回该会话已提取到的消息 id（无记录则为 0）。"""
        try:
            conn = self._ensure_conn()
            row = conn.execute(
                "SELECT last_message_id FROM memory_cursors WHERE session_id=?",
                (session_id,),
            ).fetchone()
            return int(row[0]) if row else 0
        except Exception as e:
            print(f"[MemoryStore] 读提取游标失败: {e}")
            return 0

    def set_extraction_cursor(self, session_id: str, last_message_id: int) -> None:
        """记录该会话已提取到的消息 id（提取成功后调用）。"""
        try:
            conn = self._ensure_conn()
            conn.execute(
                """INSERT INTO memory_cursors (session_id, last_message_id, updated_at)
                   VALUES (?, ?, ?)
                   ON CONFLICT(session_id) DO UPDATE SET
                     last_message_id=excluded.last_message_id,
                     updated_at=excluded.updated_at""",
                (session_id, int(last_message_id), datetime.now(timezone.utc).isoformat()),
            )
            conn.commit()
        except Exception as e:
            print(f"[MemoryStore] 写提取游标失败: {e}")

    # ═══════════════════════════════════════════════════════════════
    # BM25 索引构建 & 检索
    # ═══════════════════════════════════════════════════════════════

    def _build_bm25_index(self, user_id: str) -> tuple:
        """构建/重建 BM25 内存索引。

        返回 (bm25, ids, contents, categories, sessions)，同时缓存到 self._bm25_cache。
        索引为空的场景也缓存（空 corpus），避免反复查询 SQLite。
        """
        conn = self._ensure_conn()
        rows = conn.execute(
            """SELECT id, content, category, tokens, source_session_id
               FROM memories
               WHERE status = 'active' AND user_id = ?""",
            (user_id,),
        ).fetchall()

        ids: list[int] = []
        contents: list[str] = []
        categories: list[str] = []
        sessions: list[str] = []
        corpus: list[list[str]] = []

        for row in rows:
            ids.append(row[0])
            contents.append(row[1])
            categories.append(row[2])
            sessions.append(row[4] or "")
            # 用已缓存的 tokens 列（空格分隔）
            raw_tokens = row[3]
            if raw_tokens:
                corpus.append(raw_tokens.split(" "))
            else:
                # 兜底：现场分词（极少数情况）
                corpus.append(self.tokenize(row[1]))

        if corpus:
            bm25 = BM25Okapi(corpus)
        else:
            bm25 = None

        cached = (bm25, ids, contents, categories, sessions)
        self._bm25_cache[user_id] = cached
        return cached

    def _invalidate_bm25_cache(self, user_id: str) -> None:
        """清空指定 user_id 的 BM25 缓存，下次检索时重建。"""
        self._bm25_cache.pop(user_id, None)

    def search_similar(
        self,
        query: str,
        user_id: Optional[str] = None,
        k: int = 5,
        min_score: float = 0.15,
    ) -> list[dict]:
        """BM25 + n-gram 兜底检索，返回 [{id, content, category, score}]。

        1. 若 BM25 无索引或 corpus 为空 → 返回 []
        2. BM25 打分；若全部低于阈值 → 用 ngram_similarity 补充
        3. 取 max(BM25, n-gram) 作为最终分，过滤 < min_score，取 top-k
        """
        uid = user_id or self.default_user_id

        cached = self._bm25_cache.get(uid)
        if cached is None:
            cached = self._build_bm25_index(uid)

        bm25, ids, contents, categories, sessions = cached
        if bm25 is None or not ids:
            return []

        query_tokens = self.tokenize(query)
        if not query_tokens:
            return []

        bm25_scores = bm25.get_scores(query_tokens)   # list[float], len = len(ids)

        # 如果全部 BM25 分低于阈值，尝试 n-gram 兜底
        all_below_threshold = all(s < min_score for s in bm25_scores)

        scored: list[dict] = []
        for i, (mid, content, cat) in enumerate(zip(ids, contents, categories)):
            final_score = bm25_scores[i]
            if all_below_threshold:
                ng_score = self.ngram_similarity(query, content)
                final_score = max(final_score, ng_score)

            if final_score >= min_score:
                scored.append({
                    "id": mid,
                    "content": content,
                    "category": cat,
                    "source_session_id": sessions[i],
                    "score": round(final_score, 4),
                })

        # 降序取 top-k
        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:k]

    # ═══════════════════════════════════════════════════════════════
    # 提取阶段（Extraction）
    # ═══════════════════════════════════════════════════════════════

    async def extract_facts(
        self,
        dialogue_chunk: str,
        override_model: Optional[str] = None,
        override_api_key: Optional[str] = None,
        override_api_base: Optional[str] = None
    ) -> list[dict]:
        """调 LLM 从对话片段提取原子事实。

        返回 [{"content": "...", "category": "...", "tokens": "..."}, ...]
        每条 fact 已预计算 tokens。
        """
        if not dialogue_chunk.strip():
            return []

        model = self._resolve_model(override_model)
        system_prompt = EXTRACTION_PROMPT.replace("{chunk}", dialogue_chunk)

        try:
            result = await self.llm_client.chat(
                user_input="请提取记忆事实。",
                history=[],
                override_model=model,
                override_api_key=override_api_key,
                override_api_base=override_api_base,
                system_prompt=system_prompt,
            )
            raw = result.get("content", "").strip()
            # 上游报错(坏 key / 坏 base / 超时)时 content 为空,明确记日志再返回空结果
            if not raw and result.get("error"):
                print(f"[MemoryStore] extract_facts 上游报错: {result['error']}")
                return []
        except Exception as e:
            print(f"[MemoryStore] extract_facts LLM error: {e}")
            return []

        # 解析 JSON
        facts = self._parse_json_array(raw)

        # 校验 + 预计算 tokens
        validated: list[dict] = []
        for f in facts:
            content = (f.get("content") or "").strip()
            if not content:
                continue
            cat = (f.get("category") or "").strip().lower()
            if cat not in _VALID_CATEGORIES:
                cat = "other"

            tokens_str = " ".join(self.tokenize(content))

            validated.append({
                "content": content,
                "category": cat,
                "tokens": tokens_str,
            })

        return validated

    def _parse_json_array(self, raw: str) -> list[dict]:
        """尽力从 LLM 原始返回中解析 JSON 数组。"""
        if not raw:
            return []

        # 移除 markdown ```json ... ``` 外壳
        cleaned = re.sub(r'^```(?:json)?\s*', '', raw.strip())
        cleaned = re.sub(r'\s*```$', '', cleaned)

        try:
            parsed = json.loads(cleaned)
            if isinstance(parsed, list):
                return [item for item in parsed if isinstance(item, dict)]
            elif isinstance(parsed, dict):
                return [parsed]
            else:
                return []
        except json.JSONDecodeError:
            # 尝试从文本中提取 JSON 数组片段
            match = re.search(r'\[.*\]', cleaned, re.DOTALL)
            if match:
                try:
                    parsed = json.loads(match.group(0))
                    if isinstance(parsed, list):
                        return [item for item in parsed if isinstance(item, dict)]
                except json.JSONDecodeError:
                    pass
            return []

    # ═══════════════════════════════════════════════════════════════
    # 决策阶段（Update Logic）
    # ═══════════════════════════════════════════════════════════════

    async def decide_action(
        self,
        candidate: dict,
        user_id: Optional[str] = None,
        override_model: Optional[str] = None,
        override_api_key: Optional[str] = None,
        override_api_base: Optional[str] = None,
    ) -> dict:
        """调 LLM 判断对新提取事实应采取的操作（ADD/UPDATE/DELETE/NONE）。

        candidate = {"content": "...", "category": "..."}
        返回 {"action": "ADD|UPDATE|DELETE|NONE", "target_id": int|null, "reason": "..."}
        """
        uid = user_id or self.default_user_id
        content = candidate.get("content", "")
        category = candidate.get("category", "")

        # 检索已有相似记忆。
        # 窗口故意比检索阶段宽(k=5、阈值降到 0.08):这里的目的不是「找最像的」,
        # 而是「把所有可能的重复都捞出来给 LLM 看」。同义改写的 BM25 分往往
        # 不高(实测「i5-12500H 12核16线程」被换三种说法录了 4 次,每次都
        # 因为没进候选窗口而判成 ADD),漏捞一条就是库里多一条重复。
        similar = self.search_similar(content, user_id=uid, k=5, min_score=0.08)

        if not similar:
            # 库中无相似记忆 → 直接 ADD，省一次 LLM 调用
            return {"action": "ADD", "target_id": None, "reason": "暂无相似记忆"}

        # 格式化已有记忆
        formatted = ""
        for m in similar:
            formatted += f"\n- [id={m['id']}] \"{m['content']}\" (匹配分: {m['score']})"

        prompt = (
            DECISION_PROMPT
            .replace("{content}", content)
            .replace("{category}", category)
            .replace("{similar_formatted}", formatted)
        )

        model = self._resolve_model(override_model)

        try:
            result = await self.llm_client.chat(
                user_input="请判断记忆操作。",
                history=[],
                override_model=model,
                override_api_key=override_api_key,
                override_api_base=override_api_base,
                system_prompt=prompt,
            )
            raw = result.get("content", "").strip()
            # 上游报错时别把失败当成「返回值不是 JSON」:如实写入 reason
            if not raw and result.get("error"):
                print(f"[MemoryStore] decide_action 上游报错: {result['error']}")
                return {"action": "ADD", "target_id": None, "reason": f"LLM调用失败: {result['error']}"}
        except Exception as e:
            print(f"[MemoryStore] decide_action LLM error: {e}")
            return {"action": "ADD", "target_id": None, "reason": f"LLM调用失败: {e}"}

        # 解析 JSON
        try:
            cleaned = re.sub(r'^```(?:json)?\s*', '', raw)
            cleaned = re.sub(r'\s*```$', '', cleaned)
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            return {"action": "ADD", "target_id": None, "reason": "LLM返回非JSON,默认新增"}

        action = (parsed.get("action") or "ADD").upper()
        if action not in ("ADD", "UPDATE", "DELETE", "NONE"):
            action = "ADD"

        target_id = parsed.get("target_id")
        if target_id is not None:
            try:
                target_id = int(target_id)
            except (ValueError, TypeError):
                target_id = None

        return {
            "action": action,
            "target_id": target_id,
            "reason": parsed.get("reason", ""),
        }

    # ═══════════════════════════════════════════════════════════════
    # 写入（Apply Decision）
    # ═══════════════════════════════════════════════════════════════

    def apply_decision(
        self,
        action_result: dict,
        fact: dict,
        source_session_id: str = "",
        user_id: Optional[str] = None,
    ) -> Optional[int]:
        """执行 ADD/UPDATE/DELETE/NONE，返回新增记录的 id（ADD/UPDATE时）或 None。"""
        uid = user_id or self.default_user_id
        action = (action_result.get("action") or "ADD").upper()
        target_id = action_result.get("target_id")
        now = datetime.now(timezone.utc).isoformat()

        conn = self._ensure_conn()
        content = fact["content"]
        category = fact.get("category", "other")
        tokens = fact.get("tokens", " ".join(self.tokenize(content)))

        new_id = None

        if action == "ADD":
            cur = conn.execute(
                """INSERT INTO memories (user_id, content, category, tokens, status,
                   source_session_id, created_at, updated_at)
                   VALUES (?, ?, ?, ?, 'active', ?, ?, ?)""",
                (uid, content, category, tokens, source_session_id, now, now),
            )
            new_id = cur.lastrowid

        elif action == "UPDATE":
            # 1) 插入新记忆
            cur = conn.execute(
                """INSERT INTO memories (user_id, content, category, tokens, status,
                   source_session_id, created_at, updated_at)
                   VALUES (?, ?, ?, ?, 'active', ?, ?, ?)""",
                (uid, content, category, tokens, source_session_id, now, now),
            )
            new_id = cur.lastrowid
            # 2) 标记旧记忆 superseded（如果 target_id 合法）
            if target_id is not None and new_id is not None:
                conn.execute(
                    """UPDATE memories SET status='superseded', superseded_by=?, updated_at=?
                       WHERE id=? AND user_id=?""",
                    (new_id, now, target_id, uid),
                )
            else:
                # target_id 无效 → 退化为 ADD
                pass

        elif action == "DELETE":
            if target_id is not None:
                conn.execute(
                    """UPDATE memories SET status='deleted', updated_at=?
                       WHERE id=? AND user_id=?""",
                    (now, target_id, uid),
                )

        elif action == "NONE":
            pass

        conn.commit()
        self._invalidate_bm25_cache(uid)

        return new_id

    # ═══════════════════════════════════════════════════════════════
    # 读取阶段（RAG 注入对话）
    # ═══════════════════════════════════════════════════════════════

    def retrieve_for_chat(
        self,
        user_query: str,
        user_id: Optional[str] = None,
        k: int = 5,
        min_score: float = 0.15,
        session_id: str = "",
    ) -> str:
        """根据用户当前查询，检索相关长期记忆，返回格式化文本（空串 = 无匹配）。

        防「跨对话串味」在这一层:BM25 只有词面,分不清「同一个词、不同项目」。
        所以自动注入按「是不是本会话的」分级:
        - 本会话的记忆 → 全部类别都可注入(当前场景的细节本来就该用上);
        - 其他会话的记忆 → 只放行身份/偏好(见 _CROSS_SESSION_INJECT_CATEGORIES),
          别的项目的过程细节不自动冒出来,需要时交给 `search_memories` 工具。
        返回文本自带使用纪律（_MEMORY_INJECT_DISCIPLINE）。
        """
        uid = user_id or self.default_user_id
        # 多取一些候选:按会话/类别过滤后再截到 k 条
        results = self.search_similar(
            user_query, user_id=uid, k=max(k * 4, 20), min_score=min_score,
        )

        if not results:
            return ""

        picked = [
            m for m in results
            if (session_id and m.get("source_session_id") == session_id)
            or m.get("category") in _CROSS_SESSION_INJECT_CATEGORIES
        ][:k]

        if not picked:
            return ""

        # 按 category 添加中文标签
        cat_labels: dict[str, str] = {
            "identity": "身份",
            "preference": "偏好",
            "habit": "习惯",
            "goal": "目标/计划",
            "constraint": "约束条件",
            "other": "其他",
        }

        lines = [_MEMORY_INJECT_HEADER, _MEMORY_INJECT_DISCIPLINE]
        for m in picked:
            label = cat_labels.get(m.get("category", "other"), "其他")
            lines.append(f"- ({label}) {m['content']}")

        return "\n".join(lines)

    # ═══════════════════════════════════════════════════════════════
    # 全流程入口
    # ═══════════════════════════════════════════════════════════════

    async def run_pipeline(
        self,
        dialogue_chunk: str,
        session_id: str = "",
        user_id: Optional[str] = None,
        override_model: Optional[str] = None,
        override_api_key: Optional[str] = None,
        override_api_base: Optional[str] = None,
    ) -> list[dict]:
        uid = user_id or self.default_user_id

        facts = await self.extract_facts(
            dialogue_chunk,
            override_model=override_model,
            override_api_key=override_api_key,
            override_api_base=override_api_base,
        )
        if not facts:
            return []

        applied: list[dict] = []
        for fact in facts:
            action = await self.decide_action(
                fact, user_id=uid,
                override_model=override_model,
                override_api_key=override_api_key,
                override_api_base=override_api_base,
            )
            new_id = self.apply_decision(action, fact, source_session_id=session_id, user_id=uid)
            if action["action"] in ("ADD", "UPDATE"):
                applied.append({
                    **fact,
                    "action": action["action"],
                    "new_id": new_id,
                    "target_id": action.get("target_id"),
                    "reason": action.get("reason"),
                })
        return applied

    async def remember(
        self,
        content: str,
        category: str = "other",
        source_session_id: str = "",
        user_id: Optional[str] = None,
        override_model: Optional[str] = None,
        override_api_key: Optional[str] = None,
        override_api_base: Optional[str] = None,
    ) -> dict:
        """显式保存一条记忆（工具调用路径）。

        走 decide_action/apply_decision，因此天然具备去重/更新语义：
        已有等价记忆时不重复写入，模型改口时会把旧条目标为 superseded。

        返回 {action, new_id, target_id, reason, content, category, already_known}。
        """
        uid = user_id or self.default_user_id
        text = (content or "").strip()
        fact = {
            "content": text,
            "category": category if category in _VALID_CATEGORIES else "other",
            "tokens": " ".join(self.tokenize(text)),
        }
        action = await self.decide_action(
            fact, user_id=uid,
            override_model=override_model,
            override_api_key=override_api_key,
            override_api_base=override_api_base,
        )
        new_id = self.apply_decision(action, fact, source_session_id=source_session_id, user_id=uid)
        return {
            "action": action.get("action"),
            "new_id": new_id,
            "target_id": action.get("target_id"),
            "reason": action.get("reason"),
            "content": text,
            "category": fact["category"],
            "already_known": action.get("action") == "NONE",
        }

    # ═══════════════════════════════════════════════════════════════
    # 辅助 CRUD
    # ═══════════════════════════════════════════════════════════════

    def get_active_memories(self, user_id: Optional[str] = None) -> list[dict]:
        """获取所有 active 状态记忆（调试/管理用）。"""
        uid = user_id or self.default_user_id
        conn = self._ensure_conn()
        rows = conn.execute(
            """SELECT id, content, category, tokens, status, superseded_by,
               source_session_id, confidence, access_count, created_at
               FROM memories WHERE status='active' AND user_id=?""",
            (uid,),
        ).fetchall()

        return [
            {
                "id": r[0], "content": r[1], "category": r[2], "tokens": r[3],
                "status": r[4], "superseded_by": r[5], "source_session_id": r[6],
                "confidence": r[7], "access_count": r[8], "created_at": r[9],
            }
            for r in rows
        ]

    def delete_memory(self, memory_id: int, user_id: Optional[str] = None):
        """软删除（status='deleted'）。"""
        uid = user_id or self.default_user_id
        now = datetime.now(timezone.utc).isoformat()
        conn = self._ensure_conn()
        conn.execute(
            "UPDATE memories SET status='deleted', updated_at=? WHERE id=? AND user_id=?",
            (now, memory_id, uid),
        )
        conn.commit()
        self._invalidate_bm25_cache(uid)

    # ═════════════════════════════════════════════════════════════
    # 定期整理（去重 + 清理过时）
    # ═════════════════════════════════════════════════════════════

    async def consolidate_memories(
        self,
        user_id: Optional[str] = None,
        batch_size: int = 40,
        max_delete_ratio: float = 0.6,
        dry_run: bool = False,
        override_model: Optional[str] = None,
        override_api_key: Optional[str] = None,
        override_api_base: Optional[str] = None,
    ) -> dict:
        """整理长期记忆库：去重 + 清理过时条目。

        提取管线只增不减：同义改写会重复入库（实测「i5-12500H」录了 4 次），
        已完成的目标/过时的计划永远留在 active 里。这个整理器定期把全部
        active 记忆分批交给 LLM 审查，找出两类问题：
        - duplicate：同一件事的多种说法 → 保留最完整的一条，其余废弃
        - stale：已不再成立（任务完成/计划改变/进度快照失效）→ 废弃

        安全阀：
        - 只软删，不重写内容（重写容易引入幻觉）
        - 单轮删除总量不超过 max_delete_ratio × 存量，超限立即停止
          （LLM 抽风时最多损失六成，不会清空整个库）
        - 每条删除都打日志，可追溯

        Args:
            batch_size: 每批交给 LLM 的记忆条数
            max_delete_ratio: 单轮删除上限（占 active 总数的比例）
            dry_run: 只审查不删除（预演，用于确认 LLM 判定是否合理）

        Returns:
            {total, batches, duplicates, stale, deleted, skipped_batches}
        """
        uid = user_id or self.default_user_id
        rows = self.get_active_memories(uid)
        # 按 (类别, 内容) 排序后再切批:同义改写几乎总是同类别且字面相近,
        # 排序后落在同一批里,跨批看不见的重复(实测 i5-12500H 录了 4 次、
        # 分散在两批而漏判)就能被 LLM 一起看到。
        rows.sort(key=lambda r: (r["category"], r["content"]))
        total = len(rows)
        summary = {"total": total, "batches": 0, "duplicates": 0,
                   "stale": 0, "deleted": 0, "skipped_batches": 0}
        # 太少没整理价值，也省一次 LLM 调用
        if total < 8:
            return summary

        delete_budget = int(total * max_delete_ratio)
        today = datetime.now().strftime("%Y-%m-%d")

        for start in range(0, total, batch_size):
            if summary["deleted"] >= delete_budget:
                print(f"[Memory] 整理达到单轮删除上限({delete_budget})，提前结束")
                break
            batch = rows[start:start + batch_size]
            listing = "\n".join(
                f"{r['id']}|{r['category']}|{(r['created_at'] or '')[:10]}|{r['content']}"
                for r in batch
            )
            prompt = (
                CONSOLIDATION_PROMPT
                .replace("{today}", today)
                .replace("{count}", str(len(batch)))
                .replace("{listing}", listing)
            )
            model = self._resolve_model(override_model)
            try:
                result = await self.llm_client.chat(
                    user_input="请审查这批记忆。",
                    history=[],
                    override_model=model,
                    override_api_key=override_api_key,
                    override_api_base=override_api_base,
                    system_prompt=prompt,
                )
            except Exception as e:
                print(f"[Memory] 整理批次 LLM 调用失败，跳过该批: {e}")
                summary["skipped_batches"] += 1
                continue

            raw = (result.get("content") or "").strip()
            if not raw and result.get("error"):
                print(f"[Memory] 整理批次上游报错，跳过该批: {result['error']}")
                summary["skipped_batches"] += 1
                continue

            actions = self._parse_consolidation_actions(raw, batch)
            if not actions:
                summary["batches"] += 1
                continue

            conn = self._ensure_conn()
            now = datetime.now(timezone.utc).isoformat()
            batch_ids = {r["id"] for r in batch}
            for act in actions:
                if summary["deleted"] >= delete_budget:
                    break
                mid = act["id"]
                verdict = act["verdict"]
                keep_id = act.get("keep_id")
                # keep_id 必须是同批内的另一条，防止 LLM 幻觉出库外 id
                if verdict == "duplicate" and keep_id not in batch_ids - {mid}:
                    continue
                if not dry_run:
                    conn.execute(
                        """UPDATE memories SET status='deleted', superseded_by=?, updated_at=?
                           WHERE id=? AND user_id=? AND status='active'""",
                        (keep_id if verdict == "duplicate" else None, now, mid, uid),
                    )
                # verdict 是单数(duplicate/stale),summary 键是复数(duplicates/stale)
                key = "duplicates" if verdict == "duplicate" else "stale"
                summary[key] = summary.get(key, 0) + 1
                summary["deleted"] += 1
                print(
                    f"[Memory] 整理{'预演' if dry_run else '删除'} #{mid} ({verdict}): "
                    f"{act.get('reason', '')[:60]} — {act.get('content', '')[:50]}"
                )
            if not dry_run:
                conn.commit()
                self._invalidate_bm25_cache(uid)
            summary["batches"] += 1

        return summary

    def _parse_consolidation_actions(self, raw: str, batch: list[dict]) -> list[dict]:
        """解析整理 LLM 的返回，只保留指向本批、判定合法的动作。

        Returns:
            [{id, verdict, keep_id, reason, content}]，verdict ∈ {duplicate, stale}
        """
        parsed = self._parse_json_array(raw)
        # LLM 有时会把数组包一层信封({"actions": [...]})。`_parse_json_array`
        # 碰到对象会包成 [obj],这里把那层信封拆掉。
        if len(parsed) == 1 and "id" not in parsed[0]:
            for key in ("actions", "memories", "items", "results"):
                inner = parsed[0].get(key)
                if isinstance(inner, list):
                    parsed = [i for i in inner if isinstance(i, dict)]
                    break
        batch_ids = {r["id"] for r in batch}
        content_by_id = {r["id"]: r["content"] for r in batch}
        actions: list[dict] = []
        for item in parsed:
            if not isinstance(item, dict):
                continue
            try:
                mid = int(item.get("id"))
            except (TypeError, ValueError):
                continue
            if mid not in batch_ids:
                continue
            verdict = (item.get("verdict") or "").strip().lower()
            if verdict not in ("duplicate", "stale"):
                continue
            keep_id = item.get("keep_id") or item.get("merge_into")
            try:
                keep_id = int(keep_id) if keep_id is not None else None
            except (TypeError, ValueError):
                keep_id = None
            actions.append({
                "id": mid,
                "verdict": verdict,
                "keep_id": keep_id,
                "reason": (item.get("reason") or "").strip(),
                "content": content_by_id.get(mid, ""),
            })
        return actions

    def close(self):
        """关闭连接（测试/退出时用；Windows 下不关会导致临时目录删不掉）。"""
        if self._conn is not None:
            with self._lock:
                try:
                    self._conn.close()
                finally:
                    self._conn = None
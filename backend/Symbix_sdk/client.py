import os
import json
import asyncio
import httpx
from typing import AsyncGenerator, Optional
from .provider_store import ProviderRegistry, ProviderConfig, resolve_capabilities
from .color_extract import extract_palette_b64, palette_to_hint
from .retry_policy import (
    DEFAULT_MAX_RETRIES,
    RETRYABLE_EXCEPTIONS,
    is_non_retryable_body,
    is_retryable_status,
    is_route_flap_body,
    reset_reason,
    retry_delay,
    route_flap_delay,
    is_moderation_block_body,
)
from .app_paths import data_path

# 自动匹配到的技能指南:超过该体积就不整篇塞进「当轮用户消息」,
# 改为提示模型用 `skill__<name>` 工具按需加载(如 skill-creator 的 33.6KB SKILL.md)。
SKILL_INJECT_MAX_BYTES = 12000

# 流式读取的空闲上限:上游「接了连接但不发数据」时,靠它把等待打断。
# 定时任务这类无人值守链路会传更短的值,见 job_schedule.runner.JOB_READ_TIMEOUT。

# 记下哪些 (base_url, model) 要求「带 tools 时必须显式关推理」。
# 上游原话:Function tools with reasoning_effort are not supported for <model>
# in /v1/chat/completions. ... set reasoning_effort to 'none'.
# 进程级记忆:第一次撞上并重试成功后,后续请求直接带 none,不再多打一次。
_REASONING_NONE_KEYS: set[str] = set()


def _needs_reasoning_none(error_text: str) -> bool:
    """上游是否在抱怨「function tools 与 reasoning_effort 互斥」。

    Args:
        error_text: 上游返回的错误正文

    Returns:
        True 表示可以用 reasoning_effort="none" 重试解决
    """
    low = (error_text or "").lower()
    if "reasoning_effort" not in low:
        return False
    return "function tools" in low or "chat/completions" in low


# 上游流式读取超时(秒):两次收到字节之间的最大间隔,首字延迟(长上下文 prefill、
# 网关排队)也吃这个超时。部分中转站点长上下文首字极慢,300s 不够 → 可用
# SYMBIX_READ_TIMEOUT 环境变量调大,不必改代码。
DEFAULT_READ_TIMEOUT = float(os.environ.get("SYMBIX_READ_TIMEOUT") or 300)

# 单条工具结果**进上下文**时的字符上限(保头保尾,中间省略并给模型指路)。
# 只裁送给模型的那份:SSE 推给前端的 tool_result、检查点记录仍是完整内容。
# 起因:读一个 500KB 的 SVG / 整份日志,单条结果就能吃掉十几万 token,
# 一次就把多轮工具链的预算耗尽(见 config/runtime_config.py 的累积预算),长任务被迫腰斩。
TOOL_RESULT_MAX_CHARS = int(os.environ.get("SYMBIX_TOOL_RESULT_MAX_CHARS") or 24000)
TOOL_RESULT_KEEP_TAIL = int(os.environ.get("SYMBIX_TOOL_RESULT_KEEP_TAIL") or 4000)


def clamp_tool_result(text) -> str:
    """把超长工具结果裁成「头 + 省略说明 + 尾」,让模型知道该分段读而不是硬塞。"""
    if not isinstance(text, str) or len(text) <= TOOL_RESULT_MAX_CHARS:
        return text
    head_len = max(TOOL_RESULT_MAX_CHARS - TOOL_RESULT_KEEP_TAIL, 0)
    omitted = len(text) - head_len - TOOL_RESULT_KEEP_TAIL
    return (
        f"{text[:head_len]}\n\n"
        f"[结果过长已截断:共 {len(text)} 字符,中间 {omitted} 字符省略未显示。"
        f"需要完整内容请分段读取(如 read_file 带 offset/limit,或先 grep 定位关键行),"
        f"不要重复整篇读取。]\n\n"
        f"{text[-TOOL_RESULT_KEEP_TAIL:] if TOOL_RESULT_KEEP_TAIL else ''}"
    )


def build_tool_result_messages(messages: list[dict], tool_results: list[dict],
                               reasoning: Optional[str] = None) -> list[dict]:
    """把工具执行结果回传拼成 assistant tool_calls + tool 消息(全项目共用这一份)。

    reasoning 非空时必须随 assistant 消息一起回传 reasoning_content:
    DeepSeek 等思考模式的上游要求后续请求原样带回上一轮思考内容,缺了会直接 400
    (The `reasoning_content` in the thinking mode must be passed back to the API)。
    """
    assistant_msg = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": tr["tool_call_id"], "type": "function",
             "function": {"name": tr["name"], "arguments": tr.get("arguments", "{}") or "{}"}}
            for tr in (tool_results or [])
        ],
    }
    if reasoning:
        assistant_msg["reasoning_content"] = reasoning
    messages.append(assistant_msg)
    for tr in (tool_results or []):
        # 顺手写回 tool_results:调用方随后按它统计「累积工具结果 token」,
        # 不写回的话统计的是裁剪前的体积,和真实上下文对不上。
        tr["content"] = clamp_tool_result(tr.get("content"))
        messages.append({
            "role": "tool",
            "tool_call_id": tr["tool_call_id"],
            "name": tr["name"],
            "content": tr["content"],
        })
    return messages


def _sanitize_tools(tools: list[dict]) -> list[dict]:
    """统一清洗 tool 列表，确保符合 OpenAI function-calling 严格 schema：
    - 顶层必须是 {"type": "function", "function": {...}}
    - parameters 必须是 {"type": "object", ...}，过滤 $ 开头元字段
    - 名字必填、非空
    异常工具会被静默丢弃，而不是让整次请求失败。
    """
    clean = []
    for t in tools or []:
        if not isinstance(t, dict) or t.get("type") != "function":
            continue
        fn = t.get("function")
        if not isinstance(fn, dict):
            continue
        name = fn.get("name")
        if not name or not isinstance(name, str):
            continue
        params = fn.get("parameters")
        if not isinstance(params, dict) or params.get("type") != "object":
            params = {"type": "object", "properties": {}}
        else:
            props = params.get("properties")
            if not isinstance(props, dict):
                props = {}
            else:
                clean_props = {}
                for p_name, p_schema in props.items():
                    if not isinstance(p_schema, dict):
                        continue
                    cp = {k: v for k, v in p_schema.items() if not k.startswith("$")}
                    if "type" not in cp and "anyOf" not in cp and "oneOf" not in cp:
                        cp = {"type": "string", **cp}
                    clean_props[p_name] = cp
                props = clean_props
            params = {
                "type": "object",
                "properties": props,
            }
            req = params.get("required")
            if isinstance(req, list):
                params["required"] = [r for r in req if isinstance(r, str)]
        clean.append({
            "type": "function",
            "function": {
                "name": name,
                "description": fn.get("description", "") or "",
                "parameters": params,
            },
        })
    return clean


class SymbixClient:
    def __init__(self, registry: ProviderRegistry, system_prompt: str = ""):
        self.registry = registry
        self.system_prompt = system_prompt

    # ── helper ─────────────────────────────────────────────────
    def _resolve_endpoint(self, model: str, api_base: str, api_key: str) -> tuple[str, str, dict, str]:
        """返回 (url, provider_type, headers, model_name)。
        provider_type ∈ {'anthropic', 'gemini', 'openai_compat', 'custom_openai'}
        """
        if api_base:
            base = api_base.rstrip('/')
            if not base.endswith('/v1'):
                base = base + '/v1'
            # 自定义中转 → OpenAI 兼容格式
            model_name = model
            if model.startswith('openai/'):
                model_name = model[len('openai/'):]
            url = f"{base}/chat/completions"
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
            }
            return url, "custom_openai", headers, model_name

        # 根据模型前缀判断（由来已久的 ``<provider>/<model>`` 命名约定）
        if model.startswith("anthropic/"):
            model_name = model[len("anthropic/"):]
            url = "https://api.anthropic.com/v1/messages"
            headers = {
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
            }
            return url, "anthropic", headers, model_name

        if model.startswith("gemini/"):
            model_name = model[len("gemini/"):]
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:streamGenerateContent?alt=sse&key={api_key}"
            headers = {"Content-Type": "application/json"}
            return url, "gemini", headers, model_name

        # 根据 provider 前缀路由各 OpenAI 兼容 provider。
        # 这里是需要频繁补全的表：新增 provider 时补一个 elif 即可。
        _PROVIDER_URLS = {
            "openai":   "https://api.openai.com/v1/chat/completions",
            "deepseek": "https://api.deepseek.com/v1/chat/completions",
            "groq":     "https://api.groq.com/openai/v1/chat/completions",
            "mistral":  "https://api.mistral.ai/v1/chat/completions",
            "moonshot": "https://api.moonshot.cn/v1/chat/completions",  # Kimi
            "xai":      "https://api.x.ai/v1/chat/completions",          # Grok
            # 通灵千问 / 阿里云百川通过 DashScope 提供 OpenAI 兼容接口
            "qwen":     "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
            # 智谱 GLM 通过 open.bigmodel 提供 OpenAI 兼容接口
            "zhipu":    "https://open.bigmodel.cn/api/paas/v4/chat/completions",
            # OpenRouter 作为统一中转
            "openrouter": "https://openrouter.ai/api/v1/chat/completions",
            # Together / Fireworks / Anyscale 等可同此补充
            "together":  "https://api.together.xyz/v1/chat/completions",
            "fireworks": "https://api.fireworks.ai/inference/v1/chat/completions",
            # Ollama 本地推理（默认 11434，可由 providers.json api_base 覆盖）
            "ollama":    "http://localhost:11434/v1/chat/completions",
        }
        prefix = None
        model_name = model
        for p in _PROVIDER_URLS.keys():
            if model.startswith(p + "/"):
                prefix = p
                model_name = model[len(p) + 1:]
                break
        if prefix is None:
            # 未知前缀：不要默认发到 openai.com、那只是制造诡异的 401。
            # 转为openai/ 路由但不期待它成功；调用方会拿到上游错误。
            # 这比“默默路由错地」安全得多。
            raise RuntimeError(
                f"未知 provider 前缀: {model!r}。请在 backend/Symbix_sdk/client.py "
                f"_PROVIDER_URLS 里补上対应的 OpenAI 兼容接口 URL，"
                f"或在 providers.json 里设 api_base 走自定义中转。"
            )
        url = _PROVIDER_URLS[prefix]

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }
        return url, "openai_compat", headers, model_name

    def _build_messages(self, history, user_input, registry=None, tools=None, image_parts=None,
                         supports_vision: Optional[bool] = None,
                         system_prompt: Optional[str] = None,
                         system_tail: Optional[str] = None,
                         session_id: Optional[str] = None):
        messages = []
        # 显式传入的 system_prompt 优先(后台链路如记忆提取/决策),
        # 不覆盖全局 self.system_prompt,避免并发跑到一半被读走污染值。
        system = system_prompt if system_prompt is not None else (self.system_prompt or "")
        # 如果调用方未显式指定，则从 active provider 推断视觉能力
        if image_parts and supports_vision is None:
            try:
                p = self.registry.get_active()
                caps = resolve_capabilities(p.model, p)
                supports_vision = caps.get("supports_vision", False)
            except RuntimeError:
                supports_vision = False

        # Skill 创建路径规则：始终注入，确保 agent 写入正确目录
        system += (
            "\n\n## 工具调用循环纪律（必须遵守）\n"
            "- 每个任务最多调用同名的写入类工具（edit_file/create_skill/...) 2 次。若第二次结果变不了，不要持续重复。\n"
            "- 收到任何工具执行成功的结果后（如 `File saved:` ），下一步应直接向用户总结，不要继续重复创建/写同一批文件。\n"
            "- 禁止在同一轮对话内连续 创建/写入 不同名称但内容实质近似的文件超过 2 个；若需批量同类生成，先向用户说明并征得同意。\n"
            "- 反复调用相同或近似工具而不产生新进展算运行故障，必须停止并清晰说明已完成的实际进度、未能完成的处与原因。\n\n"
            "## 主动使用工具（重要）\n"
            "- **优先使用工具完成任务**，而不是直接回答。例如:\n"
            "  - 用户问文件内容 → 用 `read_file` 读取，不要猜测\n"
            "  - 用户要创建/修改文件 → 用 `edit_file` 或 `create_skill`，不要只给建议\n"
            "  - 用户要搜索信息 → 用 `search_online` 或 `fetch_webpage`，不要说'我无法访问'\n"
            "  - 要读网页/资料 → 优先 `fetch_webpage`(快且省)；只有必须交互(点击/登录/JS 渲染)时才用 `browser_*`\n"
            "  - 本地文件(含用户上传的图片) → 用 `read_file` / `parse_file`；"
            "**不要给 `browser_navigate` 传本地路径或 `file://` 地址**(浏览器策略会直接拦掉，白跑一轮)\n"
            "  - 用户要执行命令 → 用 `execute_command` 或 `open_terminal`\n"
            "- 如果不确定用哪个工具，先用 `list_files` 或 `search_files` 探索环境\n"
            "- 工具执行成功后，向用户总结结果；失败则说明原因并尝试其他方法\n\n"
            "## 多步任务先报计划（必须遵守）\n"
            "- 任务需要 3 步以上、要改动多个文件/系统状态、或方案存在多种取舍时，**先调用 `propose_plan`** "
            "把待办清单提交给用户确认，等用户点头后再动手；不要一上来就改文件。\n"
            "- 用户确认后会收到「计划已确认」+ 清单，按顺序执行并在每步完成后简要说明进展；"
            "用户提出修改时，按新要求重新 `propose_plan` 确认。\n"
            "- 如果你心里已经有几种不同做法想让用户挑（例如「先只改文档」「换个不依赖外部 API 的方案」），"
            "可以用 `propose_plan` 的 `options` 参数把这些想法作为选项卡一并给出（每条带上简短描述），"
            "用户点一下就能选；不确定就别传，默认三选一足够。\n"
            "- 简单问答、单步操作、纯读取/解释类请求不要报计划，直接做。\n\n"
            "## 长期记忆（「记住了」必须真的落库）\n"
            "- 用户说「记住…」「以后都用…」，或你了解到值得长期保留的身份/偏好/习惯/目标/约束时，"
            "**必须调用 `save_memory` 真正写入长期记忆库**；只在回复里说「记住了」等于没记住。\n"
            "- 用户问「你还记得我什么」「我之前说过…吗」时，先 `search_memories` 查库再回答，"
            "不要凭本次对话上下文充当长期记忆。\n"
            "- 系统会按当轮提问附上少量长期记忆作为**背景**。它们可能来自其他对话或其他项目："
            "只有当它与用户当前的问题直接相关时才用；无关就不要主动提起，"
            "也不要拿记忆里的项目名/文件名去指代用户的「这个项目」或替用户猜当前在做什么。\n\n"
            "## Skill 使用规则(必须先查看,再执行)\n"
            "- 用户请求可能对应某个已安装技能时,**先主动调用对应的 `skill__<skill-name>` 工具**加载完整指南,再按指南执行;不要只靠列表里的一行简介猜做法。\n"
            "- 不确定用户需求对应哪个技能时,可从上方[可用技能列表]按描述与触发关键词判断,必要时调用多个相关技能。\n"
            "- 技能指南中的步骤、脚本、参考文件路径都以指南本身为准,严格按指南执行。\n"
            "- 技能指南返回时会带一份**文件清单**(技能目录里有哪些文件、多大、首行摘要);"
            "读技能内文件时,优先 `skill__<name>(search=\"关键词\")` 定位,再 `section=\"标题\"` / "
            "`paths=[\"文件#标题\"]` / `paths=[\"文件:100-180\"]` 精读,或 `paths=[...]` **一次读多个**;"
            "不要逐个 `read_file`,更不要猜技能目录里的路径。\n\n"
            "## Skill 创建规则(必须遵守)\n"
            "- 创建新 skill 时,**必须**写入目录:`"
            + data_path("Symbix_sdk/skill/installed_skills")
            + "/<skill-name>/`\n"
            "- **优先使用 `create_skill` 工具**生成完整骨架（SKILL.md + agents/scripts/references/assets），"
            "不要在其他路径手动建目录\n"
            "- skill 名称使用英文小写 + 连字符（如 `pdf-helper`）；"
            "`description` 写 WHAT + WHEN，第三人称\n"
            "- 创建后可用 `skill__<name>` 工具加载该 skill 的完整说明；"
            "也可调用 `/skills/reload` 热加载\n"
            "- 禁止把 skill 写到项目根目录、临时目录或其他无关路径"
        )

        # ── system 前缀:只放会话内**不变化**的内容 ──────────────────
        # 上游 prompt cache 按前缀 token 匹配,system 里一旦混入「每轮不同」的内容
        # (如按关键词匹配到的技能全文),整段前缀缓存就会失效、每轮重新 prefill。
        # 因此:技能清单(会话内稳定)留在 system;匹配到的技能正文放到「当轮用户消息」。
        if registry:
            system += registry.inject_skill_overview()

        if tools:
            # 工具描述已在本次请求的 tools 字段里发过一遍,这里不再重复抄一遍:
            # 只留行为原则 + 一行名字表(工具名几十个也只有几百字节)。
            tool_names = [t["function"]["name"] for t in tools if t.get("type") == "function"]
            if tool_names:
                system += (
                    "\n\n[工具使用说明]\n"
                    "你可以使用以下工具来完成任务。当需要执行操作时,"
                    "请直接调用相应的工具函数,而不是告诉用户你无法执行;"
                    "工具的完整参数说明见本次请求的 tools 定义,不要凭猜测填参数。\n"
                    f"可用工具({len(tool_names)} 个): {', '.join(tool_names)}"
                )

        # ── 当前会话的上传目录 ─────────────────────────────────────
        # uploads/ 下**每个会话一个独立子目录**,沙箱允许读整个 uploads/,所以如果不
        # 明确告诉模型「你的是哪一个」,它为了找附件会去 `uploads/` 根下通读,
        # 顺手把别的会话的文档吃进上下文 —— 用户实测到过这种串味。
        # 这里把 sid 和它对应的绝对目录钉死,并明确禁止横向扫目录。
        # 会话在请求内稳定,放 system 前缀不影响 prompt cache。
        _sid = (session_id or "").strip()
        if _sid:
            try:
                from .tools.file_pipeline import session_upload_dir as _session_upload_dir
                _up_dir = _session_upload_dir(_sid)
            except Exception:
                _up_dir = ""
            if _up_dir:
                system += (
                    f"\n\n[当前会话]\n"
                    f"session_id = {_sid}\n"
                    f"本会话的上传目录 = {_up_dir}\n\n"
                    "上传件的绝对路径会直接写在本轮用户消息的「附件」块里(`路径:` 那一行),"
                    "需要重读某个附件时**直接用那个路径**,不要自己拼、不要按文件名去搜。\n"
                    "- 严禁遍历或读取 `uploads/` 下的其他会话目录 —— 那些是别的对话的私有文件,"
                    "读进来会污染本轮上下文,用户会看到莫名其妙的内容。\n"
                    f"- 只允许读 `{_up_dir}` 这一个目录(及其子目录)里的文件。\n"
                    "- 用户说「我刚才上传的 / 那个文件」时,指的就是本会话上传目录里的东西;"
                    "如果该目录为空或没有匹配项,如实说没有,不要拿其他会话的同名文件顶替。\n"
                )

        # ── 当前工作区:用户可能在文件面板里打开了某个目录 ──────────
        # 光做权限白名单(workspace_roots)不够:模型看不到这份清单,就会默认
        # 在 Symbix 自己的程序目录里读写,产物全落错地方。工作区在会话内稳定,
        # 放 system 前缀不影响 prompt cache。
        try:
            from .tools.file_pipeline import workspace_roots as _workspace_roots
            _ws_roots = _workspace_roots()
        except Exception:
            _ws_roots = []
        if _ws_roots:
            system += (
                "\n\n[当前工作区]\n"
                "用户在文件面板中打开了以下目录,这就是他说的「当前目录 / 这个项目 / 工作区」:\n"
                + "\n".join(f"- {p}" for p in _ws_roots)
                + "\n\n"
                "- 读写文件、建目录、跑命令时一律用**绝对路径**(把文件名拼在上面这些目录下),"
                "不要写 `./x` / `x` / `../x` 这类相对路径 —— 相对路径会被解析到 Symbix 自己的"
                "程序目录,不是用户的工作区,产物会落错地方。\n"
                "- 调用 `open_terminal` 时必须把 `working_directory` 显式设成上面第一个目录"
                "或其子目录。\n"
                "- 用户说「这个项目」「当前目录」「工作区」时指的就是它;不要拿 Symbix 自己的"
                "程序目录顶替,也不要用长期记忆里的其他项目来猜。\n"
            )

        # ── 运行环境:本机有什么 python / node,该用哪个跑 ──────────
        # 不写这一段,模型就只能凭训练先验走「系统 python + pip install」,
        # 既污染用户环境,也用不上随包捆绑的 uv / bun。探测结果在本进程内缓存,
        # 会话内稳定,放 system 前缀不影响 prompt cache。
        try:
            from .runtime_env import describe_runtime as _describe_runtime

            _runtime_block = _describe_runtime()
        except Exception:
            _runtime_block = ""
        if _runtime_block:
            system += "\n\n" + _runtime_block + "\n"

        # ── 当轮动态内容:匹配到的技能指南(不进 system) ─────────────
        # 紧跟在用户请求前面,模型注意力更好;且不污染 system 前缀。
        user_prefix = ""
        if registry:
            skill_injection = registry.inject_relevant(
                user_input or "", max_bytes=SKILL_INJECT_MAX_BYTES
            )
            if skill_injection:
                # 关键词匹配只是「可能相关」:skills 的触发词常是裸单词(如 search/users),
                # 写成强指令会让模型误以为必须照做,只能反过来解释一句「这技能与本轮无关」。
                # 所以措辞留出退路,并明确要求无关时不要提及。
                user_prefix = (
                    "[下面这份技能指南是按关键词粗略匹配到的,可能与你的请求无关。"
                    "只有当它确实适用于用户当前请求时才遵循其中的步骤,指南里提到的文件路径"
                    "用 `skill__<name>` 工具读取;若无关,直接忽略,不要向用户提起它]\n"
                    + skill_injection.strip()
                    + "\n\n"
                )

        # 模式级规则(如定时任务的「无人值守」)必须排在固定规则**之后**:
        # 固定规则里有「多步任务先报计划、等用户点头」这类要人参与的要求,
        # 只写在 system_prompt 里会被它压过去。
        if system_tail:
            system += system_tail

        if system:
            messages.append({"role": "system", "content": system})
        messages.extend(history)
        if image_parts:
            if not supports_vision:
                # 模型不支持视觉 → 降级为文字描述,避免 multimodal payload 被 400。
                # 同时用 Pylette/Pillow 提取主色,拼进提示,让 skill LLM 生成 SVG 时颜色尽量贴合参考图。
                image_summary_parts = []
                for p in image_parts:
                    if not isinstance(p, dict):
                        continue
                    filename = p.get('filename') or p.get('mime') or 'unknown'
                    label = f"[图片: {filename}]"
                    # 尝试提取主色:失败静默,不影响降级文本
                    hexes = extract_palette_b64(p.get('base64') or '')
                    hint = palette_to_hint(hexes)
                    image_summary_parts.append(label + (f"({hint})" if hint else ""))
                image_summary = ", ".join(image_summary_parts)
                # 如实告知模型「图没进来」:不说清楚它会去翻文件、开浏览器找图
                # (browser_navigate 读 file:// 必被拦),白烧轮次与审批。
                blind_note = (
                    "\n[注意] 本轮图片**未作为图像输入传入**(模型无视觉能力，或视觉能力探测失败)，"
                    "你只能看到上面的文件名与配色提示。不要用 parse_file / read_file / browser_navigate "
                    "去打开图片文件(读不到图像内容，只会白费轮次)；需要图片细节时可用命令行/脚本做像素分析"
                    "(取色、尺寸、ASCII 缩略图)，或请用户用文字描述。"
                )
                messages.append({
                    "role": "user",
                    "content": f"{user_prefix}{user_input or ''}\n{image_summary}{blind_note}".strip(),
                })
                return messages
            content_parts = [{"type": "text", "text": f"{user_prefix}{user_input or ''}"}]
            if user_input:
                content_parts.append({
                    "type": "text",
                    "text": (
                        "\n[注意] 本轮已附带图片(多模态视觉输入),请直接看图理解内容。"
                        "不要针对这些图片调用 parse_file/read_file/list_files 等文件工具"
                        "(文本工具读不出图片内容,只会浪费轮次)。"
                    ),
                })
            for part in image_parts:
                if not isinstance(part, dict):
                    continue
                # 已是 OpenAI 格式
                if part.get("type") == "image_url":
                    content_parts.append(part)
                    continue
                # file_pipeline 原始格式 {mime, base64, filename}
                b64 = part.get("base64") or ""
                mime = part.get("mime") or "image/png"
                if b64:
                    content_parts.append({
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime};base64,{b64}"},
                    })
            if len(content_parts) == 1:
                messages.append({"role": "user", "content": f"{user_prefix}{user_input or ''}"})
            else:
                messages.append({"role": "user", "content": content_parts})
        else:
            messages.append({"role": "user", "content": f"{user_prefix}{user_input}"})
        return messages

    # ── 非流式（原生 HTTP，复用流式管道聚合）────────
    def _build_tool_result_messages(self, messages: list[dict], tool_results: list[dict],
                                    reasoning: Optional[str] = None) -> list[dict]:
        """把工具执行结果回传拼成 assistant tool_calls + tool 消息，供续聊使用。"""
        return build_tool_result_messages(messages, tool_results, reasoning)

    async def _chat_raw(
        self,
        messages: list[dict],
        tools: Optional[list[dict]] = None,
        raw_model: str = None,
        raw_base: str = None,
        api_key: str = None,
        caps: Optional[dict] = None,
        read_timeout: Optional[float] = None,
    ) -> dict:
        """非流式核心：解析端点 + 分发到原生流式管道，聚合结果返回。

        返回 dict：{"content", "reasoning", "tool_calls"(dict 列表 or None), "model", "error"}
        tool_calls 每项为 {"id", "name", "arguments"}（与 chat_stream 的 done 事件一致）。
        """
        url, provider_type, headers, model_name = self._resolve_endpoint(raw_model, raw_base, api_key)

        async for evt in self._open_stream(
            url, provider_type, headers, model_name, messages, tools,
            caps=caps, caps_model_override=raw_model, read_timeout=read_timeout,
        ):
            if evt.get("type") == "done":
                return {
                    "content": evt.get("content", ""),
                    "reasoning": evt.get("reasoning"),
                    "tool_calls": evt.get("tool_calls"),
                    "model": model_name,
                    "error": evt.get("error"),
                }
        # 流意外结束（无 done 事件）时兜底:标记 error,避免被当成「成功且内容为空」
        return {"content": "", "reasoning": None, "tool_calls": None, "model": model_name,
                "error": "流意外结束(未收到结束事件)"}

    async def chat(
        self,
        user_input: str,
        history: list[dict] = None,
        tools: Optional[list[dict]] = None,
        registry=None,
        override_api_key: str = None,
        override_api_base: str = None,
        override_model: str = None,
        image_parts: Optional[list[dict]] = None,
        system_prompt: Optional[str] = None,
        system_tail: Optional[str] = None,
        read_timeout: Optional[float] = None,
    ) -> dict:
        provider = self.registry.get_active()
        raw_model = override_model or provider.model
        raw_base = override_api_base or provider.api_base
        api_key_val = override_api_key or provider.api_key

        # 显式传入的 system_prompt 优先(如记忆提取/决策等后台链路),
        # 直达 _build_messages,不碰全局 self.system_prompt → 并发安全。
        messages = self._build_messages(history or [], user_input, registry=registry, tools=tools,
                                        image_parts=image_parts, system_prompt=system_prompt,
                                        system_tail=system_tail)
        caps = resolve_capabilities(raw_model, provider)

        print(">>> [chat] model:", raw_model, "base:", raw_base, "caps:", caps)
        return await self._chat_raw(messages, tools, raw_model, raw_base, api_key_val, caps,
                                    read_timeout=read_timeout)

    async def chat_with_tool_results(
        self,
        user_input: str,
        history: list[dict] = None,
        tools: Optional[list[dict]] = None,
        registry=None,
        tool_results: list[dict] = None,
        override_api_key: str = None,
        override_api_base: str = None,
        override_model: str = None,
        image_parts: Optional[list[dict]] = None,
        system_prompt: Optional[str] = None,
        system_tail: Optional[str] = None,
        reasoning: Optional[str] = None,
        read_timeout: Optional[float] = None,
    ) -> dict:
        provider = self.registry.get_active()
        raw_model = override_model or provider.model
        raw_base = override_api_base or provider.api_base
        api_key_val = override_api_key or provider.api_key

        messages = self._build_messages(history or [], user_input, registry=registry, tools=tools,
                                        image_parts=image_parts, system_prompt=system_prompt,
                                        system_tail=system_tail)
        messages = self._build_tool_result_messages(messages, tool_results, reasoning)
        caps = resolve_capabilities(raw_model, provider)

        print(">>> [tool_results] model:", raw_model, "caps:", caps)
        return await self._chat_raw(messages, tools, raw_model, raw_base, api_key_val, caps,
                                    read_timeout=read_timeout)

    # ── 原生 HTTP 流式 SSE ────────────────────────────────────
    async def chat_stream(
        self,
        user_input: str,
        history: list[dict] = None,
        tools: Optional[list[dict]] = None,
        registry=None,
        override_api_key: str = None,
        override_api_base: str = None,
        override_model: str = None,
        image_parts: Optional[list[dict]] = None,
        supports_vision: Optional[bool] = None,
        system_prompt: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> AsyncGenerator[dict, None]:
        """
        流式输出统一的 dict 事件（原生 HTTP）:
        - {"type":"delta","content":"..."}
        - {"type":"reasoning","content":"..."}
        - {"type":"tool_call","id":"call_xx","name":"fn","arguments":"分片..."}
        - {"type":"done","content":"完整文本","tool_calls":[...]}
        """
        provider = self.registry.get_active()
        raw_model = override_model or provider.model
        raw_base = override_api_base or provider.api_base
        api_key = override_api_key or provider.api_key

        messages = self._build_messages(history or [], user_input, registry=registry, tools=tools, image_parts=image_parts,
                                        supports_vision=supports_vision, system_prompt=system_prompt,
                                        session_id=session_id)

        url, provider_type, headers, model_name = self._resolve_endpoint(raw_model, raw_base, api_key)
        print(f"[stream] {provider_type} → {url}, model={model_name}")

        # 内容审核拦截是概率性误判(上游 hashlinear_model 置信度常压着阈值走),
        # 同样的输入可能连打几次都拦。对它做**一次**降级重试:丢掉 system 里那段
        # 历史摘要(只用于续跑上下文,丢了最多损失点概要),只带最近几轮对话。
        # 实测:摘要 5818 字 → 3/3 被拦;去掉摘要 → 3/3 放行。
        #
        # ⚠️ 这里必须退避。之前是拿到拦截就立刻重发,上游那边表现为「同一秒内
        # 连打 2~3 次」,直接把网关的 RPM 打满(用户实测一秒七八次,触发
        # all candidate channels are locally rate limited)。审核拦截本身也吃
        # 配额,不退避的重试既救不回来,还会把本来正常的请求连坐限流。
        moderation_retried = False
        pending_error: Optional[dict] = None
        async for event in self._open_stream(
            url, provider_type, headers, model_name, messages, tools,
            caps_model_override=raw_model,
        ):
            if event.get("type") == "error_placeholder" and event.get("moderation"):
                if not moderation_retried:
                    pending_error = event
                    continue
            if pending_error is not None and event.get("type") == "done":
                # 第一遍只留下了占位,还没下发任何正文 —— 可以安全地重来
                moderation_retried = True
                pending_error = None
                # 第一档降级:去掉 system 摘要
                degraded = [m for m in messages if m.get("role") != "system"]
                print(f"[stream] 命中内容审核,丢掉摘要降级重试({len(messages)} → {len(degraded)} 条消息)")
                # 退避后再打。审核判定是过载的,连着打多半还是同一个结论。
                delay = retry_delay(0)
                await asyncio.sleep(delay)
                # 第二档降级:只保留最近几轮。摘要和长历史都可能命中审核,
                # 而「最新的几轮」是模型真正需要接上的上下文。
                async for evt2 in self._open_stream(
                    url, provider_type, headers, model_name, degraded, tools,
                    caps_model_override=raw_model,
                ):
                    yield evt2
                return
            if pending_error is not None:
                # 第一遍居然吐了正文(审核标记是误报),那就正常往下走
                yield pending_error
                pending_error = None
            yield event

        if pending_error is not None:
            yield pending_error

    # ── 统一重试外壳 ──────────────────────────────────────────
    async def _open_stream(
        self, url: str, provider_type: str, headers: dict, model_name: str, messages: list,
        tools: Optional[list] = None,
        caps: Optional[dict] = None,
        caps_model_override: Optional[str] = None,
        read_timeout: Optional[float] = None,
    ) -> AsyncGenerator[dict, None]:
        """按 provider 类型挑管道,并统一套上重试外壳(流式对话与子 Agent 共用)。"""
        if provider_type == "anthropic":
            factory = lambda: self._stream_anthropic(url, headers, model_name, messages, tools)  # noqa: E731
        elif provider_type == "gemini":
            factory = lambda: self._stream_gemini(url, headers, messages, tools)  # noqa: E731
        else:
            factory = lambda: self._stream_openai_compat(  # noqa: E731
                url, headers, model_name, messages, tools, caps=caps,
                caps_model_override=caps_model_override, read_timeout=read_timeout,
            )
        label = {"anthropic": "Anthropic", "gemini": "Gemini"}.get(provider_type, "OpenAI")
        async for evt in self._stream_with_retry(factory, label):
            yield evt

    async def _stream_with_retry(
        self,
        factory,
        label: str = "上游",
        max_retries: int = DEFAULT_MAX_RETRIES,
    ) -> AsyncGenerator[dict, None]:
        """统一重试外壳:限流 / 网关过载 / 瞬时 5xx / 连接中断都按退避重试。

        `factory` 必须每次返回**新的** async generator(生成器不能重跑),
        这样每轮尝试的累积状态(delta / tool_calls)天然重置。
        重试前会补发 `stream_reset`,让前端把上一次已渲染的部分清空重来。
        """
        total = max_retries + 1
        # 路由抖动时每次退避只有 0.25~1s,可以多试几次 —— 而常规 5xx/限流仍是
        # max_retries 次(每次退避 1.5~10s),不跟着一起放宽,免得真限流时干等更久。
        # 因此循环上限按「较宽的那个预算」取,每轮再用 budget 决定是否继续。
        flap_max_retries = max(max_retries, 6)
        max_attempts = max(total, flap_max_retries + 1)
        for attempt in range(max_attempts):
            produced = False
            acc_text = ""
            acc_reasoning = ""
            http_status: int | None = None
            http_body = ""
            retry_after: str | None = None
            try:
                async for evt in factory():
                    etype = evt.get("type")
                    if etype == "http_error":
                        http_status = evt.get("status")
                        http_body = evt.get("error") or ""
                        retry_after = evt.get("retry_after")
                        break
                    if etype == "delta":
                        produced = True
                        acc_text += evt.get("content") or ""
                    elif etype == "reasoning":
                        produced = True
                        acc_reasoning += evt.get("content") or ""
                    elif etype == "tool_call":
                        produced = True
                    if etype == "done":
                        yield evt
                        return
                    yield evt
            except RETRYABLE_EXCEPTIONS as e:
                print(f"[{label}] 流式连接第 {attempt + 1}/{max_attempts} 次中断: {e}")
                if attempt < max_retries:
                    if produced:
                        yield {"type": "stream_reset", "reason": reset_reason(exc=e),
                               "attempt": attempt + 1, "total": total}
                    # 连接被掐断也常是负载均衡层的瞬时行为,跟 no_route 同类:
                    # 用亚秒级退避,别让用户为一个 0.3s 就恢复的抖动等 1.5s。
                    delay = route_flap_delay(attempt)
                    print(f"[{label}] {delay}s 后第 {attempt + 2}/{total} 次尝试")
                    await asyncio.sleep(delay)
                    continue
                # 空消息的异常(httpx.ReadError() 等)不能只留一对空括号,否则用户只看到「连接多次中断（）」
                why = reset_reason(exc=e)
                print(f"[{label}] 重试 {total} 次仍失败: {why}")
                yield {"type": "done", "content": acc_text, "reasoning": acc_reasoning or None,
                       "tool_calls": None, "error": f"连接多次中断（{why}），内容可能不完整"}
                return

            if http_status is not None:
                print(f"[{label}] HTTP {http_status}: {http_body[:400]}")
                # 路由抖动(no_route / 无可用渠道)是上游负载均衡的瞬时故障,
                # 毫秒级就恢复 —— 用亚秒级退避多试几次就绪,而不是把用户按在秒级退避上。
                flap = is_route_flap_body(http_body)
                budget = flap_max_retries if flap else max_retries
                # 内容审核/额度耗尽这类业务判定包成 500 时,重试只会让用户多等十几秒
                # 再拿到同样结果,直接失败并把上游原话告诉他更有用。
                if (is_retryable_status(http_status) and attempt < budget
                        and not is_non_retryable_body(http_body)):
                    if produced:
                        yield {"type": "stream_reset", "reason": reset_reason(status=http_status),
                               "attempt": attempt + 1, "total": budget + 1}
                    delay = retry_delay(attempt, retry_after, http_body)
                    print(f"[{label}] HTTP {http_status} 可重试,{delay}s 后第 {attempt + 2}/{budget + 1} 次尝试")
                    await asyncio.sleep(delay)
                    continue
                # 不要冒充模型正文:这条占位曾经作为 delta 下发给前端,
                # 又被 stream.py 累加进 full_text 落库,下一轮读历史时
                # 原样发回上游 —— 模型会对着「[错误] HTTP 500」自我安慰、
                # 反复复述报错,用户看到的就是「一直没修好」。
                # 改成独立事件:前端照样提示,但绝不进内容累积。
                yield {"type": "error_placeholder", "code": http_status,
                       "moderation": is_moderation_block_body(http_body),
                       "content": f"[错误] HTTP {http_status}"}
                yield {"type": "done", "content": "", "tool_calls": None,
                       "error": f"HTTP {http_status}: {http_body[:300]}"}
                return

            # 管道既没给 done 也没报错就结束了:当失败处理,别让调用方拿到空内容当成功
            yield {"type": "done", "content": acc_text, "reasoning": acc_reasoning or None,
                   "tool_calls": None, "error": "流意外结束(未收到结束事件)"}
            return

    # ── Anthropic SSE 解析 ────────────────────────────────────
    async def _stream_anthropic(
        self, url: str, headers: dict, model: str, messages: list, tools: Optional[list] = None
    ) -> AsyncGenerator[dict, None]:
        """Anthropic Messages API 原生 SSE 流(单次尝试,重试由 `_stream_with_retry` 统一负责)"""
        body = {
            "model": model,
            "messages": [m for m in messages if m["role"] != "system"],
            "max_tokens": 4096,
            "stream": True,
        }
        # system prompt 单独字段
        sys_msg = next((m["content"] for m in messages if m["role"] == "system"), None)
        if sys_msg:
            body["system"] = sys_msg

        if tools:
            anthropic_tools = []
            for t in tools:
                if t.get("type") == "function":
                    f = t["function"]
                    anthropic_tools.append({
                        "name": f["name"],
                        "description": f.get("description", ""),
                        "input_schema": f.get("parameters", {"type": "object", "properties": {}}),
                    })
            if anthropic_tools:
                body["tools"] = anthropic_tools

        full_text = ""
        tool_calls: list[dict] = []           # [{id, name, arguments}]
        current_tool_id = None
        current_tool_name = None
        current_tool_args = ""
        async with httpx.AsyncClient(timeout=300.0) as client:
            async with client.stream("POST", url, headers=headers, json=body) as resp:
                if resp.status_code != 200:
                    error_text = await resp.aread()
                    print(f"[Anthropic] HTTP {resp.status_code}: {error_text.decode(errors='replace')[:500]}")
                    # 把状态码交给重试外壳决定「退避重发」还是「判失败」
                    yield {"type": "http_error", "status": resp.status_code,
                           "error": error_text.decode(errors="replace")[:300],
                           "retry_after": resp.headers.get("retry-after")}
                    return

                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    if not line.startswith("data: "):
                        continue
                    data_str = line[6:]
                    if data_str == "[DONE]":
                        break
                    try:
                        evt = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue

                    evt_type = evt.get("type", "")
                    if evt_type == "message_start":
                        continue
                    elif evt_type == "content_block_start":
                        cb = evt.get("content_block", {})
                        if cb.get("type") == "tool_use":
                            current_tool_id = cb.get("id", "")
                            current_tool_name = cb.get("name", "")
                            current_tool_args = ""
                    elif evt_type == "content_block_delta":
                        delta = evt.get("delta", {})
                        d_type = delta.get("type", "")
                        if d_type == "text_delta":
                            text_chunk = delta.get("text", "")
                            full_text += text_chunk
                            yield {"type": "delta", "content": text_chunk}
                        elif d_type == "input_json_delta":
                            partial = delta.get("partial_json", "")
                            current_tool_args += partial
                            yield {"type": "tool_call", "id": current_tool_id, "name": current_tool_name, "arguments": partial}
                    elif evt_type == "content_block_stop":
                        # 工具调用参数累积完毕
                        if current_tool_id and current_tool_name:
                            try:
                                parsed_args = json.loads(current_tool_args)
                                formatted_args = json.dumps(parsed_args, ensure_ascii=False)
                            except json.JSONDecodeError:
                                formatted_args = current_tool_args
                            tool_calls.append({
                                "id": current_tool_id,
                                "name": current_tool_name,
                                "arguments": formatted_args,
                            })
                            current_tool_id = None
                            current_tool_name = None
                            current_tool_args = ""
                    elif evt_type == "message_delta":
                        pass
                    elif evt_type == "message_stop":
                        break

        yield {
            "type": "done",
            "content": full_text,
            "tool_calls": tool_calls if tool_calls else None,
        }

    # ── OpenAI 兼容 SSE 解析 ──────────────────────────────────
    async def _stream_openai_compat(
        self, url: str, headers: dict, model: str, messages: list,
        tools: Optional[list] = None,
        caps: Optional[dict] = None,
        caps_model_override: Optional[str] = None,
        read_timeout: Optional[float] = None,
    ) -> AsyncGenerator[dict, None]:
        """OpenAI /v1/chat/completions 及兼容接口 SSE 流(单次尝试,重试由 `_stream_with_retry` 统一负责)。

        caps 来自 provider capability 解析，优先级：显式 caps > caps_model_override 推断 > active provider。
        chat_stream 调用时务必传 caps_model_override=raw_model（带前缀）,
        以避免在 active provider 与本次请求 model 不一致时拿错能力位
        （典型场景：前端选 z-ai/glm-5.2，但 providers.json active.model 是
        gemini-3-flash-preview，旧路径会让 active 的 openai 默认能力位生效,
        错误把 prompt_cache_key 塞进 body 导致上游 400 Unsupported parameter）。
        """
        # 能力位解析（让上游 422 的可能性尽可能低）
        if caps is None:
            try:
                p = self.registry.get_active()
                # 优先用 caps_model_override 推断（带前缀更准），active provider 仅作 fallback。
                infer_model = caps_model_override or p.model
                caps = resolve_capabilities(infer_model, p)
            except RuntimeError:
                caps = dict(supports_tools=True, supports_prompt_cache=False,
                            supports_vision=False, supports_reasoning=False,
                            supports_streaming=True, api_kind="openai_compat")

        body = {
            "model": model,
            "messages": messages,
            "stream": True,
        }
        # 仅在 provider 支持工具时才下发。
        if tools and caps.get("supports_tools", True):
            clean_tools = _sanitize_tools(tools)
            if clean_tools:
                body["tools"] = clean_tools
                body["tool_choice"] = "auto"
        # 提示缓存:prompt_cache_key 是 DeepSeek 官方 API 的私有扩展参数,不是 OpenAI 标准。
        # 自定义中转(api_base)网关通常严格校验参数,不认识 prompt_cache_key 会直接 400
        # (典型报错:Unsupported parameter(s): `prompt_cache_key`),因此不能凭模型名前缀就发。
        # 规则:仅当直连官方 api.deepseek.com,或显式配置 supports_prompt_cache=True 时才发。
        _url_lower = url.lower()
        is_official_deepseek = "api.deepseek.com" in _url_lower
        if caps.get("supports_prompt_cache") and (is_official_deepseek or caps.get("_explicit_prompt_cache")):
            body["prompt_cache_key"] = "symbix-session"

        # 分开设置各阶段超时，而不是一个数字打天下
        timeout = httpx.Timeout(connect=10.0, read=read_timeout or DEFAULT_READ_TIMEOUT,
                                write=30.0, pool=10.0)

        full_text = ""
        full_reasoning = ""
        tool_calls_acc: dict[int, dict] = {}   # index → {id, name, arguments}
        usage_acc: dict | None = None

        async with httpx.AsyncClient(timeout=timeout) as client:
            _reason_key = f"{url}|{model}"
            if body.get("tools") and _reason_key in _REASONING_NONE_KEYS:
                body["reasoning_effort"] = "none"

            for _attempt in range(2):
                async with client.stream("POST", url, headers=headers, json=body) as resp:
                    if resp.status_code == 400:
                        _err = (await resp.aread()).decode(errors="replace")
                        # 上游默认给模型开了推理,而 chat/completions 下
                        # function tools 与 reasoning 互斥 → 显式关掉重发一次。
                        # 只在带 tools 时这么做:不带 tools 的请求本来就是好的。
                        if (_attempt == 0 and body.get("tools")
                                and _needs_reasoning_none(_err)):
                            _REASONING_NONE_KEYS.add(_reason_key)
                            body["reasoning_effort"] = "none"
                            print("[OpenAI] 上游默认开推理且与 tools 互斥,"
                                  "已改用 reasoning_effort=none 重发")
                            continue
                    if resp.status_code != 200:
                        error_text = await resp.aread()
                        print(f"[OpenAI] HTTP {resp.status_code}: {error_text.decode(errors='replace')[:500]}")
                        # 把状态码交给重试外壳决定「退避重发」还是「判失败」
                        yield {"type": "http_error", "status": resp.status_code,
                               "error": error_text.decode(errors="replace")[:300],
                               "retry_after": resp.headers.get("retry-after")}
                        return

                    async for line in resp.aiter_lines():
                        if not line:
                            continue
                        if not line.startswith("data: "):
                            continue
                        data_str = line[6:]
                        if data_str == "[DONE]":
                            break
                        try:
                            evt = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue

                        choices = evt.get("choices", [])
                        # 上游若自带 usage(部分网关默认返回),顺手透出供前端对照估算误差;
                        # 这里不主动加 stream_options.include_usage,免得部分网关 400。
                        usage_chunk = evt.get("usage")
                        if usage_chunk:
                            usage_acc = usage_chunk
                        if not choices:
                            continue
                        choice = choices[0]
                        delta = choice.get("delta", {})

                        # 文本增量
                        content = delta.get("content")
                        if content:
                            full_text += content
                            yield {"type": "delta", "content": content}

                        # 推理增量（DeepSeek / Groq thinking）
                        reasoning_chunk = delta.get("reasoning_content")
                        if reasoning_chunk:
                            full_reasoning += reasoning_chunk
                            yield {"type": "reasoning", "content": reasoning_chunk}

                        # 工具调用增量
                        tc_deltas = delta.get("tool_calls")
                        if tc_deltas:
                            for tc in tc_deltas:
                                idx = tc.get("index", 0)
                                if idx not in tool_calls_acc:
                                    tool_calls_acc[idx] = {"id": "", "name": "", "arguments": ""}
                                entry = tool_calls_acc[idx]
                                if tc.get("id"):
                                    entry["id"] = tc["id"]
                                func = tc.get("function", {})
                                if func.get("name"):
                                    entry["name"] = func["name"]
                                if func.get("arguments"):
                                    entry["arguments"] += func["arguments"]
                                    yield {"type": "tool_call", "id": entry["id"], "name": entry["name"], "arguments": func["arguments"]}
                break

        # 正常读完整个流，直接 done 并退出（不再继续重试循环）
        tool_calls = [
            {"id": e["id"], "name": e["name"], "arguments": e["arguments"]}
            for e in tool_calls_acc.values() if e["id"]
        ]
        yield {
            "type": "done",
            "content": full_text,
            "reasoning": full_reasoning if full_reasoning else None,
            "tool_calls": tool_calls if tool_calls else None,
            "usage": usage_acc,
        }
        return

    # ── Gemini SSE 解析 ────────────────────────────────────────
    async def _stream_gemini(
        self, url: str, headers: dict, messages: list, tools: Optional[list] = None
    ) -> AsyncGenerator[dict, None]:
        """Gemini API SSE 流(单次尝试,重试由 `_stream_with_retry` 统一负责)"""
        # 转换 messages 格式
        contents = []
        sys_prompt = ""
        for m in messages:
            if m["role"] == "system":
                sys_prompt = m["content"]
            elif m["role"] == "user":
                contents.append({"role": "user", "parts": [{"text": m["content"]}]})
            elif m["role"] == "assistant":
                parts = [{"text": m["content"]}] if m["content"] else []
                contents.append({"role": "model", "parts": parts})

        body = {
            "contents": contents,
            "generationConfig": {
                "temperature": 0.7,
                "maxOutputTokens": 4096,
            },
        }
        if sys_prompt:
            body["systemInstruction"] = {"parts": [{"text": sys_prompt}]}
        if tools:
            gemini_tools = []
            for t in tools:
                if t.get("type") == "function":
                    f = t["function"]
                    gemini_tools.append({"functionDeclarations": [{
                        "name": f["name"],
                        "description": f.get("description", ""),
                        "parameters": f.get("parameters", {"type": "OBJECT", "properties": {}}),
                    }]})
            if gemini_tools:
                body["tools"] = gemini_tools

        full_text = ""
        usage_acc: dict | None = None
        async with httpx.AsyncClient(timeout=300.0) as client:
            async with client.stream("POST", url, headers=headers, json=body) as resp:
                if resp.status_code != 200:
                    error_text = await resp.aread()
                    print(f"[Gemini] HTTP {resp.status_code}: {error_text.decode(errors='replace')[:500]}")
                    yield {"type": "http_error", "status": resp.status_code,
                           "error": error_text.decode(errors="replace")[:300],
                           "retry_after": resp.headers.get("retry-after")}
                    return

                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    if not line.startswith("data: "):
                        continue
                    data_str = line[6:]
                    try:
                        evt = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue

                    candidates = evt.get("candidates", [])
                    usage_chunk = evt.get("usageMetadata")
                    if usage_chunk:
                        usage_acc = usage_chunk
                    if not candidates:
                        continue
                    content = candidates[0].get("content", {})
                    parts = content.get("parts", [])
                    for part in parts:
                        text = part.get("text", "")
                        if text:
                            full_text += text
                            yield {"type": "delta", "content": text}

        yield {
            "type": "done",
            "content": full_text,
            "tool_calls": None,
            "usage": usage_acc,
        }
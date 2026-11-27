# -*- coding: utf-8 -*-
"""体检（鱼力max 统一做法三，第 8 批 promise-13 / promise-15）：告诉部署的人哪里会出问题、去哪改 —— 只读：不调模型、不改设置、不连外网。

纯函数（不依赖 AstrBot、不 import fishkit：好几个单测把 core 当顶层包导入）。输入在 main.py 里收好（_doctor_inputs），
这里每一项 = 一个函数（输入）→ 统一做法三.2 的 dict：
  {"id", "group", "status", "title", "now", "why", "fix", "where", "ref", "scope"}
  status：error 错误（功能不工作 / 会出错）/ warn 警告（能用，但会多花钱、会重复、会被别的东西盖住）/ ok 正常 / skip 查不了（这一版拿不到）
  where：WebUI 位置 + 键名；本插件的高级项（新手默认看不到的）带「（先打开「显示高级项」）」
  ref：plugin:分组.键 / astrbot:键（单测对：plugin: 的在 _conf_schema.json 里真有、中文名一字不差）
  scope：global，或者 group:群#xxxx（群里发指令只给 global 和本群的）
run_all：一项出错就变 skip「这一项查不了」，别的照出；to_chat：群里最多 6 条、错误在前、多的写「还有 N 条，去面板看」，不靠 emoji；
to_log：只出错误 / 警告 + 一行汇总；head_line：「/说到做到」第一行的体检汇总。
另有「哪里不对」表（FAQ：症状 → 先看什么 → 改哪项），跟 README「常见问题」同一份数据（faq_md 拼成 README 那张表）；让路表在 core/yields.py。
输入里的字都是打过码的（群# / 人# 编号、名字只留第一个字、配置文件名截短）：这里不碰原号。
fishkit 1.1.1 还没有统一做法第八节说的「体检框架」，先在插件里实现（已写进给 fishkit 的需求）。

输入 inp（main.py 收；拿不到的那一样给 None，对应那一项就 skip）：
  now / tz            插件的钟、时区（写时间用）
  plugin / name / version / astrbot   插件名、中文名、版本号（不带 v）、AstrBot 版本号（拿不到 = ""）
  schema / conf       _conf_schema.json、本插件配置（{分组: {键: 值}}，带默认值）
  booting             AstrBot 还在启动（平台 / 模型还没加载：开机那一次）
  profiles            [(配置文件名, AstrBot 配置)]（默认的在前）
  caps / textpart / web   fishkit.host_caps、本轮临时段拿到没有、面板接口有没有
  platforms           [{name, id, connected（True / False / None = 看不出）}]
  models              {"extract" / "speak": {configured, id, model, exists}, "chat": {id, model} / None, "count": 模型个数 / None}
  spend / store / tzinfo   main.spend_view、store.health、{name, label, from, ok, offset, astrbot_label, astrbot_offset}
  yields / family     装了的同类插件 [{id, names}]、兄弟插件 {id: 装没装}
  events              最近 20 条 reject / skip / yield 事件 [{t, kind, cat}]
  tasks / send_fail / risk / speak_last   承诺表的数、今天发送失败按种类、风控暂停、到点那句上次用的模型 / 人格
  sessions            到点的事所在的会话 [{where, scene, ok_send, ok_llm, why}]（拿不到 = None）
"""

import re

from . import yields as yd
from .clock import fmt, when_text

STATUSES = ("error", "warn", "ok", "skip")
STATUS_TEXT = {"error": "错误", "warn": "警告", "ok": "正常", "skip": "查不了"}
KEYS = ("id", "group", "status", "title", "now", "why", "fix", "where", "ref", "scope")
ADV_NOTE = "（先打开「显示高级项」）"
TESTED = ("4.29.4", "4.30.0-beta.2", "4.30.0b2")  # 测过的 AstrBot（4.30 的测试版两种写法：astrbot/__init__.py 给的、PyPI 上的）
CHAT_GROUP_MAX = 6  # 群里最多列几条问题
CHAT_PRIVATE_MAX = 20  # 私聊里最多列几条问题
STORE_PATH = "data/plugin_data/astrbot_plugin_fatfish_promise/promise.json"
CMD = "说到做到"

G_PLUGIN, G_ASTR, G_CAPS, G_MODEL, G_SPEND = "插件", "AstrBot", "能力", "模型", "花费"
G_STORE, G_TZ, G_SET, G_YIELD, G_OWN = "存档", "时区", "AstrBot 设置", "让路", "说到做到"

# AstrBot 自带设置的位置（两版 config/default.py 的 WebUI 元数据里名字一样：4.29.4 :3358 起 | 4.30 :3447 起）
ASTR = {
    "provider_settings.streaming_response": "AstrBot 配置 → AI → 其他配置 →「流式输出」",
    "provider_settings.unsupported_streaming_strategy": "AstrBot 配置 → AI → 其他配置 →「不支持流式回复的平台」",
    "provider_settings.proactive_capability.add_cron_tools": "AstrBot 配置 → AI → 主动型 Agent →「启用」",
    "provider_tts_settings.enable": "AstrBot 配置 → AI → 模型 →「语音回复」",
    "t2i": "AstrBot 配置 → 扩展功能 → 文本转图像 →「文本转图像输出」",
    "platform_settings.forward_threshold": "AstrBot 配置 → 平台与消息 → 基本 →「转发消息的字数阈值」",
    "platform_settings.reply_with_mention": "AstrBot 配置 → 平台与消息 → 基本 →「回复时 @ 发送人」",
    "provider_ltm_settings.active_reply.enable": "AstrBot 配置 → 扩展功能 → 群聊上下文感知 →「主动回复」",
    "admins_id": "AstrBot 配置 → 访问控制 → 管理员 →「管理员 ID」",
    "timezone": "AstrBot 配置 → 系统配置 →「时区」",
}

# 像思考模型（慢、贵）：名字里有这几个词（前后不挨着字母数字）。promise-15 第 3 点
_THINK = re.compile(r"(?<![a-z0-9])(?:reasoner|r1|thinking|o1|o3)(?![a-z0-9])")

# ───────── 没记上的原因（runner 记的事件 kind / cat，core/extract.reject_cat + core/spend 的种类）→ 哪一类 ─────────
REJECT_CLASS = {
    ("reject", "when"): "time", ("reject", "past"): "time", ("reject", "far"): "time", ("reject", "every"): "every",
    ("reject", "full"): "full", ("reject", "daily"): "full",
    ("reject", "timeout"): "timeout",
    ("reject", "unparsable"): "unparsable",
    ("reject", "quota"): "quota", ("reject", "trip"): "quota", ("reject", "off"): "quota", ("reject", "error"): "quota",
    ("skip", "ai"): "ai",
    ("skip", "mixed"): "mixed",
    ("yield", "future_task"): "future_task",
}
# 类 → (说法, 级别, 怎么回事, 怎么办, 改哪项（本插件的键；没有 = ""）)。check = 别的核对没通过（抄的话对不上、编号不是他的、不知道给谁…）
REJECTS = {
    "full": ("已满", "warn", "他同时挂着的件数、或者今天新加的件数到上限了：再答应的记不上（下一轮告诉模型「没记上：满了」）",
             "嫌少就调大（AstrBot 管理员本来就不限）", "tasks.max_pending"),
    "quota": ("额度到了", "warn", "抽取今天的次数用完了、上限填了 0、或者连着失败正停着：筛中的这句没去认",
              "嫌少就调大每天的次数；连着失败的先看抽取模型是不是挂了", "extract.daily_max"),
    "timeout": ("抽取超时", "warn", "抽取模型太慢，等不及就当没认出来：这句不记",
                "换个快的、不开思考的抽取模型，或者把等待的秒数调大", "extract.timeout_sec"),
    "unparsable": ("看不懂", "warn", "抽取模型回的不是要的格式（带着原回答再问了一次也不行）：这句不记",
                   "换个听话、不开思考的抽取模型", "extract.provider_id"),
    "time": ("时间没看懂", "ok", "它说的时间说不清楚（「等会」「过两天」）、已经过了、或者太远：不记，下一轮告诉模型「没记上」",
             "一般不用改（说不清楚就不记）：让它说具体的时间（「明早 8 点」「10 分钟后」）", ""),
    "every": ("间隔太短", "ok", "「每隔多久」比最短间隔还短（群里一律至少 60 分钟）：不记，下一轮告诉模型", "嫌最短间隔太严就调小（最少 15）",
              "tasks.min_interval_min"),
    "check": ("核对没通过", "ok", "模型抄的话在机器人的原话里找不到、编号不是他的、或者不知道给谁：不记（插件不直接相信模型）",
              "一般不用改；常出现就换个更听话的抽取模型", "extract.provider_id"),
    "ai": ("对方是别家 AI", "ok", "认 AI 认出来的别人家的 AI：跟它约的事不进表（连抽取的钱都不花）", "认错了就在认 AI 里把他改回真人", ""),
    # （11-27 复查 13）4.30 的追加输入把别人的话并进了正在跑的那一轮：它答应的分不清是谁的
    "mixed": ("混进了别人的话", "ok", "AstrBot 4.30 会把同一个会话里别人找它的话并进正在回的那一轮：这一轮它答应的到点的事 / 没说时间的事"
              "分不清是答应谁的，不记（它说自己要走 / 少说照记）", "让他再说一遍（等它回完这一句再找它）", ""),
    "future_task": ("让给了 AstrBot 定时任务", "ok", "模型这一轮已经用 future_task 定了同一时间的提醒：这件不进表，到点由 AstrBot 提醒",
                    "想两边都记就关掉这一项（会提醒两次）", "tasks.yield_to_future_task"),
}
REJECT_ORDER = ("full", "quota", "timeout", "unparsable", "time", "every", "check", "mixed", "ai", "future_task")
# 「/说到做到」给本人看的那一行：原因写细一点（cat → 一句人话）
CAT_TEXT = {
    "when": "时间没看懂", "past": "时间已经过了", "far": "时间太远了", "every": "间隔太短",
    "full": "已满：同时挂着的件数到上限了", "daily": "已满：今天新加的件数到上限了",
    "timeout": "抽取超时", "unparsable": "抽取的回答看不懂",
    "quota": "抽取的额度到了", "trip": "抽取连着失败、先停一会儿", "off": "抽取关着", "error": "抽取的账本出错",
    "quote": "核对没通过：原话里找不到", "id": "核对没通过：编号对不上", "who": "核对没通过：不知道给谁", "check": "核对没通过",
    "ai": "对方是别家 AI", "future_task": "让给了 AstrBot 的定时任务（到点由它提醒）",
    "mixed": "那一轮混进了别人的话（分不清答应的是谁）",
}
FAIL_TEXT = {"risk": "QQ 风控", "offline": "QQ 没连上", "not_friend": "不是好友", "muted": "被禁言", "not_in_group": "机器人不在群里",
             "refused": "QQ 拒收", "no_reply": "QQ 没回应", "left": "他不在群里了", "error": "发送出错"}

# ───────── 「哪里不对」：症状 → 先看什么 → 改哪项（README「常见问题」用同一份；单测对：改的项都是真的配置中文名）─────────
# （11-27 文档阶段）第一行固定「装了没反应」（统一做法六.1；原来的「有的群不管 / 私聊不管」并进来）；README 那张表是 faq_md() 拼的，
# 最后再加一行固定的 FAQ_LAST（指向体检）。改了这里要重新生成 README 的「常见问题」（tests/test_files.py 对）
FAQ = (
    {"id": "no_effect", "symptom": "装了没反应 / 有的群、私聊里不管",
     "look": "/说到做到 体检 里总开关、QQ 平台、会话开关那几条；AstrBot 管理员在那个群里发 /说到做到，会说这里归不归它管、为什么",
     "fix": (("basic.enabled", "确认开着"),
             ("basic.groups", "填了群号的：确认这个群在里面（留空 = 所有群）"),
             ("basic.private", "私聊也要管就打开"))},
    {"id": "not_recorded", "symptom": "机器人说了「明天提醒你」，表里没有",
     "look": "/说到做到 体检 里「最近没记上」那几条；他本人发 /说到做到 看「最近没记上的」；面板「说到做到」页「没记上的」（按原因分好，每类写着怎么办）",
     "fix": (("extract.provider_id", "选个便宜、快、不开思考的：抽取超时、回答看不懂多半是它"),
             ("extract.daily_max", "今天额度到了就调大"),
             ("tasks.max_pending", "他挂满了就调大"),
             ("tasks.yield_to_future_task", "AstrBot 的定时任务定了的这里也要记：关掉（会提醒两次）"),
             ("astrbot:provider_settings.streaming_response", "开着就关掉：流式时发送前那一步拿不到全文"))},
    {"id": "not_fired", "symptom": "到点没提醒 / 提醒晚了",
     "look": "面板「没做成的」里每件写着原因；体检「QQ 平台」「最近发送失败」「会话开关」那几条",
     "fix": (("tasks.enable", "确认开着"),
             ("tasks.grace_min", "QQ 常掉线、机器人常重启：调大（宽限内会补发）"),
             ("tasks.risk_pause_min", "被 QQ 风控暂停着：等它到点恢复，或者面板里手动解除"),
             ("tasks.fallback", "模型叫不通时发系统提示：确认开着"))},
    {"id": "twice", "symptom": "同一件事提醒了两次",
     "look": "体检「让路」那几条：装没装别的提醒插件；体检「AstrBot 的定时任务」那一条",
     "fix": (("tasks.yield_to_future_task", "确认开着：AstrBot 的定时任务定了同一时间的，这里不再记"),
             ("astrbot:provider_settings.proactive_capability.add_cron_tools", "不想用 AstrBot 的定时任务就关掉"))},
    {"id": "still_talking", "symptom": "说了去睡还在回",
     "look": "面板「正在生效的约束」；群主 / 群管理员发 /说到做到 全部 看这个群的约束",
     "fix": (("hold.enable", "确认开着"),
             ("hold.instant", "确认开着：句尾说了「我去睡了」马上就算，不等抽取"),
             ("wake.mode", "想谁找都不回就选「硬睡」（默认「有人找就醒」：有人 @ 它照常回）"),
             ("wake.soft_awake_min", "被叫醒以后醒着的这几分钟照常回、有人找就往后延：嫌长就调小（填 0 = 叫醒一次就整段结束）"),
             ("hold.block_others_proactive", "别的插件替它主动开口也要挡：确认开着"),
             ("astrbot:provider_settings.streaming_response", "开着就关掉：流式时它刚说了要走、还在路上的那条拦不住"))},
    {"id": "cant_wake", "symptom": "叫不醒 / 睡太久",
     "look": "群主 / 群管理员发 /说到做到 全部 看还有多久；面板「让它回来」",
     "fix": (("wake.mode", "选「有人找就醒」（默认）"),
             ("wake.admin_ats", "硬睡档：调小（管理员 @ 几次就醒）"),
             ("hold.wake_hour", "夜里说的「我去睡了」睡到这个点：想让它早点回来就调早"),
             ("hold.stated_max_min", "它说「我睡三天」也只按这么久算：嫌久就调小"))},
    {"id": "cost", "symptom": "花钱太快",
     "look": "体检「抽取今天 次数 / 上限」「到点那句今天 次数 / 上限」；面板「花费」页",
     "fix": (("extract.provider_id", "选个便宜的"),
             ("extract.daily_max", "调小"),
             ("extract.per_conv_hour", "调小"),
             ("tasks.speak_provider_id", "选个便宜的：留空用的是这个对话正在用的模型（人格照旧）"),
             ("tasks.speak_daily_max", "调小：到上限改发系统提示"))},
    {"id": "time_off", "symptom": "时间算错了（差几个小时）",
     "look": "体检「时区」",
     "fix": (("basic.tz", "留空 = 跟 AstrBot（老版本里留空是跟服务器）；不对就填你的时区，比如 Asia/Shanghai；要跟服务器填 local"),
             ("astrbot:timezone", "AstrBot 自己的时区"))},
    {"id": "voice", "symptom": "到点那句口吻不对，或者发的是「（系统提示）到点了…」",
     "look": "体检「到点那句上次用的人格」「到点那句今天 次数 / 上限」（到上限、模型叫不通就改发系统提示）；AstrBot 管理员私聊发 /说到做到 试 <编号> 预览",
     "fix": (("tasks.speak_provider_id", "留空 = 这个对话正在用的模型（人格一直是这个对话用的那个）"),
             ("tasks.speak_daily_max", "到上限就改发系统提示：嫌少就调大"),
             ("tasks.fallback", "不想要系统提示就关掉（算没发出去，宽限内再试）"))},
)
# README「常见问题」最后一行（固定，不是 FAQ 的一条：面板上它本来就在「体检」页旁边）
FAQ_LAST = ("上面都不是", "发 /说到做到 体检（只读，不改任何设置）：大多数情况它会直接指出是哪一条",
            "按体检说的改；还不行就把体检结果（已经打码）贴到「反馈」")


# ───────── 配置说明（_conf_schema.json）：中文名、是不是高级项 ─────────
_MISSING = object()
_TYPE_DEFAULT = {"bool": False, "int": 0, "float": 0.0, "string": "", "text": "", "list": [], "object": {}}  # 跟 AstrBot 的 DEFAULT_VALUE_MAP 一样


def _default_of(items, key):
    """condition 比的那个键（同一层；「键.子键」顺着往下）的默认值；没写 default 按类型补（AstrBot 也这样）"""
    cur, parts = items, str(key).split(".")
    for i, part in enumerate(parts):
        node = cur.get(part) if isinstance(cur, dict) else None
        if not isinstance(node, dict):
            return _MISSING
        if i == len(parts) - 1:
            return node["default"] if "default" in node else _TYPE_DEFAULT.get(node.get("type"), _MISSING)
        cur = node.get("items") or {}
    return _MISSING


def _same(a, b):
    """照 WebUI 的 !== 比：true 不等于 1，也不等于 "true" """
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    return type(a) is type(b) and a == b


def _shown(items, node):
    """这一项按默认值显示不显示（同一层的 condition 全对上、没写 invisible）"""
    if not isinstance(node, dict) or node.get("invisible"):
        return False
    for k, v in (node.get("condition") or {}).items():
        dv = _default_of(items, k)
        if dv is _MISSING or not _same(dv, v):
            return False
    return True


def _key(ref):
    r = str(ref or "")
    return r[len("plugin:"):] if r.startswith("plugin:") else r


def conf_node(schema, ref):
    """plugin:分组.键（或者 分组.键）→ (分组那一节, 那一项)；没有 → (None, None)"""
    g, _, k = _key(ref).partition(".")
    grp = schema.get(g) if isinstance(schema, dict) else None
    if not isinstance(grp, dict):
        return None, None
    it = (grp.get("items") or {}).get(k)
    return grp, (it if isinstance(it, dict) else None)


def conf_name(schema, ref):
    """配置项的中文名（_conf_schema.json 的 description）；没有 → ''"""
    return str((conf_node(schema, ref)[1] or {}).get("description") or "")


def advanced(schema, ref):
    """新手默认看不到（挂在「显示高级项」下面，或者只在别的档位才显示）→ True"""
    grp, it = conf_node(schema, ref)
    if grp is None or it is None:
        return False
    return not (_shown(schema, grp) and _shown(grp.get("items") or {}, it))


def pwhere(schema, ref):
    """本插件的配置项 → 「本插件配置 → 分组 →「中文名」（键）」；高级项再带「（先打开「显示高级项」）」"""
    k = _key(ref)
    grp, it = conf_node(schema, k)
    if it is None:
        return f"本插件配置（{k}）"
    gname = str(grp.get("description") or k.split(".")[0]).split("（", 1)[0]
    return f"本插件配置 → {gname} →「{it.get('description') or k}」（{k}）" + (ADV_NOTE if advanced(schema, k) else "")


def awhere(key):
    """AstrBot 自带的设置 → 「AstrBot 配置 → … →「中文名」（键）」"""
    return f"{ASTR.get(key, 'AstrBot 配置')}（{key}）"


def _P(inp, key):
    return pwhere(inp.get("schema") or {}, key), "plugin:" + key


def _A(key):
    return awhere(key), "astrbot:" + key


# ───────── 一项 ─────────
def item(id_, group, status, title, now="", why="", fix="", where="", ref="", scope="global"):
    return {"id": str(id_), "group": str(group), "status": status, "title": str(title), "now": str(now or ""), "why": str(why or ""),
            "fix": str(fix or ""), "where": str(where or ""), "ref": str(ref or ""), "scope": str(scope or "global")}


def valid(x):
    """字段齐、status 只有四种、scope 是 global 或者 group:…"""
    return (isinstance(x, dict) and all(isinstance(x.get(k), str) for k in KEYS) and x["status"] in STATUSES and bool(x["id"])
            and bool(x["title"]) and (x["scope"] == "global" or x["scope"].startswith("group:")))


def _c(inp, path, default=None):
    """本插件配置的一项（main 收的时候已经带了默认值）"""
    g, _, k = str(path).partition(".")
    conf = inp.get("conf") or {}
    v = (conf.get(g) or {}).get(k, default) if isinstance(conf, dict) else default
    return default if v is None else v


def _truthy(v, default=False):
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on", "开")


def _pget(cfg, path, default=None):
    cur = cfg
    for part in str(path).split("."):
        if not hasattr(cur, "get"):
            return default
        cur = cur.get(part)
        if cur is None:
            return default
    return cur


def _profiles(inp):
    return [(str(n), c) for n, c in (inp.get("profiles") or []) if hasattr(c, "get")]


def _suffix(name, many):
    return f"（配置文件「{name}」）" if many else ""


def _hm(inp, ts):
    return fmt(float(ts), inp.get("tz"), "%H:%M")


def _clip(s, n=30):
    s = str(s or "")
    return s if len(s) <= n else s[: n - 1] + "…"


def thinking_like(*names):
    """名字像思考模型（reasoner / r1 / thinking / o1 / o3）"""
    return any(_THINK.search(str(n or "").lower()) for n in names if n)


def _mname(m):
    """显示用的模型名：「提供商 id（模型名）」"""
    if not isinstance(m, dict):
        return ""
    i, nm = str(m.get("id") or "").strip(), str(m.get("model") or "").strip()
    return _clip(f"{i}（{nm}）" if nm and nm != i else (i or nm), 48)


def _off_text(minutes):
    m = int(minutes or 0)
    sign = "+" if m >= 0 else "-"
    h, mi = divmod(abs(m), 60)
    return f"UTC{sign}{h}" + (f":{mi:02d}" if mi else "")


# ───────── 各项规则（三.4 通用 10 类、三.5 AstrBot 设置、三.6 说到做到自己的）─────────
def r_version(inp):
    v = str(inp.get("version") or "?")
    return [item("plugin.version", G_PLUGIN, "ok", f"插件 v{v}", now=f"v{v}", why="体检只读：不调模型、不改任何设置")]


def r_astrbot(inp):
    v = str(inp.get("astrbot") or "").strip()
    if not v:
        return [item("astrbot.version", G_ASTR, "skip", "AstrBot 版本", now="拿不到版本号")]
    if v in TESTED:
        return [item("astrbot.version", G_ASTR, "ok", f"AstrBot {v}：测过", now=v, why="测过 4.29.4 和 4.30.0b2")]
    if re.match(r"^4\.29\.[0-3](?![0-9])", v):
        return [item("astrbot.version", G_ASTR, "warn", f"AstrBot {v}：没测过", now=v,
                     why="4.29.0～4.29.3 没有决策模型（说到做到不用它，这一处不受影响）；别的按 4.29.4 那一路走，多半能用",
                     fix="升级到 4.29.4")]
    return [item("astrbot.version", G_ASTR, "warn", f"AstrBot {v}：没测过", now=v,
                 why="测过的是 4.29.4 和 4.30.0b2：用到的新接口都先探测、拿不到就退回老做法，多半能用；有问题先看下面几项",
                 fix="有问题就换回测过的版本")]


def r_switch(inp):
    on, tasks, hold = (bool(_c(inp, k, True)) for k in ("basic.enabled", "tasks.enable", "hold.enable"))
    groups = _c(inp, "basic.groups", []) or []
    now = (f"到点的事{'开' if tasks else '关'} · 约束{'开' if hold else '关'} · " + (f"只在 {len(groups)} 个群" if groups else "所有群")
           + f" · 私聊{'管' if _c(inp, 'basic.private', True) else '不管'}")
    if not on:
        w, r = _P(inp, "basic.enabled")
        return [item("plugin.switch", G_PLUGIN, "warn", "总开关关着", now="关",
                     why="整个插件不做事：不认、不记、到点不发、约束不挡（表里已经记着的留着）", fix="要用就打开", where=w, ref=r)]
    if not tasks and not hold:
        w, r = _P(inp, "tasks.enable")
        return [item("plugin.switch", G_PLUGIN, "warn", "到点的事和约束都关着", now=now, why="插件开着，但什么都不做",
                     fix="打开其中一块（约束那块的开关在「一段时间的约束」那一组）", where=w, ref=r)]
    return [item("plugin.switch", G_PLUGIN, "ok", "总开关开着", now=now)]


def r_platform(inp):
    if inp.get("booting"):
        return [item("platform.qq", G_ASTR, "skip", "QQ 平台", now="AstrBot 还在启动：平台还没加载", why="平台加载好以后会再查一遍")]
    pl = inp.get("platforms")
    if pl is None:
        return [item("platform.qq", G_ASTR, "skip", "QQ 平台", now="拿不到平台列表")]
    qq = [p for p in pl if str(p.get("name")) == "aiocqhttp"]
    if not qq:
        names = "、".join(sorted({str(p.get("name") or "?") for p in pl})) or "一个都没有"
        return [item("platform.qq", G_ASTR, "error", "没有 QQ（aiocqhttp）平台", now=f"现在的平台：{names}",
                     why="说到做到只支持 QQ（aiocqhttp）：别的平台上认不出群身份，到点的事也发不出去",
                     fix="加一个 aiocqhttp（OneBot v11）平台，接上 NapCat", where="AstrBot WebUI → 机器人（平台）")]
    up = [p for p in qq if p.get("connected") is True]
    unk = [p for p in qq if p.get("connected") is None]
    if not up and not unk:
        return [item("platform.qq", G_ASTR, "warn", "QQ 还没连上", now=f"{len(qq)} 个 QQ 平台都没连上",
                     why="到点的事等连上再发（宽限内会补，过了宽限记成没做成）",
                     fix="看 NapCat 开着没有、反向 WebSocket 的地址和端口对不对", where="NapCat 的网络配置；AstrBot WebUI → 机器人（平台）")]
    return [item("platform.qq", G_ASTR, "ok", "QQ 已连上" if up else "QQ 平台在",
                 now=f"{len(up)}/{len(qq)} 个 QQ 平台连着" if up else "看不出连没连上（到点那一下会再看）")]


def r_sessions(inp):
    ss = inp.get("sessions")
    if ss is None:
        return [item("session.switch", G_PLUGIN, "skip", "会话开关", now="这一版读不到会话开关")]
    if not ss:
        return [item("session.switch", G_PLUGIN, "ok", "会话开关：现在没有要到点去发的事", why="有了再查（到点那一下也会先查）")]
    where = ("AstrBot WebUI → 会话管理（4.30：这个会话的覆盖里 disabled_plugins / platform_settings.id_blacklist / "
             "provider_settings.enable）")
    fb = bool(_c(inp, "tasks.fallback", True))
    out, priv = [], []
    for s in ss:
        if s.get("ok_send") and s.get("ok_llm"):
            continue
        if s.get("scene") != "group":
            priv.append(s)
            continue
        if not s.get("ok_send"):
            title, why = f"{s.get('where')} 这个会话里发不了", "这个会话里到点的事发不出去：到点记成没做成（他下次来找时告诉模型欠一个道歉）"
        else:
            title = f"{s.get('where')} 这个会话关了 AI"
            why = "到点那句不叫模型写，" + ("改发系统提示" if fb else "系统提示也关着 → 算没发出去")
        out.append(item(f"session.{len(out) + 1}", G_PLUGIN, "warn", title, now=s.get("why") or "", why=why,
                        fix="要它发：在 AstrBot 的会话管理里把这个会话（本插件 / 会话 / AI）打开", where=where,
                        scope=f"group:{s.get('where')}"))
    if priv:
        out.append(item("session.private", G_PLUGIN, "warn", f"有 {len(priv)} 个私聊会话里发不了 / 关了 AI",
                        why="这些私聊里到点的事发不出去，或者不叫模型写（改发系统提示）",
                        fix="AstrBot 管理员在面板里看是哪几个，再去会话管理打开", where=where))
    if not out:
        out.append(item("session.switch", G_PLUGIN, "ok", f"会话开关：到点的事所在的 {len(ss)} 个会话都能发"))
    return out


def r_caps(inp):
    caps = inp.get("caps") or {}
    out = []
    if inp.get("textpart"):
        out.append(item("caps.inject", G_CAPS, "ok", "本轮临时段：有", why="答应过他的事、刚回来这些只给这一轮看：不进聊天记录、不改系统提示"))
    else:
        out.append(item("caps.inject", G_CAPS, "error", "拿不到本轮临时段（TextPart）",
                        why="这一轮不加状态：模型不知道它答应过什么、刚睡醒（到点的事、约束照常）", fix="升级 AstrBot（4.29 起都有）"))
    if inp.get("web"):
        out.append(item("caps.web", G_CAPS, "ok", "面板接口：有", now="WebUI → 插件 → 鱼力max · 说到做到 → 打开页面"))
    else:
        out.append(item("caps.web", G_CAPS, "warn", "没有面板接口（astrbot.api.web）", why="面板打不开（指令照常能用）", fix="升级 AstrBot"))
    mode = str(caps.get("steering") or "unknown")
    tail = "到点提醒不走流水线（直接让模型写一句、插件发出去），不受追加输入影响，也不用查「这个会话是不是正在回」"
    if mode == "any_sender":
        title = "追加输入：4.30 这一路（同一个会话谁的话都可能并进正在跑的那一轮）"
        # （11-27 复查 13 / 15）挡下的那条另设 agent_stop_requested：自带的主动回复、别的插件 request_llm 那条路也不被并进去；
        # 没挡的别人的话照样会被并进来 —— 那一轮只认会话级的约束
        why = ("约束在消息一进来就挡（入口闸门，排在 AstrBot 自带的主动回复前面）：挡下的那条另设 agent_stop_requested，"
               "自带的主动回复、别的插件 request_llm 的那条也不会被并进正在跑的那一轮；没挡的别人的话照样会被并进来 —— "
               "那一轮只认它说自己要走 / 少说 / 不发表情包，到点的事、答应、不理某人不记（「最近没记上」里写着）；" + tail)
    elif mode == "same_sender":
        title = "追加输入：4.29.4 这一路（只并同一个人的）"
        why = "约束在消息一进来就挡（入口闸门），「要叫模型之前」那道闸也留着；" + tail
    else:
        title, why = "追加输入：认不出这一版的规则", "入口闸门照样先挡（两种规则都挡得住）；" + tail
    out.append(item("caps.steering", G_CAPS, "ok", title, now=mode, why=why))
    if caps.get("run_end_reason"):
        out.append(item("caps.errors", G_CAPS, "ok", "报错识别：4.30 这一路", now="run_end_reason",
                        why="报错不当成它说的话：认事件上的报错码、人格自定义的报错文案、AstrBot 的报错开头（「LLM 响应错误」这类）"))
    else:
        out.append(item("caps.errors", G_CAPS, "ok", "报错识别：4.29.4 这一路", now="报错开头 + 人格的报错文案",
                        why="认人格自定义的报错文案和 AstrBot 的报错开头（「LLM 响应错误」这类）：不当成它说的话、不从里面认承诺"))
    if caps.get("agent_service"):
        out.append(item("caps.session", G_CAPS, "ok", "会话开关：4.30 读会话覆盖",
                        why="按会话生效的配置看 disabled_plugins / platform_settings.id_blacklist / provider_settings.enable：到点那一下都先查"))
    else:
        out.append(item("caps.session", G_CAPS, "ok", "会话开关：4.29.4 读会话管理",
                        why="看会话管理里存的开关（这一版会话里关了本插件，钩子照样来：开头都先问一声）；到点那一下也先查"))
    return out


def r_models(inp):
    ms = inp.get("models") or {}
    boot = bool(inp.get("booting"))
    out = []
    chat = ms.get("chat") if isinstance(ms.get("chat"), dict) else None
    if ms.get("count") == 0 and not boot:
        out.append(item("model.none", G_MODEL, "error", "AstrBot 没有可用的模型",
                        why="抽取、到点那句都叫不了模型：它说的话都认不出，到点改发系统提示", fix="先在 AstrBot 里加一个模型提供商",
                        where="AstrBot WebUI → 模型提供商"))
    ex = ms.get("extract") or {}
    pid = str(ex.get("configured") or "").strip()
    w, r = _P(inp, "extract.provider_id")
    if pid:
        if boot:
            out.append(item("model.extract", G_MODEL, "skip", "抽取模型", now=f"「{_clip(pid)}」", why="AstrBot 还在启动：模型还没加载"))
        elif ex.get("exists") is False:
            out.append(item("model.extract", G_MODEL, "error", "填的抽取模型找不到", now=f"「{_clip(pid)}」不在模型列表里",
                            why="抽取一次也调不成：它说的话都认不出（连着失败 5 次停 10 分钟）", fix="重新选一个；清空 = 用对话模型",
                            where=w, ref=r))
        elif thinking_like(pid, ex.get("model")):
            out.append(item("model.extract", G_MODEL, "warn", "抽取模型像思考模型", now=_mname(ex),
                            why="慢、贵：抽一次可能要等十几秒，按思考的 token 收钱", fix="换个不开思考的便宜模型", where=w, ref=r))
        else:
            out.append(item("model.extract", G_MODEL, "ok", "抽取模型：已选", now=_mname(ex)))
    else:
        think = chat is not None and thinking_like(chat.get("id"), chat.get("model"))
        out.append(item("model.extract", G_MODEL, "warn", "抽取在用对话模型" + ("（像思考模型）" if think else ""),
                        now=f"对话模型 {_mname(chat)}" if chat else "留空 = 跟对话模型",
                        why="对话模型往往最贵、还慢" + ("；看着是思考模型：抽一次要等十几秒、按思考的 token 收钱" if think else "")
                        + "；没改过的每日上限按 100 次算",
                        fix="选一个便宜、快、不开思考的", where=w, ref=r))
    sp = ms.get("speak") or {}
    spid = str(sp.get("configured") or "").strip()
    w2, r2 = _P(inp, "tasks.speak_provider_id")
    if spid:
        if boot:
            out.append(item("model.speak", G_MODEL, "skip", "到点那句的模型", now=f"「{_clip(spid)}」", why="AstrBot 还在启动：模型还没加载"))
        elif sp.get("exists") is False:
            out.append(item("model.speak", G_MODEL, "error", "填的到点那句模型找不到", now=f"「{_clip(spid)}」不在模型列表里",
                            why="到点那句叫不通：改发系统提示（「模型叫不通时发一句系统提示」关着就算没发出去，宽限内再试）",
                            fix="重新选一个；清空 = 用这个对话正在用的", where=w2, ref=r2))
        elif thinking_like(spid, sp.get("model")):
            out.append(item("model.speak", G_MODEL, "warn", "到点那句的模型像思考模型", now=_mname(sp),
                            why="慢：到点那句可能晚几十秒才发", fix="换个不开思考的", where=w2, ref=r2))
        else:
            out.append(item("model.speak", G_MODEL, "ok", "到点那句：用指定的模型", now=_mname(sp), why="人格还是这个对话用的那个"))
    else:
        # （11-27 复查，统一做法一.3 第 3 条）留空 = 用这个对话正在用的模型（往往最贵）：标黄，没改过的上限按更低的算。
        # 人格是单独传的（system_prompt），换个便宜的模型人格照旧
        think = chat is not None and thinking_like(chat.get("id"), chat.get("model"))
        out.append(item("model.speak", G_MODEL, "warn", "到点那句在用对话模型" + ("（像思考模型）" if think else "（建议选一个便宜的）"),
                        now=f"对话模型 {_mname(chat)}" if chat else "留空 = 这个对话正在用的模型",
                        why="对话模型往往最贵" + ("、还慢：到点那句可能晚几十秒才发" if think else "")
                        + "；没改过的每日上限按 100 算；换个便宜的模型，人格照旧用这个对话的那个",
                        fix="选一个便宜、不开思考的", where=w2, ref=r2))
    return out


def _spend(inp, feat, limit_key, model_key, after):
    v = (inp.get("spend") or {})[feat]
    used, mx = int(v.get("used") or 0), int(v.get("max") or 0)
    name = str(v.get("name") or feat)
    hourly = v.get("hourly_max")
    skipped = sum(int(x or 0) for x in (v.get("skipped") or {}).values())
    now = (f"今天 {used}/{mx} 次" + (f"（每个对话每小时最多 {hourly} 次）" if hourly else "")
           + (f"，失败 {v.get('fails')} 次（不算次数）" if v.get("fails") else "") + (f"，跳过 {skipped} 次" if skipped else ""))
    sv = inp.get("spend") or {}
    low = ("（抽取模型留空：没改过的上限按 100 算）" if feat == "extract" and sv.get("extract_on_chat_model") and mx == 100
           else "（到点那句的模型留空：没改过的上限按 100 算）" if feat == "speak" and sv.get("speak_on_chat_model") and mx == 100 else "")
    trip = float(v.get("trip_until") or 0)
    w, r = _P(inp, limit_key)
    rid = f"spend.{feat}"
    if mx <= 0 or (hourly is not None and int(hourly) <= 0):
        return [item(rid, G_SPEND, "warn", f"{name}的上限填了 0", now=now, why=f"填 0 = 这一处不调模型：{after}", fix="填个正数", where=w, ref=r)]
    if trip and trip > float(inp.get("now") or 0):
        w2, r2 = _P(inp, model_key)
        return [item(rid, G_SPEND, "warn", f"{name}连着失败，先停着", now=f"停到 {_hm(inp, trip)}；" + now,
                     why=f"连续失败 5 次先停 10 分钟（到点自己恢复，恢复后的第一次又失败马上再停）：这期间{after}",
                     fix="看日志里为什么失败（模型挂了 / 超时）", where=w2, ref=r2)]
    if used >= mx:
        return [item(rid, G_SPEND, "warn", f"{name}今天的次数用完了", now=now + low, why=f"到上限以后：{after}，第二天恢复", fix="嫌少就调大",
                     where=w, ref=r)]
    return [item(rid, G_SPEND, "ok", f"{name}今天 {used}/{mx} 次", now=now + low,
                 why=f"到上限以后：{after}；失败的不算次数，连着失败 5 次停 10 分钟")]


def r_spend_extract(inp):
    return _spend(inp, "extract", "extract.daily_max", "extract.provider_id", "筛中的话不认、不记（句尾的「我去睡了」照样马上算）")


def r_spend_speak(inp):
    return _spend(inp, "speak", "tasks.speak_daily_max", "tasks.speak_provider_id",
                  "到点那句不叫模型写、改发系统提示（「模型叫不通时发一句系统提示」关着就算没发出去，宽限内再试；预览也算在里面）")


def r_store(inp):
    h = inp.get("store")
    lf = str(h.get("loaded_from") or "ok")
    problem = _clip(h.get("problem"), 80)
    if h.get("readonly") or lf == "unreadable":
        return [item("store", G_STORE, "error", "存档读不了", now=problem,
                     why="这次运行不写盘（不拿空表把好存档盖掉）：新记的事、今天的次数，重启就丢",
                     fix="关掉占着它的程序（杀毒 / 同步盘 / 备份软件），再重启插件", where=STORE_PATH)]
    if lf == "broken":
        return [item("store", G_STORE, "error", "存档坏了，从空表开始", now=problem,
                     why="以前记的事读不出来；坏的那份改名 promise.broken-<时间>.json 留着", fix="能修好就改回 promise.json，再重启插件",
                     where=STORE_PATH)]
    if lf == "backup":
        return [item("store", G_STORE, "warn", f"存档用 {h.get('backup_day') or '?'} 的备份恢复了", now=problem,
                     why="备份之后新记的事可能没了；坏的那份改名留着", fix="不用改；想找回就看改名留着的那份", where=STORE_PATH)]
    saved = float(h.get("saved_at") or 0)
    if lf == "missing" and not saved:
        return [item("store", G_STORE, "ok", "存档：新装，还没写过", why="第一次记事时写")]
    return [item("store", G_STORE, "ok", "存档能读能写",
                 now=f"最近一次写盘 {fmt(saved, inp.get('tz'), '%m-%d %H:%M')}" if saved else "这次运行还没写过")]


def _hours(a, b):
    """两个偏移（分钟）差几个小时：「8」「5.5」"""
    h = abs(int(a) - int(b)) / 60
    return str(int(h)) if h == int(h) else str(round(h, 2))


def r_tz(inp):
    t = inp.get("tzinfo") or {}
    label = str(t.get("label") or t.get("name") or "?")
    src = t.get("from")
    src_txt = {"plugin": "本插件配置里填的", "astrbot": "跟 AstrBot", "default": "AstrBot 没配时区，按北京时间",
               "server": "本插件配置里填了 local：跟服务器的时间"}.get(src, "")
    if t.get("ok") is False:
        w, r = _P(inp, "basic.tz") if src == "plugin" else _A("timezone")
        return [item("tz", G_TZ, "warn", f"认不出时区「{_clip(t.get('name'), 30)}」", now="先按北京时间算",
                     why="「明早 8 点」「每人每天几件」都按北京时间算了", fix="写 Asia/Shanghai 这种（Windows 要装 tzdata），或者 UTC+8",
                     where=w, ref=r)]
    ao, po, so = t.get("astrbot_offset"), t.get("offset"), t.get("server_offset")
    alabel = str(t.get("astrbot_label") or t.get("astrbot_name") or "?")
    if src == "legacy":
        # （11-27 复查 5）老版本里留空 = 跟服务器；这一版留空 = 跟 AstrBot。升级前专门清空过的：照旧跟服务器，提示他填一个明确的值
        w, r = _P(inp, "basic.tz")
        differ = ao is not None and po is not None and int(ao) != int(po)
        return [item("tz", G_TZ, "warn" if differ else "ok",
                     "「按哪个时区算时间」留空：照老版本的意思跟服务器" + (f"（跟 AstrBot 差 {_hours(ao, po)} 小时）" if differ else ""),
                     now=f"服务器 {_off_text(po)}" + (f"，AstrBot {alabel}（{_off_text(ao)}）" if ao is not None else "") if po is not None else label,
                     why="老版本里这一项留空 = 跟服务器，这一版留空 = 跟 AstrBot 配置里的时区；你升级前清空过它，为了不把每个提醒挪几个小时，"
                         "这台照旧跟服务器" + ("；模型看到的「现在几点」按 AstrBot 的算，「明早 8 点」可能对不上" if differ else ""),
                     fix=f"要跟 AstrBot：填 {_clip(t.get('astrbot_name') or 'Asia/Shanghai', 30)}；要一直跟服务器：填 local"
                         + (f"（或者 {_off_text(po)}）" if po is not None else "") + "。填了以后再留空就是跟 AstrBot",
                     where=w, ref=r)]
    if src in ("plugin", "server") and ao is not None and po is not None and int(ao) != int(po):
        w, r = _P(inp, "basic.tz")
        return [item("tz", G_TZ, "warn", "本插件的时区跟 AstrBot 的不一样",
                     now=f"本插件 {label}（{_off_text(po)}），AstrBot {alabel}（{_off_text(ao)}）",
                     why="模型看到的「现在几点」按 AstrBot 的算，插件按自己的算：「明早 8 点」可能差几个小时", fix="留空 = 跟 AstrBot",
                     where=w, ref=r)]
    if src == "astrbot" and so is not None and po is not None and int(so) != int(po):
        # 留空跟 AstrBot、服务器在别的时区：照新的意思算（正常），写一句老版本的区别（以前留空是跟服务器）
        return [item("tz", G_TZ, "ok", f"时区：{label}", now=f"跟 AstrBot（服务器是 {_off_text(so)}，差 {_hours(so, po)} 小时）",
                     why="留空 = 跟 AstrBot 配置里的时区（老版本里留空是跟服务器）；要跟服务器：本插件配置「按哪个时区算时间」填 local")]
    return [item("tz", G_TZ, "ok", f"时区：{label}", now=src_txt)]


def r_streaming(inp):
    profs = _profiles(inp)
    if not profs:
        return [item("astrbot.streaming", G_SET, "skip", "流式输出", now="拿不到 AstrBot 的配置")]
    many, out = len(profs) > 1, []
    w, r = _A("provider_settings.streaming_response")
    for i, (name, cfg) in enumerate(profs):
        ps = _pget(cfg, "provider_settings", {}) or {}
        on = _truthy(ps.get("streaming_response"), False) and str(ps.get("unsupported_streaming_strategy") or "realtime_segmenting") != "turn_off"
        if on:  # QQ（aiocqhttp）不支持流式：开着又没选「关闭流式回复」= 按「实时分段回复」边生成边发
            out.append(item("astrbot.streaming" + (f"#{i}" if i else ""), G_SET, "error", "「流式输出」开着" + _suffix(name, many),
                            now="开（QQ 上按「实时分段回复」边生成边发）",
                            why="发送前那一步拿不到全文：它刚说了要走、还在路上的那条拦不住，「不发表情包」也拿不掉；承诺改从模型原文里认",
                            fix="关掉；或者把「不支持流式回复的平台」选成「关闭流式回复」", where=w, ref=r))
    if not out:
        out.append(item("astrbot.streaming", G_SET, "ok", "「流式输出」关着（或者 QQ 上关了流式回复）"))
    return out


def r_output(inp):
    profs = _profiles(inp)
    if not profs:
        return [item("astrbot.output", G_SET, "skip", "语音回复 / 文转图 / 合并转发", now="拿不到 AstrBot 的配置")]
    on = set()
    thr = []
    for _, cfg in profs:
        if _truthy(_pget(cfg, "provider_tts_settings.enable"), False):
            on.add("语音回复")
        if _truthy(cfg.get("t2i"), False):
            on.add("文转图")
        try:
            thr.append(int(_pget(cfg, "platform_settings.forward_threshold", 1500)))
        except (TypeError, ValueError):
            pass
    now = ("、".join(sorted(on)) + "开着" if on else "语音回复、文转图都关着") + (f"；超过 {min(thr)} 字的回复转合并转发" if thr else "")
    return [item("astrbot.output", G_SET, "ok", "语音回复 / 文转图 / 合并转发：认得出", now=now,
                 why="发送前先把要说的字存下了：换成语音、图片、合并转发以后也认得出它说了什么")]


def r_cron(inp):
    profs = _profiles(inp)
    if not profs:
        return [item("astrbot.cron_tools", G_SET, "skip", "AstrBot 的定时任务", now="拿不到 AstrBot 的配置")]
    yon = bool(_c(inp, "tasks.yield_to_future_task", True))
    many, out, any_on = len(profs) > 1, [], False
    for i, (name, cfg) in enumerate(profs):
        on = _truthy(_pget(cfg, "provider_settings.proactive_capability.add_cron_tools"), True)
        any_on = any_on or on
        if on and not yon:
            w, r = _P(inp, "tasks.yield_to_future_task")
            out.append(item("astrbot.cron_tools" + (f"#{i}" if i else ""), G_SET, "warn", "AstrBot 的定时任务开着，本插件不让路" + _suffix(name, many),
                            now="定时任务工具开 · 本插件让路关", why="模型用 future_task 定了的提醒，这里也记一件：到点提醒两次",
                            fix="打开这一项；或者关掉 AstrBot 的「主动型 Agent」（provider_settings.proactive_capability.add_cron_tools）",
                            where=w, ref=r))
    if out:
        return out
    if any_on:
        return [item("astrbot.cron_tools", G_SET, "ok", "AstrBot 的定时任务开着：同一时间的这里让路", now="定时任务工具开 · 本插件让路开",
                     why=yd.BY_ID["future_task"]["we"])]
    return [item("astrbot.cron_tools", G_SET, "ok", "AstrBot 的定时任务关着", why="不会两边各提醒一次")]


def r_mention(inp):
    profs = _profiles(inp)
    if not profs:
        return [item("astrbot.mention", G_SET, "skip", "回复时 @ 发送人", now="拿不到 AstrBot 的配置")]
    if any(_truthy(_pget(cfg, "platform_settings.reply_with_mention"), False) for _, cfg in profs):
        w, r = _A("platform_settings.reply_with_mention")
        return [item("astrbot.mention", G_SET, "ok", "「回复时 @ 发送人」开着：影响不到", now="开",
                     why="认它说了什么用的是加 @ 之前存下的字；到点那句直接发（不经过回复装饰），群里只 @ 那个人一次", where=w, ref=r)]
    return [item("astrbot.mention", G_SET, "ok", "「回复时 @ 发送人」关着")]


def r_admins(inp):
    profs = _profiles(inp)
    if not profs:
        return [item("astrbot.admins", G_SET, "skip", "管理员 ID", now="拿不到 AstrBot 的配置")]
    hard = str(_c(inp, "wake.mode", "soft")) == "hard"
    gar = bool(_c(inp, "basic.group_admin_rights", True))
    many, out = len(profs) > 1, []
    w, r = _A("admins_id")
    for i, (name, cfg) in enumerate(profs):
        ids = cfg.get("admins_id") or []
        n = sum(1 for x in (ids if isinstance(ids, (list, tuple)) else []) if str(x).strip().isdigit())
        rid = "astrbot.admins" + (f"#{i}" if i else "")
        if n:
            out.append(item(rid, G_SET, "ok", f"「管理员 ID」里有 {n} 个 QQ 号" + _suffix(name, many)))
            continue
        if hard or not gar:
            why = []
            if hard:
                why.append("硬睡档的「管理员 @ 几次叫醒」只认 AstrBot 管理员" + ("和本群的群主 / 群管理员" if gar else ""))
            if not gar:
                why.append("「群主 / 群管理员能在本群管事」关着：群里没人能用「/说到做到 全部 / 叫醒」")
            out.append(item(rid, G_SET, "warn", "「管理员 ID」里没有 QQ 号" + _suffix(name, many), now="没有数字 QQ（默认只有 astrbot）",
                            why="；".join(why), fix="在「管理员 ID」里加上你的 QQ 号", where=w, ref=r))
        else:
            out.append(item(rid, G_SET, "ok", "「管理员 ID」里没有 QQ 号（不影响）" + _suffix(name, many), now="没有数字 QQ（默认只有 astrbot）",
                            why="群主、群管理员在本群照样能用「/说到做到 全部 / 叫醒 / 体检」；私聊里发体检、跨群的「/说到做到 全部」、"
                                "预览到点那句要在这里加上你的 QQ 号（或者直接看面板「体检」页）",
                            where=w, ref=r))
    return out


def r_yields(inp):
    out = []
    block = bool(_c(inp, "hold.block_others_proactive", True))
    for d in inp.get("yields") or []:
        e = yd.BY_ID.get(str(d.get("id")))
        if not e or e["kind"] != "plugin":
            continue
        st, why, fix, w, r = e["level"], e["why"], e["their"], "", ""
        we, cls_text = e["we"], yd.CLASS_TEXT.get(e["cls"], "")
        if e["cls"] == "proactive" and not block:
            st, fix = "warn", "打开这一项"
            why = "关着「睡着 / 少说时，别的插件替它主动开口也挡下」：它说了要睡，这个插件照样替机器人开口"
            w, r = _P(inp, "hold.block_others_proactive")
        elif e.get("no_cron") and (inp.get("host") or {}).get("cron_events") is False:
            # （复查 16）这一版 AstrBot 没有它走的那条路（4.30 没有 astrbot.core.cron.events）：它直接发，我们挡不到 —— 照实说
            nc = e["no_cron"]
            st, we, fix, cls_text = nc["level"], nc["we"], nc["their"], "这一版挡不到它的主动消息"
        out.append(item(f"yield.{e['id']}", G_YIELD, st, f"装了{e['label']}：{cls_text}", now=we, why=why, fix=fix, where=w, ref=r))
    if not out:
        out.append(item("yield.none", G_YIELD, "ok", "没装同类插件",
                        why="装了提醒类 / 闭嘴类 / 主动开口类 / 作息类的插件，这里会写我们怎么让、去它哪项关"))
    ar = yd.BY_ID["active_reply"]
    if any(_truthy(_pget(cfg, ar["key"]), False) for _, cfg in _profiles(inp)):
        w, r = _A(ar["key"])
        out.append(item("yield.active_reply", G_YIELD, "ok", f"AstrBot 自带的主动回复开着：{yd.CLASS_TEXT['active_reply']}", now=ar["we"],
                        why=ar["why"], where=w, ref=r))
    fam = inp.get("family")
    if isinstance(fam, dict):
        got = [e for e in yd.family() if fam.get(e["id"])]
        miss = [e for e in yd.family() if not fam.get(e["id"])]
        now = ("装了：" + "、".join(e["label"] for e in got) if got else "一个都没装") + (
            "；没装：" + "、".join(e["label"] for e in miss) if miss else "")
        why = "；".join([f"{e['label']}：{e['we']}" for e in got] + [f"{e['label']}{e['absent']}" for e in miss])
        out.append(item("yield.family", G_YIELD, "ok", f"鱼力max 兄弟插件：装了 {len(got)} 个", now=now, why=why))
    return out


def reject_class(kind, cat):
    """没记上的那条事件 → 哪一类（REJECTS 的键）"""
    return REJECT_CLASS.get((str(kind or ""), str(cat or "")), "check")


def reason_label(kind, cat):
    """「/说到做到」给本人看的原因（一句人话）"""
    return CAT_TEXT.get(str(cat or "")) or REJECTS[reject_class(kind, cat)][0]


def r_rejects(inp):
    evs = [e for e in inp.get("events") or [] if isinstance(e, dict)]
    groups = {}
    for e in evs:
        g = groups.setdefault(reject_class(e.get("kind"), e.get("cat")), {"n": 0, "t": 0.0})
        g["n"] += 1
        g["t"] = max(g["t"], float(e.get("t") or 0))
    if not groups:
        return [item("promise.rejects", G_OWN, "ok", "最近没有没记上的", why="它答应了的都记上了（或者最近没答应什么）")]
    out = []
    for cls in REJECT_ORDER:
        g = groups.get(cls)
        if not g:
            continue
        label, st, why, fix, ref = REJECTS[cls]
        w, r = _P(inp, ref) if ref else ("", "")
        last = when_text(g["t"], float(inp.get("now") or 0), inp.get("tz")) if g["t"] else "?"
        out.append(item(f"promise.rejects.{cls}", G_OWN, st, f"最近没记上：{label}（{g['n']} 条）",
                        now=f"最近 {len(evs)} 条没记上的里有 {g['n']} 条，最近一次 {last}", why=why, fix=fix, where=w, ref=r))
    return out


def reject_rows(events, now=0.0, tz=None, schema=None):
    """（第 9 批，promise-13）面板「没记上的」：最近这些 reject / skip / yield 事件按原因分类 →
    [{cls, label, level, n, last, last_text, why, fix, where, ref}]（按 REJECT_ORDER 排；没有的类不列）。
    跟体检「最近没记上」同一份说法（REJECTS）；where 是本插件配置的位置（高级项带「先打开」），没有要改的项 = ""。只用 t / kind / cat"""
    groups = {}
    for e in events or ():
        if not isinstance(e, dict):
            continue
        g = groups.setdefault(reject_class(e.get("kind"), e.get("cat")), {"n": 0, "t": 0.0})
        g["n"] += 1
        try:
            g["t"] = max(g["t"], float(e.get("t") or 0))
        except (TypeError, ValueError):
            pass
    out = []
    for cls in REJECT_ORDER:
        g = groups.get(cls)
        if not g:
            continue
        label, level, why, fix, ref = REJECTS[cls]
        out.append({
            "cls": cls, "label": label, "level": level, "n": g["n"], "last": g["t"],
            "last_text": when_text(g["t"], float(now or 0), tz) if g["t"] else "",
            "why": why, "fix": fix, "where": pwhere(schema or {}, ref) if ref else "", "ref": ("plugin:" + ref) if ref else "",
        })
    return out


def r_next(inp):
    t = inp.get("tasks") or {}
    now = float(inp.get("now") or 0)
    cnt = f"还没做的 {int(t.get('pending') or 0)} 件 · 暂停着 {int(t.get('paused') or 0)} 件 · 没说时间的答应 {int(t.get('promises') or 0)} 件"
    nd = t.get("next_due")
    if not t.get("on", True):
        return [item("promise.next", G_OWN, "ok", "到点的事关着：到点不发", now=cnt)]
    if nd and float(nd) < now - 300:
        return [item("promise.next", G_OWN, "warn", "有到点的事过点了还没发出去", now=f"最早那件 {when_text(float(nd), now, inp.get('tz'))}；" + cnt,
                     why="正在越隔越久地重试（宽限内）；过了宽限记成没做成", fix="看面板这一件写的原因（QQ 没连上、风控、被禁言…）")]
    if nd:
        return [item("promise.next", G_OWN, "ok", f"下一件到点的事：{when_text(float(nd), now, inp.get('tz'))}", now=cnt,
                     why="到点让模型用这个对话的口吻写一句，插件发出去（群里 @ 那个人）")]
    return [item("promise.next", G_OWN, "ok", "现在没有要到点去做的事", now=cnt)]


def r_send_fail(inp):
    sf = {str(k): int(v or 0) for k, v in (inp.get("send_fail") or {}).items()}
    now = float(inp.get("now") or 0)
    paused = [x for x in inp.get("risk") or [] if float(x.get("until") or 0) > now]
    total = sum(sf.values())
    detail = " · ".join(f"{FAIL_TEXT.get(k, k)} {v} 次" for k, v in sorted(sf.items(), key=lambda kv: -kv[1]) if v)
    w, r = _P(inp, "tasks.risk_pause_min")
    if paused:
        until = max(float(x.get("until") or 0) for x in paused)
        return [item("promise.send_fail", G_OWN, "warn", "QQ 风控：主动发消息暂停着", now=f"暂停到 {_hm(inp, until)}" + (f"；今天发送失败：{detail}" if detail else ""),
                     why="到点的事不叫模型、不发，改到暂停结束再发（过了宽限记成没做成）", fix="等它到点恢复；确认号没事了，面板里能手动解除",
                     where=w, ref=r)]
    if sf.get("risk"):
        return [item("promise.send_fail", G_OWN, "warn", f"今天被 QQ 风控拦了 {sf['risk']} 次", now=detail,
                     why="10 分钟里被拦 2 次就整个号暂停主动发消息", fix="少发点；号被限制了就等它恢复", where=w, ref=r)]
    if total:
        return [item("promise.send_fail", G_OWN, "warn", f"今天发送失败 {total} 次", now=detail,
                     why="过一会儿还能发的越隔越久地再试（宽限内）；明确发不了的（不是好友、被禁言、他不在群里了）直接记成没做成",
                     fix="看面板「没做成的」里每件写的原因")]
    return [item("promise.send_fail", G_OWN, "ok", "今天没有发送失败")]


def r_persona(inp):
    sl = inp.get("speak_last")
    if not isinstance(sl, dict) or not sl:
        return [item("promise.persona", G_OWN, "ok", "到点那句：还没写过", why="到时候用这个对话正在用的人格和模型（带上最近几句聊天）")]
    pid, how = sl.get("persona"), str(sl.get("persona_how") or "")
    label = "不用人格（这个对话设了不要）" if pid == "[%None]" else (_clip(pid, 24) if pid else "没有人格")
    if "4.29" in how:
        how_txt = "按这个会话选的人格（会话管理 > 对话里的 /persona > 配置文件默认）"
    elif "4.30" in how:
        how_txt = "按这个会话生效的配置（会话覆盖优先）"
    elif "default_persona" in how:
        how_txt = "退回配置文件的默认人格"
    else:
        how_txt = "拿不到人格（这个 AstrBot 没有人格接口）"
    bits = []
    if sl.get("at"):
        bits.append(when_text(float(sl["at"]), float(inp.get("now") or 0), inp.get("tz")))
    if sl.get("model"):
        bits.append(f"模型「{_clip(sl.get('model'), 30)}」")
    bits.append(f"带了 {sl.get('history')} 句聊天" if sl.get("history") else "没带聊天记录")
    return [item("promise.persona", G_OWN, "ok", f"到点那句上次用的人格：{label}", now=" · ".join(bits), why=how_txt)]


# (编号, 分组, 叫什么, 函数)：出错的那一项按这里的编号 / 分组 / 名字变成 skip
RULES = (
    ("plugin.version", G_PLUGIN, "插件版本", r_version),
    ("astrbot.version", G_ASTR, "AstrBot 版本", r_astrbot),
    ("plugin.switch", G_PLUGIN, "总开关", r_switch),
    ("platform.qq", G_ASTR, "QQ 平台", r_platform),
    ("session.switch", G_PLUGIN, "会话开关", r_sessions),
    ("caps", G_CAPS, "能力探测", r_caps),
    ("model", G_MODEL, "模型", r_models),
    ("spend.extract", G_SPEND, "抽取的次数", r_spend_extract),
    ("spend.speak", G_SPEND, "到点那句的次数", r_spend_speak),
    ("store", G_STORE, "存档", r_store),
    ("tz", G_TZ, "时区", r_tz),
    ("astrbot.streaming", G_SET, "流式输出", r_streaming),
    ("astrbot.output", G_SET, "语音回复 / 文转图 / 合并转发", r_output),
    ("astrbot.cron_tools", G_SET, "AstrBot 的定时任务", r_cron),
    ("astrbot.mention", G_SET, "回复时 @ 发送人", r_mention),
    ("astrbot.admins", G_SET, "管理员 ID", r_admins),
    ("yield", G_YIELD, "让路", r_yields),
    ("promise.rejects", G_OWN, "最近没记上的", r_rejects),
    ("promise.next", G_OWN, "下一件到点的事", r_next),
    ("promise.send_fail", G_OWN, "最近发送失败", r_send_fail),
    ("promise.persona", G_OWN, "到点那句用的人格", r_persona),
)


def run_all(inp, rules=None):
    """跑全部（统一做法三.2 的结构）：一项出错（或者给的不像一项）→ 那一项变 skip「这一项查不了」，别的照出"""
    inp = inp if isinstance(inp, dict) else {}
    items = []
    for rid, group, title, fn in rules or RULES:
        try:
            got = fn(inp)
            got = [got] if isinstance(got, dict) else list(got or [])
            bad = [x for x in got if not valid(x)]
            if bad:
                raise ValueError(f"第 {got.index(bad[0]) + 1} 条字段不全")
            items.extend(got)
        except Exception as e:  # noqa: BLE001  一项查不了不连累别的
            items.append(item(rid, group, "skip", f"{title}：这一项查不了", now=f"查不了：{type(e).__name__}", why="只跳过这一项，别的照查"))
    return {
        "plugin": str(inp.get("plugin") or ""),
        "name": str(inp.get("name") or "鱼力max · 说到做到"),
        "version": "v" + str(inp.get("version") or "?").lstrip("v"),
        "astrbot": str(inp.get("astrbot") or ""),
        "at": int(float(inp.get("now") or 0)),
        "summary": summary(items),
        "items": items,
    }


def summary(items):
    out = {k: 0 for k in STATUSES}
    for x in items or []:
        if x.get("status") in out:
            out[x["status"]] += 1
    return out


def summary_text(sm):
    """「1 项错误、2 项警告、9 项正常」；没有问题 →「全部正常（12 项）」"""
    if not sm.get("error") and not sm.get("warn"):
        return f"全部正常（{sm.get('ok', 0)} 项）" + (f"、{sm['skip']} 项查不了" if sm.get("skip") else "")
    return "、".join(f"{sm[k]} 项{STATUS_TEXT[k]}" for k in STATUSES if sm.get(k))


def visible(res, scope=None, extra=()):
    """这个人在这儿看得到的：scope=None = 全部（私聊里的 AstrBot 管理员、面板）；group:群#xxxx = 全局的 + 这个群的"""
    items = [x for x in (res or {}).get("items") or [] if scope is None or x.get("scope", "global") in ("global", scope)]
    return items + [x for x in extra or () if valid(x)]


def _problems(items):
    return [x for x in items if x["status"] == "error"] + [x for x in items if x["status"] == "warn"]


def _fix_text(x):
    return " → ".join(s for s in (x.get("where"), x.get("fix")) if s)


def to_chat(res, scope=None, group=False, extra=()):
    """聊天里回的那段（统一做法三.3）：头一行汇总；错误在前、警告在后，群里最多 6 条（多的写「还有 N 条，去面板看」）、私聊最多 20 条；
    正常的、查不了的各一行；最后「只读，没改任何设置」。不靠 emoji"""
    res = res or {}
    items = visible(res, scope, extra)
    sm = summary(items)
    lines = [f"{res.get('name') or '鱼力max · 说到做到'} {res.get('version') or ''} 体检（AstrBot {res.get('astrbot') or '?'}）：{summary_text(sm)}"]
    probs = _problems(items)
    cap = CHAT_GROUP_MAX if group else CHAT_PRIVATE_MAX
    for i, x in enumerate(probs[:cap], 1):
        lines.append(f"【{STATUS_TEXT[x['status']]}】{i}." + ("" if x["title"].startswith("「") else " ") + x["title"])
        if x.get("why"):
            lines.append(f"  影响：{x['why']}")
        if _fix_text(x):
            lines.append(f"  改：{_fix_text(x)}")
    if len(probs) > cap:
        lines.append(f"还有 {len(probs) - cap} 条，去面板看")
    oks = [x for x in items if x["status"] == "ok"]
    if oks:
        lines.append("正常：" + "、".join(x["title"] for x in oks[:4]) + ("……" if len(oks) > 4 else "") + f"（共 {len(oks)} 项）")
    skips = [x for x in items if x["status"] == "skip"]
    if skips:
        lines.append("查不了：" + "、".join(x["title"] for x in skips[:3]) + ("……" if len(skips) > 3 else "")
                     + f"（共 {len(skips)} 项，这一版拿不到，不算问题）")
    lines.append("只读，没改任何设置。全部明细：面板「体检」页。")
    return "\n".join(lines)


def to_log(res):
    """日志那几行 → [(级别, 去重用的键 / None, 字)]：只出错误 / 警告（一条一行），最后一行汇总（键 None：每次都写）"""
    items = visible(res)
    out = []
    for x in _problems(items):
        text = f"体检【{STATUS_TEXT[x['status']]}】{x['title']}" + (f"（现在：{x['now']}）" if x.get("now") else "")
        text += (f"：{x['why']}" if x.get("why") else "") + (f" 改：{_fix_text(x)}" if _fix_text(x) else "")
        out.append((x["status"], (x["id"], x["status"], x["title"]), text))
    out.append(("info", None, f"体检：{summary_text(summary(items))}（发 /{CMD} 体检 看明细；只读，没改任何设置）"))
    return out


def head_line(res, scope=None, extra=()):
    """「/说到做到」第一行（只给有权看体检的人）：有问题 →「体检：1 项错误、2 项警告（发 /说到做到 体检 看）」；没有 →「体检：全部正常」"""
    sm = summary(visible(res, scope, extra))
    if sm.get("error") or sm.get("warn"):
        bits = [f"{sm[k]} 项{STATUS_TEXT[k]}" for k in ("error", "warn") if sm.get(k)]
        return f"体检：{'、'.join(bits)}（发 /{CMD} 体检 看）"
    return "体检：全部正常"


def here_item(where, why, schema=None):
    """这个群不归说到做到管（AstrBot 管理员在这个群里发体检时补一条，只给这个群看）"""
    return item("plugin.here", G_PLUGIN, "warn", f"{where} 不归说到做到管", now=why, why="这里不认它答应了什么、不挡它说话、到点的事也不记",
                fix="要管就把这个群加进去（留空 = 所有群都管）", where=pwhere(schema or {}, "basic.groups"), ref="plugin:basic.groups",
                scope=f"group:{where}")


def faq_rows(schema=None):
    """「哪里不对」给面板 / README：[{id, symptom, look, fix: [{ref, name, where, how}]}]（本插件的项写中文名，高级项带「先打开」）"""
    out = []
    for e in FAQ:
        fx = []
        for ref, how in e["fix"]:
            if ref.startswith("astrbot:"):
                key = ref.split(":", 1)[1]
                name = ASTR.get(key, key).rsplit("→", 1)[-1].strip().strip("「」")
                fx.append({"ref": ref, "name": name, "where": awhere(key), "how": how})
            else:
                fx.append({"ref": "plugin:" + ref, "name": conf_name(schema or {}, ref) or ref, "where": pwhere(schema or {}, ref), "how": how})
        out.append({"id": e["id"], "symptom": e["symptom"], "look": e["look"], "fix": fx})
    return out


def faq_refs():
    """「哪里不对」表里提到的所有配置项（单测拿去对）"""
    return [("plugin:" + r if not r.startswith("astrbot:") else r) for e in FAQ for r, _ in e["fix"]]


def _md_cell(s):
    """Markdown 表格的一格：不能有竖线、不能换行"""
    return str(s or "").replace("|", "／").replace("\r", " ").replace("\n", " ").strip()


def faq_fix_md(schema, f):
    """README「改哪项」里的一条（faq_rows 的 fix 一项）：本插件的写「本插件配置「中文名」」（高级项带「先打开「显示高级项」」），
    AstrBot 的写 WebUI 位置 + 键名；后面「→ 怎么改」"""
    ref = str(f.get("ref") or "")
    if ref.startswith("astrbot:"):
        target = str(f.get("where") or awhere(ref.split(":", 1)[1]))
    else:
        key = _key(ref)
        target = f"本插件配置「{f.get('name') or key}」" + (ADV_NOTE if advanced(schema or {}, key) else "")
    return f"{target} → {f.get('how') or ''}".rstrip(" →")


def faq_md(schema=None):
    """（11-27 文档阶段）README「常见问题」那张表 —— 跟面板「哪里不对」、体检是同一份（FAQ）：
    | 症状 | 先看什么 | 改哪项 |，第一行是 FAQ 的第一条（装了没反应），最后一行固定 FAQ_LAST（指向体检）。
    改了 FAQ 或配置的中文名，就把 README 里那张表换成这个函数的输出（tests/test_files.py 逐字对）"""
    out = ["| 症状 | 先看什么 | 改哪项 |", "|---|---|---|"]
    for r in faq_rows(schema):
        fixes = "；".join(faq_fix_md(schema, f) for f in r["fix"])
        out.append(f"| {_md_cell(r['symptom'])} | {_md_cell(r['look'])} | {_md_cell(fixes)} |")
    out.append("| " + " | ".join(_md_cell(x) for x in FAQ_LAST) + " |")
    return "\n".join(out)

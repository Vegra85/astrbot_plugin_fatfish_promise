# -*- coding: utf-8 -*-
"""体检（鱼力max 统一做法三，第 8 批 promise-13 / promise-15；v0.3.0 起照十.1 分四级）：告诉部署的人哪里会出问题、去哪改 ——
只读：不调模型、不改设置、不连外网。

纯函数（不依赖 AstrBot、不 import fishkit：好几个单测把 core 当顶层包导入）。输入在 main.py 里收好（_doctor_inputs），
这里每一项 = 一个函数（输入）→ 统一做法三.2 的 dict：
  {"id", "group", "status", "title", "now", "why", "fix", "where", "ref", "scope"}，要处理 / 建议的项能对上常见问题的另带
  "faq": {"q": README「常见问题」里那一条的症状（一字不差）, "a": 一两句怎么办}
  status（十.1）：error 要处理（功能不工作 / 会出错）/ warn 建议（能用，但会多花钱、会重复、会被别的盖住，而且是用户自己改出来的）/
    info 提示（AstrBot 的出厂设置、没另选便宜模型、已经交给 AstrBot、单独装看不出效果、AstrBot 太老缺接口……知道一下就行，
    不亮状态条）/ ok 正常 / skip 查不了（这一版拿不到）
  ref（统一做法十一.1 / 十一.2）：要改的那一项 —— plugin:分组.键（本插件配置）/ astrbot:键或地方（AstrBot 的设置、页面：timezone、
    session、logs、pip、update……）/ card:reload（本插件卡片上的按钮）/ panel:（本插件面板）/ peer:<插件目录名>/项名（别的插件）/
    outside:一句话（WebUI 外面）。where 那句话从 ref 推：交给 WHERE（main.py 导入时挂上 fishkit 1.3.0 的 where_text —— 9 个插件
    同一张核过的位置表；体检传这一版 AstrBot 的版本，只写这一版的点法；README 传 ""，两版不一样的两版都写）。
    面板的「去改」（go）也从 ref 推（main.py 的 doctor 接口出去前 fishkit.check_attach，不进缓存）。
  可选字段：refs（这一条提到的所有项，单测拿去对）、first（「新手先做」：全新安装最该做的 1～2 条提示，群里的体检多列的提示先挑它）、
    go_ref（ref 指着的项不能在面板改、又想让面板改另一项时）
  scope：global，或者 group:群#xxxx（群里发指令只给 global 和本群的：visible）
run_all：一项出错就变 skip「这一项查不了」，别的照出；结果里另带 peers（认得的同类插件 / 装了的，面板「同类插件」那一行）。
一句话状态、「/说到做到」第一行、聊天里的体检、开机日志：main.py 交给 fishkit 1.2.0 的 check_headline / check_status_line /
  check_chat / check_log（9 个插件同一套写法），这里不再自己拼。
常见问题（FAQ：症状 → 先看什么 → 改哪项）跟 README「常见问题」同一份数据（faq_md 拼成 README 那张表），体检里每一项下面带的
  那一条（faq_for）也是它；同类插件表在 core/yields.py。
输入里的字都是打过码的（群# / 人# 编号、名字只留第一个字、配置文件名截短）：这里不碰原号。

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
  tasks / send_fail / risk / speak_last   到点的事的数、今天发送失败按种类、风控暂停、提醒那句上次用的模型 / 人格
  sessions            到点的事所在的会话 [{where, scene, ok_send, ok_llm, why}]（拿不到 = None）
"""

import re

from . import yields as yd
from .clock import fmt, when_text

STATUSES = ("error", "warn", "info", "ok", "skip")  # 跟 fishkit.CHECK_LEVELS 一样（十.1）
STATUS_TEXT = {"error": "要处理", "warn": "建议", "info": "提示", "ok": "正常", "skip": "查不了"}
KEYS = ("id", "group", "status", "title", "now", "why", "fix", "where", "ref", "scope")
ADV_NOTE = "（先打开这一组的「显示高级项」）"
SECTION_KEY = "show_section"  # 「还要调别的」下拉框（统一做法十.3）：整组都是细项的分组挂它
TESTED = ("4.29.4", "4.30.0-beta.2", "4.30.0b2")  # 测过的 AstrBot（4.30 的测试版两种写法：astrbot/__init__.py 给的、PyPI 上的）
STORE_WHERE = ("AstrBot 的 data 目录下 plugin_data/astrbot_plugin_fatfish_promise/promise.json"
               "（桌面版在用户目录的 .astrbot/data 里，Docker 在容器里）")
CMD = "说到做到"
# 去哪改（统一做法十一.1）：fishkit 1.3.0 的位置表（两版 WebUI 上真有的叫法；v0.3.0 起本插件不再自己抄一份 AstrBot 的位置表）。
# core 不 import fishkit：main.py 导入时挂上
#   chk.WHERE = lambda ref, schema=None, astrbot="": fk.where_text(ref, schema=schema, plugin=PLUGIN_NAME, name=DISPLAY_NAME, astrbot=astrbot)
# 只读 core 的单测（体检、生成 README 那张表）照样载 fishkit 再挂上；没挂（极少数单测）→ where_of 退回只写名字
WHERE = None
RELOAD = "card:reload"  # 重载插件：插件卡片底部的刷新图标
LOGS = "astrbot:logs"  # WebUI 左侧「数据与日志」→「日志」
UPDATE = "astrbot:update"  # 升级 AstrBot：右上角「⋮ 选项」→「更新 AstrBot」
# 跟北京时间一样的时区名：机器上没装时区数据、认不出时按北京时间算，结果一样 → 只提示一句（跟群管说了算同一个名单）
SAME_AS_BEIJING = ("asia/shanghai", "asia/chongqing", "asia/chungking", "asia/harbin", "prc", "asia/hong_kong", "asia/macau",
                   "asia/taipei", "asia/singapore")

G_PLUGIN, G_ASTR, G_CAPS, G_MODEL, G_SPEND = "插件", "AstrBot", "能力", "模型", "花费"
G_STORE, G_TZ, G_SET, G_YIELD, G_OWN = "存档", "时区", "AstrBot 设置", "同类插件", "说到做到"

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
    ("skip", "noted"): "noted",
    ("yield", "future_task"): "future_task",
}
# 类 → (说法, 级别, 怎么回事, 怎么办, 改哪几项（ref 的元组，第一个是面板「去改」那一项；没有 = ()）)。
# check = 别的核对没通过（抄的话对不上、编号不是他的、不知道给谁…）。
# 级别（十.1）：认的模型出了毛病（超时、看不懂）= 建议；照设定在走的（满了、今天的次数用完了）、已经交给 AstrBot 的、面板设了先别认的 = 提示；
# 正常现象（时间说不清、核对没通过……）= 正常。（排查表说到做到 5 / 6 / 8：满了、次数到了、太慢都牵涉两项，两项都给）
REJECTS = {
    "full": ("已满", "info", "他同时挂着的件数、或者今天新加的件数到上限了：再答应的记不上（下一轮告诉模型「没记上：满了」）",
             "嫌少就调大（AstrBot 管理员本来就不限）", ("plugin:tasks.max_pending", "plugin:tasks.max_daily")),
    "quota": ("次数到了", "info", "认它答应了什么今天的次数用完了、每个对话每小时的次数到了、上限填了 0、或者连续失败先停着：筛中的这句没去认",
              "嫌少就调大每天 / 每小时的次数；连续失败的先看认它答应了什么用的模型是不是挂了",
              ("plugin:extract.daily_max", "plugin:extract.per_conv_hour")),
    "timeout": ("认得太慢", "warn", "认它答应了什么用的模型太慢，等不及就当没认出来：这句不记",
                "换个快的、不开思考的模型，或者把等待的秒数调大", ("plugin:extract.provider_id", "plugin:extract.timeout_sec")),
    "unparsable": ("回答看不懂", "warn", "认它答应了什么用的模型回的不是要的格式（带着原回答再问了一次也不行）：这句不记",
                   "换个听话、不开思考的模型", ("plugin:extract.provider_id",)),
    "time": ("时间没看懂", "ok", "它说的时间说不清楚（「等会」「过两天」）、已经过了、或者太远：不记，下一轮告诉模型「没记上」",
             "一般不用改（说不清楚就不记）：让它说具体的时间（「明早 8 点」「10 分钟后」）", ()),
    "every": ("间隔太短", "ok", "「每隔多久」比最短间隔还短（群里一律至少 60 分钟）：不记，下一轮告诉模型", "嫌最短间隔太严就调小（最少 15）",
              ("plugin:tasks.min_interval_min",)),
    "check": ("核对没通过", "ok", "模型抄的话在机器人的原话里找不到、编号不是他的、或者不知道给谁：不记（插件不直接相信模型）",
              "一般不用改；常出现就换个更听话的模型", ("plugin:extract.provider_id",)),
    "ai": ("对方是别家 AI", "ok", "认 AI 认出来的别人家的 AI：跟它约的事不进表（连认的钱都不花）",
           "认错了就在认 AI 的面板（WebUI 左侧「扩展功能」→「认 AI面板」）里把他改成真人", ()),
    # （11-27 复查 13）4.30 的追加输入把别人的话并进了正在跑的那一轮：它答应的分不清是谁的
    "mixed": ("混进了别人的话", "ok", "AstrBot 4.30 会把同一个会话里别人找它的话并进正在回的那一轮：这一轮它答应的到点的事 / 没说时间的事"
              "分不清是答应谁的，不记（它说自己要去睡 / 少说照记）", "让他再说一遍（等它回完这一句再找它）", ()),
    # （v0.3.0，统一做法十一.4）面板「这一阵」设了这里先别认答应的事（比如群里在玩角色扮演）：到点自己恢复
    "noted": ("面板设了先别认", "info", "面板「这一阵」设了这里先别认答应的事：这段时间它答应的到点的事 / 没说时间的事不记、也不花钱去认"
              "（它说要去睡 / 少说照记）", "到点自己恢复；要早点恢复就在面板「这一阵」里点「撤销」", ("panel:",)),
    # （v0.3.0，Mario 定的）这一轮模型用 AstrBot 自带的定时任务定了提醒：这一轮整个交给 AstrBot（不记、不调模型认）
    "future_task": ("交给了 AstrBot 的定时任务", "info", "模型这一轮用 AstrBot 自带的定时任务定了提醒：这一轮这里不记，到点由 AstrBot 提醒"
                    "（同一轮嘴上另外答应的事也不记）", "想两边都记就关掉这一项（会提醒两次）", ("plugin:tasks.yield_to_future_task",)),
}
REJECT_ORDER = ("timeout", "unparsable", "full", "quota", "future_task", "noted", "time", "every", "check", "mixed", "ai")
# 「/说到做到」给本人看的那一行：原因写细一点（cat → 一句人话）
CAT_TEXT = {
    "when": "时间没看懂", "past": "时间已经过了", "far": "时间太远了", "every": "间隔太短",
    "full": "已满：同时挂着的件数到上限了", "daily": "已满：今天新加的件数到上限了",
    "timeout": "认得太慢（超时）", "unparsable": "认的时候模型回的看不懂",
    "quota": "今天认的次数到了", "trip": "认的模型连续失败，先停一会儿", "off": "认它答应了什么的次数填了 0", "error": "账本出错",
    "quote": "核对没通过：原话里找不到", "id": "核对没通过：编号对不上", "who": "核对没通过：不知道给谁", "check": "核对没通过",
    "ai": "对方是别家 AI", "future_task": "这一轮交给了 AstrBot 的定时任务（到点由它提醒）",
    "mixed": "那一轮混进了别人的话（分不清答应的是谁）", "noted": "面板设了这里先别认答应的事（到点自己恢复）",
}
FAIL_TEXT = {"risk": "QQ 风控", "offline": "QQ 没连上", "not_friend": "不是好友", "muted": "被禁言", "not_in_group": "机器人不在群里",
             "refused": "QQ 拒收", "no_reply": "QQ 没回应", "left": "他不在群里了", "error": "发送出错"}

# ───────── 常见问题：症状 → 先看什么 → 改哪项（README「常见问题」用同一份；单测对：改的项都是真的配置中文名）─────────
# （11-27 文档阶段）第一行固定「装了没反应」（统一做法六.1）；README 那张表是 faq_md() 拼的，最后再加一行固定的 FAQ_LAST（指向体检）。
# 改了这里要重新生成 README 的「常见问题」（tests/test_files.py 对）。a：体检里有问题的那一项下面跟的一两句怎么办（v0.3.0，十.1）
FAQ = (
    {"id": "no_effect", "symptom": "装了没反应 / 有的群、私聊里不管",
     "look": "/说到做到 体检 里总开关、QQ 平台、会话开关那几条；AstrBot 管理员在那个群里发 /说到做到，会说这里归不归它管、为什么",
     "fix": (("basic.enabled", "确认开着"),
             ("basic.groups", "填了群号的：确认这个群在里面（留空 = 所有群）"),
             ("basic.private", "私聊也要管就打开")),
     "a": "先看总开关开没开、QQ 连上没有、这个群在不在「只在这些群管」里，按体检说的改。"},
    {"id": "not_recorded", "symptom": "机器人说了「明天提醒你」，表里没有",
     "look": "/说到做到 体检 里「最近没记上」那几条；他本人发 /说到做到 看「最近没记上的」；面板「最近没记上的」（按原因分好，每类写着怎么办）",
     "fix": (("extract.provider_id", "选个便宜、快、不开思考的：认得太慢、回答看不懂多半是它"),
             ("extract.daily_max", "今天的次数到了就调大"),
             ("tasks.max_pending", "他挂满了就调大"),
             ("tasks.yield_to_future_task", "这一轮模型用了 AstrBot 的定时任务，这里就不记；想两边都记：关掉（会提醒两次）"),
             ("astrbot:provider_settings.streaming_response", "开着就关掉：流式时发送前那一步拿不到全文")),
     "a": "看面板「最近没记上的」里写的原因：多半是认的模型太慢、看不懂，或者这一轮交给了 AstrBot 的定时任务。"},
    {"id": "not_fired", "symptom": "到点没提醒 / 提醒晚了",
     "look": "面板「做过的 / 没做成的」里每件写着原因；体检「QQ 平台」「今天发送失败」「会话开关」那几条",
     "fix": (("tasks.enable", "确认开着"),
             ("tasks.grace_min", "QQ 常掉线、机器人常重启：调大（宽限内会补发）"),
             ("tasks.risk_pause_min", "被 QQ 风控暂停着：等它到点恢复，或者面板里手动解除"),
             ("tasks.fallback", "模型叫不通时发系统提示：确认开着")),
     "a": "看 QQ 连没连上、是不是被风控暂停着、这个会话里有没有关掉本插件；面板「没做成的」里每件写着原因。"},
    {"id": "twice", "symptom": "同一件事提醒了两次",
     "look": "体检里「装了……」那几条：装没装别的提醒插件；体检「AstrBot 的定时任务」那一条。上一轮这里记了、这一轮模型又用 AstrBot 的定时任务"
             "定了一次的，还会各提醒一次：在面板或「/说到做到 取消」取消这边那件",
     "fix": (("tasks.yield_to_future_task", "确认开着：这一轮模型用 AstrBot 的定时任务定了提醒，这里就不记"),
             ("astrbot:provider_settings.proactive_capability.add_cron_tools", "只要提醒、不用它到点去查东西：关掉更省")),
     "a": "这一项开着时，模型这一轮用了 AstrBot 的定时任务，这里就不记；装了别的提醒插件的，只留一边。"},
    {"id": "still_talking", "symptom": "说了去睡还在回",
     "look": "面板「说了去睡 / 少说的」；群主 / 群管理员发 /说到做到 全部 看这个群的",
     "fix": (("hold.enable", "确认开着"),
             ("hold.instant", "确认开着：句尾说了「我去睡了」马上就算"),
             ("wake.mode", "想谁找都不回就选「谁找都不回」（默认「有人找就醒」：有人 @ 它照常回）"),
             ("wake.soft_awake_min", "被叫醒以后醒着的这几分钟照常回、有人找就往后延：嫌长就调小（填 0 = 叫醒一次就整段结束）"),
             ("hold.block_others_proactive", "别的插件替它主动开口也要挡：确认开着"),
             ("astrbot:provider_settings.streaming_response", "开着就关掉：流式时它刚说了要走、还在路上的那条拦不住")),
     "a": "默认「有人找就醒」：有人 @ 它会醒一会儿照常回；别的插件直接发的消息、开着流式输出时在路上的那条拦不住。"},
    {"id": "cant_wake", "symptom": "叫不醒 / 睡太久",
     "look": "群主 / 群管理员发 /说到做到 全部 看还有多久；面板「说了去睡 / 少说的」里每条都有「叫醒」",
     "fix": (("wake.mode", "选「有人找就醒」（默认）"),
             ("wake.admin_ats", "「谁找都不回」档：调小（管理员 @ 几次就醒）"),
             ("hold.wake_hour", "夜里说的「我去睡了」睡到这个点：想让它早点回来就调早"),
             ("hold.stated_max_min", "它说「我睡三天」也只按这么久算：嫌久就调小")),
     "a": "群主 / 群管理员发 /说到做到 叫醒，或者面板「说了去睡 / 少说的」里点「叫醒」；「谁找都不回」档要 AstrBot 管理员在「管理员 ID」里。"},
    {"id": "cost", "symptom": "花钱太快",
     "look": "体检「认它答应了什么：今天 次数 / 上限」「提醒时说的那句话：今天 次数 / 上限」；面板「花了多少（细账）」",
     "fix": (("extract.provider_id", "选个便宜的"),
             ("extract.daily_max", "调小"),
             ("extract.per_conv_hour", "调小"),
             ("tasks.speak_provider_id", "选个便宜的：留空用的是这个对话正在用的模型（人格照旧）"),
             ("tasks.speak_daily_max", "调小：到上限改发系统提示")),
     "a": "给认它答应了什么、提醒时说的那句话各选一个便宜的模型，嫌多就把每天的上限调小。"},
    {"id": "time_off", "symptom": "时间算错了（差几个小时）",
     "look": "体检「时区」",
     "fix": (("basic.tz", "留空 = 跟 AstrBot（老版本里留空是跟服务器）；不对就填你的时区，比如 Asia/Shanghai；要跟服务器填 local"),
             ("astrbot:timezone", "AstrBot 自己的时区")),
     "a": "本插件的时区留空 = 跟 AstrBot 的时区；两边对不上时，按体检「时区」那一条改。"},
    {"id": "voice", "symptom": "提醒时说的那句话口吻不对，或者发的是「（系统提示）到点了…」",
     "look": "体检「提醒时说的那句话上次用的人格」「提醒时说的那句话：今天 次数 / 上限」（到上限、模型叫不通就改发系统提示）；"
             "AstrBot 管理员私聊发 /说到做到 试 <编号> 预览",
     "fix": (("tasks.speak_provider_id", "留空 = 这个对话正在用的模型（人格一直是这个对话用的那个）"),
             ("tasks.speak_daily_max", "到上限就改发系统提示：嫌少就调大"),
             ("tasks.fallback", "不想要系统提示就关掉（算没发出去，宽限内再试）"),
             ("astrbot:agent_runner.config.persona.persona_id", "口吻跟着这个对话的人格走：没单独给会话设人格的用这里的默认人格"
              "（人格的内容在 WebUI 左侧「人格设定」里改）")),
     "a": "模型叫不通、今天的次数用完了会改发系统提示；看那个模型能不能用，嫌少就调大每天的上限。口吻跟着这个对话的人格走。"},
)
# README「常见问题」最后一行（固定，不是 FAQ 的一条：它本来就是「先发体检」）
FAQ_LAST = ("上面都不是", "发 /说到做到 体检（只读，不改任何设置）：大多数情况它会直接指出是哪一条",
            "按体检说的改；还不行就把体检结果（已经打码）贴到「反馈」")
# 体检哪一项（id，或者「前缀.」）对上哪条常见问题：只给要处理 / 建议配（十.1）；同类插件那几项按类另算（_yield_faq）
FAQ_OF = (
    ("plugin.switch", "no_effect"), ("platform.qq", "no_effect"), ("plugin.here", "no_effect"),
    ("session.", "not_fired"), ("promise.next", "not_fired"), ("promise.send_fail", "not_fired"),
    ("model.none", "not_recorded"), ("model.extract", "not_recorded"), ("spend.extract", "not_recorded"),
    ("promise.rejects.", "not_recorded"),
    ("model.speak", "voice"), ("spend.speak", "voice"),
    ("tz", "time_off"),
    ("astrbot.streaming", "still_talking"), ("astrbot.cron_tools", "twice"), ("astrbot.admins", "cant_wake"),
)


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
    """新手默认看不到（挂在「显示高级项」下面、整组挂在「还要调别的」下面，或者只在别的档位才显示）→ True"""
    grp, it = conf_node(schema, ref)
    if grp is None or it is None:
        return False
    return not (_shown(schema, grp) and _shown(grp.get("items") or {}, it))


def section_label(schema, val):
    """「还要调别的」下拉框里这一块叫什么（labels 里对应的那个）；没有 → 分组的中文名"""
    ss = schema.get(SECTION_KEY) if isinstance(schema, dict) else None
    opts, labels = list((ss or {}).get("options") or []), list((ss or {}).get("labels") or [])
    if val in opts and opts.index(val) < len(labels):
        return str(labels[opts.index(val)])
    return str((schema.get(val) or {}).get("description") or val).split("（", 1)[0]


def _cond_note(grp, it):
    """组里这一项要先做什么才看得到：挂「显示高级项」→ ADV_NOTE；挂同组别的项（「硬睡」才用的）→「（先把「…」选成「…」）」"""
    cond = it.get("condition") or {}
    if cond.get("show_advanced") is True:
        return ADV_NOTE
    items = grp.get("items") or {}
    for k, v in cond.items():
        other = items.get(k) if isinstance(items.get(k), dict) else {}
        opts, labels = list(other.get("options") or []), list(other.get("labels") or [])
        label = labels[opts.index(v)] if v in opts and opts.index(v) < len(labels) else str(v)
        return f"（先把「{other.get('description') or k}」选成「{label}」）"
    return ""


def where_of(ref, schema=None, astrbot=""):
    """ref → 去哪改那一句（统一做法十一.1）：交给 WHERE（fishkit 1.3.0 的 where_text：plugin:组.键 →「插件卡片上的齿轮 →「组」→「中文名」
    （先打开这一组的「显示高级项」）」；astrbot:键 →「配置文件 → AI → 通用设置 → 消息处理 →「流式输出」」这种两版 WebUI 上真有的点法，
    astrbot 给了版本就只写那一版的）。没挂 WHERE（只有不经过 main.py、也没自己挂的单测）→ 退回只写名字"""
    if callable(WHERE):
        return WHERE(ref, schema, astrbot)
    kind, _, key = str(ref or "").partition(":")
    if kind == "plugin":
        grp, it = conf_node(schema or {}, key)
        if it is None:
            return f"插件卡片上的齿轮 →「{key}」"
        note = _cond_note(grp, it) if not _shown(grp.get("items") or {}, it) else ""
        return f"插件卡片上的齿轮 →「{it.get('description') or key}」{note}"
    return key


def where_many(refs, schema=None, astrbot=""):
    """几项一起：「A；B」（每项一句完整的去哪改）"""
    return "；".join(w for w in (where_of(r, schema, astrbot) for r in refs if r) if w)


def pwhere(schema, ref):
    """本插件的配置项（「分组.键」或者「plugin:分组.键」）→ 去哪改那一句（fishkit 的 plugin_where：卡片上的齿轮 → 组 → 项，
    整组挂「还要调别的」的写「「还要调别的」选「X」」，组里的细项带「（先打开这一组的「显示高级项」）」）"""
    return where_of("plugin:" + _key(ref), schema)


def awhere(key, astrbot=""):
    """AstrBot 自带的设置 / 页面 → 去哪改那一句（fishkit 的 astr_where；astrbot = 版本，"" = 不知道哪版：两版不一样的两版都写）"""
    return where_of("astrbot:" + str(key or ""), None, astrbot)


def _ver(inp):
    """体检传这一版 AstrBot 的版本：where 只写这一版的点法（读不到 → ""：两版都写）"""
    return str((inp or {}).get("astrbot") or "")


def W(inp, ref):
    """规则里用：ref → 这一版 AstrBot 的去哪改"""
    return where_of(ref, (inp or {}).get("schema") or {}, _ver(inp))


def _P(inp, key):
    return W(inp, "plugin:" + key), "plugin:" + key


def _A(inp, key):
    return W(inp, "astrbot:" + key), "astrbot:" + key


# ───────── 一项 ─────────
def item(id_, group, status, title, now="", why="", fix="", where="", ref="", scope="global", short="", refs=None, first=False,
         go_ref=""):
    """一项体检。short：一句话状态里「→」后面那截（不给就用 fix 的第一句，fishkit.check_headline 取）；
    refs：这一条提到的所有项（第一个一般就是 ref）；first：「新手先做」（群里的体检多列的提示先挑它，面板标一下）；
    go_ref：面板「去改」用这一项（ref 指着的项不能在面板改时）"""
    d = {"id": str(id_), "group": str(group), "status": status, "title": str(title), "now": str(now or ""), "why": str(why or ""),
         "fix": str(fix or ""), "where": str(where or ""), "ref": str(ref or ""), "scope": str(scope or "global")}
    if short:
        d["short"] = str(short)
    if refs:
        d["refs"] = [str(r) for r in refs if r]
    if first:
        d["first"] = True
    if go_ref:
        d["go_ref"] = str(go_ref)
    return d


def valid(x):
    """字段齐、status 只有五种、scope 是 global 或者 group:…"""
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


# ───────── 各项规则（三.4 通用 10 类、三.5 AstrBot 设置、三.6 说到做到自己的；v0.3.0 照十.1 重新分级）─────────
def r_version(inp):
    v = str(inp.get("version") or "?")
    return [item("plugin.version", G_PLUGIN, "ok", f"插件 v{v}", now=f"v{v}", why="体检只读：不调模型、不改任何设置")]


def r_astrbot(inp):
    v = str(inp.get("astrbot") or "").strip()
    if not v:
        return [item("astrbot.version", G_ASTR, "skip", "AstrBot 版本", now="拿不到版本号")]
    if v in TESTED:
        return [item("astrbot.version", G_ASTR, "ok", f"AstrBot {v}：测过", now=v, why="测过 4.29.4 和 4.30.0b2")]
    # 没测过的版本只提示（十.1：用户装的是哪版 AstrBot 不是他配错了；4.30 正式版一出来新装的人都会是这样）
    if re.match(r"^4\.29\.[0-3](?![0-9])", v):
        return [item("astrbot.version", G_ASTR, "info", f"AstrBot {v}：没测过", now=v,
                     why="4.29.0～4.29.3 没有决策模型（说到做到不用它，这一处不受影响）；别的按 4.29.4 那一路走，多半能用",
                     fix="升级到 4.29.4 或更新", where=W(inp, UPDATE), ref=UPDATE)]
    return [item("astrbot.version", G_ASTR, "info", f"AstrBot {v}：没测过", now=v,
                 why="测过的是 4.29.4 和 4.30.0b2：用到的新接口都先探测、拿不到就退回老做法，多半能用；有问题先看下面几项",
                 fix="有问题就换回测过的版本")]


def r_switch(inp):
    on, tasks, hold = (bool(_c(inp, k, True)) for k in ("basic.enabled", "tasks.enable", "hold.enable"))
    groups = _c(inp, "basic.groups", []) or []
    now = (f"到点的事{'开' if tasks else '关'} · 说了去睡就真做到{'开' if hold else '关'} · " + (f"只在 {len(groups)} 个群" if groups else "所有群")
           + f" · 私聊{'管' if _c(inp, 'basic.private', True) else '不管'}")
    if not on:
        w, r = _P(inp, "basic.enabled")
        return [item("plugin.switch", G_PLUGIN, "warn", "「开启 鱼力max · 说到做到」关着", now="关",
                     why="整个插件不做事：不认、不记、到点不发、说了去睡也不管（表里已经记着的留着）", fix="要用就打开", where=w, ref=r)]
    if not tasks and not hold:
        w, r = _P(inp, "tasks.enable")
        return [item("plugin.switch", G_PLUGIN, "warn", "到点的事和「说了去睡就真做到」都关着", now=now, why="插件开着，但什么都不做",
                     fix="打开其中一块（另一块是「开启「说了去睡就真做到」」）", where=where_many(
                         (r, "plugin:hold.enable"), inp.get("schema") or {}, _ver(inp)), ref=r, refs=(r, "plugin:hold.enable"))]
    return [item("plugin.switch", G_PLUGIN, "ok", "总开关开着", now=now)]


NAPCAT = "outside:NapCat 自己的网页 → 网络配置（反向 WebSocket 的地址和端口）"


def r_platform(inp):
    if inp.get("booting"):
        return [item("platform.qq", G_ASTR, "skip", "QQ 平台", now="AstrBot 还在启动：平台还没加载", why="平台加载好以后会再查一遍")]
    pl = inp.get("platforms")
    if pl is None:
        return [item("platform.qq", G_ASTR, "skip", "QQ 平台", now="拿不到平台列表")]
    qq = [p for p in pl if str(p.get("name")) == "aiocqhttp"]
    w, r = _A(inp, "platforms")
    if not qq:
        names = "、".join(sorted({str(p.get("name") or "?") for p in pl})) or "一个都没有"
        return [item("platform.qq", G_ASTR, "error", "没有 QQ（aiocqhttp）平台", now=f"现在的平台：{names}",
                     why="说到做到只支持 QQ（aiocqhttp）：别的平台上认不出群身份，到点的事也发不出去",
                     fix="加一个 aiocqhttp（OneBot v11）机器人，接上 NapCat", where=w, ref=r)]
    up = [p for p in qq if p.get("connected") is True]
    unk = [p for p in qq if p.get("connected") is None]
    if not up and not unk:
        return [item("platform.qq", G_ASTR, "warn", "QQ 还没连上", now=f"{len(qq)} 个 QQ 平台都没连上",
                     why="到点的事等连上再发（宽限内会补，过了宽限记成没做成）",
                     fix="看 NapCat 开着没有、反向 WebSocket 的地址和端口对不对", where=W(inp, NAPCAT) + "；" + w, ref=r, refs=(r, NAPCAT))]
    return [item("platform.qq", G_ASTR, "ok", "QQ 已连上" if up else "QQ 平台在",
                 now=f"{len(up)}/{len(qq)} 个 QQ 平台连着" if up else "看不出连没连上（到点那一下会再看）")]


def r_sessions(inp):
    ss = inp.get("sessions")
    if ss is None:
        return [item("session.switch", G_PLUGIN, "skip", "会话开关", now="这一版读不到会话开关")]
    if not ss:
        return [item("session.switch", G_PLUGIN, "ok", "会话开关：现在没有要到点去发的事", why="有了再查（到点那一下也会先查）")]
    fb = bool(_c(inp, "tasks.fallback", True))
    out, priv = [], []

    def ref_of(s):
        """这个会话是哪一样关了：插件被关 → 会话规则里「禁用的插件」；会话停用 → 会话规则；AI 关了 → 会话规则里的 AI 开关"""
        if not s.get("ok_send"):
            return "astrbot:session.plugins" if "插件" in str(s.get("why") or "") else "astrbot:session"
        return "astrbot:session.llm"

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
            why = "提醒时说的那句话不叫模型写，" + ("改发系统提示" if fb else "系统提示也关着 → 算没发出去")
        r = ref_of(s)
        out.append(item(f"session.{len(out) + 1}", G_PLUGIN, "warn", title, now=s.get("why") or "", why=why,
                        fix="要它发：把这个会话里关掉的（本插件 / 整个会话 / AI 回复）打开（会话规则里列的是原号：面板「接下来要提醒的」"
                            "开「显示完整号码」能对上是哪个群）", where=W(inp, r), ref=r, scope=f"group:{s.get('where')}"))
    if priv:
        # 这一条是全局的（群里的体检也看得到）：只写个数、不写是谁；是哪几个在面板「接下来要提醒的」里私聊那几件（开「显示完整号码」看原号）
        r = ref_of(priv[0])
        out.append(item("session.private", G_PLUGIN, "warn", f"有 {len(priv)} 个私聊会话里发不了 / 关了 AI",
                        why="这些私聊里到点的事发不出去，或者不叫模型写（改发系统提示）",
                        fix="面板「接下来要提醒的」里私聊的那几件就是（开「显示完整号码」看是谁），把那几个私聊里关掉的打开",
                        where=W(inp, r), ref=r))
    if not out:
        out.append(item("session.switch", G_PLUGIN, "ok", f"会话开关：到点的事所在的 {len(ss)} 个会话都能发"))
    return out


def r_caps(inp):
    caps = inp.get("caps") or {}
    out = []
    if inp.get("textpart"):
        out.append(item("caps.inject", G_CAPS, "ok", "答应过他的事只告诉模型这一轮", now="不进聊天记录、不改系统提示"))
    else:
        # AstrBot 版本太老才会这样：不是用户改出来的 → 提示（十.1）
        out.append(item("caps.inject", G_CAPS, "info", "这个 AstrBot 不能把答应过的事告诉模型", now="这一版 AstrBot 没有「本轮临时段」",
                        why="这一轮不加状态：模型不知道它答应过什么、刚睡醒（到点的事、说了去睡照样做到）", fix="升级 AstrBot（4.29 起都有）",
                        where=W(inp, UPDATE), ref=UPDATE))
    if inp.get("web"):
        out.append(item("caps.web", G_CAPS, "ok", "面板能用", now=W(inp, "panel:")))
    else:
        out.append(item("caps.web", G_CAPS, "info", "这个 AstrBot 上面板用不了", now="这一版 AstrBot 没有插件页面的接口",
                        why="看不到面板（指令照常能用）", fix="升级 AstrBot", where=W(inp, UPDATE), ref=UPDATE))
    mode = str(caps.get("steering") or "unknown")
    tail = "到点提醒不走流水线（直接让模型写一句、插件发出去），不受追加输入影响"
    if mode == "any_sender":
        title = "正在回时插进来的话：4.30 同一个会话谁的都可能并进去"
        # （11-27 复查 13 / 15）挡下的那条另设 agent_stop_requested：自带的主动回复、别的插件 request_llm 那条路也不被并进去；
        # 没挡的别人的话照样会被并进来 —— 那一轮只认会话级的「说了去睡」
        why = ("说了去睡以后，消息一进来就挡（排在 AstrBot 自带的主动回复前面，挡下的那条另设 agent_stop_requested，不会被并进正在回的那一轮）；"
               "没挡的别人的话照样会被并进来 —— 那一轮只认它说自己要去睡 / 少说 / 不发表情包，到点的事、答应、不理某人不记"
               "（「最近没记上」里写着）；" + tail)
    elif mode == "same_sender":
        title = "正在回时插进来的话：4.29.4 只并同一个人的"
        why = "说了去睡以后，消息一进来就挡，「要叫模型之前」那道闸也留着；" + tail
    else:
        title, why = "正在回时插进来的话：认不出这一版的规则", "一进来照样先挡（两种规则都挡得住）；" + tail
    out.append(item("caps.steering", G_CAPS, "ok", title, now=mode, why=why))
    if caps.get("run_end_reason"):
        out.append(item("caps.errors", G_CAPS, "ok", "认得出模型报错（4.30）", now="认事件上的报错码",
                        why="报错不当成它说的话：认事件上的报错码、人格自定义的报错文案、AstrBot 的报错开头（「LLM 响应错误」这类）"))
    else:
        out.append(item("caps.errors", G_CAPS, "ok", "认得出模型报错（4.29.4）", now="报错开头 + 人格的报错文案",
                        why="认人格自定义的报错文案和 AstrBot 的报错开头（「LLM 响应错误」这类）：不当成它说的话、不从里面认答应了什么"))
    if caps.get("agent_service"):
        out.append(item("caps.session", G_CAPS, "ok", "会话开关：4.30 读「管理会话配置映射」",
                        why="按会话生效的配置看「禁用的插件」、黑名单（id_blacklist）、AI 开关：到点那一下都先查"))
    else:
        out.append(item("caps.session", G_CAPS, "ok", "会话开关：4.29.4 读「自定义规则」",
                        why="看「自定义规则」里存的开关（这一版会话里关了本插件，钩子照样来：开头都先问一声）；到点那一下也先查"))
    return out


def r_models(inp):
    ms = inp.get("models") or {}
    boot = bool(inp.get("booting"))
    out = []
    chat = ms.get("chat") if isinstance(ms.get("chat"), dict) else None
    if ms.get("count") == 0 and not boot:
        w0, r0 = _A(inp, "providers")
        out.append(item("model.none", G_MODEL, "error", "AstrBot 没有可用的模型",
                        why="认它答应了什么、提醒时说的那句话都叫不了模型：它说的话都认不出，到点改发系统提示",
                        fix="先在 AstrBot 里加一个模型提供商", where=w0, ref=r0))
    ex = ms.get("extract") or {}
    pid = str(ex.get("configured") or "").strip()
    w, r = _P(inp, "extract.provider_id")
    if pid:
        if boot:
            out.append(item("model.extract", G_MODEL, "skip", "认它答应了什么用的模型", now=f"「{_clip(pid)}」", why="AstrBot 还在启动：模型还没加载"))
        elif ex.get("exists") is False:
            out.append(item("model.extract", G_MODEL, "error", "认它答应了什么：填的模型找不到", now=f"「{_clip(pid)}」不在模型列表里",
                            why="一次也调不成：它说的话都认不出（连续失败 5 次先停 10 分钟）", fix="重新选一个；清空 = 用对话模型",
                            where=w, ref=r))
        elif thinking_like(pid, ex.get("model")):
            out.append(item("model.extract", G_MODEL, "warn", "认它答应了什么：选的模型像思考模型", now=_mname(ex),
                            why="慢、贵：认一次可能要等十几秒，按思考的 token 收钱", fix="换个不开思考的便宜模型", where=w, ref=r))
        else:
            out.append(item("model.extract", G_MODEL, "ok", "认它答应了什么：已选模型", now=_mname(ex)))
    else:
        # 没另选便宜模型、退到对话模型：提示（十.1），不亮状态条；这一路没改过的每日上限本来就按更低的 100 算。
        # 全新安装最该做的一件（十一.2 的「新手先做」：群里的体检也列出来）
        think = chat is not None and thinking_like(chat.get("id"), chat.get("model"))
        out.append(item("model.extract", G_MODEL, "info", "认它答应了什么：在用对话模型" + ("（像思考模型）" if think else ""),
                        now=f"对话模型 {_mname(chat)}" if chat else "留空 = 跟对话模型",
                        why="对话模型往往最贵、还慢" + ("；看着是思考模型：认一次要等十几秒、按思考的 token 收钱" if think else "")
                        + "；没另选模型时每天最多 100 次",
                        fix="选一个便宜、快、不开思考的", where=w, ref=r, first=True))
    sp = ms.get("speak") or {}
    spid = str(sp.get("configured") or "").strip()
    w2, r2 = _P(inp, "tasks.speak_provider_id")
    if spid:
        if boot:
            out.append(item("model.speak", G_MODEL, "skip", "提醒时说的那句话用的模型", now=f"「{_clip(spid)}」", why="AstrBot 还在启动：模型还没加载"))
        elif sp.get("exists") is False:
            out.append(item("model.speak", G_MODEL, "error", "提醒时说的那句话：填的模型找不到", now=f"「{_clip(spid)}」不在模型列表里",
                            why="那句话叫不通：改发系统提示（「模型叫不通时发一句系统提示」关着就算没发出去，宽限内再试）",
                            fix="重新选一个；清空 = 用这个对话正在用的", where=w2, ref=r2))
        elif thinking_like(spid, sp.get("model")):
            out.append(item("model.speak", G_MODEL, "warn", "提醒时说的那句话：选的模型像思考模型", now=_mname(sp),
                            why="慢：到点那句可能晚几十秒才发", fix="换个不开思考的", where=w2, ref=r2))
        else:
            out.append(item("model.speak", G_MODEL, "ok", "提醒时说的那句话：用指定的模型", now=_mname(sp), why="人格还是这个对话用的那个"))
    else:
        # （11-27 复查，统一做法一.3 第 3 条）留空 = 用这个对话正在用的模型（往往最贵）；v0.3.0 起照十.1 改成提示（没另选便宜模型），
        # 没改过的上限按更低的算。人格是单独传的（system_prompt），换个便宜的模型人格照旧
        think = chat is not None and thinking_like(chat.get("id"), chat.get("model"))
        out.append(item("model.speak", G_MODEL, "info", "提醒时说的那句话：在用对话模型" + ("（像思考模型）" if think else ""),
                        now=f"对话模型 {_mname(chat)}" if chat else "留空 = 这个对话正在用的模型",
                        why="对话模型往往最贵" + ("、还慢：到点那句可能晚几十秒才发" if think else "")
                        + "；没另选模型时每天最多 100 句；换个便宜的模型，人格照旧用这个对话的那个",
                        fix="选一个便宜、不开思考的", where=w2, ref=r2, first=True))
    return out


def _spend(inp, feat, limit_key, model_key, after, hourly_key=""):
    v = (inp.get("spend") or {})[feat]
    used, mx = int(v.get("used") or 0), int(v.get("max") or 0)
    name = str(v.get("name") or feat)
    hourly = v.get("hourly_max")
    skipped = sum(int(x or 0) for x in (v.get("skipped") or {}).values())
    now = (f"今天 {used}/{mx} 次" + (f"（每个对话每小时最多 {hourly} 次）" if hourly else "")
           + (f"，失败 {v.get('fails')} 次（不算次数）" if v.get("fails") else "") + (f"，跳过 {skipped} 次" if skipped else ""))
    sv = inp.get("spend") or {}
    low = ("（认它答应了什么没另选模型：每天最多 100 次）" if feat == "extract" and sv.get("extract_on_chat_model") and mx == 100
           else "（提醒那句没另选模型：每天最多 100 句）" if feat == "speak" and sv.get("speak_on_chat_model") and mx == 100 else "")
    trip = float(v.get("trip_until") or 0)
    w, r = _P(inp, limit_key)
    rid = f"spend.{feat}"
    hour0 = hourly is not None and int(hourly) <= 0
    if mx <= 0 or hour0:  # 开着这一块却一次都不调：建议。（排查表 5）哪一项填了 0 就指哪一项，两项都填了 0 两项都写
        keys = ([r] if mx <= 0 else []) + (["plugin:" + hourly_key] if hour0 and hourly_key else [])
        keys = keys or [r]
        return [item(rid, G_SPEND, "warn", f"「{name}」的上限填了 0", now=now, why=f"填 0 = 这一处不调模型：{after}", fix="填个正数",
                     where=where_many(keys, inp.get("schema") or {}, _ver(inp)), ref=keys[0], refs=keys)]
    if trip and trip > float(inp.get("now") or 0):
        w2, r2 = _P(inp, model_key)
        # （排查表 37）「看日志」写清在哪：WebUI 左侧「数据与日志」→「日志」；面板「去改」给模型的下拉（模型挂了就换一个）
        return [item(rid, G_SPEND, "warn", f"「{name}」连续失败，先停一会儿", now=f"停到 {_hm(inp, trip)}；" + now, short="看日志里为什么失败",
                     why=f"连续失败 5 次先停 10 分钟（到点自己恢复，恢复后的第一次又失败马上再停）：这期间{after}",
                     fix="看日志里为什么失败（模型挂了 / 超时）；模型挂了就换一个", where=f"日志：{W(inp, LOGS)}；换模型：{w2}",
                     ref=r2, refs=(r2, LOGS))]
    if used >= mx:  # 到上限是照设定在走、第二天自己清零：提示（十.1）
        return [item(rid, G_SPEND, "info", f"「{name}」今天的次数用完了", now=now + low, why=f"到上限以后：{after}，第二天恢复", fix="嫌少就调大",
                     where=w, ref=r)]
    return [item(rid, G_SPEND, "ok", f"「{name}」今天 {used}/{mx} 次", now=now + low,
                 why=f"到上限以后：{after}；失败的不算次数，连续失败 5 次先停 10 分钟")]


def r_spend_extract(inp):
    return _spend(inp, "extract", "extract.daily_max", "extract.provider_id", "筛中的话不认、不记（句尾的「我去睡了」照样马上算）",
                  hourly_key="extract.per_conv_hour")


def r_spend_speak(inp):
    return _spend(inp, "speak", "tasks.speak_daily_max", "tasks.speak_provider_id",
                  "提醒时说的那句话不叫模型写、改发系统提示（「模型叫不通时发一句系统提示」关着就算没发出去，宽限内再试；预览也算在里面）")


def r_store(inp):
    h = inp.get("store")
    lf = str(h.get("loaded_from") or "ok")
    problem = _clip(h.get("problem"), 80)
    # （排查表 38）文件在服务器上（WebUI 外面）；改好以后点插件卡片底部的刷新图标（重载插件）
    reload_w = W(inp, RELOAD)
    if h.get("readonly") or lf == "unreadable":
        return [item("store", G_STORE, "error", "存档读不了", now=problem,
                     why="这次运行不写盘（不拿空表把好存档盖掉）：新记的事、今天的次数，重启就丢",
                     fix="关掉占着它的程序（杀毒 / 同步盘 / 备份软件），再重载插件", where=f"{STORE_WHERE}；改好以后：{reload_w}",
                     ref=RELOAD)]
    if lf == "broken":
        return [item("store", G_STORE, "error", "存档坏了，从空表开始", now=problem,
                     why="以前记的事读不出来；坏的那份改名 promise.broken-<时间>.json 留着", fix="能修好就改回 promise.json，再重载插件",
                     where=f"{STORE_WHERE}；改好以后：{reload_w}", ref=RELOAD)]
    if lf == "backup":  # 已经自己用备份恢复了、不用改：提示
        return [item("store", G_STORE, "info", f"存档用 {h.get('backup_day') or '?'} 的备份恢复了", now=problem,
                     why="备份之后新记的事可能没了；坏的那份改名留着", fix="不用改；想找回就看改名留着的那份", where=STORE_WHERE)]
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
    src_txt = {"plugin": "「按哪个时区算时间」里填的", "astrbot": "跟 AstrBot", "default": "AstrBot 没配时区，按北京时间",
               "server": "「按哪个时区算时间」填了 local：跟服务器的时间"}.get(src, "")
    name = str(t.get("name") or "").strip()
    if t.get("ok") is False:
        w, r = _P(inp, "basic.tz") if src == "plugin" else _A(inp, "timezone")
        pip_w, pip_r = _A(inp, "pip")  # （排查表 39）装 tzdata：WebUI 左侧「数据与日志」→「日志」→「安装 Pip 库」
        if name.lower() in SAME_AS_BEIJING:  # 认不出也是按北京时间算：结果一样（多半是机器上没装时区数据）→ 提示
            return [item("tz", G_TZ, "info", f"时区「{_clip(name, 30)}」按北京时间算", now="这台机器上没有时区数据（tzdata）",
                         why="按北京时间算跟这个时区一样，「明早 8 点」不会错；只是换别的时区之前得先装上时区数据",
                         fix="不用改；要换时区就先给 AstrBot 装上 tzdata（「安装 Pip 库」里填 tzdata）", where=f"{pip_w}；时区：{w}",
                         ref=pip_r, refs=(pip_r, r))]
        return [item("tz", G_TZ, "warn", f"认不出时区「{_clip(name, 30)}」", now="先按北京时间算",
                     why="「明早 8 点」「每人每天几件」都按北京时间算了",
                     fix="写 Asia/Shanghai 这种（机器上要有时区数据：「安装 Pip 库」里装 tzdata）" + ("，或者 UTC+8" if src == "plugin" else ""),
                     where=f"{w}；装 tzdata：{pip_w}", ref=r, refs=(r, pip_r))]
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
        wa, ra = _A(inp, "timezone")
        return [item("tz", G_TZ, "warn", "本插件的时区跟 AstrBot 的不一样",
                     now=f"本插件 {label}（{_off_text(po)}），AstrBot {alabel}（{_off_text(ao)}）",
                     why="模型看到的「现在几点」按 AstrBot 的算，插件按自己的算：「明早 8 点」可能差几个小时",
                     fix="「按哪个时区算时间」留空 = 跟 AstrBot；或者把 AstrBot 的时区改成跟它一样", where=f"{w}；AstrBot 的时区：{wa}",
                     ref=r, refs=(r, ra))]
    if src == "astrbot" and so is not None and po is not None and int(so) != int(po):
        # 留空跟 AstrBot、服务器在别的时区：照新的意思算（正常），写一句老版本的区别（以前留空是跟服务器）
        return [item("tz", G_TZ, "ok", f"时区：{label}", now=f"跟 AstrBot（服务器是 {_off_text(so)}，差 {_hours(so, po)} 小时）",
                     why="留空 = 跟 AstrBot 的时区（老版本里留空是跟服务器）；要跟服务器：「按哪个时区算时间」填 local"
                         f"（{W(inp, 'plugin:basic.tz')}）")]
    return [item("tz", G_TZ, "ok", f"时区：{label}", now=src_txt)]


def r_streaming(inp):
    profs = _profiles(inp)
    if not profs:
        return [item("astrbot.streaming", G_SET, "skip", "流式输出", now="拿不到 AstrBot 的配置")]
    many, out = len(profs) > 1, []
    w, r = _A(inp, "provider_settings.streaming_response")
    r2 = "astrbot:provider_settings.unsupported_streaming_strategy"
    for i, (name, cfg) in enumerate(profs):
        ps = _pget(cfg, "provider_settings", {}) or {}
        on = _truthy(ps.get("streaming_response"), False) and str(ps.get("unsupported_streaming_strategy") or "realtime_segmenting") != "turn_off"
        if on:  # QQ（aiocqhttp）不支持流式：开着又没选「关闭流式回复」= 按「实时分段回复」边生成边发。出厂是关的 → 用户自己开的：建议
            out.append(item("astrbot.streaming" + (f"#{i}" if i else ""), G_SET, "warn", "「流式输出」开着" + _suffix(name, many),
                            now="开（QQ 上按「实时分段回复」边生成边发）",
                            why="发送前那一步拿不到全文：它刚说了要走、还在路上的那条拦不住，「不发表情包」也拿不掉；答应了什么改从模型原文里认",
                            fix="关掉；或者把「不支持流式回复的平台」选成「关闭流式回复」", where=w, ref=r, refs=(r, r2)))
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
        if on and not yon:  # 用户关了「这一轮就不记」：两边都记、到点提醒两次 → 建议
            w, r = _P(inp, "tasks.yield_to_future_task")
            wa, ra = _A(inp, "provider_settings.proactive_capability.add_cron_tools")
            out.append(item("astrbot.cron_tools" + (f"#{i}" if i else ""), G_SET, "warn",
                            "AstrBot 的定时任务开着，本插件不让" + _suffix(name, many),
                            now="定时任务工具开 ·「这一轮就不记」关", short="打开「AstrBot 的定时任务这一轮定了，这一轮就不记」",
                            why="模型用 AstrBot 的定时任务定了的提醒，这里也记一件：到点提醒两次",
                            fix="打开这一项；或者关掉 AstrBot「能力」里的「主动型能力」（定时任务）",
                            where=f"{w}；AstrBot 那边：{wa}", ref=r, refs=(r, ra)))
    if out:
        return out
    if any_on:  # 出厂就开着、这一轮已经自动交给 AstrBot 了：提示（十.1）
        w, r = _A(inp, "provider_settings.proactive_capability.add_cron_tools")
        return [item("astrbot.cron_tools", G_SET, "info", "AstrBot 的定时任务也开着：它这一轮定了的，这里就不记",
                     now="定时任务工具开 ·「这一轮就不记」开", why=yd.BY_ID["future_task"]["we"],
                     fix="只要提醒 → 关掉 AstrBot「能力」里的「主动型能力」（定时任务）更省；要它到点真去查东西 → 留着，这里会自动避开它定过的那一轮",
                     where=f"{w}；本插件这一项：{W(inp, 'plugin:tasks.yield_to_future_task')}", ref=r,
                     refs=(r, "plugin:tasks.yield_to_future_task"))]
    return [item("astrbot.cron_tools", G_SET, "ok", "AstrBot 的定时任务关着", why="不会两边各提醒一次")]


def r_mention(inp):
    profs = _profiles(inp)
    if not profs:
        return [item("astrbot.mention", G_SET, "skip", "回复时 @ 发送人", now="拿不到 AstrBot 的配置")]
    if any(_truthy(_pget(cfg, "platform_settings.reply_with_mention"), False) for _, cfg in profs):
        w, r = _A(inp, "platform_settings.reply_with_mention")
        return [item("astrbot.mention", G_SET, "ok", "「回复时 @ 发送人」开着：影响不到", now="开",
                     why="认它说了什么用的是加 @ 之前存下的字；提醒那句直接发（不经过回复装饰），群里只 @ 那个人一次", where=w, ref=r)]
    return [item("astrbot.mention", G_SET, "ok", "「回复时 @ 发送人」关着")]


def r_admins(inp):
    profs = _profiles(inp)
    if not profs:
        return [item("astrbot.admins", G_SET, "skip", "管理员 ID", now="拿不到 AstrBot 的配置")]
    hard = str(_c(inp, "wake.mode", "soft")) == "hard"
    gar = bool(_c(inp, "basic.group_admin_rights", True))
    many, out = len(profs) > 1, []
    w, r = _A(inp, "admins_id")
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
                why.append("「谁找都不回」档的「管理员 @ 几次叫醒」只认 AstrBot 管理员" + ("和本群的群主 / 群管理员" if gar else ""))
            if not gar:
                why.append("「群主 / 群管理员能在本群管事」关着：群里没人能用「/说到做到 全部 / 叫醒」")
            out.append(item(rid, G_SET, "warn", "「管理员 ID」里没有 QQ 号" + _suffix(name, many), now="没有数字 QQ（默认只有 astrbot）",
                            why="；".join(why), fix="在「管理员 ID」里加上你的 QQ 号", where=w, ref=r))
        else:
            out.append(item(rid, G_SET, "ok", "「管理员 ID」里没有 QQ 号（不影响）" + _suffix(name, many), now="没有数字 QQ（默认只有 astrbot）",
                            why="群主、群管理员在本群照样能用「/说到做到 全部 / 叫醒 / 体检」；私聊里发体检、跨群的「/说到做到 全部」、"
                                "预览提醒那句要在这里加上你的 QQ 号（或者直接看面板）",
                            where=w, ref=r))
    return out


def r_yields(inp):
    """同类插件（core/yields.py）：只列装了并启用的（十.1）；「认得 N 个、装了 M 个」由 run_all 放进 report["peers"]"""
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
            if nc.get("peer"):
                r = "peer:" + nc["peer"]
                w = W(inp, r)
        elif e.get("peer") and st in ("error", "warn"):
            # （排查表 40）要去对方配置里关的那几条（建议级）：写清是它卡片底部的齿轮、哪一项，面板给对方配置弹窗的直达地址
            r = "peer:" + e["peer"]
            w = W(inp, r)
        out.append(item(f"yield.{e['id']}", G_YIELD, st, f"装了{e['label']}：{cls_text}", now=we, why=why, fix=fix, where=w, ref=r))
    ar = yd.BY_ID["active_reply"]
    if any(_truthy(_pget(cfg, ar["key"]), False) for _, cfg in _profiles(inp)):
        w, r = _A(inp, ar["key"])
        out.append(item("yield.active_reply", G_YIELD, "ok", f"AstrBot 自带的主动回复开着：{yd.CLASS_TEXT['active_reply']}", now=ar["we"],
                        why=ar["why"], where=w, ref=r))
    fam = inp.get("family")
    if isinstance(fam, dict):
        got = [e for e in yd.family() if fam.get(e["id"])]
        if got:  # 只列装了的（十.1）；没装的不写
            out.append(item("yield.family", G_YIELD, "ok", f"鱼力max 兄弟插件：装了 {len(got)} 个",
                            now="装了：" + "、".join(e["label"] for e in got), why="；".join(f"{e['label']}：{e['we']}" for e in got)))
    return out


def peers_of(inp):
    """面板体检明细最后那行「同类插件：认得 N 个，现在装了 M 个」→ {"known": [名字], "installed": [名字]}；读不到 → None"""
    found = (inp or {}).get("yields")
    if not isinstance(found, list):
        return None
    ids = {str(d.get("id") or "") for d in found if isinstance(d, dict)}
    known = yd.plugins()
    return {"known": [e["label"] for e in known], "installed": [e["label"] for e in known if e["id"] in ids]}


ALONE_NOW = "现在没有会让它主动开口的东西（AstrBot 的主动回复关着、没装活人感），「我去睡了」这一套基本看不出变化"


def r_alone(inp):
    """单独装看不出效果（十.4）：「我去睡了 / 少说两句」默认档挡的是「没人叫它时它自己开口」—— AstrBot 的主动回复（每一份配置文件都看）
    关着、也没装活人感 / 主动开口类插件时，AstrBot 默认本来就只回 @ 它的，基本看不出变化 → 提示一句。
    说了去睡那一块关着 / 「谁找都不回」档（看得出）/ 拿不到 AstrBot 的配置 → 不出这一项"""
    if not bool(_c(inp, "hold.enable", True)) or str(_c(inp, "wake.mode", "soft")) == "hard":
        return []
    profs = _profiles(inp)
    if not profs:
        return []
    key = "provider_ltm_settings.active_reply.enable"
    if any(_truthy(_pget(cfg, key), False) for _, cfg in profs):
        return []
    if (inp.get("family") or {}).get("alive"):
        return []
    if any((yd.BY_ID.get(str(d.get("id"))) or {}).get("cls") == "proactive" for d in inp.get("yields") or [] if isinstance(d, dict)):
        return []
    w, r = _A(inp, key)
    return [item("hold.alone", G_OWN, "info", "单独装时「我去睡了」基本看不出变化", now=ALONE_NOW,
                 why="AstrBot 默认本来就只回 @ 它的；到点提醒、「谁找都不回」档、「不理你了」「不发表情包」照样有用",
                 fix="想让它没 @ 也接话就打开 AstrBot 的「主动回复」，或者一起装鱼力max · 活人感；不想就不用管", where=w, ref=r)]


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
        label, st, why, fix, refs = REJECTS[cls]
        w = where_many(refs, inp.get("schema") or {}, _ver(inp)) if refs else ""
        last = when_text(g["t"], float(inp.get("now") or 0), inp.get("tz")) if g["t"] else "?"
        out.append(item(f"promise.rejects.{cls}", G_OWN, st, f"最近没记上：{label}（{g['n']} 条）",
                        now=f"最近 {len(evs)} 条没记上的里有 {g['n']} 条，最近一次 {last}", why=why, fix=fix, where=w,
                        ref=refs[0] if refs else "", refs=refs if len(refs) > 1 else None))
    return out


def reject_rows(events, now=0.0, tz=None, schema=None, astrbot=""):
    """（第 9 批，promise-13）面板「最近没记上的」：最近这些 reject / skip / yield 事件按原因分类 →
    [{cls, label, level, n, last, last_text, why, fix, where, ref, refs}]（按 REJECT_ORDER 排；没有的类不列）。
    跟体检「最近没记上」同一份说法（REJECTS）；where 是去哪改（牵涉几项就几项都写），没有要改的项 = ""。只用 t / kind / cat"""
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
        label, level, why, fix, refs = REJECTS[cls]
        out.append({
            "cls": cls, "label": label, "level": level, "n": g["n"], "last": g["t"],
            "last_text": when_text(g["t"], float(now or 0), tz) if g["t"] else "",
            "why": why, "fix": fix, "where": where_many(refs, schema or {}, astrbot) if refs else "", "ref": refs[0] if refs else "",
            "refs": list(refs),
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
        # （排查表「有问题却没写去哪改」）QQ 里看到的不知道面板在哪：写上「WebUI 左侧「扩展功能」→「说到做到面板」」
        return [item("promise.next", G_OWN, "warn", "有到点的事过点了还没发出去", now=f"最早那件 {when_text(float(nd), now, inp.get('tz'))}；" + cnt,
                     why="正在越隔越久地重试（宽限内）；过了宽限记成没做成",
                     fix="看面板「接下来要提醒的」里这一件写的原因（QQ 没连上、风控、被禁言…）", where=W(inp, "panel:"), ref="panel:")]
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
    pw = W(inp, "panel:")
    if paused:
        # （排查表 11）真要点的是面板「接下来要提醒的」上面那条「解除」：where 指面板；暂停多久的配置项另写在后面
        until = max(float(x.get("until") or 0) for x in paused)
        return [item("promise.send_fail", G_OWN, "warn", "QQ 风控：主动发消息暂停着", now=f"暂停到 {_hm(inp, until)}" + (f"；今天发送失败：{detail}" if detail else ""),
                     why="到点的事不叫模型、不发，改到暂停结束再发（过了宽限记成没做成）",
                     fix="等它到点恢复；确认号没事了，面板「接下来要提醒的」上面那条点「解除」", where=f"{pw}；暂停多久：{w}",
                     ref="panel:", refs=("panel:", r))]
    if sf.get("risk"):
        return [item("promise.send_fail", G_OWN, "warn", f"今天被 QQ 风控拦了 {sf['risk']} 次", now=detail,
                     why="10 分钟里被拦 2 次就整个号暂停主动发消息", fix="少发点；号被限制了就等它恢复", where=w, ref=r)]
    if total:  # 普通的发送失败（不是好友、他退群了、QQ 掉线一下…）：自己会重试 / 记成没做成，知道一下就行
        return [item("promise.send_fail", G_OWN, "info", f"今天发送失败 {total} 次", now=detail,
                     why="过一会儿还能发的越隔越久地再试（宽限内）；明确发不了的（不是好友、被禁言、他不在群里了）直接记成没做成",
                     fix="看面板「做过的 / 没做成的」里每件写的原因", where=pw, ref="panel:")]
    return [item("promise.send_fail", G_OWN, "ok", "今天没有发送失败")]


def r_persona(inp):
    sl = inp.get("speak_last")
    if not isinstance(sl, dict) or not sl:
        return [item("promise.persona", G_OWN, "ok", "提醒时说的那句话：还没写过", why="到时候用这个对话正在用的人格和模型（带上最近几句聊天）")]
    pid, how = sl.get("persona"), str(sl.get("persona_how") or "")
    label = "不用人格（这个对话设了不要）" if pid == "[%None]" else (_clip(pid, 24) if pid else "没有人格")
    if "4.29" in how:
        how_txt = "按这个会话选的人格（「自定义规则」里给会话设的 > 对话里的 /persona > 配置文件默认）"
    elif "4.30" in how:
        how_txt = "按这个会话生效的配置（「管理会话配置映射」里给会话设的优先）"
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
    return [item("promise.persona", G_OWN, "ok", f"提醒时说的那句话上次用的人格：{label}", now=" · ".join(bits), why=how_txt)]


def r_temp(inp):
    """（统一做法十一.4）面板「这一阵」设的临时设置（先别认答应的事、暂停到某天的重复提醒）：有就出一条提示，到点自己恢复；
    全新安装没有这一条（体检颜色不变）。inp["temp"] = {"n": 几条, "text": 「临时 2 条：……」}"""
    t = inp.get("temp")
    if not isinstance(t, dict):
        return []
    n = int(t.get("n") or 0)
    if n <= 0:
        return []
    return [item("promise.temp", G_OWN, "info", f"这一阵有 {n} 条临时设置（到点自己恢复）", now=str(t.get("text") or ""),
                 why="面板「这一阵」里设的：到点自己恢复，不用管", fix="要早点恢复：面板「这一阵」里点「撤销」", where=W(inp, "panel:"),
                 ref="panel:")]


# (编号, 分组, 叫什么, 函数)：出错的那一项按这里的编号 / 分组 / 名字变成 skip
RULES = (
    ("plugin.version", G_PLUGIN, "插件版本", r_version),
    ("astrbot.version", G_ASTR, "AstrBot 版本", r_astrbot),
    ("plugin.switch", G_PLUGIN, "总开关", r_switch),
    ("platform.qq", G_ASTR, "QQ 平台", r_platform),
    ("session.switch", G_PLUGIN, "会话开关", r_sessions),
    ("caps", G_CAPS, "这一版 AstrBot 的能力", r_caps),
    ("model", G_MODEL, "模型", r_models),
    ("spend.extract", G_SPEND, "认它答应了什么的次数", r_spend_extract),
    ("spend.speak", G_SPEND, "提醒时说的那句话的次数", r_spend_speak),
    ("store", G_STORE, "存档", r_store),
    ("tz", G_TZ, "时区", r_tz),
    ("astrbot.streaming", G_SET, "流式输出", r_streaming),
    ("astrbot.output", G_SET, "语音回复 / 文转图 / 合并转发", r_output),
    ("astrbot.cron_tools", G_SET, "AstrBot 的定时任务", r_cron),
    ("astrbot.mention", G_SET, "回复时 @ 发送人", r_mention),
    ("astrbot.admins", G_SET, "管理员 ID", r_admins),
    ("yield", G_YIELD, "同类插件", r_yields),
    ("hold.alone", G_OWN, "单独装时看不看得出效果", r_alone),
    ("promise.rejects", G_OWN, "最近没记上的", r_rejects),
    ("promise.next", G_OWN, "下一件到点的事", r_next),
    ("promise.send_fail", G_OWN, "最近发送失败", r_send_fail),
    ("promise.persona", G_OWN, "提醒那句用的人格", r_persona),
    ("promise.temp", G_OWN, "这一阵的临时设置", r_temp),
)


def level(x):
    """一项的级别（跟 fishkit.check_level 一样；认不出 → skip）"""
    s = str((x or {}).get("status") or "")
    return s if s in STATUSES else "skip"


def _yield_faq(iid):
    """同类插件那几项（要处理 / 建议）对上哪条常见问题：提醒类 → 提醒了两次；主动开口类 → 说了去睡还在回"""
    e = yd.BY_ID.get(iid[len("yield."):]) if iid.startswith("yield.") else None
    if not e:
        return ""
    return "twice" if e["cls"] in ("remind", "future_task") else "still_talking" if e["cls"] in ("proactive", "active_reply") else ""


def faq_for(x):
    """这一项（要处理 / 建议）下面跟的那条常见问题 → {"q": 症状（README 里一字不差）, "a": 一两句怎么办}；没有 → None"""
    if level(x) not in ("error", "warn"):
        return None
    iid = str(x.get("id") or "")
    fid = _yield_faq(iid)
    if not fid:
        for pre, f in FAQ_OF:
            if iid == pre or (pre.endswith(".") and iid.startswith(pre)) or iid.startswith(pre + "#"):
                fid = f
                break
    e = next((e for e in FAQ if e["id"] == fid), None) if fid else None
    return {"q": e["symptom"], "a": e["a"]} if e else None


def run_all(inp, rules=None):
    """跑全部（统一做法三.2 的结构，加十.1 的 info、faq、peers）：一项出错（或者给的不像一项）→ 那一项变 skip「这一项查不了」，别的照出。
    排序：要处理 → 建议 → 提示 → 正常 → 查不了（同一级里照规则的顺序）"""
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
    items.sort(key=lambda x: STATUSES.index(level(x)))
    for x in items:
        q = faq_for(x)
        if q:
            x["faq"] = q
    rep = {
        "plugin": str(inp.get("plugin") or ""),
        "name": str(inp.get("name") or "鱼力max · 说到做到"),
        "version": "v" + str(inp.get("version") or "?").lstrip("v"),
        "astrbot": str(inp.get("astrbot") or ""),
        "at": int(float(inp.get("now") or 0)),
        "summary": summary(items),
        "items": items,
    }
    try:
        pe = peers_of(inp)
    except Exception:  # noqa: BLE001  同类插件读不出：不写这一行
        pe = None
    if pe is not None:
        rep["peers"] = pe
    return rep


def summary(items):
    """{"error", "warn", "info", "ok", "skip"} 各几项（跟 fishkit.check_counts 一样）"""
    out = {k: 0 for k in STATUSES}
    for x in items or []:
        if isinstance(x, dict):
            out[level(x)] += 1
    return out


def visible(res, scope=None, extra=()):
    """这个人在这儿看得到的：scope=None = 全部（私聊里的 AstrBot 管理员、面板）；group:群#xxxx = 全局的 + 这个群的。
    extra（这个群不归它管那一条）排进去，照级别重新排"""
    items = [x for x in (res or {}).get("items") or [] if scope is None or x.get("scope", "global") in ("global", scope)]
    items += [x for x in extra or () if valid(x)]
    return sorted(items, key=lambda x: STATUSES.index(level(x)))


def here_item(where, why, schema=None):
    """这个群不归说到做到管（AstrBot 管理员在这个群里发体检时补一条，只给这个群看）：在这个群里问体检，最要紧的就是这一句 → 建议（聊天里列得出来）"""
    return item("plugin.here", G_PLUGIN, "warn", f"{where} 不归说到做到管", now=why, why="这里不认它答应了什么、不管它说了去睡没有、到点的事也不记",
                fix="要管就把这个群加进去（留空 = 所有群都管）", where=pwhere(schema or {}, "basic.groups"), ref="plugin:basic.groups",
                scope=f"group:{where}")


def faq_rows(schema=None):
    """常见问题给 README：[{id, symptom, look, a, fix: [{ref, name, where, how}]}]。where 用 fishkit 的位置表（WHERE）：
    README 不知道用户是哪版 AstrBot（astrbot=""）—— 两版不一样的地方两版都写；本插件的项写「插件卡片上的齿轮 → 组 →「中文名」」
    （细项带「先打开这一组的「显示高级项」」，「叫醒」那组带「「还要调别的」选「叫醒」」）"""
    out = []
    for e in FAQ:
        fx = []
        for ref, how in e["fix"]:
            if ref.startswith("astrbot:"):
                w = where_of(ref, None, "")
                name = w.rsplit("→", 1)[-1].strip().strip("「」") if "→" in w else ref.split(":", 1)[1]
                fx.append({"ref": ref, "name": name, "where": w, "how": how})
            else:
                fx.append({"ref": "plugin:" + ref, "name": conf_name(schema or {}, ref) or ref, "where": pwhere(schema or {}, ref), "how": how})
        out.append({"id": e["id"], "symptom": e["symptom"], "look": e["look"], "a": e["a"], "fix": fx})
    return out


def faq_refs():
    """常见问题里提到的所有配置项（单测拿去对）"""
    return [("plugin:" + r if not r.startswith("astrbot:") else r) for e in FAQ for r, _ in e["fix"]]


def _md_cell(s):
    """Markdown 表格的一格：不能有竖线、不能换行"""
    return str(s or "").replace("|", "／").replace("\r", " ").replace("\n", " ").strip()


def faq_fix_md(schema, f):
    """README「改哪项」里的一条（faq_rows 的 fix 一项）：去哪改（fishkit 的位置表，README 两版都写）+「→ 怎么改」"""
    ref = str(f.get("ref") or "")
    target = str(f.get("where") or (where_of(ref, None, "") if ref.startswith("astrbot:") else pwhere(schema or {}, ref)))
    return f"{target} → {f.get('how') or ''}".rstrip(" →")


def faq_md(schema=None):
    """（11-27 文档阶段）README「常见问题」那张表 —— 跟体检里每一项下面带的那条是同一份（FAQ）：
    | 症状 | 先看什么 | 改哪项 |，第一行是 FAQ 的第一条（装了没反应），最后一行固定 FAQ_LAST（指向体检）。
    改了 FAQ 或配置的中文名，就把 README 里那张表换成这个函数的输出（tests/test_files.py 逐字对）"""
    out = ["| 症状 | 先看什么 | 改哪项 |", "|---|---|---|"]
    for r in faq_rows(schema):
        fixes = "；".join(faq_fix_md(schema, f) for f in r["fix"])
        out.append(f"| {_md_cell(r['symptom'])} | {_md_cell(r['look'])} | {_md_cell(fixes)} |")
    out.append("| " + " | ".join(_md_cell(x) for x in FAQ_LAST) + " |")
    return "\n".join(out)

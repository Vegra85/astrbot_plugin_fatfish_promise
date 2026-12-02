# -*- coding: utf-8 -*-
"""同类插件表（鱼力max 统一做法一.6，第 8 批；v0.3.0 起体检只列装了的）：装了同类插件 / AstrBot 自带的重叠功能时，我们怎么做、为什么、去对方哪项关。

纯数据（不依赖 AstrBot、不 import fishkit）：体检（core/checkup.py 的「同类插件」那几项）、docs/详细说明.md「和别的插件一起装」、单测看的是同一份。
只认「装了并启用」的：别人家的插件 main.py 用 fishkit.find_installed 按 needles 找（它只看启用的、不算鱼力max 自家的）；
鱼力max 兄弟插件按插件名（star）找；AstrBot 自带的按它的配置（key）判断。
只提示、不替用户关：绝不去关、去改别的插件和 AstrBot 的设置；「交给对方」= 我们重叠的那部分不做（账照记）。

每一条的字段：
  id       稳定的编号（体检的 id、单测用它）
  kind     astrbot（AstrBot 自带的功能）/ family（鱼力max 兄弟插件）/ plugin（别人家的插件）
  cls      哪一类：future_task（AstrBot 定时任务，这一轮定了就交给它）/ remind（提醒类：只提示可能重复提醒）/ quiet（闭嘴类：两套各管各的）/
           proactive（主动开口类：说了去睡期间挡下它们的主动消息）/ life（作息类：只提示可能矛盾）/ angel / meme（已接）/ family / active_reply
  label    给人看的名字（不带号码）
  needles  找它用的关键字（插件名 / 目录名 / 显示名里含它就算；忽略大小写、下划线、横线；至少 3 个字）—— kind=plugin 才有
  star     兄弟插件的插件名 —— kind=family 才有
  key      AstrBot 的配置键 —— kind=astrbot 才有
  we       我们怎么做
  why      为什么
  their    去对方哪项关（不用关的写「不用改」加一句）
  peer     （要去对方配置里关的那几条）「插件目录名/项名」：体检那一条的 ref 写 peer:…（fishkit 出「那个插件的配置（它卡片底部的齿轮）→「项名」」，
           面板给对方配置弹窗的直达地址 open_config）
  absent   （family）没装时怎样
  level    体检里的级别：ok（处理好了 / 各管各的 / 只是说一声）/ warn（可能重复提醒）
（第 8 批核对过的出入）qq_tools 的「定时唤醒」是模型自己定的、事件上没有明确的主动开口标记：第 4 批按复核「只按明确标记挡」把它
  认成不是真人的合成事件 —— 不叫醒、不记账，说了去睡期间也不挡（挡了它定的事就丢了）。所以它归在提醒类（只提示可能重复提醒），
  没放进「约束期间挡下」的那一类。"""

KINDS = ("astrbot", "family", "plugin")
CLASSES = ("future_task", "active_reply", "remind", "quiet", "proactive", "life", "angel", "meme", "family")
LEVELS = ("ok", "warn")

# 类 → 体检里那一类的短说法（标题后面那几个字）
CLASS_TEXT = {
    "future_task": "这一轮定了就交给它",
    "active_reply": "说了去睡时也不接",
    "remind": "可能重复提醒",
    "quiet": "两套各管各的",
    "proactive": "说了去睡时挡下它的主动消息",
    "life": "可能说法对不上",
    "angel": "已接好",
    "meme": "已接好",
    "family": "联动",
}

YIELDS = (
    # ───────── AstrBot 自带的 ─────────
    {
        "id": "future_task", "kind": "astrbot", "cls": "future_task",
        "label": "AstrBot 自带的定时任务",
        "key": "provider_settings.proactive_capability.add_cron_tools",
        "we": "模型这一轮用它定了提醒 → 这一轮这里不记、也不调模型认它答应了什么（本插件的「AstrBot 的定时任务这一轮定了，这一轮就不记」管；"
              "关掉 = 两边都记）",
        "why": "不然同一件事到点提醒两次",
        # 去哪关：跟 fishkit 位置表 astr_where("provider_settings.proactive_capability.add_cron_tools") 一字不差（两版一样；单测核对）
        "their": "不想用它：配置文件 → AI → AstrBot 内置 AI → 能力 → 主动型能力 →「启用」关掉",
        "level": "ok",
    },
    {
        "id": "active_reply", "kind": "astrbot", "cls": "active_reply",
        "label": "AstrBot 自带的主动回复",
        "key": "provider_ltm_settings.active_reply.enable",
        "we": "它说了去睡 / 离开 / 潜水时，主动回复也不接；说了「少说两句」时只回 @ 它的",
        "why": "说了不说话就真的不说",
        "their": "不用改",
        "level": "ok",
    },
    # ───────── 提醒类：只提示可能重复提醒（它们的工具 / 指令对不上我们记的时间，不自动让）─────────
    {
        "id": "reminder", "kind": "plugin", "cls": "remind",
        "label": "定时提醒助手（astrbot_plugin_reminder）",
        "needles": ("astrbot_plugin_reminder", "定时提醒助手"),
        "we": "只提示，不让：它的提醒是用指令定的、到点它自己发；它的定时任务触发的那一轮按定时任务算（不叫醒、不记账、不当成答应了事）",
        "why": "同一件事又跟机器人说了一遍的话，两边可能各提醒一次（它定的时间对不上我们记的，不自动让）",
        "their": "重复的那条用它的「/删除提醒」删掉",
        "level": "warn",
    },
    {
        "id": "instant_memo", "kind": "plugin", "cls": "remind",
        "label": "速记备忘录（instant_memo）",
        "needles": ("astrbot_plugin_instant_memo", "instant_memo", "速记备忘录"),
        "we": "只提示，不让：模型用它的工具定的提醒我们看不到时间（工具参数对不上），不自动让",
        "why": "模型嘴上说「提醒你」、又调了它的定时工具：两边可能各提醒一次",
        "their": "只想用一边：它的配置里关掉「允许 AI 使用定时任务」（enable_task_ai），或者关掉本插件的「开启到点的事」",
        "level": "warn",
        "peer": "astrbot_plugin_instant_memo/允许 AI 使用定时任务",
    },
    {
        "id": "qq_tools", "kind": "plugin", "cls": "remind",
        "label": "QQ 工具集（qq_tools）的定时唤醒",
        "needles": ("astrbot_plugin_qq_tools",),
        "we": "只提示：它到点唤醒的那一轮不是真人发的 —— 不叫醒、不记账，说了去睡期间也不挡（挡了它定的事就丢了）",
        "why": "模型嘴上说「提醒你」、又用它的定时唤醒定了一次：两边可能各提醒一次",
        "their": "只想用一边：它的配置「基础工具开关」里关掉「定时唤醒」（basic_tools.wake_scheduler）",
        "level": "warn",
        "peer": "astrbot_plugin_qq_tools/定时唤醒",
    },
    # ───────── 闭嘴类：两套各管各的 ─────────
    {
        "id": "shutup", "kind": "plugin", "cls": "quiet",
        "label": "闭嘴（shutup）",
        "needles": ("astrbot_plugin_shutup",),
        "we": "两套各管各的：它的闭嘴挡它的，我们的「说了去睡」挡我们的",
        "why": "它的「说话」解不了我们这边的「说了去睡」，「/说到做到 叫醒」也解不了它的闭嘴",
        "their": "要它马上说话：两边都解 —— 它的「说话」指令，再加「/说到做到 叫醒」",
        "level": "ok",
    },
    {
        "id": "quiet_mode", "kind": "plugin", "cls": "quiet",
        "label": "闭嘴模式（quiet_mode）",
        "needles": ("astrbot_plugin_quiet_mode", "闭嘴模式"),
        "we": "两套各管各的：它的闭嘴挡它的，我们的「说了去睡」挡我们的",
        "why": "它的「张嘴」解不了我们这边的「说了去睡」，「/说到做到 叫醒」也解不了它的闭嘴",
        "their": "要它马上说话：两边都解 —— 它的「张嘴」触发词，再加「/说到做到 叫醒」",
        "level": "ok",
    },
    {
        "id": "polite_silence", "kind": "plugin", "cls": "quiet",
        "label": "礼貌性沉默（polite_silence）",
        "needles": ("astrbot_plugin_polite_silence", "礼貌性沉默"),
        "we": "两套各管各的：它让模型自己决定不理某人，我们只认机器人说出口的「不理你了」",
        "why": "两边都可能不理同一个人，时长各算各的",
        "their": "不想要它那一套：它的「触发审查概率」（trigger_percent）填 0",
        "level": "ok",
    },
    # ───────── 主动开口类：约束期间挡下它们替机器人主动开口的那一轮 ─────────
    {
        "id": "proactive_chat", "kind": "plugin", "cls": "proactive",
        "label": "主动消息（proactive_chat）",
        "needles": ("astrbot_plugin_proactive_chat",),
        "we": "它说了去睡 / 离开 / 潜水 / 少说两句的那段时间，它替机器人主动开口的那一轮挡下（不算叫醒，说了去睡照旧）",
        "why": "说了要睡，就不该又跑出来冒泡",
        "their": "不用改（本插件的「睡着 / 少说时，别的插件替它主动开口也挡下」管这个）",
        "level": "ok",
    },
    {
        "id": "conversa", "kind": "plugin", "cls": "proactive",
        "label": "Conversa 主动回复（Conversa）",
        "needles": ("astrbot_plugin_conversa",),
        "we": "它说了去睡 / 离开 / 潜水 / 少说两句的那段时间，它替机器人主动开口的那一轮挡下（不算叫醒，说了去睡照旧）：它自己跑的那一轮"
              "在「回话请求」那一步就停下（模型都不叫）",
        "why": "说了要睡，就不该又跑出来冒泡",
        "their": "不用改（本插件的「睡着 / 少说时，别的插件替它主动开口也挡下」管这个）",
        "level": "ok",
        # （11-27 复查 16）AstrBot 4.30 没有它用的 astrbot.core.cron.events：它退回自己叫模型、直接发消息，我们哪个钩子都看不到
        "no_cron": {
            "level": "warn",
            "we": "这一版 AstrBot（4.30）它自己叫模型、直接发消息（不走 AstrBot 的流水线），本插件挡不到：它说了去睡以后照样可能冒泡",
            "their": "要它在睡着时别冒泡：去它的配置「基础设置 → 免打扰时段」（basic_settings.quiet_hours）填上睡觉的时段",
            "peer": "astrbot_plugin_conversa/免打扰时段",
        },
    },
    # ───────── 作息类：只提示可能矛盾 ─────────
    {
        "id": "dynamic_life_state", "kind": "plugin", "cls": "life",
        "label": "动态生活状态（dynamic_life_state）",
        "needles": ("astrbot_plugin_dynamic_life_state", "动态生活状态"),
        "we": "只提示：它往每一轮里写「现在在干嘛」，我们只认机器人说出口的「我去睡了」",
        "why": "它说现在在上课、这边它刚说要去睡（或者反过来）：模型的说法可能对不上",
        "their": "不用改；嫌对不上就让它的作息跟本插件「夜里从几点算起」「睡到几点」对齐",
        "level": "ok",
    },
    {
        "id": "life_scheduler", "kind": "plugin", "cls": "life",
        "label": "拟人化生活日程（life_scheduler）",
        "needles": ("astrbot_plugin_life_scheduler", "拟人化生活日程"),
        "we": "只提示：它给机器人排一天的日程，我们只认机器人说出口的「我去睡了」",
        "why": "日程里在忙、这边没说去睡（或者反过来）：模型的说法可能对不上",
        "their": "不用改；嫌对不上就让它的日程跟本插件「夜里从几点算起」「睡到几点」对齐",
        "level": "ok",
    },
    {
        "id": "virtual_life", "kind": "plugin", "cls": "life",
        "label": "虚拟人生（virtual_life）",
        "needles": ("astrbot_plugin_virtual_life", "虚拟人生"),
        "we": "只提示：它按日程推迟回复、私聊里替机器人主动发消息（直接发，我们挡不到）；我们只认机器人说出口的「我去睡了」",
        "why": "它的日程说在睡觉、这边没说去睡（或者反过来）：说法可能对不上",
        "their": "嫌对不上：关掉它的「启用回复延迟」（reply_delay_settings.enable）或「启用私聊主动」（friend_settings.enable）",
        "level": "ok",
    },
    # ───────── 已经接好的 ─────────
    {
        "id": "angel_heart", "kind": "plugin", "cls": "angel",
        "label": "天使之心（angel_heart）",
        "needles": ("astrbot_plugin_angel_heart", "天使之心"),
        "we": "我们挡下一轮（它说了去睡、这条不回）之前，先替天使之心把那一轮记成结束",
        "why": "不然它要等 5 分钟才当超时，这期间那个群谁 @ 都不回",
        "their": "不用改",
        "level": "ok",
    },
    {
        "id": "meme_manager", "kind": "plugin", "cls": "meme",
        "label": "表情包管理器（meme_manager）",
        "needles": ("meme_manager", "表情包管理器"),
        "we": "机器人说了「不发表情包了」：这期间它配的表情包在发出去之前拿掉，找表情的那个工具这一轮也拿掉",
        "why": "说了不发就真的不发",
        "their": "不用改",
        "level": "ok",
    },
    # ───────── 鱼力max 兄弟插件（只用公开方法，duck typing；没装就当没有）─────────
    {
        "id": "aiguard", "kind": "family", "cls": "family",
        "label": "鱼力max · 认 AI",
        "star": "astrbot_plugin_fatfish_aiguard",
        "we": "它认出来的别人家的 AI：跟它约的事不进表（连认的钱都不花）、它 @ 也叫不醒睡着的机器人",
        "why": "别家 AI 随口一句「提醒我」不该占提醒",
        "their": "认错了就在认 AI 里把他改回真人（马上恢复）",
        "absent": "没装：别人家的 AI 当成真人",
        "level": "ok",
    },
    {
        "id": "alive", "kind": "family", "cls": "family",
        "label": "鱼力max · 活人感",
        "star": "astrbot_plugin_fatfish_alive",
        "we": "认它答应了什么和提醒那句的用量记进它的省 token；它叫停 / 刹车以后没发出去的半句不当成它说过的话；它「接话」替机器人接的不算有人叫它；"
              "活人感 0.6.0 起，它冷场试探 / 收尾之前先问本插件（这里说过去睡了就不开口），它直接发出去的那句也报给本插件（「我先潜水了」照样算）",
        "why": "两边管的是同一个机器人：真说出口的才算",
        "their": "不用改",
        "absent": "没装：照常（只按整段回复认）",
        "level": "ok",
    },
    {
        "id": "catchup", "kind": "family", "cls": "family",
        "label": "鱼力max · 掉线补回",
        "star": "astrbot_plugin_fatfish_catchup",
        "we": "掉线补回 0.2.0 起，补回之前先问本插件：它在这个对话里说过去睡 / 离开 / 潜水、还没到点 → 这个对话的补回先放着，到了它说的时间再补",
        "why": "刚说完要走又回来补话，前后对不上",
        "their": "不用改",
        "absent": "没装：照常",
        "level": "ok",
    },
    {
        "id": "groupadmin", "kind": "family", "cls": "family",
        "label": "鱼力max · 群管说了算",
        "star": "astrbot_plugin_fatfish_groupadmin",
        "we": "到点的事、「谁找都不回」档那句系统提示发之前先问它：群管让它安静 / 静音时先不发（宽限内再试）",
        "why": "群管说了别说话就别说",
        "their": "不用改",
        "absent": "没装：到点照发",
        "level": "ok",
    },
)

BY_ID = {e["id"]: e for e in YIELDS}


def plugins():
    """别人家的插件那几条（main.py 拿 needles 去 fishkit.find_installed 找）"""
    return [e for e in YIELDS if e["kind"] == "plugin"]


def family():
    """鱼力max 兄弟插件那几条（按插件名找）"""
    return [e for e in YIELDS if e["kind"] == "family"]


def rows():
    """给 docs/详细说明.md「和别的插件一起装」：[{id, kind, label, we, why, their, level}]（同一份数据，单测对字段齐不齐）"""
    return [{k: e.get(k, "") for k in ("id", "kind", "cls", "label", "we", "why", "their", "level")} for e in YIELDS]


def _cell(s):
    """Markdown 表格的一格：不能有竖线、不能换行"""
    return str(s or "").replace("|", "／").replace("\r", " ").replace("\n", " ").strip()


def md():
    """（11-27 文档阶段）docs/详细说明.md「和别的插件一起装」那张表 —— 跟体检「同类插件」是同一份（YIELDS），列也一样：
    | 插件 / AstrBot 功能 | 一起装会怎样 | 为什么 | 去哪关 / 要不要改 |。兄弟插件补一句没装时怎样；有 4.30 另一种情况的（no_cron）两种都写。
    改了 YIELDS 就把 docs/详细说明.md 里那张表换成这个函数的输出（tests/test_files.py 逐字对）"""
    out = ["| 插件 / AstrBot 功能 | 一起装会怎样 | 为什么 | 去哪关 / 要不要改 |", "|---|---|---|---|"]
    for e in YIELDS:
        we, their = e["we"], e["their"]
        if e.get("absent"):
            we += f"。{e['absent']}"
        nc = e.get("no_cron")
        if nc:
            we += "。AstrBot 4.30 上不一样：" + nc["we"].replace("这一版 AstrBot（4.30）", "")
            their += "。AstrBot 4.30 上：" + nc["their"]
        out.append(f"| {_cell(e['label'])} | {_cell(we)} | {_cell(e['why'])} | {_cell(their)} |")
    return "\n".join(out)

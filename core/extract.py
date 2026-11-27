# -*- coding: utf-8 -*-
"""从机器人自己说出去的话里认它答应了什么（不依赖 AstrBot）。

两步：
  1. 便宜的规则先筛（prefilter，几条见下面）：要有明确的「提醒你 / 叫醒你」、或者时间词 + 要替他做的事、
     或者「回头 / 等会」+ 要做的事、或者它说自己要去睡 / 潜水 / 不理你。日常闲聊不筛，没筛中一分钱不花。
  2. 筛中了才调一次模型，让它把这句话抽成 JSON（build_system / build_prompt），再逐项核对（validate）：
     抄的原话得真在机器人那句里、时间得是原话里说了的、编号得是对方自己挂着的 —— 对不上的一律不进表。
     时间由 when.parse_when 算，模型只负责把说法抄出来（模型算日期常错）。
  （promise-06）他在这个对话里挂着没说时间的答应、机器人这句说了「查到了 / 结果是……」→ 也筛中，抽取多一种 done：
     编号得是他自己挂着的没说时间的那件、抄的话得真在机器人那句里，才结案（不靠模型说了算）。
  （promise-13）没记上的原因按种类归好（reject_cat），后台记「没记上」事件时带上，面板 / 体检按它分类。
  （promise-05）strong_leave：句尾、它自己说的「我去睡了 / 先潜了 / 下线了 / 去吃饭了」这一小类（LEAVE 的子集）不用等抽取 ——
     main.py 马上按规则记一条「人不在」，后台照旧去抽、抽回来再纠正。词表很窄、只认最后一句，拿不准的一律不算（交给抽取）。
  （promise-04）每隔多久（repeat = interval，every 分钟）、一共几次 / 连续几天（left）、到哪天为止（until）：跟「每天」一样，
     都得是原话里说过的（模型多写一个「每两小时」不算）；「连续几天 / 一共几次 / 到几号为止」只从模型抄的 when / quote 里认
     （对方随口说的「我连续 7 天加班了」不会被当成「7 天以后不提醒」），也得在原话里。
     间隔太短的不记、下一轮告诉模型：最短 min_every 分钟（配置 tasks.min_interval_min，不低于 15），群里一律至少 60 分钟。
"""

import json
import re
from calendar import monthrange
from datetime import timedelta

from .clock import dt
from .hold import GONE, KINDS
from .table import ref_num
from .when import (
    GROUP_MIN_EVERY,
    MIN_EVERY,
    count_repeats,
    day_start,
    dom_of,
    dur,
    every_text,
    has_time,
    interval_of,
    intervals,
    parse_when,
    repeat_of,
    spans_of,
    strip_counts,
    strip_interval,
    strip_spans,
)

# ───────── 1. 先筛 ─────────
# 只有这几种才调模型（README「会多花钱吗」写的就是这几条）：
#   a. 明确的「到点替你做」：提醒你 / 叫醒你 / 叫你起床 / 催你 / 定个闹钟（不用带时间）
#   b. 说了时间、又带着要替他做的事：「明天帮你问」「10 分钟后叫你」（光有时间不算：「明天见」）
#   c. 「回头 / 等会 / 到时候」+ 要替他做的事：「等会帮你查」「回头告诉你」（没说时间的答应）
#   d. 他要它到点做事（他的话里有时间 + 提醒我 / 叫我…），它答应了（「好」「记下了」）
#   e. 它说自己要走 / 不说 / 少说 / 不理 / 不发表情包（「你快去睡吧」「你睡了吗」说的是对方，不算）
#   f. 他有挂着的事、在说「不用了 / 改到几点」
#   g. （promise-06）他在这个对话里挂着没说时间的答应，它说了「查到了 / 找到了 / 弄好了 / 搞定了 / 结果是 / 答案是」这类话
#      （只在他挂着的时候才看这条：平时说「找到了」不花钱）
# 「我告诉你个秘密」「记住了」「到时候再说」「我帮你看看」这种日常的话一律不调。
COMMIT = re.compile(r"提醒你|叫醒你|喊醒你|叫你起床|喊你起床|催你|定个闹钟|设个闹钟|定个提醒|设个提醒")
TIMED_DO = re.compile(r"提醒|叫你|喊你|叫醒|告诉你|通知你|催你|发你|发给你|找你|帮你|给你|带给你")
VAGUE_DO = re.compile(
    r"(?:等会|待会|一会儿?|回头|晚点|稍后|改天|下次|过会儿?|有空|到时候)\S{0,8}?(?:帮你|给你|告诉你|发你|跟你说|找你|提醒你|叫你|查|补|唱|讲|弄|做)"
)
AGREE = re.compile(r"好|行|嗯|可以|没问题|收到|记下|记住|放心|妥|包在我身上|一定|ok", re.I)
LEAVE = re.compile(
    r"睡了|睡觉了|睡觉去|去睡觉|去睡啦|先睡|要睡了|睡会儿|睡一会|眯一会|躺了|下线了|"
    r"潜水|潜了|先潜|不说了|不聊了|不说话了|闭嘴了|先撤|撤了|溜了|先走了|"
    r"去忙了|忙去了|去吃饭|吃饭去|去洗澡|洗澡去|出门了|"
    r"少说两句|少说几句|少说点|不插嘴|不插话|不理你|不想理你|不理他|不发表情|不发图|不斗图"
)
SECOND = re.compile(r"[你您他她]|大家")
CANCEL_EDIT = re.compile(
    r"不用(?:了|提醒|叫|喊|查|催)|别(?:提醒|叫|喊|催)|取消|算了|不需要|改(?:到|成|为|一下|时间)|推迟|提前|延后|往后|挪到|换个时间|晚点再|早点叫"
)
REQUEST = re.compile(r"提醒我|叫我|喊我|记得|到时候|帮我|告诉我|通知我|催我|别忘了|闹钟|定时|叫醒")
# 「那就不提醒了」「别叫你了」是不做，不是答应做：先去掉再看（他有挂着的事时，取消那条路另外会筛中）
NEG_COMMIT = re.compile(r"不(?:用|再|会|必)?(?:提醒|叫|喊|催)|别(?:再)?(?:提醒|叫|喊|催)")
# （promise-06）它说这件已经做完了（交出了结果）：只在他挂着没说时间的答应时才看
DONE_SAID = re.compile(r"查到了|查好了|查出来了|找到了|问到了|打听到了|弄好了|弄完了|搞定了|做好了|写好了|结果是|答案是")
# 抄的那句其实是「还没做完」：不结案
NOT_DONE = re.compile(r"没(?:有)?(?:查到|查好|找到|问到|弄好|弄完|搞定|做好|写好)|还没|找不到|查不到|问不到")


def _self_leave(b):
    """它说的是自己要走 / 不说 / 不理（说对方的、问句不算）"""
    for m in LEAVE.finditer(b):
        pre, post = b[max(0, m.start() - 3) : m.start()], b[m.end() : m.end() + 2]
        if re.match(r"\s*(?:吗|么|没|\?|？)", post):
            continue  # 「你睡了吗」「潜水了？」是在问
        if SECOND.search(pre):
            continue  # 「你快去睡吧」「你少说两句」「他溜了」说的是别人（「我不理你了」的「你」在词里面，不受影响）
        return True
    return False


def prefilter(bot, user="", has_mine=False, tasks=True, holds=True, has_prom=False):
    """→ (要不要调模型, 为什么)。tasks / holds：到点的事、约束这两块开没开（关着的那块的词不筛，省一次调用）。
    has_prom：他在这个对话里挂着没说时间的答应（promise-06：它说了「查到了 / 结果是」这类话才筛，看是不是兑现了）；
    不给 = 老样子"""
    b, u = str(bot or ""), str(user or "")
    if not b.strip():
        return False, ""
    if holds and _self_leave(b):
        return True, "说了自己要走 / 不说 / 不理 / 不发"
    if not tasks:
        return False, ""
    b2 = NEG_COMMIT.sub(" ", b)
    if COMMIT.search(b2):
        return True, "答应了到点替他做（提醒 / 叫醒 / 催）"
    if has_time(b) and TIMED_DO.search(b2):
        return True, "说了时间、带着要替他做的事"
    if VAGUE_DO.search(b2):
        return True, "没说时间的答应（回头 / 等会 + 要做的事）"
    if REQUEST.search(u) and has_time(u) and AGREE.search(b2):
        return True, "他要它到点做事、它答应了"
    if has_mine and (CANCEL_EDIT.search(u) or CANCEL_EDIT.search(b)):
        return True, "他在改 / 取消挂着的事"
    if has_prom and DONE_SAID.search(b):
        return True, "他挂着没说时间的答应、它说了做完了（查到了 / 结果是…）"
    return False, ""


# ───────── 1b. 句尾的「我去睡了」：不等抽取，马上就算（promise-05）─────────
# 只认这一小类（都在 LEAVE 里：规则先筛一定筛得中，后台照旧去抽、抽回来再纠正），而且得是这段话的最后一句
# （后面只跟着「晚安 / 拜拜 / 明天见 / 你也早点休息 / 表情」这种收尾，或者「半小时后回来」）：
#   睡：我去睡了 / 先睡了 / 睡觉去了 / 要睡了 / 去眯一会儿 / 先睡半小时
#   潜水：先潜了 / 潜水了 / 先潜水 / 潜水二十分钟
#   离开：下线了 / 去吃饭了 / 吃饭去了 / 去洗澡了 / 去忙了 / 先撤了 / 溜了 / 先走了 / 出门了
# 不算的（交给抽取）：带引号的（转述）、问句（要不要我先睡了？/ 我睡了吗）、说别人的（你 / 他 / 大家 / 们 / 都 / 我妈 / 室友）、
# 假设和过去（要是 / 如果 / 刚 / 昨天）、将来的（明天 / 下周 / 待会 / 晚点 / 十二点 + 要走：11-27 复查）、前面是「不 / 没 / 别」、
# 整段里有「不睡 / 睡不着 / 不走」（NOT_LEAVING）、最后一句是别的话。
_LE = r"(?:了|啦|咯|喽|啰)"
_DUR = r"(?:\d+(?:\.\d+)?|半|[一二两三四五六七八九十]+)\s*个?\s*半?\s*(?:分钟|小时|钟头)"
STRONG = (
    ("sleep", re.compile(rf"(?:去|先|要|该|也)*(?:睡觉?去?{_LE}|睡觉去|(?:眯|睡)一?会儿?{_LE}?|(?:眯|睡){_DUR})$")),
    ("lurk", re.compile(rf"(?:去|先|也)*(?:潜水?去?{_LE}|先潜水?|潜水去|潜水?{_DUR})$")),
    ("away", re.compile(rf"(?:去|先|也)*(?:下线{_LE}|去(?:吃饭|洗澡|忙){_LE}|(?:吃饭|洗澡|忙)去{_LE}?|(?:^|我)撤{_LE}|先撤{_LE}?|"
                        rf"溜{_LE}|先溜{_LE}?|先走{_LE}|出门{_LE})$")),
)
_CLAUSE = re.compile(r"[^，,。!！?？…~～；;、()（）\s]+")  # 一句一句地切（「.」不切：「2.5 小时」）
_CLOSING = re.compile(
    r"^(?:晚安+|安安|好梦|做个好梦|拜拜|再见|bye|88+6?|明天见|明早见|回头见|待会见|一会儿?见|等会儿?见|晚点见|下次见|"
    r"先这样|就这样|大家晚安|各位晚安|晚安大家|晚安各位|你们聊|你们继续|大家继续|早点休息|好好休息|你也早点(?:睡|休息)|"
    r"z+|[啦咯喽哦噢呀啊哈嘿嘻哒嘛呜唔嗯]|\[[^\]]{1,6}\]|[^\w])+$",
    re.I,
)
_BACK_IN = re.compile(rf"^(?:大概|大约)?{_DUR}(?:左右)?(?:后|以后|之后)?就?(?:回来|见|再来|再聊|上线)[啦哦呀]*$")
_QUOTES = "「」『』“”\"'‘’《》"
_TRAIL = re.compile(r"(?:z+|[哦噢呀啊哈哒嘛呜唔]|[^\w])+$", re.I)  # 「我去睡了哦～🌙」→「我去睡了」（了 / 啦 / 咯不去掉：要靠它认）
_NOT_SELF = re.compile(r"[你您他她们都]|大家|要是|如果|假如|万一|的话|刚|昨|前天|上次|那天|那时|以前|之前|难道|"
                       r"要不|是不是|能不能|会不会|可不可以|好不好|行不行|该不该|想不想")
_NEG_END = re.compile(r"(?:[不没别甭莫]|不(?:想|要|用|会|能|敢)|没有)$")
# （11-27 复查）带着将来时间的不是「现在就走」：「明天我要出门了」「下周我就要出门了」「十二点我准时下线了」「待会儿就去睡了」
# 「我晚点再睡了」→ 交给抽取（拿不准的一律不算）。只看要走的那几个字前面（pre）：「先睡半小时」「眯一会儿」的时长照算
_LATER = re.compile(
    r"明天|明早|明晚|明儿|明日|后天|明年|下周|下个?(?:星期|礼拜|月)|待会|等会|等下|等一下|一会|过会|晚点|晚些|晚一点|稍后|回头|"
    r"到时候?|改天|下次|下回|几点|[\d零〇一二两三四五六七八九十]+\s*[点:：]|(?:周|星期|礼拜)[一二三四五六日天1-7]"
)
# 说的是别人（「我妈去吃饭了」「我室友睡了」）：也交给抽取
_OTHER = re.compile(r"[妈爸哥姐弟妹爷奶]|老婆|老公|媳妇|对象|男朋友|女朋友|男友|女友|室友|同学|同事|朋友|闺蜜|老板|老师|家人|家里|猫|狗")


def _inside_quote(s, pos):
    """pos 前面有没开完的引号（「他说『好的，我先睡了」这种）"""
    pre = s[:pos]
    pairs = (("「", "」"), ("『", "』"), ("“", "”"), ("‘", "’"), ("《", "》"))
    if any(pre.count(a) > pre.count(b) for a, b in pairs):
        return True
    return pre.count('"') % 2 == 1


def _strong(bot):
    """→ (种类, 原话里说的分钟数 / None, 那一句) / None"""
    s = re.sub(r"<(think|thinking)>.*?</\1>", "", str(bot or ""), flags=re.S | re.I).strip()
    if not s or NOT_LEAVING.search(s):
        return None
    spans = [(m.start(), m.end()) for m in _CLAUSE.finditer(s)]
    mins, i = None, len(spans) - 1
    while i >= 0:  # 从最后往前跳过收尾的话（晚安 / 拜拜 / 表情 / 「半小时后回来」）
        seg = s[spans[i][0]: spans[i][1]]
        if _BACK_IN.match(seg):
            mins = mins or dur(seg)
            i -= 1
        elif _CLOSING.match(seg):
            i -= 1
        else:
            break
    if i < 0:
        return None
    st, en = spans[i]
    clause = s[st:en]
    tail = s[en: spans[i + 1][0]] if i + 1 < len(spans) else s[en:]
    if "?" in tail or "？" in tail or any(q in clause for q in _QUOTES) or _inside_quote(s, st):
        return None  # 问句、转述（引号里的）
    core = _TRAIL.sub("", clause)
    for kind, rx in STRONG:
        m = rx.search(core)
        if not m:
            continue
        pre = core[: m.start()]
        if (SECOND.search(pre) or _NOT_SELF.search(pre) or _NEG_END.search(pre) or _LATER.search(pre) or _OTHER.search(pre)
                or not _self_leave(core)):
            return None
        dm = DUR_SAID.search(m.group(0))
        if dm:
            mins = dur(dm.group(0))
        return kind, mins, clause[:60]
    return None


def strong_leave(bot):
    """（promise-05）机器人这段话的最后一句是它自己说要走的「我去睡了 / 先睡了 / 下线了 / 先潜了 / 去吃饭了」这一类
    → (种类 sleep / away / lurk, 原话里说的分钟数 / None)；不是 / 拿不准 → None（交给后台抽取）"""
    r = _strong(bot)
    return (r[0], r[1]) if r else None


def strong_leave_say(bot):
    """同 strong_leave，另外带上认出来的那一句（记进约束的「它说的」：「我去睡了 晚安」→「我去睡了」）→ (种类, 分钟数, 那一句) / None"""
    return _strong(bot)


# ───────── 2. 抽 ─────────
SYSTEM = """你是记录员：帮一个 QQ 聊天机器人记下它自己说出口、之后要兑现的事，交给程序去执行。
你会看到现在的时间、对方刚说的话、机器人回的话、对方还挂着的事（带编号）。只看「机器人回的话」里机器人自己答应 / 宣布的事。
只输出一个 JSON 对象，不要别的字：{"items": [...]}；没有就输出 {"items": []}。

每一项是下面六种之一：
1. 到点去做的事（机器人答应在某个时间提醒 / 叫 / 告诉对方）：
   {"type": "task", "what": "到点要做什么，写清楚，比如：提醒他交作业", "when": "时间，照抄原话里的说法（原话里有「连续几天 / 一共几次 / 到几号为止」也一起抄上），比如：明天早上8点 / 10分钟后 / 每天晚上11点", "repeat": "每天|工作日|每周|每月|每年|每隔多久（照抄，比如：每2小时），不重复就写空字符串", "via": "对方要求私聊才写 私聊，否则写空字符串", "quote": "机器人原话里答应这件事的那几个字，照抄"}
2. 没说时间的答应（等会帮你查 / 回头告诉你）：
   {"type": "promise", "what": "答应了什么，写清楚", "quote": "照抄"}
3. 取消对方挂着的某件事（对方说不用了，机器人也答应了）：
   {"type": "cancel", "id": 编号, "quote": "照抄"}
4. 改对方挂着的某件事：
   {"type": "edit", "id": 编号, "when": "新的时间，照抄原话；不改时间写空字符串", "shift_min": 推迟写正的分钟数、提前写负的，没有写 0, "what": "新的内容；不改写空字符串", "quote": "照抄"}
5. 机器人说自己接下来一段时间要怎样：
   {"type": "hold", "kind": "sleep|away|lurk|quiet|ignore|nosticker", "minutes": 说了多久就写分钟数，没说写 null, "quote": "照抄"}
   sleep=它去睡觉；away=它离开、去忙、去吃饭、去洗澡；lurk=它潜水、不说话了；quiet=它少说两句、少插嘴；ignore=它不理对方了；nosticker=它不发表情包了
6. 对方挂着的某件「没说时间」的事，机器人在这句话里已经做完了（结果就在这句话里）：
   {"type": "done", "id": 编号, "quote": "机器人原话里给出结果的那几个字，照抄"}

规矩：
- 只算机器人自己要做的。叫对方去做的、跟对方道晚安、叫对方快去睡、转述别人、开玩笑的反话、问句（要不要我提醒你）、假设，都不算。
- 时间只能来自原话（对方的话或机器人的话），不许自己推算或编；原话里没有明确时间的答应写成 promise。
- 只能取消 / 修改「对方挂着的事」里列出来的编号；对不上就不写。
- done 只认「对方挂着的事」里写着「没说时间」的编号；只说了要去做、还没给出结果的，不算。
- ignore 只算不理正在说话的这个人。只说这一次不发表情包的，不算 nosticker。
- 拿不准就不写。"""


def build_prompt(now_text, scene, name, user, bot, mine_lines):
    return (
        f"现在：{now_text}\n"
        f"在哪：{'群聊' if scene == 'group' else '私聊'}\n"
        f"对方（{str(name or '对方')[:20]}）刚说：「{str(user or '')[-300:]}」\n"
        f"机器人回：「{str(bot or '')[:600]}」\n"
        "对方挂着的事：\n" + ("\n".join(mine_lines) if mine_lines else "没有")
    )


RETRY_CLIP = 300  # 再问一次时带上的上一次回答最多几个字


def retry_prompt(prompt, raw):
    """抽取的回答看不懂（parse 给了 None）→ 再问一次的提示（promise-23⑤）：原来的提示 + 截短的上一次回答 + 看不懂在哪。
    只写事实和要的格式，不写示范"""
    prev = re.sub(r"\s+", " ", re.sub(r"<(think|thinking)>.*?</\1>", "", str(raw or ""), flags=re.S | re.I)).strip()
    if len(prev) > RETRY_CLIP:
        prev = prev[:RETRY_CLIP] + "…"
    return (
        f"{prompt}\n\n你上一次的回答（截短）：「{prev}」\n"
        '看不懂：缺 items。只输出一个 JSON 对象 {"items": [...]}，没有就输出 {"items": []}。'
    )


def parse(raw):
    """模型的回答 → items 列表；看不懂 → None"""
    s = re.sub(r"<(think|thinking)>.*?</\1>", "", str(raw or ""), flags=re.S | re.I)
    s = re.sub(r"```(?:json)?", "", s)
    m = re.search(r"\{.*\}|\[.*\]", s, re.S)
    if not m:
        return None
    try:
        js = json.loads(m.group(0))
    except ValueError:
        return None
    if isinstance(js, dict):
        js = js.get("items")
    return js if isinstance(js, list) else None


# ───────── 3. 核对 ─────────
TYPE_ALIAS = {
    "提醒": "task",
    "到点": "task",
    "定时": "task",
    "答应": "promise",
    "取消": "cancel",
    "改": "edit",
    "改时间": "edit",
    "约束": "hold",
    "做完": "done",
    "完成": "done",
    "兑现": "done",
}
KIND_ALIAS = {
    "睡觉": "sleep",
    "睡": "sleep",
    "离开": "away",
    "走开": "away",
    "潜水": "lurk",
    "少说": "quiet",
    "不理": "ignore",
    "不发表情包": "nosticker",
    "不发表情": "nosticker",
}
NOT_LEAVING = re.compile(r"不(?:睡|走|离开|下线|潜|撤|溜)|(?:睡|走|撤)不了|还不睡|睡不着")
NOT_LEAVING_WHY = "说的是不走 / 不睡"  # validate 不认「人不在」的原因（runner 据此撤掉规则先记上的那条，promise-05）
ONE_SHOT = re.compile(r"这轮|这次|这一条|这条|这张|这回")
STICKER_SAY = re.compile(r"表情|图|斗图|贴纸")
DUR_SAID = re.compile(r"(?:\d+(?:\.\d+)?|半|[一二两三四五六七八九十]+)\s*个?\s*半?\s*(?:分钟|分|小时|钟头|天)")
PRIVATE_SAID = re.compile(r"私聊|私信|单独|小窗")


def _norm(s):
    return re.sub(r"[\s\W_]+", "", str(s or "")).lower()


def _bigrams(s):
    return {s[i : i + 2] for i in range(len(s) - 1)}


def said(quote, text):
    """模型抄的那句真在原话里（允许它抄得不太准：四个字以上的，六成的两字词对得上就算）"""
    q, t = _norm(quote), _norm(text)
    if not q:
        return False
    if q in t:
        return True
    if len(q) < 4:
        return False
    qb = _bigrams(q)
    return len(qb & _bigrams(t)) >= 0.6 * len(qb)


def _clean(x, n=120):
    return re.sub(r"\s+", " ", str(x or "")).strip()[:n]


def every_floor(scene=None, min_every=None):
    """（promise-04）每隔多久的最短间隔（分钟）：配置的 min_every（不低于 15，没给按 30）；群里一律至少 60"""
    try:
        floor = max(MIN_EVERY, int(min_every if min_every is not None else 30))
    except (TypeError, ValueError):
        floor = 30
    return max(GROUP_MIN_EVERY, floor) if scene == "group" else floor


def _after_start(due, tz, days=0, months=0):
    """第一次那天的 0 点往后 days 天 / months 个月（「连续 7 天」= 从第一次那天算起的 7 天）"""
    d0 = dt(day_start(due, tz), tz)
    if months:
        m0 = d0.month - 1 + int(months)
        y, m = d0.year + m0 // 12, m0 % 12 + 1
        d0 = d0.replace(year=y, month=m, day=min(d0.day, monthrange(y, m)[1]))
    return (d0 + timedelta(days=int(days))).timestamp()


def _first_due(when, bot, user, now, tz, repeating):
    """第一次是几点：先看模型抄的 when，再看机器人那句、他那句（老规矩）。
    重复的（说了每天 / 每周…，或者「连续 7 天」这种没说每天的）：去掉「连续 7 天 / 一共 3 次 / 到 15 号为止」再算
    （不然「15 号」被当成第一次的日子）；
    一次性的（11-27 复查）：只去掉「连续 / 一共 N 次」这类次数说法，「截止到 / 直到 / 到…为止」那段留着 ——
    「截止到明天晚上 8 点」就是明天 20:00（以前整段去掉、剩下「晚上 8 点」记成今天，提醒提前一两天）；
    去掉以后算不出来，照老样子按原话算"""
    for s in (when, bot, user):
        if not str(s or "").strip():
            continue
        rep = repeating or count_repeats(s)
        due = parse_when(strip_spans(s) if rep else strip_counts(s), None, now, tz)
        if due is None and not repeating:
            due = parse_when(s, None, now, tz)
        if due is not None:
            return due
    return None


def _spans(when, quote, origin, rep, due, now, tz):
    """（promise-04）这件重复的事一共几次 / 到哪天为止 → (重复的种类（「连续 7 天晚上 9 点」没说每天 = 每天）, left, until)。
    只认模型抄的 when / quote 里的「连续几天 / 一共几次 / 到几号为止」，而且原话里也得有一样的（数对得上、日子对得上）"""
    sp = spans_of(f"{when} {quote}", now, tz)
    if sp:
        osp = spans_of(origin, now, tz)
        sp = {k: v for k, v in sp.items() if osp.get(k) == v}
    if not rep and sp:
        rep = "daily" if "days" in sp else "weekly" if "weeks" in sp else "monthly" if "months" in sp else None
    left = until = None
    if not rep:
        return None, None, None
    days, weeks, months, times = (sp.get(k) for k in ("days", "weeks", "months", "times"))
    if times:
        left = times
    elif days and rep in ("daily", "weekdays"):
        left = days
    elif weeks and rep == "weekly":
        left = weeks
    elif months and rep == "monthly":
        left = months
    elif days or weeks or months:
        until = _after_start(due, tz, days=(days or 0) + 7 * (weeks or 0), months=months or 0)
    if sp.get("until"):
        until = min(until, sp["until"]) if until else sp["until"]
    return rep, left, until


def validate(items, bot, user, now, tz=None, mine=(), proms=(), scene=None, min_every=None):
    """模型抽出来的 → (要做的动作, 不要的 [(那项, 为什么, 要不要告诉模型)])。
    mine：对方自己挂着的编号（取消 / 改只认这些）；
    proms：他自己在这个对话里挂着的「没说时间的答应」的编号（done 只认这些；不给 = done 一律不认，老调用方不变）；
    scene / min_every：（promise-04）在群里还是私聊、配置的最短间隔（分钟）—— 每隔多久的事间隔不够就不记、告诉模型"""
    acts, rej = [], []
    origin = f"{user or ''} {bot or ''}"
    mine = {int(x) for x in mine or ()}
    proms = {int(x) for x in proms or ()}
    for it in list(items or [])[:6]:
        if not isinstance(it, dict):
            rej.append((it, "格式不对", False))
            continue
        typ = str(it.get("type") or "").strip().lower()
        typ = TYPE_ALIAS.get(typ, typ)
        quote = _clean(it.get("quote"), 80)
        if typ in ("task", "promise", "hold", "done") and not said(quote, bot):
            rej.append((it, "它抄的那句在机器人的话里找不到", False))
            continue
        if typ == "task":
            what = _clean(it.get("what"))
            if not what:
                rej.append((it, "没写到点做什么", False))
                continue
            when = _clean(it.get("when"), 60)
            rep_said = _clean(it.get("repeat"), 30)
            if not has_time(origin):
                # 原话里根本没说时间（模型自己编的）→ 不当成到点的事，当成没说时间的答应
                acts.append({"op": "promise", "what": what, "quote": quote, "why": "原话里没说时间"})
                continue
            # （promise-04）每隔多久：模型写的（when / repeat 里的）得是原话里说过的那个间隔，不然照下面的老路算（只做一次）
            every = interval_of(when) or interval_of(rep_said)
            if every and every not in intervals(origin):
                every = None
            if every:
                floor = every_floor(scene, min_every)
                if every < floor:
                    rej.append((it, f"间隔太短（{every_text(every)}；{'群里' if scene == 'group' else ''}最少每 {floor} 分钟）", True))
                    continue
                start = parse_when(strip_spans(strip_interval(when)), None, now, tz) if when else None  # 「从下午 3 点开始每两小时」
                due = start if start is not None else now + every * 60  # 没说从几点开始：从现在起隔一个间隔
                rep = "interval"
            else:
                rep = repeat_of(rep_said) or repeat_of(when)
                due = _first_due(when, bot, user, now, tz, bool(rep))
                if due is None:
                    rej.append((it, f"时间没看懂（{when or '没写'}）", True))
                    continue
                if rep and repeat_of(origin) != rep:
                    rep = None  # 原话里没说「每天 / 每周」→ 只做一次（不然模型多写一个字就天天发）
            if due < now - 60:
                rej.append((it, "那个时间已经过了", True))
                continue
            if due > now + 400 * 86400:
                rej.append((it, "时间太远了", True))
                continue
            rep, left, until = _spans(when, quote, origin, rep, due, now, tz)
            if until and until <= due:
                rej.append((it, "截止的那天已经过了（第一次就在截止以后）", True))
                continue
            via = "private" if "私" in str(it.get("via") or "") and PRIVATE_SAID.search(origin) else ""
            act = {
                "op": "task",
                "what": what,
                "due": due,
                "repeat": rep,
                "via": via,
                "quote": quote,
                "when": when,
                "dom": dom_of(strip_spans(when)) if rep in ("monthly", "yearly") else None,
            }
            if rep == "interval":
                act["every"] = every
            if left:
                act["left"] = int(left)
            if until:
                act["until"] = float(until)
            acts.append(act)
        elif typ == "promise":
            what = _clean(it.get("what"))
            if not what:
                rej.append((it, "没写答应了什么", False))
                continue
            acts.append({"op": "promise", "what": what, "quote": quote})
        elif typ in ("cancel", "edit"):
            n = ref_num(it.get("id") if it.get("id") is not None else it.get("n"))
            if n is None or n not in mine:
                rej.append((it, f"编号 {it.get('id')} 不是他挂着的", False))
                continue
            if typ == "cancel":
                acts.append({"op": "cancel", "n": n, "quote": quote})
                continue
            when = _clean(it.get("when"), 60)
            due = None
            if when:
                if not has_time(origin):
                    rej.append((it, "新的时间原话里没说", False))
                    continue
                due = parse_when(when, None, now, tz)
                if due is None:
                    rej.append((it, f"新的时间没看懂（{when}）", True))
                    continue
            try:
                shift = float(it.get("shift_min") or 0)
            except (TypeError, ValueError):
                shift = 0.0
            if shift and (abs(shift) > 7 * 1440 or not DUR_SAID.search(origin)):
                shift = 0.0  # 推迟多久原话里没说 → 不推
            what = _clean(it.get("what"))
            if due is None and not shift and not what:
                rej.append((it, "没说改成什么", False))
                continue
            acts.append({"op": "edit", "n": n, "due": due, "shift": shift, "what": what, "quote": quote})
        elif typ == "hold":
            kind = str(it.get("kind") or "").strip().lower()
            kind = KIND_ALIAS.get(kind, kind)
            if kind not in KINDS:
                rej.append((it, f"不认识的约束「{kind}」", False))
                continue
            if kind in GONE and NOT_LEAVING.search(quote):
                rej.append((it, NOT_LEAVING_WHY, False))
                continue
            if kind == "nosticker" and (ONE_SHOT.search(quote) or not STICKER_SAY.search(quote)):
                rej.append((it, "只说这一次、或者没提表情包", False))
                continue
            mins = it.get("minutes")
            mins = dur(mins) if mins not in (None, "", 0, "0", "null") else None
            if mins and not DUR_SAID.search(str(bot or "")):
                mins = None  # 它没说多久、模型自己写了个数 → 按默认
            acts.append({"op": "hold", "kind": kind, "minutes": mins, "quote": quote})
        elif typ == "done":
            # （promise-06）编号得是他自己挂着的没说时间的那件；机器人那句里得真有「查到了 / 结果是」这类话；抄的那句不能是「还没查到」
            n = ref_num(it.get("id") if it.get("id") is not None else it.get("n"))
            if n is None or n not in proms:
                rej.append((it, f"编号 {it.get('id')} 不是他挂着的没说时间的答应", False))
                continue
            if not DONE_SAID.search(str(bot or "")) or NOT_DONE.search(quote):
                rej.append((it, "机器人这句没说做完了", False))
                continue
            acts.append({"op": "done", "n": n, "quote": quote})
        else:
            rej.append((it, f"不认识的种类「{typ}」", False))
    return acts, rej


# ───────── 4. 没记上的原因归类（promise-13：「最近发生的」里 reject 事件的 cat，面板 / 体检按它分类）─────────
# 按顺序认，先认先得：「编号 3 不是他挂着的」里也有「挂着」，得排在「他已经挂着 5 件」前面
REJECT_CATS = (
    ("时间没看懂", "when"),  # 时间没看懂 / 新的时间没看懂
    ("间隔太短", "every"),  # （promise-04）每隔多久的间隔不够（最短 30 分钟、群里 60 分钟）
    ("已经过了", "past"),
    ("太远", "far"),
    ("找不到", "quote"),  # 它抄的那句在机器人的话里找不到
    ("不是他挂着的", "id"),
    ("今天已经答应", "daily"),  # 每人每天的件数满了
    ("挂着", "full"),  # 每人同时挂着的件数满了
    ("给谁", "who"),
)


def reject_cat(why):
    """核对没通过 / 记不上的原因（validate、Table.add_task 给的那句话）→ 种类：
    when 时间没看懂 / every 间隔太短 / past 时间已经过了（含截止的那天已经过了）/ far 太远 / quote 抄的话对不上 / id 编号不是他的 /
    daily 今天满了 / full 挂满了 / who 不知道给谁 / check 别的（格式不对、缺字段、说的是不睡……）"""
    s = str(why or "")
    for k, c in REJECT_CATS:
        if k in s:
            return c
    return "check"

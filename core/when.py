# -*- coding: utf-8 -*-
"""「明早 8 点」「半小时后」「每周三晚上」→ 时间戳（纯函数，不依赖 AstrBot）。

模型只负责把原话里的时间说法抄出来，算成几点是这里的事：模型算日期、算星期常出错，
规则算得准、还能单测。说不清的（「等会」「回头」「看心情」）一律返回 None —— 不记，比记错强。

跟作者自己机器人里原来的那版比多了三处（都有单测）：
  - 「1 小时 30 分钟后」整段相加（以前只认到「30 分钟后」）；光写「10 分钟」「过半小时」也算从现在起。
  - 光说「8 点 / 12 点半」（或者「今天 8 点」）取最近的将来：下午说「8 点」= 今晚 8 点；晚上 10 点说「12 点」= 半夜 0 点、
    不是明天中午；下午说「今天 8 点」= 今晚 8 点（以前算成已经过了、不记）。
  - 「快一点」「一点点」里的「一点」不当成 1 点。

（11-10 v0.1.1 审查 VP1-16）以前认不全的说法不是「不记」，而是把没看懂的那半截悄悄扔掉、剩下的照常算：
「下个月 5 号」记成这个月 5 号、「周末早上 9 点」记成明早、「三天后早上 8 点」记成三天后的此刻、「下个月第二个周五」记成这周五。
现在：下个月 / 这个月几号、月底、周末、N 天后 + 几点、明年 / 今年 + 几月几号 落到对的那天；
句子里还有没用上的日子词（下周、上周三、月初、第二个周五、国庆节、3 个月后……）→ 一律 None，不拿剩下的半截凑一个日子。

（11-27 promise-04）每隔多久、一共几次、到哪天为止：
  - interval_of：「每隔 30 分钟」「每两小时」「每隔一个半小时」「每个半小时」「每小时」→ 分钟数（repeat = interval）；
    只认分钟 / 小时 / 刻钟（「每两天」「每隔一周」不算间隔）；「两三个小时」「1 到 2 小时」「几分钟」这种说不清的 → None；
  - spans_of：「连续 7 天」「连续 4 周」「连续 3 个月」「一共 3 次」「到 15 号为止」「直到下周五」→ 次数 / 截止
    （截止 = 那一天结束；表里存「那天的第二天 0 点」）；strip_spans / strip_interval 把这几段从时间说法里去掉再算第一次是几点
    （不然「到 15 号为止」的「15 号」会被当成第一次的日子）；
  - next_interval：间隔重复的下一次（按 due + k × 间隔 算，不一圈一圈地加）；in_night / night_end：夜里（hold 的
    night_from ~ wake_hour）的那几次顺延到起床（wake_hour 点整）；repeat_text / left_text：「每 2 小时」「还剩 3 次」「到 11-15 为止」。
  不做法定节假日（「工作日」照旧是周一到周五）。
"""

import re
import time
from calendar import monthrange
from datetime import timedelta

from .clock import BEIJING, dt

_FW = str.maketrans("０１２３４５６７８９：－／．　", "0123456789:-/. ")
_CN = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
WD = re.compile(r"(下下个?|下个?|这个?|本)?(?:周|星期|礼拜)([1-7日天])")
# （11-10 v0.1.1 审查 VP1-16）周末 = 那一周的周六（过了就周日）；下个月 / 这个月几号、月底；N 天后 + 几点
WKND = re.compile(r"(下下个?|下个?|这个?|本)?(?:周|星期|礼拜)末")
MON_REL = re.compile(r"(下下|下|这|本)\s*个?\s*月(?:份)?\s*的?\s*(?:(\d{1,2})\s*[号日](?![楼线房后内])(?!\d(?!\d?\s*[:点時时]))|月?\s*([底末]))")
MON_END = re.compile(r"(?<!\d)(?<!\d\s)月\s*[底末]")
YEAR_REL = re.compile(r"(今|明|后)年\s*的?\s*$")
_CLOCK = re.compile(r"(?<![快慢多少好大小轻重近远有这那])\d{1,2}\s*[:点時时](?!点)")
# 「周五8点」「周五八点」换成数字会连成「周58点」（以前读成 58 点 → 不记）：先在周几和钟点中间隔开
_WD_GAP = re.compile(r"((?:周|星期|礼拜)[一二三四五六日天])(?=[\d零〇一二两三四五六七八九十])")
_PART_STRICT = re.compile(r"凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里|半夜")
_DATEISH = re.compile(r"(?:周|星期|礼拜)[1-7日天末]|\d{1,2}\s*[号日]|\d{1,2}\s*[-/.月]\s*\d{1,2}|月\s*[底末]")
# 算不出来的日子词：句子里有就不记（不拿剩下的半截凑一个日子）
_NOPE = re.compile(
    r"上上?\s*1?\s*个?\s*(?:周|星期|礼拜|月)"  # 上周三 / 上个月
    r"|(?:下下?|这|本)\s*1\s*个?\s*(?:周|星期|礼拜|月)"  # 「下一个周三」是这周三还是下周三说不准
    r"|[去前]年|年\s*[初中底末]|月\s*[初中]|[上中下]旬"
    r"|第\s*\d+\s*个?\s*(?:周|星期|礼拜|月|天|日|工作日)"  # 第二个周五
    r"|(?:\d+|半|几)\s*个?\s*(?:月|年)\s*(?:以后|之后|过后|后|内)|\d+\s*日\s*(?:以后|之后|过后|后|内)"  # 3 个月后 / 半年后 / 3 日后
    r"|昨天|昨晚|昨日|前天|前晚|双休"
    r"|国庆|元旦|春节|除夕|过年|元宵|清明|端午|中秋|重阳|圣诞|情人节|儿童节|劳动节"
)
# 认得、但得跟别的词配上才算得出来的：没配上（没被上面那几条用掉）就不记
_LEFT = re.compile(
    r"(?:下下?|这|本)\s*个?\s*(?:周|星期|礼拜|月)"  # 下周（没说周几）/ 下个月（没说几号）
    r"|[明后]年"  # 明年（没说几月几号）
    r"|(?<![\d./-])\d{1,2}\s*月(?:份)?(?!\s*\d)"  # 12 月（没说几号）
    r"|月\s*[底末]|(?:周|星期|礼拜)末"
)
DAYS = (
    ("大后天", 3),
    ("后天", 2),
    ("明天", 1),
    ("明早", 1),
    ("明晚", 1),
    ("明儿", 1),
    ("明日", 1),
    ("今天", 0),
    ("今早", 0),
    ("今晚", 0),
    ("今夜", 0),
    ("今日", 0),
)
# （11-10 v0.1.1）「15 号 8 点」：号后面紧跟着钟点的也认（以前后面一有数字就不认，剩下的「8 点」被记成今天）
DOM = re.compile(r"(?<![\d:./-])(\d{1,2})\s*[号日](?![楼线房后内])(?!\d(?!\d?\s*[:点時时]))")
PARTS = (("早", 8), ("上午", 9), ("中午", 12), ("下午", 15), ("傍晚", 18), ("晚", 20), ("夜", 22), ("凌晨", 1))
PART_WORDS = re.compile(r"早|上午|中午|下午|傍晚|晚|夜|凌晨")

# 一段时长：「10 分钟」「1 个半小时」「半天」「两周」「一刻钟」
_UNIT = r"(?:分钟|分|小时|钟头|刻钟|天|周|星期|礼拜)"
_ONE = r"(?:(?:\d+(?:\.\d+)?)\s*个?\s*半?|半)\s*个?\s*" + _UNIT
_DURS = r"(" + _ONE + r"(?:\s*零?\s*" + _ONE + r")*)"
# 前面紧挨着数字 / 点 / 冒号的不算（「8 点 30 分以后」是钟点，不是 30 分钟后）
_REL = re.compile(r"(?<![\d点:時时.])" + _DURS + r"\s*(?:以后|之后|过后|以内|之内|后|内)")
_PASS = re.compile(r"过\s*" + _DURS)
_BARE = re.compile(r"^\s*(?:再|大概|大约|差不多)?\s*" + _DURS + r"\s*(?:左右|吧|啊|哦|嗯)?\s*$")
_UNIT_MIN = {"分钟": 1, "分": 1, "小时": 60, "钟头": 60, "刻钟": 15, "天": 1440, "周": 10080, "星期": 10080, "礼拜": 10080}
_DUR_SEG = re.compile(r"(\d+(?:\.\d+)?)?\s*个?\s*(半)?\s*个?\s*(分钟|分|小时|钟头|刻钟|天|周|星期|礼拜)")

REPEATS = [
    ("工作日", "weekdays"),
    ("weekday", "weekdays"),
    ("每周", "weekly"),
    ("每星期", "weekly"),
    ("每礼拜", "weekly"),
    ("weekly", "weekly"),
    ("每月", "monthly"),
    ("每个月", "monthly"),
    ("monthly", "monthly"),
    ("每年", "yearly"),
    ("yearly", "yearly"),
    ("每天", "daily"),
    ("天天", "daily"),
    ("每日", "daily"),
    ("每晚", "daily"),
    ("每早", "daily"),
    ("每天早上", "daily"),
    ("daily", "daily"),
]
REPEAT_TEXT = {"daily": "每天", "weekdays": "工作日", "weekly": "每周", "monthly": "每月", "yearly": "每年"}

# 原话里有没有说清楚什么时候（「5 分钟后」「明早 8 点」「今晚」「周三」「每天」）——「回头」「一会儿」「醒了」不算。
# 模型写的时间、原话里却没有 → 不当成到点的事（模型不许自己编时间）
CLEAR_TIME = re.compile(
    r"(?<![快慢多少好大小轻重近远有差这那早晚])\d{1,2}\s*[:：点](?!点)"
    r"|(\d+(\.\d+)?|半|几)\s*个?\s*(秒钟?|分钟|小时|钟头|刻钟)"
    r"|\d+\s*天(以?后|之后)|今晚|今早|今天(早上|上午|中午|下午|傍晚|晚上)|明早|明晚|明天|明儿|明日|后天"
    r"|(下下|下个?|这个?|本)?(周|星期|礼拜)[1-7日天一二三四五六]|\d{1,2}\s*[-/月]\s*\d{1,2}"
    r"|(?<![\d.])\d{1,2}\s*[号日](?![子常记])"
    r"|每天|每晚|每早|每周|每星期|每月|每年|工作日"
    r"|每\s*(?:隔\s*)?(?:个\s*)?(?:小时|钟头)"  # （promise-04）「每小时」「每个小时」：没带数也是说清楚了的间隔
)


# 口头的「待会 / 晚点 / 过两天」不是时间：先去掉再看剩下的（「晚点」里的「晚」会被当成晚上 8 点、「过两天」会被当成 2 天后）
VAGUE = re.compile(
    r"过两天|过几天|晚一点|晚点|晚些|早一点|早点|等一会儿?|等会儿?|待会儿?|一会儿?|回头|改天|稍后|过会儿?|有空|找时间|下次|下回"
)


def zh_digits(s):
    """「八点半」→「8点半」、「十二」→「12」、「两个」→「2个」"""

    def conv(m):
        t = m.group(0)
        if "十" not in t:
            return "".join(str(_CN[c]) for c in t)
        a, _, b = t.partition("十")
        return str((_CN.get(a[-1:], 1) if a else 1) * 10 + (_CN.get(b[:1], 0) if b else 0))

    return re.sub(r"[零〇一二两三四五六七八九十]+", conv, s)


_YD_PRE = ("凌晨", "早上", "上午", "中午", "下午", "晚上", "夜里", "半夜", "今天", "明天", "后天", "今晚", "明晚", "今早",
           "明早", "到", "在", "是", "于", "周", "号", "日", "点", ":", "：")
_YD_POST = re.compile(r"\s*(?:半|一刻|三刻|钟|零|[0-9]|[一二三四五]?十?[一二三四五六七八九]?\s*分)")


def _tame(s):
    """「快一点」「少说一点」「一点也不」里的「一点」不是 1 点：换成「一些」。
    前面是早晚 / 哪天 / 「到」「在」、或者后面跟着「半 / 刻 / 钟 / 几分」、或者在开头的，才当成钟点"""
    out, last = [], 0
    for m in re.finditer("一点", s):
        pre, post = s[: m.start()].rstrip(), s[m.end() :]
        numeral = bool(pre) and (pre[-1].isdigit() or pre[-1] in "零〇一二两三四五六七八九十")  # 「十一点」「二十一点」
        if pre and not numeral and not pre.endswith(_YD_PRE) and not _YD_POST.match(post):
            out.append(s[last : m.start()] + "一些")
            last = m.end()
    return "".join(out) + s[last:]


def norm(s):
    return zh_digits(_tame(str(s or "").translate(_FW))).strip()


def _num(x):
    if isinstance(x, bool) or x is None:
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        m = re.search(r"\d+(?:\.\d+)?", str(x))
        if not m:
            return None
        v = float(m.group(0))
    return v if 0 < v < 1e7 else None


def dur(x):
    """多久 → 分钟：「1小时」「2个小时」「半小时」「一个半小时」「1小时30分钟」「两天」「30」；看不懂 → None"""
    if not isinstance(x, str):
        return _num(x)
    s = norm(x)
    ms = [m for m in _DUR_SEG.finditer(s) if m.group(1) or m.group(2)]
    if ms:
        v = sum((float(m.group(1) or 0) + (0.5 if m.group(2) else 0)) * _UNIT_MIN[m.group(3)] for m in ms)
        return v if 0 < v < 1e7 else None
    return _num(s) if re.fullmatch(r"\s*\d+(?:\.\d+)?\s*", s) else None


def has_time(text):
    s = str(text or "")
    return bool(s.strip()) and bool(CLEAR_TIME.search(norm(s)) or CLEAR_TIME.search(s))


def repeat_of(x):
    """「每天」「工作日」「每周三」→ daily / weekdays / weekly …；不重复 → None"""
    s = str(x or "").strip().lower()
    if not s or s in ("不重复", "一次", "once", "no", "none", "false", "null"):
        return None
    if s in REPEAT_TEXT:
        return s
    return next((v for k, v in REPEATS if k in s), None)


def dom_of(at):
    """at 里单独写的「几号」→ 那个数（「每月 31 号」排到 30 天的月份也记得是 31 号）"""
    s = norm(at)
    m = DOM.search(s)
    if m:
        return int(m.group(1))
    return 31 if MON_END.search(s) else None  # （11-10 v0.1.1）「每月月底」= 每个月最后一天（按 31 号记，小月用月底）


def _relative(s):
    """从现在起多少分钟（「10 分钟后」「过半小时」「1 小时 30 分钟后」「两个钟头」）；不是 → None"""
    for rx in (_REL, _PASS, _BARE):
        m = rx.search(s)
        if m:
            v = dur(m.group(1))
            if v:
                return v
    if re.search(r"半(个)?小时(以?后|之后)", s):
        return 30.0
    return None


def _rel_days(s):
    """（11-10 v0.1.1 审查 VP1-16）「三天后早上 8 点」「一周后晚上」：整天数的「几天后」后面还跟着钟点 / 时段。
    → None：不是这种（光说「3 天后」「10 分钟后」，照旧从现在起算）
    → (天数, 去掉「几天后」剩下的)；后面跟的是另一个日子（「两周后的周三」）→ (None, "")：两头对不上，不记"""
    for rx in (_REL, _PASS):
        m = rx.search(s)
        if not m or not dur(m.group(1)):
            continue
        segs = [x for x in _DUR_SEG.finditer(m.group(1)) if x.group(1) or x.group(2)]
        whole = bool(segs) and all(
            x.group(3) in ("天", "周", "星期", "礼拜") and not x.group(2) and x.group(1) and float(x.group(1)).is_integer() for x in segs
        )
        if not whole or re.search(r"内\s*$", m.group(0)):
            return None
        left = s[: m.start()] + " " + s[m.end() :]
        if _DATEISH.search(left):
            return None, ""
        if not (_CLOCK.search(left) or _PART_STRICT.search(left)):
            return None
        if any(w in left for w, _ in DAYS):
            return None, ""  # 「三天后…明天 8 点」：钟点说的是哪一天分不清
        return int(round(dur(m.group(1)) / 1440)), left
    return None


def _add_months(y, m, k):
    m0 = (m - 1) + k
    return y + m0 // 12, m0 % 12 + 1


def parse_when(at=None, mins=None, now=None, tz=None):
    """时间的说法 → 时间戳（按 tz 算）；看不懂 / 说不清 / 说的那天已经过了 → None。
    mins：几分钟后（数字或「半小时」）；at：「21:00」「九点半」「明天上午十点」「后天晚上 9 点」「11-12 18:00」
    「2026-11-12 18:00」「下周四晚上」「周五」「每月 15 号」「10 分钟后」…"""
    now = float(now if now is not None else time.time())
    tz = tz or BEIJING
    if mins not in (None, "", 0, "0") and not isinstance(mins, bool):
        m = dur(mins)
        if m:
            return now + max(0.5, m) * 60
    s = norm(_WD_GAP.sub(r"\1 ", VAGUE.sub(" ", str(at or ""))))  # （11-10 v0.1.1）_WD_GAP：「周五8点」别连成「周58点」
    if not s:
        return None
    # 「8 点一刻 / 三刻」= 8:15 / 8:45；「差一刻 9 点」= 8:45（不然「1 刻」的 1 会被当成分钟）
    s = re.sub(r"([点時时])\s*过\s*(?=[123]\s*刻)", r"\1", s)
    s = re.sub(
        r"差\s*1\s*刻\s*(\d{1,2})\s*([点時时])|(\d{1,2})\s*([点時时])\s*差\s*1\s*刻",
        lambda m: f"{(int(m.group(1) or m.group(3)) - 1) % 24}{m.group(2) or m.group(4)}45",
        s,
    )
    s = re.sub(r"([点時时])\s*([123])\s*刻(?!钟)", lambda m: m.group(1) + {"1": "15", "2": "30", "3": "45"}[m.group(2)], s)
    rel = _relative(s)
    rel_days = None
    if rel is not None:
        rd = _rel_days(s)  # （11-10 v0.1.1）「三天后早上 8 点」= 三天后那天的 8 点，不是三天后的此刻
        if rd is None:
            return now + max(0.5, rel) * 60
        rel_days, s = rd
        if rel_days is None:
            return None
    if _NOPE.search(s):
        return None  # （11-10 v0.1.1）有算不出来的日子词：不记
    # 「明早 8.30」是 8:30，不是 8 月 30 号（前面有早晚 / 哪天 / 周几才这么认）
    hm = re.search(r"(?<![\d.:/-])(\d{1,2})\.(\d{2})(?![\d.:/\-号日])", s)
    pre = s[: hm.start()] if hm else ""
    if (
        hm
        and int(hm.group(1)) <= 23
        and int(hm.group(2)) < 60
        and not re.search(r"\d\s*[:点時时]", s[: hm.start()] + s[hm.end() :])
        and (re.search(r"早|晚|上午|下午|中午|凌晨|夜", pre) or any(w in pre for w, _ in DAYS) or WD.search(pre))
    ):
        s = s[: hm.start()] + f"{hm.group(1)}:{hm.group(2)}" + s[hm.end() :]
    base = dt(now, tz)
    y = mo = d = dom = None
    mday = moff = None  # （11-10 v0.1.1）下个月 / 这个月的几号（"end" = 月底）、隔几个月
    mfix = False
    year_given = False
    mm = re.search(r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})", s)
    if mm:
        y, mo, d, year_given = int(mm.group(1)), int(mm.group(2)), int(mm.group(3)), True
        rest = s[: mm.start()] + " " + s[mm.end() :]
    else:
        mm = re.search(r"(?<![\d:])(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*[日号]?(?![\d:])", s)
        if mm:
            mo, d = int(mm.group(1)), int(mm.group(2))
            rest = s[: mm.start()] + " " + s[mm.end() :]
            yq = YEAR_REL.search(s[: mm.start()])  # （11-10 v0.1.1）「明年 12 月 25 号」：以前不看「明年」
            if yq:
                y, year_given = base.year + "今明后".index(yq.group(1)), True
                rest = s[: yq.start()] + " " + s[mm.end() :]
        else:
            mr = MON_REL.search(s)  # （11-10 v0.1.1）「下个月 5 号」「这个月底」「月底」
            me = None if mr else MON_END.search(s)
            dm = None if (mr or me) else DOM.search(s)
            if mr:
                moff, mfix = {"下下": 2, "下": 1}.get(mr.group(1), 0), True
                mday = int(mr.group(2)) if mr.group(2) else "end"
            elif me:
                moff, mday = 0, "end"
            dom = int(dm.group(1)) if dm else None
            hit = mr or me or dm
            rest = s[: hit.start()] + " " + s[hit.end() :] if hit else s
    wk = WKND.search(rest)
    if _LEFT.search(WKND.sub(" ", WD.sub(" ", rest, 1), 1)):
        return None  # （11-10 v0.1.1）「下周」没说周几、「下个月」没说几号、「明年」没说几月几号……：不记
    dated = mo is not None or dom is not None or mday is not None or rel_days is not None  # 说了哪天（周几 / 今明后天另看）
    tm = re.search(r"(?<![快慢多少好大小轻重近远有这那])(\d{1,2})\s*[:点時时](?!点)\s*(\d{1,2})?\s*(半|一刻|1刻|三刻|3刻)?", rest)
    hh = mi = None
    night = False  # 「晚上 1 点」「今晚 3 点」= 那天夜里 = 日历上的第二天凌晨
    plain = False  # 没说早晚、没说日期 / 周几（光说「8 点」，或者「今天 8 点」）
    if tm:
        hh, mi = int(tm.group(1)), int(tm.group(2) or 0)
        mi = {"半": 30, "一刻": 15, "1刻": 15, "三刻": 45, "3刻": 45}.get(tm.group(3) or "", mi)
    if hh is not None:
        if re.search(r"凌晨", rest) and hh == 12:
            hh = 0
        elif re.search(r"晚上|半夜|夜里|今晚|明晚", rest) and hh == 12:
            hh = 24  # 晚上 12 点 = 半夜（第二天 00:00）
        elif hh <= 4 and re.search(r"晚|夜", rest) and not re.search(r"傍晚|下午", rest):
            night = True  # 0~4 点不加 12（「晚上一点」不是下午一点）
        elif re.search(r"下午|晚上|傍晚|今晚|明晚|夜里|晚", rest) and hh < 12:
            hh += 12
        elif re.search(r"中午", rest) and hh < 11:
            hh += 12
        plain = not dated and not wk and not WD.search(rest) and not PART_WORDS.search(rest)
    else:  # 只说了哪天：按说的时段，没说时段就早上 9 点；连哪天都没说（「看心情」）→ 看不懂
        part = next(((h, 0) for w, h in PARTS if w in rest), None)
        if part is None and not dated and not wk and not WD.search(rest) and not any(w in rest for w, _ in DAYS):
            return None
        hh, mi = part or (9, 0)
    if not (0 <= hh <= 24 and 0 <= mi < 60):
        return None
    extra = 1 if hh == 24 or night else 0
    hh %= 24
    try:
        if rel_days is not None:  # （11-10 v0.1.1）N 天后的那天 + 说的钟点
            t = (base + timedelta(days=rel_days + extra)).replace(hour=hh, minute=mi, second=0, microsecond=0)
            return t.timestamp()
        if mday is not None:  # （11-10 v0.1.1）下个月 / 这个月几号、月底；没有那天的月份用月底（跟光说「31 号」一个规矩）
            if mday != "end" and not 1 <= mday <= 31:
                return None
            t = None
            for k in (moff, moff + 1):
                yy, m2 = _add_months(base.year, base.month, k)
                last = monthrange(yy, m2)[1]
                t = base.replace(
                    year=yy, month=m2, day=last if mday == "end" else min(mday, last), hour=hh, minute=mi, second=0, microsecond=0
                ) + timedelta(days=extra)
                if t.timestamp() >= now - 60:
                    return t.timestamp()
                if mfix:
                    return None  # 说了「这个月」、已经过了：不挪到下个月
            return t.timestamp()  # 光说「月底」、今天就是月底还过了点 → 下个月的月底
        if mo is not None:
            t = base.replace(year=y or base.year, month=mo, day=d, hour=hh, minute=mi, second=0, microsecond=0)
            t += timedelta(days=extra)
            if t.timestamp() < now - 60:
                if year_given:
                    return None
                t = t.replace(year=t.year + 1)  # 「1-5」说的是明年一月
            return t.timestamp()
        if dom is not None:  # 「31 号」：这个月的那天，过了就下个月；没有那天的月份用月底
            if not 1 <= dom <= 31:
                return None
            yy, m2 = base.year, base.month
            t = None
            for _ in range(2):
                t = base.replace(
                    year=yy, month=m2, day=min(dom, monthrange(yy, m2)[1]), hour=hh, minute=mi, second=0, microsecond=0
                ) + timedelta(days=extra)
                if t.timestamp() >= now - 60:
                    break
                yy, m2 = (yy + 1, 1) if m2 == 12 else (yy, m2 + 1)
            return t.timestamp()
        w = WD.search(rest)
        if w:
            target = 7 if w.group(2) in "日天" else int(w.group(2))
            p = w.group(1) or ""
            if p.startswith("下下"):
                delta = (7 - base.weekday()) + 7 + (target - 1)
            elif p.startswith("下"):
                delta = (7 - base.weekday()) + (target - 1)
            else:
                delta = (target - 1 - base.weekday()) % 7
            t = (base + timedelta(days=delta + extra)).replace(hour=hh, minute=mi, second=0, microsecond=0)
            if t.timestamp() < now - 60:
                t += timedelta(days=7)
            return t.timestamp()
        if wk:  # （11-10 v0.1.1）周末 = 周六，周六那个点过了就周日；光说「周末」两天都过了 → 下一个周六；「这周末」过了 → 不记
            p = wk.group(1) or ""
            sat = base + timedelta(days=5 - base.weekday())
            for k in (14,) if p.startswith("下下") else (7,) if p.startswith("下") else (0, 1) if p else (0, 1, 7):
                t = (sat + timedelta(days=k + extra)).replace(hour=hh, minute=mi, second=0, microsecond=0)
                if t.timestamp() >= now - 60:
                    return t.timestamp()
            return None
        shift = next((n for w2, n in DAYS if w2 in rest), None)
        if night and base.hour < 5:
            extra = 0  # 凌晨说的「今晚 / 晚上 3 点」= 今天凌晨 3 点（一天 5 点才算完）
        elif shift and base.hour < 5:  # 凌晨三四点说「明早」= 睡醒以后的那个白天 = 日历上的今天
            t1 = (base + timedelta(days=shift - 1 + extra)).replace(hour=hh, minute=mi, second=0, microsecond=0)
            if t1.timestamp() > now + 60:
                shift -= 1
        t = (base + timedelta(days=(shift or 0) + extra)).replace(hour=hh, minute=mi, second=0, microsecond=0)
        if plain and shift in (None, 0) and 1 <= hh <= 12 and not extra:
            # 光说「8 点 / 12 点半」、或者「今天 8 点」：早上那个、晚上那个（12 点的晚上那个 = 半夜 0 点）、
            # （光说点钟的还有）明天早上那个 —— 取最近的将来。下午说「8 点」= 今晚；22 点说「12 点」= 半夜不是明天中午；
            # 下午说「今天 8 点」= 今晚 8 点；晚上 9 点以后说「今天 8 点」→ 都过了，不记
            cands = [t, t + timedelta(hours=12)] + ([t + timedelta(days=1)] if shift is None else [])
            return next((c.timestamp() for c in cands if c.timestamp() >= now - 60), None)
        if t.timestamp() < now - 60:
            if shift is not None:
                return None  # 「今天上午 8 点」「明天…」（凌晨改过的）已经过了
            t += timedelta(days=1)  # 光说了几点、已经过了 → 明天这个点
        return t.timestamp()
    except (ValueError, OverflowError):
        return None


def advance(due, rep, tz=None, dom=None, every=None):
    """重复的下一次（同一个钟点）。dom：每月 / 每年的原来是几号（31 号过了二月还回到 31 号）；
    every：（promise-04）每隔多久的（rep = interval）隔几分钟"""
    if rep == "interval":
        return float(due) + max(60.0, float(every) * 60) if every else None
    tz = tz or BEIJING
    d = dt(due, tz)
    dd = d.day
    if dom and d.day == min(int(dom), monthrange(d.year, d.month)[1]):
        dd = int(dom)
    if rep == "daily":
        n = d + timedelta(days=1)
    elif rep == "weekdays":
        n = d + timedelta(days=1)
        while n.weekday() >= 5:
            n += timedelta(days=1)
    elif rep == "weekly":
        n = d + timedelta(days=7)
    elif rep == "monthly":
        y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
        n = d.replace(year=y, month=m, day=min(dd, monthrange(y, m)[1]))
    elif rep == "yearly":
        y = d.year + 1
        n = d.replace(year=y, day=min(dd, monthrange(y, d.month)[1]))
    else:
        return None
    return n.timestamp()


def next_after(due, rep, now, tz=None, dom=None, every=None):
    """重复的：下一个还没到的那次（机器人关了好几天，中间那几次就算了）。每隔多久的（interval）一步算出来（next_interval）"""
    if rep == "interval":
        return next_interval(due, every, now) if every else None
    n = advance(due, rep, tz, dom)
    for _ in range(4000):
        if n is None or n > now:
            return n
        n = advance(n, rep, tz, dom)
    return n


def first_weekday(due, tz=None):
    """工作日的第一次落在周末 → 顺延到周一（周五晚上说的「工作日早上叫我」，周六不叫）"""
    d = dt(due, tz or BEIJING)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d.timestamp()


# ───────── （11-27 promise-04）每隔多久 / 一共几次 / 到哪天为止 ─────────
INTERVAL_DAY_MAX = 16  # 每件「每隔多久」的事每天最多发几次（再多就是刷屏）
MIN_EVERY = 15  # 间隔最短几分钟（配置 tasks.min_interval_min 夹到不低于它）
GROUP_MIN_EVERY = 60  # 群里记的一律至少 60 分钟（复核：别在群里每半小时 @ 一次）
EVERY_MAX = 1440  # 超过一天的「每隔几十个小时」不算间隔（说不清就不记）
_IV_UNIT = r"(?:分钟|分|小时|钟头|刻钟)"
_IV_ONE = r"(?:\d+(?:\.\d+)?\s*个?\s*半?|半)\s*个?\s*" + _IV_UNIT
# 认的时候先 norm（「两」→ 2）：每隔 30 分钟 / 每 2 小时 / 每 1 个半小时 / 每 2 小时 30 分；每个半小时 = 每半小时；每小时 / 每个小时
INTERVAL = re.compile(
    r"每\s*(?:隔\s*)?(?:(" + _IV_ONE + r"(?:\s*零?\s*" + _IV_ONE + r")*)|个\s*(半)\s*(?:个\s*)?(?:小时|钟头)|(?:个\s*)?(?:小时|钟头))"
)
# 说不清隔多久（在原话上认，换成数字之前）：「每隔两三个小时」（换成数字会变成 23 小时）「每隔十几分钟」「每隔几分钟」
_IV_VAGUE = re.compile(
    r"每\s*(?:隔\s*)?(?:[一二两三四五六七八九]{2,}|[\d一二两三四五六七八九十]*几)\s*个?\s*半?\s*个?\s*" + _IV_UNIT
)
_RN = r"[\d零〇一二两三四五六七八九十]"  # 原话里的数（还没换成阿拉伯数字）
# 去掉「每隔多久」用（在原话上去，别先 norm：VAGUE 认的是汉字的「一会儿」「过两天」）
_IV_RAW = re.compile(
    r"每\s*(?:隔\s*)?(?:(?:" + _RN + r"+(?:\.\d+)?\s*个?\s*半?|半)\s*个?\s*" + _IV_UNIT
    + r"(?:\s*零?\s*(?:" + _RN + r"+(?:\.\d+)?\s*个?\s*半?|半)\s*个?\s*" + _IV_UNIT + r")*"
    r"|个\s*半\s*(?:个\s*)?(?:小时|钟头)|(?:个\s*)?(?:小时|钟头))"
)
# 一共几次 / 连续几天（norm 以后认：「一共」会变成「1共」）
SPAN_COUNT = re.compile(r"连续\s*(\d+)\s*(?:个\s*)?(天|日|周|星期|礼拜|月)")
SPAN_TIMES = re.compile(r"(?:1共|总共|共计|共|前后|连续)\s*(\d+)\s*(?:次|回|遍)")
_SPAN_UNIT = {"天": "days", "日": "days", "周": "weeks", "星期": "weeks", "礼拜": "weeks", "月": "months"}
_SPAN_MAX = {"days": 400, "weeks": 60, "months": 24, "times": 1000}
_SPAN_RAW = re.compile(
    r"连续\s*" + _RN + r"+\s*(?:个\s*)?(?:天|日|周|星期|礼拜|月|次|回|遍)"
    r"|(?:一共|总共|共计|共|前后)\s*" + _RN + r"+\s*(?:次|回|遍)"
)
# 到哪天为止：「到 15 号为止」「到下周五结束」「到月底截止」（带「为止 / 结束 / 截止」）；「直到 15 号」「截止到下周五」（后面得是个日子）
_DATE_RAW = (
    r"(?:下下|下|这|本)?\s*个?\s*月\s*的?\s*" + _RN + r"{1,3}\s*[号日]"
    r"|" + _RN + r"{1,2}\s*月\s*" + _RN + r"{1,3}\s*[号日]?"
    r"|" + _RN + r"{1,3}\s*[号日]"
    r"|(?:下下|下|这|本)?\s*个?\s*(?:周|星期|礼拜)\s*[1-7一二三四五六日天末]"
    r"|(?:下下|下|这|本)?\s*个?\s*月\s*[底末]"
    r"|大后天|后天|明天"
)
SPAN_UNTIL = re.compile(
    r"(?:一直到|直到|截止到|到|至)\s*([^，,。；;!！?？\n到至]{1,12}?)\s*(?:为止|结束|截止)"
    r"|(?:一直到|直到|截止到|截至)\s*(" + _DATE_RAW + r")"
)


def _iv_minutes(m):
    if m.group(1):
        return dur(m.group(1))
    return 30.0 if m.group(2) else 60.0


def intervals(text):
    """原话里说的「每隔多久」→ [分钟数（int）, …]（按先后）。说不清的（两三个小时、十几分钟、几分钟）、超过一天的不算"""
    s = norm(_IV_VAGUE.sub(" ", str(text or "").translate(_FW)))
    out = []
    for m in INTERVAL.finditer(s):
        v = _iv_minutes(m)
        if v and 0 < v <= EVERY_MAX:
            out.append(int(round(v)))
    return out


def interval_of(text):
    """「每隔 30 分钟」「每两小时」「每个半小时」「每小时」→ 分钟数（int）；没说 / 说不清 → None"""
    xs = intervals(text)
    return xs[0] if xs else None


def strip_interval(text):
    """时间说法里去掉「每隔多久」那几个字（剩下的才是「从几点开始」）"""
    return _IV_RAW.sub(" ", str(text or "").translate(_FW))


def strip_spans(text):
    """时间说法里去掉「连续 7 天」「一共 3 次」「到 15 号为止」（不然「15 号」会被当成第一次是哪天）。
    只给重复的用：一次性的「截止到明天晚上 8 点」里的「明天」就是那一次的日子，去掉就提前一两天（用 strip_counts）"""
    s = SPAN_UNTIL.sub(" ", str(text or "").translate(_FW))
    return _SPAN_RAW.sub(" ", s)


def strip_counts(text):
    """（11-27 复查）一次性的时间说法：只去掉「连续 7 天」「一共 3 次」这类次数说法，「截止到 / 直到 / 到…为止」那段留着 ——
    「截止到明天晚上 8 点」的「明天」、「直到后天下午 3 点」的「后天」就是那一次的日子"""
    return _SPAN_RAW.sub(" ", str(text or "").translate(_FW))


def count_repeats(text):
    """说了「连续 7 天 / 4 周 / 3 个月」（没说「每天」也算重复：validate 按它定重复的种类）→ True"""
    return bool(SPAN_COUNT.search(norm(str(text or "").translate(_FW))))


def day_start(ts, tz=None):
    """那一天 0 点（按 tz）"""
    return dt(ts, tz).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def next_day_start(ts, tz=None):
    """第二天 0 点（按 tz）"""
    return (dt(ts, tz).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).timestamp()


def until_of(text, now=None, tz=None):
    """「到 15 号为止」「直到下周五」「到月底结束」→ 截止的时刻（那一天过完 = 第二天 0 点；说了几点的「到 12 点结束」= 那个点）；
    没说 / 算不出来 / 已经过了 → None。几号按「今天也算」认（15 号说「到 15 号为止」= 今天）"""
    now = float(now if now is not None else time.time())
    tz = tz or BEIJING
    for m in SPAN_UNTIL.finditer(str(text or "").translate(_FW)):
        x = (m.group(1) or m.group(2) or "").strip()
        if not x:
            continue
        if _CLOCK.search(norm(x)):
            ts = parse_when(x, None, now, tz)
            if ts and ts > now:
                return ts
            continue
        ts = parse_when(x, None, day_start(now, tz) + 5 * 3600, tz)  # 早上 5 点起算：今天也算、「明天」不会被当成凌晨说的今天
        if ts:
            u = next_day_start(ts, tz)
            if u > now:
                return u
    return None


def spans_of(text, now=None, tz=None):
    """「连续 7 天」「连续 4 周」「连续 3 个月」「一共 3 次」「到 15 号为止」→ {"days": 7} / {"weeks": 4} / {"months": 3} /
    {"times": 3} / {"until": 时刻}（说了几样给几样）；没说 → {}"""
    s = norm(str(text or "").translate(_FW))
    out = {}
    m = SPAN_COUNT.search(s)
    if m:
        unit, n = _SPAN_UNIT[m.group(2)], int(m.group(1))
        if 0 < n <= _SPAN_MAX[unit]:
            out[unit] = n
    m = SPAN_TIMES.search(s)
    if m and 0 < int(m.group(1)) <= _SPAN_MAX["times"]:
        out["times"] = int(m.group(1))
    u = until_of(text, now, tz)
    if u:
        out["until"] = u
    return out


def next_interval(due, every_min, now):
    """每隔多久的下一次：due + k × 间隔 里第一个晚于 now 的（关机好几天也是一步算出来，不一次一次地加）"""
    step = max(60.0, float(every_min or 0) * 60)
    due = float(due)
    k = max(1, int((float(now) - due) // step) + 1)
    return due + k * step


def in_night(ts, tz, night_from, wake_hour):
    """这个时刻是不是在夜里（night_from 点 ~ wake_hour 点，跟约束「夜里说要睡」同一个口径）"""
    nf, wh = int(night_from) % 24, int(wake_hour) % 24
    if nf == wh:
        return False
    h = dt(ts, tz).hour
    return (h >= nf or h < wh) if nf > wh else (nf <= h < wh)


def night_end(ts, tz, wake_hour):
    """ts 所在的这段夜里到起床（wake_hour 点整）的那一刻"""
    w = dt(ts, tz).replace(hour=int(wake_hour) % 24, minute=0, second=0, microsecond=0)
    if w.timestamp() <= float(ts):
        w += timedelta(days=1)
    return w.timestamp()


def every_text(minutes):
    """间隔 → 「每 2 小时」「每 1.5 小时」「每 30 分钟」"""
    try:
        m = float(minutes)
    except (TypeError, ValueError):
        return ""
    if m <= 0:
        return ""
    if m >= 60 and m % 30 == 0:
        h = m / 60
        return f"每 {int(h) if h == int(h) else h} 小时"
    return f"每 {int(round(m))} 分钟"


def repeat_text(t):
    """重复的说法：每天 / 工作日 / 每周 / 每月 / 每年（REPEAT_TEXT 那张固定的表）、每隔多久的「每 2 小时」；不重复 → ''"""
    t = t if isinstance(t, dict) else {}
    rep = t.get("repeat") or ""
    if rep == "interval":
        return every_text(t.get("every"))
    return REPEAT_TEXT.get(rep, "")


def left_of(t):
    """还剩几次（含排好的下一次）；没说一共几次 → None"""
    try:
        return int(t["left"]) if isinstance(t, dict) and t.get("left") is not None else None
    except (TypeError, ValueError):
        return None


def until_text(t, tz=None):
    """到哪天为止：「到 11-15 为止」（截止存的是那天的第二天 0 点）/「到 11-27 12:00 为止」；没有 → ''"""
    try:
        u = float((t or {}).get("until") or 0)
        if not u:
            return ""
        d = dt(u, tz)
        return f"到 {dt(u - 1, tz).strftime('%m-%d')} 为止" if (d.hour, d.minute) == (0, 0) else f"到 {d.strftime('%m-%d %H:%M')} 为止"
    except (TypeError, ValueError, OverflowError, OSError, AttributeError):
        return ""


def left_text(t, tz=None):
    """还剩几次 / 到哪天为止：「还剩 3 次」「到 11-15 为止」「还剩 3 次，到 11-15 为止」；都没有 → ''"""
    t = t if isinstance(t, dict) else {}
    out = []
    left = left_of(t)
    if left is not None and left > 0:
        out.append(f"还剩 {left} 次")
    ut = until_text(t, tz)
    if ut:
        out.append(ut)
    return "，".join(out)


def repeat_full(t, tz=None):
    """「每天，还剩 7 次」「每 2 小时，到 11-15 为止」；不重复 → ''（括号由调用方加）"""
    rt = repeat_text(t)
    if not rt:
        return ""
    lt = left_text(t, tz)
    return f"{rt}，{lt}" if lt else rt

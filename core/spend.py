# -*- coding: utf-8 -*-
"""额外调模型的名额（鱼力max 统一做法一.3，promise-07；不依赖 AstrBot、不 import fishkit —— 账本从 main.py 注入）。

说到做到额外调模型的有三处：抽取（extract：它说的话被规则筛中了才调一次）、到点那句（speak：到点让模型写一句）、
预览到点那句（preview：管理员在面板 / 私聊指令里点了「预览」、又确认了才调；每天固定最多 20 次，另外也算进到点那句的总数 ——
到点那句的每日上限数的是 speak + preview 合起来的次数，pool / under 两个参数管这个）。每一处：
  - 每日上限：按插件的时区换天，计数在存档里（promise.json 的 ledger 节，fishkit 的 CostLedger 管），重启不清零；
    抽取另有「每个对话每小时」上限（防一个群把一天的次数用光）；
  - 填 0 = 这一处不调模型（不是「不限」：花钱可控，选保守的）；
  - 先占名额再调（take 是同步的「查 + 记」，中间没有 await，并发也不超）；
  - 失败（出错 / 超时，请求没成）不扣名额：记一次失败，名额退回（连「每小时」那个时间窗里的这一次也退）；
  - 同一处连续失败 5 次 → 停 10 分钟（熔断），到点自己恢复；恢复后的第一次又失败 → 马上再停 10 分钟；
  - 到上限 / 熔断 / 填了 0：调用方退回不调模型的做法（抽取：这句不认；到点那句：系统提示或者宽限内再试），
    日志每天每处每种原因一行；每天跳过了几次记在 stats（体检用）。
账本只用 used / reserve / record / refund 四个方法（duck typing）；没给账本（单测的假宿主）= 不限、不记。
熔断状态、跳过的次数放 stats（store.data["stats"] 那个 dict，原地改），重启不丢。
（第 9 批）面板「花费」页（统一做法四.5）：window / cost / page 读账本的 days（fishkit CostLedger.d["days"]，按天 × 功能记的次数和 token，
留 35 天），算今天 / 7 天 / 30 天、按价格三项折算成美元（价格只用来折算，不影响上限；三项都是 0 = 只显示 token）。只有数，没有原话。"""

import math
import time
from datetime import date

TRIP_AFTER = 5  # 同一处连续失败几次就熔断
TRIP_SEC = 600  # 熔断多久（秒）
KEEP_DAYS = 8  # stats 里「每天跳过了几次」留几天
# 给人看的名字（v0.3.0 照统一做法十.4 换成大白话：抽取 → 认它答应了什么，到点那句 → 提醒时说的那句话）
NAMES = {"extract": "认它答应了什么", "speak": "提醒时说的那句话", "preview": "预览提醒的那句话"}
AFTER = {  # 到上限 / 熔断 / 填了 0 以后这一处怎么办（写进日志）
    "extract": "筛中的这句不认（不记）",
    "speak": "提醒时说的那句话改发系统提示（「模型叫不通时发一句系统提示」关着就算没发出去，宽限内再试）",
    "preview": "这次不预览（不叫模型，到点照常）",
}


def _int(v):
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _utc_day(now):
    return time.strftime("%Y-%m-%d", time.gmtime(float(now)))


def unwindow(ledger, feature, scope=""):
    """失败不扣名额的另一半：fishkit 1.1.1 的 CostLedger.refund 只退今天的次数、不退「每小时」那个时间窗，
    这里把时间窗里最近的一次拿掉（fishkit_requests 里提了：refund 也退时间窗）。账本的结构对不上就不动"""
    d = getattr(ledger, "d", None)
    win = d.get("win") if isinstance(d, dict) else None
    lst = win.get(f"{feature}|{scope}") if isinstance(win, dict) else None
    if isinstance(lst, list) and lst:
        lst.pop()


class Spend:
    def __init__(self, ledger=None, stats=None, *, mark=None, log=None, day=None):
        """ledger：fishkit 的 CostLedger（None = 不限、不记）；stats：存档里的 stats 那个 dict（熔断、跳过的次数写在这儿）；
        mark：存档有改动时调（下次存盘）；log：日志（一行字）；day(时刻) → 「年-月-日」（不给 = 账本的 day，再没有按 UTC）"""
        self.ledger = ledger
        self.st = stats if isinstance(stats, dict) else {}
        self.mark = mark or (lambda: None)
        self.log = log or (lambda m: None)
        self._dayf = day or getattr(ledger, "day", None) or _utc_day
        self._said = set()  # (哪天, 哪一处, 哪种) 今天写过日志了
        for k in ("trip", "skip"):
            if not isinstance(self.st.get(k), dict):
                self.st[k] = {}

    def day(self, now):
        try:
            return str(self._dayf(now))
        except Exception:
            return _utc_day(now)

    # ───────── 调之前 / 调之后 ─────────
    @staticmethod
    def _used(led, feats, now):
        """这几处今天一共调了几次（pool：预览也算进到点那句的总数）"""
        return sum(_int(led.used(f, now=now)) for f in feats)

    def take(self, feature, daily_max, *, hourly_max=None, scope="", now=None, note="", pool=None, under=None):
        """要调模型之前 → (能调吗, 不能调的原因, 种类)。能调 = 已经占上一个名额（调完一定要 done）。
        daily_max：每日上限，≤ 0 = 这一处不调；hourly_max：这个 scope（对话）每小时上限，None = 不按小时限，≤ 0 = 不调。
        note：到每日上限时原因里补一句（比如「抽取模型留空，按 100 算」）。
        pool：每日上限数的是哪几处合起来的次数（不给 = 只数自己；到点那句给 ("speak", "preview")：预览也算在里面）。
        under：(另一处, 它的每日上限, 它的 pool) —— 另外还得在那一处的上限以内：那一处填了 0 / 熔断着 / 到上限，这一处也不调
        （预览：既要在自己每天 20 次以内，也要在到点那句的总数以内）。账本里只记在 feature 自己名下（不重复记钱）。
        种类：off（上限填了 0）/ trip（连续失败，先停一会儿）/ quota（到每日 / 每小时上限）/ error（账本自己出错：保守起见不调）"""
        now = time.time() if now is None else float(now)
        name = NAMES.get(feature, feature)
        daily = _int(daily_max)
        if daily <= 0 or (hourly_max is not None and _int(hourly_max) <= 0):
            return self._no(feature, "off", f"{name}的上限填了 0：不调模型", now)
        uf, umax, upool = (tuple(under) + (None,))[:3] if under else (None, 0, None)
        uname = NAMES.get(uf, uf) if uf else ""
        if uf and _int(umax) <= 0:
            return self._no(feature, "off", f"{uname}的上限填了 0：{name}也不调模型", now)
        if self.tripped(feature, now):
            return self._no(feature, "trip", f"{name}连着失败了 {TRIP_AFTER} 次，先停 {TRIP_SEC // 60} 分钟", now)
        if uf and self.tripped(uf, now):
            return self._no(feature, "trip", f"{uname}连着失败了 {TRIP_AFTER} 次、正停着：{name}也先不调", now)
        led = self.ledger
        if led is None:
            return True, "", ""
        hourly = _int(hourly_max) if hourly_max is not None else 0
        try:
            feats = tuple(pool) if pool else (feature,)
            if self._used(led, feats, now) >= daily:
                others = [f for f in feats if f != feature and _int(led.used(f, now=now))]
                tail = "，含" + "、".join(NAMES.get(f, f) for f in others) if others else ""
                return self._no(feature, "quota", f"{name}今天已经调了 {daily} 次（每日上限{note}{tail}）", now, kind="daily")
            if uf and self._used(led, tuple(upool) if upool else (uf,), now) >= _int(umax):
                return self._no(feature, "quota", f"{uname}今天已经调了 {_int(umax)} 次（每日上限，{name}也算在里面）", now, kind="daily")
            ok, why = led.reserve(feature, daily_max=daily, hourly_max=hourly, scope=scope, now=now)
        except Exception as e:
            return self._no(feature, "error", f"{name}的账本出错了，先不调（{type(e).__name__}）", now)
        if not ok:
            why = f"{name}：这个对话最近一小时已经调了 {hourly} 次（每小时上限）" if hourly else str(why or "到上限了")
            return self._no(feature, "quota", why, now, kind="hourly")
        return True, "", ""

    def done(self, feature, ok, *, resp=None, model="", prompt_text=None, reply_text=None, scope="", now=None):
        """take 占上的那个名额用完了。
        ok：记这次的 token（拿得到 resp.usage 记真的，拿不到按字数估）、连续失败清零；
        失败（出错 / 超时）：记一次失败、名额退回（失败不扣），连续失败够数就熔断"""
        now = time.time() if now is None else float(now)
        led = self.ledger
        if led is not None:
            try:
                if ok:
                    led.record(feature, model=str(model or ""), resp=resp, prompt_text=prompt_text, reply_text=reply_text,
                               ok=True, reserved=True, scope=scope, now=now)
                else:  # 没成的不知道算没算钱：只记一次失败，不估 token
                    led.record(feature, ok=False, reserved=True, scope=scope, now=now)
                    led.refund(feature, scope=scope, now=now)
                    unwindow(led, feature, scope)
            except Exception:
                pass
        t = self.st["trip"].get(feature)
        if not isinstance(t, dict):
            t = self.st["trip"][feature] = {"n": 0, "until": 0}
        if ok:
            if t.get("n") or t.get("until"):
                t["n"], t["until"] = 0, 0
                self.mark()
            return
        t["n"] = _int(t.get("n")) + 1
        if t["n"] >= TRIP_AFTER and not float(t.get("until") or 0) > now:
            t["until"] = now + TRIP_SEC
            self._say(feature, "trip", f"{NAMES.get(feature, feature)}连着失败了 {TRIP_AFTER} 次：先停 {TRIP_SEC // 60} 分钟（到点自己恢复）", now)
        self.mark()

    def tripped(self, feature, now=None):
        """熔断到几点（插件的钟）；没熔断 → 0。到点了就恢复：连续失败记成差一次（恢复后的第一次又失败 → 马上再停）"""
        now = time.time() if now is None else float(now)
        t = self.st["trip"].get(feature)
        if not isinstance(t, dict):
            return 0.0
        until = float(t.get("until") or 0)
        if not until:
            return 0.0
        if now < until:
            return until
        t["until"], t["n"] = 0, TRIP_AFTER - 1
        self.mark()
        return 0.0

    # ───────── 跳过了：记个数、日志每天一行 ─────────
    def _no(self, feature, cat, why, now, kind=None):
        day = self.day(now)
        days = self.st["skip"]
        sk = days.get(day)
        if not isinstance(sk, dict):
            sk = days[day] = {}
            for old in sorted(days)[: max(0, len(days) - KEEP_DAYS)]:
                days.pop(old, None)
        k = f"{feature}|{cat}"
        sk[k] = _int(sk.get(k)) + 1
        self.mark()
        self._say(feature, kind or cat, f"{why} → {AFTER.get(feature, '这次不调')}", now)
        return False, why, cat

    def _say(self, feature, kind, text, now):
        key = (self.day(now), feature, kind)
        if key in self._said:
            return
        if len(self._said) > 100:
            self._said = {x for x in self._said if x[0] == key[0]}
        self._said.add(key)
        self.log(f"{text}（今天这种情况不再提示）")

    # ───────── 给面板 / 体检看的 ─────────
    def skipped(self, feature, now=None):
        """今天这一处因为哪种原因跳过了几次 → {种类: 次数}"""
        sk = self.st["skip"].get(self.day(time.time() if now is None else now)) or {}
        return {k.split("|", 1)[1]: _int(v) for k, v in sk.items() if k.startswith(f"{feature}|")}

    def view(self, feature, daily_max, now=None, hourly_max=None, pool=None):
        """今天这一处：用了几次 / 上限 / 失败几次 / 熔断到几点 / 跳过了几次（只有数，没有原话）。
        给了 pool（到点那句：预览也算在里面）：used 是合起来的次数（跟上限比的就是它），own 是自己名下的"""
        now = time.time() if now is None else float(now)
        used = fails = own = 0
        led = self.ledger
        if led is not None:
            try:
                own = _int(led.used(feature, now=now))
                used = self._used(led, tuple(pool), now) if pool else own
                fails = _int(led.used(feature, now=now, what="fail"))
            except Exception:
                pass
        t = self.st["trip"].get(feature) if isinstance(self.st["trip"].get(feature), dict) else {}
        out = {"name": NAMES.get(feature, feature), "used": used, "max": _int(daily_max), "fails": fails,
               "streak": _int(t.get("n")), "trip_until": int(self.tripped(feature, now)), "skipped": self.skipped(feature, now)}
        if hourly_max is not None:
            out["hourly_max"] = _int(hourly_max)
        if pool:
            out["own"], out["pool"] = own, [str(f) for f in pool]
        return out


# ───────── 面板「花费」页（第 9 批，统一做法四.5）─────────
PURPOSES = ("extract", "speak", "preview")  # 花费页一行一个用途（这个顺序）
WHAT = {  # 每个用途是干嘛的（花费页「用途」那一格的小字）
    "extract": "它说出口的话被规则筛中了，才调一次模型认它答应了什么",
    "speak": "到点让模型用这个对话的口吻写提醒时说的那句话",
    "preview": "面板 / 私聊指令里点了「预览这句」、又确认了才调",
}
LEDGER_NOTE = "只算本插件自己调的模型，不含正常回话"
KEEP_PAGE_DAYS = 30  # 花费页「每天」那张表列几天（账本本身留 35 天）


def _date(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def _zero():
    return {"calls": 0, "fail": 0, "in": 0, "hit": 0, "out": 0, "est": 0}


def _add(a, b):
    b = b if isinstance(b, dict) else {}
    for k in a:
        a[k] += max(0, _int(b.get(k)))
    return a


def tokens(b):
    """一份用量一共多少 token（没命中缓存的输入 + 命中缓存的输入 + 输出）"""
    b = b if isinstance(b, dict) else {}
    return sum(max(0, _int(b.get(k))) for k in ("in", "hit", "out"))


def window(days, today, n, feats=PURPOSES):
    """账本的 days（{"年-月-日": {"all": {...}, "by": {用途: {...}}}}）里最近 n 天（含今天）的合计 → {"all": {...}, 用途: {...}}：
    calls（调成了的次数）/ fail（失败）/ in（没命中缓存的输入）/ hit（命中缓存的输入）/ out（输出）/ est（拿不到用量、按字数估的次数）。
    日期认不出、比今天还晚的那几天不算"""
    out = {"all": _zero(), **{f: _zero() for f in feats}}
    t = _date(today)
    if t is None or not isinstance(days, dict):
        return out
    for k, d in days.items():
        dd = _date(k)
        if dd is None or not isinstance(d, dict) or not 0 <= (t - dd).days < int(n):
            continue
        _add(out["all"], d.get("all"))
        by = d.get("by") if isinstance(d.get("by"), dict) else {}
        for f in feats:
            _add(out[f], by.get(f))
    return out


def prices_ok(prices):
    """价格三项（没命中缓存的输入、命中缓存的输入、输出；美元 / 百万 token）→ 三个 ≥ 0 的有限数；填错的当 0"""
    out = []
    for x in tuple(prices or ())[:3]:
        try:
            v = float(x)
        except (TypeError, ValueError):
            v = 0.0
        out.append(v if math.isfinite(v) and v > 0 else 0.0)
    return tuple(out + [0.0] * (3 - len(out)))


def cost(b, prices):
    """一份用量按价格折算成美元；价格三项都是 0（没填）→ None（只显示 token）"""
    miss, hit, out = prices_ok(prices)
    if not (miss or hit or out):
        return None
    b = b if isinstance(b, dict) else {}
    return (max(0, _int(b.get("in"))) * miss + max(0, _int(b.get("hit"))) * hit + max(0, _int(b.get("out"))) * out) / 1e6


def money(c):
    """美元 → 「$0.03」（很少的写到小数点后 4 位）；None（没填价格）→ 空串"""
    if c is None:
        return ""
    c = float(c)
    if c <= 0:
        return "$0"
    if c < 0.0001:
        return "不到 $0.0001"
    if c < 0.01:
        return f"${c:.4f}"
    return f"${c:.2f}"


def count_text(n):
    """数 → 「980」「1.2万」「3.4亿」（面板、一句话里不出现长串数字）"""
    n = max(0, _int(n))
    wan, yi = 10 ** 4, 10 ** 8
    if n < wan:
        return str(n)
    if n < yi:
        return f"{n / wan:.1f}".rstrip("0").rstrip(".") + "万"
    return f"{n / yi:.1f}".rstrip("0").rstrip(".") + "亿"


def _sum(b, prices):
    return {"calls": b["calls"], "fail": b["fail"], "tok": tokens(b), "est": b["est"], "cost": cost(b, prices)}


def headline(today_all, prices):
    """花费页最上面那一句：「今天额外花了约 $0.03（只算本插件自己调的模型，不含正常回话）」；没填价格只说 token"""
    b = today_all if isinstance(today_all, dict) else {}
    if not _int(b.get("calls")) and not _int(b.get("fail")):
        return f"今天还没额外调模型（{LEDGER_NOTE}）"
    c = cost(b, prices)
    est = "；有几次拿不到用量、按字数估的" if _int(b.get("est")) else ""
    if c is None:
        return f"今天额外用了约 {count_text(tokens(b))} token（没填价格，只显示 token；{LEDGER_NOTE}{est}）"
    return f"今天额外花了约 {money(c)}（{LEDGER_NOTE}{est}）"


def page(days, today, views, prices, *, models=None, after=None, names=None, keep=KEEP_PAGE_DAYS):
    """花费页（统一做法四.5）→ {"headline", "priced", "prices", "rows", "total", "days"}（只有数，没有原话）：
      rows：每个用途一行 {id, name, what, model, calls（今天调成了几次，自己名下的）, used（跟上限比的那个数：到点那句含预览）, max,
            hourly_max, on（上限不是 0）, today {calls, fail, in, hit, out, est, tok}, cost（今天，None = 没填价格）,
            d7 / d30 {calls, fail, tok, est, cost}, fails / streak / trip_until（今天失败几次、连着失败几次、熔断到几点）, skipped {种类: 次数},
            after（「到上限以后：X 不做了，Y 照常」）}；
      total：today / d7 / d30 合计；days：最近 keep 天每天一条 {day, calls, fail, tok, est, cost}（新的在前，只列有数的那几天）。
    days：账本的 days；today：今天（插件时区的「年-月-日」）；views：{用途: Spend.view(...)}；prices：价格三项；
    models：{用途: 用哪个模型（给人看的一句）}；after：{用途: 到上限以后那一句}；names：{用途: 中文名}"""
    pr = prices_ok(prices)
    views, models, after, names = views or {}, models or {}, after or {}, names or NAMES
    w1, w7, w30 = window(days, today, 1), window(days, today, 7), window(days, today, 30)
    rows = []
    for f in PURPOSES:
        v = views.get(f) if isinstance(views.get(f), dict) else {}
        mx, hourly = _int(v.get("max")), v.get("hourly_max")
        t = w1[f]
        rows.append({
            "id": f, "name": str(v.get("name") or names.get(f, f)), "what": WHAT.get(f, ""), "model": str(models.get(f) or ""),
            "calls": t["calls"], "used": _int(v.get("used")), "max": mx, "hourly_max": None if hourly is None else _int(hourly),
            "on": mx > 0 and (hourly is None or _int(hourly) > 0),
            "today": {**t, "tok": tokens(t)}, "cost": cost(t, pr), "d7": _sum(w7[f], pr), "d30": _sum(w30[f], pr),
            "fails": _int(v.get("fails")), "streak": _int(v.get("streak")), "trip_until": _int(v.get("trip_until")),
            "skipped": {str(k): _int(x) for k, x in (v.get("skipped") or {}).items() if _int(x)},
            "after": str(after.get(f) or ""),
        })
    per_day = []
    t0 = _date(today)
    for k in sorted(days or {}, reverse=True) if isinstance(days, dict) else ():
        dd = _date(k)
        d = days.get(k)
        if dd is None or t0 is None or not isinstance(d, dict) or not 0 <= (t0 - dd).days < int(keep):
            continue
        b = _add(_zero(), d.get("all"))
        if b["calls"] or b["fail"]:
            per_day.append({"day": str(k)[:10], **_sum(b, pr)})
    return {
        "headline": headline(w1["all"], pr),
        "priced": any(pr),
        "prices": {"miss": pr[0], "hit": pr[1], "out": pr[2]},
        "rows": rows,
        "total": {"today": _sum(w1["all"], pr), "d7": _sum(w7["all"], pr), "d30": _sum(w30["all"], pr)},
        "days": per_day,
    }

# -*- coding: utf-8 -*-
"""到点发不出去时怎么办（不依赖 AstrBot）：报错换成人话、分清「过会儿还能发」和「明确发不了」、重试越隔越久、日志限流。

为什么：发不出去以前每分钟重来一遍（QQ 没连上时 10 秒一次），一件提醒在 1 小时宽限里能叫上百次模型、打几百行日志；
被禁言、不是好友这种再试也没用。现在：
  - 写好的那句存在这件事上，重试只重发，不再叫模型（见 table.py 的 draft）；
  - 重试越隔越久：1、2、5、10 分钟，之后每 10 分钟；QQ 没连上时先密后疏（15 秒、30 秒、1、2、5、10 分钟）——
    开机时 NapCat 一般几秒就连上，别让到点的事白等一分钟；
  - 不是好友、机器人被禁言、机器人不在群里 → 明确发不了，直接记成没做成（禁言知道几点解、而且在宽限内的，到点再发一次）；
  - 同一件事、同一个原因的日志 10 分钟最多一行。
（11-27 promise-09，按复核缩）QQ 风控（RISK）单独认：只认 retcode=1200 而且报错详情里有 EventChecker（不分大小写），
  或者明确写着「风控」—— 光有 1200 不算（NapCat 很多普通的发送失败也用这个码），1400「服务器繁忙」照旧是拒收（越隔越久地重试）。
  Circuit：同一个平台实例 10 分钟里被风控拦 2 次 → 整个号暂停主动发送到 now + 暂停时长（配置 tasks.risk_pause_min，默认 120 分钟；
  填 0 = 不暂停）；状态放在给的 dict 里（main.py 给存档的 stats，重启还在），到点自己恢复，也能手动解除（面板 op risk_clear）。
  只会让插件少发，所以默认开。tally：发送失败按种类记个数（每天一份、留 8 天，风控单独一类；体检「最近发送失败」看）。
（promise-10）member_gone：查被提醒的人还在不在群（get_group_member_info 的报错）时，只有明确说「不是群成员 / 成员不存在」才算不在；
  别的失败（超时、接口不支持、获取失败）一律当他还在。
"""

import re
import time

OFFLINE = "QQ 没连上"
NOT_FRIEND = "他不是机器人的 QQ 好友（私聊发不过去）"
MUTED = "机器人在这个群被禁言了"
NOT_IN_GROUP = "机器人不在这个群了"
REFUSED = "QQ 拒收了"
NO_REPLY = "QQ 那边没回应"
SEND_ERROR = "发送出错"
RISK = "QQ 风控拦下了（这个号暂时不能主动发消息）"
RISK_HOLD = "QQ 风控，主动发消息暂停着"  # 熔断开着：这次没去发（不叫模型）
TARGET_LEFT = "他不在这个群了"  # （promise-10）被提醒的人退群了 / 被移出去了（接口明确说的）
TARGET_UNSURE = "他好像不在这个群了（过一会儿再查一次）"  # 第一次查到「不是成员」：先别发，再查一次才算
RETRY = (60, 120, 300, 600)
RETRY_OFFLINE = (15, 30, 60, 120, 300, 600)
RISK_WINDOW = 600  # 多少秒里
RISK_HITS = 2  # 被风控拦几次就暂停
RISK_PAUSE_MIN = 120  # 默认暂停多久（分钟）
FAIL_KEEP_DAYS = 8
_RETCODE_1200 = re.compile(r"retcode\W{0,3}1200(?!\d)")
_GONE_MEMBER = re.compile(
    r"(?:成员|群员|用户).{0,24}(?:不存在|不在群|已退群|已经退群)|不是.{0,6}(?:群成员|成员)|不在.{0,4}(?:本|该|这个)?群(?:里|中|内)?"
    r"|member.{0,16}not.{0,8}(?:found|exist)|not.{0,4}(?:a\s*)?(?:group\s*)?member|no\s*such\s*member|user.{0,12}not.{0,8}in.{0,6}group",
    re.I,
)


def is_risk(err):
    """（promise-09）这条报错是不是 QQ 风控：retcode=1200 而且详情里有 EventChecker，或者明确写着「风控」。光有 1200 不算"""
    s = err if isinstance(err, str) else repr(err)
    if "风控" in s:
        return True
    low = s.lower()
    return bool(_RETCODE_1200.search(low)) and "eventchecker" in low


def member_gone(err):
    """（promise-10）查群成员的报错里，是不是明确说了「他不是这个群的成员 / 成员不存在」。别的失败 → False（当他还在）"""
    s = err if isinstance(err, str) else repr(err)
    return bool(_GONE_MEMBER.search(s))


def classify(err):
    """发送报错（异常或它的 repr）→ (人话原因, 是不是明确发不了)。风控（RISK）不算明确发不了：交给 Circuit 整号暂停"""
    s = err if isinstance(err, str) else repr(err)
    low = s.lower()
    if "apinotavailable" in low or "notconnected" in low:
        return OFFLINE, False
    if is_risk(s):
        return RISK, False
    if "actionfailed" in low or "retcode" in low:
        if re.search(r"好友|friend", low):
            return NOT_FRIEND, True
        if re.search(r"禁言|mute|shut.?up|banned", low):
            return MUTED, True
        if re.search(r"不在.{0,4}群|不是.{0,4}群成员|群不存在|not.{0,12}(member|in.{0,4}group)|group.{0,12}not.{0,6}(found|exist)", low):
            return NOT_IN_GROUP, True
        return REFUSED, False
    if "timeout" in low or "networkerror" in low:
        return NO_REPLY, False
    return SEND_ERROR, False


def retry_after(tries, offline=False):
    """已经失败了 tries 次 → 隔几秒再试（越隔越久，最多 10 分钟）"""
    seq = RETRY_OFFLINE if offline else RETRY
    return float(seq[min(max(int(tries), 1), len(seq)) - 1])


FAIL_CAT = {
    RISK: "risk",
    OFFLINE: "offline",
    NOT_FRIEND: "not_friend",
    MUTED: "muted",
    NOT_IN_GROUP: "not_in_group",
    REFUSED: "refused",
    NO_REPLY: "no_reply",
    TARGET_LEFT: "left",
}


def fail_cat(why):
    """发送失败的人话原因 → 种类（risk 风控单独一类；认不出的 → error）"""
    return FAIL_CAT.get(str(why or ""), "error")


def _utc_day(now):
    return time.strftime("%Y-%m-%d", time.gmtime(float(now)))


class Circuit:
    """（promise-09）QQ 风控时整号暂停主动发送（纯逻辑：钟由调用方给）。
    state：存档里的 stats 那个 dict（原地改，main.py 给的会落盘）；用其中两节：
      risk[平台实例] = {"hits": [最近被拦的时刻…], "until": 暂停到几点（0 = 没暂停）, "since": 这次从几点开始, "opens": 一共暂停过几次,
                        "cleared": 上次手动解除的时刻}
      send_fail[日期][种类] = 次数（tally 记，留 FAIL_KEEP_DAYS 天）
    pause_min：暂停多久（分钟）；0 = 不暂停（只记数）。mark：改了状态时调（下次存盘）；log：一行字（恢复 / 手动解除）；
    warn：一行字（开始暂停，不给 = 用 log）；day(时刻) → 日期（按插件的时区）"""

    def __init__(self, state=None, pause_min=RISK_PAUSE_MIN, mark=None, log=None, day=None, warn=None):
        self.st = state if isinstance(state, dict) else {}
        for k in ("risk", "send_fail"):
            if not isinstance(self.st.get(k), dict):
                self.st[k] = {}
        self.pause_min = 0
        self.configure(pause_min)
        self.mark = mark or (lambda: None)
        self.log = log or (lambda m: None)
        self.warn = warn or self.log
        self._day = day or _utc_day

    def configure(self, pause_min):
        try:
            m = int(pause_min)
        except (TypeError, ValueError):
            m = RISK_PAUSE_MIN
        self.pause_min = 0 if m <= 0 else max(10, min(1440, m))

    def _rec(self, key):
        r = self.st["risk"].get(str(key or ""))
        return r if isinstance(r, dict) else None

    def until(self, key, now):
        """这个平台实例主动发送暂停到几点（插件的钟）；没暂停 → 0。到点了自己恢复（清掉，下次重新数）"""
        r = self._rec(key)
        if not r:
            return 0.0
        u = float(r.get("until") or 0)
        if not u:
            return 0.0
        if float(now) < u:
            return u
        r["until"], r["hits"] = 0.0, []
        self.mark()
        self.log(f"QQ 风控的暂停到点了：{key} 恢复主动发消息")
        return 0.0

    def hit(self, key, now):
        """被风控拦了一次 → 暂停到几点（这一下打开了 / 本来就开着）；还没到 RISK_HITS 次 / 暂停时长填了 0 → 0"""
        key, now = str(key or ""), float(now)
        u = self.until(key, now)
        if u:
            return u
        r = self._rec(key)
        if r is None:
            r = self.st["risk"][key] = {"hits": [], "until": 0.0, "since": 0.0, "opens": 0}
        hits = [float(x) for x in r.get("hits") or [] if isinstance(x, (int, float)) and 0 <= now - float(x) <= RISK_WINDOW]
        hits.append(now)
        r["hits"] = hits[-10:]
        self.mark()
        if len(hits) < RISK_HITS or not self.pause_min:
            return 0.0
        r["until"], r["since"], r["hits"] = now + self.pause_min * 60, now, []
        r["opens"] = int(r.get("opens") or 0) + 1
        self.warn(f"QQ 风控：{RISK_WINDOW // 60} 分钟里拦了 {len(hits)} 次 → {key} 整个号暂停主动发消息 {self.pause_min} 分钟"
                  "（到点的事改到暂停结束再发；面板里能手动解除）")
        return r["until"]

    def ok(self, key, now):
        """主动发成了一次：没到暂停的那几次被拦记录清掉（号没被整个封住）"""
        r = self._rec(key)
        if r and r.get("hits") and not float(r.get("until") or 0):
            r["hits"] = []
            self.mark()

    def clear(self, key=None, now=None):
        """手动解除（面板 op risk_clear）：key 不给 = 全部 → 解除了哪几个"""
        now = time.time() if now is None else float(now)
        out = []
        for k, r in list(self.st["risk"].items()):
            if key not in (None, "") and k != str(key):
                continue
            if isinstance(r, dict) and (float(r.get("until") or 0) > now or r.get("hits")):
                r["until"], r["hits"], r["cleared"] = 0.0, [], now
                out.append(k)
        if out:
            self.mark()
            self.log(f"QQ 风控的暂停手动解除了：{'、'.join(out)}")
        return out

    def view(self, now):
        """给面板 / 体检：正在暂停的、最近被拦过的 → [{"platform", "until", "since", "hits", "opens"}]（没有号码）"""
        out = []
        for k, r in self.st["risk"].items():
            if not isinstance(r, dict):
                continue
            u = self.until(k, now)
            hits = [x for x in r.get("hits") or [] if isinstance(x, (int, float)) and now - float(x) <= RISK_WINDOW]
            if u or hits or r.get("opens"):
                out.append({"platform": str(k), "until": int(u), "since": int(float(r.get("since") or 0)) if u else 0,
                            "hits": len(hits), "opens": int(r.get("opens") or 0)})
        return out

    # ───────── 发送失败按种类记个数（体检「最近发送失败」，风控单独一类）─────────
    def tally(self, why, now):
        try:
            d = str(self._day(now))
        except Exception:  # noqa: BLE001
            d = _utc_day(now)
        days = self.st["send_fail"]
        rec = days.get(d)
        if not isinstance(rec, dict):
            rec = days[d] = {}
            for old in sorted(days)[: max(0, len(days) - FAIL_KEEP_DAYS)]:
                days.pop(old, None)
        c = fail_cat(why)
        rec[c] = int(rec.get(c) or 0) + 1
        self.mark()
        return c

    def fails(self, days=1, now=None):
        """最近几天的发送失败 → {种类: 次数}（days=1 = 今天）"""
        now = time.time() if now is None else float(now)
        try:
            want = {str(self._day(now - i * 86400)) for i in range(max(1, int(days)))}
        except Exception:  # noqa: BLE001
            want = set()
        out = {}
        for d, rec in self.st["send_fail"].items():
            if d in want and isinstance(rec, dict):
                for c, n in rec.items():
                    out[c] = out.get(c, 0) + int(n or 0)
        return out


class Throttle:
    """同一件事、同一个原因：gap 秒里只放行一次（日志限流）"""

    def __init__(self, gap=600.0):
        self.gap = float(gap)
        self.last = {}

    def ok(self, key, why, now):
        k = (key, why)
        if now - self.last.get(k, -1e18) < self.gap:
            return False
        self.last[k] = float(now)
        if len(self.last) > 500:  # 别越攒越多
            for x in sorted(self.last, key=self.last.get)[:250]:
                self.last.pop(x, None)
        return True

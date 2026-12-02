# -*- coding: utf-8 -*-
"""一段时间的约束（不依赖 AstrBot）：机器人说了「我去睡了 / 先潜水 / 不说了 / 不理你了 / 不发表情包了」，就在那个对话里真的做到。

每个群、每个私聊各算各的：在 A 群说了要睡，B 群和私聊照常。

走多久：
  - 它自己说了多久就按说的（3 分钟 ~ 12 小时）。
  - 没说：按种类给默认（配置里改），±15% 随机（真人哪有掐着表回来的）。
  - 睡觉：夜里（默认 23 点到早上 8 点）说要睡 = 睡到早上 8 点左右；白天说要睡 = 小睡（默认 30 分钟）。
  作者自己的机器人原来还按「这个对话最近 30 分钟多热闹、它是不是话题中心、最近食言过几次」去伸缩时长，
  插件里简化掉了（每个群的热闹程度差太多，默认值不好定），只留基础时长。

叫醒（只管睡觉 / 离开 / 潜水这三种「人不在」的）：
（11-10 v0.1.1 审查 VP1-15）默认档 wake_mode = soft「有人找就醒」：它说了去睡 / 离开 / 潜水以后不接没叫它的话，
  但有人 @ 它 / 叫它 / 私聊它，马上算叫醒、这条照常回（刚说完那几分钟里只回一句「晚安 / 好的」的不算；别人家的 AI 叫不醒）。
  以前（0.1.0）默认是下面这套「一直叫才醒」：夜里一句「我去睡了」整个群到早上谁 @ 都不回、被挡的人也没有任何提示，
  装在别人的机器人上像是插件把机器人搞坏了；作者自己的机器人早就改成有人找就醒了。
  下面这套留成可选的硬睡档 wake_mode = hard；硬睡档第一次挡住找它的人要说一声（gate 返回 tell，main.py 发一句固定的系统提示；
  同一个人在它说的那个回来的时间之前只提示一次）：
  - 管理员 @ 它够次数（默认 2 次）→ 醒；
  - 群里几分钟里（默认 5 分钟）被够多不同的真人 @（默认 3 个人）→ 醒；
  - 私聊里他几分钟里连着发够条数（默认 3 条）→ 醒；
  - 刚说完的头几分钟（默认 2 分钟）只有管理员叫得醒；这几分钟里回一句「晚安 / 好的 / 嗯」不算叫它（不然晚安来回停不下来）；
  - 别人家的 AI 叫不醒（认 AI 插件认出来的）。
醒了 / 到点了：下次在这个对话里说话时告诉模型「N 分钟前你说了『…』然后真的去睡了，谁叫醒的」。
（11-27 promise-01）不是真人发的那一轮（别的插件、AstrBot 自己造的事件：main.py 的 origin_of 认）一律不算找它 ——
  不进 gate（不叫醒、不记 calls / n、不发硬睡提示），约束不结束；别的插件替它主动开口的，睡 / 离开 / 潜水 / 少说期间挡下（others_block）。
（11-27 promise-C2）默认档被叫一次只是「临时醒一会儿」（wake_soft_awake_min，默认 10 分钟；0 = 老样子：叫醒一次整段结束）：
  被叫醒的那条照旧 end(woke)（历史、「你刚回来…是 XX 叫回来的」都跟以前一样，live() 也空了），另记一条「临时醒着」
  （self.d["awake"]，落盘）：对话、种类、原话、几点说的、原来到几点、临时醒到几点、谁叫的。醒着期间这个对话照常；
  每来一条找它的真人消息 main.py 调 stir 往后延；到点（tick）还没人找、原来的点还没到 → 记回原来那条（同一个编号、原话、原来的点），
  过了原来的点 → 丢掉。硬睡档叫醒、管理员「/说到做到 叫醒」、面板「叫醒」（release）、它又说了要走（declare）都彻底结束。
（11-27 promise-05）它句尾说了「我去睡了 / 先潜了 / 下线了 / 去吃饭了」：main.py 马上 declare(provisional=True) 按规则先记上（不等抽取）；
  抽取回来 confirm（原地换成抽取给的种类 / 原话 / 时长，编号、谁叫过它、没回几条不变）或 withdraw（抽取说其实没有：撤掉，不进历史）。
"""

import random
import re
from datetime import timedelta

from . import privacy as pv
from .clock import dt, fmt, span

# kind → (给人看的名字, 挡什么)
#   all = 这个对话里一句都不回（v0.1.1 默认档：没叫它的不接、找它的就把它叫醒，见上面「叫醒」）/ direct = 只回 @ 它的 /
#   person = 只不回那一个人 / mod = 不发某种东西
KINDS = {
    "sleep": ("睡觉", "all"),
    "away": ("离开", "all"),
    "lurk": ("潜水", "all"),
    "quiet": ("少说", "direct"),
    "ignore": ("不理", "person"),
    "nosticker": ("不发表情包", "mod"),
}
GONE = ("sleep", "away", "lurk")
VERB = {"sleep": "去睡了", "away": "走开了", "lurk": "潜水了"}
DOZE = {"sleep": "睡", "away": "走开", "lurk": "潜水"}  # 临时醒着到点「接着…」
PROVISIONAL = "；规则先认的，等后台再认一遍"  # （promise-05）先记上的那条的「怎么算的」后面带这句（面板看得到）
OLD_PROVISIONAL = "；规则先认的，等抽取确认"  # v0.2.x 存档里的写法（确认时一起去掉）
DEFAULTS = {
    "enable": True,
    "sleep_nap_min": 30,  # 白天说要睡 = 小睡几分钟（0 = 不管「睡觉」）
    "night_from": 23,  # 夜里从几点算起
    "wake_hour": 8,  # 夜里说要睡 → 睡到几点
    "away_min": 45,
    "lurk_min": 25,
    "quiet_min": 30,
    "ignore_min": 8,
    "nosticker_min": 90,
    "stated_max_min": 720,
    # （11-27 promise-01）别的插件替它主动开口（主动聊天类插件的伪事件、4.30 别的插件 run_turn）：
    # 睡 / 离开 / 潜水 / 少说期间挡下（不算叫醒、约束不结束）；AstrBot 自带的定时任务不归这项管，照发
    "block_others_proactive": True,
    # （11-27 promise-05）它句尾说了「我去睡了 / 先潜了 / 下线了 / 去吃饭了」这一类（core/extract.strong_leave）：马上按规则先记上，
    # 不等后台抽取（抽取回来再纠正：给了约束换成它的、明确说没有就撤掉、失败 / 超时 / 到上限就留着）。关掉 = 照老样子等抽取
    "instant": True,
    "wake_admin_ats": 2,
    "wake_people": 3,
    "wake_window_min": 5,
    "wake_private_msgs": 3,
    "wake_floor_min": 2,
    "wake_mode": "soft",  # （11-10 v0.1.1）soft = 有人找就醒（默认）/ hard = 硬睡：一直叫才醒
    # （11-27 promise-C2）默认档被叫醒以后临时醒几分钟：这期间照常；每来一条找它的往后延；到点没人找、原来的点还没到 → 接着睡。
    # 0 = 叫醒一次就整段结束（老样子）
    "wake_soft_awake_min": 10,
}
JITTER = 0.15
BACK_HOURS = 12  # 「你刚回来」那句：回来以后这么久都没人跟它说话 → 作废
# 刚说完要睡的那几分钟里，对方只是应一声（晚安、好的、发个表情）—— 不算叫它
BYE = re.compile(
    r"^(?:[\W_]*(?:晚安+(?:啦|呀|哦|安)?|安安|好梦|做个好梦|睡吧|快睡吧?|去睡吧|早点睡|早睡|拜拜|再见|bye|88+6?|嗯+|好+的?|好哒|ok|行|"
    r"知道了|去吧|\[表情\]|\[图片\]|\[动画表情\])[\W_]*)+$",
    re.I,
)


class Holds:
    def __init__(self, data, tz=None, conf=None, log=None, rng=None, mask=None):
        """mask：打码器（main.py 注入 fishkit 的 Masker）—— 管这里自己打的日志（在哪、谁、它说的话）和
        「告诉过谁」那个只拿来去重的键；约束本身在存档里照旧存原样。不给 = 老样子原样写（老单测）"""
        self.mask = mask
        self.d = data if isinstance(data, dict) else {}
        # awake：（promise-C2）默认档被叫醒以后「临时醒着」的那几条（落盘：重启以后还接着算）
        for k, v in (("holds", []), ("hist", []), ("backs", []), ("awake", [])):
            if not isinstance(self.d.get(k), list):
                self.d[k] = v
        if not isinstance(self.d.get("told"), dict):  # （11-10 v0.1.1）硬睡档告诉过谁：{对话|QQ（打码时是编码）: 告诉他的那个「几点回来」}
            self.d["told"] = {}
        self.tz = tz
        self.c = dict(DEFAULTS)
        self.configure(conf)
        self.log = log or (lambda m: None)
        self.rng = rng or random.Random()
        self.dirty = False

    def configure(self, conf=None):
        for k, v in (conf or {}).items():
            if k in DEFAULTS and v is not None:
                self.c[k] = type(DEFAULTS[k])(v)

    def soft(self):
        """（11-10 v0.1.1）有人找就醒（默认）。只有明确填了 hard 才是硬睡；没填 / 填了别的 → 默认"""
        return str(self.c.get("wake_mode") or "").strip().lower() != "hard"

    def awake_min(self):
        """（promise-C2）默认档被叫醒以后临时醒几分钟（0 = 老样子：叫醒一次整段结束）"""
        try:
            return max(0.0, float(self.c.get("wake_soft_awake_min") or 0))
        except (TypeError, ValueError):
            return 0.0

    def kind_on(self, kind):
        if not self.c["enable"] or kind not in KINDS:
            return False
        key = "sleep_nap_min" if kind == "sleep" else f"{kind}_min"
        return float(self.c.get(key) or 0) > 0

    # ───────── 走多久 ─────────
    def in_night(self, now):
        nf, wh = int(self.c["night_from"]) % 24, int(self.c["wake_hour"]) % 24
        if nf == wh:
            return False
        h = dt(now, self.tz).hour
        return (h >= nf or h < wh) if nf > wh else (nf <= h < wh)

    def plan(self, kind, stated=None, now=0.0):
        """→ (秒, 怎么算的)"""
        if stated:
            m = max(3.0, min(float(self.c["stated_max_min"]), float(stated)))
            return m * 60 * (1 + self.rng.uniform(-0.05, 0.05)), f"它自己说的 {round(float(stated))} 分钟"
        if kind == "sleep" and self.in_night(now):
            d = dt(now, self.tz)
            w = d.replace(hour=int(self.c["wake_hour"]) % 24, minute=0, second=0, microsecond=0)
            if w.timestamp() <= now:
                w += timedelta(days=1)
            until = w.timestamp() + self.rng.uniform(0, 10) * 60
            sec = max(180.0, until - now)
            return sec, f"夜里说要睡 → 睡到 {fmt(now + sec, self.tz, '%H:%M')} 左右"
        base = float(self.c["sleep_nap_min"] if kind == "sleep" else self.c.get(f"{kind}_min") or 30)
        sec = base * 60 * (1 + self.rng.uniform(-JITTER, JITTER))
        return sec, ("白天说要睡 = 小睡" if kind == "sleep" else "没说多久，按默认") + f" {round(base)} 分钟"

    # ───────── 记一条 ─────────
    def declare(self, conv, umo, scene, kind, say, stated=None, who="", who_name="", now=0.0, provisional=False, names=()):
        """→ (那条, "") / (None, 为什么没记)。
        provisional：（promise-05）规则先认的（句尾的「我去睡了」，没等抽取）—— 带个记号，抽取回来 confirm / withdraw；
        names：日志里原话要换成首字的名字（它这句里可能叫了对方的名字）。
        睡觉 / 离开 / 潜水（「人不在」）：这个对话里「临时醒着」的那条一起结束（它又说了要走，以这句为准）"""
        if not self.kind_on(kind):
            return None, f"「{KINDS.get(kind, (kind,))[0]}」这一种没开"
        hold = KINDS[kind][1]
        if hold == "person" and not who:
            return None, "认不出不理谁"
        for r in self.live(conv, now):
            # 同一种的换成新的；睡觉 / 离开 / 潜水是同一类「人不在」，一个对话里只留最新的一条
            same = r["kind"] == kind and (hold != "person" or r.get("who") == str(who))
            if same or (kind in GONE and r["kind"] in GONE):
                self._drop(r)
        if kind in GONE:
            self._clear_awake(conv)
        sec, why = self.plan(kind, stated, now)
        self.d["seq"] = int(self.d.get("seq") or 0) + 1
        rec = {
            "id": f"h{self.d['seq']}",
            "kind": kind,
            "conv": str(conv),
            "umo": str(umo or conv),
            "scene": "group" if scene == "group" else "private",
            "say": str(say or "")[:60],
            "t0": float(now),
            "until": float(now) + sec,
            "plan": why + (PROVISIONAL if provisional else ""),
            "who": str(who or "") if hold == "person" else "",
            "who_name": str(who_name or "")[:20] if hold == "person" else "",
            "calls": [],
            "n": 0,
        }
        if stated:
            rec["stated"] = float(stated)
        if provisional:
            rec["provisional"] = True
        self.d["holds"].append(rec)
        self.dirty = True
        nm = pv.names_of(rec["who_name"]) + [str(x) for x in names or () if x]
        self.log(
            f"{pv.where(conv, self.mask)} 机器人说「{pv.log_say(rec['say'], 30, self.mask, nm)}」→ 真的{KINDS[kind][0]}"
            + (f"（不理「{pv.who(rec['who_name'], rec['who'], self.mask)}」）" if hold == "person" else "")
            + f" {span(sec)}（{rec['plan']}）"
        )
        return rec, ""

    def _drop(self, rec):
        if rec in self.d["holds"]:
            self.d["holds"].remove(rec)
            self.dirty = True

    # ───────── 规则先记上的那条：抽取回来以后（promise-05）─────────
    def find(self, rid):
        """按编号找：正在生效的那条，或者被叫醒后「临时醒着」的那条 → (那条, "live" / "awake") / (None, "")"""
        rid = str(rid or "")
        if not rid:
            return None, ""
        r = next((x for x in self.d["holds"] if x.get("id") == rid), None)
        if r is not None:
            return r, "live"
        a = next((x for x in self.d["awake"] if x.get("id") == rid), None)
        return (a, "awake") if a is not None else (None, "")

    def confirm(self, rid, kind, say="", stated=None, now=0.0):
        """抽取确认了规则先记上的那条（rid）→ (那条, 怎么了)：
          "live"  还在生效：原地换成抽取给的（种类、原话、说了多久；种类和时长都没变就不动到点的时间），
                  编号、几点说的、谁叫过它、没回几条都不变（中间挡下的那几条照样算进「这期间没回 N 条」）；
          "awake" 已经被叫醒、正临时醒着：照样改那条（到点接着睡时按它）；
          "gone"  已经不在了（管理员让它回来、它又说了新的一句顶掉了、到点了）：不再记；
          "off"   抽取给的这一种没开（或者不是「人不在」）：先记上的那条撤掉"""
        rec, where = self.find(rid)
        if rec is None:
            return None, "gone"
        if not self.kind_on(kind) or kind not in GONE:
            self.withdraw(rid, now)
            return None, "off"
        t0 = float(rec.get("t0") or now)
        old = rec.get("stated")
        changed = kind != rec.get("kind") or (bool(stated) and (not old or abs(float(stated) - float(old)) >= 1))
        if changed:
            sec, why = self.plan(kind, stated, t0)
            rec["until"], rec["plan"] = t0 + sec, why
        else:
            rec["plan"] = str(rec.get("plan") or "").replace(PROVISIONAL, "").replace(OLD_PROVISIONAL, "")
        rec["kind"] = kind
        if str(say or "").strip():
            rec["say"] = str(say)[:60]
        if stated:
            rec["stated"] = float(stated)
        rec.pop("provisional", None)
        self.dirty = True
        self.log(
            f"{pv.where(rec.get('conv'), self.mask)} 抽取确认了「{pv.log_say(rec.get('say'), 30, self.mask)}」→ {KINDS[kind][0]}"
            + (f"，到 {fmt(float(rec['until']), self.tz, '%H:%M')}（{rec['plan']}）" if changed else "")
            + ("（这会儿被叫醒着，到点接着算）" if where == "awake" else "")
        )
        return rec, where

    def withdraw(self, rid, now=0.0):
        """抽取说其实没有「人不在」的约束 → 撤掉规则先记上的那条（还在生效的、被叫醒后临时醒着的都撤；还没告诉模型的
        「你刚回来」也拿掉：它没真走）。不进历史。只撤带记号的（已经被抽取确认过的不动）→ 撤了几条"""
        rid, n, say, conv = str(rid or ""), 0, "", ""
        if not rid:
            return 0
        for r in [x for x in self.d["holds"] if x.get("id") == rid and x.get("provisional")]:
            say, conv = r.get("say", ""), r.get("conv", "")
            self._drop(r)
            n += 1
        for a in [x for x in self.d["awake"] if x.get("id") == rid and x.get("provisional")]:
            say, conv = a.get("say", ""), a.get("conv", "")
            self._drop_awake(a)
            n += 1
        if n:
            backs = [b for b in self.d["backs"] if not (b.get("id") == rid and b.get("conv") == conv)]
            if len(backs) != len(self.d["backs"]):
                self.d["backs"][:] = backs
            self.dirty = True
            self.log(f"{pv.where(conv, self.mask)} 抽取说「{pv.log_say(say, 30, self.mask)}」不是要走：规则先记上的那条撤掉了")
        return n

    # ───────── 临时醒着（promise-C2）─────────
    def awake(self, conv, now):
        """这个对话正在「临时醒着」的那条 / None（默认档被叫醒以后的那几分钟；live() 不含它：这期间照常，不挡）。
        约束关了、这一种关了、临时醒几分钟填了 0 → 当没有（下一圈 tick 丢掉，不再接着睡）"""
        if self.awake_min() <= 0:
            return None
        for a in self.d["awake"]:
            if (a.get("conv") == str(conv) and float(a.get("awake_until") or 0) > now and float(a.get("until") or 0) > now
                    and self.kind_on(a.get("kind"))):
                return a
        return None

    def _drop_awake(self, a):
        if a in self.d["awake"]:
            self.d["awake"].remove(a)
            self.dirty = True

    def _clear_awake(self, conv):
        """这个对话的「临时醒着」彻底结束（不再接着睡）→ 去掉了几条"""
        gone = [a for a in self.d["awake"] if a.get("conv") == str(conv)]
        for a in gone:
            self._drop_awake(a)
        return len(gone)

    def _doze(self, rec, now, by="", admin=False):
        """默认档被叫醒（整条已经照旧 end 了）：另记一条「临时醒着」→ 那条 / None（填了 0、不是「人不在」、
        原来的点在临时醒着的这几分钟里就到了 —— 不用再接着睡）"""
        m = self.awake_min()
        until = float(rec.get("until") or now)
        if m <= 0 or rec.get("kind") not in GONE or until <= now + m * 60:
            return None
        self._clear_awake(rec.get("conv"))
        a = {
            "id": rec.get("id"),
            "kind": rec.get("kind"),
            "conv": str(rec.get("conv")),
            "umo": str(rec.get("umo") or rec.get("conv")),
            "scene": rec.get("scene") or "group",
            "say": rec.get("say", ""),
            "t0": float(rec.get("t0") or now),
            "until": until,
            "at": float(now),
            "awake_until": float(now) + m * 60,
            "by": str(by or "")[:20],
            "by_admin": bool(admin),
            "wakes": int(rec.get("wakes") or 0) + 1,
        }
        for k in ("stated", "provisional"):
            if rec.get(k):
                a[k] = rec[k]
        self.d["awake"].append(a)
        self.dirty = True
        self.log(f"{pv.where(a['conv'], self.mask)} 临时醒着：{round(m)} 分钟没人找就接着{DOZE.get(a['kind'], '走开')}"
                 f"（到 {fmt(until, self.tz, '%H:%M')}）")
        return a

    def stir(self, conv, now):
        """临时醒着的时候又有人找它（main.py 只在真人、找它、不是指令、不是别人家的 AI 时调）→ 往后延到现在 + N 分钟 → 那条 / None。
        再往后延就过了原来的点（反正不会再接着睡了）→ 这条直接结束"""
        a = self.awake(conv, now)
        if a is None:
            return None
        new = float(now) + self.awake_min() * 60
        if new >= float(a.get("until") or 0):
            self._drop_awake(a)
            self.log(f"{pv.where(a.get('conv'), self.mask)} 临时醒着又有人找：原来的点之前都醒着了，不再接着{DOZE.get(a.get('kind'), '走开')}")
            return None
        if new > float(a.get("awake_until") or 0):
            a["awake_until"] = new
            self.dirty = True
        return a

    def _resume(self, a, now):
        """临时醒着到点了、原来的点还没到 → 接着睡：记回原来那条（同一个编号、原话、几点说的、原来的点），没回几条重新数。
        这个对话里已经有别的「人不在」在生效（不该有：它又说要走时临时醒着就结束了）→ 不叠"""
        self._drop_awake(a)
        conv = str(a.get("conv"))
        if any(r.get("kind") in GONE for r in self.live(conv, now)):
            return None
        kind, until = a.get("kind"), float(a.get("until") or now)
        m = round(self.awake_min())
        rid = a.get("id")
        if not rid or any(r.get("id") == rid for r in self.d["holds"]):
            self.d["seq"] = int(self.d.get("seq") or 0) + 1
            rid = f"h{self.d['seq']}"
        rec = {
            "id": rid,
            "kind": kind,
            "conv": conv,
            "umo": str(a.get("umo") or conv),
            "scene": a.get("scene") or "group",
            "say": a.get("say", ""),
            "t0": float(a.get("t0") or now),
            "until": until,
            "plan": f"被叫醒后 {m} 分钟没人找，接着{DOZE.get(kind, '走开')}（到 {fmt(until, self.tz, '%H:%M')}）",
            "who": "",
            "who_name": "",
            "calls": [],
            "n": 0,
            "resumed": float(a.get("awake_until") or now),
            "wakes": int(a.get("wakes") or 1),
            "woke_by": str(a.get("by") or "")[:20],
        }
        for k in ("stated", "provisional"):
            if a.get(k):
                rec[k] = a[k]
        self.d["holds"].append(rec)
        self.dirty = True
        self.log(
            f"{pv.where(conv, self.mask)} 被「{pv.by(a.get('by'), self.mask)}」叫醒后 {m} 分钟没人找 → 接着{DOZE.get(kind, '走开')}"
            f"（「{pv.log_say(a.get('say'), 30, self.mask)}」，到 {fmt(until, self.tz, '%H:%M')}，还有 {span(until - now)}）"
        )
        return rec

    # ───────── 查 ─────────
    def live(self, conv, now):
        """这个对话里正在生效的。约束总开关关了、或者这一种的时长填了 0：已经记着的也不挡
        （挡消息、发送前复查、表情包、每轮的状态都走这里，所以关掉马上照常回）"""
        return [
            r
            for r in self.d["holds"]
            if r.get("conv") == str(conv) and float(r.get("until") or 0) > now and self.kind_on(r.get("kind"))
        ]

    def has(self, conv, kind, now):
        return next((r for r in self.live(conv, now) if r["kind"] == kind), None)

    def gone(self, conv, now):
        """这个对话里它是不是「人不在」（睡觉 / 离开 / 潜水）→ 那条 / None"""
        return next((r for r in self.live(conv, now) if r["kind"] in GONE), None)

    # ───────── 每条要回的消息过一下 ─────────
    def gate(self, conv, scene, uid, name, directed, admin=False, ai=False, text="", now=0.0):
        """→ {"block": 不回, "woke": 被这条叫醒的那条, "why", "rec"}
        directed：这条在找它（群里 @ / 引用 / 叫名字；私聊每条都算）—— 只有这种才算叫它"""
        out = {"block": False, "woke": None, "why": "", "rec": None}
        uid = str(uid)
        for rec in self.live(conv, now):
            hold = KINDS[rec["kind"]][1]
            if hold == "all":
                self.dirty = True
                if directed and not ai:
                    early = now - float(rec["t0"]) < float(self.c["wake_floor_min"]) * 60
                    bye = early and not admin and bool(BYE.match(str(text or "").strip()))
                    if not bye:
                        rec["calls"] = (rec.get("calls") or [])[-39:] + [
                            {"uid": uid, "name": str(name or "")[:20], "ts": float(now), "admin": bool(admin), "text": str(text or "")[:60]}
                        ]
                    if self.soft():  # （11-10 v0.1.1 审查 VP1-15）默认：有人找它就醒（刚说完时只回一句晚安的不算）
                        woke, why = (False, "刚说完时回的「晚安 / 好的」不算找它") if bye else (True, "有人找它就醒")
                    else:
                        woke, why = self._wake(rec, scene, now)
                    if woke:
                        self.end(rec, now, "woke", by=name or uid, by_admin=admin, why=why)
                        if self.soft():  # （promise-C2）默认档：只是临时醒一会儿，没人找接着睡（填了 0 = 老样子）
                            self._doze(rec, now, name or uid, admin)
                        else:  # 硬睡档叫醒 = 彻底结束
                            self._clear_awake(conv)
                        out["woke"], out["why"] = rec, why
                        continue
                    out["why"] = why
                    if not bye and not self.soft() and self._tell(rec, uid, now):
                        out["tell"] = True  # 硬睡档：第一次挡住找它的这个人 → 让 main.py 说一声
                elif directed and ai:
                    out["why"] = "别人家的 AI 叫不醒"
                rec["n"] = int(rec.get("n") or 0) + 1  # 它错过了几条（叫醒它的那条不算：那条照常回）
                out["block"], out["rec"] = True, rec
            elif hold == "person" and uid == rec.get("who"):
                out["block"], out["rec"], out["why"] = True, rec, "说了不理他"
            elif hold == "direct" and not directed and not out["block"]:
                out["block"], out["rec"], out["why"] = True, rec, "说了少说：没 @ 它的不回"
        return out

    def would_block(self, conv, uid, directed, now, ai=False):
        """只看不记：这一条现在该不该回（发送前复查用：它刚说了要走，还在路上的那条回复别发了）→ 挡它的那条 / None
        （11-10 v0.1.1）默认档（有人找就醒）：还在路上的那条是回找它的人的（不是别人家的 AI）→ 照常发"""
        for rec in self.live(conv, now):
            hold = KINDS[rec["kind"]][1]
            if hold == "all" and directed and not ai and self.soft():
                continue
            if hold == "all" or (hold == "person" and str(uid) == rec.get("who")) or (hold == "direct" and not directed):
                return rec
        return None

    def others_block(self, conv, now):
        """（11-27 promise-01）别的插件替它主动开口的这一轮（不是真人发的：主动聊天类插件造的伪事件、4.30 别的插件 run_turn）挡不挡
        → 挡它的那条 / None。它说了去睡 / 离开 / 潜水（人不在）或者少说两句 → 挡；「不理某人」不管（伪事件的发送人是编的，
        比如群里最后说话的那个人）。关了 block_others_proactive → 不挡。
        只看不记：不算找它（不叫醒、不记 calls / n、不发硬睡提示），约束也不结束"""
        if not self.c.get("block_others_proactive", True):
            return None
        return self.gone(conv, now) or self.has(conv, "quiet", now)

    def _told_key(self, conv, uid):
        """「告诉过谁」的键（只拿来去重）：给了打码器就存编码（存档里少一处原号；升级前存的原样键到点自己清掉），没给照旧"""
        if self.mask is None or not callable(getattr(self.mask, "key", None)):
            return f"{conv}|{uid}"
        return f"{self.mask.key('c', conv)}|{self.mask.key('u', uid)}"

    def _tell(self, rec, uid, now):
        """（11-10 v0.1.1）硬睡档：这个人要不要说一声 → True 只给一次。
        记的是「告诉过他几点回来」：那个点之前不再说（它中途被叫醒又去睡，同一晚也不重复）；过了那个点下次再挡住他才再说"""
        key = self._told_key(rec.get("conv"), uid)
        if float(self.d["told"].get(key) or 0) > now:
            return False
        self.d["told"][key] = float(rec.get("until") or now)
        self.dirty = True
        return True

    def _wake(self, rec, scene, now):
        c = self.c
        calls = [x for x in rec.get("calls") or [] if now - float(x.get("ts") or 0) <= float(c["wake_window_min"]) * 60]
        boss = [x for x in calls if x.get("admin")]
        if int(c["wake_admin_ats"]) > 0 and len(boss) >= int(c["wake_admin_ats"]):
            return True, f"管理员 {c['wake_window_min']} 分钟里叫了 {len(boss)} 次"
        if now - float(rec["t0"]) < float(c["wake_floor_min"]) * 60:
            return False, f"刚说完 {c['wake_floor_min']} 分钟内只有管理员叫得醒"
        if scene == "group":
            people = {x["uid"] for x in calls}
            if int(c["wake_people"]) > 0 and len(people) >= int(c["wake_people"]):
                return True, f"{c['wake_window_min']} 分钟里 {len(people)} 个人 @ 它"
            return False, f"{c['wake_window_min']} 分钟里 {len(people)} 个人 @ 它（要 {c['wake_people']} 个才醒）"
        mine = [x for x in calls if not x.get("admin")]
        if int(c["wake_private_msgs"]) > 0 and len(mine) >= int(c["wake_private_msgs"]):
            return True, f"他 {c['wake_window_min']} 分钟里连着发了 {len(mine)} 条"
        return False, f"他 {c['wake_window_min']} 分钟里发了 {len(mine)} 条（要 {c['wake_private_msgs']} 条才醒）"

    # ───────── 结束 ─────────
    def end(self, rec, now, how="time", by="", by_admin=False, why=""):
        """how：time 到点 / woke 被叫醒 / off 管理员关掉 → 记进历史；「人不在」和「不理」的留一句给下次说话"""
        self._drop(rec)
        b = {
            "conv": rec.get("conv"),
            "kind": rec.get("kind"),
            "say": rec.get("say", ""),
            "t0": rec.get("t0"),
            "end": float(now),
            "planned": float(rec.get("until") or now) - float(rec.get("t0") or now),
            "how": how,
            "by": str(by or "")[:20],
            "by_admin": bool(by_admin),
            "n": int(rec.get("n") or 0),
            "who": rec.get("who", ""),
            "who_name": rec.get("who_name", ""),
            "why": str(why or "")[:60],
            "id": rec.get("id", ""),  # （promise-05）抽取说其实没有、撤掉先记上的那条时，连没告诉模型的「你刚回来」一起拿掉
        }
        # （promise-C2）中间被叫醒过、没人找又接着睡的那条：回来的那句照实写一句「中间被谁叫起来过」
        for k in ("resumed", "wakes", "woke_by"):
            if rec.get(k):
                b[k] = rec[k]
        self.d["hist"] = (self.d.get("hist") or [])[-29:] + [b]
        if KINDS.get(rec.get("kind"), ("", ""))[1] in ("all", "person"):
            self.d["backs"] = [x for x in self.d["backs"] if not (x.get("conv") == b["conv"] and x.get("kind") == b["kind"])][-40:] + [b]
        self.dirty = True
        what = {"woke": f"被「{pv.by(by, self.mask)}」叫回来了", "off": "被关掉了"}.get(how, "到点了")
        say = pv.log_say(str(rec.get("say")), 24, self.mask, pv.names_of(rec.get("who_name")))
        self.log(
            f"{pv.where(rec.get('conv'), self.mask)} {KINDS.get(rec.get('kind'), ('?',))[0]}结束：{what}（「{say}」"
            f"过了 {span(now - float(rec.get('t0') or now))}"
            + (f"，本来要 {span(b['planned'])}" if how != "time" else "")
            + (f"，这期间没回 {b['n']} 条" if b["n"] else "")
            + (f"；{why}" if why else "")
            + "）"
        )
        return b

    def tick(self, now, resumed=None):
        """到点的约束结束 → 结束了的那几条。
        （promise-C2）先看「临时醒着」：原来的点过了 / 约束或这一种关了 / 临时醒几分钟改成 0 → 丢掉（不再接着睡）；
        临时醒到点了、原来的点还没到 → 接着睡（记回原来那条）。resumed：给一个 list 就把接着睡的那几条放进去（后台记事件用）"""
        out = []
        for a in list(self.d["awake"]):
            if float(a.get("until") or 0) <= now or self.awake_min() <= 0 or not self.kind_on(a.get("kind")):
                self._drop_awake(a)
            elif float(a.get("awake_until") or 0) <= now:
                r = self._resume(a, now)
                if r is not None and resumed is not None:
                    resumed.append(r)
        for r in list(self.d["holds"]):
            if float(r.get("until") or 0) <= now:
                # 按它本来该结束的时候记（机器人关着那阵子过了点，回来才看到，不能算成刚刚才回来）
                out.append(self.end(r, float(r["until"]), "time"))
        backs = [x for x in self.d["backs"] if now - float(x.get("end") or 0) < BACK_HOURS * 3600]
        if len(backs) != len(self.d["backs"]):
            self.d["backs"][:] = backs
            self.dirty = True
        for k in [k for k, v in self.d["told"].items() if float(v or 0) <= now]:  # （11-10 v0.1.1）过了点的「告诉过谁」清掉
            del self.d["told"][k]
            self.dirty = True
        return out

    def release(self, conv=None, rid=None, by="管理员", now=0.0):
        """管理员 / 面板让它回来 → 结束了几条（「临时醒着」的那条也算：彻底结束，不再接着睡）"""
        n = 0
        for r in list(self.d["holds"]):
            if (rid and r.get("id") == rid) or (not rid and conv and r.get("conv") == conv):
                if float(r.get("until") or 0) > now:
                    self.end(r, now, "off", by=by, by_admin=True)
                    n += 1
        for a in list(self.d["awake"]):
            if (rid and a.get("id") == rid) or (not rid and conv and a.get("conv") == conv):
                self._drop_awake(a)
                if float(a.get("until") or 0) > now:
                    self.log(f"{pv.where(a.get('conv'), self.mask)} 临时醒着结束：「{pv.by(by, self.mask)}」叫醒了，不再接着"
                             f"{DOZE.get(a.get('kind'), '走开')}")
                    n += 1
        return n

    # ───────── 回来以后 ─────────
    def backs_for(self, conv, uid=""):
        """这个对话里刚结束、还没告诉模型的（「不理」那种只在那个人来说话时给）"""
        return [
            b
            for b in self.d["backs"]
            if b.get("conv") == str(conv) and (KINDS.get(b.get("kind"), ("", ""))[1] != "person" or b.get("who") == str(uid))
        ]

    def consume_backs(self, shown):
        ids = {(b.get("conv"), b.get("kind"), b.get("end")) for b in shown or ()}
        keep = [b for b in self.d["backs"] if (b.get("conv"), b.get("kind"), b.get("end")) not in ids]
        if len(keep) != len(self.d["backs"]):
            self.d["backs"][:] = keep
            self.dirty = True

    def drop_person(self, uid):
        """他后来被认出是别人家的 AI：他叫过它的记录拿掉（不算数）"""
        for r in self.d["holds"]:
            before = len(r.get("calls") or [])
            r["calls"] = [x for x in r.get("calls") or [] if x.get("uid") != str(uid)]
            if len(r["calls"]) != before:
                self.dirty = True

    # ───────── 面板 ─────────
    def snapshot(self, now):
        return {
            "live": [
                {
                    "id": r["id"],
                    "kind": r["kind"],
                    "name": KINDS[r["kind"]][0],
                    "conv": r["conv"],
                    "say": r.get("say", ""),
                    "t0": r["t0"],
                    "until": r["until"],
                    "left_min": round((float(r["until"]) - now) / 60),
                    "plan": r.get("plan", ""),
                    "who": r.get("who", ""),
                    "who_name": r.get("who_name", ""),
                    "calls": len(r.get("calls") or []),
                    "n": int(r.get("n") or 0),
                    "provisional": bool(r.get("provisional")),  # （promise-05）规则先记上的、还没等到抽取确认
                }
                for r in self.d["holds"]
                if float(r.get("until") or 0) > now and self.kind_on(r.get("kind"))
            ],
            "hist": list(self.d.get("hist") or [])[-30:][::-1],
            # （promise-C2）默认档被叫醒以后「临时醒着」的（面板画「临时醒着，还剩 x 分钟」）
            "awake": [
                {
                    "id": a.get("id"),
                    "kind": a.get("kind"),
                    "name": KINDS[a["kind"]][0],
                    "conv": a.get("conv"),
                    "say": a.get("say", ""),
                    "t0": a.get("t0"),
                    "until": a.get("until"),
                    "at": a.get("at"),
                    "awake_until": a.get("awake_until"),
                    "left_min": max(1, round((float(a.get("awake_until") or now) - now) / 60)),
                    "until_left_min": round((float(a.get("until") or now) - now) / 60),
                    "by": a.get("by", ""),
                    "by_admin": bool(a.get("by_admin")),
                    "provisional": bool(a.get("provisional")),
                    "text": f"临时醒着，还剩 {max(1, round((float(a.get('awake_until') or now) - now) / 60))} 分钟",
                }
                for a in self.d["awake"]
                if a.get("kind") in KINDS and self.awake(a.get("conv"), now) is a
            ],
        }

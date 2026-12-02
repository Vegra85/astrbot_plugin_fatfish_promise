# -*- coding: utf-8 -*-
"""后台干活的：每 20 秒看一次（约束到点了没、承诺表里有没有到点的事）；机器人说完话以后在后台抽它答应了什么。

到点那一下：
  - 给模型这一件事的状态（谁、哪天答应的、原话、现在几点、晚了多久）让它自己写那句，插件发到那个对话（群里 @ 那个人）；
  - 同一个地方（群 / 私聊）两条至少隔 20 秒，没轮到的下一圈再发；
  - （promise-22）先看这个会话里还能不能说话：会话里关了本插件 / 会话被停用了（4.30 的会话覆盖、4.29.4 的会话管理）→ 明确发不了，
    记成没做成（原因写人话），不叫模型；读不到当允许。约束到点结束（tick）照常；
  - 先看发不发得出去（不叫模型）：QQ 没连上 → 过一会儿再看；不是好友 / 机器人被禁言 → 明确发不了，直接记成没做成
    （禁言知道几点解、又在宽限内的，到点再发一次）；
  - （统一做法一.6）再问一圈兄弟插件（群管说了算让它安静 / 静音、他说过别接他的话…）：说不行 → 跟禁言一样宽限内再试，
    过了宽限记成没做成；用户自己要的提醒，活人感的免打扰时段不挡（kind=direct）；
  - 那句只写一次：写好存在这件事上，没发出去的重试只重发、不再叫模型；重试越隔越久（1、2、5、10 分钟……），
    补上时状态里写晚了多久；过了宽限（默认 1 小时）→ 记成没做成，他下次来找机器人时告诉模型欠着一个道歉
    （插件不会自己跑去道歉）；同一件事同一个原因的日志 10 分钟一行；
  - 模型叫不通：发一句系统口吻的「（系统提示）到点了：……」（能关）；
  - 开机时已经过点很久（超过宽限）的不补，直接记成没做成；
  - （promise-03 / 16）写那句用这个对话正在用的人格（bridge.persona_info），带上这个对话最近几句聊天（bridge.history：最多 6 条、
    600 字，当 contexts；拿到了才传，假的 Bridge 没有这两个方法就照老样子）；插件给的还是只有这件事的状态（speak_prompt，E1）。
预览到点那句（promise-C7，preview：面板 / 管理员私聊指令点了、又确认了才跑）：跟到点一样先查（会话开关、QQ 连着没有、能不能发、
  兄弟插件让不让说），都过了才叫模型写 —— 只给看：不发、不改 due / tries、不存 draft、不记做了；同一件事同时只跑一次。
  名额 preview 每天 PREVIEW_DAILY 次，另外也算进到点那句的总数（到点那句的每日上限数的是两样合起来的）。
花钱（统一做法一.3，core/spend.py；名额是宿主的 spend，假宿主没有 = 不限）：抽取、到点那句调模型之前先占名额，
  到每日 / 每个对话每小时上限、填了 0、连续失败熔断 → 不调：抽取这句不认（记一条「没记上」事件），
  到点那句发系统提示（关着就算没发出去、宽限内再试）；失败不扣名额。抽取的回答看不懂再问一次（也算名额）。
没记上的都记成事件（promise-13；kind reject / skip / yield，带 cat 种类、打码的人键 uk / 对话键 ck、机器人那句的前 20 个字
  —— 字里有，另外单放一份 say：第 8 批「/说到做到」给本人那一行、体检按 cat 分类都读这几个字段）：
  reject：核对没通过（cat 见 core/extract.reject_cat）、表里记不上（满了 / 今天满了…）、抽取超时（timeout）、
          两次都看不懂（unparsable）、名额不够（quota / trip / off / error）；
  skip：对方是别人家的 AI（ai）；yield：交给了 AstrBot 自带的定时任务（future_task，promise-02；v0.3.0 起整轮交给它）。
（v0.3.0，Mario 定的）这一轮模型用 AstrBot 自带的定时任务（future_task）定成了提醒、「这一轮就不记」开着（tasks.yield_to_future_task，
  默认开）：main.py 那一轮根本不来抽；万一已经交来抽了（send_message_to_user 先发、future_task 后定的那一轮），抽回来也只认「说了去睡」
  那一类，到点的事 / 没说时间的答应 / 取消 / 改 / 做完了一律不记（_turn_yield），记一条 yield。开关关着 → 不让：两边都记、到点各提醒一次
  （跟 v0.2 里关掉这一项一样）。
（promise-01）不是真人发起的那一轮（x["holds_only"]：别的插件 / AstrBot 造的事件）只认约束（它自己说的「我先睡了」）：
  不记到点的事 / 没说时间的答应 / 取消 / 改 / 做完了，也不记「不理某人」（伪事件的发送人是编的）、不记「没记上」。
（promise-05）x["provisional"]：句尾的「我去睡了」main.py 已经按规则先记上了（那条的编号）。抽回来：
  抽到了「人不在」→ holds.confirm 原地换成它给的（种类 / 原话 / 时长，编号、没回几条不变；那条被叫醒后正临时醒着 → 改临时醒着那条；
  已经被让回来 / 换成了新说的一句 → 不再记）；抽取根本没说「人不在」、或者说的是「不走 / 不睡」→ holds.withdraw 撤掉；
  抽取失败 / 超时 / 两次都看不懂 / 名额不够 / 说了但没核对上 → 留着（不调模型的那条照样算数）。
（promise-C2）每一圈 tick：默认档被叫醒以后临时醒着、到点没人找、原来的点还没到 → 接着睡（记一条事件）。
（11-27 第 7 批）送达稳健：
  - （promise-09）QQ 风控（core/failure.py 的 RISK：retcode 1200 + EventChecker，或者明确写着「风控」）：同一个号 10 分钟里被拦 2 次
    → 整个号暂停主动发送（Circuit，宿主的 circuit 落盘；假宿主没有 → 自己的一份只在内存里）；暂停期间到点的事不叫模型、不发、
    不去查能不能发，改到暂停结束再试（过了宽限 → 记成没做成、欠一个道歉）；被拦的那次不再试别的路（同一个号）；
    1400「服务器繁忙」这类照旧越隔越久地重试、不算风控。发送失败按种类记个数（circuit.tally，风控单独一类）；
  - （promise-10）被提醒的人不在这个群了（bridge.precheck 明确查到的）：重复的停掉（table.stop：暂停、写明原因、记一条事件，
    面板看得到、能恢复），一次性的记成没做成；第一次查到「不是成员」先等一分钟再查一次（precheck 给 TARGET_UNSURE + 一分钟后）；
  - （promise-23③）私聊发不出去、退回群里 @ 时：20 秒间隔按实际要发 / 发出去的那个目的地查、记（以前只查、只记私聊那个）。
隐私：日志和「最近发生的」里，对话写成群# / 私聊（人#）编号、名字只留第一个字、原话截短（core/privacy.py，打码器是宿主的 masker）。
"""

import asyncio
import time

from astrbot.api import logger

from .. import fishkit as fk
from ..core import privacy as pv
from ..core.clock import fmt, now_text, when_text
from ..core.conf import num
from ..core.extract import KIND_ALIAS, NOT_LEAVING_WHY, SYSTEM, TYPE_ALIAS, build_prompt, parse, reject_cat, retry_prompt, validate
from ..core.failure import OFFLINE, RISK, RISK_HITS, RISK_HOLD, RISK_WINDOW, TARGET_LEFT, Circuit, Throttle
from ..core.hold import GONE, KINDS
from ..core.scene import clean_line, fallback_line, speak_prompt
from ..core.table import LIVE, Gap, is_group
from ..core.when import repeat_full

TAG = "[说到做到]"
CHAT_EXTRACT_DAILY = 100  # 抽取模型留空（用的是对话模型，往往最贵）、每日上限又没改过（还是 300）→ 按这个算
CHAT_SPEAK_DAILY = 100  # （11-27 复查）到点那句的模型留空（用这个对话正在用的模型）、每日上限又没改过（还是 200）→ 按这个算
PREVIEW_DAILY = 20  # 预览到点那句：每天最多叫模型写几次（固定，不进配置；另外也算进到点那句的总数）
SPEAK_POOL = ("speak", "preview")  # 到点那句的每日上限数的是这两样合起来的次数
REJECT_GAP = 3600  # 「这句没认（到上限 / 熔断 / 填了 0 / 超时 / 对方是 AI）」的事件：同一个对话、同一种原因一小时最多记一条（别把「最近发生的」刷满）
NO_TEXT = "模型没写出要说的话"
SAY_CLIP = 20  # 「没记上」事件里机器人那句最多几个字
TYPE_TEXT = {"task": "到点的事", "promise": "没说时间的答应", "cancel": "取消", "edit": "改", "hold": "「说了去睡」这类话", "done": "做完了"}


def private_umo(t):
    pid = str(t.get("conv") or "").split(":", 1)[0] or "aiocqhttp"
    return f"{pid}:FriendMessage:{t.get('who')}"


def dest_of(t):
    """这件事发到哪（排队用）：群里 @ → 那个群；私聊发 → 那个人"""
    if t.get("via") == "private" or not is_group(t.get("conv")):
        return private_umo(t)
    return str(t.get("conv"))


def platform_of(t):
    """这件事走哪个平台实例（风控按它整号暂停）：对话的第一段"""
    return str(t.get("conv") or "").split(":", 1)[0] or "aiocqhttp"


def hold_item(it):
    """抽出来的这一项是不是约束（「我去睡了」这类）：不是真人发起的那一轮只认这种（promise-01）"""
    if not isinstance(it, dict):
        return False
    typ = str(it.get("type") or "").strip().lower()
    return TYPE_ALIAS.get(typ, typ) == "hold"


def gone_item(it):
    """抽出来的这一项是不是「人不在」的约束（睡 / 离开 / 潜水）：规则先记上的那条，抽取里有没有提到它（promise-05）"""
    if not hold_item(it):
        return False
    kind = str(it.get("kind") or "").strip().lower()
    return KIND_ALIAS.get(kind, kind) in GONE


class Runner:
    def __init__(self, host):
        self.h = host
        self.gap = Gap(20.0)
        self.loop_task = None
        self.jobs = set()
        self.swept = False
        self.firing = set()
        self.previewing = set()  # 正在预览的编号（同一件事同时只跑一次：连点只叫一次模型）
        self.last_speak = None  # 最近一次到点那句叫模型时用的 {at, model, persona, persona_how, history}（体检看；没有原话、没有号码）
        self.logs = Throttle(600)
        self._own_mask = None
        self._own_circuit = None
        self._rej_last = {}  # (事件, 种类, 对话) → 上次记「这句没认」事件的时刻

    # ───────── 打码 / 记一笔 ─────────
    @property
    def mask(self):
        """宿主的打码器（main.py 的 masker：盐存在本插件自己的数据目录）；宿主没有（单测的假宿主）→ 自己的临时一份"""
        m = getattr(self.h, "masker", None)
        if m is None:
            if self._own_mask is None:
                self._own_mask = fk.Masker()
            m = self._own_mask
        return m

    @property
    def circuit(self):
        """（promise-09）QQ 风控的整号暂停：宿主的 circuit（main.py：状态在存档的 stats 里，重启还在）；
        宿主没有（单测的假宿主）→ 自己的一份（只在内存里）"""
        c = getattr(self.h, "circuit", None)
        if c is None:
            if self._own_circuit is None:
                self._own_circuit = Circuit({})
            c = self._own_circuit
        return c

    def _where(self, conv):
        return self.mask.where(conv)

    def _who(self, name, uid=""):
        return pv.who(name, uid, self.mask)

    def _what(self, t, n, text=None):
        """这件事的「做什么」（或者给它写的那句）：他的名字只留第一个字、截到 n 个字、长数字换掉"""
        return pv.hide(t.get("what") if text is None else text, n, self.mask, pv.names_of(t.get("who_name")))

    def _event(self, kind, text, now, **extra):
        """「最近发生的」：宿主有 add_event（打码 + 标记）就走它，没有（单测的假宿主）直接记。
        extra：cat（原因的种类）、uk / ck（打码的人键 / 对话键）；老的假 store 不认这几个字段 → 只记字"""
        fn = getattr(self.h, "add_event", None)
        if callable(fn):
            fn(kind, text, now, **extra)
            return
        try:
            self.h.store.event(kind, text, now, **extra)
        except TypeError:
            self.h.store.event(kind, text, now)

    async def _save(self, force=False):
        """存盘：宿主有 save_async（写盘放进线程）就走它，没有（单测的假宿主）走同步的 save"""
        fn = getattr(self.h, "save_async", None)
        if callable(fn):
            await fn(force)
        else:
            self.h.save(force)

    # ───────── 名额（core/spend.py）─────────
    def _spend(self):
        """宿主的名额（main.py 的 spend）；没有（单测的假宿主）→ None = 不限"""
        return getattr(self.h, "spend", None)

    def extract_daily(self):
        """抽取的每日上限（0 = 不调）。抽取模型留空（用的是对话模型，往往最贵）、这项又没改过 → 按更低的 CHAT_EXTRACT_DAILY 算"""
        return self._extract_daily()[0]

    def _extract_daily(self):
        """→ (抽取的每日上限, 是不是因为抽取模型留空才按更低的算)"""
        h = self.h
        n = num(h.c("extract", "daily_max", 300), 300, 0, 9999)
        if n == 300 and not str(h.c("extract", "provider_id", "") or "").strip():
            return CHAT_EXTRACT_DAILY, True
        return n, False

    def per_conv_hour(self):
        """抽取：每个对话每小时的上限（0 = 不调）"""
        return num(self.h.c("extract", "per_conv_hour", 30), 30, 0, 999)

    def speak_daily(self):
        """到点那句：每天最多叫模型写几句（0 = 不叫模型写）；预览也算在里面。
        （11-27 复查，统一做法一.3 第 3 条）到点那句的模型留空（用的是这个对话正在用的模型，往往最贵）、这项又没改过（还是 200）
        → 按更低的 CHAT_SPEAK_DAILY 算（跟抽取一样）"""
        return self._speak_daily()[0]

    def _speak_daily(self):
        """→ (到点那句的每日上限, 是不是因为模型留空才按更低的算)"""
        h = self.h
        n = num(h.c("tasks", "speak_daily_max", 200), 200, 0, 9999)
        if n == 200 and not str(h.c("tasks", "speak_provider_id", "") or "").strip():
            return CHAT_SPEAK_DAILY, True
        return n, False

    def preview_left(self, now=None):
        """今天还能预览几次：自己每天 PREVIEW_DAILY 次以内，也在到点那句的总数以内（宿主没有 spend → 按 PREVIEW_DAILY 算）"""
        sp = self._spend()
        if sp is None:
            return PREVIEW_DAILY
        now = self.h.now() if now is None else now
        a = sp.view("preview", PREVIEW_DAILY, now)
        b = sp.view("speak", self.speak_daily(), now, pool=SPEAK_POOL)
        return max(0, min(a["max"] - a["used"], b["max"] - b["used"]))

    def _conv_key(self, conv):
        return self.mask.key("c", conv)

    # ───────── 后台任务 ─────────
    def start(self):
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self.loop_task is None or self.loop_task.done():
            self.loop_task = loop.create_task(self._loop())

    def stop(self):
        if self.loop_task:
            self.loop_task.cancel()
        for j in list(self.jobs):
            j.cancel()

    def spawn(self, coro):
        try:
            j = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()
            return None
        self.jobs.add(j)
        j.add_done_callback(self.jobs.discard)
        return j

    async def _loop(self):
        await asyncio.sleep(min(3.0, self.h.tick_sec()))
        while True:
            try:
                await self.round()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning(fk.clip(f"{TAG} 后台出错（下一圈照常）：{e!r}", 300))
            await asyncio.sleep(self.h.tick_sec())

    async def round(self):
        h = self.h
        h.reload_conf()
        if not h.on():
            return
        now = h.now()
        if not self.swept:  # 开机第一圈：过点很久的不补，直接记成没做成
            self.swept = True
            for t in h.table.sweep(now):
                self._event("missed", f"#{t['n']}「{self._what(t, 30)}」开机时已经过点很久了，记成没做成", now)
        resumed = []  # （promise-C2）默认档被叫醒以后临时醒着、到点没人找 → 接着睡的那几条
        for b in h.holds.tick(now, resumed=resumed):
            say = pv.hide(b.get("say", ""), 20, self.mask, pv.names_of(b.get("who_name")))
            self._event("hold_end", f"{self._where(b.get('conv'))} {say} 到点结束", now)
        for r in resumed:
            say = pv.hide(r.get("say", ""), 20, self.mask)
            self._event("hold", f"{self._where(r.get('conv'))} 机器人说「{say}」→ {r.get('plan')}", now)
        # （v0.3.0，统一做法十一.4「这一阵」）面板里暂停到某个点的重复提醒：到点自己恢复（中间过掉的几次不补）
        wake = getattr(h.table, "wake_paused", None)
        for t, ok, why in (wake(now) if callable(wake) else ()):
            if ok:
                self._event("resume", f"#{t['n']}「{self._what(t, 30)}」暂停到点了，自己恢复 → 下一次 {when_text(t['due'], now, h.table.tz)}", now)
            else:
                self._event("resume", f"#{t['n']}「{self._what(t, 30)}」暂停到点了：{why}", now)
        ph = getattr(h, "panel_holds", None)  # 面板设的「先别认答应的事」：到点的清掉（各记一行日志）
        if ph is not None:
            try:
                ph.sweep(now)
            except Exception as e:  # noqa: BLE001  记日志出错不影响到点的事
                logger.debug(fk.clip(f"{TAG} 「这一阵」到点清理出错：{e!r}", 200))
        h.table.prune(now)
        if h.tasks_on():
            for t in h.table.due_now(now):
                if t.get("n") in self.firing:
                    continue
                self.firing.add(t.get("n"))
                try:
                    await self.fire(t)
                except Exception as e:
                    if self.logs.ok(t.get("n"), "出错", time.time()):
                        logger.warning(fk.clip(f"{TAG} #{t.get('n')} 到点去做出错（过一会儿再试）：{e!r}", 300))
                    h.table.failed(t, "出错了", h.now())
                finally:
                    self.firing.discard(t.get("n"))
        await self._save()  # 合并写（最快 3 秒一次），写盘放进线程

    # ───────── 到点去做 ─────────
    def _say_fail(self, t, kind, why):
        """「没发出去」的日志：同一件事、同一个原因 10 分钟最多一行"""
        if self.logs.ok(t.get("n"), why, time.time()):
            logger.info(f"{TAG} #{t.get('n')} {'私聊' if kind == 'private' else '群里'}没发出去（{why}）")

    def _missed(self, t, why, now, note):
        h = self.h
        if h.table.failed(t, why, now, final=True) == "missed":
            self._event("missed", f"#{t['n']}「{self._what(t, 30)}」{note}，记成没做成（{why}）", now)

    @staticmethod
    def _ways(t):
        """这件事到点有哪几条路发（按先后）：要私聊 / 私聊里答应的 → 私聊那个人；群里答应的 → 原来的群 @ 他
        （私聊发不出去（不是好友）→ 退回群里 @ 他）"""
        group = is_group(t.get("conv"))
        ways = []
        if t.get("via") == "private" or not group:
            ways.append(("private", private_umo(t), None))
        if group:
            ways.append(("group", str(t.get("conv")), t.get("who")))
        return ways

    async def _session_ways(self, t, ways, quiet=False):
        """（promise-22）这几条路里，会话里关了本插件 / 会话被停用了的不走 → (还能走的, 头一个走不了的原因（人话）)。
        群里那条路把记下时的会话（开了会话隔离时是「人_群」那个）和这个群都问一遍，有一个明确关了就不走。
        假的 Bridge（单测）没有 session_ok → 都能走；问的时候出错 / 读不到 → 当允许。quiet：预览用，不打「没发出去」的日志"""
        fn = getattr(self.h.bridge, "session_ok", None)
        if not callable(fn):
            return ways, ""
        keep, why0 = [], ""
        for kind, umo, at in ways:
            cands = [umo] if kind == "private" else [str(t.get("umo") or umo), umo]
            ok, why = True, ""
            for u in dict.fromkeys(cands):
                try:
                    ok, why, _how = await fn(u)
                except Exception:  # noqa: BLE001
                    ok, why = True, ""
                if not ok:
                    break
            if ok:
                keep.append((kind, umo, at))
            else:
                why0 = why0 or why
                if not quiet:
                    self._say_fail(t, kind, why)
        return keep, why0

    def _family_ways(self, t, ways, quiet=False):
        """（统一做法一.6）兄弟插件让不让说（群管说了算、各插件的 fishkit_status）→ (还能走的, 头一个说不行的原因)。
        假的 Bridge 没有 family_ok → 都能走；问的时候出错 → 当同意（fishkit 里群管 / 活人感出错本来就从轻：先不说）"""
        fn = getattr(self.h.bridge, "family_ok", None)
        if not callable(fn):
            return ways, ""
        keep, why0 = [], ""
        for kind, umo, at in ways:
            try:
                ok, why, _who = fn(umo, t.get("who"))
            except Exception:  # noqa: BLE001
                ok, why = True, ""
            if ok:
                keep.append((kind, umo, at))
            else:
                why0 = why0 or why
                if not quiet:
                    self._say_fail(t, kind, why)
        return keep, why0

    def _gone(self, t, now):
        """（promise-10）被提醒的人不在这个群了（接口明确说的）：重复的停掉（暂停、写明原因，面板看得到、能恢复）；一次性的记成没做成"""
        h = self.h
        if t.get("repeat") and h.table.stop(t, TARGET_LEFT, now):
            self._event("stop", f"#{t['n']}「{self._what(t, 30)}」停了：「{self._who(t.get('who_name'), t.get('who'))}」"
                                f"不在这个群了（面板里能看到、能恢复）", now)
            logger.info(f"{TAG} #{t['n']} 被提醒的人不在这个群了：这件重复的停了（面板里能恢复）")
            return
        self._missed(t, TARGET_LEFT, now, "被提醒的人不在这个群了")

    def _risk_held(self, t, until, now):
        """（promise-09）QQ 风控、整个号暂停主动发送着：这件不叫模型、不发，改到暂停结束再试；暂停结束已经晚过宽限 → 记成没做成"""
        if self.h.table.failed(t, RISK_HOLD, now, retry_at=until) == "missed":
            self._event("missed", f"#{t['n']}「{self._what(t, 30)}」QQ 风控暂停着、到宽限也恢复不了，记成没做成", now)

    def _risk_hit(self, t, pk, now):
        """（promise-09）发的时候被 QQ 风控拦了：记一次；10 分钟里够 2 次 → 整个号暂停（这件改到暂停结束、过了宽限记成没做成），
        还不够 → 照常越隔越久地重试（写好的那句留着）"""
        cu = self.circuit.hit(pk, now)
        if cu:
            self._event("risk", f"QQ 风控：{RISK_WINDOW // 60} 分钟里拦了 {RISK_HITS} 次，主动发消息暂停到 {fmt(cu, self.h.tz, '%m-%d %H:%M')}"
                                "（到点的事改到那以后再发；面板里能手动解除）", now)
            self._risk_held(t, cu, now)
            return
        if self.h.table.failed(t, RISK, now) == "missed":
            self._event("missed", f"#{t['n']}「{self._what(t, 30)}」一直发不出去（{RISK}），记成没做成", now)

    @staticmethod
    def still_due(t, now):
        """（11-27 复查）这件这会儿还该去做：还没做、是到点的事、到点了、没在等下一次重试。
        一圈里的到点名单只算一次，一件一件做的中间要等（会话开关、查群成员、叫模型最长 60 秒）—— 这期间面板 / 抽取改了别的件
        （推迟、改时间、取消、暂停），轮到它时得照改过的来"""
        try:
            return (t.get("status") == "pending" and t.get("kind", "task") == "task" and t.get("due") is not None
                    and float(t["due"]) <= now and now >= float(t.get("next_try") or 0))
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _same(t, snap):
        """开始做的时候记下的那几样（状态、时间、内容）还一样：中途被取消 / 推迟 / 改了 → 这次不发"""
        return (t.get("status"), t.get("due"), t.get("what")) == snap

    async def fire(self, t):
        h = self.h
        now = h.now()
        if not self.still_due(t, now):
            return False  # 同一圈里排在前面的那件正在做的时候，这件被推迟 / 取消 / 改了：照改过的来
        snap = (t.get("status"), t.get("due"), t.get("what"))
        dest = dest_of(t)
        if not self.gap.ok(dest, time.time()):
            return False  # 同一个地方刚发过：下一圈再发
        if h.bridge.is_ai(t.get("who")) or (str(t.get("by")) != str(t.get("who")) and h.bridge.is_ai(t.get("by"))):
            for x in h.table.drop_person(t.get("who"), "对方是别人家的 AI", now):
                self._event("cancel", f"#{x['n']} 划掉：对方后来被认出是别人家的 AI", now)
            return False
        if h.table.overdue(t, now):
            self._missed(t, t.get("why") or "到点那会儿没发出去", now, "晚过宽限还没做成")
            return False
        # 0a.（promise-09）这个号被 QQ 风控、主动发送暂停着：不叫模型、不发、不去查（不碰 QQ），改到暂停结束
        pk = platform_of(t)
        cu = self.circuit.until(pk, now)
        if cu:
            self._risk_held(t, cu, now)
            return False
        ways = self._ways(t)  # 私聊发不出去（不是好友）→ 回原来的群 @ 他
        # 0.（promise-22）会话开关：这个会话里本插件被关了 / 会话被停用了 → 这条路不走；都走不了 → 明确发不了（不叫模型、不再试）
        ways, why_s = await self._session_ways(t, ways)
        if not ways:
            self._missed(t, why_s or "这个会话里发不了", now, "这个会话里发不了")
            return False
        # 1. 先看发不发得出去（不叫模型）：QQ 没连上 → 过一会儿再看；不是好友 / 被禁言 → 这条路不走
        if not h.bridge.connected(ways[0][1]):
            self._say_fail(t, ways[0][0], OFFLINE)
            h.table.failed(t, OFFLINE, now, offline=True)
            return False
        usable, why0, until, left = [], "", 0.0, False
        for kind, umo, at in ways:
            why, definitive, mute_until = await h.bridge.precheck(kind, umo, t.get("who"))
            if definitive:
                self._say_fail(t, kind, why)
                left = left or why == TARGET_LEFT
                why0, until = why0 or why, max(until, float(mute_until or 0))
                continue
            usable.append((kind, umo, at))
        if not usable:
            if left:  # （promise-10）被提醒的人不在这个群了（别的路也走不了）：重复的停掉、一次性的记成没做成
                self._gone(t, now)
                return False
            back = until - time.time() + now + 5 if until else 0.0  # 禁言几点解（换成插件的钟）
            limit = float(t.get("due") or now) + float(h.table.c["grace_min"]) * 60
            if back and back <= limit:
                h.table.failed(t, why0, now, retry_at=back)  # 宽限内能解禁：到点再发一次，中间不试
            else:
                self._missed(t, why0, now, "明确发不了")
            return False
        # 1b.（统一做法一.6）兄弟插件说这会儿不行（群管让它安静 / 静音…）：跟禁言一样宽限内再试（越隔越久），过了宽限记成没做成；不叫模型
        usable, why_f = self._family_ways(t, usable)
        if not usable:
            why_f = why_f or "兄弟插件说现在不行"
            if h.table.failed(t, why_f, now) == "missed":
                self._event("missed", f"#{t['n']}「{self._what(t, 30)}」一直没轮到说（{why_f}），过了宽限记成没做成", now)
            return False
        # 1c.（promise-23③）实际要走的那条路（私聊走不了、退回群里 @）也得隔够 20 秒：那个群刚发过别的 → 下一圈再发
        first = usable[0][1]
        if first != dest and not self.gap.ok(first, time.time()):
            return False
        # 2. 写那句：这一次（同一个 due）写过了就用写好的 —— 重试只重发，不再叫模型
        if not self._same(t, snap):
            return False  # 上面查的这几秒里他取消了 / 改了时间 / 推迟了（面板、抽取都会改表）：这次不发，照改过的来
        d = h.table.draft(t)
        if d:
            text, by = d
        else:
            due0, what0 = t.get("due"), t.get("what")
            late = max(0.0, now - float(t.get("due") or now))
            if not t.get("tries") and late < 600:
                late = 0.0  # 排队 / 刚开机耽误了几分钟：不算晚（别让它为这几分钟找理由）
            gone = h.holds.gone(t.get("conv"), now)
            text, why = await self._compose(t, now, late, gone)
            by = "模型写的"
            if not text and h.fallback_on():  # 模型叫不通 / 没写出来 / 今天的名额用完了：发系统提示
                text, by = fallback_line(t, h.tz), "系统提示"
            if t.get("status") != "pending" or t.get("due") != due0 or t.get("what") != what0:
                return False  # 写的这几秒里他取消了 / 改了时间：这次不发，照改过的来
            if not text:
                if h.table.failed(t, why or NO_TEXT, now) == "missed":
                    self._event("missed", f"#{t['n']}「{self._what(t, 30)}」一直没写成（{why or NO_TEXT}），记成没做成", now)
                return False
            h.table.save_draft(t, text, by)
        # 3. 发（发之前再看一眼：草稿那一路没叫模型、一路发到底，取消 / 推迟也得拦得住）
        ok, why, where, hopeless, sent_to = False, "", "", True, ""
        for kind, umo, at in usable:
            if not self._same(t, snap):
                return False
            if umo != first and not self.gap.ok(umo, time.time()):
                hopeless = False  # 这条退路刚发过别的：这次先不走（不算明确发不了，下次再试）
                continue
            ok, why, definitive = await h.bridge.send(umo, text, at)
            if ok:
                where, sent_to = kind, umo
                break
            self.circuit.tally(why, h.now())
            self._say_fail(t, kind, why)
            if why == RISK:
                hopeless = False
                break  # （promise-09）被风控拦了：同一个号，别的路也别试了
            hopeless = hopeless and definitive
        now2 = h.now()
        if not ok:
            if why == RISK:
                self._risk_hit(t, pk, now2)
            elif hopeless:
                self._missed(t, why or "发不出去", now2, "明确发不了")
            elif h.table.failed(t, why or "发不出去", now2, offline=why == OFFLINE) == "missed":
                self._event("missed", f"#{t['n']}「{self._what(t, 30)}」一直发不出去，记成没做成", now2)
            return False
        self.circuit.ok(pk, now2)
        self.gap.mark(sent_to or dest, time.time())  # （promise-23③）按实际发出去的那个目的地记 20 秒
        h.table.done(t, text, now2, by)
        self._event(
            "done",
            f"#{t['n']} 到点{'私聊发给' if where == 'private' else '在群里 @ '}「{self._who(t.get('who_name'), t.get('who'))}」：{self._what(t, 40, text)}"
            + ("（系统提示）" if by == "系统提示" else ""),
            now2,
        )
        logger.info(f"{TAG} #{t['n']} 到点做了 → {self._what(t, pv.LOG_SAY, text)}")
        umo = private_umo(t) if where == "private" else str(t.get("umo") or t.get("conv"))
        line = (f"@{t.get('who_name') or t.get('who')} " if where == "group" else "") + text
        await h.bridge.remember(umo, "（到点了：你之前答应的事）", line)
        await self._save(force=True)
        return True

    async def compose(self, t, now, late, gone):
        """让模型用自己的话写到点那句；叫不通 / 没写出来 / 名额不够 → None"""
        return (await self._compose(t, now, late, gone))[0]

    async def _persona(self, umo):
        """（promise-03）这个对话正在用的人格 → (提示, {id, how})。宿主的 Bridge 有 persona_info 就用它；
        假的 Bridge（单测）只有 persona → 照老样子，id 不知道"""
        fn = getattr(self.h.bridge, "persona_info", None)
        if callable(fn):
            p = await fn(umo)
            p = p if isinstance(p, dict) else {}
            return str(p.get("prompt") or ""), p
        return str(await self.h.bridge.persona(umo) or ""), {"id": None, "how": ""}

    async def _history(self, umo):
        """（promise-16）这个对话最近几句聊天（bridge.history，最多 6 条、600 字）；Bridge 没有这个方法 / 出错 / 没有 → []"""
        fn = getattr(self.h.bridge, "history", None)
        if not callable(fn):
            return []
        try:
            out = await fn(umo)
        except Exception:  # noqa: BLE001
            return []
        if not isinstance(out, list):
            return []
        return [dict(m) for m in out if isinstance(m, dict) and m.get("role") in ("user", "assistant") and m.get("content")]

    def _note_speak(self, info, now):
        """到点那句叫了模型：记下用的模型 / 人格 / 带了几句聊天（体检「到点那句用的哪个人格」；没有原话、没有号码）。
        宿主的存档有 stats 节就也记一份（重启后还看得到上一次）"""
        rec = {"at": int(now), **{k: info.get(k) for k in ("model", "persona", "persona_how", "history")}}
        self.last_speak = rec
        data = getattr(getattr(self.h, "store", None), "data", None)
        st = data.get("stats") if isinstance(data, dict) else None
        if isinstance(st, dict):
            st["speak_last"] = rec

    async def _compose(self, t, now, late, gone, info=None, feature="speak"):
        """→ (那句 / None, 没写成的原因)。调模型之前先占名额（宿主有 spend 时）：
          到点那句（feature=speak）：每日上限数的是到点那句 + 预览合起来的次数；
          预览（feature=preview）：每天 PREVIEW_DAILY 次以内，也在到点那句的总数以内（到点那句填了 0 / 停着 → 也不预览）；
        到上限 / 填了 0 / 连续失败停着 → 不调（原因写进这件事，宽限内再试时照样先看名额，不花钱）；失败不扣名额。
        人格用这个对话正在用的那个（_persona），最近的聊天拿到了才当 contexts 传（_history；假的 Bridge.llm 没有这个参数）。
        info：给一个 dict 就把用的模型 / 人格 / 带了几句聊天填进去（预览、体检看）"""
        h = self.h
        info = info if isinstance(info, dict) else {}
        umo = str(t.get("umo") or t.get("conv"))
        try:
            if not await h.bridge.llm_allowed(umo):
                return None, NO_TEXT
            pid = await h.bridge.provider_id(h.c("tasks", "speak_provider_id", ""), umo)
            persona, pinfo = await self._persona(umo)
            chat = await self._history(umo)
            prompt = speak_prompt(t, now, h.tz, h.tz_label, late, t.get("late_why") or t.get("why") or "", gone)
        except Exception as e:
            logger.warning(fk.clip(f"{TAG} #{t.get('n')} 到点那句模型没写成：{e!r}", 200))
            return None, NO_TEXT
        info.update({"model": str(pid or ""), "persona": pinfo.get("id"), "persona_how": str(pinfo.get("how") or ""), "history": len(chat)})
        sp = self._spend()
        if sp is not None:
            if feature == "preview":
                ok, why, _cat = sp.take("preview", PREVIEW_DAILY, now=h.now(), under=("speak", self.speak_daily(), SPEAK_POOL))
            else:
                daily, lowered = self._speak_daily()
                note = f"；到点那句的模型留空（在用这个对话正在用的模型），没改过的上限按 {daily} 算" if lowered else ""
                ok, why, _cat = sp.take("speak", daily, now=h.now(), pool=SPEAK_POOL, note=note)
            if not ok:
                return None, why
        if feature == "speak":
            self._note_speak(info, now)
        try:
            if chat:
                raw = await h.bridge.llm(pid, persona, prompt, 60, contexts=chat)
            else:
                raw = await h.bridge.llm(pid, persona, prompt, 60)
        except Exception as e:
            if sp is not None:
                sp.done(feature, False, now=h.now())
            logger.warning(fk.clip(f"{TAG} #{t.get('n')} {'预览' if feature == 'preview' else '到点'}那句模型没写成：{e!r}", 200))
            return None, NO_TEXT
        if sp is not None:
            said = "\n".join(str(m.get("content") or "") for m in chat)
            sp.done(feature, True, resp=getattr(raw, "resp", None), model=pid, prompt_text=f"{persona}\n{said}\n{prompt}",
                    reply_text=str(raw or ""), now=h.now())
        return clean_line(raw) or None, NO_TEXT

    # ───────── 预览到点那句（promise-C7）─────────
    async def preview(self, t, now=None):
        """管理员「预览到点那句」：跟到点一样先查（对方是不是别人家的 AI、过没过宽限、会话开关、QQ 连着没有、能不能发、
        兄弟插件让不让说），都过了才叫模型写那句 —— 只给看：不发、不改 due / tries、不存 draft、不记做了、不动「同一个地方隔 20 秒」。
        写的时候按「到点那一刻」写（还没到点的按排好的时间；已经过点在补的按现在、照写晚了多久）。
        名额：preview（每天 PREVIEW_DAILY 次）+ 算进到点那句的总数；同一件事同时只跑一次（连点只叫一次模型），正在发的不预览。
        → {"n", "ok"（写出来了没有）, "text", "by"（模型写的 / 系统提示）, "why"（没写的原因）, "way"（到点走哪条路：private / group）,
           "notes"（预检查里看到的）, "model", "persona", "persona_how", "history"（带了几句聊天）, "busy"（这次没跑：正在预览 / 正在发）}"""
        n = t.get("n") if isinstance(t, dict) else None
        res = {"n": n, "ok": False, "text": "", "by": "", "why": "", "way": "", "notes": [], "model": "", "persona": None,
               "persona_how": "", "history": 0, "busy": False}
        if n is not None and n in self.firing:
            res.update(busy=True, why="这件正在发，稍后再试")
            return res
        if n is not None and n in self.previewing:
            res.update(busy=True, why="这件正在预览，等它写完")
            return res
        if not isinstance(t, dict) or t.get("kind", "task") != "task" or t.get("status") not in LIVE or not t.get("due"):
            res["why"] = "只有还没做的到点的事能预览"
            return res
        if not self.h.tasks_on():
            res["why"] = "到点的事关着：到点不会发"
            return res
        self.previewing.add(n)
        try:
            return await self._preview(t, res, now)
        finally:
            self.previewing.discard(n)

    async def _preview(self, t, res, now=None):
        h = self.h
        now = h.now() if now is None else float(now)
        if h.bridge.is_ai(t.get("who")) or (str(t.get("by")) != str(t.get("who")) and h.bridge.is_ai(t.get("by"))):
            res["why"] = "对方后来被认出是别人家的 AI：到点那一圈会划掉这件"
            return res
        if t.get("status") == "pending" and h.table.overdue(t, now):
            res["why"] = "已经晚过宽限：到点那一圈会记成没做成"
            return res
        cu = self.circuit.until(platform_of(t), now)
        if cu:  # （promise-09）跟到点一样：风控暂停着不叫模型
            res["why"] = (f"QQ 风控，主动发消息暂停到 {fmt(cu, h.tz, '%m-%d %H:%M')}：到点要还暂停着，会等暂停结束再发"
                          "（过了宽限记成没做成）")
            return res
        if t.get("status") == "paused":
            res["notes"].append("这件暂停着：恢复以后才会到点去发")
        ways, why_s = await self._session_ways(t, self._ways(t), quiet=True)
        if not ways:
            res["why"] = f"到点会发不出去：{why_s or '这个会话里发不了'}"
            return res
        if not h.bridge.connected(ways[0][1]):
            res["why"] = f"{OFFLINE}：到点那会儿要还是这样，会过一会儿再试"
            return res
        usable, why0 = [], ""
        for kind, umo, at in ways:
            why, definitive, _until = await h.bridge.precheck(kind, umo, t.get("who"))
            if definitive:
                why0 = why0 or why
                res["notes"].append(f"{'私聊' if kind == 'private' else '群里'}发不了：{why}")
                continue
            usable.append((kind, umo, at))
        if not usable:
            res["why"] = f"到点会发不出去：{why0}"
            return res
        usable, why_f = self._family_ways(t, usable, quiet=True)
        if not usable:
            res["why"] = f"这会儿不让说（{why_f or '兄弟插件说现在不行'}）：到点要还这样，会在宽限内再试"
            return res
        res["way"] = usable[0][0]
        due = float(t.get("due") or now)
        at = max(due, now)  # 按到点那一刻写：还没到点的用排好的时间
        late = max(0.0, now - due)
        if not t.get("tries") and late < 600:
            late = 0.0
        if not await h.bridge.llm_allowed(str(t.get("umo") or t.get("conv"))):
            res["notes"].append("这个会话关了 AI：到点不叫模型写")
            if h.fallback_on():
                res.update(ok=True, text=fallback_line(t, h.tz), by="系统提示")
            else:
                res["why"] = "这个会话关了 AI、系统提示也关着：到点会算没发出去"
            return res
        info = {}
        text, why = await self._compose(t, at, late, h.holds.gone(t.get("conv"), at), info=info, feature="preview")
        for k in ("model", "persona", "persona_how", "history"):
            if k in info:
                res[k] = info[k]
        if not text:
            res["why"] = why or NO_TEXT
            if h.fallback_on():
                res["notes"].append("到点那会儿要也这样，会改发系统提示")
            return res
        res.update(ok=True, text=text, by="模型写的")
        logger.info(f"{TAG} #{t.get('n')} 预览了到点那句（不发）→ {self._what(t, pv.LOG_SAY, text)}")
        return res

    # ───────── 机器人说完话：抽它答应了什么 ─────────
    async def _ask_extract(self, x, pid, prompt):
        """抽取调一次模型 → 回答的字；没调（到上限 / 熔断 / 填了 0：记一条「这句没认」）或者没调成（出错 / 超时）→ None。
        先占名额（每日上限 + 这个对话每小时上限），失败不扣"""
        h, sp = self.h, self._spend()
        scope = self._conv_key(x["conv"])
        if sp is not None:
            daily, lowered = self._extract_daily()
            note = f"；抽取模型留空（在用对话模型），没改过的上限按 {daily} 算" if lowered else ""
            ok, why, cat = sp.take("extract", daily, hourly_max=self.per_conv_hour(), scope=scope, now=h.now(), note=note)
            if not ok:
                self._reject(x, cat, why)
                return None
        timeout = h.c("extract", "timeout_sec", 30)
        try:
            raw = await h.bridge.llm(pid, SYSTEM, prompt, timeout)
        except Exception as e:
            if sp is not None:
                sp.done("extract", False, scope=scope, now=h.now())
            logger.warning(fk.clip(f"{TAG} 抽取没调成（这句不记）：{e!r}", 200))
            if isinstance(e, asyncio.TimeoutError):  # 超时记一条「没记上」（promise-13）；别的失败只进日志（失败不算名额、连着失败会熔断）
                self._reject(x, "timeout", f"认得太慢（等了 {num(timeout, 30)} 秒）")
            return None
        if sp is not None:
            sp.done("extract", True, resp=getattr(raw, "resp", None), model=pid, prompt_text=SYSTEM + prompt,
                    reply_text=str(raw or ""), scope=scope, now=h.now())
        return raw

    # ───────── 没记上的：都记成事件（promise-13）─────────
    def _say(self, x):
        """机器人那句：前 20 个字（他的名字只留第一个字、长数字换掉）"""
        return pv.hide(x.get("bot"), SAY_CLIP, self.mask, pv.names_of(x.get("name")))

    def _note(self, x, kind, cat, text, limit=False):
        """「最近发生的」里记一条没记上的（kind：reject / skip / yield），带 cat 和打码的人键 uk、对话键 ck
        （masker.key，纯字母、没有原号；第 8 批拿它分类给体检和指令、按人过滤）。text 里已经是打过码的字。
        limit：同一个对话、同一种原因一小时最多记一条（到上限 / 熔断以后每句筛中的都会走到这儿）→ 记了没有"""
        now = self.h.now()
        if limit:
            key = (kind, cat, str(x.get("conv")))
            if now - self._rej_last.get(key, -1e18) < REJECT_GAP:
                return False
            self._rej_last[key] = now
            if len(self._rej_last) > 500:
                self._rej_last = {k: v for k, v in self._rej_last.items() if now - v < REJECT_GAP}
        m = self.mask
        # say：机器人那句的前 20 个字（打过码）单独再放一份 ——（第 8 批）本人发「/说到做到」时那一行「最近没记上的」直接用它
        self._event(kind, text, now, cat=cat, uk=m.key("u", x.get("uid")), ck=m.key("c", x.get("conv")), say=self._say(x))
        return True

    def _reject(self, x, cat, why):
        """抽取没去认这句（cat：quota 到上限 / trip 连续失败停着 / off 填了 0 / error 账本出错 / timeout 抽取超时 /
        unparsable 两次都看不懂）。除了「看不懂」，同一个对话、同一种原因一小时最多记一条"""
        self._note(
            x, "reject", cat,
            f"{self._where(x.get('conv'))}「{self._who(x.get('name'), x.get('uid'))}」这句没去认（{why}）：「{self._say(x)}」",
            limit=cat != "unparsable",
        )

    def _reject_item(self, x, it, why):
        """抽出来的一项核对没通过（时间没看懂、抄的话对不上、编号不是他的……）：记一条，cat 按原因归类（core/extract.reject_cat）"""
        nm = pv.names_of(x.get("name"))
        typ = str(it.get("type") or "").strip().lower() if isinstance(it, dict) else ""
        label = TYPE_TEXT.get(typ, "一项")
        self._note(
            x, "reject", reject_cat(why),
            f"{self._where(x.get('conv'))}「{self._who(x.get('name'), x.get('uid'))}」的{label}没记上"
            f"（{pv.hide(why, 40, self.mask, nm)}）：「{self._say(x)}」",
        )

    def skipped_mixed(self, x):
        """（11-27 复查 13）4.30：这一轮混进了别人的话（追加输入把同一个会话里别人的消息并进来了），它这句像是答应了到点的事 /
        没说时间的事 —— 分不清是答应谁的：这一轮不记，记一条 skip（cat=mixed；面板、「/说到做到」里看得到原因），
        同一个对话一小时最多一条"""
        self._note(
            x, "skip", "mixed",
            f"{self._where(x.get('conv'))}「{self._who(x.get('name'), x.get('uid'))}」这一轮混进了别人的话（4.30 追加输入）："
            f"到点的事 / 答应分不清是答应谁的，这一轮不记：「{self._say(x)}」",
            limit=True,
        )

    def skipped_noted(self, x, why=""):
        """（v0.3.0，统一做法十一.4）面板「这一阵」设了这里先别认答应的事：它这句像是答应了到点的事 / 没说时间的事 —— 不记、也不去认
        （不花钱），记一条 skip（cat=noted；面板「最近没记上的」、「/说到做到」里看得到原因），同一个对话一小时最多一条"""
        self._note(
            x, "skip", "noted",
            f"{self._where(x.get('conv'))}「{self._who(x.get('name'), x.get('uid'))}」{why or '面板设了这里先别认答应的事'}："
            f"这句不记、也没去认：「{self._say(x)}」",
            limit=True,
        )

    def skipped_ai(self, x):
        """（promise-13）它跟别人家的 AI 答应了到点的事：本来就不进表，这句也没去抽（不花钱）—— 记一条 skip（cat=ai），
        同一个对话一小时最多一条"""
        self._note(
            x, "skip", "ai",
            f"{self._where(x.get('conv'))}「{self._who(x.get('name'), x.get('uid'))}」是别人家的 AI：跟它约的不进表、没去认：「{self._say(x)}」",
            limit=True,
        )

    def skipped_future(self, x, dropped=()):
        """（v0.3.0，Mario 定的）这一轮模型用 AstrBot 自带的定时任务定成了提醒：这一轮整个交给 AstrBot —— 不记到点的事 / 没说时间的答应，
        也不调模型认（main.py 那一轮就不来抽；抽回来才看见的，这里把那几项丢掉）。记一条 yield（cat=future_task；面板「最近没记上的」、
        「/说到做到」里看得到原因）。dropped：抽回来丢掉的那几项（日志用）"""
        n = len([a for a in dropped or () if isinstance(a, dict)])
        logger.info(f"{TAG} {self._where(x.get('conv'))}「{self._who(x.get('name'), x.get('uid'))}」这一轮模型用 AstrBot 自带的定时任务定了提醒："
                    f"这一轮交给 AstrBot，不记{f'（抽回来的 {n} 项丢掉）' if n else '、也不去认'}")
        self._note(
            x, "yield", "future_task",
            f"{self._where(x.get('conv'))}「{self._who(x.get('name'), x.get('uid'))}」这一轮模型用 AstrBot 自带的定时任务定了提醒："
            f"这一轮交给 AstrBot，这里不记：「{self._say(x)}」",
        )

    def _turn_yield(self, x):
        """（v0.3.0）这一轮整个交给 AstrBot 吗：模型这一轮用 future_task 定成了（x["future"] 是 main.py 记的同一个列表，抽的时候可能才有）、
        「AstrBot 的定时任务这一轮定了，这一轮就不记」开着（默认开）"""
        return bool(x.get("future")) and bool(self.h.c("tasks", "yield_to_future_task", True))

    async def extract(self, x):
        """x：从事件上抄下来的 {conv, umo, scene, uid, name, admin, ai, bot, user, now, mine, src, future, holds_only, provisional}
        （src：这段字是从哪来的 sent / send_tool / stream / sibling；future：这一轮 AstrBot 自带定时任务定了什么，main.py 记的，可能没有；
        holds_only：不是真人发起的那一轮，只认约束，promise-01；provisional：规则先记上的那条的编号，promise-05，可能没有）。
        回答看不懂：带上截短的原回答再问一次（算名额）；还看不懂才放弃（记一条「没记上」，cat=unparsable）"""
        h = self.h
        try:
            pid = await h.bridge.provider_id(h.c("extract", "provider_id", ""), x["umo"])
            lines = [self._mine_line(t, x["now"]) for t in x["mine"]]
            prompt = build_prompt(now_text(x["now"], h.tz, h.tz_label), x["scene"], x["name"], x["user"], x["bot"], lines)
        except Exception as e:
            logger.warning(fk.clip(f"{TAG} 抽取没调成（这句不记）：{e!r}", 200))
            return
        raw = await self._ask_extract(x, pid, prompt)
        if raw is None:
            return
        items = parse(raw)
        if items is None:
            # 模型的回答里可能抄着原话（名字、号码）：日志只留开头 20 个字和长度
            logger.info(f"{TAG} 抽取的回答看不懂（{len(str(raw or ''))} 个字），再问一次：{fk.clip(raw, pv.LOG_SAY)}")
            raw2 = await self._ask_extract(x, pid, retry_prompt(prompt, raw))
            if raw2 is None:
                return
            items = parse(raw2)
            if items is None:
                logger.warning(f"{TAG} 抽取的回答还是看不懂（这句不记，{len(str(raw2 or ''))} 个字）：{fk.clip(raw2, pv.LOG_SAY)}")
                self._reject(x, "unparsable", "认的时候模型回的两次都看不懂")
                return
        # done（promise-06）只认他自己在这个对话里挂着的没说时间的答应（管理员看得到别人的编号，也不替别人结案）
        proms = [t["n"] for t in x["mine"] if t.get("kind") == "promise" and str(t.get("who", x["uid"])) == str(x["uid"])]
        acts, rej = validate(items, x["bot"], x["user"], x["now"], h.tz, [t["n"] for t in x["mine"]],
                             proms=proms if h.promise_on() else (), scene=x.get("scene"),
                             min_every=h.table.c.get("min_interval_min", 30))
        # （promise-05）规则先记上的那条：抽取里根本没说「人不在」、或者说的是「不走 / 不睡」→ 撤掉；说了但没核对上（抄的话对不上…）→ 留着
        gone_said = any(gone_item(it) for it in items)
        not_leaving = any(gone_item(it) and why == NOT_LEAVING_WHY for it, why, _ in rej)
        if x.get("holds_only"):  # （promise-01）不是真人发起的那一轮：只认约束；别的项不记、也不算「没记上」
            acts = [a for a in acts if a.get("op") == "hold" and a.get("kind") != "ignore"]
            rej = [r for r in rej if hold_item(r[0])]
        elif self._turn_yield(x):  # （v0.3.0）抽的时候模型这一轮才用 future_task 定成了：这一轮只认「说了去睡」那一类，别的交给 AstrBot
            dropped = [a for a in acts if a.get("op") != "hold"]
            acts = [a for a in acts if a.get("op") == "hold"]
            rej = [r for r in rej if hold_item(r[0])]
            if dropped or any(not hold_item(it) for it in items if isinstance(it, dict)):
                self.skipped_future(x, dropped)
        for it, why, tell in rej:
            # （11-27 复查）原因里可能抄着原话片段（「时间没看懂（{when}）」）：跟事件里一样换名字、打掉长数字，按日志的原话长度截短
            logger.info(f"{TAG} {self._where(x['conv'])} 不记：{pv.hide(why, pv.LOG_SAY, self.mask, pv.names_of(x.get('name')))}"
                        f"（{self._brief(it, x.get('name'))}）")
            self._reject_item(x, it, why)
            if tell and isinstance(it, dict) and h.tasks_on() and not x["ai"] and not x.get("holds_only"):
                what = str(it.get("what") or it.get("when") or "那件事")[:30]
                h.table.note(x["uid"], x["conv"], f"你答应他的「{what}」没记上：{why}", x["now"])
        for a in acts:
            try:
                self.apply(a, x)
            except Exception as e:
                logger.warning(fk.clip(f"{TAG} 记一条出错（别的照记）：{e!r}", 200))
        pid = x.get("provisional")  # apply 认了「人不在」那一项就清掉了：还在 = 抽取没确认它
        if pid and (not gone_said or not_leaving) and h.holds.withdraw(pid, h.now()):
            self._event("hold_undo", f"{self._where(x['conv'])} 后台再认了一遍，这句不是要走：规则先记上的那条撤掉了：「{self._say(x)}」", h.now())
        await self._save(force=True)

    def _brief(self, it, name=""):
        """日志里抽取没认的那一项：种类 + 做什么 / 什么时候（截 20 个字、名字只留第一个字），不整个打出来（里面抄着原话）"""
        nm = pv.names_of(name)
        if not isinstance(it, dict):
            return pv.hide(it, pv.LOG_SAY, self.mask, nm)
        what = it.get("what") or it.get("when") or it.get("kind") or it.get("id") or ""
        return f"{it.get('type') or '?'}：" + pv.hide(what, pv.LOG_SAY, self.mask, nm)

    def _mine_line(self, t, now):
        if t.get("kind") == "promise":
            return f"#{t['n']} 没说时间：{t['what']}"
        rf = repeat_full(t, self.h.tz)  # 「每天」「每 2 小时，还剩 3 次」
        return f"#{t['n']} {when_text(t['due'], now, self.h.tz)} {t['what']}" + (f"（{rf}）" if rf else "")

    def apply(self, a, x):
        h = self.h
        op, now, conv, uid, name = a["op"], x["now"], x["conv"], x["uid"], x["name"]
        who, nm = self._who(name, uid), pv.names_of(name)  # 日志 / 事件里的人：名字只留第一个字
        where = self._where(conv)
        what = pv.hide(a.get("what", ""), 30, self.mask, nm)
        if op in ("task", "promise", "cancel", "edit", "done") and not h.tasks_on():
            return
        if x.get("holds_only") and (op != "hold" or a.get("kind") == "ignore"):
            return  # （promise-01）不是真人发起的那一轮：只认约束（「不理某人」的那个人是编的，也不记）
        if op in ("task", "promise") and x["ai"]:
            logger.info(f"{TAG} {where} 跟「{who}」约的「{pv.hide(a.get('what', ''), pv.LOG_SAY, self.mask, nm)}」—— 对方是别人家的 AI，不进表")
            self._note(x, "skip", "ai", f"{where} 跟别人家的 AI「{who}」约的「{what}」不进表：「{self._say(x)}」")
            return
        if op == "task":
            via = a.get("via") or (h.c("tasks", "group_via", "at") if x["scene"] == "group" else "private")
            t, why = h.table.add_task(
                conv,
                x["umo"],
                x["scene"],
                uid,
                name,
                a["what"],
                a["due"],
                a.get("repeat"),
                "private" if via == "private" else "at",
                by=uid,
                say=a.get("quote") or x["bot"][:80],
                ask=x["user"],
                now=now,
                admin=x["admin"],
                dom=a.get("dom"),
                every=a.get("every"),
                left=a.get("left"),
                until=a.get("until"),
            )
            if t is None:
                h.table.note(uid, conv, f"你答应他的「{a['what'][:30]}」没记上：{why}", now)
                self._note(x, "reject", reject_cat(why), f"{where}「{who}」的「{what}」没记上：{why}：「{self._say(x)}」")
            elif why != "dup":
                self._event("add", f"#{t['n']} 记下：{what}（「{who}」）", now)
        elif op == "promise":
            if not h.promise_on():
                return
            p, why = h.table.add_promise(conv, x["umo"], x["scene"], uid, name, a["what"], a.get("quote") or "", x["user"], now)
            if p is not None and why != "dup":
                self._event("add", f"#{p['n']} 记下（没说时间）：{what}（「{who}」）", now)
        elif op == "done":
            # （promise-06）它自己说做完了：结案（之后不再在状态里提）。再核一遍：还挂着、是他的、在这个对话里
            t = h.table.find(a["n"])
            if (not t or t.get("kind") != "promise" or t.get("status") != "pending"
                    or str(t.get("who")) != str(uid) or t.get("conv") != conv):
                logger.info(f"{TAG} {where}「{who}」的 #{a['n']} 不是他还挂着的没说时间的答应 → 不结案")
                return
            h.table.done(t, a.get("quote") or "", now, by="said")
            self._event("done", f"#{t['n']}「{self._what(t, 30)}」它自己说做完了（「{who}」）", now)
        elif op in ("cancel", "edit"):
            t = h.table.find(a["n"])
            if not t or not h.table.can_edit(t, uid, x["admin"]):
                logger.info(f"{TAG} {where}「{who}」想改 #{a['n']}，不是他的 → 不改")
                return
            if op == "cancel":
                if h.table.cancel(t, name or uid, now):
                    self._event("cancel", f"#{t['n']} 取消了（「{who}」说不用了）", now)
                return
            due = a.get("due")
            if due is None and a.get("shift") and t.get("due"):
                due = max(float(t["due"]) + float(a["shift"]) * 60, now + 60)
            r, why = h.table.edit(t, due, a.get("what") or None, now, name or uid)
            if r is None:
                h.table.note(uid, conv, f"你答应他改的 #{t['n']} 没改成：{why}", now)
            else:
                self._event("edit", f"#{t['n']} 改了（「{who}」）", now)
        elif op == "hold":
            kind = a["kind"]
            pid = x.get("provisional")
            if pid and kind in GONE:  # （promise-05）规则先记上了：原地换成抽取给的（编号、没回几条不变），不另记一条
                x["provisional"] = None  # 这一项接手了（同一句里要是还有「人不在」的，照常记）
                old, _ = h.holds.find(pid)
                before = (old.get("kind"), old.get("until")) if old else None
                rec, how = h.holds.confirm(pid, kind, a.get("quote") or "", a.get("minutes"), now)
                if how == "live" and before != (rec.get("kind"), rec.get("until")):
                    self._event("hold", f"{where} 机器人说「{pv.hide(rec['say'], 24, self.mask, nm)}」→ {rec['plan']}", now)
                elif how == "gone":
                    logger.info(f"{TAG} {where} 抽取确认了要走，可先记上的那条已经结束了（被让回来 / 换成了新说的一句 / 到点了）：不再记")
                elif how == "off":
                    logger.info(f"{TAG} {where} 约束不记：「{KINDS.get(kind, (kind,))[0]}」这一种没开（先记上的那条撤掉了）")
                return
            rec, why = h.holds.declare(
                conv,
                x["umo"],
                x["scene"],
                kind,
                a.get("quote") or x["bot"][:60],
                a.get("minutes"),
                who=uid if kind == "ignore" else "",
                who_name=name if kind == "ignore" else "",
                now=now,
            )
            if rec is None:
                logger.info(f"{TAG} {where} 约束不记：{why}")
            else:
                self._event("hold", f"{where} 机器人说「{pv.hide(rec['say'], 24, self.mask, nm)}」→ {rec['plan']}", now)

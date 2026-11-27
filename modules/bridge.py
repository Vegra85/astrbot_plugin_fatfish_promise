# -*- coding: utf-8 -*-
"""跟 AstrBot 打交道的几样小事：叫模型、找人格、主动发消息、记进对话记录、问别的鱼力max 插件。

别的鱼力max 插件一律 duck typing：get_registered_star(名字).star_cls 上的公开方法，try/except；
没装、没开、它改了接口 → 当没有，不报错、不 import 它。
主动发之前（到点那句、硬睡档的系统提示）先问两样（fishkit 推荐挂法「后台主动发送前 session_allows → family_may_speak」）：
  会话开关（promise-22）：这个会话里本插件被关了 / 会话被停用了 → 明确发不了（session_ok）；读不到一律当允许；
  兄弟插件（统一做法一.6）：群管说了算让它安静 / 静音、他说过别接他的话… → 这会儿先不说（family_ok）。
到点那句（promise-03 / promise-16）：人格用这个对话正在用的那个（persona_info → fishkit.session_persona：4.29.4 按
  会话管理设的 > 对话里 /persona 设的 > 配置档案默认，4.30 按会话生效的配置；[%None] = 不要人格；都拿不到退回配置档案的默认人格），
  人格自带的开场对话不带（省 token）；再带上这个对话最近几句聊天（history → core/scene.recent_chat，当 contexts）。
（11-27 promise-10）到点在群里 @ 他之前，顺手查他本人还在不在这个群（precheck 群里那一路，get_group_member_info，
  拿得到机器人号就经 fishkit.call_onebot 带上 self_id）：只有接口明确说他不是群成员 / 成员不存在才算不在 ——
  第一次这么说先给「再查一次」（TARGET_UNSURE，一分钟后再来；NapCat 查成员超时也会说不存在），连着两次才算（TARGET_LEFT）；
  别的失败（超时、接口不支持、获取失败）一律当他还在。结论记 60 秒（MEMBER_TTL）。不做全局的被动观察。
"""

import asyncio
import re
import time

from astrbot.api import logger
from astrbot.api.event import MessageChain
import astrbot.api.message_components as Comp

from .. import fishkit as fk
from ..core.failure import MUTED, NOT_FRIEND, OFFLINE, TARGET_LEFT, TARGET_UNSURE, Throttle, classify, member_gone
from ..core.scene import recent_chat

MEMBER_TTL = 60  # 查过的「他在不在这个群」记多久（秒）
MEMBER_RECHECK = 60  # 第一次查到「不是成员」：隔多久再查一次（秒）

try:  # 别跟正在进行的那一轮抢着写对话记录
    from astrbot.core.utils.session_lock import session_lock_manager
except Exception:  # pragma: no cover
    session_lock_manager = None
# 会话里关了模型 / 停用了会话：以前读 astrbot.core.star.session_llm_manager 的 SessionServiceManager（4.29 才有，4.30 删了，
# 导入失败时一声不响就跳过了）。现在一律交给 fishkit.session_allows：4.29.4 读 sp 里同样的 session_service_config /
# session_plugin_config，4.30 读 get_config(umo) 的会话覆盖（disabled_plugins / plugin_set / id_blacklist / provider_settings.enable）

SELF = "astrbot_plugin_fatfish_promise"
AIGUARD = "astrbot_plugin_fatfish_aiguard"
ALIVE = "astrbot_plugin_fatfish_alive"
_THINK = re.compile(r"<(think|thinking)>.*?</\1>", re.S | re.I)
# fishkit.session_allows 给的「依据」→ 写进「没做成」原因、日志里的人话（这几种都是「这个会话里本插件不该说话」）；
# 别的依据（白名单、关了 AI、4.29.4 的会话停用）照用 fishkit 给的那句（本来就是人话）
SESSION_TEXT = {
    "disabled_plugins": "这个会话里插件被关了",
    "session_plugin_config": "这个会话里插件被关了",
    "plugin_set": "这个会话里插件被关了",
    "blacklist": "这个会话被停用了",
}


class Reply(str):
    """模型回的字（就是 str，老调用方照旧当字用），顺手带着原始的 LLMResponse（.resp）：
    花费账本要它的 usage 记 token（统一做法一.3）。假的 Bridge（单测）回的是普通 str，没有 .resp → 账本按字数估"""

    resp = None

    def __new__(cls, text, resp=None):
        s = super().__new__(cls, text)
        s.resp = resp
        return s


class Bridge:
    def __init__(self, host):
        self.h = host
        self._friends = {}  # 平台 → (查的时间, {好友 QQ})
        self._me = {}  # 平台 → 机器人自己的 QQ
        self._members = {}  # （promise-10）(平台, 群, 他) → (查的时间, "in" / "gone" / "unsure", 连着几次说不是成员)
        self._logs = Throttle(600)
        self.last_persona = None  # 最近一次找人格的结果 {id, how, at}（体检「到点那句用的哪个人格」；不带 umo / 号码）

    @property
    def ctx(self):
        return self.h.context

    # ───────── 别的鱼力max 插件 ─────────
    def peer(self, name):
        try:
            md = self.ctx.get_registered_star(name)
        except Exception:
            return None
        if md is None or not getattr(md, "activated", True):
            return None
        return getattr(md, "star_cls", None)

    def is_ai(self, uid):
        """认 AI 插件认出来的别人家的机器人（它的公开方法 is_bot）；它说是真人的（is_human，含管理员）不算。没装 → 都不是"""
        uid = str(uid or "")
        if not uid:
            return False
        p = self.peer(AIGUARD)
        fn = getattr(p, "is_bot", None)
        if not callable(fn):
            return False
        try:
            if not fn(uid):
                return False
            hn = getattr(p, "is_human", None)
            return not (callable(hn) and hn(uid))
        except Exception:
            return False

    def record_usage(self, resp):
        """自己调模型用掉的 token 记进活人感的省 token（装了才记）"""
        fn = getattr(self.peer(ALIVE), "record_usage", None)
        if callable(fn):
            try:
                fn(resp)
            except Exception:
                pass

    # ───────── 模型 ─────────
    async def provider_id(self, configured, umo):
        pid = str(configured or "").strip()
        if pid:
            return pid
        return await self.ctx.get_current_chat_provider_id(umo)

    async def llm(self, pid, system, prompt, timeout=30.0, contexts=None):
        """叫一次模型 → 回的字（Reply：带着 .resp）。超时 / 出错 / 模型回的是报错（role=err）→ 抛异常（算失败：名额退回）。
        contexts：放在提示前面的几条对话（到点那句带的最近聊天；llm_generate 从 4.5.7 起就认）—— 没给就不传这个参数。
        用量照旧交给活人感的省 token（装了才记）；花费账本由 runner 记（core/spend.py）"""
        kw = {"chat_provider_id": pid, "prompt": prompt, "system_prompt": system or None}
        if contexts:
            kw["contexts"] = list(contexts)
        resp = await asyncio.wait_for(self.ctx.llm_generate(**kw), float(timeout))
        self.record_usage(resp)
        if str(getattr(resp, "role", "") or "") == "err":  # 报错包成的回复：别当成模型写的话（到点那句会把报错原文发进群）
            raise RuntimeError("模型回的是报错")
        return Reply(_THINK.sub("", getattr(resp, "completion_text", "") or "").strip(), resp)

    # ───────── 到点那句：人格、最近的聊天 ─────────
    async def persona_info(self, umo):
        """（promise-03）这个对话正在用的人格 → {"id", "prompt", "how"}。fishkit.session_persona：
        4.29.4 resolve_selected_persona（会话管理设的 session_service_config.persona_id > 对话里的 persona_id > 配置档案默认）；
        4.30 resolve_selected_persona（会话生效的配置，会话覆盖优先）；id 是 [%None] → prompt 空（这个对话不要人格）；
        都不行 → get_default_persona_v3(umo)（以前的做法）。人格自带的开场对话不带（复核：省 token、不是必需）。
        记下最近一次的 id 和走的哪一路（last_persona，体检用）"""
        info = None
        try:
            info = await fk.session_persona(self.ctx, str(umo or ""))
        except Exception:  # noqa: BLE001
            info = None
        if not isinstance(info, dict):  # fishkit 自己出错了（它本来不抛）：退回老做法
            prompt = ""
            try:
                p = await self.ctx.persona_manager.get_default_persona_v3(umo)
                prompt = str((p or {}).get("prompt") or "")
                info = {"id": (p or {}).get("name"), "prompt": prompt, "how": "default_persona"}
            except Exception:  # noqa: BLE001
                info = {"id": None, "prompt": "", "how": "none"}
        out = {"id": info.get("id"), "prompt": str(info.get("prompt") or ""), "how": str(info.get("how") or "none")}
        self.last_persona = {"id": out["id"], "how": out["how"], "at": time.time()}
        return out

    async def persona(self, umo):
        """这个对话正在用的人格的提示（persona_info 的 prompt）；不要人格 / 拿不到 → 空"""
        return (await self.persona_info(umo))["prompt"]

    async def history(self, umo):
        """（promise-16）这个对话最近几句聊天（到点那句当 contexts）：conversation_manager.get_curr_conversation_id +
        get_conversation(umo, cid).history（两版都有：4.29.4 core/conversation_mgr.py:174 / :190，4.30 :352 / :368；
        history 是 OpenAI 格式的 JSON 字串）→ core/scene.recent_chat（最多 6 条、600 字、只取字）。拿不到 / 没有 → []"""
        try:
            cm = getattr(self.ctx, "conversation_manager", None)
            if cm is None:
                return []
            cid = await cm.get_curr_conversation_id(str(umo or ""))
            if not cid:
                return []
            conv = await cm.get_conversation(str(umo or ""), cid)
            return recent_chat(getattr(conv, "history", None)) if conv is not None else []
        except Exception as e:  # noqa: BLE001
            logger.debug(fk.clip(f"[说到做到] 读最近的聊天没成（这句不带）：{e!r}", 200))
            return []

    async def llm_allowed(self, umo):
        """管理员在这个会话里关了模型（或者停用了会话、关了本插件）→ 到点那句不叫模型写（换系统提示或者不发）。
        不再靠 SessionServiceManager（4.30 删了）：session_ok(need_llm=True)，两版都读得到；读不到当允许"""
        ok, _, _ = await self.session_ok(umo, need_llm=True)
        return ok

    # ───────── 会话开关 / 兄弟插件（主动发之前问）─────────
    async def session_ok(self, umo, need_llm=False):
        """（promise-22）这个会话里本插件还能不能说话 → (能不能, 原因（人话）, 依据)。fishkit.session_allows：
        4.30 读这个会话生效的配置（会话覆盖里的 disabled_plugins / plugin_set / platform_settings.id_blacklist，need_llm 时再看
        provider_settings.enable）；4.29.4 另读 sp 里的 session_service_config（会话停用 / 关了 AI）和 session_plugin_config
        （WebUI「会话管理」里在这个会话关了插件）。读不到一律当允许（只有明确关了才不发）"""
        try:
            ok, why, how = await fk.session_allows(self.ctx, str(umo or ""), SELF, need_llm=need_llm)
        except Exception:  # noqa: BLE001
            return True, "", "error"
        if ok:
            return True, "", str(how or "")
        return False, SESSION_TEXT.get(str(how), str(why or "这个会话里发不了")), str(how or "")

    def family_ok(self, umo, uid=""):
        """（统一做法一.6）主动发之前问一圈兄弟插件 → (能不能, 原因, 谁说不行)。fishkit.family_may_speak：
        群管说了算的 may_speak（群管让它安静 / 静音、被 QQ 禁言着、他说过别接他的话）、各插件的 fishkit_status。
        user_id = 被提醒的人；addressed=False（这句不是回 @ 它的）；kind=direct（用户自己要的提醒：活人感的免打扰时段不挡）；
        不问自己（exclude promise）。没装 / 没这个方法 → 当它同意；群管说了算、活人感调了出错 → fishkit 从轻：先不说"""
        try:
            ok, why, who = fk.family_may_speak(
                self.ctx, umo=str(umo or ""), user_id=str(uid or ""), addressed=False, kind="direct", exclude=("promise",)
            )
        except Exception:  # noqa: BLE001
            return True, "", ""
        if ok:
            return True, "", ""
        return False, str(why or "兄弟插件说现在不行"), str(who or "")

    # ───────── 发之前先看一眼（QQ 连着没有 / 明确发不了的）─────────
    def _bot(self, umo):
        """这个对话所在平台的 aiocqhttp 客户端；不是 aiocqhttp / 拿不到 → None"""
        try:
            inst = self.ctx.get_platform_inst(str(umo).split(":", 1)[0])
        except Exception:
            return None
        bot = getattr(inst, "bot", None)
        return bot if callable(getattr(bot, "call_action", None)) else None

    def connected(self, umo):
        """NapCat 连着没有：连着 / 看不出来 → True；明确没连上 → False（不叫模型、不发，过一会儿再看）"""
        bot = self._bot(umo)
        if bot is None:
            return True
        cl = getattr(bot, "_wsr_api_clients", None)
        return bool(cl) if isinstance(cl, dict) else True

    async def _call(self, bot, action, **kw):
        return await asyncio.wait_for(bot.call_action(action, **kw), 10)

    async def _friend_set(self, bot, pid):
        t, fs = self._friends.get(pid, (0.0, None))
        if fs is None or time.time() - t > 300:  # 好友列表 5 分钟查一次
            data = await self._call(bot, "get_friend_list")
            if isinstance(data, dict):
                data = data.get("data")
            if not isinstance(data, list):
                return None
            fs = {str(x.get("user_id")) for x in data if isinstance(x, dict)}
            self._friends[pid] = (time.time(), fs)
        return fs

    async def _member(self, bot, pid, gid, uid, me=""):
        """（promise-10）被提醒的人还在不在这个群 → "in" / "gone" / "unsure"。
        get_group_member_info（no_cache；拿得到机器人号就带 self_id）拿到了 = 还在；报错明确说「不是群成员 / 成员不存在」：
        第一次 → unsure（先别发，过一会儿再查），连着两次 → gone；别的失败一律当他还在。in / gone 记 MEMBER_TTL 秒"""
        key = (str(pid), str(gid), str(uid))
        now = time.time()
        at, state, n = self._members.get(key, (0.0, "", 0))
        if state in ("in", "gone") and now - at < MEMBER_TTL:
            return state
        try:
            await fk.call_onebot(bot, "get_group_member_info", self_id=me or None, timeout=10.0,
                                 group_id=int(gid), user_id=int(uid), no_cache=True)
            state, n = "in", 0
        except Exception as e:  # noqa: BLE001
            if member_gone(e):
                n += 1
                state = "gone" if n >= 2 else "unsure"
            else:
                state, n = "in", 0  # 查不了（超时 / 接口不支持 / 获取失败）：当他还在
        self._members[key] = (now, state, n)
        if len(self._members) > 500:  # 别越攒越多：过期的（又没在等再查一次的）扔掉
            self._members = {k: v for k, v in self._members.items() if now - v[0] < MEMBER_TTL or v[1] == "unsure"}
        return state

    async def precheck(self, kind, umo, uid=None):
        """→ (原因, 是不是明确发不了, 禁言到几点（真实时间戳，0 = 不知道 / 没禁言）)。原因空 = 没看出问题，照常发。
        私聊：他不是好友 → 明确发不了；群里：机器人被禁言了 → 明确发不了（知道几点解）；
        （promise-10）他本人不在这个群了（接口连着两次明确说不是成员）→ 明确发不了（TARGET_LEFT）；第一次这么说 →
        TARGET_UNSURE + 一分钟后（跟禁言一样先不发、到点再查）。查不了就当没问题，发的时候再看"""
        bot = self._bot(umo)
        if bot is None:
            return "", False, 0.0
        pid = str(umo).split(":", 1)[0]
        try:
            if kind == "private":
                fs = await self._friend_set(bot, pid)
                if fs is not None and str(uid) not in fs:
                    return NOT_FRIEND, True, 0.0
                return "", False, 0.0
            me = self._me.get(pid)
            if not me:
                info = await self._call(bot, "get_login_info")
                me = str((info or {}).get("user_id") or "")
                if me:
                    self._me[pid] = me
            gid = int(str(umo).rsplit(":", 1)[-1])
            if me:
                info = await fk.call_onebot(bot, "get_group_member_info", self_id=me, timeout=10.0, group_id=gid, user_id=int(me),
                                            no_cache=True)
                until = float((info or {}).get("shut_up_timestamp") or 0)
                if until > time.time():
                    return MUTED, True, until
        except Exception as e:
            why, definitive = classify(e)
            if definitive:
                return why, True, 0.0
            return "", False, 0.0
        if uid and str(uid) != str(me or ""):
            st = await self._member(bot, pid, gid, uid, me)
            if st == "gone":
                return TARGET_LEFT, True, 0.0
            if st == "unsure":
                return TARGET_UNSURE, True, time.time() + MEMBER_RECHECK
        return "", False, 0.0

    # ───────── 发 / 记 ─────────
    async def send(self, umo, text, at_uid=None):
        """主动发一条 → (发出去了没有, 为什么没发出去, 是不是明确发不了)。
        原因换成人话（会写进给模型看的状态里），原样的报错只进日志（同一个地方同一个原因 10 分钟一行）"""
        chain = [Comp.At(qq=str(at_uid)), Comp.Plain(text=str(text))] if at_uid else [Comp.Plain(text=str(text))]
        try:
            ok = await self.ctx.send_message(umo, MessageChain(chain=chain))
        except Exception as e:
            why, definitive = classify(e)
            if self._logs.ok(str(umo), why, time.time()):
                # 报错原文里可能带着号码：长数字换掉（插件的日志兜底也会再过一遍）；不写是哪个对话（umo 里有群号）
                logger.info(fk.clip(f"[说到做到] 主动发消息没成（{why}）：{e!r}", 200))
            return False, why, definitive
        return (True, "", False) if ok else (False, OFFLINE, False)

    async def remember(self, umo, hint, line):
        """主动发的这句也记进 AstrBot 的对话记录（不然它下一轮不知道自己刚提醒过）"""
        try:
            cm = self.ctx.conversation_manager
            cid = await cm.get_curr_conversation_id(umo)
            if not cid:
                return
            pair = ({"role": "user", "content": hint}, {"role": "assistant", "content": line})
            if session_lock_manager is not None:
                async with session_lock_manager.acquire_lock(umo):
                    await cm.add_message_pair(cid, *pair)
            else:
                await cm.add_message_pair(cid, *pair)
        except Exception as e:
            logger.debug(fk.clip(f"[说到做到] 记进对话记录失败：{e!r}", 200))

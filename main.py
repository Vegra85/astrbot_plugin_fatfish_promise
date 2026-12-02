# -*- coding: utf-8 -*-
"""
鱼力max · 说到做到（AstrBot 插件）：机器人说出口的事，插件替它做到。

机器人嘴上答应「明天提醒你」「等会帮你查」「我去睡了 / 我潜水了」，转头就忘、或者说完「睡了」接着聊 ——
说的话（模型写的字）和做的事（代码执行的动作）原来没绑在一起。这个插件从它自己说出去的话里认出答应了什么：
  ① 到点的事（承诺表）：到点让它自己写一句、插件发出去（群里 @ 那个人）；晚了补、补不上记着欠一个道歉
  ② 一段时间的约束：说了去睡 / 潜水 / 不说了 / 不理你 / 不发表情包，那个对话里就真的做到
     （v0.1.1 起默认「有人找就醒」：去睡 / 离开 / 潜水以后不接没叫它的话，有人 @ 它 / 叫它 / 私聊它照常回；
      「一直叫才醒」的硬睡是可选档 wake.mode = hard，硬睡档挡住人要发一句系统提示）
  ③ 没说时间的答应：他下次来找它时让它知道还欠着；它当场说了「查到了 / 结果是……」就结案（promise-06）

钩子顺序（排死在这里）：
  每条消息进来（sys.maxsize - 1）   入口闸门（统一做法一.5 追加输入）：4.30 在「要叫模型之前」那一步之前就把同一会话的唤醒消息
                                    并进正在跑的那一轮（还会打断重说），只放在等待钩子里的闸门管不到。该挡 → 只禁止默认的叫模型链路
                                    （should_call_llm(True)，不停事件：别的插件照样看得到这条）；（复查 15）4.30 上再设 agent_stop_requested：
                                    自带的主动回复、别的插件 request_llm 的那条也不被并进去。排在自带主动回复（max - 2）前面。
                                    一条消息只记一次账：真人、入口时已经在找它、
                                    不是指令 → 在这儿过完整的那道闸（记 calls / n、叫醒、硬睡提示），结论存在事件上；还没找它的只用不记账的判断先挡；
                                    （复查 13）4.30 上记下每条真人消息进来的时刻：发完时认「这一轮混进了别人的话」（只认会话级的约束）
  每条消息最后（-sys.maxsize + 30） 收尾：入口挡下的这一轮替天使之心收口（它在 -10 登记「处理中」，比入口晚）
  要叫模型之前（sys.maxsize - 1）   约束：入口算过就照抄；没算过（插件 request_llm、AstrBot 自带的主动回复、别的插件的伪事件只走这儿）才算
                                    （叫醒也在这儿算）；不回就先替天使之心收口再停（排在认 AI 之后、活人感攒一攒之前：要拦就早拦，别让它白等）
  谁发起的（promise-01，origin_of）：不是真人发的（别的插件 / AstrBot 造的事件）一律不算「找它」—— 不叫醒、不记 calls / n、不发硬睡提示，
                                    它说出口的话只认约束；别的插件替它主动开口的，睡 / 离开 / 潜水 / 少说期间挡下；AstrBot 定时任务照发
  4.29.4 上 WebUI「会话管理」在这个会话关了本插件：AstrBot 只挡消息 handler，下面这些钩子照样来 → 开头先问 fishkit.hook_allows
  回话请求（30）                    这一轮的临时状态：答应过他的事 / 欠的道歉 / 刚回来 / 能做到什么；
                                    不发表情包期间把「找表情」那种工具从这一轮拿掉；（复查 16）别的插件自己跑、不经过等待钩子的那一轮
                                    （Conversa 在 4.29.4 上）：睡 / 离开 / 潜水 / 少说期间在这儿停下
  调完工具（-1000）                 send_message_to_user 发到这个对话的字 → 跟它说出口的话一样认（最终回复跟它一样时，发完那一步不来）；
                                    future_task 定成了（create / edit、结果不是 error:）→ 记在事件上：这一轮整个交给 AstrBot（v0.3.0）
  模型回完（-1000）                 只在这一轮流式输出时用：发完那一步可能不来、发送前也拿不到全文，从模型原文里认
  发送前（sys.maxsize - 10）        先把要发的字存下（AstrBot 在所有发送前钩子之后才做 TTS / 文转图 / 合并转发 / 插思考，promise-C1；
                                    （复查 14）别的插件的分段 / TTS / 转图在默认优先级上下就改链，得在它们前面存）；
                                    它刚说了要走、这条还在路上 → 不发（在这儿清掉，分段插件先发的那几段也拦得住）；流式的收尾结果不算（早发出去了）
  发送前（-1000）                   不发表情包 → 拿掉表情包图（表情包插件加完图之后才看）；这儿不再存字（链可能已经被截短）
  发完（-1000）                     读它刚说出去的话（活人感留的实际发出去的字 → 发送前存下的 → 链里的字；报错文案不算它说的）
                                    → 规则先筛 → 筛中了后台调一次模型抽成 JSON → 进表 / 记约束 / 结案
  发完、调完工具、流式这三条路都走 _heard：同一个事件里同一段字只抽一次（extra 里记着认过的字）。
  （promise-05）_heard 里句尾的「我去睡了 / 先潜了 / 下线了 / 去吃饭了」（core/extract.strong_leave）马上按规则先记上（不调模型），
                                    入口闸门 / 等待钩子 / 发送前复查立刻按它算；后台照旧抽，抽回来确认 / 换成它给的 / 撤掉（失败、超时、名额不够 → 留着）
  （promise-C2）默认档被叫醒 = 临时醒 wake.soft_awake_min 分钟（core/hold.py 的 awake）：这期间照常；入口 / 等待钩子里真人找它就往后延（_stir）；
                                    后台那一圈到点没人找 → 接着睡；管理员叫醒 / 面板「叫醒」/ 它又说要走 → 彻底结束
  （promise-C3）给兄弟插件的同步公开方法：away / fishkit_status（它这会儿在不在）、heard / fishkit_heard（报一句它替我们发出去的话）
后台每 20 秒（modules/runner.py）：约束到点、临时醒着到点接着睡、承诺表到点去做。
纯逻辑在 core/（不依赖 AstrBot，有单测），跟 AstrBot 打交道的在 modules/；鱼力max 共用的小工具在 fishkit.py（九份一模一样，不改）。
隐私（鱼力max 统一做法一.2）：日志、「最近发生的」、面板接口、指令回复里，对话写成群# / 私聊（人#）编号、名字只留第一个字、
  原话截短（core/privacy.py，打码器 self.masker：盐只存本插件自己的数据目录，同一个群在各插件里编号不一样）；面板带 full=1 才给原号；
  存档里照旧存原号（到点要用）。存档、盐只放自己的 data/plugin_data/<插件名>/（插件市场规则），不碰别的插件和 AstrBot 的文件，
  要别人的东西只走公开接口（兄弟插件的公开方法、context 的配置接口），拿不到就降级。
谁能管（统一做法一.8）：只认 AstrBot 管理员（管全局）和 QQ 给的群身份（群主 / 群管理员只管本群）；改群名片冒充没用。
花钱（统一做法一.3）：抽取、到点那句两处额外调模型，各有每日上限（抽取另有每个对话每小时上限），先占名额、失败不扣、
  连续失败 5 次停 10 分钟；账本 self.ledger（fishkit 的 CostLedger，存在 promise.json 的 ledger 节），名额 self.spend（core/spend.py）。
存档（统一做法一.5）：core/store.py，写盘注入 fishkit 的原子写（fsync + os.replace + backups/ 每日 .bak）；后台那一圈在线程里写。
时区（统一做法一.5）：basic.tz 留空 = 跟 AstrBot 配置里的 timezone，再没有按北京时间；填 local = 跟服务器。
  （复查 5）老版本里留空 = 跟服务器：升级前专门清空过的老用户照旧跟服务器（存档 stats.tz_blank_server），体检提示他填个明确的值。
（11-27 第 7 批）每隔多久 / 一共几次 / 到哪天为止（promise-04，tasks.min_interval_min / interval_night_skip，夜里按 hold 组的
  night_from ~ wake_hour）；QQ 风控整号暂停主动发送（promise-09，self.circuit = core/failure.Circuit，状态在存档 stats 里，
  tasks.risk_pause_min；硬睡档那句系统提示也停；面板 op risk_clear 两步确认手动解除）；被提醒的人不在群了 → 重复的停掉（promise-10）。
（11-27 第 8 批）体检（统一做法三，promise-13 / 15；v0.3.0 起照十.1 分四级）：「/说到做到 体检」+ 面板接口 doctor（GET）+ 开机日志，
  同一份结构 —— 规则全在 core/checkup.py（纯函数），同类插件表在 core/yields.py（纯数据），输入在这里收（_doctor_inputs）；
  只读：不调模型、不改设置。一句话状态、「/说到做到」第一行、聊天里那段、开机日志都用 fishkit 1.2.0 的 check_* 出（9 个插件一样）。
  谁能看：AstrBot 管理员哪里都能看（群里只给全局的 + 本群的）；群主 / 群管理员只在本群；别人回一句「体检只给…」。同一个群 30 秒一次，
  结果缓存 60 秒，回话打码。initialize 和 on_platform_loaded（等一会儿再查，让 NapCat 连上来）之后各跑一次，只把要处理 / 建议写日志。
  「/说到做到」第一行加体检汇总（只给有权看体检的人）；本人多一行「最近没记上的：……（原因）」（只列他自己在这个对话里的）。
（v0.3.0，统一做法十.2）面板用 9 个插件共用的外壳（views/panel/fishkit_panel.js）：顶栏、一句话状态 + 两三个数、体检明细、花了多少、
  排查用、页脚都是外壳画的；index.html 只画「最有用的那一块」（接下来要提醒的 3 件 + 一行「AstrBot 自带的定时任务另有 N 件」）和
  几个折叠块。后端接口不变：state（便宜、默认打码、?full=1 给原值；多一个 astrbot_cron：AstrBot「未来任务」页里有几件，走
  context.cron_manager.list_jobs，读不到就是 None）、doctor（体检，缓存 60 秒；多 headline / peers / 每项的 faq）、spend（花了多少：
  外壳读 brief / rows 的四列；价格只用来折算，写成「约 ¥x」）、action（op 白名单 PANEL_OPS）。
（v0.3.0，统一做法十一）去哪改一律用 fishkit 1.3.0 的位置表（core/checkup.py 不 import fishkit：下面挂上 chk.WHERE）；体检每一项带 ref，
  doctor 接口出去前 fishkit.check_attach 补上「去改」（go：白名单里的项面板就地改，别的给直达地址 + 点法；不进体检缓存）；
  群里的「/说到做到 体检」多列 2 条提示（新手先做的在前）、最后一行写面板在哪。面板能改本插件白名单里的配置（CONF_PANEL：选模型、
  体检指着的开关、上限这类数字；fishkit.ConfEdit：按 schema 校验、save_config 不重载插件、记审计）；不改 AstrBot 的设置、名单。
  「这一阵」（到点自己恢复、带撤销）：面板设「这个群 / 所有群 / 私聊先别认答应的事 N 小时」（fishkit.Holds，存 promise.json 的
  panel_holds 一节；只做收紧：跟「只在这些群管」谁更严听谁的）；重复的提醒「暂停到某个点」（存在那件事上：pause_until，后台那一圈到点恢复）。
  撤销一律走 op unhold（id：Holds 的 / pause:编号 / snooze:编号）。
"""

import asyncio
import json
import math
import os
import re
import sys
import time
import weakref
from pathlib import Path

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, ResultContentType, filter
from astrbot.api.provider import ProviderRequest
from astrbot.api.star import Context, Star, StarTools

try:  # 加给模型的那段状态（这一轮临时的，不进聊天记录）
    from astrbot.core.agent.message import TextPart
except Exception:  # pragma: no cover
    TextPart = None

from . import fishkit as fk
from .core import checkup as chk
from .core import cmd as cmdtext
from .core import privacy as pv
from .core import sticker
from .core import yields as yd
from .core.clock import Clock, day, dt, fmt, make_tz, when_text
from .core.conf import Sub, id_list, num, truthy
from .core.extract import prefilter, strong_leave_say
from .core.failure import RISK, RISK_HOLD, Circuit
from .core.hold import KINDS, VERB, Holds
from .core.scene import held_line, turn_block
from .core.spend import NAMES as SPEND_NAMES
from .core.spend import PURPOSES as SPEND_PURPOSES
from .core.spend import Spend, count_text
from .core.spend import page as spend_page_of
from .core.store import Store
from .core.table import LIVE, SNOOZE_MAX, Table, is_group, ref_num
from .core.when import first_weekday, parse_when, repeat_text
from .modules.bridge import Bridge
from .modules.runner import PREVIEW_DAILY, SPEAK_POOL, Runner

# （11-27 复查）替天使之心收口走 fishkit 的：result_summary 只写固定的短状态（fishkit.ANGEL_SUMMARY「已拦下」）—— 天使之心会把它
# 原样拼进给秘书 / 主脑看的工作账本，别往别人家的模型提示里写我们的插件名和原因；原因只进 fishkit 的 debug 日志（都是固定的字，
# 没有号码、没有名字）。core/angel.py 留着不动（统一做法第八节），这里不再用它
release_angel = fk.release_angel

PLUGIN_NAME = "astrbot_plugin_fatfish_promise"
DISPLAY_NAME = "鱼力max · 说到做到"
# 体检、README「常见问题」、日志、指令回复里的「去哪改」用 fishkit 1.3.0 的位置表（统一做法十一.1；core/checkup.py 不 import fishkit：这里挂上）
chk.WHERE = lambda ref, schema=None, astrbot="": fk.where_text(ref, schema=schema, plugin=PLUGIN_NAME, name=DISPLAY_NAME, astrbot=astrbot)
PANEL_AT = fk.panel_where(DISPLAY_NAME, plugin=PLUGIN_NAME)["text"]  # 「WebUI 左侧「扩展功能」→「说到做到面板」」
# 版本号不带 v（日志、体检、面板自己加）；跟 metadata.yaml 的 version、CHANGELOG 第一节一样（契约检查、tests/test_files.py 对）
VERSION = "0.3.0"
TAG = "[说到做到]"
# （11-27 复查 15）入口闸门 / 等待钩子：max - 1 —— 排在认 AI（max）之后、AstrBot 自带「群聊上下文感知 / 主动回复」（max - 2）之前：
# 自带的主动回复一 yield request_llm 就当场跑 agent 阶段（4.30 先截追加输入），入口得先判完、给要挡的这条设上 agent_stop_requested。
# 同在 max - 1 的只有活人感的入口、群管说了算的入口和自带的 handle_empty_mention（都不对普通消息 request_llm；群管说了算同样的理由选的 max - 1）
GATE_PRIORITY = sys.maxsize - 1
TAIL_PRIORITY = -sys.maxsize + 30
REQ_PRIORITY = 30
# （11-27 复查 14）发送前先存字、判「这条还发不发」：max - 10 —— 排在活人感（max - 1 刹车）、群管说了算这些之后，
# 在分段 / TTS / 转图这类插件（默认优先级上下）改链之前（它们分段时前几段自己先发走、链里只留一段）
SNAP_PRIORITY = sys.maxsize - 10
DECO_PRIORITY = -1000
SENT_PRIORITY = -1000
TOOL_PRIORITY = -1000
RESP_PRIORITY = -1000
CMD = "说到做到"
# 端到端测试的钩子：只有设了这个环境变量，面板接口才让拨「现在几点」
TEST_ENV = "FATFISH_PROMISE_TEST"
SHOWN_KEY = "_fatfish_promise_shown"
DONE_KEY = "_fatfish_promise_consumed"
WOKE_KEY = "_fatfish_promise_woke"
HEARD_KEY = "_fatfish_promise_heard"  # 这个事件里已经认过的字（发完 / 工具 / 流式三条路：同一段字只抽一次）
# （promise-05）这一轮它自己的话里认出了「我去睡了」、马上记上的那条的编号：同一轮里它自己的话（工具发的、流式的、最终回复）发送前不拦
INSTANT_KEY = "_fatfish_promise_instant"
SIB_HEARD_GAP = 60  # 兄弟插件报的同一句（heard）：同一个对话这么多秒里只认一次
FUTURE_KEY = "_fatfish_promise_future"  # 这一轮 future_task 定成了哪几次（[{action}]；不空 = 这一轮交给 AstrBot）
FUTURE_TOOL = "future_task"  # AstrBot 自带的定时任务工具（两版同名：4.29.4 core/tools/cron_tools.py | 4.30 astr_agent_runtime/tools/cron_tools.py）
# AstrBot 自己唤醒的那一轮（定时任务到点、后台工具回来、子代理交结果、别的插件 run_turn）：它用 send_message_to_user 发的字
# 不当成「答应了」（到点那句里的「提醒你开会」会被重复记成一件）。工具那条路整个不认；别的路（发完 / 流式）不是真人的只认约束（_heard）
WAKE_ORIGINS = ("cron", "background_task", "subagent", "plugin_wakeup")
GATE_KEY = "_fatfish_promise_gate"  # 这条消息过约束那道闸的结论 {done, block, why, at, entry}：入口算过 → 等待钩子照抄（一条消息只记一次账）
STOP_KEY = "agent_stop_requested"  # （复查 15）4.30：设了它，follow_up.py:164 不把这条并进正在跑的那一轮（只设在本来就要挡的那条上）
EARLY_KEY = "_fatfish_promise_deco_early"  # （复查 14）高优先级的发送前那一步看过这条结果了：-1000 那一步不再存字、不再判发不发
# （复查 13）4.30 追加输入不看是谁发的：每条真人消息进来的时刻（monotonic）记在事件上；同一个会话最近几条真人消息记在内存里
MIX_KEY = "_fatfish_promise_in_at"
MIX_KEEP, MIX_UMOS, MIX_SEC = 20, 300, 900.0  # 每个会话记几条、最多记几个会话、记多久（秒）
PERSON = fk.PERSON_ORIGINS  # 真人（含掉线补回重放的真人消息）
SCHEDULED = ("cron", "background_task", "subagent")  # fishkit.event_origin 里这几种 = 用户自己让 AstrBot 定的事
PROACTIVE_EXTRAS = ("conversa_proactive", "is_proactive", "proactive")
ORIGIN_TEXT = {"proactive": "别的插件替它主动开口", "scheduled": "定时任务", "synthetic": "别的插件造的消息", "ours": "鱼力max 别的插件发起的"}
FULL_LOG_GAP = 60  # 「面板打开了完整号码显示」这行日志：两个页面一开一关来回切时，最多一分钟一行
DEFAULT_TZ = "Asia/Shanghai"  # basic.tz 留空、AstrBot 也没配时区（两版的默认都是它）
TZ_FROM = {"plugin": "", "astrbot": "（跟 AstrBot）", "default": "（AstrBot 没配时区）", "server": "（跟服务器）",
           "legacy": "（跟服务器：老版本里留空的意思）"}
# （11-27 复查 5）basic.tz 填这几个 = 跟服务器的时间（老版本里「留空」的意思；这一版留空 = 跟 AstrBot）
SERVER_TZ = ("local", "server", "system", "服务器", "服务器时间", "跟服务器", "本机", "本地")
TZ_LEGACY_KEY = "tz_blank_server"  # 存档 stats 里：老用户升级时 basic.tz 是空的（以前 = 跟服务器）→ 照旧跟服务器，直到他填了值
# 面板的写操作（统一做法四.6：op 白名单、参数校验、打码审计）。改一件事的那几个：正在发的不让动。
# risk_clear（promise-09）：手动解除 QQ 风控的整号暂停（两步：先回「会解除哪几个、本来暂停到几点」，带 confirm 才解除）
# end_awake（第 9 批，promise-C2）：临时醒着的那条「叫醒」（只认临时醒着的；end_hold 照旧两种都认）
# （v0.3.0，统一做法十一）set_conf / conf_ack：面板改本插件白名单里的配置；hold / unhold：「这一阵」设 / 撤销
PANEL_OPS = ("cancel", "done", "end_hold", "end_awake", "edit", "snooze", "pause", "resume", "preview", "risk_clear", "test_clock",
             "set_conf", "conf_ack", "hold", "unhold")
TASK_OPS = ("edit", "snooze", "pause", "resume", "preview")
PANEL_BY = "面板"  # 审计里的「谁」：能登录面板的就是 AstrBot 管理员
# （v0.3.0，统一做法十一.3）面板能就地改的配置（Mario 12-01：选模型、体检指着的单个开关、上限这类数字）：fishkit ConfEdit 按 schema 校验，
# 改完 save_config()（两版都不重载插件）。不在这改：AstrBot 自己的设置、群号名单、时区（字符串，要能写 local / UTC+8）、不可逆的
CONF_PANEL = {
    "extract.provider_id": {}, "tasks.speak_provider_id": {},  # 选模型（体检「在用对话模型」「找不到」「像思考模型」指着它们）
    "basic.enabled": {}, "tasks.enable": {},  # 体检「关着」那条指着的开关
    "tasks.yield_to_future_task": {}, "hold.block_others_proactive": {},  # 体检建议指着的开关（关着会提醒两次 / 挡不住别的插件开口）
    "extract.daily_max": {"min": 0, "max": 9999}, "extract.per_conv_hour": {"min": 0, "max": 999},  # 上限（跟 runner 里夹的范围一样）
    "tasks.speak_daily_max": {"min": 0, "max": 9999},
    "tasks.max_pending": {"min": 1, "max": 100}, "tasks.max_daily": {"min": 1, "max": 1000},  # 「已满」那条指着的两项（_table_conf 夹的范围）
}
# （v0.3.0，统一做法十一.4）「这一阵」：面板设的「先别认答应的事」（fishkit Holds，存 promise.json 的 panel_holds 一节；
# promise.json 的 holds 一节是「说了去睡」的约束，名字别撞）。群键：「*」所有群、「p」私聊、单个群 masker.key("c", 对话)（存档里不放原号）
HOLD_KINDS = {"noted": "先别认答应的事"}
HOLD_SECTION = "panel_holds"
PAUSE_DAYS = (1, 3, 7)  # 面板「暂停 N 天」的几档（重复的提醒；到点自己恢复）
PAUSE_MAX_DAYS = 60  # 「暂停到…」最远几天
LONG_LEFT = 48 * 3600  # 「这一阵」列表里还剩超过这么久的：写「还有 N 天」（外壳只会写「还有 N 小时」）
WHEN_MAX = 40  # 面板改时间：时间说法最多几个字
EDIT_FAR_DAYS = 400  # 面板改时间：最远改到几天以后（跟抽取认「时间太远了」一样）
TRY_OPS = ("试", "预览", "try", "preview")  # 「/说到做到 试 <编号>」：私聊里给 AstrBot 管理员预览到点那句（不另外做「试发给我」）
CONFIRM_WORDS = ("确认", "确定", "confirm", "yes", "ok")
# （第 8 批）体检：只读（不调模型、不改设置、不连外网）
DOCTOR_OPS = ("体检", "自检", "doctor", "check")
DOCTOR_CACHE = 60  # 体检结果缓存几秒（指令、面板、「/说到做到」第一行共用一份）
DOCTOR_GAP = 30  # 同一个群几秒内只回一次「/说到做到 体检」
DOCTOR_PRIVATE_MAX = 20  # 私聊里（AstrBot 管理员，全部的项）最多列几条要处理 / 建议（群里 fishkit.CHECK_CHAT_MAX = 6）
DOCTOR_DENY = "体检只给群主、群管理员和 AstrBot 管理员看。"
# （11-27 复查 7）私聊里被拒（多半是部署的人自己：AstrBot 默认的管理员 ID 是 astrbot，不是 QQ 号）：补一句怎么才能看
# （v0.3.0）位置用 fishkit 的（WebUI 上真有的叫法）；不知道是哪版 AstrBot（模块载入时）：两版一样的就一句
DOCTOR_HOWTO = (f"要看：把你的 QQ 号加进「管理员 ID」（{fk.where_text('astrbot:admins_id')}），"
                f"或者直接看面板最上面那句话（{PANEL_AT}）。")
DOCTOR_SESSIONS = 10  # 查会话开关时最多看几个会话（到点的事所在的）
BOOT_DELAY = 20.0  # QQ 平台加载好以后等几秒再体检（NapCat 一般几秒就连上来）
BOOT_FALLBACK = 90.0  # 开机时平台加载好的钩子一直不来（一个 QQ 平台都没配）：这么多秒以后自己再查一遍
REJECT_KINDS = ("reject", "skip", "yield")  # 「最近发生的」里算「没记上」的那几种
MY_REJECTS, MY_REJECTS_SEC = 3, 3 * 86400  # 「/说到做到」给本人那一行：最多列几条、只列最近几秒的
SCHEMA_FILE = Path(__file__).resolve().parent / "_conf_schema.json"
# （第 9 批）面板
PANEL_REJECTS = 20  # 「没记上的」列最近几条
# 价格三项的默认值（美元 / 百万 token，按 DeepSeek，跟活人感一样）：只用来在花费页折算，不影响上限
PRICE_MISS, PRICE_HIT, PRICE_OUT = 0.15, 0.003, 0.6
PRICE_MAX = 1000.0  # 价格填得离谱（比这还大）就夹到这儿
LIMIT_KEY = {"extract": "extract.daily_max", "speak": "tasks.speak_daily_max"}  # 花费页「上限去哪改」（预览每天固定 PREVIEW_DAILY 次，不进配置）
# （v0.3.0，十.2）面板「AstrBot 未来任务页里还有 N 件」：读 AstrBot 进程里的公开接口 context.cron_manager.list_jobs()
# （两版都有：4.29.4 core/star/context.py:178 | 4.30 :184；不读它的数据库文件），最多等几秒、结果留几秒
CRON_WAIT, CRON_KEEP = 3.0, 30.0


def conv_of(event):
    """这个对话的钥匙：群 = 平台:GroupMessage:群号；私聊 = 平台:FriendMessage:QQ号。
    不用 unified_msg_origin：开了「会话隔离」时群里每个人一个 umo，可「我去睡了」说的是整个群。
    AstrBot 自己造的唤醒事件（4.30 AgentWakeupEvent 的定时任务、4.29.4 CronMessageEvent）没有群号、发送人是 System / 会话号
    → 对话从它的会话（umo）里取，不然会记到一个叫「astrbot」的私聊上"""
    pid = event.get_platform_id()
    gid = event.get_group_id()
    if gid and not event.is_private_chat():
        return f"{pid}:GroupMessage:{gid}", "group"
    if not gid and _wakeup_event(event):
        p = fk.parse_umo(fk.umo_of(event))
        if p["type"] == "group" and p["group_id"]:
            return f"{pid}:GroupMessage:{p['group_id']}", "group"
        if p["type"] == "private" and p["user_id"]:
            return f"{pid}:FriendMessage:{p['user_id']}", "private"
    return f"{pid}:FriendMessage:{event.get_sender_id()}", "private"


def _wakeup_event(event):
    """4.30 AgentWakeupEvent（event_kind = agent_wakeup：platform/agent_wakeup_event.py:32）或 4.29.4 CronMessageEvent（平台名 cron：cron/events.py:32）"""
    try:
        return (str(getattr(event, "event_kind", "") or "") == "agent_wakeup" or type(event).__name__ == "CronMessageEvent"
                or fk.platform_name(event) == "cron")
    except Exception:
        return False


def _marked_proactive(event):
    """明确标着「替机器人主动开口」的：类名带 Proactive（proactive_chat 的 ProactiveMessageEvent）、message_id 以 proactive 开头、
    extras 里有 conversa_proactive / is_proactive / proactive。只按这些特征认，不 import 别的插件"""
    if "proactive" in type(event).__name__.lower():
        return True
    try:
        mid = fk.norm_id(getattr(getattr(event, "message_obj", None), "message_id", "") or "")
    except Exception:
        mid = ""
    if mid.lower().startswith("proactive"):
        return True
    return any(fk.get_extra(event, k, None) for k in PROACTIVE_EXTRAS)


def origin_of(event):
    """这条事件是谁发起的（promise-01，按复核收窄）→
      person / replay  真人发的（replay = 掉线补回重放的真人消息，一样算真人）
      ours             鱼力max 兄弟插件自己发起的（fishkit 的 mark_ours / 4.30 run_turn 带我们的标记）
      scheduled        用户自己让定的事：4.30 AgentWakeupEvent 的 cron / background_task / subagent、任何 CronMessageEvent
                       （4.29.4 的定时任务；别的插件拼的也算）、extras 带 reminder_timer_origin（提醒插件的定时事件）
      proactive        别的插件替机器人主动开口：明确标记（_marked_proactive）、4.30 别的插件 ctx.agent.run_turn（plugin_wakeup）
      synthetic        fishkit 只因为「aiocqhttp 上 raw_message 不是 OneBot 事件」判成 proactive 的（qq_tools 的私聊唤醒、
                       提醒插件没打标记的定时事件）：不算真人，但不挡 —— 挡了会弄坏别的插件
      notice / request / self   QQ 通知、加好友加群请求、机器人自己发的
    底子是 fishkit.event_origin，再细分它判成 proactive 的那几种：fishkit 把 synthetic 和「CronMessageEvent 没带 cron 字段」都算 proactive，
    跟复核「只按明确标记挡」冲突 —— 先在插件这里包一层（已写进给 fishkit 的需求）"""
    o = fk.event_origin(event)
    if o in SCHEDULED:
        return "scheduled"
    if o == "plugin_wakeup":
        return "proactive"
    if o not in ("person", "proactive"):
        return o
    if o == "proactive" and _marked_proactive(event):
        return "proactive"
    if fk.get_extra(event, "reminder_timer_origin", None):
        return "scheduled"
    if o == "person":
        return o
    if _wakeup_event(event):
        return "scheduled"
    return "synthetic"


def _model_result(res):
    try:
        return res.is_llm_result() or res.result_content_type == ResultContentType.STREAMING_FINISH
    except Exception:
        return False


def _streaming_finish(res):
    """（复查 17）流式这一轮的收尾结果：字早就边生成边发出去了（两版 respond/stage.py:204 见到它直接 return，不再发）——
    发送前那一步拦不住、清掉也没用，别当成「这条不发」"""
    try:
        return res.result_content_type == ResultContentType.STREAMING_FINISH
    except Exception:
        return False


def heard_key(text):
    """认过的字怎么比：去掉所有空白（工具发的几段用空格拼、链里的不带空格，都算同一段）"""
    return re.sub(r"\s+", "", str(text or ""))[:400]


def tool_text(res):
    """工具的结果 → 字：mcp 的 CallToolResult（content 里一段段 TextContent 的 text，按名字取、不 import mcp）或者字；没有结果 → None"""
    if res is None:
        return None
    if isinstance(res, str):
        return res
    parts = []
    for c in getattr(res, "content", None) or []:
        t = getattr(c, "text", None)
        if isinstance(t, str):
            parts.append(t)
    return "\n".join(parts)


def tool_ok(res):
    """工具干成了没有：有结果、没标 isError、字不以 error: 开头（AstrBot 自带的工具出错都这么回，比如 future_task、send_message_to_user）"""
    if res is None or getattr(res, "isError", False) is True:
        return False
    t = tool_text(res)
    return t is not None and not t.lstrip().lower().startswith("error:")


class FatfishPromise(Star):
    """鱼力max · 说到做到：机器人答应的事到点去做，说了去睡就真不冒泡。"""

    def __init__(self, context: Context, config: AstrBotConfig = None):
        super().__init__(context)
        self.config = config if config is not None else {}
        try:
            self.data_dir = Path(StarTools.get_data_dir(PLUGIN_NAME))
        except Exception:
            self.data_dir = Path(os.getcwd()) / "data" / "plugin_data" / PLUGIN_NAME
        self.data_dir.mkdir(parents=True, exist_ok=True)
        # 打码器：盐只存本插件自己的数据目录（插件市场规则：插件只写 data/plugin_data/<插件名>/），同一个群在各插件里编号不一样；
        # 老版本放在 plugin_data/fatfish_common/ 的那份不读、不删、不迁移（在目录外面）。这儿写不了 → 只在内存里（重启后编号会变）
        self.masker = fk.Masker.from_dir(self.data_dir)
        self._scrub = None
        self._full_on, self._full_logged = False, 0.0
        self.test = os.environ.get(TEST_ENV) == "1"
        self.clock = Clock(num(os.environ.get(TEST_ENV + "_OFFSET"), 0.0) if self.test else 0.0)
        # fishkit 的钟：账本按天、备份文件名的「今天」跟插件的时区走（_set_tz 里换 override）
        self._fk_clock = fk.Clock(self.context, override=DEFAULT_TZ)
        self.store = Store(self.data_dir / "promise.json", warn=lambda m: logger.warning(f"{TAG} {m}"), writer=self._write_store)
        self._tz_name, self._tz_from = None, ""
        self.tz, self.tz_label = None, ""
        self._tz_legacy = self._legacy_blank_tz()  # 要在账本建「ledger」那一节之前看（老存档里没有这一节）
        self._set_tz()
        log = lambda m: logger.info(f"{TAG} {m}")  # noqa: E731
        # 花费账本（promise.json 的 ledger 节，重启不清零）+ 名额（每日上限、先占名额、失败不扣、熔断：core/spend.py）
        self.ledger = fk.CostLedger(self.store, clock=self._fk_clock)
        self.spend = Spend(self.ledger, self.store.data["stats"], mark=self.store.mark, log=log, day=self.ledger.day)
        # （promise-09）QQ 风控整号暂停主动发送：状态也在 stats 里（重启还在）；开始暂停打警告，恢复 / 手动解除打一行
        self.circuit = Circuit(self.store.data["stats"], self._risk_pause_min(), mark=self.store.mark, log=log, day=self.ledger.day,
                               warn=lambda m: logger.warning(f"{TAG} {m}"))
        self.table = Table(self.store.data["table"], self.tz, self._table_conf(), log, mask=self.masker)
        self.holds = Holds(self.store.data["holds"], self.tz, self._hold_conf(), log, mask=self.masker)
        # （v0.3.0，统一做法十一.4）「这一阵」：面板设的「先别认答应的事」（fishkit Holds：到点懒失效，存的是绝对时间，重启照算）；
        # 见过的群（选群下拉，重启不空；原号只在本插件的数据目录）。时长夹到 0.5～72 小时（fishkit 默认）
        self.panel_holds = fk.Holds(self.store, section=HOLD_SECTION, kinds=HOLD_KINDS, clock=self._fk_clock, on_change=self._hold_log)
        self.seen = fk.SeenGroups(self.store, self.masker, kind="c", show=self.masker.where)
        self._conf = None  # fk.ConfEdit（面板改配置）：用的时候再建
        self.bridge = Bridge(self)
        self.runner = Runner(self)
        self._held_log = {}
        self._stream_logged = {}  # 对话 → 哪天说过「流式输出开着」（每个对话每天一行）
        self._sib_heard = {}  # （promise-C3）兄弟插件报过的 (对话, 字) → 什么时候（同一句 SIB_HEARD_GAP 秒里只认一次）
        self._inputs = {}  # （复查 13）会话 → 最近几条真人消息 [(进来的时刻, 谁, 事件的弱引用)]（4.30 认「这一轮混进了别人的话」）
        # （第 8 批）体检：配置说明（中文名、哪些是高级项）、缓存的结果、同一个群的节流、上次写进日志的问题（开机两遍不重复写）
        self._schema = self._load_schema()
        self._doc, self._doc_at = None, -1e18
        self._doc_said = {}  # (对话, ok / deny) → 上次回「/说到做到 体检」的时刻（插件的钟）
        self._doc_logged = set()
        self._caps = None  # fishkit.host_caps：开机探一次（这次运行里不会变）
        self._boot_task = None
        self.boot_delay = BOOT_DELAY
        self._web_ok = False
        self._cron, self._cron_at = None, -1e18  # AstrBot「未来任务」页里有几件（{n, off} / None = 读不到），上次读的时刻（monotonic）
        self._register_web()

    async def initialize(self):
        self._install_scrubber()
        self.runner.start()
        logger.info(
            f"{TAG} v{VERSION} 已启用" + ("" if self.on() else "（总开关关着）")
            + f"：到点的事{'开' if self.tasks_on() else '关'} · 说了去睡就真做到{'开' if self.holds.c['enable'] else '关'}"
            + f" · 时区 {self.tz_label}{TZ_FROM.get(self._tz_from, '')}"
            + (" · 测试模式（能拨钟）" if self.test else "")
        )
        # （第 8 批）开机体检：只把错误 / 警告写日志。AstrBot 刚启动时插件比模型、平台先加载 —— 那两样这一遍记成「查不了」，
        # QQ 平台加载好以后（on_platform_loaded）再查一遍；万一那个钩子一直不来（比如一个 QQ 平台都没配），BOOT_FALLBACK 秒后自己再查一遍。
        # 热重载时都在，这一遍就是全的
        await self._boot_check()
        try:
            if self._doctor_platforms()[1]:
                self._schedule_boot_check(BOOT_FALLBACK)
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 开机后的体检没排上（不影响使用）：{e!r}", 300))

    async def terminate(self):
        self.runner.stop()
        self.save(force=True)
        self._remove_scrubber()

    # ───────── 日志兜底（统一做法一.2）─────────
    def _own_logger(self):
        """AstrBot 给本插件的专属 logger（self.logger，名字 astrbot.plugin. 开头）；拿不到 / 是全局的那个 → None（fishkit 按插件名去找）。
        全局的 astrbot logger 不碰：装上去会把别的插件、AstrBot 自己的日志也一起改了"""
        lg = getattr(self, "logger", None)
        return lg if lg is not None and str(getattr(lg, "name", "")).startswith("astrbot.plugin.") else None

    def _install_scrubber(self):
        """给本插件专属的 logger 装 fishkit 的兜底：漏网的 5 位以上数字（QQ 号、群号）换成 [号]。
        不做「排障显示原号」开关：要看原号去面板开「显示完整号码」"""
        try:
            self._scrub = fk.install_log_scrubber(PLUGIN_NAME, logger=self._own_logger())
        except Exception:
            self._scrub = None

    def _remove_scrubber(self):
        """terminate 时摘掉（AstrBot 热重载先 terminate 老实例、再建新的，不会摘到新实例装的）"""
        if self._scrub is None:
            return
        self._scrub = None
        try:
            fk.remove_log_scrubber(PLUGIN_NAME, logger=self._own_logger())
        except Exception:
            pass

    # ───────── 配置 ─────────
    def c(self, group, key, default):
        v = Sub(self.config, group).get(key, default)
        if isinstance(default, bool):
            return truthy(v, default)
        if isinstance(default, (int, float)):
            return num(v, default)
        return v if v is not None else default

    def _legacy_blank_tz(self):
        """（11-27 复查 5）老版本 basic.tz 的默认是 Asia/Shanghai、「留空 = 跟服务器的时间」；这一版留空 = 跟 AstrBot 配置里的时区。
        老用户专门把它清空过（想跟服务器的，比如服务器在国外）：升级以后照旧跟服务器 —— 不悄悄把每个「明早 8 点」挪几个小时；
        体检那一项提示他填一个明确的值。怎么认：存档是老版本写的（读进来时还没有账本的 ledger 那一节）、这时 basic.tz 是空的。
        认一次就记在存档 stats 里（以后不再猜）；新装的（没有存档）一律是新的意思"""
        try:
            st = self.store.data["stats"]
            if TZ_LEGACY_KEY in st:
                return bool(st.get(TZ_LEGACY_KEY))
            lf = str(self.store.loaded_from or "")
            if not (lf == "ok" or lf.startswith("backup:")) or "ledger" in self.store.data:
                return False  # 新装（没有存档）/ 读不了 / 这一版写过的存档：留空就是新的意思（不用记）
            if not (self.store.data.get("table") or self.store.data.get("holds") or self.store.data.get("events")):
                return False
            flag = not str(self.c("basic", "tz", "") or "").strip()
            st[TZ_LEGACY_KEY] = flag  # 老存档：认一次就记下（下次开机不再猜）
            self.store.mark()
            if flag:
                logger.info(f"{TAG} 「按哪个时区算时间」留空：老版本里留空是跟服务器的时间，这台照旧跟服务器（体检里写着怎么改）")
            return flag
        except Exception:  # noqa: BLE001
            return False

    def _set_tz(self):
        """时区（统一做法一.5）：basic.tz 填了用它（填 local / 服务器 = 跟服务器的时间）；留空 = 跟 AstrBot 配置里的 timezone
        （fishkit 照两版各自的读法取）；AstrBot 也没配 → 北京时间。（复查 5）老用户升级前专门清空过的：照旧跟服务器（_legacy_blank_tz），
        他填了任何值以后就按新的意思来。每一圈都看一眼：配置或 AstrBot 的时区改了，下一圈就换"""
        own = str(self.c("basic", "tz", "") or "").strip()
        if own and self._tz_legacy:  # 他填了值：老的「留空 = 跟服务器」不再管（以后再留空 = 跟 AstrBot）
            self._tz_legacy = False
            try:
                self.store.data["stats"][TZ_LEGACY_KEY] = False
                self.store.mark()
            except Exception:  # noqa: BLE001
                pass
        if own.lower() in SERVER_TZ:
            name, src = "", "server"
        elif own:
            name, src = own, "plugin"
        elif self._tz_legacy:
            name, src = "", "legacy"
        else:
            try:
                name = str(fk.astrbot_tz_name(self.context) or "").strip()
            except Exception:
                name = ""
            src = "astrbot" if name else "default"
            name = name or DEFAULT_TZ
        if (name, src) == (self._tz_name, self._tz_from):
            return
        self._tz_name, self._tz_from = name, src
        self.tz, self.tz_label, ok = make_tz(name)  # 空串 = 跟服务器（make_tz 取服务器现在的偏移）
        self._fk_clock.override = name or self._offset_name(self.tz)  # 账本、备份的「哪天」跟插件的时区走
        if not ok:
            # （排查表 18）写清在哪改：AstrBot 的时区在「系统设置」（要 IANA 名）；本插件的「按哪个时区算时间」还能写 UTC+8；装 tzdata 在日志页
            if src == "astrbot":
                logger.warning(f"{TAG} 认不出 AstrBot 的时区「{name}」：先按北京时间算（Asia/Shanghai 以外的名字要先装 tzdata："
                               f"{self._W('astrbot:pip')}；时区在 {self._W('astrbot:timezone')}）")
            else:
                logger.warning(f"{TAG} 认不出「按哪个时区算时间」里填的「{name}」：先按北京时间算（Asia/Shanghai 以外的名字要先装 tzdata："
                               f"{self._W('astrbot:pip')}；也可以写 UTC+8 这种；在 {self._W('plugin:basic.tz')}）")
        for x in (getattr(self, "table", None), getattr(self, "holds", None)):
            if x is not None:
                x.tz = self.tz

    @staticmethod
    def _offset_name(tz):
        """时区 → 「UTC+8」「UTC-5」「UTC+5:30」（跟服务器时给 fishkit 的钟用：它认这种写法）"""
        try:
            m = int((dt(time.time(), tz).utcoffset().total_seconds()) // 60)
        except Exception:  # noqa: BLE001
            return DEFAULT_TZ
        h, mi = divmod(abs(m), 60)
        return f"UTC{'+' if m >= 0 else '-'}{h}" + (f":{mi:02d}" if mi else "")

    def _table_conf(self):
        return {
            "max_pending": num(self.c("tasks", "max_pending", 5), 5, 1, 100),
            "max_daily": num(self.c("tasks", "max_daily", 10), 10, 1, 1000),
            "admin_unlimited": self.c("tasks", "admin_unlimited", True),
            "grace_min": num(self.c("tasks", "grace_min", 60), 60, 1, 1440),
            # （11-27 promise-04）每隔多久的：最短间隔（夹到不低于 15；群里另外一律至少 60）、夜里那几次顺延到起床；
            # 夜里跟约束那组同一个口径（「夜里从几点算起」~「睡到几点」）
            "min_interval_min": num(self.c("tasks", "min_interval_min", 30), 30, 15, 1440),
            "interval_night_skip": self.c("tasks", "interval_night_skip", True),
            "night_from": num(self.c("hold", "night_from", 23), 23, 0, 23),
            "wake_hour": num(self.c("hold", "wake_hour", 8), 8, 0, 23),
        }

    def _risk_pause_min(self):
        """（promise-09）QQ 风控时整个号暂停主动发送多久（分钟）：填 0 = 不暂停（只按普通失败重试）；其余夹到 10～1440"""
        m = num(self.c("tasks", "risk_pause_min", 120), 120, 0, 1440)
        return 0 if m <= 0 else max(10, m)

    def _hold_conf(self):
        h = lambda k, d, lo, hi: num(self.c("hold", k, d), d, lo, hi)  # noqa: E731
        w = lambda k, d, lo, hi: num(self.c("wake", k, d), d, lo, hi)  # noqa: E731
        return {
            "enable": self.c("hold", "enable", True),
            "sleep_nap_min": h("sleep_nap_min", 30, 0, 720),
            "night_from": h("night_from", 23, 0, 23),
            "wake_hour": h("wake_hour", 8, 0, 23),
            "away_min": h("away_min", 45, 0, 720),
            "lurk_min": h("lurk_min", 25, 0, 720),
            "quiet_min": h("quiet_min", 30, 0, 720),
            "ignore_min": h("ignore_min", 8, 0, 720),
            "nosticker_min": h("nosticker_min", 90, 0, 720),
            "stated_max_min": h("stated_max_min", 720, 3, 1440),
            # （11-27 promise-01）别的插件替它主动开口：睡 / 离开 / 潜水 / 少说期间挡下（AstrBot 自带的定时任务照发）
            "block_others_proactive": self.c("hold", "block_others_proactive", True),
            # （11-27 promise-05）句尾的「我去睡了 / 先潜了 / 下线了 / 去吃饭了」马上按规则先记上，不等抽取（抽取回来再纠正）
            "instant": self.c("hold", "instant", True),
            "wake_admin_ats": w("admin_ats", 2, 0, 20),
            "wake_people": w("people", 3, 0, 50),
            "wake_window_min": w("window_min", 5, 1, 120),
            "wake_private_msgs": w("private_msgs", 3, 0, 50),
            "wake_floor_min": w("floor_min", 2, 0, 60),
            # （11-10 v0.1.1 审查 VP1-15）soft = 有人找就醒（默认；老配置里没有这一项也走这个）/ hard = 硬睡
            "wake_mode": str(self.c("wake", "mode", "soft") or "soft"),
            # （11-27 promise-C2）默认档被叫醒以后临时醒几分钟（没人找接着睡；0 = 叫醒一次整段结束，老样子）
            "wake_soft_awake_min": w("soft_awake_min", 10, 0, 120),
        }

    def reload_conf(self):
        """配置在 WebUI 里改了：下一圈就用新的（不用重启）"""
        self._set_tz()
        self.table.configure(self._table_conf())
        self.holds.configure(self._hold_conf())
        self.circuit.configure(self._risk_pause_min())

    def on(self):
        return self.c("basic", "enabled", True)

    def tasks_on(self):
        return self.on() and self.c("tasks", "enable", True)

    def promise_on(self):
        return self.c("tasks", "promise_enable", True)

    def fallback_on(self):
        return self.c("tasks", "fallback", True)

    def here(self, conv, scene):
        if scene == "group":
            gs = id_list(self.c("basic", "groups", []))
            return not gs or str(conv).rsplit(":", 1)[-1] in gs
        return self.c("basic", "private", True)

    def now(self):
        return self.clock()

    def tick_sec(self):
        if self.test:
            return num(os.environ.get(TEST_ENV + "_TICK"), 20.0, 0.2, 60)
        return 20.0

    def _write_store(self, path, data):
        """存档写盘（core/store.py 调；后台那一圈在线程里调）：fishkit 的原子写 —— 临时文件 + fsync + os.replace，
        每天第一次写之前把旧文件复制进 backups/（留 3 份，「哪天」按插件的时区）；排版照旧（indent=1）"""
        return fk.atomic_write_json(path, data, indent=1, clock=self._fk_clock)

    def _flush_flags(self):
        """表 / 约束改过：交给存档的「脏了」（存档按版本号判断写的是不是最新的）"""
        if self.table.dirty or self.holds.dirty:
            self.store.mark()
            self.table.dirty = self.holds.dirty = False

    def save(self, force=False):
        """有改动就存（最快 3 秒一次，force 不等）；钩子里、terminate 里同步写"""
        self._flush_flags()
        if self.store.dirty:
            self.store.save(force)

    async def save_async(self, force=False):
        """后台那一圈用：写盘放进线程（序列化在事件循环里先做完）"""
        self._flush_flags()
        if self.store.dirty:
            await self.store.save_async(force)

    def add_event(self, kind, text, now=None, **extra):
        """「最近发生的」记一条：调用方拼字时已经用了打码的值（core/privacy.py），这里再把 5 位以上的数字换掉，
        带 masked 标记（面板据此分辨：老版本记的没打码，显示时再打一遍）。
        extra：cat（原因的种类）、uk / ck（masker.key 编的人键 / 对话键，纯字母）、say（没记上的那几种：机器人那句的前 20 个字，打过码）"""
        if isinstance(extra.get("say"), str):
            extra["say"] = fk.scrub_digits(extra["say"])
        self.store.event(kind, fk.scrub_digits(str(text)), now, masked=True, **extra)

    def spend_view(self, now=None):
        """今天三处额外调模型：用了几次 / 上限 / 失败 / 熔断 / 跳过了几次，外加账本一句话（面板、体检用；只有数，没有原话）。
        到点那句的 used 是到点那句 + 预览合起来的次数（跟上限比的就是它；自己名下的在 own）"""
        now = self.now() if now is None else now
        r = self.runner
        out = {
            "extract": self.spend.view("extract", r.extract_daily(), now, hourly_max=r.per_conv_hour()),
            "speak": self.spend.view("speak", r.speak_daily(), now, pool=SPEAK_POOL),
            "preview": self.spend.view("preview", PREVIEW_DAILY, now),
            "preview_left": r.preview_left(now),
            "extract_on_chat_model": not str(self.c("extract", "provider_id", "") or "").strip(),
            "speak_on_chat_model": not str(self.c("tasks", "speak_provider_id", "") or "").strip(),
        }
        for f in SPEND_PURPOSES:  # （第 9 批）熔断到几点：按插件的时区写好（面板在浏览器里，时区可能跟插件不一样）
            v = out[f]
            v["trip_text"] = self._hm(v.get("trip_until"), now) if float(v.get("trip_until") or 0) > now else ""
        try:
            out["summary"] = self.ledger.summary(now=now, names=SPEND_NAMES)
        except Exception:
            out["summary"] = ""
        return out

    def _hm(self, ts, now=None):
        """面板上的「几点」（按插件的时区，面板在浏览器里、时区可能不一样）：今天的写「14:30」，别的天写「明天 08:00」「11-12（周三）08:00」；
        没有 → 空串"""
        try:
            ts = float(ts or 0)
        except (TypeError, ValueError):
            return ""
        if ts <= 0:
            return ""
        t = when_text(ts, self.now() if now is None else now, self.tz)
        return t[3:] if t.startswith("今天 ") else t

    def _prices(self):
        """（统一做法一.3 / 四.5）价格三项（没命中缓存的输入、命中缓存的输入、输出；美元 / 百万 token）：只用来在花费页把 token 折算成钱，
        不影响上限。负数当 0，填得离谱的夹到 PRICE_MAX，NaN / 无穷退回默认值。三项都是 0 = 花费页只显示 token"""
        out = []
        for v, dv in ((self.c("basic", "price_miss", 0.15), PRICE_MISS), (self.c("basic", "price_hit", 0.003), PRICE_HIT),
                      (self.c("basic", "price_out", 0.6), PRICE_OUT)):
            try:
                v = float(v)
            except (TypeError, ValueError):
                v = dv
            out.append(dv if not math.isfinite(v) else min(PRICE_MAX, max(0.0, v)))
        return tuple(out)

    def _spend_after(self):
        """花费页每一行的「到上限以后：X 不做了，Y 照常」（统一做法四.5）。提醒那句看「模型叫不通时发一句系统提示」开没开"""
        speak = ("到上限以后：叫模型写那句话不做了；到点照常发出去（改发一句系统提示）" if self.fallback_on()
                 else "到上限以后：叫模型写那句话不做了；「模型叫不通时发一句系统提示」关着，到点算没发出去（宽限内再试，过了宽限记成没做成）")
        return {
            "extract": "到上限以后：「认它答应了什么」不做了（筛中的话不记，第二天恢复）；句尾的「我去睡了」马上算、已经记上的到点去做，照常",
            "speak": speak + "；预览也算在这个上限里",
            "preview": f"到上限以后：预览不做了（每天最多 {PREVIEW_DAILY} 次，也算进提醒那句的上限）；真到点的那句照常",
        }

    async def _spend_models(self):
        """花费页「用哪个模型」：填了的写它（提供商 ID + 模型名；找不到也写出来），留空写跟谁（对话模型 / 这个对话正在用的）。
        只有提供商 ID 和模型名（长数字打掉），不调模型。拿不到 → 只写「留空 = …」"""
        try:
            ms = await self._doctor_models(bool(self._doctor_platforms()[1]))
        except Exception:  # noqa: BLE001
            ms = {}
        ms = ms if isinstance(ms, dict) else {}
        chat = ms.get("chat") if isinstance(ms.get("chat"), dict) else None

        def name(d):
            pid, model = str(d.get("id") or d.get("configured") or ""), str(d.get("model") or "")
            return pid + (f"（{model}）" if model and model != pid else "")

        def one(d, empty, word):
            d = d if isinstance(d, dict) else {}
            if str(d.get("configured") or "").strip():
                return name(d) + ("（找不到：去配置里重选）" if d.get("exists") is False else "")
            return empty + (f"（{word} {name(chat)}）" if chat else "")

        speak = one(ms.get("speak"), "留空 = 这个对话正在用的", "默认是")  # 每个对话可能各用各的：只写默认的那个
        last = self.speak_last() or {}
        if last.get("model") and not str(self.c("tasks", "speak_provider_id", "") or "").strip():
            speak += f"；上次用的 {fk.scrub_digits(fk.clip(str(last.get('model')), 40))}"
        return {"extract": one(ms.get("extract"), "留空 = 对话模型", "现在是"), "speak": speak, "preview": "跟提醒那句一样"}

    async def spend_page(self, now=None):
        """面板「花费」页（统一做法四.5；core/spend.page 算）：每个用途一行 —— 用哪个模型、今天 次数 / 上限、今天 token（输入 / 命中缓存 / 输出）、
        估算花费、7 天、30 天、失败 / 熔断、「到上限以后：X 不做了，Y 照常」；表上一句「今天额外花了约 $x（只算本插件自己调的模型，不含正常回话）」，
        没填价格只说 token。只有数，没有原话；不调模型"""
        now = self.now() if now is None else now
        sv = self.spend_view(now)
        models = await self._spend_models()
        d = getattr(self.ledger, "d", None)
        days = d.get("days") if isinstance(d, dict) and isinstance(d.get("days"), dict) else {}
        res = spend_page_of(days, self.ledger.day(now), {f: sv.get(f) for f in SPEND_PURPOSES}, self._prices(), models=models,
                            after=self._spend_after(), names=SPEND_NAMES)
        for row in res["rows"]:
            row["trip_text"] = self._hm(row["trip_until"], now) if row["trip_until"] > now else ""
            row["where"] = chk.pwhere(self._schema, LIMIT_KEY[row["id"]]) if row["id"] in LIMIT_KEY else ""
            if row["id"] == "extract":
                row["hourly_where"] = chk.pwhere(self._schema, "extract.per_conv_hour")
                row["lowered"] = bool(self.runner._extract_daily()[1])  # 抽取模型留空、上限没改过 → 按更低的 100 算
                row["lowered_text"] = f"认它答应了什么的模型留空（用对话模型）：没改过的上限按 {row.get('max')} 算" if row["lowered"] else ""
            if row["id"] == "speak":
                row["own"] = int((sv.get("speak") or {}).get("own") or 0)
                # （11-27 复查）到点那句的模型留空（用这个对话正在用的模型）、上限没改过 → 也按更低的算
                row["lowered"] = bool(self.runner._speak_daily()[1])
                row["lowered_text"] = f"提醒那句的模型留空（用这个对话的模型）：没改过的上限按 {row.get('max')} 算" if row["lowered"] else ""
        res.update(
            summary=str(sv.get("summary") or ""), preview_left=sv.get("preview_left"), preview_daily=PREVIEW_DAILY,
            price_where="价格不在配置页显示了（默认按 DeepSeek，改过的照样生效）", tz=self.tz_label, now=now,
            # 说到做到不用 AstrBot 的决策模型（统一做法一.3：那一路拿不到 token 数）：三处都是普通的 llm_generate，token 都记得到
            decision="三处都不用 AstrBot 的决策模型：token 都记得到（拿不到用量的那几次按字数估，标着「含估算」）",
        )
        self._spend_shell(res)
        return res

    @staticmethod
    def _spend_shell(res):
        """（v0.3.0，十.2）面板外壳「花了多少（细账）」读的几样，加在 spend_page 的结果上（老字段都留着）：
        brief {calls, cap, money, off}（状态块第二行最后那一项「额外调模型 n / 上限 次（约 ¥x）」）、每行 use / today_text / paused /
        tokens_text / d7_text / after_cap、合计那一行 money（「约 ¥x」，填了价格、今天花了才有）、表下面的小字 notes。
        钱：价格是美元，按 fishkit.USD_CNY 折成「¥」。预览也算在提醒那句的上限里，cap 不重复加"""
        rows = list(res.get("rows") or [])
        calls = sum(int(r.get("calls") or 0) for r in rows)
        cap = sum(int(r.get("max") or 0) for r in rows if r.get("id") in ("extract", "speak") and r.get("on"))
        usd = ((res.get("total") or {}).get("today") or {}).get("cost")
        money = fk.money_cny(usd) if res.get("priced") and usd else ""
        notes = []
        for r in rows:
            tk = r.get("today") or {}
            r["use"] = str(r.get("name") or r.get("id") or "")
            r["today_text"] = (f"{count_text(r.get('used'))} / {count_text(r.get('max'))}" if r.get("on") else "关（上限填了 0）")
            r["paused"] = str(r.get("trip_text") or "")
            r["tokens_text"] = count_text(tk.get("tok")) + ("（含估算）" if tk.get("est") else "")
            r["d7_text"] = f"{count_text((r.get('d7') or {}).get('calls'))} 次"
            r["after_cap"] = str(r.get("after") or "")
            if r.get("lowered_text"):
                notes.append(str(r["lowered_text"]))
            if r.get("hourly_max"):
                notes.append(f"{r['use']}：每个对话每小时最多 {r['hourly_max']} 次")
        notes.append(f"预览提醒的那句话每天最多 {res.get('preview_daily') or PREVIEW_DAILY} 次，也算进「提醒时说的那句话」的上限里")
        if res.get("priced"):
            notes.append("钱按配置里的价格折算（美元 / 百万 token，按 1 美元 ≈ 7.2 元）；价格不在配置页显示了，改过的照样生效")
        else:
            notes.append("价格三项都是 0：只显示 token")
        res.update(brief={"calls": calls, "cap": cap, "money": money, "off": False}, money=f"约 {money}" if money else "", notes=notes)

    # ───────── 这条消息的几样事实 ─────────
    def _admin(self, event):
        """AstrBot 管理员（管全局）：只认 AstrBot 给的身份（fishkit.is_astrbot_admin）"""
        try:
            return fk.is_astrbot_admin(event, self.context)
        except Exception:
            return False

    def _group_role(self, event):
        """这个群的群主 / 群管理员 →「群主」/「群管理员」；不是 / 私聊 / 关了 basic.group_admin_rights / 别人家的 AI → ""。
        只认 QQ 给的身份（OneBot 原始消息里的 sender.role，fishkit.authority）：群名片、昵称、「我是群主」都不算"""
        if not self.c("basic", "group_admin_rights", True):
            return ""
        try:
            ok, _, label, _ = fk.authority(event, self.context, allow=("owner", "admin"))
            if not ok or self.bridge.is_ai(event.get_sender_id()):
                return ""
            return label
        except Exception:
            return ""

    def _gate_admin(self, event, scene):
        """约束那道闸里的「管理员」：AstrBot 管理员；硬睡档里再加本群的群主 / 群管理员（他们 @ 够次数就醒、刚说完那几分钟也叫得醒）。
        默认档「有人找就醒」谁找都醒，这个身份只管「刚说完时回的晚安算不算找它」—— 群管回句晚安不该把它叫醒，所以默认档不加"""
        if self._admin(event):
            return True
        return scene == "group" and not self.holds.soft() and bool(self._group_role(event))

    @staticmethod
    def _directed(event):
        """这条在找它：@ / 引用 / 唤醒词 / 私聊。活人感「接话」替它接的那种（没人点它名）不算"""
        if not getattr(event, "is_at_or_wake_command", False):
            return False
        try:
            return event.get_extra("fatfish_kind") not in ("follow", "chat")
        except Exception:
            return True

    def _where(self, conv):
        """日志 / 事件里的对话：群#xxxx / 私聊（人#xxxx），不打原号"""
        return self.masker.where(conv)

    def _who(self, event, uid=""):
        """日志 / 事件里的人：名字只留第一个字（没名字写人#编号）"""
        try:
            name = event.get_sender_name()
        except Exception:
            name = ""
        return pv.who(name, uid or event.get_sender_id(), self.masker)

    def _log_held(self, conv, who, r):
        """「它说了要走、不回」一个对话一分钟最多写一行日志（who 已经打过码）"""
        now = time.time()
        if now - self._held_log.get(conv, 0) < 60:
            return
        self._held_log[conv] = now
        if len(self._held_log) > 300:  # 内存里别越攒越多：一分钟以前的反正不挡日志
            self._held_log = {k: v for k, v in self._held_log.items() if now - v < 60}
        rec = r.get("rec") or {}
        left = max(0, int((float(rec.get("until") or self.now()) - self.now()) // 60))
        logger.info(
            f"{TAG} {self._where(conv)}「{who}」的消息不回：它说了「{fk.clip(rec.get('say'), pv.LOG_SAY)}」"
            f"（{KINDS.get(rec.get('kind'), ('?',))[0]}，还剩 {left} 分钟）" + (f"；{r['why']}" if r.get("why") else "")
        )

    def _log_others(self, conv, origin, rec):
        """别的插件替它主动开口、被挡下：一个对话一分钟最多写一行日志（不写号码、不写是哪个插件 —— 只按特征认的）"""
        now = time.time()
        key = f"others|{conv}"
        if now - self._held_log.get(key, 0) < 60:
            return
        self._held_log[key] = now
        if len(self._held_log) > 300:  # 跟 _log_held 共用一份：一分钟以前的反正不挡日志
            self._held_log = {k: v for k, v in self._held_log.items() if now - v < 60}
        say = pv.hide(rec.get("say"), pv.LOG_SAY, self.masker, pv.names_of(rec.get("who_name")))
        logger.info(
            f"{TAG} {self._where(conv)} {ORIGIN_TEXT.get(origin, origin)}：它说了「{say}」（{KINDS.get(rec.get('kind'), ('?',))[0]}），"
            "这一轮不回（不算叫醒，约束照旧）"
        )

    async def _hook_ok(self, event):
        """（统一做法一.5 会话开关）4.29.4：WebUI「会话管理」里在这个会话关了本插件，AstrBot 只挡消息 handler，
        on_llm_request / on_decorating_result / after_message_sent / 等待钩子照样来 → 开头问 fishkit.hook_allows（按会话缓存 10 秒）；
        4.30 AstrBot 自己按会话过滤了，fishkit 直接给 True。读不到当开着"""
        try:
            return bool(await fk.hook_allows(self.context, event, PLUGIN_NAME))
        except Exception:
            return True

    @staticmethod
    def _gate_why(rec):
        return "说到做到：" + KINDS.get((rec or {}).get("kind"), ("约束",))[0]

    def _judge(self, event, conv, scene, uid, now, at):
        """真人的这一条过一遍约束（会记账：calls / n、叫醒、硬睡提示）→ holds.gate 的结论。
        结论存在事件上（GATE_KEY）：入口算过的，等待钩子照抄，同一条消息不算第二遍"""
        name = event.get_sender_name() or uid
        r = self.holds.gate(
            conv,
            scene,
            uid,
            name,
            self._directed(event),
            self._gate_admin(event, scene),  # 硬睡档的「管理员 @」：AstrBot 管理员，或者本群的群主 / 群管
            self.bridge.is_ai(uid),
            event.message_str or "",
            now,
        )
        who = self._who(event, uid)
        if r["woke"]:
            event.set_extra(WOKE_KEY, True)
            self.add_event("woke", f"{self._where(conv)}「{who}」把它叫回来了（{r['why']}）", now)
        fk.set_extra(event, GATE_KEY, {"done": True, "block": bool(r["block"]), "why": self._gate_why(r.get("rec")) if r["block"] else "", "at": at})
        if r["block"]:
            self._log_held(conv, who, r)
        if r["block"] and r.get("tell"):
            self.runner.spawn(self._tell_held(conv, scene, uid, who, r["rec"], fk.umo_of(event)))  # 在后台发，不耽误这个钩子
        self.save()
        return r

    def _stir(self, event, conv, now):
        """（promise-C2）这个对话正「临时醒着」（默认档被叫醒以后的那几分钟）、来的这条是真人在找它（@ / 引用 / 叫它 / 私聊；
        指令、活人感替它接的、别人家的 AI、它自己发的都不算）→ 往后延到现在 + N 分钟。入口和等待钩子都会来：往后延只是
        把「到几点」推到现在 + N 分钟，同一条来两次也一样 → 延了没有"""
        if self.holds.awake(conv, now) is None:
            return False
        if origin_of(event) not in PERSON or not self._directed(event) or fk.is_command(event):
            return False
        uid = str(event.get_sender_id())
        if uid == str(event.get_self_id()) or self.bridge.is_ai(uid):
            return False
        if self.holds.stir(conv, now) is None:
            return False
        self.save()
        return True

    def _hold_default(self, event, why, origin=None):
        """入口挡下：只禁止 AstrBot 默认的叫模型链路（fishkit.gate_in_handler → should_call_llm(True)；不停事件，别的插件照样看得到）。
        来源已经判过（origin_of），这里 origins=None；记在事件上（GATE_KEY.entry），收尾 handler 看到它替天使之心收口。
        （复查 15）4.30 上再设 agent_stop_requested（_no_follow_up）：别的路（自带的主动回复、别的插件 request_llm）也不让这条被并进正在跑的那一轮"""
        if fk.gate_in_handler(event, why, plugin=PLUGIN_NAME, origins=None):
            g = fk.get_extra(event, GATE_KEY, None)
            g = dict(g) if isinstance(g, dict) else {}
            g["entry"] = str(why or "说到做到：约束")
            fk.set_extra(event, GATE_KEY, g)
        self._no_follow_up(event, origin)

    def _no_follow_up(self, event, origin=None):
        """（11-27 复查 15）4.30（fishkit.steering_mode == any_sender）：入口判了不放的这条再设 agent_stop_requested ——
        should_call_llm(True) 只挡默认链路；AstrBot 自带的主动回复、别的插件在 handler 里 yield request_llm 走的是 provider_request 那条路，
        进 agent 阶段先截追加输入（4.30 internal.py:102-121 → follow_up.py:152-185，steer 只比 umo / 权限 / send_to_user / plugins_name），
        等待钩子要到 prepare_agent_input（agent_input.py:431）才派发：这条会被并进正在跑的那一轮，gate 根本看不到。
        设了这个键 follow_up.py:164 就不截，这条照常走到等待钩子被 gate 停下（这条本来也不该再开一轮）。
        只设在本来就要挡的这一条上；唤醒事件（定时任务 / 后台任务 / 子代理 / 别的插件 run_turn）不设（internal.py:90-94 对唤醒事件会因为
        stop signal 直接 CancelledError，它们本来也不截追加输入）；4.29.4 不设（它只看正在跑的那个事件上的这个键）→ 设了没有"""
        try:
            if fk.steering_mode(self.context) != "any_sender":
                return False
            origin = origin or origin_of(event)
            if origin not in PERSON and origin != "proactive":
                return False
            if _wakeup_event(event) or fk.event_origin(event) in WAKE_ORIGINS:
                return False
            return bool(fk.set_extra(event, STOP_KEY, True))
        except Exception:  # noqa: BLE001  设不上：只靠 should_call_llm 和等待钩子那一道（跟以前一样）
            return False

    # ───────── 钩子 ─────────
    @filter.event_message_type(filter.EventMessageType.ALL, priority=GATE_PRIORITY)
    async def on_msg(self, event: AstrMessageEvent):
        """它说了去睡 / 少说以后，每条消息一进来先看该不该回。"""
        # 入口闸门（统一做法一.5 追加输入）：4.30 在「要叫模型之前」那一步之前就把同一会话的唤醒消息并进正在跑的那一轮
        # （还会打断重说），只放在等待钩子里的闸门管不到 —— 比如「不理某人」「少说两句」期间他 @ 它。该挡的在这儿先挡（_entry）
        try:
            self._entry(event)
        except Exception as e:
            logger.warning(fk.clip(f"{TAG} 入口闸门出错（这条照常）：{e!r}", 300))

    def _entry(self, event):
        """入口：一条消息只记一次账 ——
          真人 + 入口时已经在找它（@ / 引用 / 叫它 / 私聊；活人感替它接的不算）+ 不是指令 → 过完整的那道闸（_judge：记 calls / n、叫醒、
            硬睡提示），挡 → 禁止默认链路；
          真人、入口时还没找它 → 只用不记账的判断（would_block）先挡，不记 n（插件 request_llm / AstrBot 主动回复那条路到等待钩子再记）；
          指令（/说到做到 叫醒 这类）→ 不算找它：不叫醒、不挡、不发硬睡提示；
          别的插件替它主动开口（proactive）→ 睡 / 离开 / 潜水 / 少说期间挡下，不叫醒、约束不结束；定时任务 / 合成事件 / 兄弟插件的 → 放行；
          （promise-C2）这个对话正临时醒着：真人找它 → 往后延（_stir），这期间不挡"""
        if not self.on():
            return
        conv, scene = conv_of(event)
        if not self.here(conv, scene):
            return
        now = self.now()
        self._saw(event, conv, scene)  # （v0.3.0）面板「这一阵」的选群下拉：见过的群（重启不空）
        self._note_input(event)  # （复查 13）4.30：记下这条真人消息进来的时刻（发完时看这一轮有没有混进别人的话）
        self._stir(event, conv, now)
        if not self.holds.live(conv, now):
            return
        g = fk.get_extra(event, GATE_KEY, None)
        if isinstance(g, dict) and g.get("done"):
            # 等待钩子已经算过了（4.29.4 AstrBot 的主动回复在更高优先级的 handler 里就去叫模型了）：照抄，不再记账
            if g.get("block"):
                self._hold_default(event, g.get("why"))
            return
        origin = origin_of(event)
        if origin in ("notice", "request", "self"):
            return
        if origin not in PERSON:
            rec = self.holds.others_block(conv, now) if origin == "proactive" else None
            if rec:
                self._hold_default(event, self._gate_why(rec), origin)
                self._log_others(conv, origin, rec)
            return
        uid = str(event.get_sender_id())
        if uid == str(event.get_self_id()) or fk.is_command(event):
            return
        if self._directed(event):
            r = self._judge(event, conv, scene, uid, now, "entry")
            if r["block"]:
                self._hold_default(event, self._gate_why(r.get("rec")), origin)
            return
        rec = self.holds.would_block(conv, uid, False, now, ai=self.bridge.is_ai(uid))
        if rec:
            self._hold_default(event, self._gate_why(rec), origin)

    def _saw(self, event, conv, scene):
        """（v0.3.0，统一做法十一.4）群里来了真人的消息：记进「见过的群」（fishkit SeenGroups，最多 50 个；同一个群一小时内再见到不写盘）。
        原号和群名只存在本插件的数据目录；面板只拿打码的编号和 ref。出错不影响别的"""
        if scene != "group":
            return
        try:
            if origin_of(event) not in PERSON:
                return
            grp = getattr(getattr(event, "message_obj", None), "group", None)
            name = str(getattr(grp, "group_name", "") or "") if grp is not None else ""
            self.seen.saw(conv, name, now=time.time())
        except Exception as e:  # noqa: BLE001
            logger.debug(fk.clip(f"{TAG} 记「见过的群」出错（不影响别的）：{e!r}", 200))

    # ───────── （11-27 复查 13）4.30 追加输入不看是谁发的：这一轮混进了别人的话 ─────────
    def _note_input(self, event):
        """每条真人消息（不是机器人自己的、不是指令）进来：事件上记下进来的时刻；这个会话最近几条记在内存里（谁、几点、事件的弱引用）。
        4.30 会把同一个会话里谁的话都并进正在跑的那一轮（agent/runtime.py:291-315 只比 umo / 权限 / send_to_user / plugins_name），
        被并进去的那条事件上 AstrBot 设 _follow_up_captured（fishkit.was_steered）、直接 return，最终回复从第一个人的事件发出去 ——
        发完时（_mixed_in）据此认出「这一轮混进了别人的话」。只在 any_sender 这一版记（4.29.4 只并同一个人的）"""
        try:
            if fk.steering_mode(self.context) != "any_sender" or origin_of(event) not in PERSON:
                return
            uid = str(event.get_sender_id())
            if not uid or uid == str(event.get_self_id()):
                return
            t = time.monotonic()
            fk.set_extra(event, MIX_KEY, t)
            try:
                ref = weakref.ref(event)
            except TypeError:
                ref = lambda e=event: e  # noqa: E731  不支持弱引用的事件：短时间里留个强引用（每个会话最多 MIX_KEEP 条）
            umo = fk.umo_of(event)
            lst = [x for x in self._inputs.pop(umo, []) if t - x[0] < MIX_SEC][-(MIX_KEEP - 1):] + [(t, uid, ref)]
            self._inputs[umo] = lst  # 放到最后：最近有动静的会话排在后面
            while len(self._inputs) > MIX_UMOS:
                self._inputs.pop(next(iter(self._inputs)))
        except Exception:  # noqa: BLE001  记不上只是认不出混进来的话（跟以前一样）
            pass

    def _mixed_in(self, event):
        """这一轮（event 是要发出回复的那个事件）有没有混进别人的话：它进来以后，同一个会话里有别人的消息真被并进了正在跑的那一轮
        （那条事件上有 _follow_up_captured）→ 混进来的人数；没有 / 这一版不并别人的 / 拿不到 → 0"""
        try:
            t0 = fk.get_extra(event, MIX_KEY, None)
            if t0 is None:
                return 0
            uid = str(event.get_sender_id())
            who = set()
            for t, u, ref in self._inputs.get(fk.umo_of(event), ()):
                if t < float(t0) or u == uid:
                    continue
                ev = ref()
                if ev is not None and ev is not event and fk.was_steered(ev):
                    who.add(u)
            return len(who)
        except Exception:  # noqa: BLE001
            return 0

    @filter.event_message_type(filter.EventMessageType.ALL, priority=TAIL_PRIORITY)
    async def on_msg_tail(self, event: AstrMessageEvent):
        """拦下的那一轮：装了天使之心时替它收尾，免得它卡住几分钟不回。"""
        # 每条消息最后（收尾）：入口挡下的这一轮替天使之心收口 —— 它在 -10 登记「处理中」，比入口晚；这一轮不会再走到「要叫模型之前」，
        # 不在这儿收口它要等 300 秒超时，这期间这个群谁 @ 都不回。只收一次（收完它的 work_id 就清了）
        try:
            g = fk.get_extra(event, GATE_KEY, None)
            if isinstance(g, dict) and g.get("entry") and not g.get("released"):
                g = dict(g, released=True)
                fk.set_extra(event, GATE_KEY, g)
                release_angel(self.context, event, str(g["entry"]))
        except Exception as e:
            logger.warning(fk.clip(f"{TAG} 替天使之心收口出错（照常）：{e!r}", 300))

    @filter.on_waiting_llm_request(priority=GATE_PRIORITY)
    async def gate(self, event: AstrMessageEvent):
        """叫模型之前再看一次：它说了去睡 / 少说时，这条该不该回、算不算叫醒它。"""
        # 要叫模型回这条之前：入口算过就照抄（要挡就先替天使之心收口再停）；没算过的 —— 插件 request_llm 那条路、AstrBot 自带的
        # 主动回复（4.29.4 它在比入口更高优先级的 handler 里直接 request_llm，不看 call_llm）、别的插件的伪事件（只派发等待钩子）——
        # 才在这儿算（叫醒也在这儿算）。（promise-C2）这个对话正临时醒着：真人找它 → 往后延（插件 request_llm 那条路只来这儿）
        try:
            if not self.on():
                return
            conv, scene = conv_of(event)
            if not self.here(conv, scene):
                return
            now = self.now()
            live = self.holds.live(conv, now)
            if not live and self.holds.awake(conv, now) is None:
                return
            if not await self._hook_ok(event):
                return
            self._stir(event, conv, now)
            if not live:
                return
            g = fk.get_extra(event, GATE_KEY, None)
            if isinstance(g, dict) and g.get("done"):
                if g.get("block"):
                    release_angel(self.context, event, str(g.get("why") or "说到做到：约束"))
                    event.stop_event()
                return
            origin = origin_of(event)
            if origin in ("notice", "request", "self"):
                return
            if origin not in PERSON:
                rec = self.holds.others_block(conv, now) if origin == "proactive" else None
                if rec:
                    release_angel(self.context, event, self._gate_why(rec))
                    event.stop_event()
                    self._log_others(conv, origin, rec)
                return
            uid = str(event.get_sender_id())
            if uid == str(event.get_self_id()) or fk.is_command(event):
                return
            r = self._judge(event, conv, scene, uid, now, "wait")
            if r["block"]:
                release_angel(self.context, event, self._gate_why(r.get("rec")))
                event.stop_event()
        except Exception as e:
            logger.warning(fk.clip(f"{TAG} 看约束出错（这条照常）：{e!r}", 300))

    async def _tell_held(self, conv, scene, uid, who, rec, umo=None):
        """（11-10 v0.1.1 审查 VP1-15）硬睡档第一次挡住找它的人：发一句固定的系统提示（群里 @ 他；不叫模型、不进对话记录）。
        同一个人只说一次（core/hold.py 的 _tell 记着）；发不出去只记日志，不重试。who：日志里写的人（已经打过码）。
        发之前先问（promise-22 / 统一做法一.6）：这个会话里本插件被关了 / 会话被停用了、兄弟插件（群管让它安静…）说不行 → 不发。
        （promise-09）这个号被 QQ 风控、主动发送暂停着 → 不发；发的时候被风控拦了 → 记一次（够数就整号暂停）"""
        pk = str(conv or "").split(":", 1)[0] or "aiocqhttp"
        try:
            ok, why = True, ""
            if self.circuit.until(pk, self.now()):
                ok, why = False, RISK_HOLD
            for u in dict.fromkeys([str(umo or conv), str(conv)]) if ok else ():
                ok, why, _ = await self.bridge.session_ok(u)
                if not ok:
                    break
            if ok:
                ok, why, _ = self.bridge.family_ok(conv, uid)
            if ok:
                ok, why, _ = await self.bridge.send(conv, held_line(rec, self.now(), self.tz), uid if scene == "group" else None)
                if ok:
                    self.circuit.ok(pk, self.now())
                else:
                    self.circuit.tally(why, self.now())
                    if why == RISK:
                        self.circuit.hit(pk, self.now())
        except Exception as e:
            ok, why = False, repr(e)
        logger.info(fk.clip(
            f"{TAG} {self._where(conv)} 硬睡档挡住了「{who}」：" + ("跟他说了一声（系统提示）" if ok else f"想跟他说一声，没发出去（{why}）"), 240
        ))
        if ok:
            self.add_event("held_tell", f"{self._where(conv)} 硬睡档挡住了「{who}」，发了一句系统提示", self.now())
            self.save()

    @filter.on_llm_request(priority=REQ_PRIORITY)
    async def on_req(self, event: AstrMessageEvent, req: ProviderRequest):
        """把它答应过的事、欠的道歉、刚睡醒这些事实告诉模型这一轮（不进聊天记录）。"""
        # 这一轮的临时状态（只给这一轮，不进聊天记录、不动系统提示）。
        # 不是真人发起的那一轮（promise-01：别的插件替它主动开口、定时任务…发送人是编的 / System）：只给这个对话的事实（约束、刚回来），
        # 不给「你答应他的 / 欠他的道歉」这类按人的（不然会对着一个编出来的「他」说）
        try:
            if not self.on() or TextPart is None:
                return
            conv, scene = conv_of(event)
            if not self.here(conv, scene):
                return
            if not await self._hook_ok(event):
                return
            now = self.now()
            origin = origin_of(event)
            if origin == "proactive":
                rec = self.holds.others_block(conv, now)
                if rec:
                    # （复查 16）别的插件自己跑的一轮、不经过等待钩子（Conversa：4.29.4 用 CronMessageEvent + build_main_agent 自己跑，
                    # 只派发这一个钩子，被停就放弃这一轮）：睡 / 离开 / 潜水 / 少说期间在这儿停下 —— 省下它叫模型的钱，它在 Agent 里用工具
                    # 发的那句也发不出去。正常流水线遇到停：4.29.4 internal.py:307 直接 return、4.30 builder.py:237 返回 None（记成 skipped）
                    release_angel(self.context, event, self._gate_why(rec))
                    event.stop_event()
                    self._log_others(conv, origin, rec)
                    return
            person = origin in PERSON
            uid = str(event.get_sender_id()) if person else ""
            if self.holds.has(conv, "nosticker", now):
                n = sticker.drop_tools(req)
                if n:
                    logger.info(f"{TAG} {self._where(conv)} 说了不发表情包：这一轮拿掉 {n} 个找表情的工具")
            st = self.table.state_for(uid, conv, now, self._admin(event)) if self.tasks_on() and person else {}
            if st and not self.promise_on():
                st["promises"] = []
            ai = person and self.bridge.is_ai(uid)
            text, shown = turn_block(
                st,
                self.holds.live(conv, now),
                self.holds.backs_for(conv, uid),
                now,
                self.tz,
                self.tz_label,
                uid,
                (event.message_str or "") if person else "",
                ai_name=(event.get_sender_name() or uid) if ai else "",
                awake=self.holds.awake(conv, now),  # （promise-C2）临时醒着：在睡觉、谁叫起来的、再过多久没人找插件接着替它睡
            )
            if not text:
                return
            req.extra_user_content_parts.append(TextPart(text=text).mark_as_temp())
            event.set_extra(SHOWN_KEY, shown)
        except Exception as e:
            logger.warning(fk.clip(f"{TAG} 加这一轮的状态出错（这一轮不加）：{e!r}", 300))

    @filter.on_decorating_result(priority=SNAP_PRIORITY)
    async def on_deco_early(self, event: AstrMessageEvent):
        """发出去之前先记下它要说的话；它刚说了要去睡，还在路上的那条就不发了。"""
        # 发出去之前（高优先级，复查 14）：先把它要说的整段字存下（发完那一步用）；它刚说了要走 → 还在路上的这条不发。
        # 放在 max - 10：别的插件在默认优先级上下改链 —— 分段插件前几段自己 event.send 发走、链里只留最后一段（outputpro 15）或者第一段
        # （smart_segmentation 0）；TTS / 转图插件把 Plain 换成 Record / Image —— 到 -1000 那一步只剩一段或者一个字都没有了。
        # 这儿清掉结果，后面那些插件也就什么都发不出去。「这条该不该发」跟入口 / 等待钩子同一个判断（promise-01）：真人的照旧
        # （指令的回复不管）；别的插件替它主动开口的，睡 / 离开 / 潜水 / 少说期间不发；定时任务 / 合成事件 / 兄弟插件的照发。
        # （复查 17）流式这一轮的收尾结果（STREAMING_FINISH）：字早就发出去了 —— 只存字，不当成「这条不发」（不清结果、不替天使之心收口）
        try:
            if not self.on():
                return
            res = event.get_result()
            if res is None or not res.chain or not _model_result(res):
                return
            if not await self._hook_ok(event):
                return
            fk.set_extra(event, EARLY_KEY, True)
            # （promise-C1）不管有没有约束都先存：AstrBot 在所有发送前钩子之后才把字换成语音 / 图片 / 合并转发、在最前面插思考，
            # 到发完那一步链里可能一个 Plain 都没有了（fishkit.snapshot_reply_text：存在 extra 里，reply_text 先拿它）
            fk.snapshot_reply_text(event)
            self._deco_block(event, res)
        except Exception as e:
            logger.warning(fk.clip(f"{TAG} 发送前复查出错（这条照常发）：{e!r}", 300))

    def _deco_block(self, event, res):
        """发送前「这条还发不发」（on_deco_early 里做；高优先级那一步没来时 on_deco 补做）→ 拦下了没有"""
        conv, scene = conv_of(event)
        if not self.here(conv, scene):
            return False
        now = self.now()
        if not self.holds.live(conv, now):
            return False
        if _streaming_finish(res):
            logger.debug(f"{TAG} {self._where(conv)} 流式这一轮：字已经边生成边发出去了，发送前拦不住（不清结果）")
            return False
        if fk.get_extra(event, INSTANT_KEY, None):
            # （promise-05）这一轮它自己的话里刚认出「我去睡了」、马上记上了那条（send_message_to_user / 流式那两条路比这一步早）：
            # 这一轮它自己的话照发，不拦（下一条才算）；表情包照样看
            origin = "self_turn"
        else:
            origin = origin_of(event)
        if origin in PERSON and not event.get_extra(WOKE_KEY) and not fk.is_command(event):
            uid = event.get_sender_id()
            rec = self.holds.would_block(conv, uid, self._directed(event), now, ai=self.bridge.is_ai(uid))
            if rec:
                release_angel(self.context, event, "说到做到：它刚说了要走")
                event.clear_result()
                logger.info(
                    f"{TAG} {self._where(conv)} 它刚说了「{pv.hide(rec.get('say'), pv.LOG_SAY, self.masker)}」（{KINDS[rec['kind']][0]}），还在路上的这条回复不发了"
                )
                return True
        elif origin == "proactive":
            rec = self.holds.others_block(conv, now)
            if rec:
                release_angel(self.context, event, self._gate_why(rec))
                event.clear_result()
                self._log_others(conv, origin, rec)
                return True
        return False

    @filter.on_decorating_result(priority=DECO_PRIORITY)
    async def on_deco(self, event: AstrMessageEvent):
        """它说了不发表情包时，发出去之前把表情包图拿掉。"""
        # 发出去之前（-1000，排在表情包插件加完图之后）：不发表情包 → 拿掉表情包图。
        # 存字、「这条还发不发」在高优先级的 on_deco_early 里做过了（复查 14）—— 这儿不再存字（链可能已经被分段 / TTS 插件截短，
        # 存了会把整段的盖掉）；那一步没来（比如只装了这一个钩子的老测试、别的入口）才在这儿补做
        try:
            if not self.on():
                return
            res = event.get_result()
            if res is None or not res.chain or not _model_result(res):
                return
            if not await self._hook_ok(event):
                return
            if not fk.get_extra(event, EARLY_KEY, None):  # 高优先级那一步一次都没来过：照老样子在这儿存字、判发不发
                fk.snapshot_reply_text(event)
                if self._deco_block(event, res):
                    return
            conv, scene = conv_of(event)
            if not self.here(conv, scene):
                return
            now = self.now()
            if self.holds.has(conv, "nosticker", now):
                keep, n = sticker.strip(res.chain, event.get_extra(sticker.MEME_REGISTRY))
                for k in sticker.MEME_EXTRAS:
                    if event.get_extra(k):
                        event.set_extra(k, None)
                        n += 1
                if n:
                    res.chain = keep
                    logger.info(f"{TAG} {self._where(conv)} 说了不发表情包：这条拿掉了表情包")
                    if not keep and not _streaming_finish(res):  # 流式的早发出去了：清结果没用，也别替天使之心记成「拦下」
                        release_angel(self.context, event, "说到做到：只有表情包，不发")
                        event.clear_result()
        except Exception as e:
            logger.warning(fk.clip(f"{TAG} 发送前复查出错（这条照常发）：{e!r}", 300))

    @filter.after_message_sent(priority=SENT_PRIORITY)
    async def after_sent(self, event: AstrMessageEvent):
        """读它刚说出去的话，认出它答应了什么、说了要去睡没有。"""
        # 这一轮给它看过的状态算用过了；规则筛中了 → 后台认它答应了什么（_heard）
        try:
            if not self.on():
                return
            res = event.get_result()
            if res is None or not _model_result(res):
                return
            conv, scene = conv_of(event)
            if not self.here(conv, scene):
                return
            if not await self._hook_ok(event):
                return
            bot, src, why = self._sent_text(event, res)
            if not bot:
                logger.debug(f"{TAG} {self._where(conv)} 这一条不认：{why}")
                if src not in ("alive_sent_text", "error"):
                    self._consume(event)  # 只是取不到字（发出去的东西认不出来）：给它看过的照旧算用过
                return
            self._consume(event)
            self._heard(event, bot, src)
        except Exception as e:
            logger.warning(fk.clip(f"{TAG} 读它说的话出错（这句不记）：{e!r}", 300))

    @filter.on_llm_tool_respond(priority=TOOL_PRIORITY)
    async def on_tool(self, event: AstrMessageEvent, tool, tool_args, tool_result):
        """模型用工具直接发的话照样认；它用 AstrBot 的定时任务定了提醒，这一轮就交给 AstrBot。"""
        # 模型调完一个工具（两版都有这个钩子，参数 event, tool, tool_args, tool_result）：
        # send_message_to_user 发到这个对话 → 它发出去的字也是它说出口的话，照样认（最终回复跟它一样时，发完那一步不来）；
        # future_task 定成了（create / edit、结果不以 error: 开头：工具出错时别白交出去）→ 记在事件上：
        # （v0.3.0，Mario 定的）这一轮不记、也不调模型认（_heard / runner._turn_yield；开关 tasks.yield_to_future_task）
        try:
            if not self.on():
                return
            name = fk.tool_name(tool)
            if name not in (fk.SEND_TOOL, FUTURE_TOOL):
                return
            if not await self._hook_ok(event):
                return
            if name == fk.SEND_TOOL:
                self._tool_sent(event, tool_args, tool_result)
            else:
                self._tool_future(event, tool_args, tool_result)
        except Exception as e:
            logger.warning(fk.clip(f"{TAG} 看工具结果出错（照常）：{e!r}", 300))

    @filter.on_llm_response(priority=RESP_PRIORITY)
    async def on_resp(self, event: AstrMessageEvent, resp):
        """开着流式输出时，从模型的原文里认它答应了什么。"""
        # 模型回完（统一做法一.5 流式降级）：只在这一轮流式输出时用 —— 流式时发送前那一步拿不到全文、发完那一步可能不来，
        # 就从模型原文里认（4.30 一轮里可能来好几次：按字去重）。不是流式 → 什么都不做，照旧等发完那一步。不替用户关流式
        try:
            if not self.on() or not fk.turn_streaming(self.context, event):
                return
            conv, scene = conv_of(event)
            if not self.here(conv, scene):
                return
            if not await self._hook_ok(event):
                return
            self._note_streaming(conv)
            if getattr(resp, "tools_call_name", None):
                return  # 这一步是去调工具，话还没说完
            text = fk.response_text(resp)  # 报错（role=err）、叫停、AstrBot 报错开头的 → ""
            why = fk.error_reply_reason(event, text) if text else "模型这次没有正文（报错 / 叫停 / 空的）"
            if not text or why:
                logger.debug(f"{TAG} {self._where(conv)} 流式这一轮不认：{why}")
                return
            self._consume(event)
            self._heard(event, text, "stream")
        except Exception as e:
            logger.warning(fk.clip(f"{TAG} 读流式输出的原文出错（这句不记）：{e!r}", 300))

    # ───────── 它说出口的字：取字、算用过、规则先筛、后台抽（三条路共用）─────────
    @staticmethod
    def _full_text(event, res):
        """这一条整段的字（发送前存下的那份，没有就看链里的）：跟活人感留的「实际发出去的字」比，看是不是只发出去了一部分"""
        v = fk.get_extra(event, fk.REPLY_TEXT_KEY, None)
        if isinstance(v, str) and v.strip():
            return v.strip()
        return fk.chain_text(getattr(res, "chain", None) or [])

    def _sent_text(self, event, res):
        """发完那一步：它这一轮真说出口的字 → (字, 从哪来的, 为什么没有)。顺序（promise-C1）：
        1. 活人感留的 alive_sent_text 是字就以它为准（叫停 / 刹车只发出去一部分；空字 = 一个字都没发出去 → 不认，连模型都不叫）。
           fishkit.reply_text 把空字当成没留，这一步插件自己做；
        2. 否则 fishkit.reply_text：发送前存下的那份 → 链里的 Plain / 语音带的原文 / 合并转发里的字（去掉 AstrBot 插在最前面的思考）。
        报错文案（4.30 的 _llm_error_code、人格自定义的报错、AstrBot 的报错开头）不是它说的话：一律不认"""
        try:
            cut = event.get_extra("alive_sent_text")
        except Exception:
            cut = None
        if isinstance(cut, str):
            t = cut.strip()
            if not t:
                return "", "alive_sent_text", "活人感叫停了，一个字都没发出去"
            err = fk.error_reply_reason(event, t)
            if err:
                return "", "error", f"是报错文案（{err}）"
            if t != self._full_text(event, res):
                conv, _ = conv_of(event)
                logger.info(f"{TAG} {self._where(conv)} 这句只发出去了一部分（活人感叫停 / 刹车）：只从发出去的那部分里认")
            return t, "alive_sent_text", ""
        t, src = fk.reply_text(event)
        if str(src).startswith("error:"):
            return "", "error", f"是报错文案（{src[6:]}）"
        if not t:
            return "", "", "链里没有字（语音 / 图片 / 合并转发），发送前也没存下"
        return t, src or "chain", ""

    def _consume(self, event):
        """这一轮给它看过的状态算用过了（道歉算说过、没说时间的答应提醒次数 +1、没记上的说过了）：话真发出去了才算，一轮只算一次"""
        shown = event.get_extra(SHOWN_KEY)
        if shown and not event.get_extra(DONE_KEY):
            event.set_extra(DONE_KEY, True)
            self.table.consume(str(event.get_sender_id()), shown, self.now())
            self.holds.consume_backs(shown.get("backs"))
            self.save()

    def _heard(self, event, bot, src):
        """它说出口的一段字 → 规则先筛 → 筛中了后台调一次模型抽它答应了什么（发完、send_message_to_user、流式三条路都走这里）。
        同一个事件里同一段字只抽一次（extra 里记着认过的字）。src：sent / snapshot / chain / alive_sent_text / send_tool / stream。
        （promise-01）不是真人发起的那一轮（别的插件替它主动开口、定时任务、合成事件…发送人是编的 / System）：只认约束
        （它自己说的「我先睡了」），不记到点的事 / 没说时间的答应 / 取消 / 改 / 做完了 —— 不然会被当成它答应了群里最后说话的那个人。
        （promise-05）句尾是「我去睡了 / 先潜了 / 下线了 / 去吃饭了」这一类：马上按规则先记上（_instant，不调模型，真人 / 不是真人的那一轮都认），
        后台照旧抽，抽回来再纠正（x["provisional"] = 那条的编号）。
        → 交给后台抽了没有"""
        bot = str(bot or "").strip()
        if not bot:
            return False
        conv, scene = conv_of(event)
        if not self.here(conv, scene):
            return False
        key = heard_key(bot)
        seen = fk.get_extra(event, HEARD_KEY, None)
        seen = list(seen) if isinstance(seen, list) else []
        if key in seen:
            logger.debug(f"{TAG} {self._where(conv)} 这段字这一轮已经认过了（{src}）：不再抽")
            return False
        fk.set_extra(event, HEARD_KEY, (seen + [key])[-20:])
        now = self.now()
        origin = origin_of(event)
        person = origin in PERSON
        # （复查 13）4.30：这一轮混进了别人的话（追加输入把同一个会话里别人的消息并进来了，最终回复还是从这个人的事件发）——
        # 「好，明早 8 点叫你」「不理你了」分不清是对谁说的：这一轮只认会话级的约束（睡 / 离开 / 潜水 / 少说 / 不发表情包）
        mixed = self._mixed_in(event) if person else 0
        uid = str(event.get_sender_id())
        admin = self._admin(event) if person else False
        user = event.message_str or ""
        ai = person and self.bridge.is_ai(uid)
        tasks = self.tasks_on() and person and not mixed
        # （v0.3.0，统一做法十一.4）面板「这一阵」设了这里先别认答应的事（比如群里在玩角色扮演）：这一轮只认它说自己要去睡 / 少说这类，
        # 到点的事 / 没说时间的答应 / 取消 / 改 / 做完了都不认、也不为它们花钱去认；跟「只在这些群管」谁更严听谁的
        noted = self._noted(conv, scene, now) if tasks else None
        if noted:
            tasks = False
        mine = self.table.mine(uid, conv, admin) if tasks else []
        # （promise-06）他在这个对话里挂着没说时间的答应：它说了「查到了 / 结果是」也筛（看是不是兑现了）
        has_prom = self.promise_on() and any(t.get("kind") == "promise" and str(t.get("who")) == uid for t in mine)
        # 跟别人家的 AI 约的事反正不进表：只筛「我去睡了」这类约束，不为它花抽取的钱
        hit, why = prefilter(bot, user, bool(mine), tasks=tasks and not ai, holds=self.holds.c["enable"], has_prom=has_prom)
        if not person:
            logger.debug(f"{TAG} {self._where(conv)} 这一轮不是真人发起的（{ORIGIN_TEXT.get(origin, origin)}）：只认约束")
        elif mixed:
            logger.info(f"{TAG} {self._where(conv)} 这一轮混进了别人的 {mixed} 条话（4.30 追加输入）：只认它说自己要走 / 少说这类，"
                        "到点的事、答应、不理某人这一轮不记")
        name = event.get_sender_name() or uid
        prov = self._instant(conv, event.unified_msg_origin, scene, bot, now, names=pv.names_of(name), event=event)
        if prov and not hit:  # 先记上的那条总要抽一次来确认 / 纠正（词表是 LEAVE 的子集，正常不会走到这儿）
            hit, why = True, "句尾说了要走（规则先记上了）"
        x = {
            "conv": conv,
            "umo": event.unified_msg_origin,
            "scene": scene,
            "uid": uid,
            "name": name,
            "admin": admin,
            "ai": ai,
            "bot": bot,
            "user": user,
            "now": now,
            "src": src,
            "mine": [{k: t.get(k) for k in ("n", "kind", "due", "what", "repeat", "who", "every", "left", "until")} for t in mine[:12]],
            "future": self._future_list(event),  # 同一个列表：工具那条路后来记的，抽完 apply 时也看得到
            # （promise-01）不是真人发起的那一轮 /（复查 13）混进了别人的话的那一轮 /（v0.3.0）面板设了先别认答应的事：后台只认约束
            "holds_only": not person or bool(mixed) or bool(noted),
            "mixed": int(mixed),
            "provisional": prov["id"] if prov else None,  # （promise-05）规则先记上的那条：抽回来确认 / 撤掉
        }
        if mixed and self.tasks_on() and not ai and prefilter(bot, user, False, tasks=True, holds=False)[0]:
            self.runner.skipped_mixed(x)  # 像是答应了到点的事 / 没说时间的事：这一轮不记（分不清答应谁的），记一条 skip
        if noted and not ai and prefilter(bot, user, False, tasks=True, holds=False)[0]:
            self.runner.skipped_noted(x, self._noted_why(conv, scene, now))  # 像是答应了：这段时间不记、也没去认，记一条 skip
        # （v0.3.0，Mario 定的）模型这一轮用 AstrBot 自带的定时任务（future_task）定成了提醒、「这一轮就不记」开着（默认开）：
        # 这一轮整个交给 AstrBot —— 不记到点的事 / 没说时间的答应，也不调模型认它答应了什么（句尾的「我去睡了」上面已经按规则先记上了，
        # 不用模型）。同一轮里嘴上另外答应的第二件事会漏（升级须知写着）；关掉开关 = 不让：两边都记（跟 v0.2 里关掉一样）
        if x["future"] and self.c("tasks", "yield_to_future_task", True):
            if tasks and not ai and prefilter(bot, user, False, tasks=True, holds=False)[0]:
                self.runner.skipped_future(x)
            else:
                logger.debug(f"{TAG} {self._where(conv)} 这一轮模型用 AstrBot 的定时任务定了提醒：交给 AstrBot，不去认")
            return False
        if not hit:
            if ai and tasks and prefilter(bot, user, False, tasks=True, holds=False)[0]:
                self.runner.skipped_ai(x)  # （promise-13）跟别人家的 AI 答应了到点的事：不去认（不花钱），记一条 skip
            return False
        logger.debug(f"{TAG} {self._where(conv)} 筛中了（{why}，{src}）：{pv.hide(bot, pv.LOG_SAY, self.masker, pv.names_of(name))}")
        self.runner.spawn(self.runner.extract(x))
        return True

    def _instant(self, conv, umo, scene, bot, now, names=(), event=None):
        """（promise-05）它刚说出口的这段字，最后一句是它自己说要走的「我去睡了 / 先潜了 / 下线了 / 去吃饭了」这一类
        （core/extract.strong_leave_say：只认句尾、它自己、不带引号、不是问句）→ 马上按规则记一条「人不在」（provisional，不调模型），
        入口闸门 / 等待钩子 / 发送前复查马上就按它算；后台照旧去抽，抽回来再纠正（runner.extract / apply）。
        hold.instant 关着 / 约束关着 / 这一种没开 → None（照老样子等抽取）。event：在它上面记个号（这一轮它自己的话发送前不拦）"""
        if not self.holds.c.get("instant", True) or not self.holds.c.get("enable", True):
            return None
        hit = strong_leave_say(bot)
        if not hit:
            return None
        kind, mins, say = hit
        if not self.holds.kind_on(kind):
            return None
        rec, _ = self.holds.declare(conv, umo, scene, kind, say, mins, now=now, provisional=True, names=names)
        if rec is None:
            return None
        if event is not None:
            fk.set_extra(event, INSTANT_KEY, rec["id"])
        self.add_event("hold", f"{self._where(conv)} 机器人说「{pv.hide(rec['say'], 24, self.masker, names)}」→ {rec['plan']}", now)
        self.save()
        return rec

    def _note_streaming(self, conv):
        """「流式输出开着」：每个对话每天一行（按插件的时区换天）"""
        d = day(self.now(), self.tz)
        if self._stream_logged.get(conv) == d:
            return
        self._stream_logged[conv] = d
        if len(self._stream_logged) > 500:
            self._stream_logged = {k: v for k, v in self._stream_logged.items() if v == d}
        logger.info(f"{TAG} {self._where(conv)} 流式输出开着：发送前复查这一轮做不了，承诺从模型原文里认")

    # ───────── 工具（send_message_to_user / future_task）─────────
    def _tool_sent(self, event, tool_args, tool_result):
        """send_message_to_user 发到当前这个对话、发成了 → 发的字照样认（最终回复跟它一样时，两版都不触发发完那一步）。
        发到别的对话的不管；AstrBot 自己唤醒的那一轮（定时任务到点之类）不管"""
        conv, scene = conv_of(event)
        if not self.here(conv, scene):
            return
        where = self._where(conv)
        if not tool_ok(tool_result):
            logger.debug(f"{TAG} {where} send_message_to_user 没发成：不认")
            return
        if fk.send_tool_target(event, tool_args) != fk.umo_of(event):
            logger.debug(f"{TAG} {where} send_message_to_user 发到别的对话：不管")
            return
        origin = fk.event_origin(event)
        if origin in WAKE_ORIGINS:
            logger.debug(f"{TAG} {where} send_message_to_user 是 AstrBot 自己唤醒的那一轮发的（{origin}）：不认")
            return
        text = " ".join(fk.send_tool_texts(tool_args)).strip()
        if not text:
            return
        self._consume(event)
        self._heard(event, text, "send_tool")

    def _future_list(self, event):
        """这一轮 future_task 定了什么：事件 extra 里的一个列表（没有就建一个放上去；_heard 交给后台的是同一个列表）"""
        lst = fk.get_extra(event, FUTURE_KEY, None)
        if not isinstance(lst, list):
            lst = []
            fk.set_extra(event, FUTURE_KEY, lst)
        return lst

    def _tool_future(self, event, tool_args, tool_result):
        """future_task 定成了（create / edit，结果不以 error: 开头）→ 在事件上记一笔：这一轮交给 AstrBot（v0.3.0，「这一轮就不记」开着时）。
        不调模型、不改它的任务；不再算它定的是几点（以前只让时间对得上的那一件）"""
        args = tool_args if isinstance(tool_args, dict) else {}
        action = str(args.get("action") or "").strip().lower()
        if action not in ("create", "edit"):
            return
        conv, _ = conv_of(event)
        where = self._where(conv)
        if not tool_ok(tool_result):
            logger.debug(f"{TAG} {where} future_task 没定成（结果是报错）：这一轮照常认")
            return
        self._future_list(event).append({"action": action})
        logger.debug(f"{TAG} {where} 模型这一轮用 AstrBot 自带的定时任务定了一件（{action}）：这一轮交给 AstrBot")

    # ───────── 给兄弟插件用的接口（promise-C3，统一做法一.6）─────────
    # 都是同步方法、不调模型、不抛异常（出错一律返回 None）：context.get_registered_star("astrbot_plugin_fatfish_promise").star_cls.方法(...)；
    # fishkit 的 family_may_speak 会来问 fishkit_status / away，family_heard 会来报 fishkit_heard。umo 照 conv_of 的口径换成对话：
    # 群（含开了会话隔离的「QQ号_群号」）→ 平台:GroupMessage:群号（「我去睡了」说的是整个群）；私聊 → 平台:FriendMessage:QQ号
    @staticmethod
    def _umo_conv(umo):
        """umo → (对话, "group" / "private")；看不懂 → (None, "")"""
        p = fk.parse_umo(umo)
        if not p["platform_id"]:
            return None, ""
        if p["type"] == "group" and p["group_id"]:
            return f"{p['platform_id']}:GroupMessage:{p['group_id']}", "group"
        if p["type"] == "private" and p["user_id"]:
            return f"{p['platform_id']}:FriendMessage:{p['user_id']}", "private"
        return None, ""

    def away(self, umo):
        """这个对话里它这会儿在不在：正在生效的「人不在」约束（它说了去睡 / 离开 / 潜水、还没到点）→
        {"kind": sleep / away / lurk, "name": 睡觉 / 离开 / 潜水, "say": 它说的那句（截到 30 字、长数字打掉）, "until": 到几点（时间戳）,
         "text": 一句人话}；不在约束里 / 默认档被叫醒后正临时醒着 / 插件或约束关着 / 不归它管的群 → None。出错 → None"""
        try:
            conv, scene = self._umo_conv(umo)
            if not conv or not self.on() or not self.here(conv, scene):
                return None
            r = self.holds.gone(conv, self.now())
            if not r:
                return None
            until, say, name = float(r.get("until") or 0), fk.clip(r.get("say"), 30), KINDS[r["kind"]][0]
            return {"kind": r["kind"], "name": name, "say": say, "until": until,
                    "text": f"它在这里说过「{say}」：{name}到 {fmt(until, self.tz, '%H:%M')}"}
        except Exception as e:  # noqa: BLE001
            logger.debug(fk.clip(f"{TAG} away 出错（当它在）：{e!r}", 200))
            return None

    def fishkit_status(self, umo):
        """鱼力max 统一接口（fishkit.family_may_speak 主动开口之前来问）：它说过去睡 / 离开 / 潜水、还没到点 →
        {"may_speak": False, "why": "它说过去睡了（到 08:05）"}；没有 → None（让别人自己看着办）。出错 → None"""
        try:
            a = self.away(umo)
            if not a:
                return None
            return {"may_speak": False, "why": f"它说过{VERB.get(a['kind'], '走开了')}（到 {fmt(a['until'], self.tz, '%H:%M')}）"}
        except Exception as e:  # noqa: BLE001
            logger.debug(fk.clip(f"{TAG} fishkit_status 出错（当没有）：{e!r}", 200))
            return None

    def heard(self, umo, text):
        """兄弟插件绕开发送流程、替它发出去的一句（活人感的收尾、掉线补回的补发……用 context.send_message 直发的）：
        跟它自己说出口的话走同一套 —— 句尾的「我去睡了」马上记上、规则筛中了后台抽一次（算抽取的名额）。
        只认约束（睡 / 离开 / 潜水 / 少说 / 不发表情包）：不记到点的事和没说时间的答应（没有对方），也不记「不理某人」。
        同一个对话同一句 60 秒里只认一次。→ 认了没有（True / False）；出错 → None"""
        try:
            return self._sibling_heard(umo, text)
        except Exception as e:  # noqa: BLE001
            logger.debug(fk.clip(f"{TAG} heard 出错（这句不记）：{e!r}", 200))
            return None

    def fishkit_heard(self, umo, text, by="", kind=""):
        """鱼力max 统一接口（fishkit.family_heard 来报）：同 heard（by：哪个插件报的，kind：它是什么样的一句 —— 都只是参考，不影响认法）"""
        return self.heard(umo, text)

    def _sibling_heard(self, umo, text):
        bot = str(text or "").strip()
        if not bot or not self.on():
            return False
        conv, scene = self._umo_conv(umo)
        if not conv or not self.here(conv, scene):
            return False
        if fk.core_error_head(bot):  # AstrBot 的报错文案不是它说的话
            return False
        now = self.now()
        key = (conv, heard_key(bot))
        if now - self._sib_heard.get(key, -1e18) < SIB_HEARD_GAP:
            return False
        prov = self._instant(conv, str(umo), scene, bot, now)
        hit, why = prefilter(bot, "", False, tasks=False, holds=self.holds.c["enable"])
        if prov and not hit:
            hit, why = True, "句尾说了要走（规则先记上了）"
        self._sib_heard[key] = now  # 认完了才记「认过」（中途出错的，兄弟插件再报一次还认）
        if len(self._sib_heard) > 300:
            self._sib_heard = {k: v for k, v in self._sib_heard.items() if now - v < SIB_HEARD_GAP}
        if not hit:
            return bool(prov)
        logger.debug(f"{TAG} {self._where(conv)} 兄弟插件替它发的一句筛中了（{why}）：{pv.hide(bot, pv.LOG_SAY, self.masker)}")
        self.runner.spawn(self.runner.extract({
            "conv": conv, "umo": str(umo), "scene": scene, "uid": "", "name": "", "admin": False, "ai": False, "bot": bot, "user": "",
            "now": now, "src": "sibling", "mine": [], "future": [], "holds_only": True, "provisional": prov["id"] if prov else None,
        }))
        return True

    # ───────── 指令 ─────────
    @filter.command(CMD)
    async def cmd(self, event: AstrMessageEvent, op: str = "", arg: str = "", more: str = ""):
        """看机器人答应你、还没做的事；取消一件发「/说到做到 取消 <编号>」，群主、群管理员还能看全部、叫醒、体检。"""
        # 子指令：取消 <编号>；管理员（群主 / 群管只管本群）：全部 | 叫醒 | 体检；
        # AstrBot 管理员在私聊里：试 <编号>（预览提醒那句，再发一次带「确认」才叫模型）
        try:
            op = str(op or "").strip()
            if op.lower() in TRY_OPS:
                text = await self.cmd_try(event, str(arg or "").strip(), str(more or "").strip())
            elif op.lower() in DOCTOR_OPS:
                text = await self.cmd_doctor(event)
            else:
                head = "" if op else await self._doctor_head(event)  # 第一行的体检汇总：只给有权看体检的人
                text = self.cmd_text(event, op, str(arg or "").strip(), head=head)
        except Exception as e:
            logger.warning(fk.clip(f"{TAG} 指令出错：{e!r}", 300))
            text = "出错了，没看成（日志里有原因）。"
        if text:
            yield event.plain_result(text)
        else:
            self._say_nothing(event)

    def _say_nothing(self, event):
        """这条指令什么都不回（不归它管的地方、不是 AstrBot 管理员发的）：也别让 AstrBot 拿「/说到做到」去叫默认的模型回话。
        只是不叫默认模型（should_call_llm(True) 的意思是「禁止默认模型请求」），不停事件：别的插件照样看得到这条"""
        release_angel(self.context, event, "说到做到：不归它管的地方")
        fn = getattr(event, "should_call_llm", None)
        if callable(fn):
            try:
                fn(True)
            except Exception:
                pass

    def _cmd_scope(self, event):
        """指令先看这儿归不归它管 → (对话, 群 / 私聊, 是不是 AstrBot 管理员, 要直接回的字 / None = 接着往下)。
        （promise-23①）不在「只在这些群管」里的群 / 关了私聊：不列任何东西（AstrBot 管理员回一句为什么，别人 "" = 什么都不回）"""
        conv, scene = conv_of(event)
        admin = self._admin(event)
        if not self.here(conv, scene):
            if not admin:
                return conv, scene, admin, ""
            # （排查表 16 / 17）写清是哪一项、在哪（fishkit 的位置表）
            if scene == "group":
                return conv, scene, admin, f"这里不归说到做到管（「只在这些群管」里没有这个群；要管就加进去：{self._W('plugin:basic.groups')}）。"
            return conv, scene, admin, f"这里不归说到做到管（「私聊里也管」关着：{self._W('plugin:basic.private')}）。"
        if not self.on():
            # （排查表 14）写项名和在哪（这一项在高级项里：先打开那一组的「显示高级项」）
            return conv, scene, admin, (f"说到做到关着（「开启 鱼力max · 说到做到」没开）：什么都不做。"
                                        f"要打开请 AstrBot 管理员在 WebUI 里改：{self._W('plugin:basic.enabled')}。")
        return conv, scene, admin, None

    def cmd_text(self, event, op, arg, head=""):
        """回话在 core/cmd.py（单测测得到）：群里只列这个群的、名字打码、不带 QQ 号；跨对话的只在私聊里给 AstrBot 管理员看（也打码）。
        （第 8 批）看自己的那一页：多一行「最近没记上的」（只列他自己在这个对话里的，promise-13）；head = 第一行的体检汇总
        （cmd 里只给有权看体检的人算好传进来；给了才加）。→ 要回的字；"" = 什么都不回（不归它管的地方，不是 AstrBot 管理员）"""
        conv, scene, admin, early = self._cmd_scope(event)
        if early is not None:
            return early
        uid = str(event.get_sender_id())
        now = self.now()
        text, ev = cmdtext.run(
            op,
            arg,
            table=self.table,
            holds=self.holds,
            conv=conv,
            uid=uid,
            name=event.get_sender_name() or uid,
            admin=admin,
            now=now,
            tz=self.tz,
            label=self.tz_label,
            mask=self.masker,
            group_admin=self._group_role(event) if scene == "group" else "",
            rejects=None if op else self._my_rejects(uid, conv, now),
        )
        if ev:
            self.add_event("cmd", ev, now)
            self.save(force=True)
        if not op and text:
            # （v0.3.0，统一做法十一.6）看状态的那一页：第一行（体检汇总）下面写现在这里的临时设置（面板「这一阵」设的）
            why = self._noted_why(conv, scene, now)
            if why:
                text = f"临时：{why}，这段时间它答应的不记（到点自己恢复）\n{text}"
        if head and not op and text:
            text = f"{head}\n{text}"
        return text

    def _my_rejects(self, uid, conv, now):
        """（promise-13）「/说到做到」给本人多一行「最近没记上的」：只挑他自己在这个对话里的（事件上打码的人键 uk、对话键 ck 都对上），
        最近 3 天、最多 3 条 → [{t, say（机器人那句的前 20 个字，打过码）, why（原因，一句人话）}]。出错 → []（老样子）"""
        try:
            uk, ckey = self.masker.key("u", uid), self.masker.key("c", conv)
            out = []
            for ev in self.store.data.get("events") or []:
                if not isinstance(ev, dict) or ev.get("kind") not in REJECT_KINDS or ev.get("uk") != uk or ev.get("ck") != ckey:
                    continue
                t = float(ev.get("t") or 0)
                if 0 <= now - t <= MY_REJECTS_SEC:
                    out.append({"t": t, "say": str(ev.get("say") or ""), "why": chk.reason_label(ev.get("kind"), ev.get("cat"))})
            return out[-MY_REJECTS:]
        except Exception as e:  # noqa: BLE001
            logger.debug(fk.clip(f"{TAG} 挑「最近没记上的」出错（这一行不加）：{e!r}", 200))
            return []

    async def cmd_try(self, event, arg, more=""):
        """（promise-C7）「/说到做到 试 <编号>」：AstrBot 管理员在私聊里预览一件到点的事那句会怎么写 —— 不发、不改、不记。
        要花钱（统一做法三.1）：先回「要叫一次模型（今天还能预览 N 次）」，再发一次带「确认」才叫模型（算进当天名额）；
        结果回在这条私聊里（打码：在哪 / 给谁写成编号、那句里他的名字只留第一个字）。群里发：叫他私聊发；不是 AstrBot 管理员：不给用"""
        conv, scene, admin, early = self._cmd_scope(event)
        if early is not None:
            return early
        if not admin:
            return "预览提醒时说的那句话只给 AstrBot 管理员（私聊里发）。"
        if scene == "group":
            return f"预览提醒时说的那句话请私聊我发：/{CMD} 试 <编号>（结果只回在私聊里）。"
        if not self.tasks_on():
            return f"到点的事关着（「开启到点的事」：{self._W('plugin:tasks.enable')}）：没有要预览的。"
        n = ref_num(arg)
        t = self.table.find(n) if n is not None else None
        if t is None or t.get("kind", "task") != "task" or t.get("status") not in LIVE:
            return f"没找到还没做的到点的事 #{arg or '?'}（用法：/{CMD} 试 <编号>，编号看 /{CMD} 全部 或者面板）"
        now = self.now()
        if str(more or "").strip().lower() not in CONFIRM_WORDS:
            left = self.runner.preview_left(now)
            if not left:
                return f"今天预览的次数用完了（每天最多 {PREVIEW_DAILY} 次，也算进提醒那句的每日上限），明天再试。"
            return (f"预览 #{t['n']}：要叫一次模型写提醒时说的那句话（不发、不改、不记；今天还能预览 {left} 次）。"
                    f"确认请发：/{CMD} 试 {t['n']} 确认")
        res = await self.runner.preview(t)
        if res.get("busy"):
            return f"#{t['n']} {res.get('why')}。"
        self._audit("preview", t, "预览了提醒那句（不发）" + ("" if res.get("ok") else f"：没写（{res.get('why')}）"), self.now(),
                    by=f"管理员「{self._who(event)}」在私聊里用指令")
        self.save()
        return cmdtext.preview_text(res, t, self.now(), self.tz, self.masker, left=self.runner.preview_left(self.now()))

    def _audit(self, op, t, did, now, by="面板里"):
        """（统一做法四.6）面板 / 管理员指令动了一件：「最近发生的」记一条打码的审计 ——「#3（群#xxxx「阿*」的）面板里推迟了 10 分钟 → …」：
        在哪（群# / 私聊（人#）编号）、给谁（名字只留第一个字）、谁（面板 = AstrBot 管理员；指令写打码的名字）、做了什么。
        带 audit / op 标记和对话键 ck（纯字母）。面板开着「显示完整号码」也一样：原号只在当次的接口返回里，不进日志和事件"""
        where = self._where(t.get("conv"))
        who = pv.who(t.get("who_name"), t.get("who"), self.masker)
        self.add_event(op, f"#{t['n']}（{where}「{who}」的）{by}{did}", now, audit=True, op=op, ck=self.masker.key("c", t.get("conv")))

    # ───────── 体检（第 8 批，统一做法三：只读 —— 不调模型、不改设置、不连外网）─────────
    def _doctor_scope(self, event, conv, scene):
        """谁能看体检、看哪些 → (能不能看, scope)。只认 AstrBot 给的管理员和 QQ 给的群身份（改群名片冒充没用）：
        AstrBot 管理员哪里都能看 —— 私聊里看全部（scope None），群里只给全局的 + 本群的；
        群主 / 群管理员只在本群（全局的 + 本群的；关了「群主 / 群管理员能在本群管事」就不算）；别人 → (False, "")"""
        here = f"group:{self._where(conv)}"
        if self._admin(event):
            return True, (None if scene == "private" else here)
        if scene == "group" and self._group_role(event):
            return True, here
        return False, ""

    async def cmd_doctor(self, event):
        """「/说到做到 体检」：只读。不归它管的地方，除了 AstrBot 管理员谁发都不回（promise-23①）；同一个群 30 秒只回一次
        （回过「体检只给…」的也算，免得刷屏）；结果缓存 60 秒、打码；AstrBot 管理员在不归它管的群里发 → 多一条「这里不归说到做到管」"""
        conv, scene = conv_of(event)
        admin = self._admin(event)
        managed = self.here(conv, scene)
        if not admin and not managed:
            return ""
        ok, scope = self._doctor_scope(event, conv, scene)
        now = self.now()
        if scene == "group":
            key = (conv, "ok" if ok else "deny")
            last = self._doc_said.get(key)
            if last is not None and 0 <= now - last < DOCTOR_GAP:
                return ""
            self._doc_said[key] = now
            if len(self._doc_said) > 500:
                self._doc_said = {k: v for k, v in self._doc_said.items() if 0 <= now - v < DOCTOR_GAP}
        if not ok:  # 私聊里没有群身份：多半是部署的人在试（管理员 ID 还是默认的 astrbot），告诉他怎么才能看；群里的普通人照旧只回那一句
            return DOCTOR_DENY + ("\n" + DOCTOR_HOWTO if scene == "private" else "")
        res = await self.doctor()
        extra = []
        if scene == "group" and not managed:
            extra.append(chk.here_item(self._where(conv), "配置「只在这些群管」里没有这个群", self._schema))
        # 十.1 的聊天格式（fishkit.check_chat）：要处理 / 建议照列（群里最多 6 条、私聊里 AstrBot 管理员看 20 条）；
        # （v0.3.0，十一.2）再列最要紧的 2 条提示（「新手先做」的在前），最后一行写面板在哪、要改请 AstrBot 管理员在 WebUI 里改
        items = chk.visible(res, scope, extra)
        return fk.scrub_digits(fk.check_chat(dict(res, items=items), limit=fk.CHECK_CHAT_MAX if scene == "group" else DOCTOR_PRIVATE_MAX,
                                             panel=self._web_ok, tips=2, panel_at=PANEL_AT))

    async def _doctor_head(self, event):
        """「/说到做到」第一行的体检汇总：只给有权看体检的人（AstrBot 管理员、本群的群主 / 群管理员）；普通人看自己的事时不加，免得打扰。
        不归它管的地方 / 总开关关着 → 不加（那时回的是一句说明）。出错 → 不加"""
        try:
            conv, scene = conv_of(event)
            if not self.on() or not self.here(conv, scene):
                return ""
            ok, scope = self._doctor_scope(event, conv, scene)
            if not ok:
                return ""
            items = chk.visible(await self.doctor(), scope)
            return fk.check_status_line(fk.check_counts(items), f"/{CMD} 体检")
        except Exception as e:  # noqa: BLE001
            logger.debug(fk.clip(f"{TAG} 体检汇总出错（这一行不加）：{e!r}", 200))
            return ""

    async def doctor(self, force=False):
        """体检结果（统一做法三.2 的结构；items 里的字都是打过码的）：缓存 DOCTOR_CACHE 秒，指令、面板、第一行汇总共用；force = 重新查"""
        now = self.now()
        if not force and isinstance(self._doc, dict) and 0 <= now - self._doc_at < DOCTOR_CACHE:
            return self._doc
        res = chk.run_all(await self._doctor_inputs(now))
        self._doc, self._doc_at = res, now
        return res

    def _doctor_brief(self):
        """state 里顺带的上次体检汇总：{error, warn, info, ok, skip, at, headline}（面板外壳的状态块读 doctor 接口；这份给别的地方看）；
        还没查过 → None（不在这儿重查）"""
        r = self._doc
        if not isinstance(r, dict):
            return None
        items = [x for x in r.get("items") or [] if isinstance(x, dict)]
        c = fk.check_counts(items)
        return dict(c, at=r.get("at"), headline=fk.scrub_digits(fk.check_headline(c, items)))

    @staticmethod
    def _load_schema():
        """_conf_schema.json（体检写「去哪改」要它的中文名、算哪些是高级项）；读不了 → {}（那几项只写键名）"""
        try:
            d = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except Exception:  # noqa: BLE001
            return {}

    def _conf_view(self):
        """本插件现在的配置（{分组: {键: 值}}，没填的用配置说明里的默认值）：体检规则读它"""
        out = {}
        for g, spec in (self._schema or {}).items():
            if isinstance(spec, dict) and spec.get("type") == "object":
                out[g] = {k: self.c(g, k, s.get("default")) for k, s in (spec.get("items") or {}).items()
                          if k != "show_advanced" and isinstance(s, dict)}
        return out

    def _astr_profiles(self):
        """AstrBot 的每一份配置文件 → [(名字, 配置)]（默认那份在前；名字截短、长数字打掉）；拿不到就只看默认配置"""
        out = []
        try:
            acm = getattr(self.context, "astrbot_config_mgr", None)
            confs = dict(getattr(acm, "confs", None) or {})
            names = {}
            try:
                for info in acm.get_conf_list():
                    names[str(info.get("id"))] = str(info.get("name") or "")
            except Exception:  # noqa: BLE001  拿不到名字就用 id 的前几位
                pass
            for cid, conf in sorted(confs.items(), key=lambda kv: kv[0] != "default"):
                if hasattr(conf, "get"):
                    nm = "默认" if cid == "default" else (names.get(cid) or str(cid)[:8])
                    out.append((fk.scrub_digits(fk.clip(nm, 12)), conf))
        except Exception:  # noqa: BLE001
            out = []
        if not out:
            try:
                cfg = self.context.get_config()
                out = [("默认", cfg)] if hasattr(cfg, "get") else []
            except Exception:  # noqa: BLE001
                out = []
        return out

    def _doctor_platforms(self):
        """平台 → ([{name, id, connected}], AstrBot 还在启动)；拿不到 → (None, False)。
        AstrBot 启动时先加载插件、后加载平台（两版 core_lifecycle.py：plugin_manager.reload 在 platform_manager.initialize 前面）：
        平台列表还是空的 = 还在启动。connected：aiocqhttp 的反向 WS 连着没有（bridge.connected 同一个看法；看不出 → None）"""
        try:
            insts = getattr(getattr(self.context, "platform_manager", None), "platform_insts", None)
        except Exception:  # noqa: BLE001
            insts = None
        if not isinstance(insts, list):
            return None, False
        out = []
        for inst in insts:
            try:
                meta = inst.meta()
                name, pid = str(getattr(meta, "name", "") or ""), str(getattr(meta, "id", "") or "")
            except Exception:  # noqa: BLE001
                continue
            cl = getattr(getattr(inst, "bot", None), "_wsr_api_clients", None)
            out.append({"name": name, "id": fk.scrub_digits(fk.clip(pid, 40)), "connected": bool(cl) if isinstance(cl, dict) else None})
        return out, not insts

    @staticmethod
    def _model_of(prov):
        try:
            m = prov.get_model()
        except Exception:  # noqa: BLE001
            m = ""
        if not m:
            cfg = getattr(prov, "provider_config", None)
            m = cfg.get("model", "") if hasattr(cfg, "get") else ""
        return fk.scrub_digits(fk.clip(str(m or ""), 48))

    async def _doctor_models(self, booting):
        """抽取 / 到点那句用的模型：填了的在不在（fishkit.provider_exists）、模型名（看像不像思考模型）；对话模型（留空时用的）；
        一共几个模型。还在启动（模型还没加载）→ 只给填了什么"""
        ctx = self.context

        def one(pid):
            pid = str(pid or "").strip()
            d = {"configured": fk.scrub_digits(pid), "id": fk.scrub_digits(pid), "model": "", "exists": None}
            if pid and not booting:
                d["exists"] = bool(fk.provider_exists(ctx, pid))
                if d["exists"]:
                    try:
                        d["model"] = self._model_of(ctx.get_provider_by_id(pid))
                    except Exception:  # noqa: BLE001
                        pass
            return d

        out = {"extract": one(self.c("extract", "provider_id", "")), "speak": one(self.c("tasks", "speak_provider_id", "")),
               "chat": None, "count": None}
        if booting:
            return out
        try:
            out["count"] = len(ctx.get_all_providers() or [])
        except Exception:  # noqa: BLE001
            out["count"] = None
        fn = getattr(ctx, "get_using_provider_async", None)  # 同步的 get_using_provider 两版都标了废弃：只用异步的
        if callable(fn):
            try:
                prov = await fn()
                if prov is not None:
                    out["chat"] = {"id": fk.scrub_digits(fk.clip(str(prov.meta().id), 40)), "model": self._model_of(prov)}
            except Exception:  # noqa: BLE001
                out["chat"] = None
        return out

    def _doctor_tz(self, now):
        """时区：用的哪个、从哪来（本插件填的 / 跟 AstrBot / 都没配）、认没认出来；AstrBot 那边的时区（比偏移，看两边对不对得上）"""
        name = str(self._tz_name or "")
        ok = make_tz(name)[2] if name else True

        def off(tz):
            try:
                return int(dt(now, tz).utcoffset().total_seconds() // 60)
            except Exception:  # noqa: BLE001
                return None

        d = {"name": name, "label": self.tz_label, "from": self._tz_from, "ok": ok, "offset": off(self.tz),
             "server_offset": off(make_tz("")[0])}  # （复查 5）服务器自己的偏移：留空以前跟它、现在跟 AstrBot，两边差多少
        try:
            astr = str(fk.astrbot_tz_name(self.context) or "").strip()
        except Exception:  # noqa: BLE001
            astr = ""
        if astr:
            atz, alabel, aok = make_tz(astr)
            d.update(astrbot_name=astr, astrbot_label=alabel, astrbot_offset=off(atz) if aok else None)
        return d

    @staticmethod
    def _has_cron_events():
        """（复查 16）AstrBot 有没有 astrbot.core.cron.events（4.29.4 有，4.30 删了）→ True / False；看不出 → None。
        Conversa 这类插件靠它自己跑一轮（我们在「回话请求」那一步挡）；没有它就退回自己叫模型、直接发（我们挡不到）"""
        try:
            import importlib.util

            if importlib.util.find_spec("astrbot.core") is None:
                return None
            return importlib.util.find_spec("astrbot.core.cron.events") is not None
        except Exception:  # noqa: BLE001
            return None

    def _doctor_yields(self):
        """同类插件表里别人家的插件：装了并启用的（fishkit.find_installed，按 needles）→ [{id, names}]"""
        out = []
        for e in yd.plugins():
            try:
                names = fk.find_installed(self.context, e["needles"])
            except Exception:  # noqa: BLE001
                names = []
            if names:
                out.append({"id": e["id"], "names": [fk.scrub_digits(fk.clip(n, 40)) for n in names]})
        return out

    def _doctor_tasks(self, now):
        c = self.table.counts(now)
        dues = [float(t["due"]) for t in self.table.pending("task") if t.get("due")]
        return {"on": self.tasks_on(), "pending": c["pending"], "paused": c["paused"], "promises": c["promises"], "missed": c["missed"],
                "next_due": min(dues) if dues else None}

    async def _doctor_sessions(self):
        """到点的事所在的会话（按到点先后，最多 DOCTOR_SESSIONS 个）：本插件在这个会话里还能不能说话、能不能叫模型写（bridge.session_ok：
        4.30 读会话覆盖 disabled_plugins / platform_settings.id_blacklist / provider_settings.enable，4.29.4 读会话管理；读不到当能）"""
        seen, out = set(), []
        for t in sorted(self.table.pending("task"), key=lambda x: float(x.get("due") or 0)):
            umo = str(t.get("umo") or t.get("conv") or "")
            if not umo or umo in seen:
                continue
            seen.add(umo)
            if len(out) >= DOCTOR_SESSIONS:
                break
            ok_send, why, _ = await self.bridge.session_ok(umo)
            ok_llm, why2 = True, ""
            if ok_send:
                ok_llm, why2, _ = await self.bridge.session_ok(umo, need_llm=True)
            out.append({"where": self._where(t.get("conv")), "scene": "group" if is_group(t.get("conv")) else "private",
                        "ok_send": bool(ok_send), "ok_llm": bool(ok_llm), "why": fk.clip(why or why2, 40)})
        return out

    async def _doctor_inputs(self, now):
        """体检的输入（core/checkup.py 的 run_all 吃它）：每一样单独兜着，拿不到给 None —— 那一项变「查不了」，别的照查。
        这里只读：不调模型、不发消息、不改设置（会话开关读的是缓存 / 数据库，平台只看连没连着）"""
        ctx = self.context

        def safe(fn, default=None):
            try:
                return fn()
            except Exception:  # noqa: BLE001
                return default

        inp = {"plugin": PLUGIN_NAME, "name": DISPLAY_NAME, "version": VERSION, "now": now, "tz": self.tz, "schema": self._schema,
               "astrbot": safe(fk.astrbot_version, ""), "conf": safe(self._conf_view, {}), "textpart": TextPart is not None,
               "web": self._web_ok}
        if not self._caps:
            self._caps = safe(lambda: fk.host_caps(ctx), {}) or None
        inp["caps"] = dict(self._caps or {})
        inp["platforms"], inp["booting"] = safe(self._doctor_platforms, (None, False))
        inp["profiles"] = safe(self._astr_profiles, [])
        try:
            inp["models"] = await self._doctor_models(inp["booting"])
        except Exception:  # noqa: BLE001
            inp["models"] = None
        inp["spend"] = safe(lambda: self.spend_view(now))
        inp["store"] = safe(self.store.health)
        inp["tzinfo"] = safe(lambda: self._doctor_tz(now))
        inp["yields"] = safe(self._doctor_yields, [])
        inp["host"] = {"cron_events": safe(self._has_cron_events)}  # （复查 16）4.29.4 有、4.30 没有：Conversa 走哪一路
        inp["family"] = safe(lambda: {e["id"]: self.bridge.peer(e["star"]) is not None for e in yd.family()})
        inp["events"] = safe(lambda: [{"t": e.get("t"), "kind": e.get("kind"), "cat": e.get("cat") or ""}
                                      for e in (self.store.data.get("events") or [])
                                      if isinstance(e, dict) and e.get("kind") in REJECT_KINDS][-20:], [])
        inp["tasks"] = safe(lambda: self._doctor_tasks(now))
        # （v0.3.0，十一.4）「这一阵」的临时设置：有就出一条提示（全新安装没有）
        inp["temp"] = safe(lambda: {"n": self._temp_view(now)["n"], "text": self._temp_text(now)})
        inp["send_fail"] = safe(lambda: self.circuit.fails(1, now), {})
        inp["risk"] = safe(lambda: self.circuit.view(now), [])
        inp["speak_last"] = safe(self.speak_last)
        try:
            inp["sessions"] = await self._doctor_sessions()
        except Exception:  # noqa: BLE001
            inp["sessions"] = None
        return inp

    def _log_doctor(self, res, why="开机"):
        """开机那几遍：只把要处理 / 建议写进日志（一条一行，按警告级；提示不写成警告）+ 一行汇总（fishkit.check_log）；
        上一遍已经写过的同一条不再写（开机跟平台加载后两遍）"""
        lines = fk.check_log(res, cmd=f"/{CMD} 体检", why=why)
        seen = set()
        for text in lines[:-1]:
            seen.add(text)
            if text not in self._doc_logged:
                logger.warning(fk.clip(f"{TAG} {text}", 600))
        if lines:
            logger.info(fk.clip(f"{TAG} {lines[-1]}", 600))
        self._doc_logged = seen

    async def _boot_check(self, why="开机"):
        """跑一遍体检（重新查），只把问题写日志；整个兜着（体检出错不影响插件）"""
        try:
            self._log_doctor(await self.doctor(force=True), why)
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 体检出错（不影响使用）：{e!r}", 300))

    async def _boot_check_later(self, delay):
        await asyncio.sleep(max(0.0, float(delay)))
        self._caps = None  # 平台、模型都加载好了：能力再探一次
        await self._boot_check("平台加载完")

    def _schedule_boot_check(self, delay):
        """过 delay 秒再体检一遍（后台跑；排着的那一次没跑就换成这一次 —— 连着来好几次只跑最后那一次）"""
        if self._boot_task is not None and not self._boot_task.done():
            self._boot_task.cancel()
        self._boot_task = self.runner.spawn(self._boot_check_later(delay))

    @filter.on_platform_loaded()
    async def on_platform_loaded(self):
        """QQ 平台加载好以后再做一次体检，只把要处理的事写进日志。"""
        # （第 8 批）平台加载好了（AstrBot 启动时平台比插件晚加载，每个配了的平台来一次）：等 boot_delay 秒（让 NapCat 连上来）
        # 再体检一遍，只把要处理 / 建议写日志（跟开机那一遍重复的不再写）。只读
        try:
            self._schedule_boot_check(self.boot_delay)
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 平台加载后的体检没排上（不影响使用）：{e!r}", 300))

    # ───────── 面板（AstrBot WebUI → 插件 → 打开页面）─────────
    def _register_web(self):
        try:
            import importlib.util

            if importlib.util.find_spec("astrbot.api.web") is None:  # 4.29 以后才有：老版本就不开面板
                return
        except Exception:
            return
        self.context.register_web_api(f"/{PLUGIN_NAME}/state", self.web_state, ["GET"], "说到做到：状态")
        self.context.register_web_api(f"/{PLUGIN_NAME}/action", self.web_action, ["POST"],
                                      "说到做到：取消 / 标做完 / 叫醒 / 改时间 / 推迟 / 暂停 / 恢复 / 预览提醒那句 / 解除风控暂停 / "
                                      "改白名单里的配置 / 这一阵（设、撤销）")
        # （第 8 批）体检（只读；?refresh=1 =「重新检查」）：页面第 9 批画
        self.context.register_web_api(f"/{PLUGIN_NAME}/doctor", self.web_doctor, ["GET"], "说到做到：体检（只读）")
        # （第 9 批）花费页（只读、只有数）
        self.context.register_web_api(f"/{PLUGIN_NAME}/spend", self.web_spend, ["GET"], "说到做到：花费（只读）")
        self._web_ok = True

    def _astrbot_version(self):
        """顶栏的 AstrBot 版本（统一做法四.7；fishkit.astrbot_version 读 astrbot.__version__，这次运行里不会变：读一次记住）"""
        v = getattr(self, "_astr_ver", None)
        if v is None:
            try:
                v = str(fk.astrbot_version() or "")
            except Exception:  # noqa: BLE001
                v = ""
            self._astr_ver = v
        return v

    # ───────── 去哪改、面板改配置、「这一阵」（v0.3.0，统一做法十一）─────────
    def _W(self, ref):
        """ref → 这一版 AstrBot 上去哪改那一句（日志、指令回复、面板用；fishkit 1.3.0 的位置表，WebUI 上真有的叫法）。出错 → ''"""
        try:
            schema = getattr(self, "_schema", None)
            if schema is None:
                schema = self._load_schema()
            return fk.where_text(ref, schema=schema, plugin=PLUGIN_NAME, name=DISPLAY_NAME, astrbot=self._astrbot_version())
        except Exception:  # noqa: BLE001
            return ""

    def _confedit(self):
        """面板改本插件配置（fishkit ConfEdit：只认 CONF_PANEL 里的键，按 schema 校验，save_config 不重载插件，记下面板改过的 ——
        被开着的配置弹窗盖回去时 overridden() 列出来，面板顶上挂一条）"""
        if self._conf is None:
            self._conf = fk.ConfEdit(self.config, self._schema, CONF_PANEL, store=self.store, context=self.context,
                                     on_change=self._conf_log)
        return self._conf

    def _conf_log(self, r):
        """面板改了配置：记一笔打码的审计（「最近发生的」+ 一行日志）、体检缓存作废（下次读就是新的）、表 / 约束的配置马上换成新的"""
        self._doc, self._doc_at = None, -1e18
        text = fk.scrub_digits(f"面板里改了配置「{r.get('label')}」：{r.get('old_text')} → {r.get('new_text')}（save_config，不用重载插件）")
        self.add_event("conf", text, self.now(), audit=True, op="set_conf")
        logger.info(f"{TAG} {text}")
        try:
            self.reload_conf()
        except Exception as e:  # noqa: BLE001  后台那一圈还会再读一次
            logger.debug(fk.clip(f"{TAG} 改完配置马上重读出错（下一圈再读）：{e!r}", 200))
        self.save(force=True)

    def _hold_log(self, event, h):
        """「这一阵」设 / 撤销 / 到点恢复：记一笔「最近发生的」+ 一行日志（只有「所有群 / 私聊 / 群#xxxx」，没有原号）"""
        where, what, till = str(h.get("where") or ""), str(h.get("what") or ""), str(h.get("until_text") or "")
        ww = (where + " " + what) if where[-1:].isascii() else (where + what)
        if event == "add":
            text = f"面板设了「{ww}」，到 {till} 自己恢复（面板「这一阵」里能撤销）"
        elif event == "undo":
            text = f"面板撤销了「{ww}」（原来到 {till}）"
        else:
            text = f"面板设的「{ww}」到点了，恢复（原来到 {till}）"
        try:
            self.add_event("panel_hold", text, self.now(), audit=True, op="unhold" if event == "undo" else "hold")
            logger.info(fk.clip(f"{TAG} {fk.scrub_digits(text)}", 300))
        except Exception as e:  # noqa: BLE001  记日志出错不影响设 / 撤
            logger.debug(fk.clip(f"{TAG} 「这一阵」记日志出错：{e!r}", 200))

    def _gkey(self, conv, scene):
        """「这一阵」的群键：私聊 → 「p」；群 → masker.key("c", 对话)（12 个字母，存档里不放原号；跟选群下拉的 ref 是同一个写法）"""
        return self.masker.key("c", conv) if scene == "group" else "p"

    def _noted(self, conv, scene, now=None):
        """面板「这一阵」设了这里先别认答应的事 → 那一条（fishkit Holds 一行的写法）/ None。群：这个群的或者「所有群」那条；私聊：「私聊」那条"""
        now = self.now() if now is None else now
        try:
            if scene == "group":
                return self.panel_holds.active("noted", self._gkey(conv, scene), now=now)
            return self.panel_holds.active("noted", "p", star=False, now=now)
        except Exception:  # noqa: BLE001  读不了：当没有（照常认）
            return None

    def _noted_why(self, conv, scene, now=None):
        """拦下时的那句原因：「面板设了所有群先别认答应的事（到 21:00）」；没有 → ''"""
        now = self.now() if now is None else now
        try:
            if scene == "group":
                return self.panel_holds.why("noted", self._gkey(conv, scene), now=now)
            return self.panel_holds.why("noted", "p", star=False, now=now)
        except Exception:  # noqa: BLE001
            return ""

    def _until_row(self, ts, now):
        """「这一阵」列表里的到几点：{until_text, until, left}（外壳 P.until 画「到 21:00（还有 1 小时 5 分）」；
        还剩两天以上的外壳只会写「还有 150 小时」→ 这里写好「（还有 6 天）」，until / left 不给）"""
        ts = float(ts)
        txt = fk.until_text(ts, now, self._fk_clock)
        left = max(0, int(ts - now))
        if left > LONG_LEFT:
            return {"until_text": f"{txt}（还有 {round(left / 86400)} 天）", "until": 0, "left": None, "until_ts": int(ts)}
        return {"until_text": txt, "until": int(ts), "left": left, "until_ts": int(ts)}

    def _temp_view(self, now, full=False):
        """「这一阵」列表（面板「现在临时生效的」，按到点先后）：面板设的「先别认答应的事」（fishkit Holds 一行的写法）+
        暂停到某个点的重复提醒（存在那件事上）。每行 {id, kind, what, where, until_text, until, left, by, undo}；撤销一律 op unhold"""
        rows = []
        for r in self.panel_holds.view(now)["rows"]:
            rows.append(dict(r, **self._until_row(r["until"], now)))
        m = self.masker
        for t in self.table.paused_until():
            nm = pv.names_of(t.get("who_name"))
            what = str(t.get("what") or "") if full else pv.hide(t.get("what"), 20, m, nm)
            rt = repeat_text(t)
            rows.append(dict(self._until_row(t["pause_until"], now), id=f"pause:{t['n']}", kind="pause", where=f"#{t['n']}",
                             what=f"暂停「{what}」" + (f"（{rt}）" if rt else ""), show=f"#{t['n']}", gk="",
                             by=str(t.get("paused_by") or PANEL_BY) if str(t.get("paused_by") or "") in pv.LABELS else "管理员",
                             at=int(float(t.get("paused_at") or now)), undo={"op": "unhold", "id": f"pause:{t['n']}"}))
        rows.sort(key=lambda r: (r.get("until_ts") or 0, str(r.get("id"))))
        return {"rows": rows, "n": len(rows)}

    def _temp_text(self, now):
        """/说到做到、体检那一条用的一句：「临时 2 条：所有群先别认答应的事（到 21:00）；#3 暂停到 12-08 08:00」；没有 → ''"""
        bits = []
        for r in self.panel_holds.view(now)["rows"]:
            w, x = str(r.get("where") or ""), str(r.get("what") or "")
            bits.append(((w + " " + x) if w[-1:].isascii() else (w + x)) + f"（到 {r.get('until_text')}）")
        for t in self.table.paused_until():
            bits.append(f"#{t['n']} 暂停到 {fk.until_text(float(t['pause_until']), now, self._fk_clock)}")
        if not bits:
            return ""
        return f"临时 {len(bits)} 条：" + "；".join(bits[:3]) + ("……" if len(bits) > 3 else "")

    def _models(self):
        """选模型下拉（体检「去改」画模型下拉时用）：AstrBot 现有的模型（fishkit model_choices，标着能看图 / 能用工具 / 对话模型）；
        两个选模型的项（认它答应了什么、提醒那句）现在填的找不到的，各标一条「现在找不到」"""
        a = str(self.c("extract", "provider_id", "") or "").strip()
        b = str(self.c("tasks", "speak_provider_id", "") or "").strip()
        out = list(fk.model_choices(self.context, value=a))
        if b and b not in {x.get("id") for x in out}:
            out.append({"id": b, "model": "", "image": None, "tools": None, "chat": False, "missing": True})
        return out

    def _today_view(self, now, counts, hs, events):
        """面板「今天」那几张卡片要的数（抽取 / 到点那句的次数在 spend 里）：接下来要做的、正在生效的约束、临时醒着、今天做了、
        今天没记上的（reject / skip / yield 事件，按插件的时区算今天）、今天额外调模型的 token（只有数）"""
        d, rej = day(now, self.tz), 0
        for e in events:
            if isinstance(e, dict) and e.get("kind") in REJECT_KINDS:
                try:
                    rej += day(float(e.get("t") or 0), self.tz) == d
                except Exception:  # noqa: BLE001
                    pass
        try:
            a = self.ledger.stats(now=now).get("all") or {}
        except Exception:  # noqa: BLE001
            a = {}
        return {"pending": int(counts.get("pending") or 0), "promises": int(counts.get("promises") or 0), "paused": int(counts.get("paused") or 0),
                "holds": len(hs.get("live") or []), "awake": len(hs.get("awake") or []), "done": int(counts.get("done_today") or 0),
                "apology": int(counts.get("apology") or 0), "rejects": int(rej),
                "tokens": {k: int(a.get(k) or 0) for k in ("calls", "fail", "in", "hit", "out", "est")}}

    def _panel_rejects(self, now, full, events):
        """（promise-13）面板「没记上的」：最近 PANEL_REJECTS 条 reject / skip / yield 事件（新的在前；字写进存档前就打过码，老版本记的照
        「最近发生的」那样再打一遍）+ 按原因分类（每类一句怎么回事、怎么办、去哪改：core/checkup.reject_rows，跟体检同一份说法）"""
        evs = [e for e in events if isinstance(e, dict) and e.get("kind") in REJECT_KINDS][-PANEL_REJECTS:]
        recent = []
        for e in reversed(evs):
            x = pv.panel_event(e, self.masker, full)
            kind, cat = str(x.get("kind") or ""), str(x.get("cat") or "")
            recent.append({"t": x.get("t"), "kind": kind, "cat": cat, "cls": chk.reject_class(kind, cat), "label": chk.reason_label(kind, cat),
                           "text": str(x.get("text") or ""), "say": str(x.get("say") or "")})
        return {"recent": recent, "classes": chk.reject_rows(evs, now, self.tz, self._schema, self._astrbot_version())}

    def snapshot(self, full=False):
        """面板的总览。默认打码（统一做法四.4）：对话 → 群# / 私聊（人#）编号、号码 → 人#、名字只留第一个字、原话截 60 字，
        「没记上」那几条去掉 uid / conv；full=True（面板开了「显示完整号码」）→ 这几个字段照老名字给原值，另加 raw_id / raw_name。
        键名一个不改（e2e 和面板在读）；多一个 full 说这次给的是不是原值。
        （第 9 批）另加：astrbot（AstrBot 版本）/ name、today（「今天」卡片的数）、rejects（没记上的：最近 20 条 + 按原因分类）、
        约束 / 临时醒着 / 风控暂停的「到几点」（until_text：按插件的时区写好）"""
        now, m = self.now(), self.masker
        tb = self.table.snapshot(now)
        for k in ("pending", "promises", "paused", "past"):
            tb[k] = [pv.panel_task(x, m, full) for x in tb[k]]
        for x in tb["paused"]:  # （v0.3.0）暂停到某个点的：到几点自己恢复（按插件的时区写好）
            x["pause_until_text"] = self._hm(x.get("pause_until"), now) if x.get("pause_until") else ""
        tb["notes"] = [pv.panel_note(x, m, full) for x in tb["notes"]]
        hs = self.holds.snapshot(now)
        hs = {"live": [pv.panel_hold(r, m, full) for r in hs["live"]], "hist": [pv.panel_hold(b, m, full) for b in hs["hist"]],
              "awake": [pv.panel_hold(a, m, full) for a in hs.get("awake") or []]}  # （promise-C2）临时醒着（还剩 x 分钟）
        for r in hs["live"]:
            r["until_text"] = self._hm(r.get("until"), now)
        for a in hs["awake"]:
            a["until_text"], a["awake_until_text"] = self._hm(a.get("until"), now), self._hm(a.get("awake_until"), now)
        events = list(self.store.data.get("events") or [])
        return {
            "version": VERSION,
            "astrbot": self._astrbot_version(),
            "name": DISPLAY_NAME,
            "enabled": self.on(),
            "tasks_on": self.tasks_on(),
            "holds_on": self.holds.c["enable"],
            "now": now,
            "now_text": fmt(now, self.tz, "%m-%d %H:%M"),
            "tz": self.tz_label,
            **tb,
            "holds": hs,
            "events": [pv.panel_event(e, m, full) for e in events[-60:][::-1]],
            "caps": {k: self.table.c[k] for k in ("max_pending", "max_daily", "grace_min")},
            "test": self.test,
            "offset": self.clock.offset if self.test else 0,
            "full": bool(full),
            "spend": self.spend_view(now),
            "store": self.store.health(),
            "speak_last": self.speak_last(),
            # （promise-09）QQ 风控：正在暂停的 / 最近被拦过的（面板黄条、体检用；只有平台实例名和数）、今天发送失败按种类的个数
            "risk": [dict(r, until_text=self._hm(r.get("until"), now)) for r in self.circuit.view(now)],
            "send_fail": self.circuit.fails(1, now),
            # （第 8 批）上次体检的汇总（面板体检条用；不在这儿重查，明细走 doctor 接口）
            "doctor": self._doctor_brief(),
            # （第 9 批）「今天」那几个数、没记上的（promise-13）
            "today": self._today_view(now, tb.get("counts") or {}, hs, events),
            "rejects": self._panel_rejects(now, full, events),
            # （v0.3.0，十.7）AstrBot「未来任务」页里有几件（web_state 读的，留 30 秒）：{n, off} / None = 读不到（面板不显示那一行）
            "astrbot_cron": dict(self._cron) if isinstance(self._cron, dict) else None,
            # （v0.3.0，统一做法十一）外壳读的：at（服务器的秒，算「还剩多久」）、temp（「这一阵」现在临时生效的：先别认答应的事 +
            # 暂停到某个点的重复提醒；promise 的 holds 键是「说了去睡」那一套，名字别撞）、seen（选群下拉：见过的群，打码 + ref）、
            # conf_overridden（面板改过、又被开着的配置弹窗盖回去的：顶上挂一条「再改一次 / 知道了」）
            "at": int(now),
            "temp": self._temp_view(now, full),
            "seen": self.seen.view(full=full),
            "conf_overridden": self._confedit().overridden(),
            "pause_days": list(PAUSE_DAYS),
        }

    def speak_last(self):
        """最近一次到点那句叫模型时用的模型 / 人格 / 走的哪一路 / 带了几句聊天（体检「到点那句用的哪个人格」；
        这次运行里还没到点过 → 存档里上一次的；都没有 → None）。没有原话、没有号码"""
        rec = self.runner.last_speak
        if not isinstance(rec, dict):
            st = self.store.data.get("stats")
            rec = st.get("speak_last") if isinstance(st, dict) else None
        return dict(rec) if isinstance(rec, dict) else None

    @staticmethod
    def _full_param(body=None, name="full"):
        """这次请求要不要原号：POST 的 body 里的 full，或者 GET 的 ?full=1（from astrbot.api.web import request）。
        name：别的开关参数也这样读（体检的 ?refresh=1）"""
        v = body.get(name) if isinstance(body, dict) else None
        if v is None:
            try:
                from astrbot.api.web import request

                v = request.query.get(name)
            except Exception:
                v = None
        return str(v if v is not None else "").strip().lower() in ("1", "true", "yes", "on")

    def _note_full(self, full):
        """从「不带 full」切到「带 full」的那一下记一行日志（不带号码）；轮询一直带着不再写，来回切最多一分钟一行"""
        if full and not self._full_on and time.time() - self._full_logged >= FULL_LOG_GAP:
            self._full_logged = time.time()
            logger.info(f"{TAG} 面板打开了完整号码显示")
        self._full_on = bool(full)

    async def _refresh_cron(self):
        """（v0.3.0，十.7）AstrBot「未来任务」页里还有几件：context.cron_manager.list_jobs()（AstrBot 进程里的公开接口，两版都有；
        「未来任务」页列的就是它）→ self._cron = {"n": 开着的件数, "off": 停用的件数}；读不到 / 出错 / 超时 → None（面板就不显示那一行）。
        只读、不碰它的数据库文件；结果留 CRON_KEEP 秒（面板每十几秒轮询一次，不每次都查）"""
        now = time.monotonic()
        if now - self._cron_at < CRON_KEEP:
            return self._cron
        self._cron_at = now
        fn = getattr(getattr(self.context, "cron_manager", None), "list_jobs", None)
        if not callable(fn):
            self._cron = None
            return None
        try:
            jobs = list(await asyncio.wait_for(fn(), CRON_WAIT) or [])
            on = sum(1 for j in jobs if getattr(j, "enabled", True) is not False)
            self._cron = {"n": on, "off": len(jobs) - on}
        except Exception as e:  # noqa: BLE001  读不到就不显示（不影响别的）
            logger.debug(fk.clip(f"{TAG} 读 AstrBot 的未来任务没读成（面板不显示那一行）：{e!r}", 200))
            self._cron = None
        return self._cron

    async def web_state(self):
        try:
            full = self._full_param()
            self._note_full(full)
            await self._refresh_cron()
            return {"status": "ok", "data": self.snapshot(full)}
        except Exception as e:
            logger.warning(fk.clip(f"{TAG} 面板读状态出错：{e!r}", 300))
            return {"status": "error", "message": "读状态出错（日志里有原因）"}

    async def web_doctor(self):
        """面板状态块和「体检明细」（统一做法四.2 的 doctor；十.2）：体检结构（缓存 60 秒；?refresh=1 =「重新检查」）+
        headline（一句话状态，fishkit.check_headline：跟「/说到做到」第一行同一句）+ peers（认得 / 装了的同类插件）；
        要处理 / 建议的项带 faq（README「常见问题」里对应那一条）。只读、一律打码；能登录面板的就是 AstrBot 管理员 → 全部 scope"""
        try:
            res = await self.doctor(force=self._full_param(name="refresh"))
            data = dict(res)
            items = list(res.get("items") or [])
            data["headline"] = fk.scrub_digits(fk.check_headline(fk.check_counts(items), items))
            # （v0.3.0，十一.2）每一项的「去改」从 ref 推：白名单里的项面板就地画控件（选模型的带 models），别的给直达地址 + 点法；
            # go 里有现在的值：每次现算，不进体检缓存
            data = fk.check_attach(data, schema=self._schema, plugin=PLUGIN_NAME, name=DISPLAY_NAME, astrbot=self._astrbot_version(),
                                   conf=self._confedit(), models=self._models())
            return {"status": "ok", "data": data}
        except Exception as e:
            logger.warning(fk.clip(f"{TAG} 面板体检出错：{e!r}", 300))
            return {"status": "error", "message": "体检出错（日志里有原因）"}

    async def web_spend(self):
        """面板「花费」页（统一做法四.2 / 四.5 的 spend，GET）：只读、只有数（没有原话、没有号码），不调模型"""
        try:
            return {"status": "ok", "data": await self.spend_page()}
        except Exception as e:
            logger.warning(fk.clip(f"{TAG} 面板读花费出错：{e!r}", 300))
            return {"status": "error", "message": "读花费出错（日志里有原因）"}

    async def web_action(self):
        """面板的写操作（统一做法四.6）：op 只认 PANEL_OPS 里的，参数逐个校验，每次动了一件都记一条打码的审计。
          cancel / done（n）：取消（暂停着的也能取消）/ 标做完；end_hold（id）：结束一条约束（正在生效的、临时醒着的都认）；
          end_awake（id）：（第 9 批）临时醒着的那条「叫醒」—— 彻底结束、不再接着睡（只认临时醒着的）；
          edit（n, when, confirm）：改时间 —— 先回显「= 11-27 08:00」，带 confirm 再来一次才改（时间按确认那一下重新算）；
          snooze（n, minutes 1～1440）：推迟这一次（从排好的时间和现在里晚的那个算起）；pause / resume（n）：只对重复的；
          preview（n, confirm）：预览到点那句 —— 先回「要叫一次模型（今天还能预览 N 次）」，带 confirm 才叫模型（不发、不改、不记）；
          risk_clear（platform 可不给, confirm）：（promise-09）手动解除 QQ 风控的整号暂停 —— 先回会解除哪几个，带 confirm 才解除；
          test_clock（offset）：只在测试模式。edit / snooze / pause / resume / preview 碰上正在发的那件 → 「正在发，稍后再改」。
          （v0.3.0，统一做法十一）set_conf（key, value）/ conf_ack（key）：改本插件白名单里的配置（CONF_PANEL，fishkit ConfEdit：按 schema
          校验、save_config 不重载插件、记审计）；hold（kind=noted, scope=* / p / 见过的群的 ref, hours | until=morning）：「这一阵」
          先别认答应的事；unhold（id）：撤销 —— Holds 的 id / pause:编号（暂停到某个点的：马上恢复）/ snooze:编号（刚才的推迟改回去）；
          pause 另认 days（1～60）或 until（时间说法：先回显再确认）：暂停到那个点、到点自己恢复"""
        from astrbot.api.web import request

        try:
            body = await request.json({}) or {}
            body = body if isinstance(body, dict) else {}
            op, now = str(body.get("op") or "").strip(), self.now()
            full, result = self._full_param(body), None
            if op not in PANEL_OPS:
                return {"status": "error", "message": "不认识的操作"}
            if op in TASK_OPS:
                return await self._task_op(op, body, now, full)
            if op in ("set_conf", "conf_ack", "hold", "unhold"):
                return self._panel_op(op, body, now, full)
            if op in ("cancel", "done"):
                t = self.table.find(body.get("n"))
                if op == "done" and t is not None and t.get("status") == "paused":
                    return {"status": "error", "message": "这件暂停着：先恢复再标做完（或者直接取消）"}
                if t is None or t.get("status") not in (LIVE if op == "cancel" else ("pending",)):
                    return {"status": "error", "message": "没找到还没做的这一件"}
                if op == "cancel":
                    self.table.cancel(t, PANEL_BY, now)
                    self._audit("cancel", t, "取消了", now)
                    result = {"op": op, "n": t["n"], "text": f"#{t['n']} 取消了"}
                else:
                    self.table.done(t, "（面板里打的勾）", now, by="panel")
                    self._audit("done", t, "标成做了", now)
                    result = {"op": op, "n": t["n"], "text": f"#{t['n']} 标成做了"}
            elif op == "end_hold":
                rid = str(body.get("id") or "")
                rec, _ = self.holds.find(rid)  # 正在生效的，或者（promise-C2）临时醒着的那条：「叫醒」= 彻底结束、不再接着睡
                if not self.holds.release(rid=rid, by=PANEL_BY, now=now):
                    return {"status": "error", "message": "没找到正在生效的这一条"}
                where = f"（{self._where(rec.get('conv'))}）" if isinstance(rec, dict) else ""
                self.add_event("hold_end", f"面板里叫醒了{where}", now, audit=True, op="end_hold")
                result = {"op": op, "text": "叫醒了：这一条结束了"}
            elif op == "end_awake":
                rid = str(body.get("id") or "").strip()[:40]
                rec, kind = self.holds.find(rid)
                if kind != "awake" or not isinstance(rec, dict):
                    return {"status": "error", "message": "没找到临时醒着的这一条（它说了去睡、正在睡的那条用它那一行的「叫醒」）"}
                if not self.holds.release(rid=rid, by=PANEL_BY, now=now):
                    return {"status": "error", "message": "这一条已经结束了（原来的点到了）"}
                self.add_event("hold_end", f"面板里叫醒了（{self._where(rec.get('conv'))}：临时醒着结束，不再接着睡）", now,
                               audit=True, op="end_awake")
                result = {"op": op, "text": "叫醒了（不再接着睡）"}
            elif op == "risk_clear":
                return self._risk_clear(body, now, full)
            elif op == "test_clock" and self.test:
                self.clock.offset = num(body.get("offset"), 0.0)
                logger.info(f"{TAG} 测试：把钟拨到 {fmt(self.now(), self.tz, '%m-%d %H:%M:%S')}")
                result = {"op": op, "text": "钟拨好了"}
            else:  # 不在测试模式时的 test_clock
                return {"status": "error", "message": "不认识的操作"}
            return self._action_ok(full, result)
        except Exception as e:
            logger.warning(fk.clip(f"{TAG} 面板操作出错：{e!r}", 300))
            return {"status": "error", "message": "出错了（日志里有原因）"}

    def _risk_clear(self, body, now, full):
        """（promise-09）面板手动解除 QQ 风控的整号暂停（platform：只解这一个平台实例，不给 = 全部）。两步：
        第一次只回「会解除哪几个、本来暂停到几点」（不改）；带 confirm 再来一次才解除（解除后还被拦，照样两次就再暂停）"""
        key = str(body.get("platform") or "").strip() or None
        live = [r for r in self.circuit.view(now) if (r["until"] or r["hits"]) and (key is None or r["platform"] == key)]
        if not live:
            return {"status": "error", "message": "现在没有因为 QQ 风控暂停着（也没有最近被拦的记录）"}
        if not truthy(body.get("confirm"), False):
            desc = "、".join(f"{r['platform']}（" + (f"暂停到 {fmt(r['until'], self.tz, '%m-%d %H:%M')}" if r["until"]
                                                    else f"最近被拦了 {r['hits']} 次") + "）" for r in live)
            text = f"解除 QQ 风控的暂停：{desc}？解除以后马上恢复主动发消息，再被拦两次会重新暂停"
            return {"status": "ok", "data": {"need_confirm": True, "op": "risk_clear", "platforms": [r["platform"] for r in live],
                                             "text": text, "what": text}}
        got = self.circuit.clear(key, now)
        self.add_event("risk_clear", f"面板里手动解除了 QQ 风控的暂停（{'、'.join(got) or '没有要解除的'}）", now, audit=True, op="risk_clear")
        return self._action_ok(full, {"op": "risk_clear", "platforms": got, "text": "解除了：主动发消息恢复了" if got else "没有要解除的"})

    def _action_ok(self, full, result=None, undo=None):
        """改完了：存盘，回新的总览（面板照常重画）；result（这次做了什么）放在 data.result，那句话另放 data.msg（面板外壳提示用）；
        （v0.3.0）undo = {op, …}：能撤的（推迟、暂停、这一阵、改配置）提示条里带「撤销」"""
        self.save(force=True)
        if full:
            self._note_full(True)
        data = self.snapshot(full)
        if result is not None:
            data["result"] = result
            if result.get("text"):
                data["msg"] = str(result["text"])
        if undo:
            data["undo"] = dict(undo)
        return {"status": "ok", "data": data}

    def _panel_op(self, op, body, now, full):
        """（v0.3.0，统一做法十一）面板改配置、「这一阵」：
          set_conf {key, value}：白名单 CONF_PANEL 里的（fishkit ConfEdit：按 schema 校验，save_config 不重载插件，_conf_log 记审计）→
            回执写原来是多少、带撤销（undo 就是改回原来的值）；conf_ack {key}：「知道了」（不再提示这一项被配置弹窗盖回去）；
          hold {kind: noted, scope: * / p / 见过的群的 ref, hours | until: morning}：这里先别认答应的事（fishkit Holds，时长夹到 0.5～72 小时）；
          unhold {id}：撤销 —— Holds 的（noted|…）/ pause:编号（暂停到某个点的那件：马上恢复）/ snooze:编号（刚才那次推迟改回去）"""

        def err(m):
            return {"status": "error", "message": m}

        if op == "set_conf":
            r = self._confedit().set(str(body.get("key") or ""), body.get("value"))
            if not r.get("ok"):
                return err(r.get("msg") or "没改成")
            return self._action_ok(full, {"op": op, "key": r.get("key"), "text": r.get("msg")}, undo=r.get("undo"))
        if op == "conf_ack":
            key = str(body.get("key") or "").strip()
            if not key:
                return err("要说是哪一项（key）")
            self._confedit().ack(key)
            return self._action_ok(full, {"op": op, "key": key, "text": "好，这一项不再提示。"})
        if op == "hold":
            kind, scope = str(body.get("kind") or ""), str(body.get("scope") or "*")
            if kind not in HOLD_KINDS:
                return err("不认识的操作")
            if not self.on():
                return err(f"「开启 鱼力max · 说到做到」关着：设了也不生效（先打开它：{self._W('plugin:basic.enabled')}）")
            if not self.tasks_on():
                return err(f"「开启到点的事」关着：本来就不记新的，不用设（{self._W('plugin:tasks.enable')}）")
            if scope == "*":
                gk, show = "*", "所有群"
            elif scope == "p":
                gk, show = "p", "私聊"
            else:
                conv = self.seen.from_ref(scope)
                if not conv:
                    return err("页面过期了（认不出是哪个群）：刷新一下再选")
                gk, show = self._gkey(conv, "group"), self.masker.where(conv)
            r = self.panel_holds.add(kind, gk, hours=body.get("hours"), until=body.get("until"), show=show, by=PANEL_BY, now=now)
            if not r.get("ok"):
                return err(r.get("msg") or "没设上")
            self._doc, self._doc_at = None, -1e18  # 体检那条「这一阵有临时设置」马上就有
            return self._action_ok(full, {"op": op, "id": r.get("id"), "text": r["msg"] + "这段时间它答应的到点的事不记、也不花钱去认"
                                          "（它说要去睡照样算；已经记下的到点照发；这段时间有人说「不用提醒了」也认不到，"
                                          "要取消、改时间在面板里点）。"}, undo=r.get("undo"))
        # unhold
        hid = str(body.get("id") or "").strip()
        if hid.startswith(tuple(k + "|" for k in HOLD_KINDS)):
            r = self.panel_holds.undo(hid, now=now, by=PANEL_BY)
            self._doc, self._doc_at = None, -1e18
            return self._action_ok(full, {"op": op, "id": hid, "text": r.get("msg") or "撤销了。"})
        kind, _, num_ = hid.partition(":")
        t = self.table.find(num_) if kind in ("pause", "snooze") else None
        if t is None:
            return err("认不出要撤销的是哪一条（页面过期了）：刷新一下再看")
        if t.get("n") in self.runner.firing:
            return err("这件正在发，稍后再改")
        n = t["n"]
        if kind == "pause":
            if t.get("status") != "paused":
                return err(f"#{n} 已经没在暂停了（到点自己恢复了，或者恢复过了）")
            r, why = self.table.resume(t, now, by=PANEL_BY)
            if r is None:
                return err(why)
            did = f"撤销了暂停 → 下一次 {fmt(t['due'], self.tz, '%m-%d %H:%M')}"
            self._audit("resume", t, did, now)
            self._doc, self._doc_at = None, -1e18
            return self._action_ok(full, {"op": op, "n": n, "due": t.get("due"), "text": f"#{n} {did}"})
        r, why = self.table.unsnooze(t, now, by=PANEL_BY)
        if r is None:
            return err(why)
        did = f"撤销了推迟 → 改回 {fmt(t['due'], self.tz, '%m-%d %H:%M')}"
        self._audit("unsnooze", t, did, now)
        return self._action_ok(full, {"op": op, "n": n, "due": t.get("due"), "text": f"#{n} {did}"})

    @staticmethod
    def _need_confirm(op, t, text, **extra):
        """两步的第一步：只回要确认的那句（不改、不叫模型）。what = 面板外壳确认框里问的那一句（跟 text 一样）"""
        return {"status": "ok", "data": {"need_confirm": True, "op": op, "n": t["n"], "text": text, "what": text, **extra}}

    async def _task_op(self, op, body, now, full):
        """（promise-12 / C7）面板动一件事：edit / snooze / pause / resume / preview。参数不对、状态不对 → 一句人话的 error"""

        def err(m):
            return {"status": "error", "message": m}

        t = self.table.find(body.get("n"))
        if t is None or t.get("status") not in LIVE:
            return err("没找到还没做的这一件")
        if t.get("n") in self.runner.firing:
            return err("这件正在发，稍后再改")
        confirm = truthy(body.get("confirm"), False)
        n = t["n"]
        if op == "edit":
            spoken = str(body.get("when") or "").strip()
            if not spoken or len(spoken) > WHEN_MAX:
                return err(f"改到什么时候：写一个时间说法（比如「明早8点」「10分钟后」「11-27 08:00」），最多 {WHEN_MAX} 个字")
            if t.get("kind", "task") != "task":
                return err("没说时间的答应不能改时间")
            if t.get("status") == "paused":
                return err("这件暂停着：先恢复再改")
            due = parse_when(spoken, None, now, self.tz)
            if due and t.get("repeat") == "weekdays":
                due = first_weekday(due, self.tz)  # 跟 table.edit 一样：工作日的落在周末顺延到周一（回显的就是真会改成的）
            if not due:
                return err(f"没看懂这个时间，或者那个时间已经过了：「{fk.clip(spoken, 20)}」（比如「明早8点」「10分钟后」「11-27 08:00」）")
            if due <= now:
                return err("这个时间已经过了")
            if due > now + EDIT_FAR_DAYS * 86400:
                return err(f"这个时间太远了（{EDIT_FAR_DAYS} 天以内）")
            same_year = fmt(due, self.tz, "%Y") == fmt(now, self.tz, "%Y")
            at = fmt(due, self.tz, "%m-%d %H:%M" if same_year else "%Y-%m-%d %H:%M")  # 跨年的带上年份（「11-07」可能被算成明年）
            if not confirm:
                return self._need_confirm("edit", t, f"#{n} 改到 {at}（{when_text(due, now, self.tz)}）？确认了才改",
                                          due=due, echo=f"= {at}")
            r, why = self.table.edit(t, due=due, now=now, by=PANEL_BY)
            if r is None:
                return err(why)
            self._audit("edit", t, f"改了时间 → {at}", now)
            return self._action_ok(full, {"op": "edit", "n": n, "due": t["due"], "text": f"#{n} 改到 {at} 了"})
        if op == "snooze":
            raw = body.get("minutes", body.get("min"))
            try:  # 10、"10"、10.0 都认；10.5、true、"十分钟" 不认
                f = float(str(raw).strip())
                m = int(f) if f == int(f) else 0
            except (TypeError, ValueError, OverflowError):
                m = 0
            if not 1 <= m <= SNOOZE_MAX:
                return err(f"推迟多少分钟：1～{SNOOZE_MAX} 的整数")
            r, why = self.table.snooze(t, m, now, by=PANEL_BY)
            if r is None:
                return err(why)
            at = fmt(t["due"], self.tz, "%m-%d %H:%M")
            self._audit("snooze", t, f"推迟了 {m} 分钟 → {at}", now)
            # （v0.3.0）提示条里带「撤销」：改回推迟前的那个点（unhold snooze:编号）
            return self._action_ok(full, {"op": "snooze", "n": n, "due": t["due"], "text": f"#{n} 推迟到 {at} 了"},
                                   undo={"op": "unhold", "id": f"snooze:{n}"})
        if op == "pause" and (body.get("days") is not None or str(body.get("until") or "").strip()):
            return self._pause_until(t, body, now, full, confirm)
        if op in ("pause", "resume"):
            r, why = (self.table.pause if op == "pause" else self.table.resume)(t, now, by=PANEL_BY)
            if r is None:
                return err(why)
            did = "暂停了（手动恢复）" if op == "pause" else f"恢复了 → 下一次 {fmt(t['due'], self.tz, '%m-%d %H:%M')}"
            self._audit(op, t, did, now)
            return self._action_ok(full, {"op": op, "n": n, "due": t.get("due"), "text": f"#{n} {did}"},
                                   undo={"op": "unhold", "id": f"pause:{n}"} if op == "pause" else None)
        # preview
        if not self.tasks_on():
            return err("到点的事关着：到点不会发，没有要预览的")
        if t.get("kind", "task") != "task":
            return err("只有到点的事能预览")
        if not confirm:
            left = self.runner.preview_left(now)
            if not left:  # 用完了就直说（不先问一句「要叫一次模型吗」）
                return err(f"今天预览的次数用完了（每天最多 {PREVIEW_DAILY} 次，也算进提醒那句的每日上限）")
            text = f"预览 #{n}：要叫一次模型写提醒时说的那句话（不发、不改、不记；今天还能预览 {left} 次）"
            return self._need_confirm("preview", t, text, left=left, lines=["只给你看：不发出去、不改这件事、不记成做了。"])
        res = await self.runner.preview(t)
        if res.get("busy"):
            return err(f"#{n} {res.get('why')}")
        self._audit("preview", t, "预览了提醒那句（不发）" + ("" if res.get("ok") else f"：没写（{res.get('why')}）"), self.now())
        self.save()
        if full:
            self._note_full(True)
        return {"status": "ok", "data": {"preview": self._panel_preview(res, t, full), "left": self.runner.preview_left(self.now()),
                                         "full": bool(full), "msg": f"#{n} 预览写好了（没发出去）" if res.get("ok") else f"#{n} 预览没写成"}}

    def _pause_until(self, t, body, now, full, confirm):
        """（v0.3.0，统一做法十一.4「这一阵」）重复的提醒暂停到某个点、到点自己恢复（中间过掉的几次不补，跟手动恢复一样）：
        days（1～PAUSE_MAX_DAYS 天，面板的「暂停 1 / 3 / 7 天」）→ 直接设（撤得回，不用确认）；
        until（时间说法「12-08」「下周一早上8点」）→ 先回显「= 12-08 08:00」，带 confirm 再来一次才设（跟改时间一样，按确认那一下重新算）"""

        def err(m):
            return {"status": "error", "message": m}

        n = t["n"]
        if t.get("kind", "task") != "task" or not t.get("repeat"):
            return err("只有重复的提醒能暂停（一次性的可以推迟或者取消）")
        if body.get("days") is not None:
            try:
                d = float(str(body.get("days")).strip())
            except (TypeError, ValueError):
                d = 0.0
            if not 0 < d <= PAUSE_MAX_DAYS or d != d:
                return err(f"暂停几天：1～{PAUSE_MAX_DAYS}")
            until, ask = now + d * 86400, False
        else:
            spoken = str(body.get("until") or "").strip()
            if len(spoken) > WHEN_MAX:
                return err(f"暂停到什么时候：写一个时间说法（比如「12-08」「下周一早上8点」），最多 {WHEN_MAX} 个字")
            until = parse_when(spoken, None, now, self.tz)
            if not until:
                return err(f"没看懂这个时间，或者那个时间已经过了：「{fk.clip(spoken, 20)}」（比如「12-08」「下周一早上8点」）")
            if until <= now:
                return err("这个时间已经过了")
            if until > now + PAUSE_MAX_DAYS * 86400:
                return err(f"最多暂停 {PAUSE_MAX_DAYS} 天（要更久就点「一直暂停」，回来再手动恢复）")
            ask = True
        same_year = fmt(until, self.tz, "%Y") == fmt(now, self.tz, "%Y")
        at = fmt(until, self.tz, "%m-%d %H:%M" if same_year else "%Y-%m-%d %H:%M")
        if ask and not confirm:
            return self._need_confirm("pause", t, f"#{n} 暂停到 {at}（{when_text(until, now, self.tz)}）？到点自己恢复，中间那几次不补",
                                      until=until, echo=f"= {at}")
        r, why = self.table.pause(t, now, by=PANEL_BY, until=until)
        if r is None:
            return err(why)
        self._audit("pause", t, f"暂停到 {at}（到点自己恢复）", now)
        self._doc, self._doc_at = None, -1e18
        return self._action_ok(full, {"op": "pause", "n": n, "until": until, "text": f"#{n} 暂停到 {at}，到点自己恢复（中间那几次不补）"},
                               undo={"op": "unhold", "id": f"pause:{n}"})

    def _panel_preview(self, res, t, full=False):
        """预览的结果给面板：默认打码（那句里他的名字只留第一个字、在哪 / 给谁写成编号）；full=1 给原样（只在这次返回里）"""
        m, out = self.masker, dict(res)
        out["notes"] = list(res.get("notes") or [])
        # （第 9 批）面板直接显示的几样说法（跟「/说到做到 试」的回话一样的字）
        out["persona_label"] = cmdtext.persona_label(res.get("persona"))
        out["way_text"] = cmdtext.WAY_TEXT.get(res.get("way"), "")
        if full:
            out.update(conv=t.get("conv"), who=t.get("who"), who_name=t.get("who_name"))
            return out
        out["text"] = pv.hide(res.get("text"), 0, m, pv.names_of(t.get("who_name")))
        out.update(conv=m.where(t.get("conv")), who=m.uid(t.get("who")) if t.get("who") else "",
                   who_name=m.name(t.get("who_name")) if str(t.get("who_name") or "").strip() else "")
        return out

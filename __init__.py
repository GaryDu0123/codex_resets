import asyncio
import base64
import os
import random
import re
import time
from datetime import datetime, timezone
from typing import Awaitable, Callable, List, Optional

import nonebot
from aiocqhttp.exceptions import NetworkError
from nonebot import Message, MessageSegment

import hoshino
from hoshino import Service, priv
from hoshino.typing import CQEvent, HoshinoBot

from . import content, settings, source, storage, watcher
from .render import render_card
from .source import Notice, Overview, SourceError

sv_help = """
[codex重置] 查看当前状态
[codex重置记录] 最近 10 次重置
[订阅codex重置] 有新的重置时推送到本群(管理员)
[取消订阅codex重置] 停止推送(管理员)
[codex重置设置] 查看本群设置
[codex重置设置 文字] 改为文字推送, 或改回 图片(管理员)
[codex重置设置 推文关] 开关源推文; 预告、预测 的推送同样可以开关(管理员)
[codex重置测试] 用最近一次重置演示推送效果(管理员)
""".strip()

sv = Service("codex-resets", help_=sv_help, bundle="订阅", enable_on_default=True)


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------- 消息 ----------

async def get_avatar() -> Optional[bytes]:
    """推文作者的头像, 只下载一次"""
    if not os.path.exists(storage.AVATAR_FILE):
        try:
            storage.write(storage.AVATAR_FILE, await source.get_avatar())
        except (SourceError, OSError) as e:
            sv.logger.warning(f"头像下载失败: {e}")
            return None
    with open(storage.AVATAR_FILE, "rb") as f:
        return f.read()


async def build_messages(notice: Optional[Notice], overview: Overview, config: dict) -> List[Message]:
    """返回候选消息, 前一个发送失败时改用后一个"""
    data = content.build(notice, overview, _now(), config["tweet"])
    # 使用消息段而非字符串, 推文中的 CQ 码才不会被解析
    plain = Message(MessageSegment.text(content.to_text(data)))
    if config["mode"] == "文字":
        return [plain]
    try:
        avatar = await get_avatar() if data.tweet else None
        image = await asyncio.get_event_loop().run_in_executor(None, render_card, data, avatar)
    except Exception as e:
        sv.logger.error("图片生成失败, 改用文字")
        sv.logger.exception(e)
        return [plain]
    rich = Message(MessageSegment.image("base64://" + base64.b64encode(image).decode()))
    if data.tweet:
        rich.append(MessageSegment.text(data.tweet.url))
    return [rich, plain]


async def send_first_ok(send: Callable[[Message], Awaitable], messages: List[Message]) -> bool:
    for message in messages:
        try:
            await send(message)
            return True
        except NetworkError as e:
            # QQ 端没有及时响应, 但消息很可能已经发出, 重发会造成刷屏
            sv.logger.warning(f"消息已提交, 但没有等到 QQ 端的响应: {e!r}")
            return True
        except Exception as e:
            sv.logger.warning(f"消息发送失败: {e!r}")
    return False


# ---------- 指令 ----------

def _names(*names: str) -> List[str]:
    return [name.replace("codex", word + space) for name in names
            for word in ("codex", "Codex", "CODEX") for space in ("", " ")]


async def _require_admin(bot: HoshinoBot, ev: CQEvent) -> bool:
    if priv.check_priv(ev, priv.ADMIN):
        return True
    await bot.send(ev, "只有群管理员才能进行此操作")
    return False


async def _get_overview(bot: HoshinoBot, ev: CQEvent) -> Optional[Overview]:
    try:
        return await source.get_overview(max_age=60, logger=sv.logger)
    except SourceError as e:
        sv.logger.error(f"获取数据失败: {e}")
        await bot.send(ev, "暂时无法从 codex-resets.com 获取数据，请稍后再试")
        return None


def _describe(config: dict) -> str:
    def switch(on):
        return "开" if on else "关"
    return (f"推送形式：{config['mode']}\n源推文：{switch(config['tweet'])}\n"
            f"官方预告：{switch(config['scheduled'])}\nAI 预测：{switch(config['watch'])}")


@sv.on_fullmatch(_names("codex重置", "codex重置状态", "codex重置了吗", "codex重置了吗?", "codex重置了吗？", "codex重置了没"))
async def show_current(bot: HoshinoBot, ev: CQEvent):
    overview = await _get_overview(bot, ev)
    if overview:
        messages = await build_messages(None, overview, storage.groups.get(ev.group_id))
        await send_first_ok(lambda m: bot.send(ev, m), messages)


@sv.on_fullmatch(_names("codex重置记录", "codex重置历史"))
async def show_history(bot: HoshinoBot, ev: CQEvent):
    overview = await _get_overview(bot, ev)
    if not overview:
        return
    lines = [f"{content.format_time(n.time)}  {'备用' if n.banked else '常规'}" for n in overview.history[:10]]
    await bot.send(ev, f"最近的 Codex 重置（共 {overview.status.total} 次，{settings.TIMEZONE_NAME}）\n" + "\n".join(lines)
                   if lines else "暂时无法获取重置记录，请稍后再试")


@sv.on_fullmatch(_names("订阅codex重置"))
async def subscribe(bot: HoshinoBot, ev: CQEvent):
    if not await _require_admin(bot, ev):
        return
    if storage.groups.get(ev.group_id)["subscribed"]:
        await bot.send(ev, "本群已经订阅了 Codex 重置提醒")
        return
    if not storage.groups.subscribed():
        # 没有群订阅时不会检查网站, 记录已经过时, 从现在重新开始
        storage.state.data.clear()
        storage.state.save()
    storage.groups.update(ev.group_id, subscribed=True)
    await bot.send(ev, "订阅成功，有新的 Codex 重置时会推送到本群\n\n" + _describe(storage.groups.get(ev.group_id))
                   + "\n\n发送“codex重置设置”可以修改。当前状态如下：")
    await show_current(bot, ev)


@sv.on_fullmatch(_names("取消订阅codex重置", "退订codex重置"))
async def unsubscribe(bot: HoshinoBot, ev: CQEvent):
    if not await _require_admin(bot, ev):
        return
    if storage.groups.get(ev.group_id)["subscribed"]:
        storage.groups.update(ev.group_id, subscribed=False)
        await bot.send(ev, "已取消订阅 Codex 重置提醒")
    else:
        await bot.send(ev, "本群没有订阅 Codex 重置提醒")


_OPTION = re.compile(r"(图片|文字)(?:推送|模式)?|源?(推文|预告|预测)\s*打?(开|关)[启闭]?")
_OPTION_KEYS = {"推文": "tweet", "预告": "scheduled", "预测": "watch"}


def parse_options(text: str) -> Optional[dict]:
    """解析"文字 推文关 预测开"这样的设置, 含有无法识别的内容时返回 None"""
    if _OPTION.sub("", text).strip(" ,，、"):
        return None
    changes = {}
    for mode, name, switch in _OPTION.findall(text):
        changes.update({"mode": mode} if mode else {_OPTION_KEYS[name]: switch == "开"})
    return changes


@sv.on_prefix(_names("codex重置设置"))
async def configure(bot: HoshinoBot, ev: CQEvent):
    changes = parse_options(ev.message.extract_plain_text())
    if changes and not await _require_admin(bot, ev):
        return
    if changes:
        storage.groups.update(ev.group_id, **changes)
    config = storage.groups.get(ev.group_id)
    if changes:
        await bot.send(ev, "设置已更新\n\n" + _describe(config))
        return
    await bot.send(ev, ("没有看懂这个设置\n\n" if changes is None else "")
                   + ("本群已订阅" if config["subscribed"] else "本群尚未订阅，发送“订阅codex重置”即可订阅")
                   + "\n" + _describe(config)
                   + "\n\n修改示例：\ncodex重置设置 文字\ncodex重置设置 推文关\ncodex重置设置 预告开 预测开")


@sv.on_fullmatch(_names("codex重置测试"))
async def test_push(bot: HoshinoBot, ev: CQEvent):
    if not await _require_admin(bot, ev):
        return
    overview = await _get_overview(bot, ev)
    if overview and overview.status.latest:
        messages = await build_messages(overview.status.latest, overview, storage.groups.get(ev.group_id))
        await send_first_ok(lambda m: bot.send(ev, m), messages)


# ---------- 定时检查和推送 ----------

# 一条推送最多尝试的轮数, 每轮间隔 POLL_SECONDS
MAX_TRIES = 5
_failures = 0
_paused_until = 0.0


async def detect():
    """检查网站, 把需要推送的内容放进 state 的 pending"""
    state, now = storage.state.data, _now()
    status = await source.get_status()
    fresh: List[Notice] = []
    if watcher.has_new_reset(state, status):
        try:
            history = await source.get_history()
        except SourceError:
            if "resets" not in state:  # 第一次运行必须取得完整历史, 否则之后会把旧的重置当成新的
                raise
            history = []
        complete = bool(history)
        if all(n.id != status.latest.id for n in history):
            history = [status.latest, *history]
        fresh += watcher.check_resets(state, history, now, complete)
    fresh += watcher.check_scheduled(state, status.scheduled, now)
    fresh += watcher.check_watch(state, status.watch, now)
    for notice in fresh:
        groups = [gid for gid in storage.groups.subscribed()
                  if notice.kind == "reset" or storage.groups.get(gid)[notice.kind]]
        sv.logger.info(f"发现新的 {notice.kind}: {notice.url}, 将推送到 {len(groups)} 个群")
        if groups:
            state.setdefault("pending", []).append({"notice": notice.to_json(), "groups": groups, "tries": 0})
    storage.state.save()


async def deliver(item: dict):
    notice = Notice.from_json(item["notice"])
    if watcher.outdated(notice, _now()):
        sv.logger.warning(f"推送已过时, 不再发送: {notice.url}")
        item["groups"] = []
        return
    overview = await source.get_overview(max_age=settings.POLL_SECONDS / 2, logger=sv.logger)
    # 换成刚获取的内容, 其中带有翻译
    for current in (overview.status.scheduled, overview.status.watch, overview.status.latest, *overview.history):
        if current and (current.kind, current.id) == (notice.kind, notice.id):
            notice = current._replace(updated=notice.updated)
            break
    configs = {gid: storage.groups.get(gid) for gid in item["groups"]}
    if (item["tries"] == 1 and notice.official and not notice.translation
            and any(config["tweet"] for config in configs.values())):
        return  # 翻译通常比推文晚一点出现, 等一轮

    online = await sv.get_enable_groups()  # {群号: [机器人QQ号]}
    built = {}
    for gid, config in configs.items():
        if config["subscribed"] and sv.check_enabled(gid):
            if gid not in online:
                continue  # 暂时无法发送, 下一轮再试
            key = (config["mode"], config["tweet"])
            if key not in built:
                built[key] = await build_messages(notice, overview, config)
            self_id = random.choice(online[gid])
            if not await send_first_ok(
                    lambda m: sv.bot.send_group_msg(self_id=self_id, group_id=gid, message=m), built[key]):
                continue
            sv.logger.info(f"已向群 {gid} 推送 {notice.url}")
            await asyncio.sleep(1)
        item["groups"].remove(gid)
        storage.state.save()


async def check():
    global _failures, _paused_until
    # QQ 端未连接时不检查, 否则新的重置会因无法发送而丢失
    if not storage.groups.subscribed() or not hoshino.get_self_ids():
        return
    if time.time() >= _paused_until:
        try:
            await detect()
            _failures = 0
        except SourceError as e:
            _failures += 1
            pause = max(e.retry_after, min(60 * 2 ** _failures, 1800))
            _paused_until = time.time() + pause
            sv.logger.error(f"检查重置失败, {pause:.0f} 秒后再试: {e}")
    pending = storage.state.data.get("pending", [])
    for item in list(pending):
        item["tries"] += 1
        try:
            await deliver(item)
        except SourceError as e:
            sv.logger.error(f"获取推送所需的数据失败: {e}")
        except Exception as e:
            sv.logger.exception(e)
        if item["groups"] and item["tries"] >= MAX_TRIES:
            sv.logger.error(f"多次尝试后仍无法推送到群 {item['groups']}, 放弃 {item['notice']['url']}")
            item["groups"] = []
        if not item["groups"]:
            pending.remove(item)
        storage.state.save()


# 直接使用 scheduler: sv.scheduled_job 每次执行都会写两条日志, 这里执行得太频繁
@nonebot.scheduler.scheduled_job("interval", seconds=settings.POLL_SECONDS, jitter=5, coalesce=True,
                                  misfire_grace_time=30)
async def codex_resets_job():
    try:
        await check()
    except Exception as e:
        sv.logger.exception(e)

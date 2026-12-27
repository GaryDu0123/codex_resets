"""对比前后两次的数据, 找出需要推送的变化。不涉及网络和文件, 便于测试。

state 的内容:
    resets     {id: 公布时间}  已经见过的重置
    scheduled  {"id", "due"}   最近一条预告
    watch      {"id", "strong", "active"}  最近一条预测
"""
from datetime import datetime, timedelta
from typing import List, Optional

from . import settings
from .source import Notice, Status, parse_time

# 网站先记录"观测到重置", 之后又补上官方推文时, 同一次重置的 id 会改变。
# 历史上两次重置最短相隔 12 小时, 因此旧 id 消失、同时在相近时间出现新 id 的视为同一次
SAME_RESET = timedelta(hours=3)
# 预告时间的变化小于这个值时不再次推送
MINOR_CHANGE = timedelta(minutes=30)
MAX_SEEN = 200


def outdated(notice: Notice, now: datetime) -> bool:
    if notice.kind == "reset":
        return now - notice.time > timedelta(hours=settings.MAX_AGE_HOURS)
    return bool(notice.due and notice.due <= now)


def has_new_reset(state: dict, status: Status) -> bool:
    return bool(status.latest) and status.latest.id not in state.get("resets", {})


def check_resets(state: dict, history: List[Notice], now: datetime, complete: bool = True) -> List[Notice]:
    """返回新的重置, 从旧到新。第一次运行时只记录, 不推送。complete 表示 history 是否为完整历史"""
    first_run = "resets" not in state
    seen = state.setdefault("resets", {})
    current = {n.id for n in history}
    missing = {i: parse_time(t) for i, t in seen.items() if i not in current} if complete else {}
    fresh = []
    for notice in sorted(history, key=lambda n: n.time):
        if notice.id in seen:
            continue
        seen[notice.id] = notice.time.isoformat()
        replaced = next((i for i, t in missing.items() if abs(notice.time - t) < SAME_RESET), None)
        if replaced:
            del missing[replaced], seen[replaced]
        elif not first_run and not outdated(notice, now):
            fresh.append(notice)
    for old in sorted(seen, key=seen.get)[:-MAX_SEEN]:
        del seen[old]
    return fresh


def check_scheduled(state: dict, notice: Optional[Notice], now: datetime) -> List[Notice]:
    first_run, old = "scheduled" not in state, state.setdefault("scheduled", {})
    if not notice:
        return []
    old_due = parse_time(old.get("due"))
    same = old.get("id") == notice.id
    if same and (notice.due == old_due or not notice.due or (old_due and abs(notice.due - old_due) < MINOR_CHANGE)):
        return []
    state["scheduled"] = {"id": notice.id, "due": notice.due.isoformat() if notice.due else None}
    return [] if first_run or outdated(notice, now) else [notice._replace(updated=same)]


def check_watch(state: dict, notice: Optional[Notice], now: datetime) -> List[Notice]:
    """一段连续的预测只推送一次, 除非升级为强烈迹象"""
    first_run, old = "watch" not in state, state.setdefault("watch", {})
    if not notice:
        state["watch"] = {**old, "active": False}
        return []
    continued = old.get("active") or old.get("id") == notice.id
    upgraded = notice.strong and not old.get("strong")
    state["watch"] = {"id": notice.id, "active": True,
                      "strong": notice.strong or bool(continued and old.get("strong"))}
    return [] if first_run or (continued and not upgraded) or outdated(notice, now) else [notice]

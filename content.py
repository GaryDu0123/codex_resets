"""把数据整理成要展示的内容, 图片和文字共用, 保证两种形式的信息一致"""
from datetime import datetime, timedelta
from typing import List, NamedTuple, Optional

import pytz

from . import settings
from .source import AUTHOR, Notice, Overview

TZ = pytz.timezone(settings.TIMEZONE)
_PACIFIC = pytz.timezone("America/Los_Angeles")  # 推文中的时间都是太平洋时间, 附上便于对照


class Gauge(NamedTuple):
    fill: float  # 刻度环点亮的比例
    value: str
    label: str


class Fact(NamedTuple):
    name: str
    value: str
    note: str = ""


class Stat(NamedTuple):
    name: str
    value: str
    unit: str


class Content(NamedTuple):
    scene: str  # 背景: dawn 常规重置 / gold 备用重置 / night 预告 / haze 预测 / day 当前状态
    tag: str
    kind: str
    title: str
    lead: str
    note: str
    gauge: Gauge
    facts: List[Fact]
    stats: List[Stat]
    tweet: Optional[Notice]
    history: List[Notice]
    scheduled: Optional[Notice]
    now: datetime

    @property
    def tweet_label(self) -> str:
        return {"reset": "源推文", "scheduled": "预告推文", "watch": "相关推文"}[self.tweet.kind]


# ---------- 时间 ----------

def format_time(t: datetime) -> str:
    t = t.astimezone(TZ)
    return f"{t.month}月{t.day}日 周{'一二三四五六日'[t.weekday()]} {t:%H:%M}"


def _zones(t: datetime) -> str:
    p = t.astimezone(_PACIFIC)
    return f"{settings.TIMEZONE_NAME}，太平洋时间为 {p.month}月{p.day}日 {p:%H:%M}"


def ago(t: datetime, now: datetime) -> str:
    minutes = (now - t).total_seconds() / 60
    if minutes < 1:
        return "刚刚"
    if minutes < 59.5:
        return f"{minutes:.0f} 分钟前"
    if minutes < 36 * 60:
        return f"{minutes / 60:.0f} 小时前"
    return f"{minutes / 1440:.1f} 天前"


def within(t: Optional[datetime], now: datetime) -> str:
    if not t:
        return "时间待定"
    minutes = (t - now).total_seconds() / 60
    if minutes <= 0:
        return "已到预计时间"
    if minutes < 59.5:
        return f"约 {max(minutes, 1):.0f} 分钟内"
    if minutes < 48 * 60:
        return f"约 {minutes / 60:.0f} 小时内"
    return f"约 {minutes / 1440:.0f} 天内"


def _span(delta: timedelta) -> tuple:
    hours = delta.total_seconds() / 3600
    return (f"{hours:.1f}", "小时") if hours < 24 else (f"{hours / 24:.1f}", "天")


def _type(notice: Notice) -> str:
    return "备用重置" if notice.banked else "常规重置"


def _due(notice: Notice) -> str:
    return f"{format_time(notice.due)} 前" if notice.due else "具体时间待公布"


# ---------- 各部分内容 ----------

def _stats(overview: Overview, now: datetime, notice: Optional[Notice] = None) -> List[Stat]:
    status, history = overview
    result = [Stat("累计重置", str(status.total), "次")]
    if history:
        index = next((i for i, n in enumerate(history) if notice and n.id == notice.id), None)
        if index is not None and index + 1 < len(history):
            result.append(Stat("距上一次", *_span(history[index].time - history[index + 1].time)))
        else:
            recent = sum(now - n.time < timedelta(days=30) for n in history)
            result.append(Stat("近 30 天", str(recent), "次"))
    if status.avg_days:
        result.append(Stat("平均间隔", f"{status.avg_days:.1f}", "天"))
    if len(history) > 1:
        longest = max(a.time - b.time for a, b in zip(history, history[1:]))
        result.append(Stat("最长等待", *_span(longest)))
    return result


def _next_fact(scheduled: Notice, now: datetime) -> Fact:
    zone = f"{settings.TIMEZONE_NAME}，" if scheduled.due else ""
    return Fact("下次预告", _due(scheduled), f"{zone}{within(scheduled.due, now)}，{_type(scheduled)}")


def _last_fact(overview: Overview, now: datetime) -> List[Fact]:
    last = overview.status.latest
    if not last:
        return []
    return [Fact("上次重置", format_time(last.time), f"{settings.TIMEZONE_NAME}，{ago(last.time, now)}，{_type(last)}")]


def _reset(notice: Notice, overview: Overview, now: datetime) -> dict:
    facts = [Fact("公布时间" if notice.official else "观测时间", format_time(notice.time), _zones(notice.time))]
    if notice.banked:
        facts.append(Fact("使用方法", "Codex 应用「个人资料 → 用量」", "或在命令行中输入 /usage，请在过期前使用"))
    if not notice.official:
        facts.append(Fact("消息来源", "codex-resets.com 观测", "暂无官方推文"))
    if overview.status.scheduled:
        facts.append(_next_fact(overview.status.scheduled, now))
    return dict(
        scene="gold" if notice.banked else "dawn",
        tag="已确认" if notice.official else "网站观测",
        title="可用重置 +1" if notice.banked else "额度已重置",
        lead="需手动使用，不会自动恢复用量" if notice.banked else "用量自动恢复，无需操作",
        gauge=Gauge(1, "+1", "备用重置") if notice.banked else Gauge(1, "100%", "额度"),
        facts=facts,
        stats=_stats(overview, now, notice),
    )


def _scheduled(notice: Notice, overview: Overview, now: datetime) -> dict:
    elapsed = 0.0
    if notice.due and notice.due > notice.time:
        elapsed = (now - notice.time) / (notice.due - notice.time)
    return dict(
        scene="night",
        tag="预告有更新" if notice.updated else "官方预告",
        title="即将发放" if notice.banked else "即将重置",
        lead=f"预计 {_due(notice)}" if notice.due else _due(notice),
        note=_zones(notice.due) if notice.due else "",
        gauge=Gauge(min(max(elapsed, 0), 1), within(notice.due, now), ""),
        facts=[
            Fact("生效方式", "到账后需手动使用" if notice.banked else "到时用量自动恢复",
                 "预告不代表已完成，确认后会再次推送"),
            *_last_fact(overview, now),
        ],
        stats=_stats(overview, now),
    )


def _watch(notice: Notice, overview: Overview, now: datetime) -> dict:
    level = "强烈迹象" if notice.strong else "有迹象"
    known = notice.chance is not None
    return dict(
        scene="haze",
        tag="AI 预测",
        kind=level,
        title="可能即将重置",
        lead=f"预计 {_due(notice)}" if notice.due else "预计时间未知",
        note=_zones(notice.due) if notice.due else "",
        gauge=Gauge(notice.chance / 100, f"{notice.chance}%", "概率") if known else Gauge(0, level, ""),
        facts=[
            Fact("预测依据", "网站用 AI 分析推文得出", "不是官方承诺，仅供参考"),
            *_last_fact(overview, now),
        ],
        stats=_stats(overview, now),
    )


def _current(overview: Overview, now: datetime) -> dict:
    status = overview.status
    last, facts = status.latest, []
    if status.scheduled:
        facts.append(_next_fact(status.scheduled, now))
    else:
        facts.append(Fact("下次预告", "暂无"))
    if status.watch:
        watch = status.watch
        chance = "" if watch.chance is None else f"，概率 {watch.chance}%"
        due = f"预计{settings.TIMEZONE_NAME} {_due(watch)}" if watch.due else "预计时间未知"
        facts.append(Fact("AI 预测", ("强烈迹象" if watch.strong else "有迹象") + chance, f"{due}，仅供参考"))
    fill = (now - last.time) / timedelta(days=status.avg_days) if last and status.avg_days else 0
    return dict(
        scene="day",
        tag="当前状态",
        kind=f"上次{_type(last)}" if last else "Codex 重置",
        title=ago(last.time, now) if last else "暂无记录",
        lead=format_time(last.time) if last else "",
        note=_zones(last.time) if last else "",
        gauge=Gauge(min(fill, 1), f"{status.avg_days:.1f}天" if status.avg_days else "—", "平均间隔"),
        facts=facts,
        stats=_stats(overview, now),
    )


def build(notice: Optional[Notice], overview: Overview, now: datetime, show_tweet: bool) -> Content:
    """notice 为要推送的消息, None 表示查询当前状态"""
    if notice is None:
        fields = _current(overview, now)
        tweet = overview.status.scheduled or overview.status.latest
    else:
        fields = {"reset": _reset, "scheduled": _scheduled, "watch": _watch}[notice.kind](notice, overview, now)
        tweet = notice
    return Content(**{
        "kind": _type(notice) if notice else "",
        "note": "",
        "tweet": tweet if show_tweet and tweet and tweet.official else None,
        "history": overview.history,
        "scheduled": notice if notice and notice.kind == "scheduled" else overview.status.scheduled,
        "now": now,
        **fields,
    })


def to_text(content: Content) -> str:
    c = content
    if c.scene == "day":
        lines = [f"【Codex】{c.kind}：{c.title}", c.lead]
    else:
        lines = [f"【Codex】{c.title}", f"{c.kind}，{c.lead}"]
        if c.scene == "night" and c.scheduled.due:
            lines[-1] += f"，{c.gauge.value}"
        elif c.scene == "haze" and c.gauge.label:
            lines[-1] += f"，概率 {c.gauge.value}"
    lines += [c.note, ""] if c.note else [""]
    lines += [f"{f.name}：{f.value}" + (f"（{f.note}）" if f.note else "") for f in c.facts]
    lines.append("，".join(f"{s.name} {s.value} {s.unit}" for s in c.stats))
    if c.tweet:
        lines += ["", f"{c.tweet_label} @{AUTHOR}", shorten(c.tweet.text)]
        if c.tweet.translation:
            lines.append("译文：" + shorten(c.tweet.translation))
        lines.append(c.tweet.url)
    return "\n".join(lines)


def shorten(text: str, limit: int = 280) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "…"

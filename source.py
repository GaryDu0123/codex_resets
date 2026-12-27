"""从 codex-resets.com 获取数据。接口文档: https://codex-resets.com/api/docs"""
import asyncio
import html
import re
import time
from datetime import datetime
from typing import Any, Dict, List, NamedTuple, Optional

import httpx

from . import settings

SITE = "https://codex-resets.com"
AUTHOR = "thsottiaux"
_STATUS = "/api/v1/status"
_HISTORY = "/api/v1/resets?limit=100"
# 网页自己使用的接口, 不在文档中, 只用来取推文的中文翻译。它失效时不影响其他功能
_LOCALIZED = "/api/resets?locale=zh-CN"
_AVATAR = "/thsottiaux-avatar.jpg"

_TWEET_ID = re.compile(r"/status/(\d+)")


class SourceError(Exception):
    """获取数据失败"""

    def __init__(self, message: str, retry_after: float = 0):
        super().__init__(message)
        self.retry_after = retry_after


class Notice(NamedTuple):
    """一次重置(reset)、一条官方预告(scheduled)或一条网站预测(watch)"""
    kind: str
    id: str
    time: datetime                  # 公布或观测到的时间
    text: str
    url: str
    official: bool                  # False 表示由网站自行观测到, 没有对应的官方推文
    banked: bool = False            # True 为备用重置, False 为常规重置
    due: Optional[datetime] = None  # 预告: 最晚何时重置; 预测: 截止时间
    strong: bool = False            # 预测: 是否为强烈迹象
    chance: Optional[int] = None    # 预测: 概率(0~100)
    translation: str = ""
    updated: bool = False           # 预告: 是否为修改时间后的再次推送

    def to_json(self) -> dict:
        return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in self._asdict().items()}

    @classmethod
    def from_json(cls, data: dict) -> "Notice":
        return cls(**{**data, "time": parse_time(data["time"]), "due": parse_time(data["due"])})


class Status(NamedTuple):
    latest: Optional[Notice]
    scheduled: Optional[Notice]
    watch: Optional[Notice]
    total: int
    avg_days: Optional[float]


class Overview(NamedTuple):
    status: Status
    history: List[Notice]  # 从新到旧; 获取失败时为空


def parse_time(value: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def clean(text: Optional[str]) -> str:
    """去掉推文中的 t.co 短链接, 它们只指向配图或被引用的推文"""
    text = re.sub(r"\s*https://t\.co/\S+", "", html.unescape(text or ""))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _notice(kind: str, raw: Optional[dict]) -> Optional[Notice]:
    if not raw:
        return None
    url = raw["source"].get("url") or SITE
    match = _TWEET_ID.search(url)
    return Notice(
        kind=kind,
        # 预测没有 id 字段, 以推文区分
        id=str(raw.get("id") or (match.group(1) if match else raw["observed_at"])),
        time=parse_time(raw.get("announced_at") or raw["observed_at"]),
        text=clean(raw["text"]),
        url=url,
        official=raw["source"]["type"] == "x_post",
        banked=raw.get("reset_type") == "banked",
        due=parse_time(raw.get("scheduled_for") or raw.get("expires_at")),
        strong=raw.get("level") == "strong",
        chance=raw.get("reset_chance_percent"),
    )


# ---------- 请求 ----------

class _Cached(NamedTuple):
    time: float
    etag: str
    data: Any


_cache: Dict[str, _Cached] = {}


async def _request(path: str, headers: Optional[dict] = None) -> httpx.Response:
    try:
        async with httpx.AsyncClient(proxy=settings.PROXY_URL or None, timeout=20) as client:
            resp = await client.get(SITE + path, headers={"User-Agent": "HoshinoBot codex_resets", **(headers or {})})
    except httpx.HTTPError as e:
        raise SourceError(f"无法连接 codex-resets.com: {e!r}") from e
    if resp.status_code not in (200, 304):
        wait = resp.headers.get("Retry-After", "")
        raise SourceError(f"codex-resets.com 返回 HTTP {resp.status_code}", float(wait) if wait.isdigit() else 0)
    return resp


async def _get_json(path: str, max_age: float) -> Any:
    """max_age 秒内获取过就直接用缓存, 否则带上 ETag 询问内容是否有变化"""
    old = _cache.get(path)
    if old and time.monotonic() - old.time < max_age:
        return old.data
    resp = await _request(path, {"If-None-Match": old.etag} if old and old.etag else None)
    try:
        data = old.data if resp.status_code == 304 else resp.json()
    except ValueError as e:
        raise SourceError(f"codex-resets.com 返回的不是 JSON: {e!r}") from e
    _cache[path] = _Cached(time.monotonic(), resp.headers.get("ETag") or (old.etag if old else ""), data)
    return data


async def get_status(max_age: float = 0) -> Status:
    data = await _get_json(_STATUS, max_age)
    try:
        data = data["data"]
        return Status(
            latest=_notice("reset", data["latest_reset"]),
            scheduled=_notice("scheduled", data["scheduled_reset"]),
            watch=_notice("watch", data["active_watch"]),
            total=data["stats"]["total"],
            avg_days=data["stats"]["avg_interval_days"],
        )
    except (KeyError, TypeError, ValueError) as e:
        raise SourceError(f"无法识别状态接口的返回内容: {e!r}") from e


async def get_history(max_age: float = 0) -> List[Notice]:
    """全部重置, 从新到旧"""
    items: List[Notice] = []
    path = _HISTORY
    try:
        for _ in range(10):  # 每页 100 条
            page = await _get_json(path, max_age)
            items += [_notice("reset", raw) for raw in page["data"]]
            if not page["pagination"]["has_more"]:
                break
            path = f"{_HISTORY}&cursor={page['pagination']['next_cursor']}"
    except (KeyError, TypeError, ValueError) as e:
        raise SourceError(f"无法识别历史接口的返回内容: {e!r}") from e
    return sorted(items, key=lambda n: n.time, reverse=True)


async def get_translations(max_age: float = 0) -> Dict[str, str]:
    """推文 id -> 中文翻译"""
    data = await _get_json(_LOCALIZED, max_age)
    try:
        items = [*data["events"], data.get("scheduled"), data.get("watch")]
        return {str(i["tweet_id"]): clean(i.get("display_text")) for i in items if i and i.get("tweet_id")}
    except (KeyError, TypeError, AttributeError) as e:
        raise SourceError(f"无法识别翻译接口的返回内容: {e!r}") from e


def translate(notice: Optional[Notice], translations: Dict[str, str]) -> Optional[Notice]:
    text = translations.get(notice.id, "") if notice else ""
    return notice._replace(translation=text) if text and text != notice.text else notice


async def get_overview(max_age: float = 0, logger=None) -> Overview:
    """当前状态加上历史和翻译。后两者只是补充信息, 获取失败时留空"""
    status, history, translations = await asyncio.gather(
        get_status(max_age), get_history(max_age), get_translations(max_age), return_exceptions=True)
    if isinstance(status, Exception):
        raise status
    for extra in (history, translations):
        if isinstance(extra, Exception) and logger:
            logger.warning(f"部分信息获取失败: {extra}")
    history = [] if isinstance(history, Exception) else history
    translations = {} if isinstance(translations, Exception) else translations
    # 历史接口的缓存时间更长, 可能还没有最新一次重置
    if status.latest and all(n.id != status.latest.id for n in history):
        history = [status.latest, *history] if history else []
    return Overview(
        status._replace(**{k: translate(getattr(status, k), translations) for k in ("latest", "scheduled", "watch")}),
        [translate(n, translations) for n in history],
    )


async def get_avatar() -> bytes:
    resp = await _request(_AVATAR)
    if not resp.headers.get("Content-Type", "").startswith("image/"):
        raise SourceError("返回的内容不是图片")
    return resp.content

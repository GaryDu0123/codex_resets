"""用 Pillow 把 Content 画成图片, 不需要浏览器。背景由 tools/make_scenes.py 预先生成"""
import math
import os
import re
from datetime import timedelta
from functools import lru_cache
from io import BytesIO
from typing import List, NamedTuple, Optional, Tuple

import matplotlib
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .content import TZ, Content
from .source import AUTHOR

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
W, MARGIN = 1080, 72
HERO = 900  # 背景图高度
S = 2       # 以 2 倍尺寸绘制再缩小, 文字和线条更平滑


class Theme(NamedTuple):
    ground: str  # 信息区底色, 与背景图最底部的颜色一致
    panel: str   # 推文卡片底色
    line: str
    dim: str     # 次要文字
    dark: str    # 太阳上的文字
    sun: Tuple[int, int]  # 刻度环的圆心


THEMES = {
    "dawn": Theme("#0a2226", "#13302f", "#24454a", "#93b5b4", "#0f3f49", (852, 512)),
    "gold": Theme("#20120a", "#321f12", "#4a301e", "#c9ac8f", "#6b3410", (852, 512)),
    "night": Theme("#090d1f", "#151b36", "#28305a", "#9aa4cf", "#121b45", (782, 690)),
    "haze": Theme("#190d22", "#2a1937", "#45305a", "#bea5c9", "#5a2a63", (852, 512)),
    "day": Theme("#0a1b30", "#132a45", "#284566", "#97b4d2", "#174f8c", (852, 512)),
}
INK = "#f2f6f5"
# 两种重置在所有图片中颜色固定, 已在以上各底色上检查过对比度和色盲可辨识度
REGULAR, BANKED = "#00a888", "#d28e05"


# ---------- 字体 ----------

_FONTS = {
    "regular": os.path.join(ASSETS, "fonts", "NotoSansSC-Regular.ttf"),
    "bold": os.path.join(ASSETS, "fonts", "NotoSansSC-Bold.ttf"),
    "black": os.path.join(ASSETS, "fonts", "NotoSansSC-Black.ttf"),
    "mono": os.path.join(ASSETS, "fonts", "JetBrainsMonoNL-Bold.ttf"),
}
# 自带字体缺字时依次使用
_FALLBACK = [
    _FONTS["regular"],
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/malgun.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    os.path.join(matplotlib.get_data_path(), "fonts", "ttf", "DejaVuSans.ttf"),
]
_EMOJI = [
    "C:/Windows/Fonts/seguiemj.ttf",
    "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
    "/usr/share/fonts/noto/NotoColorEmoji.ttf",
]
_IS_EMOJI = re.compile("[\u2600-\u27bf\u2b00-\u2bff\U0001f000-\U0001faff]")
_EMOJI_MODIFIER = re.compile("[\ufe0e\ufe0f\u200d\u20e3\U0001f3fb-\U0001f3ff]")


@lru_cache(maxsize=None)
def _chars(path: str) -> frozenset:
    if not os.path.exists(path):
        return frozenset()
    with TTFont(path, fontNumber=0, lazy=True) as font:
        return frozenset(font.getBestCmap())


@lru_cache(maxsize=None)
def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


@lru_cache(maxsize=8192)
def _face(style: str, char: str) -> Optional[str]:
    """能显示该字符的字体文件, 都不能显示时返回 None"""
    code = ord(char)
    if code in _chars(_FONTS[style]):
        return _FONTS[style]
    for path in (_EMOJI if _IS_EMOJI.match(char) else []) + _FALLBACK:
        if code in _chars(path):
            return path
    return None


def _runs(text: str, style: str) -> List[Tuple[str, str]]:
    """按所用字体分段, emoji 单独成段, 无法显示的字符被忽略"""
    runs: List[Tuple[str, str]] = []
    for char in _EMOJI_MODIFIER.sub("", text):
        face = _face(style, char)
        if face is None:
            continue
        if runs and runs[-1][0] == face and face not in _EMOJI:
            runs[-1] = (face, runs[-1][1] + char)
        else:
            runs.append((face, char))
    return runs


@lru_cache(maxsize=256)
def _emoji(path: str, char: str, size: int) -> Image.Image:
    # NotoColorEmoji 是点阵字体, 只有 109 这一种字号, 所以统一画大再缩小
    img = Image.new("RGBA", (150, 150))
    ImageDraw.Draw(img).text((75, 75), char, font=_font(path, 109), anchor="mm", embedded_color=True)
    return img.resize((size, size), Image.LANCZOS)


def measure(text: str, size: float, style: str = "regular") -> float:
    px = int(size * S)
    return sum(px * 1.25 if face in _EMOJI else _font(face, px).getlength(part)
               for face, part in _runs(text, style)) / S


def fit(text: str, size: int, width: float, style: str) -> int:
    """把字号缩小到不超过指定宽度"""
    return min(size, int(size * width / max(measure(text, size, style), 1)))


_TOKEN = re.compile(r"[A-Za-z0-9\u00c0-\u024f'’@#$%&/:.,!?;_~+=()\-]+|\s|.")
_NO_START = "，。、；：？！…）》」』】〉”’·%％"
_NO_END = "（《「『【〈“‘"


def wrap(text: str, size: float, width: float, max_lines: int, style: str = "regular") -> List[str]:
    lines: List[str] = []
    for paragraph in text.split("\n"):
        tokens: List[str] = []
        for token in _TOKEN.findall(paragraph):
            # 标点不出现在行首或行尾: 与相邻的字合并
            if tokens and (token in _NO_START or tokens[-1][-1] in _NO_END):
                tokens[-1] += token
            else:
                tokens.append(token)
        line = ""
        for token in tokens:
            if measure(line + token, size, style) <= width:
                line += token
                continue
            if line.strip():
                lines.append(line.rstrip())
            line = token.lstrip()
            while measure(line, size, style) > width:  # 单个词超过一行, 只能从中间断开
                cut = next(i for i in range(len(line), 0, -1) if i == 1 or measure(line[:i], size, style) <= width)
                lines.append(line[:cut])
                line = line[cut:]
        lines.append(line.rstrip())
    shown = lines[:max_lines]
    while shown and not shown[-1]:
        shown.pop()
    if any(lines[len(shown):]):
        last = shown[-1]
        while measure(last + "…", size, style) > width:
            last = last[:-1]
        shown[-1] = last.rstrip(" ，。、,.") + "…"
    return shown


# ---------- 绘图 ----------

class Painter:
    """坐标和尺寸都是缩小后的像素。不传入图片时只用于计算排版高度, 不绘制"""

    def __init__(self, img: Optional[Image.Image] = None):
        self.img = img
        self.draw = ImageDraw.Draw(img) if img else None

    def text(self, x: float, y: float, text: str, size: float, color: str = INK, style: str = "regular",
             align: str = "left"):
        """y 为基线位置"""
        if not self.img:
            return
        px = int(size * S)
        pos = x * S - {"left": 0, "center": 0.5, "right": 1}[align] * measure(text, size, style) * S
        for face, part in _runs(text, style):
            if face in _EMOJI:
                icon = _emoji(face, part, int(px * 1.25))
                self.img.paste(icon, (int(pos), int(y * S - px * 1.02)), icon)
                pos += px * 1.25
                continue
            font = _font(face, px)
            self.draw.text((int(pos), int(y * S)), part, fill=color, font=font, anchor="ls")
            pos += font.getlength(part)

    def rect(self, x0: float, y0: float, x1: float, y1: float, color: str, radius: float = 0, outline: float = 0):
        if not self.img:
            return
        box = [int(v * S) for v in (x0, y0, x1, y1)]
        box[2], box[3] = box[2] - 1, box[3] - 1
        if outline:
            self.draw.rounded_rectangle(box, int(radius * S), outline=color, width=int(outline * S))
        else:
            self.draw.rounded_rectangle(box, int(radius * S), fill=color)

    def line(self, y: float, color: str, x0: float = MARGIN, x1: float = W - MARGIN):
        self.rect(x0, y, x1, y + 1, color)

    def mask(self, x: float, y: float, mask: Image.Image, color: str, alpha: float = 1):
        if self.img:
            self.img.paste(color, (int(x * S), int(y * S)), mask if alpha == 1 else mask.point(lambda v: v * alpha))


def _ticks(radius: float, length: float, width: float, angles: List[float]) -> Image.Image:
    """一圈刻度的遮罩; 角度从正上方开始顺时针计算"""
    k = S * 4
    half = radius + length + width
    img = Image.new("L", (int(half * 2 * k),) * 2)
    draw = ImageDraw.Draw(img)
    r = width * k / 2
    for angle in angles:
        dx, dy = math.sin(math.radians(angle)), -math.cos(math.radians(angle))
        ends = [((half + dx * d) * k, (half + dy * d) * k) for d in (radius, radius + length)]
        draw.line(ends, fill=255, width=int(width * k))
        for x, y in ends:
            draw.ellipse((x - r, y - r, x + r, y + r), fill=255)
    return img.resize((int(half * 2 * S),) * 2, Image.BOX)


def _gauge(p: Painter, c: Content, theme: Theme):
    """太阳外圈的刻度环。预告的太阳还在山后, 只有上半圈"""
    cx, cy = theme.sun
    rising = c.scene == "night"
    radius, length, width = (200, 24, 5) if rising else (132, 20, 4.5)
    angles = [-90 + i * 6 for i in range(31)] if rising else [i * 6 for i in range(60)]
    lit = round(c.gauge.fill * len(angles))
    offset = radius + length + width
    for part, alpha in ((angles[lit:], 0.32), (angles[:lit], 1)):
        if part:
            p.mask(cx - offset, cy - offset, _ticks(radius, length, width, part), "#ffffff", alpha)
    if rising:
        size = fit(c.gauge.value, 44, 236, "bold")
        p.text(cx, cy - 122, c.gauge.value, size, "#ffffff", "bold", "center")
    else:
        size = fit(c.gauge.value, 68, 164, "black")
        p.text(cx, cy + (size * 0.36 if not c.gauge.label else 12), c.gauge.value, size, theme.dark, "black", "center")
        p.text(cx, cy + 52, c.gauge.label, 27, theme.dark, "bold", "center")


def _layer(scene: str, name: str) -> Image.Image:
    with Image.open(os.path.join(ASSETS, "scenes", f"{scene}_{name}")) as img:
        return img.resize((W * S, HERO * S), Image.BICUBIC)


def _shadow(p: Painter, draw_text):
    """文字背后的柔和暗影, 避免与云重叠时看不清"""
    big = Image.new("RGB", (W * S, 480 * S))
    draw_text(Painter(big))
    mask = big.convert("L").reduce(4).filter(ImageFilter.GaussianBlur(9))
    p.mask(0, 0, mask.resize(big.size, Image.BICUBIC), "#000000", 0.42)


def _hero(p: Painter, c: Content, theme: Theme):
    p.img.paste(_layer(c.scene, "sky.jpg"), (0, 0))
    _gauge(p, c, theme)
    land = _layer(c.scene, "land.webp")
    p.img.paste(land, (0, 0), land)

    title = fit(c.title, 146, 780, "black")

    def texts(q: Painter):
        q.text(MARGIN, 168, c.kind, 38, "#ffffff", "bold")
        q.text(MARGIN - title * 0.05, 316, c.title, title, "#ffffff", "black")
        q.text(MARGIN, 394, c.lead, 40, "#ffffff", "bold")
        q.text(MARGIN, 442, c.note, 27, "#ffffff")

    _shadow(p, texts)
    texts(p)

    p.mask(MARGIN - 2, 52, _ticks(9, 6, 2.4, [i * 30 for i in range(12)]), "#ffffff")
    p.text(MARGIN + 46, 81, "Codex 重置提醒", 31, "#ffffff", "bold")
    width = measure(c.tag, 28, "bold") + 44
    chip = Image.new("L", (int(width * S), 52 * S))
    ImageDraw.Draw(chip).rounded_rectangle((0, 0, chip.width - 1, chip.height - 1), 26 * S, fill=255)
    p.mask(W - MARGIN - width, 44, chip, "#ffffff", 0.2)
    p.text(W - MARGIN - width / 2, 80, c.tag, 28, "#ffffff", "bold", "center")


def _facts(p: Painter, c: Content, theme: Theme, y: float) -> float:
    left = MARGIN + 176
    for i, fact in enumerate(c.facts):
        if i:
            p.line(y, theme.line)
        p.text(MARGIN, y + 62, fact.name, 30, theme.dim)
        p.text(left, y + 62, fact.value, fit(fact.value, 38, W - MARGIN - left, "bold"), INK, "bold")
        y += 84
        for text in wrap(fact.note, 28, W - MARGIN - left, 2):
            p.text(left, y + 22, text, 28, theme.dim)
            y += 40
        y += 12
    return y


def _stats(p: Painter, c: Content, theme: Theme, y: float) -> float:
    stats = [s for s in c.stats if s.name != c.gauge.label]
    p.line(y, theme.line)
    column = (W - 2 * MARGIN) / len(stats)
    for i, stat in enumerate(stats):
        x = MARGIN + column * i
        p.text(x, y + 60, stat.name, 28, theme.dim)
        p.text(x, y + 124, stat.value, 58, INK, "bold")
        p.text(x + measure(stat.value, 58, "bold") + 8, y + 124, stat.unit, 28, theme.dim)
    return y + 160


def _rhythm(p: Painter, c: Content, theme: Theme, y: float) -> float:
    """最近 90 天每天一格, 有重置的日子画成长条; 14 天内的预告画成空心长条"""
    def color(notice):
        return BANKED if notice.banked else REGULAR

    today = c.now.astimezone(TZ).date()
    start = today - timedelta(days=89)
    recent = [n for n in reversed(c.history) if n.time.astimezone(TZ).date() >= start]
    marks = {}  # 日期 -> [(颜色, 空心线宽)]
    for notice in recent:
        marks.setdefault(notice.time.astimezone(TZ).date(), []).append((color(notice), 0))
    legend = [(BANKED, f"备用 {sum(n.banked for n in recent)} 次", 0),
              (REGULAR, f"常规 {sum(not n.banked for n in recent)} 次", 0)]
    days = 90
    if c.scheduled and c.scheduled.due:
        due = c.scheduled.due.astimezone(TZ).date()
        if today <= due <= today + timedelta(days=14):
            marks.setdefault(due, []).append((color(c.scheduled), 1.5))
            legend.insert(0, (color(c.scheduled), "预告", 1.5))
            days += (due - today).days

    p.line(y, theme.line)
    p.text(MARGIN, y + 60, "近 90 天", 28, theme.dim)
    x = W - MARGIN
    for fill, label, outline in legend:
        p.text(x, y + 60, label, 28, theme.dim, align="right")
        x -= measure(label, 28) + 15
        p.rect(x - 7, y + 36, x, y + 62, fill, 3.5, outline)
        x -= 38

    base, pitch = y + 172, (W - 2 * MARGIN) / days
    for i in range(days):
        day = start + timedelta(days=i)
        cx = MARGIN + pitch * (i + 0.5)
        group = marks.get(day, [])
        if not group:
            p.rect(cx - 1.5, base - 12, cx + 1.5, base, theme.line, 1.5)
        for k, (fill, outline) in enumerate(group):  # 同一天有多个时平分高度
            step = 75 / len(group)
            p.rect(cx - 3.5, base - step * (k + 1) + 3, cx + 3.5, base - step * k, fill, 3.5, outline)
        if day.day == 1 and 2 < i < 82:
            p.text(cx, base + 40, f"{day.month}月", 25, theme.dim, align="center")
        if day == today:
            p.text(min(cx, W - MARGIN - 25), base + 40, "今天", 25, theme.dim, align="center")
    return base + 70


def _avatar(data: Optional[bytes], size: int) -> Optional[Image.Image]:
    try:
        with Image.open(BytesIO(data or b"")) as img:
            face = img.convert("RGB").resize((size, size), Image.LANCZOS)
    except OSError:  # 没有头像或文件损坏
        return None
    circle = Image.new("L", (size * 4, size * 4))
    ImageDraw.Draw(circle).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    face.putalpha(circle.resize((size, size), Image.BOX))
    return face


def _tweet(p: Painter, c: Content, theme: Theme, y: float, avatar: Optional[bytes]) -> float:
    pad, inner = 40, W - 2 * MARGIN - 80
    x = MARGIN + pad
    text = wrap(c.tweet.text, 34, inner, 9)
    translation = wrap(c.tweet.translation, 34, inner, 9)
    height = 148 + 52 * len(text) + (52 * len(translation) + 44 if translation else 0) + 84
    p.rect(MARGIN, y, W - MARGIN, y + height, theme.panel, 30)

    p.rect(x, y + 36, x + 76, y + 112, theme.line, 38)
    face = _avatar(avatar, 76 * S) if p.img else None
    if face:
        p.img.paste(face, (int(x * S), int((y + 36) * S)), face)
    else:
        p.text(x + 38, y + 88, "T", 38, INK, "bold", "center")
    p.text(x + 96, y + 68, "Tibo", 32, INK, "bold")
    p.text(x + 96, y + 104, "@" + AUTHOR, 25, theme.dim, "mono")
    p.text(W - MARGIN - pad, y + 68, c.tweet_label, 27, theme.dim, align="right")

    y += 148
    for i, line in enumerate(text):
        p.text(x, y + 36 + 52 * i, line, 34)
    y += 52 * len(text)
    if translation:
        p.line(y + 21, theme.line, x, W - MARGIN - pad)
        y += 44
        for i, line in enumerate(translation):
            p.text(x, y + 36 + 52 * i, line, 34)
        y += 52 * len(translation)
    link = c.tweet.url.split("://")[-1]
    p.text(x, y + 48, link, fit(link, 22, inner, "mono"), theme.dim, "mono")
    return y + 84


def _body(p: Painter, c: Content, theme: Theme, avatar: Optional[bytes]) -> float:
    y = _facts(p, c, theme, HERO - 24)
    if c.stats:
        y = _stats(p, c, theme, y + 14)
    if c.history:
        y = _rhythm(p, c, theme, y + 8)
    if c.tweet:
        y = _tweet(p, c, theme, y + 24, avatar)
    p.text(MARGIN, y + 62, "数据来自 codex-resets.com", 25, theme.dim)
    now = c.now.astimezone(TZ)
    p.text(W - MARGIN, y + 62, f"{now.month}月{now.day}日 {now:%H:%M} 生成", 25, theme.dim, align="right")
    return y + 100


def render_card(content: Content, avatar: Optional[bytes] = None) -> bytes:
    theme = THEMES[content.scene]
    height = math.ceil(_body(Painter(), content, theme, avatar))
    img = Image.new("RGB", (W * S, height * S), theme.ground)
    p = Painter(img)
    _hero(p, content, theme)
    _body(p, content, theme, avatar)
    buffer = BytesIO()
    img.reduce(S).save(buffer, "JPEG", quality=92, subsampling=0)
    return buffer.getvalue()

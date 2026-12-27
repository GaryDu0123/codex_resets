"""生成推送图的背景(assets/scenes), 只在想修改背景时才需要运行:

    python make_scenes.py [场景名 ...]

每个场景分两层: 天空(jpg)和带透明通道的山(webp)。render.py 会在两层之间画刻度环,
所以环能被山挡住。山的最底部正好是 GROUND 颜色, 与下方的信息区无缝衔接。
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

W, H = 1080, 900
S = 2  # 超采样倍数
# render.py 在这些位置写字, 不放星星, 否则看起来像标点
TEXT_AREAS = [(60, 50, 350, 95), (840, 40, 1020, 100), (60, 130, 690, 460)]
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "scenes")


# ---------- 颜色: 在 OKLab 中插值, 渐变中段不会发灰 ----------

def _srgb(hex_color):
    return np.array([int(hex_color[i:i + 2], 16) for i in (1, 3, 5)], np.float32) / 255


def _to_oklab(rgb):
    lin = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    m1 = np.array([[0.4122214708, 0.5363325363, 0.0514459929],
                   [0.2119034982, 0.6806995451, 0.1073969566],
                   [0.0883024619, 0.2817188376, 0.6299787005]], np.float32)
    m2 = np.array([[0.2104542553, 0.7936177850, -0.0040720468],
                   [1.9779984951, -2.4285922050, 0.4505937099],
                   [0.0259040371, 0.7827717662, -0.8086757660]], np.float32)
    return np.cbrt(lin @ m1.T) @ m2.T


def _from_oklab(lab):
    m1 = np.array([[1, 0.3963377774, 0.2158037573],
                   [1, -0.1055613458, -0.0638541728],
                   [1, -0.0894841775, -1.2914855480]], np.float32)
    m2 = np.array([[4.0767416621, -3.3077115913, 0.2309699292],
                   [-1.2684380046, 2.6097574011, -0.3413193965],
                   [-0.0041960863, -0.7034186147, 1.7076147010]], np.float32)
    lin = np.clip((lab @ m1.T) ** 3 @ m2.T, 0, 1)
    return np.where(lin <= 0.0031308, lin * 12.92, 1.055 * lin ** (1 / 2.4) - 0.055)


def gradient(stops, t):
    """stops: [(位置, 颜色)]; t: 任意形状的 0~1 数组"""
    pos = [p for p, _ in stops]
    lab = _to_oklab(np.stack([_srgb(c) for _, c in stops]))
    xs = np.linspace(0, 1, 2048, dtype=np.float32)
    lut = _from_oklab(np.stack([np.interp(xs, pos, lab[:, i]) for i in range(3)], -1).astype(np.float32))
    return lut[np.clip(t * 2047, 0, 2047).astype(np.int32)].astype(np.float32)


# ---------- 噪声 ----------

def smooth(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def noise2(rng, w, h, cell_x, cell_y, octaves=5, gain=0.5):
    """0~1 的分形噪声; cell_x 远大于 cell_y 时呈水平拉丝状"""
    total, amp, norm = np.zeros((h, w), np.float32), 1.0, 0.0
    for _ in range(octaves):
        gw, gh = max(2, int(w / cell_x) + 3), max(2, int(h / cell_y) + 3)
        grid = Image.fromarray(rng.random((gh, gw), np.float32), "F")
        total += amp * np.asarray(grid.resize((w, h), Image.BICUBIC))
        norm += amp
        amp *= gain
        cell_x, cell_y = max(cell_x / 2, 1.5), max(cell_y / 2, 1.5)
    total /= norm
    lo, hi = np.percentile(total, (1, 99))
    return np.clip((total - lo) / (hi - lo), 0, 1)


def noise1(rng, n, cell, octaves, gain=0.5, ridged=False):
    xs = np.arange(n, dtype=np.float32)
    total, amp, norm = np.zeros(n, np.float32), 1.0, 0.0
    for _ in range(octaves):
        knots = rng.random(int(n / cell) + 4).astype(np.float32)
        pos = xs / cell
        i = pos.astype(int)
        f = pos - i
        f = f * f * (3 - 2 * f)
        v = knots[i] * (1 - f) + knots[i + 1] * f
        total += amp * ((1 - np.abs(2 * v - 1)) if ridged else v)
        norm += amp
        amp *= gain
        cell /= 2.1
    total /= norm
    return (total - total.min()) / (total.max() - total.min())


# ---------- 各层 ----------

def mix(base, color, alpha):
    if isinstance(color, str):
        color = _srgb(color)
    return base + (color - base) * alpha[..., None]


def screen(base, color, alpha):
    return 1 - (1 - base) * (1 - _srgb(color) * alpha[..., None])


def draw_pines(mask, profile, rng, height, spacing, x_range):
    """沿山脊线画针叶树剪影"""
    d = ImageDraw.Draw(mask)
    x = x_range[0]
    while x < x_range[1]:
        xi = int(min(max(x, 0), len(profile) - 1))
        ht = height * (0.45 + 0.75 * rng.random() ** 1.6)
        base = profile[xi] + ht * 0.12
        top, half = base - ht, ht * (0.15 + 0.05 * rng.random())
        tiers, left, right = 6, [], []
        for k in range(tiers):
            y0, y1 = top + ht * k / tiers, top + ht * (k + 1) / tiers
            left += [(x - half * k / tiers * 0.72, y0), (x - half * (k + 1) / tiers, y1)]
            right += [(x + half * k / tiers * 0.72, y0), (x + half * (k + 1) / tiers, y1)]
        d.polygon(left + right[::-1], fill=255)
        x += spacing * (0.35 + 1.3 * rng.random())


def make(name, cfg):
    rng = np.random.default_rng(cfg["seed"])
    w, h = W * S, H * S
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    sx, sy, sr = (v * S for v in cfg["sun"])
    dist = np.hypot(xx - sx, (yy - sy) * cfg.get("glow_squash", 1.0))

    # 天空
    horizon = cfg["horizon"] * S
    wobble = (noise2(rng, w, h, 900 * S, 220 * S, 3) - 0.5) * 0.05
    img = gradient(cfg["sky"], np.clip(yy / horizon + wobble, 0, 1))
    side = smooth(0, 900 * S, np.abs(xx - sx))
    img = mix(img, cfg["sky"][0][1], side * cfg.get("vignette", 0.35) * smooth(horizon * 1.1, 0, yy) ** 0.5)

    if cfg.get("stars"):
        n = cfg["stars"]
        px, py = rng.random(n) * w, rng.random(n) ** 1.3 * horizon * 0.9
        mag = rng.random(n) ** 7
        layer = Image.new("L", (w, h))
        d = ImageDraw.Draw(layer)
        for x, y, m in zip(px, py, mag):
            r = S * (0.5 + 1.7 * m)
            d.ellipse((x - r, y - r, x + r, y + r), fill=int(60 + 195 * m ** 0.5))
        band = np.exp(-((yy - (0.12 * h + 0.42 * xx)) / (120 * S)) ** 2)
        dust = noise2(rng, w, h, 260 * S, 90 * S, 6, 0.6)
        img = mix(img, cfg["cloud"][0], band * smooth(0.35, 1, dust) * 0.34)
        stars = np.asarray(layer, np.float32) / 255 * smooth(horizon, horizon * 0.55, yy)
        for x0, y0, x1, y1 in TEXT_AREAS:
            inside = [smooth(-30 * S, 0, d) for d in (xx - x0 * S, x1 * S - xx, yy - y0 * S, y1 * S - yy)]
            stars = stars * (1 - inside[0] * inside[1] * inside[2] * inside[3])
        img = mix(img, "#ffffff", stars)

    # 光晕用滤色叠加, 普通混合会让暖光在冷色天空上发灰
    glow, gain = cfg["glow"], cfg.get("glow_gain", 1)
    for radius, strength in ((520, 0.34), (270, 0.42), (150, 0.5)):
        img = screen(img, glow, np.exp(-(dist / (radius * S)) ** 1.5) * strength * gain)

    # 云: 靠近太阳的部分被照亮
    dark, lit, amount = cfg["cloud"]
    warp = (noise2(rng, w, h, 420 * S, 160 * S, 3) - 0.5) * 90 * S
    streak = noise2(rng, w, h, 760 * S, 46 * S, 6, 0.55)
    rows = np.clip(yy + warp, 0, h - 1).astype(np.int32)
    streak = np.take_along_axis(streak, rows, 0)
    env = np.exp(-((yy - cfg["cloud_y"] * S) / (cfg.get("cloud_h", 190) * S)) ** 2)
    density = smooth(0.46, 0.95, streak) * env * amount
    light = np.exp(-dist / (420 * S))[..., None]
    img = img + ((_srgb(dark) * (1 - light) + _srgb(lit) * light) - img) * density[..., None]

    # 太阳
    if sr:
        edge = cfg.get("sun_soft", 1.2) * S
        disc = smooth(sr + edge, sr - edge, np.hypot(xx - sx, yy - sy))
        img = mix(img, cfg["sun_color"], disc * cfg.get("sun_alpha", 1))
    sky = img

    # 山: 从远到近, 每层底部有雾
    layers = cfg["ridges"]
    # 透明区域也填上最远一层山的颜色, 否则有损压缩后山的边缘会渗出黑色
    land = np.broadcast_to(_srgb(layers[0][0]), sky.shape).astype(np.float32)
    alpha = np.zeros((h, w), np.float32)
    for i, (color, base, amp, cell, octaves, mist, pines) in enumerate(layers):
        prof = base * S - amp * S * noise1(rng, w, cell * S, octaves, cfg.get("rough", 0.5), cfg.get("ridged", False))
        mask = Image.fromarray(((yy > prof[None, :]) * 255).astype(np.uint8), "L")
        if pines:
            draw_pines(mask, prof, rng, pines[0] * S, pines[1] * S, (-20 * S, w + 20 * S))
        m = np.asarray(mask, np.float32) / 255
        depth = np.clip((yy - prof[None, :]) / (150 * S), 0, 1)
        fill = np.broadcast_to(_srgb(color), sky.shape).astype(np.float32)
        near_sun = np.exp(-((xx - sx) / (330 * S)) ** 2) * smooth(1, 0, depth) * mist * 0.55
        fill = mix(fill, cfg["glow"], near_sun)
        if i < len(layers) - 1:
            fog = noise2(rng, w, h, 520 * S, 70 * S, 4)
            fill = mix(fill, cfg["mist"], smooth(0.05, 1, depth) * mist * (0.65 + 0.35 * fog))
        land = land + (fill - land) * m[..., None]
        alpha = np.maximum(alpha, m)
    ground = _srgb(cfg["ground"])
    land = land + (ground - land) * smooth((H - 60) * S, (H - 4) * S, yy)[..., None]
    alpha = np.maximum(alpha, (yy > (H - 6) * S).astype(np.float32))

    # 缩小后加颗粒, 避免渐变出现色带
    def shrink(a):
        return a.reshape(H, S, W, S, -1).mean((1, 3))

    grain = rng.normal(0, 1, (H, W, 1)).astype(np.float32)
    sky8 = np.clip(shrink(sky) * 255 + grain * 2.4, 0, 255)
    a = shrink(alpha[..., None])
    land_px = np.where(a > 0.01, shrink(land * alpha[..., None]) / np.maximum(a, 0.01), shrink(land))
    fade = smooth(H - 6, H - 90, np.arange(H, dtype=np.float32))[:, None, None]
    land8 = np.clip(land_px * 255 + grain * 1.6 * fade, 0, 255)

    os.makedirs(OUT, exist_ok=True)
    Image.fromarray(sky8.round().astype(np.uint8)).save(
        os.path.join(OUT, f"{name}_sky.jpg"), quality=93, subsampling=0, optimize=True)
    rgba = np.concatenate([land8, a * 255], -1).round().astype(np.uint8)
    Image.fromarray(rgba, "RGBA").save(os.path.join(OUT, f"{name}_land.webp"), quality=92, method=6)


# ridges: (颜色, 基线y, 起伏高度, 起伏宽度, 细节层数, 雾的浓度, (树高, 树距) 或 None)
SCENES = {
    # 常规重置: 日出
    "dawn": dict(
        seed=11, sun=(852, 512, 104), horizon=690, ground="#0a2226",
        sky=[(0, "#0d3b46"), (0.34, "#1f6a70"), (0.62, "#63aa9c"), (0.84, "#f3d9a4"), (1, "#ffc487")],
        glow="#ffe2a6", sun_color="#fff4d8", cloud=("#4f9a94", "#fff0cf", 0.75), cloud_y=430, mist="#f6d6a6",
        ridges=[("#7fb3a4", 690, 120, 420, 5, 0.75, None),
                ("#4b8a84", 745, 130, 330, 6, 0.62, None),
                ("#286068", 805, 120, 300, 6, 0.42, (26, 13)),
                ("#123c43", 868, 100, 360, 5, 0.20, (52, 21)),
                ("#0a2226", 905, 70, 420, 4, 0.0, (88, 40))]),
    # 备用重置: 金色沙丘
    "gold": dict(
        seed=5, sun=(852, 512, 104), horizon=720, ground="#20120a", rough=0.32,
        sky=[(0, "#4a2110"), (0.36, "#9a4a17"), (0.66, "#e2922f"), (0.88, "#ffd483"), (1, "#ffe6ad")],
        glow="#ffdf94", sun_color="#fff3cf", cloud=("#b4601f", "#ffeec2", 0.6), cloud_y=400, mist="#ffcf82",
        ridges=[("#e2a04a", 705, 80, 620, 2, 0.55, None),
                ("#c17a2c", 760, 105, 560, 2, 0.45, None),
                ("#8b4b1b", 822, 110, 640, 2, 0.30, None),
                ("#4c2711", 880, 95, 700, 2, 0.12, None),
                ("#20120a", 925, 70, 760, 2, 0.0, None)]),
    # 预告: 黎明前, 太阳还在山后
    "night": dict(
        seed=23, sun=(782, 650, 0), horizon=740, ground="#090d1f", glow_gain=0.9, glow_squash=2.1, ridged=True, rough=0.42,
        sky=[(0, "#070a1c"), (0.36, "#121b45"), (0.66, "#3a4488"), (0.86, "#a586b4"), (1, "#ffc2a0")],
        glow="#ffc6a2", sun_color="#fff0dc", cloud=("#4a5aa8", "#ffd9c4", 0.45), cloud_y=530, cloud_h=110,
        mist="#8d83b8", stars=330, vignette=0.25,
        ridges=[("#5f62a0", 720, 150, 380, 6, 0.55, None),
                ("#3a4180", 775, 140, 300, 6, 0.42, None),
                ("#1f2757", 830, 120, 320, 6, 0.25, (24, 12)),
                ("#111737", 880, 90, 380, 5, 0.10, (48, 20)),
                ("#090d1f", 912, 60, 420, 4, 0.0, (80, 38))]),
    # 预测: 雾霭
    "haze": dict(
        seed=37, sun=(852, 512, 104), horizon=720, ground="#190d22",
        sky=[(0, "#26123c"), (0.36, "#612c6b"), (0.66, "#bd5f8b"), (0.88, "#f5ab9c"), (1, "#ffcfb3")],
        glow="#ffc3b0", glow_gain=0.8, sun_color="#ffe9dc", sun_soft=5, sun_alpha=0.93,
        cloud=("#8c4a86", "#ffe0d2", 0.95), cloud_y=470, cloud_h=230, mist="#f2b2b4",
        ridges=[("#c77f9c", 700, 90, 520, 3, 0.85, None),
                ("#97588a", 755, 100, 460, 4, 0.75, None),
                ("#62386d", 815, 100, 420, 4, 0.55, None),
                ("#371d47", 875, 90, 460, 4, 0.25, (40, 24)),
                ("#190d22", 915, 60, 480, 4, 0.0, (76, 44))]),
    # 查询状态: 晴天
    "day": dict(
        seed=52, sun=(852, 512, 104), horizon=700, ground="#0a1b30",
        sky=[(0, "#12457f"), (0.40, "#2f7cbf"), (0.72, "#86c0e0"), (1, "#e4f1ec")],
        glow="#f4fbf4", glow_gain=0.7, sun_color="#ffffff", cloud=("#8fc0de", "#ffffff", 0.85), cloud_y=430,
        cloud_h=170, mist="#d6e9ee",
        ridges=[("#8bb6d0", 690, 130, 400, 6, 0.70, None),
                ("#5488b0", 748, 125, 330, 6, 0.55, None),
                ("#2c5c88", 808, 110, 320, 6, 0.35, (26, 13)),
                ("#153656", 870, 95, 370, 5, 0.15, (50, 21)),
                ("#0a1b30", 908, 64, 420, 4, 0.0, (84, 40))]),
}

if __name__ == "__main__":
    for scene in sys.argv[1:] or SCENES:
        make(scene, SCENES[scene])
        print(scene)

"""EDA 卡片渲染：定位卡（按样图）/ 足迹卡 / 列表卡 / 榜单卡 / 详情卡

风格：深蓝灰地图底 + 白色道路与建筑块；底部深色信息条，右侧绿色竖条。
"""
from __future__ import annotations

import io
import math
import os
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import eda_map

C_INK = (10, 22, 33)
C_INK2 = (13, 28, 40)
C_BAR = (14, 30, 43)
C_WHITE = (244, 247, 252)
C_GREY = (206, 214, 225)
C_DIM = (150, 161, 177)
C_LINE = (58, 70, 86)
C_GREEN = (46, 204, 113)
C_GREEN2 = (54, 214, 124)
C_PANEL = (18, 26, 36)
C_AMBER = (226, 176, 92)
C_BLUE = (86, 156, 214)
C_RED = (214, 60, 62)
C_CYAN = (79, 169, 194)

_FONT = None


def bind_font(fn):
    """注入 official_main 的 _font(size, bold)"""
    global _FONT
    _FONT = fn


def F(size: int, bold: bool = False):
    if _FONT is not None:
        try:
            return _FONT(size, bold)
        except Exception:
            pass
    try:
        return ImageFont.truetype("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", size)
    except Exception:
        return ImageFont.load_default()


def tw(d, text, font):
    try:
        return d.textlength(str(text), font=font)
    except Exception:
        return len(str(text)) * font.size * 0.6


def ellipsis(d, text, font, maxw):
    s = str(text or "")
    if tw(d, s, font) <= maxw:
        return s
    while s and tw(d, s + "…", font) > maxw:
        s = s[:-1]
    return s + "…" if s else ""


def fit(d, text, size, maxw, bold=True, min_size=14):
    s = size
    while s > min_size and tw(d, str(text), F(s, bold)) > maxw:
        s -= 2
    return F(s, bold), s


def pill(d, x, y, text, font, fg=C_WHITE, bg=(10, 20, 30, 210),
         pad_x=20, pad_y=12, radius=12, border=None):
    w = tw(d, text, font) + pad_x * 2
    h = font.size + pad_y * 2
    d.rounded_rectangle([x, y, x + w, y + h], radius=radius, fill=bg,
                        outline=border or (255, 255, 255, 32), width=1)
    d.text((x + pad_x, y + pad_y - 2), text, font=font, fill=fg)
    return int(w), int(h)


def _avatar(url: str, size: int) -> Optional[Image.Image]:
    if not url:
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=12) as r:
            b = r.read()
        im = Image.open(io.BytesIO(b)).convert("RGBA")
        im = im.resize((size, size), Image.LANCZOS)
        return im
    except Exception:
        return None


def _round_img(im: Image.Image, size: int, radius: int, border=3) -> Image.Image:
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    out.paste(im, (0, 0), mask)
    if border:
        d = ImageDraw.Draw(out)
        d.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius,
                            outline=(255, 255, 255, 210), width=border)
    return out


def _arrow(size: int, heading: float) -> Image.Image:
    """绿色三角箭头（朝 heading 方向，0=北）"""
    S = size * 3
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx = cy = S / 2
    r = S * 0.40
    # 指向上方的细长三角
    pts = [(cx, cy - r), (cx + r * 0.42, cy + r * 0.72), (cx, cy + r * 0.34), (cx - r * 0.42, cy + r * 0.72)]
    d.polygon(pts, fill=C_GREEN + (255,))
    im = im.rotate(-heading, resample=Image.BICUBIC, center=(cx, cy))
    return im.resize((size, size), Image.LANCZOS)


def _marker(base: Image.Image, x: int, y: int, heading: float, r: int = 34):
    """白圆环 + 绿色光晕 + 箭头"""
    glow = Image.new("RGBA", (base.width, base.height), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([x - r - 16, y - r - 16, x + r + 16, y + r + 16], fill=(46, 204, 113, 46))
    glow = glow.filter(ImageFilter.GaussianBlur(10))
    base.alpha_composite(glow)
    d = ImageDraw.Draw(base)
    d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, 250),
              outline=(240, 244, 250, 255), width=3)
    d.ellipse([x - r + 5, y - r + 5, x + r - 5, y + r - 5], outline=(190, 200, 214, 200), width=2)
    ar = _arrow(int(r * 1.55), heading)
    base.alpha_composite(ar, (int(x - ar.width / 2), int(y - ar.height / 2)))


def render_location(w: int, h: int, zoom: int, gx: float, gy: float, heading: float,
                    nickname: str, status: str, country: str, city: str,
                    avatar_url: str, nearby: int, speed: str = "",
                    cache_dir: str = "", footer: str = "",
                    cities=None) -> Optional[Image.Image]:
    """样图式定位卡：全屏地图 + 玩家箭头 + 底栏信息"""
    try:
        lon, lat = eda_map.game_to_lnglat(gx, gy)
        m = eda_map.render_map(lon, lat, w, h, zoom, 2, cache_dir).convert("RGBA")
    except Exception:
        return None

    # 城市名标注
    if cities:
        try:
            ocx, ocy = eda_map.lnglat_to_px(lon, lat, zoom)
            dd = ImageDraw.Draw(m, "RGBA")
            f_city = F(23, True)
            by = h - 176
            for nm, cx, cy in cities:
                px, py = eda_map.lnglat_to_px(cx, cy, zoom)
                dx, dy = px - ocx + w / 2, py - ocy + h / 2
                if not (-30 < dx < w + 30 and 20 < dy < by - 20):
                    continue
                if abs(dx - w / 2) < 140 and abs(dy - by * 0.46) < 130:
                    continue
                dd.text((int(dx), int(dy)), nm, font=f_city, fill=(238, 242, 250, 232),
                        anchor="mm", stroke_width=2, stroke_fill=(38, 45, 60, 215))
        except Exception:
            pass

    # 顶部渐变压暗（自上而下淡出），避免遮挡地图
    veil = Image.new("RGBA", (w, 190), (0, 0, 0, 0))
    vd = ImageDraw.Draw(veil)
    for i in range(190):
        a = int(105 * (1 - i / 190.0) ** 1.6)
        vd.line([0, i, w, i], fill=(4, 12, 20, a))
    m.alpha_composite(veil, (0, 0))

    bar_h = 176
    bar_y = h - bar_h
    d = ImageDraw.Draw(m, "RGBA")
    d.rectangle([0, bar_y, w, h], fill=C_BAR + (242,))
    d.line([0, bar_y, w, bar_y], fill=(255, 255, 255, 52), width=1)

    # 玩家箭头（略高于底栏，靠画面上部三分之二处）
    _marker(m, w // 2, int((bar_y) * 0.46), heading, 39)
    d = ImageDraw.Draw(m, "RGBA")

    # 左上：附近玩家
    pill(d, 22, 20, "附近玩家:%d" % max(0, nearby), F(31, True))

    # 右下：行驶方向
    comp = _compass(heading)
    txt = ("正在向 %s 行驶" % comp) if not speed else ("%s · %s" % (comp, speed))
    f_dir = F(29, True)
    pw = tw(d, txt, f_dir) + 40
    pill(d, w - 22 - pw, bar_y - 78, txt, f_dir)

    # 底栏：头像
    pad = 34
    av_size = 104
    av_y = bar_y + 26
    av = _avatar(avatar_url, av_size * 2)
    if av is not None:
        av = av.resize((av_size, av_size), Image.LANCZOS)
        m.alpha_composite(_round_img(av, av_size, 14), (pad, av_y))
    else:
        d.rounded_rectangle([pad, av_y, pad + av_size, av_y + av_size], radius=14,
                            fill=(34, 48, 64, 255), outline=(255, 255, 255, 120), width=2)
        d.text((pad + av_size // 2, av_y + av_size // 2), (nickname or "?")[:1],
               font=F(40, True), fill=C_WHITE, anchor="mm")

    # 右缘绿条
    d.rounded_rectangle([w - 22, bar_y + 26, w - 14, h - 44], radius=4,
                        fill=C_GREEN + (255,))
    # 右侧国家 / 城市
    f_c, f_n = F(26, True), F(31, True)
    rx = w - 54
    d.text((rx, bar_y + 36), ellipsis(d, country or "-", f_c, 300), font=f_c,
           fill=C_GREY, anchor="ra")
    d.text((rx, bar_y + 84), ellipsis(d, city or "-", f_n, 380), font=f_n,
           fill=C_WHITE, anchor="ra")

    # 昵称 + 状态
    nx = pad + av_size + 24
    f_nick, _sz = fit(d, nickname or "-", 44, w - nx - 330)
    d.text((nx, bar_y + 26), nickname or "-", font=f_nick, fill=C_WHITE)
    f_st = F(27, True)
    d.ellipse([nx, bar_y + 96, nx + 17, bar_y + 113], fill=C_GREEN + (255,))
    d.text((nx + 28, bar_y + 89), ellipsis(d, status or "-", f_st, w - nx - 360),
           font=f_st, fill=C_GREY)

    if footer:
        d.text((pad, h - 26), footer, font=F(19), fill=(255, 255, 255, 105))
    return m.convert("RGB")


def bar_y_safe(h: int) -> int:
    return h - 176


def _compass(deg) -> str:
    names = ["正北", "东北", "正东", "东南", "正南", "西南", "正西", "西北"]
    try:
        v = float(deg) % 360
    except Exception:
        return "正北"
    return names[int((v + 22.5) // 45) % 8]


def render_track(w: int, h: int, zoom: int, pts: List[Tuple[float, float]],
                 title: str, subtitle: str, cache_dir: str = "") -> Optional[Image.Image]:
    """足迹卡：地图 + 轨迹线"""
    if not pts:
        return None
    gx = sum(p[0] for p in pts) / len(pts)
    gy = sum(p[1] for p in pts) / len(pts)
    # 取最后一个点作为中心更贴近“现在在哪”
    gx, gy = pts[-1]
    try:
        lon, lat = eda_map.game_to_lnglat(gx, gy)
        m = eda_map.render_map(lon, lat, w, h, zoom, 2, cache_dir).convert("RGBA")
    except Exception:
        return None
    d = ImageDraw.Draw(m, "RGBA")

    # 轨迹投影
    def to_px(p):
        lo, la = eda_map.game_to_lnglat(p[0], p[1])
        px, py = eda_map.lnglat_to_px(lo, la, zoom)
        cx, cy = eda_map.lnglat_to_px(lon, lat, zoom)
        return (w / 2 + (px - cx), h / 2 + (py - cy))

    xy = [to_px(p) for p in pts]
    if len(xy) > 1:
        k = max(1, len(xy) // 900)
        xy = xy[::k] + [xy[-1]]
        d.line(xy, fill=(46, 204, 113, 210), width=6, joint="curve")
        d.line(xy, fill=(120, 240, 170, 235), width=2, joint="curve")
        d.ellipse([xy[0][0] - 11, xy[0][1] - 11, xy[0][0] + 11, xy[0][1] + 11],
                  fill=(86, 156, 214, 240), outline=(255, 255, 255, 240), width=2)
        d.ellipse([xy[-1][0] - 14, xy[-1][1] - 14, xy[-1][0] + 14, xy[-1][1] + 14],
                  fill=(46, 204, 113, 245), outline=(255, 255, 255, 245), width=3)

    # 底部信息条
    bar_h = 132
    bar_y = h - bar_h
    d.rectangle([0, bar_y, w, h], fill=C_BAR + (240,))
    d.line([0, bar_y, w, bar_y], fill=(255, 255, 255, 46), width=1)
    f_t, _ = fit(d, title, 42, w - 120)
    d.text((34, bar_y + 26), title, font=f_t, fill=C_WHITE)
    d.text((34, bar_y + 84), subtitle, font=F(27), fill=C_GREY)

    pill(d, 22, 20, "足迹 %d 点" % len(pts), F(29, True))
    return m.convert("RGB")


# ------------------------------------------------------------------ 通用卡
def card_base(w: int, h: int, bg: Tuple[int, int, int] = C_INK) -> Image.Image:
    im = Image.new("RGBA", (w, h), bg + (255,))
    grad = Image.new("RGBA", (w, 300), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for i in range(300):
        k = (1 - i / 300.0) ** 1.4
        gd.line([0, i, w, i], fill=(int(bg[0] + 16 * k), int(bg[1] + 24 * k),
                                   int(bg[2] + 34 * k), 255))
    im.alpha_composite(grad, (0, 0))
    return im


def header(d, w: int, title: str, subtitle: str, accent=C_GREEN, tag: str = ""):
    d.rounded_rectangle([34, 42, 42, 100], radius=4, fill=accent + (255,))
    f_t, _ = fit(d, title, 52, w - 340)
    d.text((64, 40), title, font=f_t, fill=C_WHITE)
    if subtitle:
        d.text((66, 106), ellipsis(d, subtitle, F(27), w - 380), font=F(27), fill=C_DIM)
    if tag:
        f = F(26, True)
        pw = tw(d, tag, f) + 36
        d.rounded_rectangle([w - 34 - pw, 48, w - 34, 98], radius=12,
                            fill=(255, 255, 255, 20), outline=(255, 255, 255, 46), width=1)
        d.text((w - 34 - pw + 18, 57), tag, font=f, fill=C_GREY)


def footer_bar(d, w: int, h: int, note: str):
    d.line([34, h - 70, w - 34, h - 70], fill=(255, 255, 255, 26), width=1)
    d.text((34, h - 56), note, font=F(22), fill=(132, 144, 160))


def rows_card(w: int, rows: List[Tuple[str, str, Optional[str]]], title: str,
              subtitle: str = "", tag: str = "", cols: int = 1, note: str = "") -> Image.Image:
    """通用键值列表卡：rows = [(左标签, 右值, 右侧色)]"""
    row_h = 68
    pad = 34
    top = 176
    h = top + max(1, (len(rows) + (1 if cols == 2 else 0)) // (2 if cols == 2 else 1) * row_h) + 100
    im = card_base(w, h)
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov, "RGBA")
    header(d, w, title, subtitle, tag=tag)

    half = (w - pad * 2 - 28) / 2 if cols == 2 else w - pad * 2
    n_row = (len(rows) + (1 if cols == 2 else 0)) // 2 if cols == 2 else len(rows)
    for r in range(n_row):
        y = top + r * row_h
        if r % 2 == 0:
            d.rounded_rectangle([pad - 10, y, w - pad + 10, y + row_h - 6], radius=10,
                                fill=(255, 255, 255, 8))
        d.line([pad, y + row_h - 6, w - pad, y + row_h - 6], fill=(255, 255, 255, 16), width=1)

    for i, (lab, val, col) in enumerate(rows):
        cx = pad + (i % 2) * (half + 28) if cols == 2 else pad
        cy = top + (i // 2 if cols == 2 else i) * row_h
        f_lab, f_val = F(28), F(28, True)
        d.text((cx, cy + 16), ellipsis(d, str(lab), f_lab, half * 0.58), font=f_lab, fill=C_DIM)
        d.text((cx + half, cy + 15), ellipsis(d, str(val), f_val, half * 0.44), font=f_val,
               fill=(col or C_WHITE) + (255,) if len(col or C_WHITE) == 3 else (col or C_WHITE),
               anchor="ra")

    if note:
        footer_bar(d, w, h, note)
    return Image.alpha_composite(im, ov).convert("RGB")


def rank_card(w: int, items: List[Tuple[int, str, str, str]], title: str,
              subtitle: str = "", tag: str = "", note: str = "",
              accent=C_GREEN) -> Image.Image:
    """榜单卡：items = [(名次, 名字, 主值, 副值)]"""
    row_h = 88
    pad = 34
    top = 184
    h = top + max(1, len(items)) * row_h + 104
    im = card_base(w, h)
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov, "RGBA")
    header(d, w, title, subtitle, accent=accent, tag=tag)

    for i, (rk, name, val, sub) in enumerate(items):
        y = top + i * row_h
        d.rounded_rectangle([pad - 10, y, w - pad + 10, y + row_h - 10], radius=12,
                            fill=(255, 255, 255, 14) if i % 2 == 0 else (255, 255, 255, 6))
        # 名次徽章
        if rk <= 3:
            bc = C_GREEN if rk == 1 else C_AMBER if rk <= 3 else C_DIM
            d.rounded_rectangle([pad + 8, y + 16, pad + 56, y + 62], radius=10,
                                fill=(bc[0], bc[1], bc[2], 32), outline=bc + (90,), width=1)
            d.text((pad + 32, y + 39), str(rk), font=F(30, True), fill=bc + (255,), anchor="mm")
        else:
            d.text((pad + 32, y + 30), str(rk), font=F(28, True), fill=C_DIM + (255,), anchor="mm")
        # 名字
        f_n, _ = fit(d, name, 34, w - 620, True)
        d.text((pad + 78, y + 14), ellipsis(d, name, f_n, w - 600), font=f_n,
               fill=C_WHITE + (255,))
        if sub:
            d.text((pad + 78, y + 54), ellipsis(d, sub, F(22), w - 620), font=F(22),
                   fill=C_DIM + (255,))
        # 数值
        f_v = F(31, True)
        d.text((w - pad - 6, y + 22), val, font=f_v, fill=C_WHITE + (255,), anchor="ra")
    if note:
        footer_bar(d, w, h, note)
    return Image.alpha_composite(im, ov).convert("RGB")


def news_card(w: int, item: dict, tag: str = "") -> Image.Image:
    title = item.get("title") or "无标题"
    body = (item.get("content") or item.get("summary") or "").replace("\r", "")
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    lines = _wrap_text(probe, body, F(27), w - 100, 40)
    h = 330 + len(lines) * 44 + 96
    im = card_base(w, h)
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov, "RGBA")
    header(d, w, "车队新闻", "%s · %s" % (item.get("author") or "-",
                                    item.get("publishedAt") or "-"), tag=tag)
    f_t, _ = fit(d, title, 40, w - 90)
    d.text((44, 196), ellipsis(d, title, f_t, w - 90), font=f_t, fill=C_WHITE + (255,))
    d.line([44, 246, w - 44, 246], fill=(255, 255, 255, 26), width=1)
    y = 268
    for ln in lines:
        d.text((44, y), ln, font=F(27), fill=C_GREY + (255,))
        y += 44
    footer_bar(d, w, h, "TruckersMP · 车队新闻")
    return Image.alpha_composite(im, ov).convert("RGB")


def _wrap_text(d, text: str, font, maxw: int, max_lines: int) -> List[str]:
    out, cur = [], ""
    for para in str(text or "").split("\n"):
        cur = ""
        for ch in para:
            if tw(d, cur + ch, font) <= maxw:
                cur += ch
            else:
                out.append(cur)
                cur = ch
                if len(out) >= max_lines:
                    return out
        if cur:
            out.append(cur)
        if len(out) >= max_lines:
            return out
    return out[:max_lines]

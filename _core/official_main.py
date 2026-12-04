# -*- coding: utf-8 -*-
"""
CNTIR 查询机器人（纯 CN 版）
--------------------------------------------------------------------------
只做一件事：把 CNTIR（欧洲卡车模拟2 国内联机平台）的公开数据，做成 QQ 群里能用的查询机器人。
没有 TMP、没有计算器、没有签到、没有入群审核、没有欢迎语、没有推送 —— 只有 CN。

指令（不加前缀也行，加了也能认）：
  帮助 / 菜单
  状态 / 统计 / CNTIR
  服务器 / 服
  在线
  地图
  车队 [页码]        车队列表
  车队排名            按人数排
  车队详情 <ID>       单支车队
  找队 <关键词>
  活动 [ID]
  公告
  新闻 [序号]
  玩家 / 查询 <ID或名字>
  团队
  规则
  绑定 <CN编号> / 我的绑定 / 解绑

作者：豆包 | 数据来源：https://cntir.ltchedui.com
"""

import asyncio
import io
import json
import os
import re
import shutil
import sys
import time
import traceback
import urllib.parse
from datetime import datetime

try:
    import aiohttp
except ImportError:
    print("[错误] 缺少 aiohttp：pip install aiohttp")
    raise

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(BASE_DIR, "config.json")
LEGACY_DATA_DIR = os.path.join(BASE_DIR, "data")   # 旧版数据位置，仅用于一次性迁移


def _resolve_data_dir():
    """数据目录：优先用 AstrBot 的 data/plugin_data/astrbot_plugin_cn。"""
    env_dir = (os.environ.get("CN_DATA_DIR") or "").strip()
    if env_dir:
        return os.path.abspath(env_dir)
    try:
        from astrbot.core.utils.astrbot_path import get_astrbot_data_path

        root = get_astrbot_data_path()
        if root:
            return os.path.join(root, "plugin_data", "astrbot_plugin_cn")
    except Exception:
        pass
    return LEGACY_DATA_DIR


DATA_DIR = _resolve_data_dir()
LOG_DIR = os.path.join(DATA_DIR, "logs")
BIND_PATH = os.path.join(DATA_DIR, "bindings.json")



def _resolve_bind_file():
    """绑定名单固定存到 AstrBot 的 data 根目录，插件升级/重装都不碰这个文件。

    优先级：环境变量 CN_BIND_FILE > <AstrBot data>/cn_bindings.json > 插件内旧位置
    """
    env = (os.environ.get("CN_BIND_FILE") or "").strip()
    if env:
        return os.path.abspath(env)
    # 从插件自身位置反推：<data>/plugins/astrbot_plugin_cn/_core → <data>
    try:
        cand = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(BASE_DIR))))
        if os.path.isdir(os.path.join(cand, "plugins")):
            return os.path.join(cand, "cn_bindings.json")
    except Exception:
        pass
    try:
        from astrbot.core.utils.astrbot_path import get_astrbot_data_path

        root = get_astrbot_data_path()
        if root:
            return os.path.join(root, "cn_bindings.json")
    except Exception:
        pass
    return os.path.join(DATA_DIR, "bindings.json")


BIND_FILE = _resolve_bind_file()
BIND_TXT = os.path.join(os.path.dirname(BIND_FILE), "CN绑定名单.txt")


def _resolve_sign_file():
    """签到数据固定存到 AstrBot 的 data 根目录，插件升级/重装都不会清空。

    优先级：环境变量 CN_CHECKIN_FILE > <AstrBot data>/cn_checkin.json > 数据目录内旧位置
    """
    env = (os.environ.get("CN_CHECKIN_FILE") or "").strip()
    if env:
        return os.path.abspath(env)
    try:
        cand = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(BASE_DIR))))
        if os.path.isdir(os.path.join(cand, "plugins")):
            return os.path.join(cand, "cn_checkin.json")
    except Exception:
        pass
    try:
        from astrbot.core.utils.astrbot_path import get_astrbot_data_path

        root = get_astrbot_data_path()
        if root:
            return os.path.join(root, "cn_checkin.json")
    except Exception:
        pass
    return os.path.join(DATA_DIR, "checkin.json")


CHECKIN_FILE = _resolve_sign_file()
CHECKIN_TXT = os.path.join(os.path.dirname(CHECKIN_FILE), "CN签到名单.txt")


def _dump_checkin_txt(db):
    """把签到数据导出成看得懂的 txt（QQ <Tab> 连续 <Tab> 累计 <Tab> 最近日期）。"""
    try:
        os.makedirs(os.path.dirname(CHECKIN_TXT), exist_ok=True)
        with io.open(CHECKIN_TXT, "w", encoding="utf-8") as f:
            f.write("# CNTIR 签到名单：QQ号 <Tab> 连续天数 <Tab> 累计次数 <Tab> 最近签到日期\n")
            f.write("# 直接改这个文件保存即可，机器人下次读取会按新内容走\n")
            for k, v in sorted(db.items(), key=lambda x: str(x[0])):
                if not isinstance(v, dict):
                    continue
                f.write("%s\t%s\t%s\t%s\n" % (k, int(v.get("streak") or 0),
                                                int(v.get("total") or 0), v.get("last") or ""))
    except Exception:
        pass


def _parse_checkin_txt():
    """用户手工改过 txt 时，按 txt 重建签到数据。"""
    db = {}
    try:
        for line in io.open(CHECKIN_TXT, encoding="utf-8"):
            s0 = line.strip().replace("\t", " ")
            if not s0 or s0.startswith("#"):
                continue
            parts = s0.split()
            if len(parts) >= 2 and parts[0].isdigit():
                db[str(parts[0])] = {
                    "streak": int(parts[1]) if parts[1].isdigit() else 0,
                    "total": int(parts[2]) if len(parts) >= 3 and parts[2].isdigit() else 0,
                    "last": parts[3] if len(parts) >= 4 else "",
                }
    except Exception:
        pass
    return db


def load_checkin():
    """读签到数据；txt 比 json 新时以 txt 为准。"""
    try:
        if os.path.isfile(CHECKIN_TXT) and os.path.isfile(CHECKIN_FILE):
            if os.path.getmtime(CHECKIN_TXT) > os.path.getmtime(CHECKIN_FILE) + 0.5:
                d = _parse_checkin_txt()
                if d:
                    save_json(CHECKIN_FILE, d)
                    return d
    except Exception:
        pass
    d = load_json(CHECKIN_FILE, {})
    return d if isinstance(d, dict) else {}


def save_checkin(db):
    try:
        os.makedirs(os.path.dirname(CHECKIN_FILE), exist_ok=True)
        save_json(CHECKIN_FILE, db)
    except Exception:
        log("写签到数据失败：" + traceback.format_exc(limit=2))
    _dump_checkin_txt(db)


def _migrate_sign():
    """首次升级：把旧的 checkin.json 合到独立文件里，已有数据不覆盖。"""
    try:
        here = os.path.abspath(CHECKIN_FILE)
        cands = []
        for c in (os.path.join(DATA_DIR, "checkin.json"),
                  os.path.join(os.path.dirname(here), "plugin_data",
                               "astrbot_plugin_cn", "checkin.json")):
            if os.path.abspath(c) != here and os.path.isfile(c):
                cands.append(c)
        merged = {}
        for c in cands:
            d = load_json(c, {})
            if isinstance(d, dict):
                for k, v in d.items():
                    merged.setdefault(str(k), v)
        if merged and not os.path.exists(CHECKIN_FILE):
            os.makedirs(os.path.dirname(CHECKIN_FILE), exist_ok=True)
            save_json(CHECKIN_FILE, merged)
            log("签到数据已迁移到独立文件：%s（%d 条）" % (CHECKIN_FILE, len(merged)))
        txt_bad = False
        if os.path.exists(CHECKIN_TXT) and os.path.exists(CHECKIN_FILE):
            txt_bad = (os.path.getmtime(CHECKIN_TXT) > os.path.getmtime(CHECKIN_FILE) + 0.5
                       and not _parse_checkin_txt())
        if (not os.path.exists(CHECKIN_TXT)) or txt_bad:
            _dump_checkin_txt(load_checkin())
    except Exception:
        pass


def apply_paths(bind_file=None, checkin_file=None):
    """面板里改了名单/签到文件路径时，热替换全局路径（留空则保持默认）。"""
    global BIND_FILE, BIND_TXT, BIND_PATH, CHECKIN_FILE, CHECKIN_TXT, CHECKIN_PATH
    try:
        b = str(bind_file or "").strip()
        if b:
            BIND_FILE = os.path.abspath(b)
            BIND_TXT = os.path.join(os.path.dirname(BIND_FILE), "CN绑定名单.txt")
            BIND_PATH = BIND_FILE
        sc = str(checkin_file or "").strip()
        if sc:
            CHECKIN_FILE = os.path.abspath(sc)
            CHECKIN_TXT = os.path.join(os.path.dirname(CHECKIN_FILE), "CN签到名单.txt")
            CHECKIN_PATH = CHECKIN_FILE
    except Exception:
        pass


def _migrate_bind():
    """首次升级：把旧的 plugin_data/bindings.json 复制到独立文件，只补缺失。"""
    try:
        old = os.path.join(DATA_DIR, "bindings.json")
        if os.path.abspath(old) == os.path.abspath(BIND_FILE):
            return
        if not os.path.isfile(old):
            return
        if not os.path.exists(BIND_FILE):
            os.makedirs(os.path.dirname(BIND_FILE), exist_ok=True)
            shutil.copy2(old, BIND_FILE)
            log("绑定名单已迁移到独立文件：" + BIND_FILE)
        # 名单 txt 还没生成过就补一份，方便直接打开改
        if not os.path.exists(BIND_TXT):
            _dump_bind_txt(load_json(BIND_FILE, {}) or {})
    except Exception:
        pass


def _dump_bind_txt(b):
    """把绑定名单导出成看得懂的 txt，方便直接看/备份。"""
    try:
        os.makedirs(os.path.dirname(BIND_TXT), exist_ok=True)
        with io.open(BIND_TXT, "w", encoding="utf-8") as f:
            f.write("# CNTIR 绑定名单（QQ号 <Tab> CN编号，一行一个）\n")
            f.write("# 直接改这个文件保存即可，机器人下次查询会按新内容走\n")
            for k, v in sorted(b.items(), key=lambda x: str(x[0])):
                f.write("%s\t%s\n" % (k, v))
    except Exception:
        pass


def _parse_bind_txt():
    """用户手工改过 txt 时，按 txt 重建名单。"""
    b = {}
    try:
        for line in io.open(BIND_TXT, encoding="utf-8"):
            s0 = line.strip().replace("，", " ").replace(",", " ").replace("\t", " ")
            if not s0 or s0.startswith("#"):
                continue
            parts = s0.split()
            if len(parts) >= 2 and parts[1].isdigit():
                b[str(parts[0]).strip()] = parts[1]
    except Exception:
        pass
    return b


def load_bindings():
    """每次查询都从这个文件取编号；txt 比 json 新时以 txt 为准。"""
    try:
        if os.path.isfile(BIND_TXT) and os.path.isfile(BIND_FILE):
            if os.path.getmtime(BIND_TXT) > os.path.getmtime(BIND_FILE) + 0.5:
                b = _parse_bind_txt()
                if b:
                    save_json(BIND_FILE, b)
                    return b
    except Exception:
        pass
    try:
        b = load_json(BIND_FILE, {})
        return b if isinstance(b, dict) else {}
    except Exception:
        return {}


def save_bindings(b):
    try:
        os.makedirs(os.path.dirname(BIND_FILE), exist_ok=True)
        save_json(BIND_FILE, b)
    except Exception:
        log("写绑定名单失败：" + traceback.format_exc(limit=2))
    _dump_bind_txt(b)


BIND_PATH = BIND_FILE
MS_PATH = os.path.join(DATA_DIR, "milestone.json")
PUSH_PATH = os.path.join(DATA_DIR, "push_state.json")


def _migrate_legacy_data():
    """把旧版写在插件目录内的数据搬到数据目录，只补缺失文件，不覆盖新数据。"""
    try:
        if os.path.abspath(DATA_DIR) == os.path.abspath(LEGACY_DATA_DIR):
            return
        if not os.path.isdir(LEGACY_DATA_DIR):
            return
        for name in os.listdir(LEGACY_DATA_DIR):
            src = os.path.join(LEGACY_DATA_DIR, name)
            dst = os.path.join(DATA_DIR, name)
            if os.path.isfile(src) and not os.path.exists(dst):
                try:
                    shutil.copy2(src, dst)
                except Exception:
                    pass
    except Exception:
        pass

API_BASE = "https://cntir.ltchedui.com/api"
UA = "Lutu-Bot/1.0"
REFERER = "https://cntir.ltchedui.com/"
SITE = "https://cntir.ltchedui.com"
QQ_GROUP = "567883529"   # 官方交流群

MAX_LEN = 1800           # 单条消息上限，超了截断
CACHE_TTL = 60           # 接口缓存秒数

_cache = {}


# ============================ 小工具 ============================

def log(msg):
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = "{} [INFO] {}".format(stamp, msg)
    print(line, flush=True)
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with io.open(os.path.join(LOG_DIR, "bot.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def ensure_dirs():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)
    _migrate_legacy_data()
    _migrate_bind()
    _migrate_sign()


def load_json(path, default):
    try:
        with io.open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    tmp = path + ".tmp"
    with io.open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def ts(v):
    """时间戳 → 2026-11-28 18:30"""
    try:
        v = float(v)
        if v > 1e12:
            v /= 1000.0
        return datetime.fromtimestamp(v).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return "—"


def human_km(v):
    try:
        v = float(v)
        return "{:,.0f}".format(v)
    except Exception:
        return "—"


def clip(text, limit=MAX_LEN):
    if text is None:
        return ""
    text = str(text)
    if len(text) <= limit:
        return text
    return text[: limit - 30] + "\n…（内容太长，已截断，全文见 " + SITE + "）"


def strip_md(s):
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", s or "")
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"[#*>`_~]", "", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()



# ============================ 图片卡片（按桃雾配置 image_mode） ============================
try:
    from PIL import Image, ImageDraw, ImageFont
except Exception:
    Image = None

_FONT_CACHE = {}


def _fc_match(family):
    """用 fontconfig 查字体文件与 ttc 内索引，Linux / macOS 上取中文字体。"""
    try:
        import subprocess

        out = subprocess.check_output(
            ["fc-match", "-f", "%{file}|%{index}", family],
            stderr=subprocess.DEVNULL, timeout=5,
        ).decode("utf-8", "ignore").strip()
        if "|" in out:
            p, i = out.split("|", 1)
            if p and os.path.exists(p):
                return p, int(str(i).strip() or 0)
    except Exception:
        pass
    return None, 0


def _font(size, bold=False):
    key = (size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    f = None
    # 1) 全局唯一字体族：Noto Sans CJK SC（常规 / 粗体各一份）——所有卡片共用一套字形，
    #    不再按平台到处兜底换脸（1.9.5 起：删掉 msyh/simhei/simsun/PingFang/STHeiti/wqy/uming 等多路候选）
    for c in (("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc" if bold
               else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
              "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"):
        for idx in (2, 1, 0):
            try:
                f = ImageFont.truetype(c, size, index=idx)
                break
            except Exception:
                f = None
        if f is not None:
            break
    # 2) fontconfig 兜底：同一字体族（ttc 必须带正确索引，否则拿不到简体字形）
    if f is None:
        for fam in ("Noto Sans CJK SC", "Noto Sans SC"):
            q = fam + (":weight=bold" if bold else "")
            p, idx = _fc_match(q)
            if not p:
                continue
            try:
                f = ImageFont.truetype(p, size, index=idx)
                break
            except Exception:
                f = None
    # 3) 极端兜底（Windows 侧没装 Noto 时）：仅保留一个同族替身，维持字重语义
    if f is None:
        for c in (r"C:\Windows\Fonts\msyhbd.ttc" if bold else r"C:\Windows\Fonts\msyh.ttc",):
            try:
                f = ImageFont.truetype(c, size)
                break
            except Exception:
                f = None
    if f is None:
        f = ImageFont.load_default()
    _FONT_CACHE[key] = f
    return f


# ---- 小字号增实（1.8.5 起默认关闭）----
# 1px 同色描边会把细笔画的内部空隙填掉，屏幕上反而糊；这里保留开关，需要时再开。
_TEXT_STROKE_STRONG = False
try:
    _orig_text_draw = ImageDraw.ImageDraw.text

    if _TEXT_STROKE_STRONG:

        def _text_strong(self, xy, text, *args, **kwargs):
            f = kwargs.get("font")
            fill = kwargs.get("fill")
            if (f is not None and 16 <= getattr(f, "size", 99) <= 34
                    and "stroke_width" not in kwargs
                    and isinstance(fill, (tuple, list))):
                kwargs["stroke_width"] = 1
                kwargs["stroke_fill"] = fill
            return _orig_text_draw(self, xy, text, *args, **kwargs)

        ImageDraw.ImageDraw.text = _text_strong
except Exception:
    pass


FOOT_PT = 22          # 所有卡片页脚统一字号（乘以 _SS 后 ≈34px）
FOOT_PX_MENU = 29     # 菜单卡（1000 宽，非超采样）页脚字号（按 1000/1178 等比）
FOOT_COLOR = (152, 160, 175)   # 所有卡片页脚统一色

CARD_W = 920
PAD = 34
_SS = 1.55  # 高清超采样倍率（手机/电脑端 1:1 显示才清晰）
PLUGIN_NAME = "CNTIR查询"


def _wrap(draw, text, font, maxw):
    out = []
    for raw in str(text).split("\n"):
        if not raw.strip():
            out.append("")
            continue
        line = ""
        for ch in raw:
            try:
                w = draw.textlength(line + ch, font=font)
            except Exception:
                w = 0
            if w <= maxw:
                line += ch
            else:
                out.append(line)
                line = ch
        out.append(line)
    return out


def render_card(title, body):
    """把回复文本画成一张深色卡片（桃雾风格），返回 PNG 字节；失败返回 None"""
    if Image is None:
        return None
    try:
        S = _SS
        f = lambda x: int(x * S)
        W = f(CARD_W)
        pad = f(PAD)
        f_text = _font(f(27), True)
        probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
        inner = W - pad * 2
        lines = _wrap(probe, body, f_text, inner)
        lh = f(44)
        head = f(92)
        sub_h = 0
        h = f(14) + head + f(20) + sub_h + len(lines) * lh + pad + f(48)
        h = max(h, f(260))
        img = Image.new("RGB", (W, h), (12, 14, 20))
        d = ImageDraw.Draw(img)
        m = f(12)
        d.rounded_rectangle([m, m, W - m, h - m], radius=f(26), fill=(25, 29, 42))
        d.rounded_rectangle([m, m, W - m, m + head], radius=f(26), fill=(35, 41, 62))
        d.rectangle([m, m + head - f(26), W - m, m + head], fill=(35, 41, 62))
        # 顶栏：logo + 插件名
        _lw = _paste_brand(img, pad, m + f(24), f(40))
        _tx = pad + (_lw + f(16) if _lw else 0)
        _brand = _sani(title) if title else "查询结果"
        d.text((_tx, m + f(24) + f(20) - f(3)), _brand,
               font=_fit_title_font(d, _brand, f(42), W - pad - _tx - f(20)),
               fill=(244, 247, 252), anchor="lm")
        y = m + head + f(18)
        y += sub_h
        for ln in lines:
            d.text((pad, y), ln, font=f_text, fill=(226, 231, 246))
            y += lh
        if "数据来源" not in str(body):
            d.text((pad, h - f(14) - f(30)), "数据来源 cntir.ltchedui.com", font=_font(f(21)),
                   fill=(170, 179, 194))
        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=6)
        return buf.getvalue()
    except Exception:
        log("渲染卡片失败：" + traceback.format_exc(limit=2))
        return None


def _clean_card(png):
    """裁掉四周纯白边，并给整张图画一圈深色描边，避免 QQ 里出现白边"""
    try:
        im = Image.open(io.BytesIO(png)).convert("RGB")
        w, h = im.size
        px = im.load()
        def white_row(y):
            for x in range(0, w, 7):
                r, g, b = px[x, y]
                if r < 240 or g < 240 or b < 240:
                    return False
            return True
        def white_col(x):
            for y in range(0, h, 7):
                r, g, b = px[x, y]
                if r < 240 or g < 240 or b < 240:
                    return False
            return True
        top, bottom, left, right = 0, h - 1, 0, w - 1
        while top < h - 2 and white_row(top):
            top += 1
        while bottom > 2 and white_row(bottom):
            bottom -= 1
        while left < w - 2 and white_col(left):
            left += 1
        while right > 2 and white_col(right):
            right -= 1
        if (top, left, bottom, right) != (0, 0, h - 1, w - 1):
            im = im.crop((left, top, right + 1, bottom + 1))
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, im.width - 1, im.height - 1], outline=(11, 13, 17))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=90, subsampling=0, optimize=False)
        return buf.getvalue()
    except Exception:
        return png


async def send_card(session, group_openid, uid, msg_id, png, active=False):
    """先上传图片(base64)，再发 msg_type=7 的图片消息"""
    import base64
    if Image is not None and png:
        png = _clean_card(png)
    tok = await app_token(session)
    base = "https://api.sgroup.qq.com/v2"
    target = base + (("/groups/%s/files" % group_openid) if group_openid else ("/users/%s/files" % uid))
    hdr = {"Authorization": "QQBot " + tok, "Content-Type": "application/json"}
    b64 = base64.b64encode(png).decode()
    async with session.post(target, json={"file_type": 1, "file_data": b64, "srv_send_msg": False},
                            headers=hdr, timeout=aiohttp.ClientTimeout(total=30)) as r:
        up = await r.json(content_type=None)
    fi = (up or {}).get("file_info")
    if not fi:
        raise RuntimeError("上传图片失败 " + str(up)[:150])
    ep = base + (("/groups/%s/messages" % group_openid) if group_openid else ("/users/%s/messages" % uid))
    res = {}
    # 只发一张图：正文留空，避免 QQ 里多出一个空白气泡（白条）
    for content in ("", " "):
        _seq["n"] = (_seq["n"] + 1) % 1000000
        msg = {"msg_type": 7, "media": {"file_info": fi}, "content": content, "msg_seq": _seq["n"]}
        if msg_id and not active:
            msg["msg_id"] = msg_id
        async with session.post(ep, json=msg, headers=hdr, timeout=aiohttp.ClientTimeout(total=20)) as r:
            res = await r.json(content_type=None)
        if (res or {}).get("id") or (res or {}).get("timestamp"):
            return True
    raise RuntimeError("发图片失败 " + str(res)[:150])


def split_title(text):
    first = text.split("\n", 1)[0]
    if first.startswith("【") and first.endswith("】"):
        return first.strip("【】").strip(), text.split("\n", 1)[1] if "\n" in text else ""
    return None, text




# ------------------------ 桃雾 CN 插件同款：档案卡 / 菜单卡 ------------------------

def _bar(d, box, color, r=14):
    d.rounded_rectangle(box, radius=r, fill=(32, 36, 45))
    d.rounded_rectangle([box[0], box[1], box[0] + 6, box[3]], radius=2, fill=color)


IMG_BASE = "https://cntir.ltchedui.com"


_IMG_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
           "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


# ===== 图片本地缓存（plugins/cn_img_cache/<ID>/avatar.png、cover.jpg）=====
PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMG_CACHE = os.path.join(os.path.dirname(PLUGIN_ROOT), "cn_img_cache")
_IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif")


def _img_ext_of(body):
    """按文件头魔数判断图片类型（图床返回的 Content-Type 不可信，实测给的是
    application/x-www-form-urlencoded），识别不出就当作非图片丢弃。"""
    try:
        if not body or len(body) < 12:
            return None
        b = body[:16]
        if b[:8] == b"\x89PNG\r\n\x1a\n":
            return ".png"
        if b[:3] == b"\xff\xd8\xff":
            return ".jpg"
        if b[:6] in (b"GIF87a", b"GIF89a"):
            return ".gif"
        if b[:4] == b"RIFF" and body[8:12] == b"WEBP":
            return ".webp"
        if b[:2] == b"BM":
            return ".bmp"
    except Exception:
        pass
    return None


def _cache_read(kind, key):
    if not kind or key is None:
        return None
    for ext in _IMG_EXT:
        try:
            f = os.path.join(IMG_CACHE, str(key), kind + ext)
            if os.path.exists(f) and os.path.getsize(f) > 0:
                with open(f, "rb") as fh:
                    body = fh.read()
                if body:
                    return body
        except Exception:
            continue
    return None


def _cache_write(kind, key, body, ctype):
    if not (kind and key and body):
        return
    c = (ctype or "").lower()
    ext = _img_ext_of(body) or ".png"
    if ext == ".png" and ("jpeg" in c or "jpg" in c):
        ext = ".jpg"
    elif ext == ".png" and "webp" in c:
        ext = ".webp"
    try:
        d = os.path.join(IMG_CACHE, str(key))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, kind + ext), "wb") as fh:
            fh.write(body)
    except Exception:
        pass


async def fetch_img(session, path, kind=None, key=None):
    """取头像/封面：先读本地缓存 → 再走网络（UA + 跟随 307 + 重试）→ 成功即写缓存

    取图链路说明（重要）：
      数据接口 https://cntir.ltchedui.com/api/users/{id} 只返回 avatar/cover 的字符串路径
      （形如 /uploads/avatar/202611_xxx.png），接口本身不返回图片二进制。
      主域 /uploads/* 会 307 跳到图床 dl-cntir.ltchedui.com（又拍云 CDN），图片实体只在该 CDN。
      若该 CDN 在当前网络下不可达（HTTP/2 PROTOCOL_ERROR / 连接被断开），这里会返回 None，
      卡片自动退回“昵称首字”圆形占位，不影响其它字段渲染。
      取到过一次就会写进 data/plugins/cn_img_cache/<玩家ID|车队ID>/avatar.png|cover.jpg，
      之后即使 CDN 再次不可用也直接用本地缓存，不再走网络。
      注意：图床返回的 Content-Type 是 application/x-www-form-urlencoded（错误声明），
      所以这里不信任响应头，改用文件头魔数（PNG/JPG/GIF/WEBP/BMP）判定是否真图片。
    """
    if not path:
        return _cache_read(kind, key)
    cached = _cache_read(kind, key)
    if cached:
        return cached
    if session is None:
        return None
    p0 = str(path)
    urls = [p0] if p0.startswith("http") else [IMG_BASE + p0]
    hdr = {"User-Agent": _IMG_UA, "Referer": SITE + "/", "Accept": "image/*,*/*"}
    for url in urls:
        for _ in range(2):
            try:
                async with session.get(url, headers=hdr, allow_redirects=True,
                                       timeout=aiohttp.ClientTimeout(total=15)) as r:
                    if r.status != 200:
                        continue
                    ctype = (r.headers.get("Content-Type") or "").lower()
                    body = await r.read()
                    # 图床 Content-Type 不可信（实测 application/x-www-form-urlencoded），
                    # 以文件头魔数为准；HTML/JSON 之类会被识别为 None 而丢弃，不污染缓存
                    if not body or not _img_ext_of(body):
                        continue
                    _cache_write(kind, key, body, ctype)
                    return body
            except Exception:
                continue
    return None


def _hex_rgb(color, default=(238, 241, 246)):
    try:
        c = str(color or "").strip().lstrip("#")
        if len(c) == 3:
            c = "".join(ch * 2 for ch in c)
        if len(c) >= 6:
            return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))
    except Exception:
        pass
    return default



EMOJI_RANGES = ((0x1F000, 0x1FAFF), (0x2600, 0x27BF), (0x2B00, 0x2BFF), (0xFE00, 0xFE0F), (0x1F1E6, 0x1F1FF))


def _sani(text):
    """去掉字体里没有的 emoji / 装饰符，避免渲染成方块"""
    t = str(text if text is not None else "")
    out = []
    for ch in t:
        cp = ord(ch)
        if ch in ("\u200d", "\ufe0f"):
            continue
        if any(a <= cp <= b for a, b in EMOJI_RANGES):
            continue
        out.append(ch)
    return "".join(out)


INIT_COLORS = ((64, 158, 255), (255, 96, 128), (255, 170, 60), (90, 200, 140),
               (160, 120, 245), (60, 190, 210), (232, 96, 120), (120, 160, 255))


def _init_color(name):
    try:
        return INIT_COLORS[sum(ord(c) for c in str(name)) % len(INIT_COLORS)]
    except Exception:
        return INIT_COLORS[0]

_BRAND_CACHE = {}


def _brand_logo(h):
    """CNTIR 官方 logo（透明底），按高度缩放；失败返回 None"""
    if Image is None:
        return None
    key = int(h)
    if key in _BRAND_CACHE:
        return _BRAND_CACHE[key]
    try:
        base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "assets", "cntir-logo.png")
        src = Image.open(base).convert("RGBA")
        w = max(1, int(round(src.width * key / float(src.height))))
        out = src.resize((w, key), Image.LANCZOS)
    except Exception:
        out = None
    _BRAND_CACHE[key] = out
    return out


def _paste_brand(img, x, y, h):
    """在 (x, y) 贴入 CNTIR logo，返回实际宽度；贴不上返回 0"""
    lg = _brand_logo(h)
    if lg is None:
        return 0
    img.paste(lg, (int(x), int(y)), lg)
    return lg.width


def _fit_title_font(draw, text, size, maxw, min_size=22):
    """标题按可用宽度自动降字号"""
    while size > min_size:
        ft = _font(size, True)
        if draw.textlength(_sani(text), font=ft) <= maxw:
            return ft
        size -= 2
    return _font(min_size, True)


def _circle_img(data, size, bg=None):
    try:
        im = Image.open(io.BytesIO(data)).convert("RGBA")
        w0, h0 = im.size
        side = min(w0, h0)
        im = im.crop(((w0 - side) // 2, (h0 - side) // 2, (w0 - side) // 2 + side, (h0 - side) // 2 + side))
        im = im.resize((size, size), Image.LANCZOS)
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).ellipse([0, 0, size, size], fill=255)
        alpha = im.split()[-1]
        from PIL import ImageChops
        real_mask = ImageChops.multiply(alpha, mask)
        out = im.convert("RGB").copy()
        out.putalpha(real_mask)
        if bg is not None:
            base = Image.new("RGB", (size, size), bg)
            base.paste(out, (0, 0), out)
            base.putalpha(mask)
            out = base
        return out
    except Exception:
        return None


def _square_img(data, size, radius=8, bg=None):
    """正方形头像：居中裁方，小圆角"""
    try:
        im = Image.open(io.BytesIO(data)).convert("RGBA")
        w0, h0 = im.size
        side = min(w0, h0)
        im = im.crop(((w0 - side) // 2, (h0 - side) // 2,
                      (w0 - side) // 2 + side, (h0 - side) // 2 + side))
        im = im.resize((size, size), Image.LANCZOS)
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            [0, 0, size - 1, size - 1], radius=max(2, int(radius * size / 100.0)), fill=255)
        from PIL import ImageChops
        alpha = im.split()[-1]
        real_mask = ImageChops.multiply(alpha, mask)
        out = im.convert("RGB").copy()
        out.putalpha(real_mask)
        if bg is not None:
            base = Image.new("RGB", (size, size), bg)
            base.paste(out, (0, 0), out)
            base.putalpha(mask)
            out = base
        return out
    except Exception:
        return None


def _cover_img(data, w, h):
    try:
        im = Image.open(io.BytesIO(data)).convert("RGB")
        scale = max(w / im.width, h / im.height)
        im = im.resize((int(im.width * scale) + 1, int(im.height * scale) + 1), Image.LANCZOS)
        left = (im.width - w) // 2
        top = (im.height - h) // 2
        return im.crop((left, top, left + w, top + h))
    except Exception:
        return None


def _contain_img(data, w, h):
    """等比完整缩放（不裁切），不足处补深色底"""
    try:
        im = Image.open(io.BytesIO(data)).convert("RGB")
        scale = min(w / im.width, h / im.height)
        im = im.resize((int(im.width * scale) + 1, int(im.height * scale) + 1), Image.LANCZOS)
        bg = Image.new("RGB", (w, h), (12, 13, 17))
        bg.paste(im, ((w - im.width) // 2, (h - im.height) // 2))
        return bg
    except Exception:
        return None

def _fill_img(data, W, H):
    """按 cover 方式铺满（等比放大后居中裁切），避免封面两侧留黑边"""
    im = Image.open(io.BytesIO(data)).convert("RGB")
    r = max(W / float(im.width), H / float(im.height))
    nw, nh = max(W, int(round(im.width * r))), max(H, int(round(im.height * r)))
    im = im.resize((nw, nh), Image.LANCZOS)
    x = (nw - W) // 2
    y = (nh - H) // 2
    return im.crop((x, y, x + W, y + H))

def _sec(W, x0, x1, title, color, rows, f_sec, f_lab, f_val, s=1.0):
    pad = int(26 * s)
    row_h = int(64 * s)
    head_h = int(66 * s)
    h = pad + head_h + len(rows) * row_h + pad + int(2 * s)
    img = Image.new("RGB", (x1 - x0, h), (0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, x1 - x0 - 1, h - 1], radius=int(14 * s), fill=(24, 27, 35),
                        outline=(38, 43, 54), width=max(1, int(round(s))))
    d.rounded_rectangle([int(9 * s), int(16 * s), int(12 * s), h - int(17 * s)], radius=int(2 * s), fill=color)
    d.text((int(26 * s), int(12 * s)), title, font=f_sec, fill=(244, 247, 252))
    y = pad + head_h - int(6 * s)
    for lab, val, vcol in rows:
        d.text((int(26 * s), y), _sani(lab), font=f_lab, fill=(216, 223, 234))
        if val:
            val = _sani(val)
            max_vw = x1 - x0 - int(26 * s) - int(226 * s)
            if _txt_w(d, val, f_val) > max_vw:
                d.text((int(26 * s), y + row_h - int(6 * s)), val, font=_font(int(26 * s), True), fill=vcol or (250, 252, 255))
            else:
                vw = _txt_w(d, val, f_val)
                d.text((x1 - x0 - int(22 * s) - vw, y), val, font=f_val, fill=vcol or (250, 252, 255))
        y += row_h
    return img


def _wrap_tile(draw, text, font, maxw, max_lines=2):
    """按词换行，长词按字硬切，最多 max_lines 行，超出加省略号。"""
    words = str(text).split()
    units = []
    for wd in words:
        if _txt_w(draw, wd, font) <= maxw:
            units.append(wd)
        else:
            piece = ""
            for ch in wd:
                if _txt_w(draw, piece + ch, font) <= maxw:
                    piece += ch
                else:
                    if piece:
                        units.append(piece)
                    piece = ch
            if piece:
                units.append(piece)
    lines, cur, i = [], "", 0
    while i < len(units):
        wd = units[i]
        cand = (cur + " " + wd) if cur else wd
        if _txt_w(draw, cand, font) <= maxw:
            cur = cand
            i += 1
            continue
        if cur:
            lines.append(cur)
            cur = ""
            if len(lines) == max_lines:
                break
            continue
        lines.append(wd)
        i += 1
        if len(lines) == max_lines:
            break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    rest = " ".join(units[i:])
    if rest and lines:
        last = lines[-1] + "…"
        while _txt_w(draw, last, font) > maxw and len(lines[-1]) > 1:
            lines[-1] = lines[-1][:-1]
            last = lines[-1] + "…"
        lines[-1] = last
    return lines or [str(text)]


def _stat_tile(w, h, color, value, unit, caption, s=1.0):
    img = Image.new("RGB", (w, h), (0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=int(12 * s), fill=(22, 25, 32),
                        outline=(34, 39, 49), width=max(1, int(round(s))))
    d.rounded_rectangle([int(8 * s), int(14 * s), int(11 * s), h - int(15 * s)], radius=int(2 * s), fill=color)
    v, u = str(value), (str(unit) if unit else "")
    maxw = w - int(42 * s)
    size = 42.0 * s
    while size > 22 * s:
        f_v, f_u = _font(int(size), True), _font(max(int(16 * s), int(size - 12 * s)))
        if _txt_w(d, v, f_v) + (_txt_w(d, u, f_u) + int(6 * s) if u else 0) <= maxw:
            break
        size -= 3 * s
    f_v, f_u = _font(int(size), True), _font(max(int(16 * s), int(size - 12 * s)))
    if _txt_w(d, v, f_v) + (_txt_w(d, u, f_u) + int(6 * s) if u else 0) > maxw:
        s2, lines = size, None
        for s2 in (size, 19 * s, 17 * s, 15 * s):
            ff = _font(max(int(12 * s), int(s2)), True)
            lines = _wrap_tile(d, v, ff, maxw, 2)
            if len(lines) <= 2:
                break
        else:
            s2 = 12 * s
        ff = _font(max(int(12 * s), int(s2)), True)
        lines = _wrap_tile(d, v, ff, maxw, 2)
        lh = int(s2 * 1.25) + 2
        y0 = int(10 * s) if len(lines) == 1 else int(8 * s)
        for i, ln in enumerate(lines[:2]):
            d.text((int(20 * s), y0 + i * lh), ln, font=ff, fill=color)
    else:
        d.text((int(20 * s), int(12 * s) + int(42 * s - size)), v, font=f_v, fill=color)
        if u:
            d.text((int(20 * s) + _txt_w(d, v, f_v) + int(6 * s),
                    int(12 * s) + int(42 * s - size) + int(17 * s)), u, font=f_u, fill=color)
    d.text((int(20 * s), h - int(52 * s)), str(caption), font=_font(int(28 * s), True), fill=(206, 213, 226))
    return img


def _clean_bio(text):
    """把简介里的 markdown 记号洗掉，过长自动截断"""
    try:
        t = str(text or "").replace("\r", "")
        lines = []
        for raw in t.split("\n"):
            ln = raw.strip()
            if not ln or ln in ("---", "***"):
                if lines and lines[-1] != "":
                    lines.append("")
                continue
            ln = ln.lstrip("#").strip()
            ln = ln.replace("**", "").replace("`", "")
            ln = ln.replace("|", " ")
            if ln.startswith(">"):
                ln = ln.lstrip(">").strip()
            ln = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", ln)
            ln = re.sub(r"\[(.+?)\]\((.+?)\)", r"\1", ln)
            ln = re.sub(r"<[^>]{1,40}>", "", ln)
            ln = re.sub(r"^[-*+]\s+", "· ", ln)
            ln = re.sub(r"\s{2,}", " ", ln)
            ln = _sani(ln)
            if ln:
                lines.append(ln)
        while lines and lines[-1] == "":
            lines.pop()
        return "\n".join(lines)
    except Exception:
        return str(text or "")


def _sp_text_w(d, text, font, sp=1.0):
    return sum(d.textlength(ch, font=font) for ch in text) + sp * max(0, len(text) - 1)


def _sp_text(d, x, cy, text, font, fill, sp=1.0):
    for ch in text:
        d.text((x, cy), ch, font=font, fill=fill, anchor="lm")
        x += d.textlength(ch, font=font) + sp


def _compose_archive(title, subtitle, pill, status_pill, tiles, sections, intro=None,
                     logo=None, cover=None, logo_text="CN", brand_head=False):
    """档案卡：封面图 + 圆形头像 + 红标题 + 4 数据块 + 分区 + 简介 + 页脚"""
    if Image is None:
        return None
    try:
        S = _SS
        f = lambda x: int(x * S)          # 几何尺寸统一高清倍率
        W = f(760)
        PAD = f(22)
        cover_h = 0 if brand_head else f(176)
        if cover:
            try:
                _ci = Image.open(io.BytesIO(cover))
                cover_h = int(max(f(160), min(f(430), W * _ci.height / _ci.width)))
            except Exception:
                cover_h = f(196)

        f_sec = _font(f(34), True)
        f_lab = _font(f(30), True)
        f_val = _font(f(31), True)
        sec_imgs = []
        for title_s, color, rows in sections:
            im = _sec(W, PAD, W - PAD, title_s, color, rows, f_sec, f_lab, f_val, s=S)
            sec_imgs.append(im)
        if intro:
            intro = _clean_bio(intro)
            f_in = _font(f(22))
            probe2 = ImageDraw.Draw(Image.new("RGB", (1, 1)))
            tl = _fit_wrap(probe2, intro, f_in, W - PAD * 2 - f(44))
            if len(tl) > 30:
                tl = tl[:29] + ["…（简介较长，已省略剩余内容，可在 CNTIR 主页查看完整简介）"]
                if tl[-2][-1:] not in ("。", "！", "？", "…"):
                    tl[-2] = tl[-2] + "…"
            ih = f(24) + f(54) + len(tl) * f(38) + f(16)
            im = Image.new("RGB", (W - PAD * 2, ih), (0, 0, 0))
            dd = ImageDraw.Draw(im)
            dd.rounded_rectangle([0, 0, W - PAD * 2 - 1, ih - 1], radius=f(14), fill=(22, 25, 32))
            dd.rounded_rectangle([0, 0, f(6), ih - 1], radius=f(2), fill=(86, 144, 232))
            dd.text((f(22), f(12)), "简介", font=f_sec, fill=(238, 241, 246))
            yy = f(24) + f(48)
            for ln in tl:
                dd.text((f(22), yy), ln, font=f_in, fill=(206, 213, 224))
                yy += f(38)
            sec_imgs.append(im)
        h = cover_h + f(468 if brand_head else 384) + sum(i.height + f(14) for i in sec_imgs)
        img = Image.new("RGB", (W, h), (11, 13, 17))
        d = ImageDraw.Draw(img)

        # 封面
        try:
            cv = _fill_img(cover, W, cover_h) if cover else None
        except Exception:
            cv = _contain_img(cover, W, cover_h) if cover else None
        if cv:
            img.paste(cv, (0, 0))
            grad = Image.new("L", (1, cover_h))
            gpx = grad.load()
            start = int(cover_h * 0.34)
            for yy2 in range(cover_h):
                if yy2 < start:
                    gpx[0, yy2] = 0
                else:
                    gpx[0, yy2] = int(238 * ((yy2 - start) / max(1, cover_h - start)) ** 1.25)
            grad = grad.resize((W, cover_h))
            darkimg = Image.new("RGB", (W, cover_h), (12, 13, 17))
            img.paste(Image.composite(darkimg, cv, grad), (0, 0))
        else:
            for i in range(cover_h):
                _t = i / max(1, cover_h - 1)
                c = int(40 - 27 * _t)
                d.line([0, i, W, i], fill=(c, c + 3, c + 12))
            if cover_h > 0:
                d.line([0, cover_h - 1, W, cover_h - 1], fill=(30, 34, 44))

        # 头像
        ax, ay, r = PAD + f(60), cover_h - f(30), f(50)
        if brand_head:
            _lx, _ly, _lh = PAD + f(24), cover_h + f(28), f(54)
            _lg_w = _paste_brand(img, _lx, _ly, _lh) or 0
            _title_x = _lx + (_lg_w + f(22) if _lg_w else 0)
            _ty = _ly + _lh // 2
        else:
            d.rounded_rectangle([ax - r - f(5), ay - r - f(5), ax + r + f(5), ay + r + f(5)],
                                radius=f(16), fill=(255, 255, 255))
            av = _square_img(logo, r * 2, f(10)) if logo else None
            if av:
                img.paste(av, (ax - r, ay - r), av)
            else:
                t_ = _sani(logo_text or "?")[:1] or "?"
                fc = _init_color(t_)
                d.ellipse([ax - r, ay - r, ax + r, ay + r], fill=fc)
                f_ch = _font(f(46), True)
                twch = _txt_w(d, t_, f_ch)
                d.text((ax - twch / 2, ay - f(30)), t_, font=f_ch, fill=(255, 255, 255))
            _title_x = ax + r + f(27)

        if brand_head:
            _ft = _fit_title_font(d, title, f(42), W - _title_x - f(300), f(26))
            d.text((_title_x + f(1), _ty + f(1)), _sani(title), font=_ft, fill=(8, 9, 12), anchor="lm")
            d.text((_title_x, _ty), _sani(title), font=_ft, fill=(216, 178, 106), anchor="lm")
            d.text((_title_x + f(1), _ly + _lh + f(22)), _sani(subtitle), font=_font(f(26)),
                   fill=(184, 192, 206), anchor="lm")
        else:
            # 头像方形底板与标题垂直中心对齐：anchor="lm" 按 ascent/descent 居中，
            # CJK 墨迹天生偏下，故整体上移 f(3) 做光学补偿（实测误差 ≤1px）
            _tcy = ay - f(3)
            d.text((_title_x + f(1), _tcy + f(1)), title, font=_font(f(41), True), fill=(8, 9, 12), anchor="lm")
            d.text((_title_x, _tcy), _sani(title), font=_font(f(41), True), fill=(216, 178, 106), anchor="lm")
            d.text((_title_x + f(2), _tcy + f(32)), _sani(subtitle), font=_font(f(28)),
                   fill=(188, 196, 210), anchor="lm")

        if pill:
            f_p = _font(f(24), True)
            SP, bw, pg, hh, pad = 1.0, f(3), f(12), f(46), f(19)
            txt = _sani(pill)
            tw = int(_sp_text_w(d, txt, f_p, SP))
            pw = bw + pg + tw + pad * 2 - f(8)
            clear = Image.new("RGBA", (pw, hh), (0, 0, 0, 0))
            grad = Image.new("RGBA", (pw, hh))
            gp = grad.load()
            for xx in range(pw):
                t = xx / max(1, pw - 1)
                row = (int(176 - 36 * t), int(44 - 12 * t), int(54 - 14 * t), int(62 - 18 * t))
                for yy in range(hh):
                    gp[xx, yy] = row
            mask = Image.new("L", (pw, hh), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, pw - 1, hh - 1], radius=hh // 2, fill=255)
            ov = Image.composite(grad, clear, mask)
            od = ImageDraw.Draw(ov)
            od.rounded_rectangle([0, 0, pw - 1, hh - 1], radius=hh // 2, outline=(255, 118, 124, 104), width=1)
            od.line([hh // 2, 1, pw - hh // 2, 1], fill=(255, 196, 196, 34), width=1)
            od.rounded_rectangle([pad, hh // 2 - f(9), pad + bw, hh // 2 + f(9)], radius=f(2), fill=(255, 90, 98, 232))
            _sp_text(od, pad + bw + pg, hh // 2, txt, f_p, (255, 150, 152, 255), SP)
            img.paste(ov, (W - PAD - pw, (cover_h + f(26) if brand_head else cover_h - f(53))), ov)
        if status_pill:
            txt, col = status_pill
            f_s = _font(f(23))
            SP2 = 0.8
            t2 = _sani(txt)
            tw2 = int(_sp_text_w(d, t2, f_s, SP2))
            ph, dotx, tx = f(44), f(20), f(32)
            pw2 = tx + tw2 + f(19)
            ov2 = Image.new("RGBA", (pw2, ph), (0, 0, 0, 0))
            gd = ImageDraw.Draw(ov2)
            gd.rounded_rectangle([0, 0, pw2 - 1, ph - 1], radius=ph // 2,
                                 fill=(16, 18, 24, 212), outline=(255, 255, 255, 28), width=1)
            gd.ellipse([dotx - f(4), ph // 2 - f(4), dotx + f(4), ph // 2 + f(4)], fill=col + (235,))
            _sp_text(gd, tx, ph // 2, t2, f_s, col + (255,), SP2)
            img.paste(ov2, (W - PAD - pw2, (cover_h + f(96) if brand_head else cover_h + f(18))), ov2)

        # 数据块
        y = (cover_h + f(168)) if brand_head else (cover_h + f(92))
        n = max(1, len(tiles))
        gap = f(12)
        tw2 = (W - PAD * 2 - gap * (n - 1)) // n
        for i, (val, unit, cap, color) in enumerate(tiles):
            img.paste(_stat_tile(tw2, f(134), color, val, unit, cap, s=S), (PAD + i * (tw2 + gap), y))
        y += f(164) if brand_head else f(148)

        for im in sec_imgs:
            img.paste(im, (PAD, y))
            y += im.height + f(14)

        name, ver, author, qqgroup = _card_meta()
        f_foot = _font(f(FOOT_PT))
        d.text((PAD, h - f(80)), "鹿途商洛研发 · cntir.ltchedui.com",
               font=f_foot, fill=FOOT_COLOR)
        rw = _txt_w(d, FOOT_TAG, f_foot)
        d.text((W - PAD - rw, h - f(78)), FOOT_TAG, font=f_foot, fill=(160, 206, 255))
        d.text((PAD, h - f(42)), "作者 %s · QQ交流群 %s · %s" % (author, qqgroup, ver), font=f_foot, fill=FOOT_COLOR)

        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=6)
        return buf.getvalue()
    except Exception:
        log("渲染档案卡失败：" + traceback.format_exc(limit=2))
        return None


def render_user_card(u, logo=None, cover=None, sign=None):
    totals = u.get("totals") or {}
    vtc = u.get("vtc") or {}
    pos_raw = ((u.get("position") or {}).get("name") or u.get("role_label") or "").strip()
    role_low = (u.get("role") or "").strip().lower()
    is_player = (not pos_raw) or role_low in ("player", "user", "") or pos_raw in ("玩家", "普通玩家", "司机")
    pos = pos_raw or "玩家"
    pos_col = (238, 241, 246) if is_player else _hex_rgb((u.get("position") or {}).get("color"), (232, 96, 120))
    tag_col = _hex_rgb(u.get("tag_color"), (214, 60, 62))
    vrole = (vtc.get("role") or "").strip()
    vrole_col = (238, 241, 246) if vrole in ("队员", "玩家", "司机", "司机队员", "") else _hex_rgb(vtc.get("role_color"), (86, 144, 232))
    mass = totals.get("mass_t")
    tiles = [
        (human_km(totals.get("deliveries", 0)), "次", "完成运单", (110, 158, 118)),
        (human_km(totals.get("distance_km", 0)), "公里", "总里程", (60, 190, 210)),
        (human_km(totals.get("revenue", 0)), "", "总收入", (216, 178, 106)),
        (("%s" % mass) if mass is not None else "—", "吨", "载货总重", (139, 132, 184)),
    ]
    rows1 = [
        ("昵称", u.get("name", "—"), (238, 241, 246)),
        ("职位", pos, pos_col),
        ("标签", u.get("tag") or "—", tag_col),
        ("国家", u.get("country") or "—", (238, 241, 246)),
        ("语言", u.get("languages") or "—", (238, 241, 246)),
        ("注册时间", ts(u.get("created")), (238, 241, 246)),
        ("最后活跃", ts(u.get("last_seen")), (238, 241, 246)),
    ]
    rows2 = [
        ("车队", vtc.get("name") or "无", (240, 170, 60)),
        ("车队 ID", str(vtc.get("id") or "—"), (238, 241, 246)),
        ("队内职位", vtc.get("role") or "—", vrole_col),
    ]
    rows3 = [
        ("在线", "在线" if u.get("online") else "不在线", (150, 200, 255) if u.get("online") else (150, 156, 168)),
        ("封禁", "是" if u.get("banned") else "否", (232, 96, 120) if u.get("banned") else (238, 241, 246)),
        ("Steam 名字", u.get("steam_name") or "—", (238, 241, 246)),
    ]
    sections = [
        ("账号资料", (232, 96, 120), rows1),
        ("所在车队", (240, 170, 60), rows2),
        ("当前状态", (139, 132, 184), rows3),
    ]
    sign = sign or u.get("_sign") or {}
    if sign:
        st = int(sign.get("streak") or 0)
        tt = int(sign.get("total") or 0)
        _today = datetime.now().strftime("%Y-%m-%d")
        _last = str(sign.get("last") or "")
        _done = (_last == _today)
        sections.append(("签到记录", (86, 186, 132), [
            ("连续签到", "%d 天" % st, (112, 204, 162)),
            ("累计签到", "%d 次" % tt, (112, 204, 162)),
            ("今日", "已签到" if _done else "还没签到",
             (112, 204, 162) if _done else (230, 160, 96)),
            ("最近签到", _last or "—", (238, 241, 246)),
        ]))
    jobs = u.get("deliveries") or []
    if isinstance(jobs, list) and jobs:
        j = jobs[0]
        row = ("第 1 趟 · %s" % (j.get("cargo") or "货物"),
               "%s → %s · %s 公里 · ¥%s" % (j.get("src", "?"), j.get("dst", "?"),
                                          human_km(j.get("distance_km", 0)),
                                          human_km(j.get("revenue", 0)),
                                          ),
               (238, 241, 246))
        sections.append(("最近货物", (240, 140, 60), [row]))
    is_staff = bool(u.get("position")) or (u.get("role") or "").startswith(("support", "admin", "manage"))
    pill = "CNTIR 工作人员" if is_staff else None
    status = ("在线", (150, 200, 255)) if u.get("online") else ("不在线", (150, 156, 168))
    return _compose_archive("玩家档案",
                            "账号 %s · %s" % (u.get("id", "?"), u.get("name", "?")),
                            pill, status, tiles, sections,
                            u.get("about") or u.get("intro"), logo, cover,
                            logo_text=(u.get("name") or "CN")[:1],
                            brand_head=False)


ROLE_NAME_COLOR = {
    "创始人": (216, 178, 106), "队长": (216, 178, 106), "副队长": (79, 169, 194),
    "见习支持": (205, 150, 170), "游戏管理员": (192, 109, 99), "站长": (192, 109, 99),
    "赞助": (216, 178, 106), "档员": (110, 140, 190), "队员": (110, 158, 150),
    "管理": (192, 109, 99),
}


def certified_ids():
    """认证车队白名单（面板 certified_vtc_ids 可填 [2, 5] 或 "2,5" / "2 5" 两种写法）"""
    raw = CFG.get("certified_vtc_ids") or []
    out = set()
    try:
        if isinstance(raw, (list, tuple, set)):
            items = list(raw)
        else:
            items = re.split(r"[,，;；\s]+", str(raw))
        for x in items:
            try:
                out.add(int(str(x).strip()))
            except Exception:
                continue
    except Exception:
        pass
    return out


def is_certified(vid):
    try:
        return int(vid) in certified_ids()
    except Exception:
        return False


# 平台认证等级：接口 /api/vtc 的 status 字段（0 普通 / 1 认证车队 / 2 官方认证）
# 判定口径见官网：认证车队＝活跃成员 ≥20 且有官网；官方认证＝活跃成员 ≥50 且每月有活动
VTC_LEVEL_TXT = {0: "普通", 1: "认证车队", 2: "官方认证"}
VTC_LEVEL_SHORT = {0: None, 1: "认证", 2: "官方认证"}


def vtc_level(v):
    """车队认证等级：接口 status → 面板白名单（人工指定按官方认证）→ 旧 verified 字段兜底"""
    if not isinstance(v, dict):
        return 0
    try:
        lv = int(v.get("status") or 0)
    except Exception:
        lv = 0
    if lv not in (0, 1, 2):
        lv = 0
    if lv == 0 and is_certified(v.get("id")):
        lv = 2
    if lv == 0 and v.get("verified"):
        lv = 1
    return lv


def vtc_level_color(lv):
    """认证等级配色：官方认证＝平台红，认证车队＝青，普通＝灰"""
    return {2: (214, 60, 62), 1: (79, 169, 194)}.get(lv, (150, 156, 168))


def render_vtc_card(v, logo=None, cover=None):
    members = v.get("members") or []
    owner = v.get("owner") or {}
    year = ""
    try:
        year = ts(v.get("created"))[:4]
    except Exception:
        year = "—"
    tiles = [
        ("%d" % len(members), "人", "成员", (110, 158, 118)),
        (VTC_LEVEL_TXT[vtc_level(v)], "", "认证", vtc_level_color(vtc_level(v))),
        ("招募中" if v.get("recruiting") else "未招", "", "招募", (216, 178, 106)),
        (year, "", "创立", (139, 132, 184)),
    ]
    tag_col = _hex_rgb(v.get("color"), (240, 170, 60))
    rows1 = [
        ("名称", v.get("name", "—"), (238, 241, 246)),
        ("创始人", owner.get("name") or "—", (240, 170, 60)),
        ("标签", v.get("tag") or "—", tag_col),
        ("车队 ID", str(v.get("id") or "—"), (238, 241, 246)),
        ("语言", v.get("language") or "—", (238, 241, 246)),
        ("认证", VTC_LEVEL_TXT[vtc_level(v)], vtc_level_color(vtc_level(v))),
        ("招募", "招募中" if v.get("recruiting") else "未招募", (238, 241, 246)),
        ("创建时间", ts(v.get("created"))[:10], (238, 241, 246)),
    ]
    role_map = {}
    for rr in (v.get("roles") or []):
        if isinstance(rr, dict) and rr.get("id") is not None:
            role_map[rr.get("id")] = (rr.get("name") or "队员", _hex_rgb(rr.get("color"), (150, 156, 168)))
    rows2 = []
    for i, m in enumerate(members[:10], 1):
        p = (m.get("position") or {}).get("name") or role_map.get(m.get("role_id"), (None, None))[0] or "队员"
        col = _hex_rgb((m.get("position") or {}).get("color"), None)
        if col == (238, 241, 246):
            col = role_map.get(m.get("role_id"), (None, None))[1] or ROLE_NAME_COLOR.get(p.strip()) or (150, 156, 168)
        rows2.append(("%d 位 · %s" % (i, m.get("name", "?")), p, col))
    if not rows2:
        rows2 = [("暂无成员", "", (150, 156, 168))]
    sections = [
        ("车队资料", (240, 170, 60), rows1),
        ("车队成员", (60, 190, 210), rows2),
    ]
    return _compose_archive("CNTIR 车队档案",
                            "%s · 车队 ID %s" % (v.get("name", "?"), v.get("id", "?")),
                            None, ((VTC_LEVEL_TXT[vtc_level(v)], vtc_level_color(vtc_level(v)))
                                   if vtc_level(v) else ("车队档案", (60, 190, 210))), tiles, sections,
                            v.get("slogan") or v.get("about"), logo, cover,
                            logo_text=(v.get("name") or "CN")[:1])



# ------------------------ 桃雾 CN 插件同款：列表卡 / 图文卡 / 数据卡 ----------------------

def _chip(img, rx, y, text, f, h=34, sp=0.6, fg=(255, 142, 144), base=(176, 44, 54), alpha=66):
    """右侧玻璃小胶囊（右对齐到 rx），返回宽度"""
    d0 = ImageDraw.Draw(img)
    t = _sani(str(text))
    tw = int(_sp_text_w(d0, t, f, sp))
    pw = tw + 26
    ov = Image.new("RGBA", (pw, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    od.rounded_rectangle([0, 0, pw - 1, h - 1], radius=h // 2, fill=base + (alpha,),
                         outline=fg + (86,), width=1)
    _sp_text(od, 13, h // 2, t, f, fg + (255,), sp)
    img.paste(ov, (rx - pw, y), ov)
    return pw


def _wrapq(d2, text, font, maxw, maxlines=2, sp=0):
    out, cur = [], ""
    for ch in text:
        if d2.textlength(cur + ch, font=font) + sp * len(cur) <= maxw:
            cur += ch
        else:
            if (cur and ch.isascii() and ch.isalnum()
                    and cur[-1].isascii() and cur[-1].isalnum()):
                j = max(cur.rfind(" "), cur.rfind("|"))
                if j > 0:
                    out.append(cur[:j + 1].rstrip())
                    cur = cur[j + 1:] + ch
                else:
                    out.append(cur)
                    cur = ch
            else:
                out.append(cur)
                cur = ch
            if len(out) >= maxlines:
                break
    if cur:
        if len(out) >= maxlines:
            out[-1] = out[-1] + "…"
        else:
            out.append(cur)
    out = [x for x in out if x] or ["—"]
    if len(out) == 2 and len(out[1]) <= 2:
        out = [out[0][:-1] + "…"]
    return out


def _list_card(title, subtitle, items, note=None, pill=None, empty_tip="暂无数据"):
    """通用列表卡：序号徽章 + 可两行标题 + 右侧数值/标签（左上统一 logo + 插件名）"""
    if Image is None:
        return None
    try:
        S = _SS
        f = lambda x: int(x * S)
        W, PAD = f(760), f(22)
        f_sub = _font(f(24))
        f_l = _font(f(26), True)
        f_r = _font(f(25), True)
        f_t = _font(f(18), True)
        f_no = _font(f(18), True)
        f_note = _font(f(22))
        probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
        rows = []
        for i, it in enumerate(items):
            left, right, col = str(it[0]), it[1], it[2]
            left = re.sub(r"^\s*%d\s*[.、]\s*" % (i + 1), "", left) or left
            tag = it[3] if len(it) > 3 else None
            tagw = (int(_sp_text_w(probe, str(tag), f_t, 0.6)) + f(26) + f(12)) if tag else 0
            rw = (int(probe.textlength(str(right), font=f_r)) + f(18)) if right else 0
            avail = (W - PAD * 2) - f(46) - tagw - rw - f(76)
            lines = _wrapq(probe, _sani(left), f_l, avail, 2)
            rows.append((lines, right, col, tag, tagw, rw))

        head_h = f(168)
        rh_list = [max(f(66), f(20) + len(r[0]) * f(34) + f(20)) for r in rows] or [f(72)]
        note_h = f(36) if note else 0
        h = head_h + sum(x + f(9) for x in rh_list) + note_h + f(88)
        img = Image.new("RGB", (W, h), (11, 13, 17))
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, W, f(5)], fill=(79, 169, 194))
        # 顶栏：logo + 插件名
        _lw = _paste_brand(img, PAD + f(2), f(24), f(40))
        _tx = PAD + f(2) + (_lw + f(16) if _lw else 0)
        _brand = _sani(title) if title else "列表"
        d.text((_tx, f(24) + f(20) - f(3)), _brand,
               font=_fit_title_font(d, _brand, f(42), W - PAD - _tx - f(20)),
               fill=(244, 247, 252), anchor="lm")
        sub_txt = subtitle or ""
        sub_line = _wrapq(probe, _sani(sub_txt), f_sub, W - PAD * 2 - f(100), 1)[0]
        d.text((PAD + f(4), f(104)), sub_line, font=f_sub, fill=(150, 158, 172))
        if pill:
            _chip(img, W - PAD, f(108), pill, _font(f(20), True), h=f(36), sp=0.8,
                  fg=(150, 218, 228), base=(26, 78, 92), alpha=70)

        y = head_h
        if not items:
            d.rounded_rectangle([PAD, y, W - PAD, y + f(72)], radius=f(12), fill=(21, 24, 31), outline=(33, 38, 48), width=1)
            d.text((PAD + f(24), y + f(36)), empty_tip, font=f_note, fill=(150, 156, 168), anchor="lm")
            y += f(72) + f(9)
        for i, (lines, right, col, tag, tagw, rw) in enumerate(rows):
            rh = rh_list[i]
            d.rounded_rectangle([PAD, y, W - PAD, y + rh], radius=f(12),
                                fill=(21, 24, 31) if i % 2 == 0 else (18, 20, 26),
                                outline=(33, 38, 48), width=1)
            bcy = y + rh // 2
            d.rounded_rectangle([PAD + f(14), bcy - f(15), PAD + f(14) + f(30), bcy + f(15)], radius=f(8), fill=(38, 43, 56))
            num = str(i + 1)
            d.text((PAD + f(14) + f(15), bcy), num, font=f_no, fill=(216, 178, 106), anchor="mm")
            tx = PAD + f(14) + f(30) + f(14)
            if len(lines) == 1:
                d.text((tx, bcy), lines[0], font=f_l, fill=(234, 238, 245), anchor="lm")
            else:
                ty = bcy - f(18)
                for ln in lines:
                    d.text((tx, ty), ln, font=f_l, fill=(234, 238, 245), anchor="lm")
                    ty += f(34)
            _rtext = rw - f(18) if rw else 0
            if right:
                d.text((W - PAD - f(16), bcy), _sani(str(right)), font=f_r,
                       fill=col or (150, 200, 255), anchor="rm")
            if tag:
                # 认证徽章按等级配色：官方认证红、认证车队青，其余沿用默认红
                if tag == "官方认证":
                    _tf, _tb = (255, 138, 140), (176, 40, 44)
                elif tag in ("认证", "认证车队"):
                    _tf, _tb = (150, 218, 228), (26, 78, 92)
                else:
                    _tf, _tb = (255, 142, 144), (176, 44, 54)
                _chip(img, W - PAD - f(16) - _rtext - f(14), bcy - f(17), tag, f_t, h=f(34),
                      fg=_tf, base=_tb)
            y += rh + f(9)
        if note:
            d.text((PAD + f(4), y + f(4)), note, font=f_note, fill=(128, 134, 146))
        name, ver, author, qqgroup = _card_meta()
        f_foot = _font(f(FOOT_PT))
        d.text((PAD, h - f(66)), "鹿途商洛研发 · 数据来自平台公开接口 · %s" % _now_txt(), font=f_foot, fill=FOOT_COLOR)
        d.text((PAD, h - f(30)), "作者 %s · QQ交流群 %s · %s" % (author, qqgroup, ver), font=f_foot, fill=FOOT_COLOR)
        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=6)
        return buf.getvalue()
    except Exception:
        log("渲染列表卡失败：" + traceback.format_exc(limit=2))
        return None


def render_vtc_list(d, page=1, rank=False):
    items = (d or {}).get("items") or []
    total = (d or {}).get("total") or len(items)
    if rank:
        items = sorted(items, key=lambda x: -(x.get("members") or 0))
    per = 10
    pages = max(1, (len(items) + per - 1) // per)
    seg = items[(page - 1) * per: page * per] if not rank else items[:15]
    rows = []
    for i, x in enumerate(seg, 1 + (page - 1) * per if not rank else 1):
        col = (150, 200, 255)
        rows.append(("%d. %s" % (i, x.get("name", "?")),
                     "%s 人%s" % (x.get("members", 0), " · 招募中" if x.get("recruiting") else ""), col,
                     VTC_LEVEL_SHORT[vtc_level(x)]))
    title = "车队排名" if rank else "车队名录"
    sub = ("按人数排序 · 共 %d 家" % len(items)) if rank else ("共 %d 家 · 第 %d/%d 页" % (total, page, pages))
    return _list_card(title, sub, rows, note=None if rank else "发「车队 2」翻页 · 「找队 关键词」搜索", pill="车队榜" if rank else None)


def render_servers(d):
    items = d if isinstance(d, list) else (d or {}).get("items") or []
    rows = []
    for x in items[:12]:
        on = x.get("online") or (x.get("players") or 0) > 0
        rows.append((x.get("name") or x.get("code") or "服务器",
                     "%s/%s" % (x.get("players", 0), x.get("max_players", x.get("maxplayers", 0))),
                     (110, 158, 118) if on else (150, 156, 168)))
    return _list_card("服务器列表", "共 %d 台 · 实时人数" % len(items), rows,
                      note="服务器可能正在维护，人数为 0 属正常", pill="服务器")


def render_news(d, idx=0):
    items = (d or {}).get("items") or []
    total = (d or {}).get("total") or len(items)
    rows = []
    for i, x in enumerate(items[:10], 1):
        cat = "开发日志" if (x.get("category") == "devblog") else "新闻"
        rows.append(("%d. %s" % (i, (x.get("title") or "?")[:44]), cat, (150, 200, 255)))
    return _list_card("新闻", "共 %d 条 · 发「新闻 序号」看全文" % total, rows, pill="新闻")


def render_ann(d):
    """公告卡：每条公告整段正文自动换行，左侧级别色条（左上 logo + 插件名）"""
    if Image is None:
        return None
    items = d if isinstance(d, list) else (d or {}).get("items") or []
    try:
        S = _SS
        f = lambda x: int(x * S)
        W, PAD = f(760), f(22)
        f_sec, f_body, f_time = _font(f(30), True), _font(f(24)), _font(f(21))
        f_sub = _font(f(24))
        blocks = []
        for i, x in enumerate(items[:6], 1):
            lvl = x.get("level") or ""
            col = {"warning": (216, 178, 106), "danger": (232, 96, 120), "info": (86, 170, 240)}.get(lvl, (60, 190, 210))
            label = {"warning": "重要", "danger": "紧急", "info": "通知"}.get(lvl, "公告")
            body = (x.get("body") or "").replace("\r", "")
            blocks.append((i, label, col, body, ts(x.get("created"))[:16], x.get("url") or ""))
        tmp = ImageDraw.Draw(Image.new("RGB", (W, 10)))
        heights = []
        for i, label, col, body, tm, url in blocks:
            lines = _wrap(tmp, body, f_body, W - PAD * 2 - f(46)) if body else ["（无正文）"]
            heights.append(f(64) + len(lines) * f(36) + (f(40) if url else 0) + f(24))
        h = f(168) + (sum(heights) + f(12) * len(blocks) if blocks else f(80)) + f(88)
        img = Image.new("RGB", (W, h), (11, 13, 17))
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, W, f(6)], fill=(60, 190, 210))
        _lw = _paste_brand(img, PAD + f(2), f(26), f(40))
        _tx = PAD + f(2) + (_lw + f(16) if _lw else 0)
        _brand = "站内公告"
        d.text((_tx, f(26) + f(20) - f(3)), _brand,
               font=_fit_title_font(d, _brand, f(42), W - PAD - _tx - f(20)),
               fill=(244, 247, 252), anchor="lm")
        d.text((PAD + f(6), f(104)), "共 %d 条 · 官方发布" % len(items), font=f_sub, fill=(150, 158, 172))
        y = f(168)
        if not blocks:
            d.text((PAD + f(6), y + f(20)), "当前没有公告", font=_font(f(26)), fill=(150, 156, 168))
        for (i, label, col, body, tm, url), bh in zip(blocks, heights):
            d.rounded_rectangle([PAD, y, W - PAD, y + bh], radius=f(14), fill=(28, 32, 41))
            d.rounded_rectangle([PAD, y, PAD + f(6), y + bh], radius=f(3), fill=col)
            tw = _txt_w(d, label, f_sec)
            d.rounded_rectangle([PAD + f(22), y + f(18), PAD + f(22) + tw + f(26), y + f(18) + f(40)], radius=f(10), fill=col)
            d.text((PAD + f(35), y + f(25)), label, font=f_sec, fill=(20, 22, 28))
            d.text((PAD + f(22) + tw + f(42), y + f(27)), "#%d · %s" % (i, tm), font=f_time, fill=(150, 158, 172))
            yy = y + f(70)
            for ln in (_wrap(d, body, f_body, W - PAD * 2 - f(46)) if body else ["（无正文）"]):
                d.text((PAD + f(22), yy), ln, font=f_body, fill=(226, 230, 238))
                yy += f(36)
            if url:
                d.text((PAD + f(22), yy + f(4)), "详情：" + url[:64], font=f_time, fill=(120, 200, 255))
            y += bh + f(12)
        name, ver, author, qqgroup = _card_meta()
        f_foot = _font(f(FOOT_PT))
        d.text((PAD, h - f(68)), "鹿途商洛研发 · 数据来自平台公开接口 · cntir.ltchedui.com", font=f_foot, fill=FOOT_COLOR)
        d.text((PAD, h - f(34)), "作者 %s · QQ交流群 %s · %s" % (author, qqgroup, ver), font=f_foot, fill=FOOT_COLOR)
        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=6)
        return buf.getvalue()
    except Exception:
        log("渲染公告卡失败：" + traceback.format_exc(limit=2))
        return None


def render_events(d):
    items = (d or {}).get("items") or []
    rows = []
    for i, x in enumerate(items[:10], 1):
        rows.append(("%d. %s" % (i, (x.get("title") or "?")[:24]),
                     ts(x.get("start") or x.get("start_at") or x.get("created"))[:10], (240, 170, 60)))
    return _list_card("联运活动", "共 %d 场" % ((d or {}).get("total") or len(items)), rows,
                      empty_tip="当前没有排期的联运活动", pill="活动")


TEAM_AV = {}


def render_team(d, avatars=None):
    """团队职位卡（2x 原生高清）：职位分组 + 双列成员卡（大头像 / 昵称 / 标签 / 加入时间）"""
    if Image is None:
        return None
    try:
        avatars = avatars or {}
        S = 2
        W, PAD = 760, 22
        pos = (d or {}).get("positions") or []
        f_title = _font(44 * S, True)
        f_sub = _font(23 * S)
        f_pn = _font(26 * S, True)
        f_cnt = _font(21 * S)
        f_nm = _font(26 * S, True)
        f_tag = _font(18 * S)
        f_since = _font(15 * S)
        f_foot = _font(22 * S)
        AV, CH, GX, GY = 64, 96, 12, 12
        CW = (W - PAD * 2 - GX) // 2
        blocks = []
        for p in pos:
            blocks.append((p, [m for m in (p.get("members") or []) if isinstance(m, dict)]))
        n_mem = sum(len(m) for _, m in blocks)
        hl = 146 + sum(46 + 12 + max(1, (len(m) + 1) // 2) * (CH + GY) + 14 for _, m in blocks) + 80
        img = Image.new("RGB", (W * S, hl * S), (11, 13, 17))
        d2 = ImageDraw.Draw(img)
        d2.rectangle([0, 0, W * S, 5 * S], fill=(216, 178, 106))
        _lg_h = 40 * S
        _lg_y = 22 * S
        _lw = _paste_brand(img, PAD * S + 2 * S, _lg_y, _lg_h) or 0
        _tx = PAD * S + 2 * S + (_lw + 14 * S if _lw else 0)
        d2.text((_tx, _lg_y + _lg_h // 2 - 3 * S), "团队职位", font=f_title,
                fill=(238, 241, 246), anchor="lm")
        d2.text((PAD * S + 4 * S, 92 * S), "共 %d 个职位 · %d 位成员 · 色条为官方分级" % (len(blocks), n_mem),
                font=f_sub, fill=(150, 158, 172))
        y = 144
        for p, mem in blocks:
            col = _hex_rgb(p.get("color"), (150, 200, 255))
            band = Image.new("RGB", ((W - PAD * 2) * S, 46 * S), (23, 26, 33))
            bd = ImageDraw.Draw(band)
            bd.rectangle([0, 0, 4 * S, 46 * S], fill=col)
            bd.text((18 * S, 24 * S), str(p.get("name") or "?"), font=f_pn, fill=col, anchor="lm")
            bd.text(((W - PAD * 2 - 16) * S, 24 * S), "%d 人" % len(mem), font=f_cnt,
                    fill=(146, 154, 168), anchor="rm")
            img.paste(band, (PAD * S, y * S))
            y += 46 + 12
            if not mem:
                d2.text((PAD * S + 2 * S, (y + 22) * S), "暂无成员", font=f_nm, fill=(150, 158, 172), anchor="lm")
                y += 44
            for i, m in enumerate(mem):
                cx = PAD + (i % 2) * (CW + GX)
                cy = y + (i // 2) * (CH + GY)
                d2.rounded_rectangle([cx * S, cy * S, (cx + CW) * S, (cy + CH) * S], radius=10 * S,
                                     fill=(20, 23, 30), outline=(33, 38, 48), width=S)
                ax, ay = cx + 15, cy + (CH - AV) // 2
                d2.ellipse([ax * S, ay * S, (ax + AV) * S, (ay + AV) * S], fill=(36, 40, 50))
                av = avatars.get(str(m.get("id")))
                if av:
                    try:
                        if Image.open(io.BytesIO(av)).width < 40:
                            av = None
                    except Exception:
                        av = None
                if av:
                    try:
                        ci = _circle_img(av, AV * S, bg=(126, 162, 214))
                        if ci is not None:
                            img.paste(ci, (ax * S, ay * S), ci)
                    except Exception:
                        pass
                else:
                    d2.ellipse([ax * S, ay * S, (ax + AV) * S, (ay + AV) * S], outline=(56, 62, 76), width=S)
                    _ch = (str(m.get("name") or "?")[:1]).upper()
                    d2.text(((ax + AV / 2) * S, (ay + AV / 2) * S), _ch,
                            font=_font(26 * S, True), fill=(150, 160, 180), anchor="mm")
                tx = ax + AV + 14
                avail = (cx + CW - 12) - tx
                tg = m.get("tag") or ""
                right = tg or ((m.get("position") or {}).get("name") or p.get("name") or "")
                nm = str(m.get("name") or "?")
                ssz = 26
                while ssz > 19 and d2.textlength(nm, font=_font(ssz * S, True)) / S > avail:
                    ssz -= 1
                if d2.textlength(nm, font=_font(ssz * S, True)) / S > avail:
                    while d2.textlength(nm + "…", font=_font(ssz * S, True)) / S > avail and len(nm) > 2:
                        nm = nm[:-1]
                    nm += "…"
                d2.text((tx * S, (cy + 24) * S), nm, font=_font(ssz * S, True), fill=(236, 240, 246), anchor="lm")
                if right:
                    tc = (_hex_rgb(m.get("tag_color"), None) if tg else col) or col
                    rt = right
                    tsz = 18
                    while tsz > 14 and d2.textlength(rt, font=_font(tsz * S)) / S > avail:
                        tsz -= 1
                    if d2.textlength(rt, font=_font(tsz * S)) / S > avail:
                        while d2.textlength(rt + "…", font=_font(tsz * S)) / S > avail and len(rt) > 2:
                            rt = rt[:-1]
                        rt += "…"
                    d2.text((tx * S, (cy + 50) * S), rt, font=_font(tsz * S), fill=tc, anchor="lm")
                sid = m.get("since")
                sub = ("加入 " + ts(sid)[:10]) if sid else "—"
                d2.text((tx * S, (cy + 73) * S), sub, font=f_since, fill=(138, 146, 160), anchor="lm")
            y += max(1, (len(mem) + 1) // 2) * (CH + GY) + 14
        d2.line([PAD * S, (hl - 74) * S, (W - PAD) * S, (hl - 74) * S], fill=(36, 41, 52), width=S)
        d2.text((PAD * S, (hl - 56) * S), "鹿途商洛研发 · 数据来自平台公开接口 · cntir.ltchedui.com", font=f_foot, fill=(152, 160, 175))
        name, ver, author, qqgroup = _card_meta()
        d2.text((PAD * S, (hl - 28) * S), "作者 %s · QQ交流群 %s · %s" % (author, qqgroup, ver), font=f_foot, fill=(152, 160, 175))
        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=1)
        return buf.getvalue()
    except Exception:
        log("渲染团队卡失败：" + traceback.format_exc(limit=2))
        return None


def render_stats_card(st):
    """平台总览：4 数据块 + 分区（左上 logo + 插件名）"""
    if Image is None:
        return None
    try:
        S = _SS
        f = lambda x: int(x * S)
        W, PAD = f(760), f(22)
        tiles = [
            (str(st.get("players_online", 0)), "人", "在线司机", (110, 158, 118)),
            (str(st.get("users", 0)), "人", "注册人数", (60, 190, 210)),
            (str(st.get("vtcs", 0)), "家", "入驻车队", (216, 178, 106)),
            (human_km(st.get("distance_km", 0)), "km", "累计里程", (139, 132, 184)),
        ]
        f_sec = _font(f(34), True)
        f_lab = _font(f(30), True)
        f_val = _font(f(31), True)
        secs = [
            ("平台现状", (60, 190, 210), [
                ("在线司机", "%s 人" % st.get("players_online", 0), (110, 158, 118)),
                ("开服服务器", "%s / 共 %s 个" % (st.get("servers_online", 0), st.get("servers", 0)), (60, 190, 210)),
                ("今日峰值", "%s 人" % st.get("peak_today", 0), (216, 178, 106)),
            ]),
            ("累计数据", (240, 170, 60), [
                ("累计交付", "%s 单" % st.get("deliveries", 0), (216, 178, 106)),
                ("累计里程", "%s km" % human_km(st.get("distance_km", 0)), (139, 132, 184)),
                ("待开始活动", "%s 场" % st.get("events_upcoming", 0), (232, 96, 120)),
            ]),
        ]
        sec_imgs = [_sec(W, PAD, W - PAD, t_, c, r, f_sec, f_lab, f_val, s=S) for t_, c, r in secs]
        h = f(168) + f(134) + sum(i.height + f(14) for i in sec_imgs) + f(88)
        img = Image.new("RGB", (W, h), (11, 13, 17))
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, W, f(6)], fill=(60, 190, 210))
        _lw = _paste_brand(img, PAD + f(2), f(26), f(40))
        _tx = PAD + f(2) + (_lw + f(16) if _lw else 0)
        _brand = "平台总览"
        d.text((_tx, f(26) + f(20) - f(3)), _brand,
               font=_fit_title_font(d, _brand, f(42), W - PAD - _tx - f(20)),
               fill=(244, 247, 252), anchor="lm")
        d.text((PAD + f(6), f(104)), "实时数据 · %s" % _now_txt(), font=_font(f(24)), fill=(150, 158, 172))
        gap = f(14)
        tw = (W - PAD * 2 - gap * 3) // 4
        y = f(164)
        for i, (v, u, cap, c) in enumerate(tiles):
            img.paste(_stat_tile(tw, f(134), c, v, u, cap, s=S), (PAD + i * (tw + gap), y))
        y += f(148)
        for im in sec_imgs:
            img.paste(im, (PAD, y))
            y += im.height + f(14)
        name, ver, author, qqgroup = _card_meta()
        f_foot = _font(f(FOOT_PT))
        d.text((PAD, h - f(68)), "鹿途商洛研发 · 数据来自平台公开接口 · cntir.ltchedui.com", font=f_foot, fill=FOOT_COLOR)
        d.text((PAD, h - f(34)), "作者 %s · QQ交流群 %s · %s" % (author, qqgroup, ver), font=f_foot, fill=FOOT_COLOR)
        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=6)
        return buf.getvalue()
    except Exception:
        log("渲染总览卡失败：" + traceback.format_exc(limit=2))
        return None


# ==================== 高级色板（低饱和 / 深色 / 金属点缀） ====================
C_BG = (11, 13, 17)
C_PANEL = (22, 25, 32)
C_PANEL2 = (28, 32, 40)
C_PANEL3 = (20, 23, 29)
C_LINE = (44, 49, 60)
C_TXT = (238, 241, 246)
C_SUBTXT = (206, 213, 224)
C_SUB = (150, 158, 172)
C_FOOT = (132, 140, 154)
C_GOLD = (216, 178, 106)
C_TEAL = (79, 169, 194)
C_LILAC = (139, 132, 184)
C_CORAL = (192, 109, 99)
C_MOSS = (110, 158, 118)

MENU_SECTION_COLOR = [(216, 178, 106), (79, 169, 194), (139, 132, 184), (192, 109, 99), (110, 158, 118), (150, 158, 172)]


def render_menu_card(help_text):
    """菜单卡：两列自适应——左列按最长命令，右列说明自动换行，高度自动"""
    if Image is None:
        return None
    try:
        W = 1000
        PAD = 34
        groups = []
        cur = None
        for raw in str(help_text).splitlines():
            ln = raw.strip()
            if not ln:
                continue
            if ln.startswith("·"):
                body = ln.lstrip("·").strip()
                if "→" in body:
                    cmd, desc = body.split("→", 1)
                else:
                    cmd, desc = body, ""
                if cur is None:
                    cur = ("功能", [])
                    groups.append(cur)
                cur[1].append((cmd.strip(), desc.strip()))
            elif len(ln) <= 14 and not ln.startswith("【"):
                cur = (ln, [])
                groups.append(cur)
        groups = [(g, rows) for g, rows in groups if rows]

        f_cmd = _font(26, True)
        f_desc = _font(24)
        probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
        cmd_ws = [probe.textlength(c, font=f_cmd) for _, rows in groups for c, _ in rows] or [200]
        col1 = int(min(max(cmd_ws) + 6, 520))
        col1 = max(col1, 200)
        desc_x = PAD + 22 + col1 + 26
        desc_w = max(120, W - PAD - desc_x)

        layout = []
        n_rows = 0
        body_h = 0
        for gname, rows in groups:
            items = []
            for cmd, desc in rows:
                cmd_lines = _wrap(probe, cmd, f_cmd, col1) if probe.textlength(cmd, font=f_cmd) > col1 else [cmd]
                desc_lines = _wrap(probe, desc, f_desc, desc_w) if desc else []
                n = max(len(cmd_lines), len(desc_lines), 1)
                items.append((cmd_lines, desc_lines, n))
                n_rows += 1
                body_h += 62 + (n - 1) * 34
            body_h += 56 + 10
            layout.append((gname, items))

        h = 196 + body_h + 100
        img = Image.new("RGB", (W, h), (11, 13, 17))
        d = ImageDraw.Draw(img)
        _lw = _paste_brand(img, PAD, 38, 48)
        _tx = PAD + (_lw + 20 if _lw else 0)
        _brand = "功能菜单"
        d.text((_tx, 38 + 25), _brand,
               font=_fit_title_font(d, _brand, 54, W - PAD - _tx), fill=(244, 247, 252), anchor="lm")
        d.text((PAD, 118), "全部功能 · 发「菜单」回主菜单 · 共 %d 条" % n_rows,
               font=_font(26), fill=(150, 158, 172))

        y = 196
        idx = 0
        for gname, items in layout:
            color = MENU_SECTION_COLOR[idx % len(MENU_SECTION_COLOR)]
            idx += 1
            d.rounded_rectangle([PAD, y, W - PAD, y + 46], radius=8, fill=(28, 32, 40))
            d.rounded_rectangle([PAD, y, PAD + 5, y + 46], radius=2, fill=color)
            d.text((PAD + 24, y + 8), "▎" + gname, font=_font(26, True), fill=(206, 213, 224))
            y += 56
            for cmd_lines, desc_lines, n in items:
                yy = y + 12
                for i, ln in enumerate(cmd_lines):
                    d.text((PAD + 22, yy + i * 34), ln, font=f_cmd, fill=color)
                for i, ln in enumerate(desc_lines):
                    d.text((desc_x, yy + i * 34), ln, font=f_desc, fill=(166, 174, 188))
                y += 62 + (n - 1) * 34
            y += 10

        name, ver, author, qqgroup = _card_meta()
        f_foot = _font(FOOT_PX_MENU)
        d.text((PAD, h - 74), "鹿途商洛研发 · 发「菜单」查看全部功能 %s" % _now_txt(), font=f_foot, fill=FOOT_COLOR)
        d.text((PAD, h - 42), "作者 %s · QQ交流群 %s · %s" % (author, qqgroup, ver), font=f_foot, fill=FOOT_COLOR)
        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=1)
        return buf.getvalue()
    except Exception:
        log("渲染菜单卡失败：" + traceback.format_exc(limit=2))
        return None


CUR_USER = {}

C_ROW_ICON = [
    (216, 178, 106),
    (79, 169, 194),
    (110, 158, 118),
    (139, 132, 184),
    (192, 109, 99),
    (150, 158, 172),
]


BADGE_MAP = {"状态": "态", "在线": "在", "服务器": "服", "车队": "队", "新闻": "闻",
             "公告": "告", "活动": "活", "规则": "规", "团队": "队", "地图": "图",
             "玩家": "玩", "帮助": "助", "喜报": "喜", "喜 报": "喜", "我的": "我"}



_NUM_CN = "零一二三四五六七八九"


def _lunar_day(n):
    if n <= 10:
        return "初" + ("十" if n == 10 else _NUM_CN[n])
    if n < 20:
        return "十" + _NUM_CN[n % 10]
    if n == 20:
        return "二十"
    if n < 30:
        return "廿" + _NUM_CN[n % 10]
    return "三十"


def _lunar_month(m):
    return ["正", "二", "三", "四", "五", "六", "七", "八", "九", "十", "冬", "腊"][m - 1] + "月"


def render_sign_card(txt):
    """签到卡：日期 + 星期 + 一周七格（已签绿勾）+ 时间/农历"""
    if Image is None:
        return None
    try:
        import re as _re
        import datetime as _dt
        s0 = str(txt or "")
        m1 = _re.search(r"连续(?:签到)?[：:]\s*(\d+)", s0) or _re.search(r"连续\s*(\d+)\s*天", s0)
        m2 = _re.search(r"累计(?:签到)?[：:]\s*(\d+)", s0) or _re.search(r"累计\s*(\d+)\s*次", s0)
        m3 = _re.search(r"(\d{4}-\d{2}-\d{2})", s0)
        m4 = _re.search(r"(\d{1,2}:\d{2})", s0)
        streak = int(m1.group(1)) if m1 else 0
        total = int(m2.group(1)) if m2 else 0
        done = "已经签到" in s0
        try:
            today = _dt.date.fromisoformat(m3.group(1)) if m3 else _dt.date.today()
        except Exception:
            today = _dt.date.today()
        clock = m4.group(1) if m4 else _dt.datetime.now().strftime("%H:%M")

        lunar_txt = ""
        try:
            from lunardate import LunarDate
            ld = LunarDate.fromSolarDate(today.year, today.month, today.day)
            lunar_txt = "农历" + _lunar_month(ld.month) + _lunar_day(ld.day)
        except Exception:
            lunar_txt = ""

        W, H = 1000, 712
        PAD = 56
        img = Image.new("RGB", (W, H), C_BG)
        d = ImageDraw.Draw(img)

        _lw = _paste_brand(img, PAD, 44, 46)
        _tx = PAD + (_lw + 16 if _lw else 0)
        d.text((_tx, 44 + 23 - 8), "每日签到", font=_font(26, True), fill=(238, 241, 246), anchor="lm")
        d.text((PAD, 108), "今日已签到" if done else "签到成功", font=_font(56, True), fill=C_TXT)

        wk = "一二三四五六日"[today.weekday()]
        f_d = _font(26)
        d.text((PAD, 184), "%s　星期%s" % (today.strftime("%Y-%m-%d"), wk), font=f_d, fill=C_SUB)
        if lunar_txt:
            f_l = _font(24)
            d.text((W - PAD - int(d.textlength(lunar_txt, font=f_l)), 186), lunar_txt, font=f_l, fill=C_FOOT)

        usr = CUR_USER or {}
        nm = (usr.get("name") or "").strip()
        uin = str(usr.get("uin") or "").strip()
        if nm or uin:
            who = ("%s（QQ %s）" % (nm, uin)) if (nm and uin) else (nm or ("QQ " + uin))
            f_w = _font(22)
            d.text((PAD, 218), "@" + who, font=f_w, fill=(196, 184, 158))

        wy = 274
        gap = 10
        gw = int((W - PAD * 2 - gap * 6) // 7)
        monday = today - _dt.timedelta(days=today.weekday())
        start_day = today - _dt.timedelta(days=max(0, streak - 1))
        for i in range(7):
            day = monday + _dt.timedelta(days=i)
            x = PAD + i * (gw + gap)
            is_today = (day == today)
            signed = (start_day <= day <= today)
            d.rounded_rectangle([x, wy, x + gw, wy + 136], radius=13,
                                fill=(C_PANEL2 if signed else C_PANEL),
                                outline=(C_GOLD if is_today else C_LINE), width=1)
            d.text((x + gw // 2, wy + 20), "周" + "一二三四五六日"[i], font=_font(20),
                   fill=(C_GOLD if is_today else C_SUB), anchor="mm")
            d.text((x + gw // 2, wy + 60), "%02d" % day.day, font=_font(34, True),
                   fill=(C_TXT if signed else C_SUB), anchor="mm")
            if signed:
                cx, cy, r = x + gw // 2, wy + 110, 13
                d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(63, 145, 96))
                d.line([cx - 6, cy + 1, cx - 1, cy + 6], fill=(255, 255, 255), width=2)
                d.line([cx - 1, cy + 6, cx + 7, cy - 5], fill=(255, 255, 255), width=2)

        iy = wy + 172
        tiles = [("连续签到", "%d 天" % streak, C_GOLD),
                 ("累计签到", "%d 次" % total, C_MOSS),
                 ("签到时间", clock, C_TEAL),
                 ("今天", lunar_txt or "—", C_LILAC)]
        tg = 12
        tw2 = int((W - PAD * 2 - tg * 3) // 4)
        for i, (lab, val, col) in enumerate(tiles):
            x = PAD + i * (tw2 + tg)
            d.rounded_rectangle([x, iy, x + tw2, iy + 108], radius=14, fill=C_PANEL)
            d.rectangle([x, iy + 20, x + 3, iy + 88], fill=col)
            d.text((x + 22, iy + 18), lab, font=_font(21), fill=C_SUB)
            f_v = _font(27, True)
            while d.textlength(val, font=f_v) > tw2 - 40 and f_v.size > 17:
                f_v = _font(f_v.size - 2, True)
            d.text((x + 22, iy + 58), val, font=f_v, fill=C_TXT)

        name, ver, author, qqgroup = _card_meta()
        d.rectangle([PAD, H - 92, W - PAD, H - 90], fill=C_LINE)
        d.text((PAD, H - 70), "%s · 连续签到有奖励 · %s" % (author, _now_txt()), font=_font(20), fill=C_FOOT)
        fv2 = _font(20)
        d.text((W - PAD - int(d.textlength(ver, font=fv2)), H - 70), ver, font=fv2, fill=C_SUB)

        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=1)
        return buf.getvalue()
    except Exception:
        log("渲染签到卡失败：" + traceback.format_exc(limit=2))
        return None

def _badge_char(title):
    t = (title or "C").strip()
    for k, v in BADGE_MAP.items():
        if k in t:
            return v
    for ch in reversed(t):
        if "\u4e00" <= ch <= "\u9fff":
            return ch
    return t[0] if t else "C"


def _icon_color(label):
    if not label:
        return C_ROW_ICON[0]
    return C_ROW_ICON[sum(ord(c) for c in label[:2]) % len(C_ROW_ICON)]


FOOT_SRC = "数据来自平台公开接口 · cntir.ltchedui.com"
FOOT_TAG = "CNTIR"


def _plugin_ver():
    """卡面页脚的版本号：优先读插件 VERSION 文件，保证与实际版本一致"""
    for rel in ("VERSION", os.path.join("_core", "VERSION")):
        try:
            with open(os.path.join(PLUGIN_ROOT, rel), "r", encoding="utf-8") as fh:
                v = fh.read().strip()
            if v:
                return v if v[0] in "vV" else "v" + v
        except Exception:
            continue
    return None


def _card_meta():
    ver = _plugin_ver() or CFG.get("version") or "v1.0.0"
    author = CFG.get("author") or "鹿途-商洛"
    qqgroup = CFG.get("qq_group") or "567883529"
    name = CFG.get("bot_name") or "CN联运查询插件"
    return name, ver, author, qqgroup


def _now_txt():
    return datetime.now().strftime("%m-%d %H:%M")


def _txt_w(draw, s, font):
    try:
        return draw.textlength(s, font=font)
    except Exception:
        return len(s) * 20


def _fit_wrap(draw, text, font, maxw):
    out = []
    for raw in str(text).split("\n"):
        if not raw.strip():
            out.append("")
            continue
        line = ""
        for ch in raw:
            if _txt_w(draw, line + ch, font) <= maxw:
                line += ch
            else:
                out.append(line)
                line = ch
        out.append(line)
    return out


ROWS_RE = re.compile(r"^([^：:]{1,14})[：:]\s*(.+)$")


def parse_rows(text):
    """把 “标签：值” 的行抽成表格行；返回 (title_lines, rows, texts)"""
    title = []
    rows = []
    texts = []
    for raw in str(text).split("\n"):
        ln = raw.strip()
        if not ln:
            continue
        m = ROWS_RE.match(ln)
        if m and len(rows) < 14:
            lab, val = m.group(1).strip(), m.group(2).strip()
            if lab in ("数据来源", "来源", "数据"):
                continue
            parts = [val]
            if "\u3000" in val:
                parts = [x for x in val.split("\u3000") if x.strip()]
            rows.append((lab, parts[0].strip()))
            for extra_part in parts[1:]:
                m2 = ROWS_RE.match(extra_part)
                if m2:
                    rows.append((m2.group(1).strip(), m2.group(2).strip()))
                else:
                    rows.append((lab, extra_part.strip()))
        elif not rows and len(title) < 2:
            title.append(ln)
        else:
            texts.append(ln)
    return title, rows, texts


def render_row_card(title, subtitle, rows, texts=None, pill=None):
    """桃雾款式：大标题 + 圆角图标行表格 + 页脚署名"""
    if Image is None:
        return None
    try:
        W = 1400
        M = 22
        PAD = 46
        card_x0, card_x1 = M, W - M
        head_h = 208
        row_h = 110
        gap = 16
        n = len(rows)
        extra = 0
        if texts:
            extra = 26 + len(texts) * 56
        foot_h = 168
        H = head_h + 40 + n * (row_h + gap) + extra + foot_h
        img = Image.new("RGB", (W, H), (12, 14, 18))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([card_x0, M, card_x1, H - M], radius=34, fill=(22, 25, 32))

        f_title = _font(62, True)
        f_sub = _font(32)
        f_lab = _font(36)
        f_val = _font(38, True)
        f_foot = _font(38)   # 1400 宽行卡，字号按比例对齐其它卡页脚
        f_body = _font(36)

        # 左上角统一 CNTIR logo（原来的彩色圆 + 单字徽章已去掉）
        _lg_w = _paste_brand(img, card_x0 + PAD, M + 40 + 10, 86) or 0
        _tx = card_x0 + PAD + (_lg_w + 28 if _lg_w else 0)
        _cy = M + 40 + 10 + 43
        _maxw = card_x1 - PAD - 320 - _tx
        _brand = _sani(title) if title else "操作结果"
        d.text((_tx, _cy - 2), _brand, anchor="lm",
               font=_fit_title_font(d, _brand, 56, max(220, _maxw)),
               fill=(238, 241, 246))
        _sub_txt = subtitle or ""
        if _sub_txt:
            d.text((_tx, _cy + 54), _sub_txt, font=f_sub, fill=(158, 166, 180), anchor="lm")
        if pill:
            pw = _txt_w(d, pill, f_sub) + 56
            d.rounded_rectangle([card_x1 - PAD - pw, M + 46, card_x1 - PAD, M + 116], radius=36, fill=(228, 70, 74))
            d.text((card_x1 - PAD - pw + 28, M + 60), pill, font=f_sub, fill=(255, 255, 255))

        y = M + head_h
        d.line([card_x0 + PAD, y, card_x1 - PAD, y], fill=(62, 66, 78), width=2)
        y += 26

        for lab, val in rows:
            d.rounded_rectangle([card_x0 + PAD, y, card_x1 - PAD, y + row_h], radius=18, fill=(44, 48, 59))
            icx, icy = card_x0 + PAD + 54, y + row_h / 2
            d.ellipse([icx - 34, icy - 34, icx + 34, icy + 34], fill=_icon_color(lab))
            ch = lab[0] if lab else "·"
            cw = _txt_w(d, ch, _font(36, True))
            d.text((icx - cw / 2, icy - 24), ch, font=_font(36, True), fill=(255, 255, 255))
            d.text((icx + 48, y + 32), lab, font=f_lab, fill=(168, 174, 186))
            d.text((card_x0 + PAD + 330, y + 30), val, font=f_val, fill=(248, 250, 255))
            y += row_h + gap

        if texts:
            y += 6
            for ln in texts:
                for w in _fit_wrap(d, ln, f_body, card_x1 - card_x0 - PAD * 2):
                    d.text((card_x0 + PAD, y), w, font=f_body, fill=(200, 206, 220))
                    y += 52
                y += 8

        name, ver, author, qqgroup = _card_meta()
        fy = H - M - foot_h + 22
        d.text((card_x0 + PAD, fy), "%s · 数据来自平台公开接口  %s" % (name, _now_txt()), font=f_foot, fill=FOOT_COLOR)
        d.text((card_x0 + PAD, fy + 52), "作者 %s · QQ交流群 %s · %s" % (author, qqgroup, ver), font=f_foot, fill=FOOT_COLOR)

        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=1)
        return buf.getvalue()
    except Exception:
        log("渲染行卡失败：" + traceback.format_exc(limit=2))
        return None


# 官网职位配色（来自 https://cntir.ltchedui.com/api/team）
ROLE_COLORS = {
    "站长": (239, 51, 64),
    "附加团队经理": (104, 73, 162),
    "支持团队经理": (225, 35, 105),
    "活动经理": (21, 101, 192),
    "游戏管理员": (215, 56, 45),
    "附加团队": (103, 58, 183),
    "见习支持": (255, 163, 194),
    "活动团队": (30, 136, 229),
}


def role_color(name):
    """按官网职位名取色；支持「见习支持 | 商洛」这种签名写法与英文名。"""
    s = (name or "").split("|")[0].strip()
    if s in ROLE_COLORS:
        return ROLE_COLORS[s]
    for k, v in ROLE_COLORS.items():
        if k and (k in s or s in k):
            return v
    en = {"Owner": "站长", "Add-On Manager": "附加团队经理", "Support Team Manager": "支持团队经理",
          "Event Manager": "活动经理", "Game Moderator": "游戏管理员", "Add-on": "附加团队",
          "Support Trainee": "见习支持", "Event Team": "活动团队"}
    for k, v in en.items():
        if k.lower() in (name or "").lower():
            return ROLE_COLORS[v]
    return (200, 200, 200)


def render_milestone_card(stage, stats, period_word):
    """喜报卡：红金报头 + 金色大数字 + 数据格 + 感谢段 + 群/KOOK + 职位色落款"""
    if Image is None:
        return None
    try:
        ms = CFG.get("milestone") or {}
        kook = ms.get("kook_url") or "https://kook.vip/HRtP8J"
        qq = str(CFG.get("qq_group") or QQ_GROUP)
        sign = ms.get("signature") or "见习支持 | 商洛"
        role = sign.split("|")[0].strip()
        who = sign.split("|")[-1].strip() if "|" in sign else ""
        role_c = role_color(sign)
        thanks = ms.get("thanks_paragraphs") or [
            "感谢各位对 CNTIR 平台的信任与支持，感谢每一位车队负责人把伙伴们带到这里，"
            "也感谢所有车友愿意把里程和故事留在这块平台上。",
            "愿每一位车友平安出行、路路顺畅，愿各个车队越聚越多、跑得越来越远。",
        ]

        W = 1000
        PAD = 48
        inner = W - PAD * 2

        f_rib = _font(88, True)
        f_sub = _font(27)
        f_num = _font(168, True)
        f_unit = _font(44, True)
        f_cap = _font(26)
        f_lab = _font(25)
        f_val = _font(40, True)
        f_sec = _font(32, True)
        f_para = _font(30)
        f_chip_l = _font(23)
        f_chip_v = _font(31, True)
        f_sign_r = _font(40, True)
        f_sign_n = _font(44, True)
        f_small = _font(22)

        probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
        par_lines = []
        for para in thanks:
            for ln in _fit_wrap(probe, para, f_para, inner - 56):
                par_lines.append(ln)
            par_lines.append("")
        while par_lines and not par_lines[-1]:
            par_lines.pop()
        para_h = sum(46 if ln else 22 for ln in par_lines)

        tiles = [
            ("在线", str(stats.get("players_online", 0)), (79, 169, 194)),
            ("车队", str(stats.get("vtcs", 0)), (216, 178, 106)),
            ("服务器", str(stats.get("servers_online", stats.get("servers", 0))), (110, 158, 118)),
            ("累计里程", human_km(stats.get("distance_km", 0)) + " km", (192, 109, 99)),
        ]

        Y_RIB, H_RIB = 60, 126
        Y_SUB = 214
        Y_BASE = 452
        Y_CAP = 478
        Y_LINE = 532
        Y_TILE, H_TILE = 566, 126
        Y_SEC = 742
        Y_PARA = 806
        Y_CHIP = Y_PARA + para_h + 52
        H_CHIP = 88
        Y_SIGN = Y_CHIP + H_CHIP + 70
        H = Y_SIGN + 160

        img = Image.new("RGB", (W, H), (10, 10, 12))
        d = ImageDraw.Draw(img)

        top_h = 620
        for i in range(H):
            t = min(1.0, i / float(top_h))
            r = int(56 - 46 * t)
            g = int(22 - 12 * t)
            b = int(26 - 14 * t)
            d.line([(0, i), (W, i)], fill=(r, g, b))
        d = ImageDraw.Draw(img)

        d.rectangle([0, 0, W, 6], fill=(216, 178, 106))
        d.rectangle([0, H - 4, W, H], fill=(74, 62, 40))
        for cx in (PAD, W - PAD - 34):
            d.rectangle([cx, 34, cx + 34, 37], fill=(216, 178, 106))
            d.rectangle([cx, 34, cx + 3, 68], fill=(216, 178, 106))

        def ctext(y, s, font, fill):
            d.text(((W - _txt_w(d, s, font)) / 2, y), s, font=font, fill=fill)

        # 报头：两字按墨迹宽度精确居中
        c1, c2 = "喜", "报"
        b1 = d.textbbox((0, 0), c1, font=f_rib, anchor="la")
        b2 = d.textbbox((0, 0), c2, font=f_rib, anchor="la")
        iw1, iw2 = b1[2] - b1[0], b2[2] - b2[0]
        cgap = 34
        rib_w = iw1 + cgap + iw2 + 108
        rx = (W - rib_w) / 2
        d.rounded_rectangle([rx, Y_RIB, rx + rib_w, Y_RIB + H_RIB], radius=18, fill=(190, 32, 38))
        d.rounded_rectangle([rx + 6, Y_RIB + 6, rx + rib_w - 6, Y_RIB + H_RIB - 6],
                            radius=13, outline=(255, 214, 102), width=3)
        ty = Y_RIB + 16
        d.text((rx + 54 - b1[0], ty - b1[1]), c1, font=f_rib, fill=(255, 248, 236), anchor="la")
        d.text((rx + 54 - b1[0] + iw1 + cgap - b2[0], ty - b2[1]), c2,
               font=f_rib, fill=(255, 248, 236), anchor="la")

        ctext(Y_SUB, "%s · CNTIR 平台注册人数突破" % (period_word or ""), f_sub, (206, 194, 176))

        num = "{:,}".format(int(stage or 0))
        nb = d.textbbox((0, 0), num, font=f_num, anchor="ls")
        nw = nb[2] - nb[0]
        uw = _txt_w(d, "人", f_unit)
        gap = 34
        x_start = (W - (nw + gap + uw)) / 2
        d.text((x_start - nb[0], Y_BASE), num, font=f_num, fill=(255, 205, 84), anchor="ls")
        d.text((x_start + nw + gap, Y_BASE - 2), "人", font=f_unit, fill=(255, 226, 160), anchor="ls")
        ctext(Y_CAP, "位车友已加入 CNTIR", f_cap, (172, 164, 152))

        d.line([PAD + 130, Y_LINE, W - PAD - 130, Y_LINE], fill=(96, 80, 54), width=2)
        d.polygon([(W / 2, Y_LINE - 7), (W / 2 + 7, Y_LINE), (W / 2, Y_LINE + 7), (W / 2 - 7, Y_LINE)],
                  fill=(216, 178, 106))

        gap = 14
        tw = (inner - gap * 3) / 4
        for i, (lab, val, color) in enumerate(tiles):
            x = PAD + i * (tw + gap)
            d.rounded_rectangle([x, Y_TILE, x + tw, Y_TILE + H_TILE], radius=14,
                                fill=(25, 23, 28), outline=(54, 47, 44), width=1)
            d.rounded_rectangle([x, Y_TILE, x + tw, Y_TILE + 5], radius=2, fill=color)
            d.text((x + 18, Y_TILE + 25), lab, font=f_lab, fill=(156, 148, 140))
            fv = f_val
            while _txt_w(d, val, fv) > tw - 36 and fv.size > 22:
                fv = _font(fv.size - 4, True)
            d.text((x + 18, Y_TILE + 62), val, font=fv, fill=(244, 241, 236))

        d.rounded_rectangle([PAD, Y_SEC - 3, PAD + 6, Y_SEC + 32], radius=3, fill=(216, 178, 106))
        d.text((PAD + 22, Y_SEC), "感谢与期许", font=f_sec, fill=(244, 240, 232))
        yy = Y_PARA
        for ln in par_lines:
            if not ln:
                yy += 22
                continue
            d.text((PAD + 22, yy), ln, font=f_para, fill=(204, 200, 194))
            yy += 46

        def chip(x, label, value, fg, bg, border):
            lw_ = _txt_w(d, label, f_chip_l)
            vw_ = _txt_w(d, value, f_chip_v)
            w_ = max(lw_, vw_) + 40
            d.rounded_rectangle([x, Y_CHIP, x + w_, Y_CHIP + H_CHIP], radius=15,
                                fill=bg, outline=border, width=2)
            d.text((x + 20, Y_CHIP + 14), label, font=f_chip_l, fill=(150, 146, 140))
            d.text((x + 20, Y_CHIP + 43), value, font=f_chip_v, fill=fg)
            return w_

        w1 = chip(PAD, "QQ 交流群", qq, (116, 218, 148), (22, 40, 30), (56, 118, 80))
        chip(PAD + w1 + 16, "KOOK 频道", kook.replace("https://", ""),
             (118, 178, 250), (20, 30, 46), (52, 94, 148))

        # 落款：官网职位配色（职位与名字同色）
        xr = W - PAD
        d.text((xr, Y_SIGN - 4), "此致，", font=_font(34), fill=(198, 192, 184), anchor="ra")
        y2 = Y_SIGN + 44
        nw2 = _txt_w(d, who, f_sign_n)
        rw = _txt_w(d, role, f_sign_r)
        sep_w = _txt_w(d, " | ", f_sign_r)
        dot = 9
        total = dot * 2 + 10 + rw + sep_w + nw2
        xa = xr - total
        d.ellipse([xa, y2 + 20, xa + dot * 2, y2 + 20 + dot * 2], fill=role_c)
        xr2 = xa + dot * 2 + 10
        d.text((xr2, y2), role, font=f_sign_r, fill=role_c)
        d.text((xr2 + rw, y2), " | ", font=f_sign_r, fill=role_c)
        d.text((xr2 + rw + sep_w, y2 - 2), who, font=f_sign_n, fill=role_c)

        name, ver, author, _q = _card_meta()
        d.text((PAD, H - 44), "CNTIR查询 %s · cntir.ltchedui.com" % ver,
               font=f_small, fill=(116, 112, 108))

        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True)
        return buf.getvalue()
    except Exception:
        log("渲染喜报卡失败：" + traceback.format_exc(limit=2))
        return None










# ------------------------ 通用文字卡（列表类回复的兜底） ------------------------

# ============================ 接口层 ============================

def _cache_get(key):
    item = _cache.get(key)
    if not item:
        return None
    when, val = item
    if time.time() - when > CACHE_TTL:
        return None
    return val


async def api_get(session, path, params=None, ttl=None):
    """调 CNTIR 接口；失败返回 {"_error": "原因"}"""
    key = path + "?" + urllib.parse.urlencode(params or {})
    cached = _cache_get(key)
    if cached is not None:
        return cached
    url = API_BASE.rstrip("/") + "/" + path.lstrip("/")
    headers = {"Referer": REFERER, "User-Agent": UA, "Accept": "application/json"}
    try:
        async with session.get(url, params=params, headers=headers, timeout=aiohttp.ClientTimeout(total=12)) as r:
            body = await r.text()
            if r.status != 200:
                return {"_error": "接口 {} 返回 {}".format(path, r.status)}
            data = json.loads(body)
    except asyncio.TimeoutError:
        return {"_error": "接口 {} 超时".format(path)}
    except Exception as e:
        return {"_error": "接口 {} 出错：{}".format(path, e)}
    _cache[key] = (time.time(), data)
    return data


# ============================ 文案渲染 ============================

def fmt_stats(d):
    if "_error" in d:
        return d["_error"]
    return (
        "【CNTIR 平台状态】\n"
        "在线司机：{} 人\n"
        "开放服务器：{} / 共 {} 个（在线 {}）\n"
        "注册人数：{} 人\n"
        "车队：{} 家　活动：{} 场待开始\n"
        "今日峰值：{} 人\n"
        "累计交付：{} 单　累计里程：{} km\n"
        "数据来源：{}"
    ).format(
        d.get("players_online", 0),
        d.get("servers_online", 0),
        d.get("servers", 0),
        d.get("servers_online", 0),
        d.get("users", 0),
        d.get("vtcs", 0),
        d.get("events_upcoming", 0),
        d.get("peak_today", 0),
        d.get("deliveries", 0),
        human_km(d.get("distance_km", 0)),
        SITE,
    )


def fmt_servers(d):
    if "_error" in d:
        return d["_error"]
    items = d if isinstance(d, list) else d.get("items", [])
    if not items:
        return "【服务器】现在没有开着的服务器。\n开服情况看这里：{}/servers".format(SITE)
    lines = ["【服务器】共 {} 个\n".format(len(items))]
    for i, s in enumerate(items, 1):
        name = s.get("name") or s.get("title") or "服务器 {}".format(s.get("id", i))
        online = s.get("players") if isinstance(s.get("players"), int) else s.get("online", 0)
        cap = s.get("max_players") or s.get("capacity") or s.get("max", "?")
        mark = []
        if s.get("collision"):
            mark.append("碰撞")
        if s.get("event") or s.get("event_room"):
            mark.append("活动")
        lines.append("{}. {}　{}/{} 人{}".format(i, name, online, cap, "（" + "/".join(mark) + "）" if mark else ""))
    return "\n".join(lines)


def fmt_online(d_stats, d_servers):
    if "_error" in d_stats:
        return d_stats["_error"]
    text = (
        "【在线情况】\n"
        "当前在线：{} 人\n"
        "今日峰值：{} 人\n"
        "开放服务器：{} 个"
    ).format(
        d_stats.get("players_online", 0),
        d_stats.get("peak_today", 0),
        d_stats.get("servers_online", 0),
    )
    items = d_servers if isinstance(d_servers, list) else d_servers.get("items", [])
    if items:
        text += "\n\n各服人数："
        for s in items[:10]:
            text += "\n· {}　{} 人".format(s.get("name", "?"), s.get("players", s.get("online", 0)))
    return text


def fmt_map(d):
    if "_error" in d:
        return d["_error"]
    items = d.get("servers", [])
    text = "【联运实时地图】\n{}\n/map".format(SITE)
    if items:
        text += "\n\n当前图上：" + "、".join(
            "{} {} 人".format(s.get("name", "?"), s.get("players", 0)) for s in items[:8]
        )
    else:
        text += "\n\n现在地图上没有在线司机。"
    return text


def fmt_vtc_list(d, page=1):
    if "_error" in d:
        return d["_error"]
    items = d.get("items", [])
    total = d.get("total", len(items))
    if not items:
        return "【车队】没有查到车队。"
    per = 10
    pages = max(1, (len(items) + per - 1) // per)
    page = max(1, min(page, pages))
    chunk = items[(page - 1) * per: page * per]
    lines = ["【车队列表】共 {} 家，第 {}/{} 页（车队 {} 看下一页）\n".format(total, page, pages, page + 1 if page < pages else 1)]
    for v in chunk:
        _lv = vtc_level(v)
        lines.append(
            "· {}. {}　{} 人{}【{}】\n  {}".format(
                v.get("id", "?"),
                v.get("tag") or v.get("name", "?"),
                v.get("members", 0),
                "【招募中】" if v.get("recruiting") else "",
                VTC_LEVEL_TXT[_lv],
                v.get("name", ""),
            )
        )
    lines.append("\n车队详情 <ID> 看单支，找队 <关键词> 搜索")
    return "\n".join(lines)


def fmt_vtc_rank(d):
    if "_error" in d:
        return d["_error"]
    items = sorted(d.get("items", []), key=lambda x: int(x.get("members", 0) or 0), reverse=True)[:15]
    if not items:
        return "【车队排名】没有数据。"
    lines = ["【车队人数排名】前 {} 名\n".format(len(items))]
    for i, v in enumerate(items, 1):
        lines.append("{}. {}　{} 人　ID {}".format(i, v.get("tag") or v.get("name", "?"), v.get("members", 0), v.get("id", "?")))
    return "\n".join(lines)


def fmt_vtc_detail(d):
    if "_error" in d:
        return d["_error"]
    if not d.get("id"):
        return "没找到这个车队，试试 找队 <关键词>。"
    members = d.get("members", [])
    lines = [
        "【车队详情】",
        "{}（{}）".format(d.get("name", "?"), d.get("tag", "")),
        "ID：{}　成员：{} 人　{}".format(d.get("id", "?"), len(members), "招募中" if d.get("recruiting") else "未招募"),
        "认证：{}".format(VTC_LEVEL_TXT[vtc_level(d)]),
        "语言：{}　建队：{}".format(d.get("language", "—"), ts(d.get("created"))),
    ]
    if d.get("slogan"):
        lines.append("标语：{}".format(d["slogan"]))
    if members:
        lines.append("\n成员：")
        for m in members[:15]:
            pos = (m.get("position") or {}).get("name") or m.get("role", "")
            lines.append("· {}（{}）".format(m.get("name", "?"), pos))
        if len(members) > 15:
            lines.append("… 还有 {} 人".format(len(members) - 15))
    return "\n".join(lines)


def fmt_vtc_search(d, kw):
    if "_error" in d:
        return d["_error"]
    items = d.get("vtcs", [])
    if not items:
        return "没找到含「{}」的车队。".format(kw)
    lines = ["【找队：{}】共 {} 家".format(kw, len(items))]
    for v in items[:10]:
        lines.append("· {}　{} 人　ID {}".format(v.get("tag") or v.get("name", "?"), v.get("members", 0), v.get("id", "?")))
    return "\n".join(lines)


def fmt_events(d):
    if "_error" in d:
        return d["_error"]
    items = d.get("items", [])
    if not items:
        return "【活动】现在没有排期的联运活动。\n活动页：{}/events".format(SITE)
    lines = ["【活动】待开始 {} 场".format(len(items))]
    for e in items[:8]:
        lines.append(
            "· {}（ID {}）\n  {}\n  报名 {} 人".format(
                e.get("title") or e.get("name", "?"),
                e.get("id", "?"),
                ts(e.get("start") or e.get("start_at") or e.get("time")),
                e.get("joined") or e.get("regs") or e.get("signups", 0),
            )
        )
    lines.append("\n活动详情 <ID> 看具体路线")
    return "\n".join(lines)


def fmt_event_detail(d):
    if "_error" in d:
        return d["_error"]
    if not d.get("id"):
        return "没找到这个活动。"
    lines = ["【活动详情】", d.get("title") or d.get("name", "?"), "开始：{}".format(ts(d.get("start") or d.get("start_at")))]
    for k, label in (("meet", "集合"), ("depart", "出发"), ("route", "路线"), ("server", "服务器")):
        if d.get(k):
            lines.append("{}：{}".format(label, d.get(k)))
    if d.get("body") or d.get("descr"):
        lines.append("\n" + strip_md(d.get("body") or d.get("descr"))[:600])
    return "\n".join(lines)


def fmt_ann(d):
    if "_error" in d:
        return d["_error"]
    items = d if isinstance(d, list) else d.get("items", [])
    if not items:
        return "【公告】暂时没有公告。"
    lines = ["【平台公告】共 {} 条".format(len(items))]
    for a in items[:3]:
        lines.append("· {}　{}".format(ts(a.get("created")), a.get("level", "")))
        lines.append("  " + strip_md(a.get("body", ""))[:400])
        if a.get("url"):
            lines.append("  " + a["url"])
    return "\n".join(lines)


def fmt_news(d, idx=0):
    if "_error" in d:
        return d["_error"]
    items = d.get("items", [])
    if not items:
        return "【新闻】暂时没有内容。"
    if idx <= 0:
        lines = ["【开发日志 / 新闻】共 {} 条（新闻 <序号> 看正文）".format(d.get("total", len(items)))]
        for i, n in enumerate(items[:8], 1):
            lines.append("{}. {}　{}".format(i, n.get("title", "?"), ts(n.get("created"))))
        return "\n".join(lines)
    n = items[min(idx, len(items)) - 1]
    lines = [
        "【新闻 {}】{}".format(idx, n.get("title", "?")),
        "时间：{}　分类：{}".format(ts(n.get("created")), n.get("category", "—")),
        "",
        strip_md(n.get("summary", ""))[:600],
    ]
    if n.get("id"):
        lines.append("\n全文：{}/news/{}".format(SITE, n["id"]))
    return "\n".join(lines)


def fmt_user(d):
    if "_error" in d:
        return d["_error"]
    if not d.get("id"):
        return "没找到这个玩家。"
    totals = d.get("totals") or {}
    vtc = d.get("vtc") or {}
    lines = [
        "【玩家档案】",
        "{}（ID {}）".format(d.get("name", "?"), d.get("id", "?")),
        "职位：{}".format((d.get("position") or {}).get("name") or d.get("role", "玩家")),
        "车队：{}{}".format(vtc.get("name", "无"), "（{}）".format(vtc.get("role")) if vtc.get("role") else ""),
        "国家：{}　语言：{}".format(d.get("country", "—"), d.get("languages", "—")),
        "最近在线：{}".format(ts(d.get("last_seen"))),
        "注册：{}".format(ts(d.get("created"))),
    ]
    if totals:
        keys = [
            ("deliveries", "交付", " 单"),
            ("distance_km", "里程", " km"),
            ("revenue", "收入", " €"),
        ]
        seg = []
        for k, label, unit in keys:
            if totals.get(k) is not None:
                seg.append("{}{}{}".format(label, human_km(totals.get(k)), unit))
        if seg:
            lines.append("累计：" + "　".join(seg))
    if d.get("banned"):
        ban = d.get("ban") or {}
        lines.append("状态：封禁中（{}）".format(ban.get("reason", "未说明")))
    else:
        lines.append("状态：正常")
    lines.append("\n档案页：{}/user/{}".format(SITE, d.get("id")))
    return "\n".join(lines)


def fmt_search(d, kw):
    if "_error" in d:
        return d["_error"]
    users = d.get("users", [])
    vtcs = d.get("vtcs", [])
    if not users and not vtcs:
        return "没搜到「{}」。试试 查询 <ID>。".format(kw)
    lines = ["【搜索：{}】".format(kw)]
    if users:
        lines.append("\n玩家：")
        for u in users[:6]:
            lines.append("· {}（ID {}）{}".format(u.get("name", "?"), u.get("id", "?"), (u.get("position") or {}).get("name", "")))
    if vtcs:
        lines.append("\n车队：")
        for v in vtcs[:6]:
            lines.append("· {}　{} 人　ID {}".format(v.get("tag") or v.get("name", "?"), v.get("members", 0), v.get("id", "?")))
    return "\n".join(lines)


def fmt_team(d):
    if "_error" in d:
        return d["_error"]
    pos = d.get("positions", [])
    if not pos:
        return "【团队】没有数据。"
    lines = ["【官方团队职位】"]
    for p in sorted(pos, key=lambda x: -(int(x.get("level", 0) or 0))):
        dept = (p.get("department") or {}).get("name", "")
        lines.append("\n· {}（{}）{} {}".format(
            p.get("name", "?"), p.get("name_en", ""), p.get("color", ""), "[{}]".format(dept) if dept else ""
        ))
        if p.get("descr"):
            lines.append("  " + p["descr"][:120])
        names = [m.get("name", "") for m in p.get("members", [])][:8]
        if names:
            lines.append("  成员：" + "、".join(names))
    return "\n".join(lines)


def fmt_rules(d):
    if "_error" in d:
        return d["_error"]
    body = strip_md(d.get("body", ""))
    return clip("【服务器规则】\n" + body + "\n\n全文：" + SITE + "/rules", 1500)


CFG_QQ_GROUP = QQ_GROUP


HELP = """【CNTIR 查询机器人 · 指令表】
交流群 {} · 指令不用带 /，@我 也能用

平台
· 状态 → 总览：在线 / 注册 / 车队 / 里程
· 服务器 → 开服名单与实时人数
· 在线 → 在线人数与各服分布
· 地图 → 联运实时地图
· 检测开服 → 与上次比对开服增减

车队
· 车队 → 车队列表（车队 2 翻页）
· 车队排名 → 按人数排序
· 车队详情 ID → 标语 / 成员 / 建队时间
· 找队 关键词 → 搜索车队
· 我的车队 → 自己所属车队档案

内容
· 活动 → 联运活动列表
· 活动详情 ID → 单个活动详情
· 公告 → 平台公告
· 新闻 → 新闻与开发日志
· 新闻 序号 → 看某条正文
· 团队 → 官方职位分级
· 规则 → 服务器规则摘要
· 更新 → 插件版本与平台更新

玩家
· 查询 ID或名字 → 玩家档案（也可只发 ID）
· 绑定 CN编号 → 绑定后发「我的」
· 我的 → 查自己的档案
· 解绑 → 解除绑定

工具
· 计算 算式 → 加减乘除 / 乘方
· 签到 → 每日签到
· 签到榜 → 累计签到排行
· 运势 → 今日运势
· 喜报 → 生成一张测试喜报
· 版本 → 插件版本与数据来源

数据来源：{}""".format(CFG_QQ_GROUP, SITE)


# ============================ 注册人数里程碑喜报 ============================

CFG = {}
LAST_MS = {}
LAST_CARD = {}


def note_card(kind, data):
    LAST_CARD.clear()
    LAST_CARD.update({"kind": kind, "at": time.time(), "data": data or {}})


def _period_word():
    h = datetime.now().hour
    if h < 5:
        return "深夜"
    if h < 8:
        return "清晨"
    if h < 11:
        return "上午"
    if h < 13:
        return "午间"
    if h < 17:
        return "午后"
    if h < 19:
        return "傍晚"
    return "晚间"


def build_notice(users, base, stats=None):
    """生成喜报文本"""
    ms = CFG.get("milestone") or {}
    kook = ms.get("kook_url") or "https://kook.vip/HRtP8J"
    sign = ms.get("signature") or "见习支持 | 商洛"
    hundred = (users % 100 == 0)
    head = "【喜 报】\n"
    if hundred:
        head += "CNTIR 平台注册人数突破 {} 人！\n".format(users)
    else:
        head += "{}传来喜讯——CNTIR 平台注册人数突破 {} 人！\n".format(_period_word(), users)

    lines = [head.rstrip()]
    lines.append("")
    lines.append("从 {} 人走到 {} 人，感谢各位车友这段时间的信任与陪伴。".format(base, users))
    if stats:
        try:
            lines.append("当前在线 {} 人，车队 {} 家，累计交付 {} 单，累计里程 {} km。".format(
                stats.get("players_online", 0),
                stats.get("vtcs", 0),
                stats.get("deliveries", 0),
                human_km(stats.get("distance_km", 0)),
            ))
        except Exception:
            pass
    lines.append("")
    lines.append("也感谢车队负责人和每一位在路上守规矩、跑长途的司机——")
    lines.append("是你们把每一段真实里程、每一次准点交付留在了平台上。")
    lines.append("")
    lines.append("愿每一位车友平安出行、路路顺畅；")
    lines.append("愿各个车队兄弟越聚越多、跑得越来越远；")
    lines.append("愿 CNTIR 继续陪大家跑遍每一座城市，记录每一段真实里程。")
    lines.append("")
    lines.append("QQ 交流群：{}　KOOK：{}".format(CFG.get("qq_group") or QQ_GROUP, kook))
    lines.append("此致")
    lines.append(sign)
    return clip("\n".join(lines))


def ms_state():
    st = load_json(MS_PATH, {})
    if not isinstance(st, dict):
        st = {}
    st.setdefault("announced", None)
    st.setdefault("step", int((CFG.get("milestone") or {}).get("step") or 50))
    return st


async def milestone_notice(session, stamp=None):
    """检查注册人数是否跨过 50/100 的整数档；跨了就返回喜报文本（只返回一次）"""
    ms = CFG.get("milestone") or {}
    if not ms.get("enabled", True):
        return None
    st = ms_state()
    step = int(ms.get("step") or st.get("step") or 50)
    d = await api_get(session, "stats", ttl=30)
    if "_error" in d:
        return None
    try:
        users = int(d.get("users") or 0)
    except Exception:
        return None
    if users <= 0:
        return None
    target = (users // step) * step
    announced = st.get("announced")
    if announced is None:
        # 第一次运行：把当前档位当作已宣布，避免一上线就补发一堆旧喜报
        st["announced"] = target
        st["users"] = users
        save_json(MS_PATH, st)
        log("里程碑基线：当前 {} 人，已记到 {} 人档".format(users, target))
        return None
    if target <= int(announced):
        if st.get("users") != users:
            st["users"] = users
            save_json(MS_PATH, st)
        return None
    base = int(announced)
    st["announced"] = target
    st["users"] = users
    st["at"] = int(time.time())
    save_json(MS_PATH, st)
    LAST_MS.clear()
    LAST_MS.update({"stage": target, "base": base, "stats": d or {}, "period": _period_word()})
    log("里程碑触发：{} → {} 人".format(base, target))
    return build_notice(target, base, d)


# ============================ 指令分发 ============================

RE_RANK = re.compile(r"^(车队排名|车队榜)$")
RE_VTCLIST = re.compile(r"^车队(\s*(\d+))?$")
RE_VTCDET = re.compile(r"^车队详情\s*#?(\d+)$")
RE_FINDTEAM = re.compile(r"^找队\s*(.+)$")
RE_EVENTDET = re.compile(r"^活动详情\s*#?(\d+)$")
RE_NEWS = re.compile(r"^新闻(\s*(\d+))?$")
RE_USER = re.compile(r"^(查询|玩家|档案)\s*(.+)$", re.S)
RE_BIND = re.compile(r"^绑定\s*#?(\d+)$")


async def handle(session, uid, text):
    """输入一句话，返回回复文本；不认识就返回 None（不理会）"""
    t = (text or "").strip()
    t = re.sub(r"^\[CQ:[^\]]+\]", "", t)
    t = t.strip()
    for p in ("/", "／", "!", "！", "。", "#", "＃"):
        while t.startswith(p):
            t = t[1:].strip()
    t = re.sub(r"\s+", " ", t)
    if not t:
        return None
    low = t.lower()

    if low in ("帮助", "help", "菜单", "指令", "menu", "?"):
        return HELP
    if low in ("版本", "version", "版本号"):
        return "CNTIR查询机器人 %s · 纯 CN 查询插件 · 数据来自 cntir.ltchedui.com · 交流群 %s" % (
            CFG.get("version") or "", CFG.get("qq_group") or QQ_GROUP)

    # ---- 喜报（测试出图） ----
    if t in ("喜报", "喜报测试", "测试喜报", "喜报 测试"):
        d = await api_get(session, "stats", ttl=30)
        try:
            users = int(d.get("users") or 0)
        except Exception:
            users = 0
        if users <= 0:
            return d.get("_error") or "统计接口没返回注册人数，稍后再试。"
        step = int((CFG.get("milestone") or {}).get("step") or 50)
        base = max(0, users - step)
        LAST_MS.clear()
        LAST_MS.update({"stage": users, "base": base, "stats": d or {}, "period": _period_word()})
        log("喜报测试：按当前 {} 人出一张喜报卡".format(users))
        return build_notice(users, base, d)

    # ---- 检测开服（与上次比对） ----
    if t in ("检测开服", "开服检测", "查开服", "开服状态"):
        d = await api_get(session, "servers", ttl=15)
        if "_error" in d:
            return d["_error"]
        items = d if isinstance(d, list) else (d or {}).get("items") or []
        cur = len(items)
        st = load_json(PUSH_PATH, {})
        if not isinstance(st, dict):
            st = {}
        prev = st.get("servers_count")
        st["servers_count"] = cur
        save_json(PUSH_PATH, st)
        head = "【开服检测】当前开服 {} 个".format(cur)
        if prev is None:
            head += "（已记下基线，下次有增减会提示）"
        elif cur > int(prev):
            head += "，比上次多开 {} 个".format(cur - int(prev))
        elif cur < int(prev):
            head += "，比上次少开 {} 个".format(int(prev) - cur)
        else:
            head += "（与上次持平）"
        note_card("servers", d)
        return head + "\n\n" + fmt_servers(d)

    # ---- 更新日志 ----
    if t in ("更新", "更新日志", "版本更新"):
        d = await api_get(session, "news")
        items = (d or {}).get("items") or []
        dev = [x for x in items if x.get("category") == "devblog"] or items
        note_card("news", d)
        lines = ["【更新】CNTIR查询 %s · 平台更新 %d 条" % (CFG.get("version") or "", len(dev))]
        for i, n in enumerate(dev[:6], 1):
            lines.append("{}. {}　{}".format(i, n.get("title", "?"), ts(n.get("created"))))
        lines.append("")
        lines.append("交流群 {} · 全文 {}/news".format(CFG.get("qq_group") or QQ_GROUP, SITE))
        return "\n".join(lines)

    # ---- 计算 ----
    m = re.match(r"^(计算|算一下|算|calc)\s*(.+)$", t, re.I)
    if m:
        out = safe_calc(m.group(2))
        if out is None:
            return "算不出来，只支持数字和 + - * / ** ( ) 。"
        return "【计算】\n{} = {}".format(m.group(2).strip(), out)

    # ---- 签到 / 趣味 ----
    if t in ("签到", "打卡", "每日签到"):
        return do_checkin(uid or "")
    if t in ("签到榜", "签到排名", "签到表"):
        return checkin_rank()
    if t in ("运势", "今日运势", "抽签", "运气"):
        return fortune(uid or "")
    if t in ("状态", "统计", "CNTIR", "cntir", "平台", "总览"):
        d = await api_get(session, "stats")
        note_card("stats", d)
        return fmt_stats(d)
    if t in ("服务器", "服", "开服", "服列表"):
        d = await api_get(session, "servers")
        note_card("servers", d)
        return fmt_servers(d)
    if t in ("在线", "在线人数"):
        s1, s2 = await asyncio.gather(api_get(session, "stats"), api_get(session, "servers"))
        note_card("online", {"stats": s1, "servers": s2})
        return fmt_online(s1, s2)
    if t in ("地图", "实时地图", "联运地图"):
        return fmt_map(await api_get(session, "map"))

    m = RE_RANK.match(t)
    if m:
        d = await api_get(session, "vtc")
        note_card("vtc_rank", d)
        return fmt_vtc_rank(d)
    m = RE_VTCLIST.match(t)
    if m:
        page = int(m.group(2) or 1)
        d = await api_get(session, "vtc")
        note_card("vtc_list", dict(d if isinstance(d, dict) else {}, _page=page))
        return fmt_vtc_list(d, page)
    m = RE_VTCDET.match(t)
    if m:
        d = await api_get(session, "vtc/{}".format(m.group(1)))
        note_card("vtc", d)
        return fmt_vtc_detail(d)
    m = RE_FINDTEAM.match(t)
    if m:
        kw = m.group(1).strip()
        return fmt_vtc_search(await api_get(session, "vtc", {"q": kw}), kw)

    if t in ("活动", "活动列表", "联运", "联运活动"):
        d = await api_get(session, "events")
        note_card("events", d)
        return fmt_events(d)
    m = RE_EVENTDET.match(t)
    if m:
        return fmt_event_detail(await api_get(session, "events/{}".format(m.group(1))))
    if t in ("公告", "公告列表"):
        d = await api_get(session, "announcements")
        note_card("ann", d)
        return fmt_ann(d)
    m = RE_NEWS.match(t)
    if m:
        d = await api_get(session, "news")
        note_card("news", d)
        return fmt_news(d, int(m.group(2) or 0))
    if t in ("团队", "职位", "职位分级"):
        d = await api_get(session, "team")
        ids = []
        for p in ((d or {}).get("positions") or []):
            for m in (p.get("members") or []):
                if isinstance(m, dict) and m.get("avatar"):
                    ids.append(m)
        TEAM_AV.clear()
        for m in ids[:24]:
            png = await fetch_img(session, m.get("avatar"), "avatar", "u%s" % m.get("id"))
            if png:
                TEAM_AV[str(m.get("id"))] = png
        note_card("team", d)
        return fmt_team(d)
    if t in ("规则", "服务器规则"):
        return fmt_rules(await api_get(session, "pages/rules"))

    if t in ("我的车队", "我的队", "车队我"):
        bid = load_bindings().get(uid)
        vid = None
        if bid:
            d = await api_get(session, "users/{}".format(bid))
            if "_error" not in d:
                vid = d.get("vtc_id") or (d.get("vtc") or {}).get("id")
        if not vid:
            vid = (CFG.get("fleet") or {}).get("vtc_id", 11325)
        d = await api_get(session, "vtc/{}".format(vid))
        note_card("vtc", d)
        return fmt_vtc_detail(d)

    m = re.match(r"^(?:我的|我)车队\s*(.+)?$", t)
    if m:
        kw = (m.group(1) or "").strip()
        vid = None
        if not kw:
            bid = load_bindings().get(uid)
            if not bid:
                return "你还没绑定 CN 编号。先发「绑定 <CN编号>」，或「我的车队 <车队名>」直接查。"
            u = await api_get(session, "users/{}".format(bid))
            vid = (u.get("vtc") or {}).get("id") if "_error" not in u else None
            if not vid:
                return "你（%s）现在没有加入任何车队。" % u.get("name", "?")
        elif kw.isdigit():
            vid = kw
        else:
            vd = await api_get(session, "vtc")
            hit = [x for x in ((vd or {}).get("items") or []) if kw in (x.get("name") or "") or kw == (x.get("tag") or "")]
            if not hit:
                return "没找到叫「%s」的车队。" % kw
            vid = hit[0].get("id")
        d = await api_get(session, "vtc/{}".format(vid))
        note_card("vtc", d)
        return fmt_vtc_detail(d)

    if t in ("我的", "我的档案", "我的绑定", "我的C", "查询", "查我", "我的查询"):
        bid = load_bindings().get(uid)
        if not bid:
            return "你还没绑定 CN 编号。发「绑定 <CN编号>」就行，编号就是平台上你的 ID。"
        d = await api_get(session, "users/{}".format(bid))
        note_card("user", d)
        return fmt_user(d)
    if t in ("解绑", "取消绑定"):
        b = load_bindings()
        if uid in b:
            b.pop(uid, None)
            save_bindings(b)
            return "已解绑。"
        return "你本来就没绑定。"

    m = RE_BIND.match(t)
    if m:
        cid = m.group(1)
        d = await api_get(session, "users/{}".format(cid))
        if "_error" in d or not d.get("id"):
            return "CN 编号 {} 查不到，去平台看一眼自己的 ID 再来绑。".format(cid)
        b = load_bindings()
        b[uid] = str(d.get("id"))
        save_bindings(b)
        return "绑定成功：{}（CN ID {}）。以后发「我的」就行。".format(d.get("name", "?"), d.get("id"))

    m = RE_USER.match(t)
    if m:
        kw = m.group(2).strip()
        if kw.isdigit():
            d = await api_get(session, "users/{}".format(kw))
            note_card("user", d)
            return fmt_user(d)
        d = await api_get(session, "search", {"q": kw})
        us = [u for u in (d or {}).get("users") or []]
        vs = [v for v in (d or {}).get("vtcs") or []]
        if len(us) == 1 and not vs:
            ud = await api_get(session, "users/{}".format(us[0].get("id")))
            if not ud.get("_error") and ud.get("id"):
                note_card("user", ud)
                return fmt_user(ud)
        if len(vs) == 1 and not us:
            vd = await api_get(session, "vtc/{}".format(vs[0].get("id")))
            if not vd.get("_error") and vd.get("id"):
                note_card("vtc", vd)
                return fmt_vtc_detail(vd)
        return fmt_search(d, kw)

    if re.fullmatch(r"\d+", t):
        d = await api_get(session, "users/{}".format(t))
        note_card("user", d)
        return fmt_user(d)

    return None



# ============================ 全功能：TMP / 计算 / 签到 / 趣味 ============================

TMP_API = "https://api.truckersmp.com/v2"


async def tmp_get(session, path):
    try:
        async with session.get(TMP_API + path, timeout=aiohttp.ClientTimeout(total=15)) as r:
            if r.status != 200:
                return {"_error": "TMP 接口返回 {}".format(r.status)}
            return await r.json(content_type=None)
    except Exception as e:
        return {"_error": "TMP 接口出错：{}".format(e)}


def fmt_tmp_version(d):
    if "_error" in d:
        return d["_error"]
    r = (d or {}).get("response") or {}
    return (
        "【TruckersMP 版本】\n"
        "当前版本：{}\n"
        "发布时间：{}"
    ).format(r.get("name", "—"), (r.get("time") or "—").replace("T", " ").replace(".000Z", ""))


def fmt_tmp_player(d):
    if "_error" in d:
        return d["_error"]
    r = (d or {}).get("response") or {}
    p = r.get("player") or {}
    if not p:
        return "TMP 查不到这个玩家，确认 ID 或名字。"
    vtc = p.get("vTC") or {}
    return (
        "【TMP 玩家】\n"
        "昵称：{}\n"
        "ID：{}\n"
        "车队：{}\n"
        "注册：{}\n"
        "封禁：{}"
    ).format(
        p.get("name", "—"), p.get("id", "—"),
        vtc.get("name") or "无",
        (p.get("joinDate") or "—")[:10],
        "有" if p.get("banned") else "无",
    )


def fmt_tmp_servers(d):
    if "_error" in d:
        return d["_error"]
    items = (d or {}).get("response") or []
    if not isinstance(items, list):
        return "TMP 服务器列表没拿到。"
    online = [x for x in items if x.get("online")]
    lines = ["【TMP 服务器】在线 {} 台".format(len(online))]
    for x in items[:10]:
        lines.append("· {}　{}/{}　{}".format(
            x.get("name", "?"), x.get("players", 0), x.get("maxplayers", 0),
            "在线" if x.get("online") else "离线"))
    return "\n".join(lines)


def safe_calc(expr):
    import ast
    expr = (expr or "").replace("^", "**").replace("×", "*").replace("÷", "/")
    expr = expr.replace("（", "(").replace("）", ")")
    if len(expr) > 60:
        return None
    allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Add, ast.Sub,
               ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.USub, ast.UAdd,
               ast.Load, ast.Tuple)
    try:
        node = ast.parse(expr, mode="eval")
    except Exception:
        return None
    for n in ast.walk(node):
        if not isinstance(n, allowed):
            return None
    try:
        out = eval(compile(node, "<calc>", "eval"))
    except Exception:
        return None
    if isinstance(out, float):
        out = round(out, 6)
        if out == int(out):
            out = int(out)
    return out


CHECKIN_PATH = CHECKIN_FILE


def do_checkin(uid):
    today = datetime.now().strftime("%Y-%m-%d")
    key = str(uid or "").strip()
    db = load_checkin()
    rec = db.get(key) or {"last": "", "streak": 0, "total": 0}
    if rec.get("last") == today:
        return "今天已经签到过了。连续 {} 天，累计 {} 次。".format(rec.get("streak", 0), rec.get("total", 0))
    y = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d") if False else None
    import datetime as _dt
    yesterday = (_dt.datetime.now() - _dt.timedelta(days=1)).strftime("%Y-%m-%d")
    rec["streak"] = int(rec.get("streak") or 0) + 1 if rec.get("last", "") in (yesterday, today) else 1
    rec["total"] = int(rec.get("total") or 0) + 1
    rec["last"] = today
    db[key] = rec
    save_checkin(db)
    joined = sum(1 for v in db.values() if isinstance(v, dict) and v.get("last") == today)
    return ("签到成功！\n连续签到：{} 天\n累计签到：{} 次\n今天第 {} 个签到\n今天日期：{}"
            .format(rec["streak"], rec["total"], joined, today))


def _sign_of(qq):
    """按 QQ 号取签到记录，没签过返回 None（档案卡就不显示签到区）"""
    try:
        db = load_checkin()
        if not isinstance(db, dict):
            return None
        rec = db.get(str(qq or "").strip()) or {}
        tt = int(rec.get("total") or 0)
        if tt <= 0:
            return None
        return {"streak": int(rec.get("streak") or 0), "total": tt,
                "last": rec.get("last") or "—"}
    except Exception:
        return None


def checkin_rank():
    db = load_checkin()
    if not isinstance(db, dict) or not db:
        return "还没有人签到。"
    items = sorted(db.items(), key=lambda kv: -(kv[1].get("total") or 0))[:10]
    lines = ["【签到榜】"]
    for i, (uid, rec) in enumerate(items, 1):
        lines.append("{}. {}　累计 {} 次　连续 {} 天".format(
            i, (uid or "?")[-6:], rec.get("total", 0), rec.get("streak", 0)))
    return "\n".join(lines)


FORTUNES = [
    ("大吉", "今天路上绿灯不断，接的活都很顺。"),
    ("中吉", "稳一点跑，收入稳稳的，别贪那趟远活。"),
    ("小吉", "有惊喜，可能是老客户回头找你了。"),
    ("平", "平平淡淡，注意别超速，安全第一。"),
    ("小凶", "路上多留个心，别抢黄灯，慢一点反而快。"),
]


def fortune(uid):
    key = "{}:{}".format(uid, datetime.now().strftime("%Y-%m-%d"))
    h = sum(ord(c) for c in key)
    lvl, tip = FORTUNES[h % len(FORTUNES)]
    return "【今日运势】\n等级：{}\n{}\n（每天一签，图个乐）".format(lvl, tip)


def keyword_reply(t):
    kr = CFG.get("keyword_replies") or {}
    if not isinstance(kr, dict):
        return None
    for k, v in kr.items():
        if k and k in t:
            return v
    kw = keyword_reply(t)
    if kw:
        return kw
    return None


# ============================ 群记录 / 待发喜报 ============================

GROUPS_PATH = os.path.join(DATA_DIR, "groups.json")
PENDING_PATH = os.path.join(DATA_DIR, "pending_notice.txt")


def remember_group(gid):
    if not gid:
        return
    g = load_json(GROUPS_PATH, {})
    if not isinstance(g, dict):
        g = {}
    if gid not in g:
        g[gid] = int(time.time())
        save_json(GROUPS_PATH, g)
        log("记下新群 {}".format(gid[-6:]))


def save_pending(text):
    try:
        with io.open(PENDING_PATH, "w", encoding="utf-8") as f:
            f.write(text)
    except Exception:
        pass


def take_pending():
    try:
        if not os.path.exists(PENDING_PATH):
            return None
        with io.open(PENDING_PATH, "r", encoding="utf-8") as f:
            text = f.read().strip()
        os.remove(PENDING_PATH)
        return text or None
    except Exception:
        return None


async def _push_card(client, kind, data, text, tag=""):
    """把一条消息按图片卡片推到所有目标群；返回成功群数。"""
    note_card(kind, data)
    ok = 0
    for gid in push_targets():
        try:
            await client._send(gid, None, None, text, active=True)
            ok += 1
            log("%s推送成功 → 群 %s" % (tag or kind, gid[-6:]))
        except Exception as e:
            log("%s推送失败 → 群 %s：%s" % (tag or kind, gid[-6:], str(e)[:120]))
    return ok


async def bg_watch(client):
    """后台每 10 分钟巡检：注册人数喜报 / 新公告 / 新闻更新 / 开服变化，
    全部按图片卡片主动推送到群里；没主动消息权限就排队等下次群消息。"""
    await asyncio.sleep(30)
    while True:
        try:
            st = load_json(PUSH_PATH, {})
            if not isinstance(st, dict):
                st = {}
            async with aiohttp.ClientSession() as session:
                notice = await milestone_notice(session)
                ann = await api_get(session, "announcements", ttl=60)
                news = await api_get(session, "news", ttl=60)
                srv = await api_get(session, "servers", ttl=60)

            if notice:
                if not await _push_card(client, "milestone", {}, notice, "喜报"):
                    save_pending(notice)
                    log("没有主动推送权限或没有群，喜报已排队，等下次群消息发出")

            ai = ann if isinstance(ann, list) else (ann or {}).get("items") or []
            top_ann = str(ai[0].get("id") or ai[0].get("created") or "") if ai else ""
            if top_ann and st.get("ann") != top_ann:
                if st.get("ann"):
                    await _push_card(client, "ann", ann,
                                     "【平台公告】有新公告，共 %d 条" % len(ai), "公告")
                st["ann"] = top_ann

            ni = (news or {}).get("items") or []
            top_news = str(ni[0].get("id") or ni[0].get("created") or "") if ni else ""
            if top_news and st.get("news") != top_news:
                if st.get("news"):
                    await _push_card(client, "news", news,
                                     "【新闻】有新内容，共 %d 条" % int((news or {}).get("total") or len(ni)),
                                     "新闻")
                st["news"] = top_news

            if "_error" not in (srv or {}):
                si = srv if isinstance(srv, list) else (srv or {}).get("items") or []
                cur = len(si)
                if st.get("servers_count") is None:
                    st["servers_count"] = cur
                elif cur != int(st["servers_count"]):
                    delta = cur - int(st["servers_count"])
                    txt = "【开服变化】%s %d 个，现在共 %d 个\n\n%s" % (
                        "新开" if delta > 0 else "关闭", abs(delta), cur, fmt_servers(srv))
                    await _push_card(client, "servers", srv, txt, "开服")
                    st["servers_count"] = cur

            save_json(PUSH_PATH, st)
        except Exception:
            log("后台巡检出错：" + traceback.format_exc(limit=2))
        await asyncio.sleep(600)


def push_targets():
    """主动推送目标：config.milestone.push_groups 优先，其次是用过的群"""
    ms = CFG.get("milestone") or {}
    cfg_groups = [g for g in (ms.get("push_groups") or []) if g]
    seen = load_json(GROUPS_PATH, {})
    if not isinstance(seen, dict):
        seen = {}
    out = list(cfg_groups)
    for gid in seen.keys():
        if gid not in out:
            out.append(gid)
    return out


# ============================ QQ 机器人本体 ============================


# ---- botpy 补丁：让免 @ 群消息（GROUP_MESSAGE_CREATE）也能被解析和分发 ----
try:
    from botpy.connection import ConnectionState as _CS
    from botpy.message import GroupMessage as _GM

    def _parse_group_message_create(self, payload):
        _m = _GM(self.api, payload.get("id", None), payload.get("d", {}) or {})
        self._dispatch("group_message_create", _m)

    if not hasattr(_CS, "parse_group_message_create"):
        _CS.parse_group_message_create = _parse_group_message_create
        log("已为 botpy 注册 group_message_create 解析器（免@群消息可用）")
except Exception:
    log("botpy 补丁失败：" + traceback.format_exc(limit=2))


def load_config():
    cfg = load_json(CFG_PATH, None)
    first_run = not isinstance(cfg, dict)
    if first_run:
        # 安装包里不带 config.json（防止 appid/secret 外泄），首次启动自动补一份空配置。
        # 这里绝不能 sys.exit：异常退出会让宿主进程被判定为“插件加载失败”。
        cfg = {}
    cfg.setdefault("appid", "")
    cfg.setdefault("secret", "")
    cfg.setdefault("bot_name", "CN联运查询插件")
    cfg.setdefault("image_mode", True)
    cfg.setdefault("prefixes", ["/", "!", "！"])
    cfg.setdefault("fleet", {"max_single_report": 5000, "vtc_id": 11325})
    cfg.setdefault("cntir", {"ttl": 300, "base": "https://cntir.ltchedui.com/api"})
    cfg.setdefault("prefix_free", True)
    cfg.setdefault("groups", [])
    cfg.setdefault("allow_all_groups", True)
    cfg.setdefault("qq_group", QQ_GROUP)
    cfg.setdefault("milestone", {})
    cfg["milestone"].setdefault("enabled", True)
    cfg["milestone"].setdefault("step", 50)
    cfg["milestone"].setdefault("kook_url", "https://kook.vip/HRtP8J")
    cfg["milestone"].setdefault("signature", "见习支持 | 商洛")
    CFG.update(cfg)
    if first_run:
        try:
            save_json(CFG_PATH, cfg)
            log("首次运行：已生成默认 config.json，请到插件配置里填 appid / secret")
        except Exception:
            log("生成默认 config.json 失败：" + traceback.format_exc(limit=2))
    return cfg


async def _render_async(fn, *args, **kw):
    """在子线程里渲染，避免阻塞事件循环（QQ 心跳仍能及时续）"""
    try:
        return await asyncio.to_thread(fn, *args, **kw)
    except Exception:
        return fn(*args, **kw)


def build_client(cfg):
    import botpy
    from botpy.message import GroupMessage, C2CMessage

    # QQ 群聊 / 单聊（C2C）事件必须订阅 public_messages 这一位；不同版本 botpy 的
    # flag 名字不一样（有的版本叫 public_groups），逐个试，别退化成频道 guild 的 intents，
    # 否则连上了也收不到任何群/私聊消息（QQ 端表现为“灵魂不在线”）。
    intents = None
    for kwargs in (
        {"public_messages": True},
        {"public_groups": True, "public_messages": True},
        {"public_guild_messages": True, "direct_message": True},
    ):
        try:
            intents = botpy.Intents(**kwargs)
            break
        except TypeError:
            continue
    if intents is None:
        intents = botpy.Intents()
    log("订阅事件 intents={}".format(intents))

    allowed = set(cfg.get("groups") or [])
    allow_all = bool(cfg.get("allow_all_groups", True))

    
    class Client(botpy.Client):
        async def _send(self, group_openid, uid, msg_id, text, active=False):
            text = clip(text)
            # image_mode：先按桃雾配置出图，发图片消息；失败再退回纯文本
            if CFG.get("image_mode"):
                png = None
                plain = text.replace(" ", "")
                if "喜报" in plain and "注册人数" in plain and LAST_MS:
                    png = render_milestone_card(LAST_MS.get("stage"), LAST_MS.get("stats") or {},
                                                LAST_MS.get("period") or "")
                if png is None and ("签到成功" in text or "已经签到过" in text):
                    png = await _render_async(render_sign_card, text)
                if png is None:
                    fresh = time.time() - float(LAST_CARD.get("at") or 0) < 12
                    data = LAST_CARD.get("data") or {}
                    if fresh and LAST_CARD.get("kind") == "user" and text.startswith("【玩家档案】"):
                        try:
                            async with aiohttp.ClientSession() as _s3:
                                _uid_k = "u%s" % (data.get("id") or uid)
                                av = await fetch_img(_s3, data.get("avatar"), "avatar", _uid_k)
                                cv = await fetch_img(_s3, data.get("cover"), "cover", _uid_k)
                        except Exception:
                            av = cv = None
                        try:
                            _sg = _sign_of(uid)
                        except Exception:
                            _sg = None
                        png = await _render_async(render_user_card, data, av, cv, _sg)
                    elif fresh and LAST_CARD.get("kind") == "stats":
                        png = await _render_async(render_stats_card, data if isinstance(data, dict) else {})
                    elif fresh and LAST_CARD.get("kind") == "servers":
                        png = await _render_async(render_servers, data)
                    elif fresh and LAST_CARD.get("kind") == "vtc_rank":
                        png = await _render_async(render_vtc_list, data, 1, rank=True)
                    elif fresh and LAST_CARD.get("kind") == "vtc_list":
                        png = await _render_async(render_vtc_list, data, int((data or {}).get("_page") or 1))
                    elif fresh and LAST_CARD.get("kind") == "news":
                        png = await _render_async(render_news, data)
                    elif fresh and LAST_CARD.get("kind") == "ann":
                        png = await _render_async(render_ann, data)
                    elif fresh and LAST_CARD.get("kind") == "events":
                        png = await _render_async(render_events, data)
                    elif fresh and LAST_CARD.get("kind") == "team":
                        png = await _render_async(render_team, data, TEAM_AV)
                    elif fresh and LAST_CARD.get("kind") == "online":
                        png = render_servers((data or {}).get("servers") if isinstance(data, dict) else data)
                    elif fresh and LAST_CARD.get("kind") == "vtc" and text.startswith("【车队详情】"):
                        try:
                            async with aiohttp.ClientSession() as _s3:
                                _vid = "v%s" % data.get("id")
                                lg = await fetch_img(_s3, data.get("logo"), "logo", _vid)
                                cv = await fetch_img(_s3, data.get("cover"), "cover", _vid)
                        except Exception:
                            lg = cv = None
                        png = await _render_async(render_vtc_card, data, lg, cv)
                    elif text.startswith("【CNTIR 查询机器人 · 指令表】") or text.startswith("【CN联运查询插件"):
                        png = (await _render_async(render_menu_card, text)) if text.lstrip().startswith("【") and "指令表" in text[:40] else png
                if png is None:
                    tl, rows, texts = parse_rows(text)
                    head = (tl[0].strip("【】 ") if tl else "") or CFG.get("bot_name", "CN联运查询插件")
                    extra_texts = (tl[1:] + texts) if tl else texts
                    if rows:
                        png = await _render_async(render_row_card, head, "实时数据 · " + datetime.now().strftime("%Y-%m-%d %H:%M"),
                                              rows, extra_texts)
                if png is None:
                    title, body = split_title(text)
                    png = render_card(title or CFG.get("bot_name", "CN联运查询插件"), body)
                if png:
                    try:
                        async with aiohttp.ClientSession() as s2:
                            await send_card(s2, group_openid, uid, msg_id, png, active=active)
                        log("图片卡片已发送（{}）".format("群" if group_openid else "私聊"))
                        return
                    except Exception as e:
                        log("图片发送失败，退回文字：" + str(e)[:150])
            if group_openid:
                await self.api.post_group_message(
                    group_openid=group_openid, msg_type=0, msg_id=msg_id, content=text
                )
                log("群 {} 回复 {} 字".format(group_openid[-6:], len(text)))
            else:
                await self.api.post_c2c_message(
                    openid=uid, msg_type=0, msg_id=msg_id, content=text
                )
                log("私聊 {} 回复 {} 字".format((uid or "?")[-6:], len(text)))

        async def _reply(self, message, group_openid=None):
            try:
                content = (getattr(message, "content", "") or "").strip()
                uid = None
                try:
                    uid = message.author.member_openid or message.author.user_openid
                except Exception:
                    uid = getattr(message.author, "user_openid", None)
                if group_openid and not allow_all and group_openid not in allowed:
                    return
                if group_openid:
                    remember_group(group_openid)
                pieces = []
                async with aiohttp.ClientSession() as session:
                    notice = take_pending()
                    if notice:
                        pieces.append(notice)
                    else:
                        n2 = await milestone_notice(session)
                        if n2:
                            pieces.append(n2)
                    text = await handle(session, uid or "", content)
                if text:
                    pieces.append(text)
                for p in pieces:
                    await self._send(group_openid, uid, message.id, p)
            except Exception:
                log("回复失败：" + traceback.format_exc(limit=3))

        async def on_group_at_message_create(self, message: GroupMessage):
            await self._reply(message, group_openid=message.group_openid)

        async def on_group_message_create(self, message):
            # 不 @ 也能回：需要机器人有群消息权限时平台才会下发
            try:
                await self._reply(message, group_openid=getattr(message, "group_openid", None))
            except Exception:
                pass

        async def on_c2c_message_create(self, message: C2CMessage):
            await self._reply(message, group_openid=None)

        async def on_ready(self):
            log("机器人已上线：{}".format(cfg.get("bot_name")))
            self.loop.create_task(bg_watch(self))

    return Client(intents=intents)


async def selftest():
    async with aiohttp.ClientSession() as session:
        for cmd in ("状态", "服务器", "车队", "车队详情 1", "新闻", "玩家 鲁班", "团队"):
            out = await handle(session, "selftest", cmd)
            print("\n===== " + cmd)
            print(clip(out or "(无回复)", 500))


def main():
    ensure_dirs()
    cfg = load_config()
    if "--selftest" in sys.argv:
        asyncio.run(selftest())
        return
    if not cfg.get("appid") or not cfg.get("secret"):
        log("[错误] config.json 里 appid / secret 没填，QQ 直连能力暂不可用（查询卡片不受影响）")
        return
    global API_BASE, CACHE_TTL
    cntir_cfg = cfg.get("cntir") or {}
    if cntir_cfg.get("base"):
        API_BASE = str(cntir_cfg["base"]).rstrip("/")
    try:
        if cntir_cfg.get("ttl"):
            CACHE_TTL = int(cntir_cfg["ttl"])
    except Exception:
        pass
    log("启动 {}（appid {}，image_mode={}）".format(cfg["bot_name"], cfg["appid"], bool(cfg.get("image_mode"))))
    client = build_client(cfg)
    client.run(appid=cfg["appid"], secret=cfg["secret"])


if __name__ == "__main__":
    main()

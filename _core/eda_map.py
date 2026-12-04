"""EDA 地图渲染：CNTIR 矢量瓦片（pmtiles）+ 样图配色（深蓝灰底 / 白路 / 白建筑）

数据源：https://dl-cntir.ltchedui.com/tilemap/vector-iceland-20261112-buildings-v2/ets2.pmtiles
    矢量图层 ets2：type = mapArea / prefab / road / ferry / train / footprint / poi
瓦片坐标系：标准 Web Mercator XYZ；游戏坐标 → 经纬度用 `game_to_lnglat`（与官网 Of() 一致，
    含英国区段 ×0.75 压缩修正）。
"""
from __future__ import annotations

import gzip
import math
import os
import threading
import time
import urllib.request
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter

PMTILES_URL = ("https://dl-cntir.ltchedui.com/tilemap/"
               "vector-iceland-20261112-buildings-v2/ets2.pmtiles")
RASTER_BASE = "https://cntir.ltchedui.com/tilemap/Tiles"

# 样图配色
C_BG = (58, 65, 82)
C_AREA = (58, 65, 82)
C_PREFAB = (92, 102, 122)
C_ROAD = (243, 245, 250)
C_ROAD_EDGE = (36, 42, 56)
C_FERRY = (120, 145, 165)
C_BUILD = (224, 229, 238)
C_BUILD_LINE = (250, 251, 253)

# 游戏坐标 → 经纬度（LCC, 与 CNTIR 前端 Of() 完全一致）
_R = 6370997.0
_J = _R * math.pi / 180.0
_D2R = math.pi / 180.0
_LAT1, _LAT2, _LAT0, _LON0 = 37 * _D2R, 65 * _D2R, 50 * _D2R, 15 * _D2R
_N = math.log(math.cos(_LAT1) / math.cos(_LAT2)) / math.log(
    math.tan(math.pi / 4 + _LAT2 / 2) / math.tan(math.pi / 4 + _LAT1 / 2))
_F = (math.cos(_LAT1) * math.pow(math.tan(math.pi / 4 + _LAT1 / 2), _N)) / _N
_RHO0 = (_R * _F) / math.pow(math.tan(math.pi / 4 + _LAT0 / 2), _N)


def game_to_lnglat(gx: float, gy: float) -> Tuple[float, float]:
    ix = math.floor(gx / 4000.0)
    iy = math.floor(gy / 4000.0)
    x = gx - 16660.0
    y = gy - 4150.0
    if ix <= -8 and -20 <= iy <= -2 and not (ix == -8 and iy == -2):
        x = (x - 15550.0) * 0.75
        y = (y - 2750.0) * 0.75
    u = x * 0.0001729241463 * _J
    v = y * -0.000171570875 * _J
    rho = math.hypot(u, _RHO0 - v)
    th = math.atan2(u, _RHO0 - v)
    lat = 2.0 * math.atan(math.pow(_R * _F / max(rho, 1e-9), 1.0 / _N)) - math.pi / 2
    lon = _LON0 + th / _N
    return math.degrees(lon), math.degrees(lat)


def lnglat_to_px(lon: float, lat: float, z: float) -> Tuple[float, float]:
    n = 2.0 ** z
    x = (lon + 180.0) / 360.0 * n * 256.0
    r = math.radians(max(-85.0, min(85.0, lat)))
    y = (1.0 - math.log(math.tan(r) + 1.0 / math.cos(r)) / math.pi) / 2.0 * n * 256.0
    return x, y


# ------------------------------------------------------------------ pmtiles
class _Http:
    def __init__(self, url: str):
        self.url = url
        self._size = None

    def size(self) -> int:
        if self._size is None:
            req = urllib.request.Request(self.url, headers={"Range": "bytes=0-0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                cr = r.headers.get("Content-Range") or ""
                self._size = int(cr.split("/")[-1]) if "/" in cr else 0
        return self._size

    def get(self, off: int, ln: int) -> bytes:
        req = urllib.request.Request(self.url,
                                     headers={"Range": "bytes=%d-%d" % (off, off + ln - 1)})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read()


def _varint(buf: bytes, i: int) -> Tuple[int, int]:
    v = 0
    shift = 0
    while True:
        b = buf[i]
        i += 1
        v |= (b & 0x7F) << shift
        if not b & 0x80:
            return v, i
        shift += 7


def _deserialize_dir(buf: bytes) -> List[Tuple[int, int, int, int]]:
    out = []
    i = 0
    tid = 0
    n = len(buf)
    while i < n:
        d, i = _varint(buf, i)
        tid += d
        run, i = _varint(buf, i)
        ln, i = _varint(buf, i)
        off, i = _varint(buf, i)
        out.append((tid, run, ln, off))
    return out


def _zxy_to_tileid(z: int, x: int, y: int) -> int:
    acc = 0
    for t in range(z):
        acc += (1 << t) * (1 << t)
    n = 1 << z
    rx = ry = d = 0
    tx, ty = x, y
    s = n >> 1
    while s > 0:
        rx = 1 if tx >= s else 0
        ry = 1 if ty >= s else 0
        d += s * s * ((3 * rx) ^ ry)
        if ry == 0:
            if rx == 1:
                tx = s - 1 - tx
                ty = s - 1 - ty
        tx %= s
        ty %= s
        s >>= 1
    return acc + d


class PmTiles:
    """pmtiles v3 读取封装：官方 pmtiles 库做目录索引，Range 请求取瓦片。"""

    def __init__(self, url: str = PMTILES_URL, cache_dir: str = ""):
        self.url = url
        self.cache_dir = cache_dir
        self._reader = None
        self._header = None

    def _gb(self, off: int, ln: int) -> bytes:
        req = urllib.request.Request(self.url, headers={
            "Range": "bytes=%d-%d" % (off, off + ln - 1),
            "User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read()

    @property
    def reader(self):
        if self._reader is None:
            from pmtiles.reader import Reader
            self._reader = Reader(self._gb)
        return self._reader

    def header(self) -> dict:
        if self._header is None:
            try:
                self._header = dict(self.reader.header())
            except Exception:
                self._header = {}
        return self._header

    def tile(self, z: int, x: int, y: int) -> Optional[bytes]:
        key = os.path.join(self.cache_dir, "v%d_%d_%d.mvt" % (z, x, y)) if self.cache_dir else ""
        if key and os.path.exists(key):
            try:
                return open(key, "rb").read()
            except Exception:
                pass
        try:
            raw = self.reader.get(z, x, y)
        except Exception:
            return None
        if not raw:
            return None
        c = self.header().get("tile_compression")
        if c == 2 or (raw[:2] == b"\x1f\x8b"):
            try:
                raw = gzip.decompress(raw)
            except Exception:
                return None
        if key:
            try:
                os.makedirs(self.cache_dir, exist_ok=True)
                with open(key, "wb") as f:
                    f.write(raw)
            except Exception:
                pass
        return raw


_TILES: Optional[PmTiles] = None
_TLOCK = threading.Lock()


def tiles(cache_dir: str = "") -> Optional[PmTiles]:
    global _TILES
    with _TLOCK:
        if _TILES is None:
            try:
                _TILES = PmTiles(PMTILES_URL, cache_dir)
            except Exception:
                return None
    return _TILES


# ------------------------------------------------------------------ 取瓦片要素
def _decode(raw: bytes):
    try:
        import mapbox_vector_tile as mvt
    except Exception:
        return None
    try:
        d = mvt.decode(raw)
    except Exception:
        return None
    lay = d.get("ets2")
    if not lay:
        for k, v in d.items():
            if isinstance(v, dict) and "features" in v:
                lay = v
                break
    return lay


def _rings(geom) -> List[List[Tuple[float, float]]]:
    g = geom or {}
    t = g.get("type")
    c = g.get("coordinates") or []
    if t == "Polygon":
        return [[(p[0], p[1]) for p in ring] for ring in c]
    if t == "MultiPolygon":
        out = []
        for poly in c:
            for ring in poly:
                out.append([(p[0], p[1]) for p in ring])
        return out
    return []


def _lines(geom) -> List[List[Tuple[float, float]]]:
    g = geom or {}
    t = g.get("type")
    c = g.get("coordinates") or []
    if t == "LineString":
        return [[(p[0], p[1]) for p in c]]
    if t == "MultiLineString":
        return [[(p[0], p[1]) for p in ln] for ln in c]
    return []


# ------------------------------------------------------------------ 渲染
def render_map(lon: float, lat: float, w: int, h: int, zoom: int = 13,
               ss: int = 2, cache_dir: str = "") -> Image.Image:
    """以 (lon,lat) 为视口中心渲染地图，返回 w×h 的 RGB 图。"""
    W, H = w * ss, h * ss
    cx, cy = lnglat_to_px(lon, lat, zoom)
    factor = 2.0 ** (zoom - 12)          # 数据 z12 → 视图 zoom 的放大倍数
    left, top = cx - W / 2.0, cy - H / 2.0
    tx0 = int(math.floor((left) / (256.0 * factor)))
    tx1 = int(math.floor((left + W) / (256.0 * factor)))
    ty0 = int(math.floor((top) / (256.0 * factor)))
    ty1 = int(math.floor((top + H) / (256.0 * factor)))

    t = tiles(cache_dir)
    if t is None:
        return _raster_fallback(cx, cy, w, h, ss, cache_dir)
    img = _draw_all(W, H, left, top, tx0, tx1, ty0, ty1,
                    256.0 / 4096.0 * factor, factor, t, zoom)
    return img.resize((w, h), Image.LANCZOS)


def _draw_all(W, H, left, top, tx0, tx1, ty0, ty1, scale, factor, t, zoom):
    img = Image.new("RGB", (W, H), C_BG)
    d = ImageDraw.Draw(img, "RGBA")
    feats = []
    for ty in range(ty0, ty1 + 1):
        for tx in range(tx0, tx1 + 1):
            raw = t.tile(12, tx, ty)
            if not raw:
                continue
            lay = _decode(raw)
            if not lay:
                continue
            ox = tx * 256.0 * factor - left
            oy = ty * 256.0 * factor - top
            for f in lay.get("features", []):
                prop = f.get("properties") or {}
                kind = prop.get("type")
                g = f.get("geometry")
                if kind in ("mapArea", "prefab", "footprint"):
                    for ring in _rings(g):
                        feats.append(("fill", kind, prop, [(ox + p[0] * scale,
                                                            oy + p[1] * scale) for p in ring]))
                elif kind == "road" or kind in ("ferry", "train"):
                    for ln in _lines(g):
                        feats.append(("line", kind, prop, [(ox + p[0] * scale,
                                                            oy + p[1] * scale) for p in ln]))

    # 1) 面
    for typ, kind, prop, pts in feats:
        if typ != "fill" or len(pts) < 3:
            continue
        if kind == "mapArea":
            d.polygon(pts, fill=C_AREA + (255,))
        elif kind == "prefab":
            d.polygon(pts, fill=C_PREFAB + (235,))
        else:
            d.polygon(pts, fill=C_BUILD + (240,), outline=C_BUILD_LINE + (255,))
    # 2) 道路描边 + 道路
    lw = 3.6 * (W / 720.0)
    for typ, kind, prop, pts in feats:
        if typ != "line" or len(pts) < 2:
            continue
        if kind == "road":
            d.line(pts, fill=C_ROAD_EDGE + (200,), width=max(2, int(round(lw + 1.8 * (W / 720.0)))), joint="curve")
    for typ, kind, prop, pts in feats:
        if typ != "line" or len(pts) < 2:
            continue
        if kind == "road":
            d.line(pts, fill=C_ROAD + (255,), width=int(round(lw)), joint="curve")
        elif kind in ("ferry", "train"):
            d.line(pts, fill=C_FERRY + (220,), width=max(1, int(2 * (W / 720.0))), joint="curve")
    return img


def _raster_fallback(cx, cy, w, h, ss, cache_dir=""):
    """矢量不可用时退回 z=8 光栅瓦片（放大后会糊，仅兜底）。"""
    W, H = w, h
    z = 8
    k = 2.0 ** (z - 13)
    ccx, ccy = cx * k, cy * k
    x0 = int(math.floor((ccx - W / 2.0) / 256.0))
    y0 = int(math.floor((ccy - H / 2.0) / 256.0))
    x1 = int(math.floor((ccx + W / 2.0) / 256.0))
    y1 = int(math.floor((ccy + H / 2.0) / 256.0))
    canvas = Image.new("RGB", ((x1 - x0 + 1) * 256, (y1 - y0 + 1) * 256), C_BG)
    for ty in range(y0, y1 + 1):
        for tx in range(x0, x1 + 1):
            u = "%s/%d/%d/%d.png" % (RASTER_BASE, z, tx, ty)
            try:
                req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=10) as r:
                    b = r.read()
                im = Image.open(__import__("io").BytesIO(b)).convert("RGB")
                canvas.paste(im, ((tx - x0) * 256, (ty - y0) * 256))
            except Exception:
                pass
    ox = ccx - W / 2.0 - x0 * 256
    oy = ccy - H / 2.0 - y0 * 256
    return canvas.crop((int(ox), int(oy), int(ox) + W, int(oy) + H))

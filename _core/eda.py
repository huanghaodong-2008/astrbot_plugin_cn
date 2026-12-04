"""桃雾 · EDA 数据查询（https://evmapi.apifox.cn/）

主域 https://evmapi.cxnnn.cn，20 个接口，全部 GET（翻译另支持 POST），无鉴权。
统一返回 {code, msg, data}，code=200 成功。
本模块只做请求与数据整理，不做渲染。
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

API_BASE = "https://evmapi.cxnnn.cn"
UA = "taowu-eda-bot/1.2"


class EdaError(Exception):
    def __init__(self, msg: str, code: Optional[int] = None):
        super().__init__(msg)
        self.code = code


def _clean(params: Dict[str, Any]) -> Dict[str, Any]:
    out = {}
    for k, v in params.items():
        if v is None:
            continue
        if isinstance(v, (list, tuple, set)):
            v = ",".join(str(i) for i in v)
        if isinstance(v, bool):
            v = 1 if v else 0
        out[k] = v
    return out


class EdaApi:
    def __init__(self, base: str = API_BASE, timeout: float = 20, cache_dir: str = ""):
        self.base = (base or API_BASE).rstrip("/")
        self.timeout = timeout
        self.cache_dir = cache_dir
        self._mem: Dict[str, tuple] = {}
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- 请求
    def _call(self, path: str, params: Optional[Dict] = None, timeout: Optional[float] = None,
              method: str = "GET") -> Any:
        url = self.base + path
        qs = _clean(params or {})
        if qs:
            url += "?" + urllib.parse.urlencode(qs, doseq=True)
        req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                  "User-Agent": UA}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                raw = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            raise EdaError("接口 HTTP %s" % e.code, e.code)
        except Exception as e:
            raise EdaError("网络异常：%s" % e)
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            raise EdaError("接口返回异常数据")
        if isinstance(payload, dict) and payload.get("code") not in (200, None):
            raise EdaError(payload.get("msg") or "接口返回失败", payload.get("code"))
        return payload.get("data") if isinstance(payload, dict) else payload

    def _cached(self, key: str, ttl: float, fn) -> Any:
        now = time.time()
        with self._lock:
            hit = self._mem.get(key)
            if hit and now - hit[1] < ttl:
                return hit[0]
        data = fn()
        with self._lock:
            self._mem[key] = (data, now)
        return data

    # ---------------------------------------------------------------- 服务器
    def server_list(self, is_online=None, game=None) -> List[dict]:
        return self._call("/server/list", {"isOnline": is_online, "game": game}) or []

    def server_info(self, server_id: int) -> dict:
        return self._call("/server/info", {"serverId": server_id}) or {}

    # ---------------------------------------------------------------- 地图
    def map_players(self, server_id=None, tmp_name=None, game=None, tmp_id=None,
                    tmp_id_list=None, box=None) -> List[dict]:
        b = box or {}
        return self._call("/map/playerList", {
            "serverId": server_id, "tmpName": tmp_name, "game": game,
            "tmpId": tmp_id, "tmpIdList": tmp_id_list,
            "aAxisX": b.get("ax"), "aAxisY": b.get("ay"),
            "bAxisX": b.get("bx"), "bAxisY": b.get("by")}) or []

    def map_markers(self, map_type: int = 3, marker_type=None, name=None,
                    parent_id=None, box=None) -> List[dict]:
        b = box or {}
        return self._call("/map/marker", {
            "mapType": map_type, "type": marker_type, "name": name,
            "parentId": parent_id,
            "aAxisX": b.get("ax"), "aAxisY": b.get("ay"),
            "bAxisX": b.get("bx"), "bAxisY": b.get("by")}) or []

    def player_history(self, server_id=None, game=None, tmp_id=None,
                       start_time=None, end_time=None) -> List[dict]:
        return self._call("/map/playerHistory", {
            "serverId": server_id, "game": game, "tmpId": tmp_id,
            "startTime": start_time, "endTime": end_time}) or []

    # ---------------------------------------------------------------- 玩家
    def player_info(self, tmp_id) -> dict:
        return self._call("/player/info", {"tmpId": tmp_id}) or {}

    def player_mileage(self, tmp_id_list) -> List[dict]:
        return self._call("/player/mileage", {"tmpIdList": tmp_id_list}) or []

    # ---------------------------------------------------------------- VTC
    def vtc_info(self, vtc_id) -> dict:
        return self._call("/vtc/info", {"vtcId": vtc_id}) or {}

    def vtc_members(self, vtc_id) -> List[dict]:
        return self._call("/vtc/memberAll", {"vtcId": vtc_id}) or []

    def vtc_members_online(self, vtc_id) -> List[dict]:
        return self._call("/vtc/memberOnline", {"vtcId": vtc_id}) or []

    def vtc_ranking(self, vtc_id=None) -> dict:
        return self._call("/vtc/RankingList", {"vtcId": vtc_id}) or {}

    def vtc_news(self, vtc_id) -> List[dict]:
        return self._call("/vtc/news", {"vtcId": vtc_id}) or []

    def vtc_news_detail(self, news_id, vtc_id) -> dict:
        return self._call("/vtc/news/%s" % news_id, {"vtcId": vtc_id}) or {}

    # ---------------------------------------------------------------- DLC
    def dlc_list(self, dlc_type=None, is_published=None) -> List[dict]:
        return self._call("/dlc/list", {"type": dlc_type,
                                        "isPublished": is_published}) or []

    # ---------------------------------------------------------------- 统计
    def mileage_ranking(self, ranking_type: int = 1, tmp_id=None,
                        ranking_count=None) -> List[dict]:
        return self._call("/statistics/mileageRankingList", {
            "rankingType": ranking_type, "tmpId": tmp_id,
            "rankingCount": ranking_count}) or []

    def vtc_mileage_ranking(self, ranking_type: int, vtc_id) -> List[dict]:
        return self._call("/statistics/VTCmileageRankingList", {
            "rankingType": ranking_type, "vtcId": vtc_id}) or []

    # ---------------------------------------------------------------- 其他
    def tmp_file_list(self) -> List[dict]:
        return self._call("/other/tmpFileList") or []

    def promods_file_list(self) -> List[dict]:
        return self._call("/other/promodsFileList") or []

    def tmp_version(self) -> dict:
        return self._call("/other/tmpVersion") or {}

    def translate(self, text: str, scene_type=None, target_lang=None) -> str:
        return str(self._call("/other/translation",
                              {"sceneType": scene_type, "text": text,
                               "targetLang": target_lang}, timeout=60))


# -------------------------------------------------------------------- 工具
def km(meters, digits: int = 0) -> str:
    if meters in (None, "", "0"):
        try:
            if float(meters or 0) == 0:
                return "0 km"
        except Exception:
            pass
    try:
        return "{:,.{d}f} km".format(float(meters) / 1000.0, d=digits)
    except Exception:
        return "-"


def compass(deg) -> str:
    names = ["北", "东北", "东", "东南", "南", "西南", "西", "西北"]
    try:
        d = float(deg) % 360
    except Exception:
        return "北"
    return names[int((d + 22.5) // 45) % 8]


def nearest_city(cities: List[dict], gx: float, gy: float) -> Dict[str, Any]:
    """返回最近城市 {name, dist(km), gx, gy}"""
    best = None
    for c in cities:
        try:
            d = math.hypot(float(c["axisX"]) - gx, float(c["axisY"]) - gy)
        except Exception:
            continue
        if best is None or d < best["d"]:
            best = {"name": c.get("name") or "", "d": d,
                    "gx": float(c["axisX"]), "gy": float(c["axisY"]),
                    "parentId": c.get("parentId")}
    if best:
        best["dist"] = best["d"] / 1000.0
    return best or {"name": "", "dist": 0, "d": 0}

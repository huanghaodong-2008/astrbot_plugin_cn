"""EDA 指令层：把用户输入解析成文本或图片。

规则（按用户要求）：查询类（玩家资料 / 翻译 / 版本）回纯文本，其余全部回图片。
"""
from __future__ import annotations

import os
import time
from typing import Any, Dict, List, Optional, Tuple

import eda
import eda_card
import eda_map
from eda import EdaApi, EdaError, km, nearest_city

CARD_W = 1178
LOC_W, LOC_H = 1440, 1000
FOOT = "数据：evmapi.cxnnn.cn"

HELP_TEXT = """【桃雾 TMP 指令】功能名后面加 T 或 t，例：资料T 5006035
定位T <ID>　　　　实时定位地图卡
足迹T <ID> [起] [止]　足迹轨迹卡
资料T <ID>　　　　玩家档案（纯文本）
服务器T [ID]　　　在线服列表 / 单服详情
在线T [服ID]　　　在线玩家
排行T [今日] [N]　里程排行
车队T <VTCID>　　 车队档案
车队榜T [VTCID]　 车队规模榜
成员T <VTCID>　　 成员名单
新闻T <VTCID> [ID] 车队新闻
DLCT [类型]　　　　DLC 与折扣
文件T [p]　　　　 TMP / P 服文件清单
版本T　　　　　　 TMP 版本（纯文本）
翻译T <文本>　　　翻译（纯文本）
菜单T　　　　　　 指令表（图片）"""

# 功能词（小写）：命中即「功能名 + T/t」
WORDS = {"定位", "足迹", "资料", "玩家", "服务器", "在线", "排行",
         "车队", "车队榜", "成员", "新闻", "版本", "翻译", "dlc", "文件"}


class Ctx:
    def __init__(self, cache_dir: str = ""):
        self.api = EdaApi(base="https://evmapi.cxnnn.cn", timeout=20)
        self.cache_dir = cache_dir
        self.tile_cache = os.path.join(cache_dir, "tiles") if cache_dir else ""
        self._cities: Optional[List[dict]] = None
        self._countries: Optional[List[dict]] = None

    # -------------------------------------------------- 基础数据
    def cities(self) -> List[dict]:
        if self._cities is None or time.time() - getattr(self, "_ct", 0) > 3600:
            try:
                self._cities = self.api.map_markers(map_type=3, marker_type=2)
            except EdaError:
                self._cities = []
            self._ct = time.time()
        return self._cities or []

    def countries(self) -> Dict[Any, str]:
        if self._countries is None or time.time() - getattr(self, "_cot", 0) > 3600:
            try:
                rows = self.api.map_markers(map_type=3, marker_type=1)
            except EdaError:
                rows = []
            self._countries = {r.get("id"): r.get("name") for r in rows}
            self._cot = time.time()
        return self._countries or {}

    def city_pts(self):
        if getattr(self, "_cpts", None) is None or time.time() - getattr(self, "_cpt", 0) > 3600:
            pts = []
            for c in self.cities():
                try:
                    lon, lat = eda_map.game_to_lnglat(float(c.get("axisX") or 0),
                                                      float(c.get("axisY") or 0))
                    pts.append((c.get("name") or "", lon, lat))
                except Exception:
                    continue
            self._cpts, self._cpt = pts, time.time()
        return self._cpts or []

    def where(self, gx: float, gy: float) -> Tuple[str, str]:
        c = nearest_city(self.cities(), gx, gy)
        country = (self.countries().get(c.get("parentId")) or "")
        return country, c.get("name") or ""

    def locate(self, tmp_id: int) -> Dict[str, Any]:
        """取玩家坐标（里程接口带 axisX/axisY）"""
        rows = self.api.player_mileage([tmp_id])
        if not rows:
            return {}
        r = rows[0]
        return {"gx": float(r.get("axisX") or 0), "gy": float(r.get("axisY") or 0),
                "serverId": r.get("serverId"), "name": r.get("tmpName") or "",
                "last": r.get("lastOnlineTime") or "", "dist": r.get("distance")}


# ------------------------------------------------------------------ 指令
def parse(text: str) -> Tuple[Optional[str], List[str]]:
    """解析「功能名 + T / t」写法；不是本插件的指令就返回 (None, [])。

    支持：定位T 5006035 / 定位t 5006035 / 定位 T 5006035 / DLCT / DLC T
    """
    raw = (text or "").strip()
    if not raw:
        return None, []
    parts = raw.split(None, 1)
    head = parts[0]
    rest = parts[1] if len(parts) > 1 else ""
    hl = head.lower()

    word = None
    args_text = ""
    if len(hl) > 1 and hl[-1] == "t" and hl[:-1] in WORDS:
        word, args_text = hl[:-1], rest
    elif hl in WORDS:
        r = rest.strip()
        if r[:1] in ("t", "T") and (len(r) == 1 or r[1] in " \u3000"):
            word, args_text = hl, r[1:].strip()
    if word is None:
        return None, []
    return word, [a for a in args_text.split() if a]


def dispatch(ctx: Ctx, text: str) -> Tuple[str, Optional[bytes]]:
    name, args = parse(text)
    if name is None:
        return "", None

    try:
        if name in ("版本", "ver", "version"):
            return _text_version(ctx), None
        if name in ("翻译", "tr", "translate"):
            return _text_translate(ctx, args), None
        if name in ("资料", "玩家", "player"):
            return _text_player(ctx, args), None

        if name in ("服务器", "服", "srv", "server"):
            return "", _card_servers(ctx, args)
        if name in ("在线", "online"):
            return "", _card_online(ctx, args)
        if name in ("定位", "loc", "位置"):
            return "", _card_location(ctx, args)
        if name in ("足迹", "轨迹", "history"):
            return "", _card_track(ctx, args)
        if name in ("排行", "rank", "里程榜"):
            return "", _card_rank(ctx, args)
        if name in ("车队", "vtc"):
            return "", _card_vtc(ctx, args)
        if name in ("车队榜", "规模化", "vtcrank"):
            return "", _card_vtc_rank(ctx, args)
        if name in ("成员", "member"):
            return "", _card_members(ctx, args)
        if name in ("新闻", "news"):
            return "", _card_news(ctx, args)
        if name in ("dlc", "dlcs"):
            return "", _card_dlc(ctx, args)
        if name in ("文件", "files", "file"):
            return "", _card_files(ctx, args)
        return "未知指令。\n" + HELP_TEXT, None
    except EdaError as e:
        return "❌ %s" % e, None
    except Exception as e:
        return "❌ 查询失败：%s" % e, None


def _png(im) -> Optional[bytes]:
    if im is None:
        return None
    import io
    b = io.BytesIO()
    im.save(b, "PNG", optimize=True)
    return b.getvalue()


def _need(args, tip) -> int:
    if not args or not str(args[0]).strip().lstrip("-").isdigit():
        raise EdaError("用法：%s" % tip)
    return int(args[0])


# ------------------------------------------------------------------ 纯文本
def _text_version(ctx: Ctx) -> str:
    v = ctx.api.tmp_version()
    return ("【TMP 版本】\n插件版本：%s\n兼容游戏：%s\n官方游戏：%s"
            % (v.get("tmpVersion"), v.get("supportGameVersion"), v.get("officialGameVersion")))


def _text_translate(ctx: Ctx, args: List[str]) -> str:
    if not args:
        raise EdaError("用法：eda翻译 <文本>（可前置 ban 或 chat）")
    scene = None
    if args[0] in ("ban", "封禁"):
        scene, args = 1, args[1:]
    elif args[0] in ("chat", "聊天"):
        scene, args = 2, args[1:]
    txt = " ".join(args).strip()
    return "译文：%s" % ctx.api.translate(txt, scene_type=scene)


def _text_player(ctx: Ctx, args: List[str]) -> str:
    tid = _need(args, "玩家 <TMPID>")
    try:
        p = ctx.api.player_info(tid)
    except EdaError as e:
        if e.code == 10001:
            return "玩家 %s 不存在" % tid
        raise
    lines = ["【%s】TMP %s" % (p.get("name"), p.get("tmpId")),
             "总里程：%s（欧卡 %s｜美卡 %s）" % (km(p.get("mileage")),
                                            km(p.get("mileageEts2")), km(p.get("mileageAts"))),
             "今日：%s" % km(p.get("todayMileage")),
             "注册：%s　最后在线：%s" % (p.get("registerTime") or "-",
                                    p.get("lastOnlineTime") or "未知")]
    if p.get("isBan"):
        lines.append("封禁：已封 %s 次，截止 %s" % (p.get("banCount") or 0,
                                              p.get("banUntil") or "永久"))
    elif p.get("banHide"):
        lines.append("封禁：隐藏")
    else:
        lines.append("封禁：无记录")
    if p.get("groupName"):
        lines.append("用户组：%s" % p["groupName"])
    if p.get("isSponsor"):
        amt = p.get("sponsorCumulativeAmount")
        lines.append("赞助：是（累计 %.2f USD）" % (float(amt) / 100) if amt else "赞助：是")
    if p.get("isJoinVtc") and p.get("vtcName"):
        lines.append("车队：%s（%s）ID %s" % (p.get("vtcName"), p.get("vtcRole"),
                                          p.get("vtcId")))
    return "\n".join(lines)


# ------------------------------------------------------------------ 图片
def _card_servers(ctx: Ctx, args: List[str]):
    if args and str(args[0]).isdigit():
        s = ctx.api.server_info(int(args[0]))
        rows = [
            ("游戏", "ETS2" if str(s.get("game")) in ("1", "ETS2") else str(s.get("game")), None),
            ("状态", "在线" if s.get("isOnline") else "离线",
             eda_card.C_GREEN if s.get("isOnline") else eda_card.C_RED),
            ("人数", "%s / %s" % (s.get("playerCount"), s.get("maxPlayer")), None),
            ("排队", str(s.get("queueCount") or 0), None),
            ("限速", "开启" if s.get("speedLimiterEnable") else "关闭", None),
            ("碰撞", "开启" if s.get("collisionsEnable") else "关闭", None),
            ("警车", "开启" if s.get("policeCarEnable") else "关闭", None),
            ("地址", "%s:%s" % (s.get("serverIp"), s.get("serverPort")), None),
            ("更新", str(s.get("updateTime") or "-"), None),
        ]
        im = eda_card.rows_card(CARD_W, rows, s.get("serverName") or "服务器",
                                s.get("shortName") or "", tag="#%s" % s.get("serverId"))
        return _png(im)

    data = ctx.api.server_list(is_online=1)
    items = []
    for i, s in enumerate(sorted(data, key=lambda x: -(x.get("playerCount") or 0))[:12]):
        items.append((i + 1, s.get("serverName") or "-",
                      "%s 人" % (s.get("playerCount") or 0),
                      "排队 %s｜%s" % (s.get("queueCount") or 0, s.get("game"))))
    im = eda_card.rank_card(CARD_W, items, "在线服务器",
                            "共 %d 个服在线" % len(data), tag="实时",
                            note="eda服务器 <ID> 看单服详情")
    return _png(im)


def _card_online(ctx: Ctx, args: List[str]):
    sid = int(args[0]) if args and str(args[0]).isdigit() else None
    data = ctx.api.map_players(server_id=sid)
    if not data:
        rows = [("在线玩家", "当前接口无数据", eda_card.C_DIM),
                ("服务器", str(sid) if sid else "全部", None)]
        return _png(eda_card.rows_card(CARD_W, rows, "在线玩家", "接口暂无返回", tag="0 人"))
    items = []
    for i, r in enumerate(data[:14]):
        items.append((i + 1, r.get("tmpName") or "-", "服 %s" % r.get("serverId"),
                      "%s, %s" % (r.get("axisX"), r.get("axisY"))))
    return _png(eda_card.rank_card(CARD_W, items, "在线玩家",
                                   "共 %d 人%s" % (len(data), "｜服务器 %d" % sid if sid else ""),
                                   tag="实时"))


def _card_location(ctx: Ctx, args: List[str]):
    tid = _need(args, "定位 <TMPID>")
    loc = ctx.locate(tid)
    if not loc:
        raise EdaError("玩家 %s 没有坐标数据" % tid)
    info = {}
    try:
        info = ctx.api.player_info(tid)
    except EdaError:
        pass
    country, city = ctx.where(loc["gx"], loc["gy"])
    near = 0
    try:
        near = len([p for p in ctx.api.map_players(server_id=loc.get("serverId"))
                    if abs(float(p.get("axisX") or 0) - loc["gx"]) < 250
                    and abs(float(p.get("axisY") or 0) - loc["gy"]) < 250])
    except EdaError:
        near = 0
    im = eda_card.render_location(
        LOC_W, LOC_H, 13, loc["gx"], loc["gy"], 0.0,
        info.get("name") or loc.get("name") or "TMP %s" % tid,
        "服 %s · 上次在线 %s" % (loc.get("serverId"), loc.get("last") or "-"),
        country, city, info.get("avatarUrl") or info.get("smallAvatarUrl") or "", near,
        cache_dir=ctx.tile_cache, footer=FOOT, cities=ctx.city_pts())
    return _png(im)


def _card_track(ctx: Ctx, args: List[str]):
    tid = _need(args, "足迹 <TMPID> [开始] [结束]")
    start = args[1] if len(args) > 1 else None
    end = args[2] if len(args) > 2 else None
    data = ctx.api.player_history(tmp_id=tid, start_time=start, end_time=end)
    if not data:
        raise EdaError("玩家 %s 该时段没有足迹" % tid)
    pts = [(float(r.get("axisX") or 0), float(r.get("axisY") or 0)) for r in data]
    total = sum(float(r.get("distance") or 0) for r in data)
    im = eda_card.render_track(LOC_W, LOC_H, 11, pts, "足迹 TMP %s" % tid,
                               "共 %d 点｜累计 %s｜%s → %s"
                               % (len(pts), km(total),
                                  data[0].get("updateTime"), data[-1].get("updateTime")),
                               cache_dir=ctx.tile_cache)
    return _png(im)


def _card_rank(ctx: Ctx, args: List[str]):
    t = 2 if (args and args[0] in ("今日", "today", "2")) else 1
    n = 10
    for a in args:
        if str(a).isdigit() and a not in ("1", "2"):
            n = min(int(a), 50)
    data = ctx.api.mileage_ranking(t, ranking_count=n)
    if not data:
        raise EdaError("暂无排行数据")
    items = [(r.get("ranking"), r.get("tmpName") or "-", km(r.get("distance")), "TMP %s" % r.get("tmpId"))
             for r in data]
    return _png(eda_card.rank_card(CARD_W, items, "玩家里程排行",
                                   "总里程" if t == 1 else "今日里程", tag="前 %d" % len(items)))


def _card_vtc(ctx: Ctx, args: List[str]):
    vid = _need(args, "车队 <VTCID>")
    v = ctx.api.vtc_info(vid)
    lv = {1: "普通", 2: "橙名", 3: "红名"}.get(v.get("level"), v.get("level"))
    rows = [("车队", v.get("name") or "-", None),
            ("认证", str(lv), eda_card.C_RED if v.get("level") == 3 else eda_card.C_AMBER),
            ("成员", "%s 人" % (v.get("memberCount") or 0), None),
            ("创建", v.get("createTime") or "-", None),
            ("队长", "TMP %s" % v.get("ownerTmpId"), None)]
    online = []
    try:
        online = [m for m in ctx.api.vtc_members_online(vid) if m.get("isOnline")]
    except EdaError:
        online = []
    rows.append(("在线", "%d 人" % len(online), eda_card.C_GREEN if online else eda_card.C_DIM))
    for m in online[:4]:
        rows.append(("· %s" % m.get("name"), "服 %s" % m.get("serverId"), eda_card.C_GREY))
    return _png(eda_card.rows_card(CARD_W, rows, "车队档案", "TMP 车队 %s" % vid,
                                    tag="VTC"))


def _card_vtc_rank(ctx: Ctx, args: List[str]):
    vid = int(args[0]) if args and str(args[0]).isdigit() else None
    d = ctx.api.vtc_ranking(vid)
    items = []
    for r in (d.get("list") or [])[:12]:
        items.append((r.get("rank"), r.get("name") or "-", "%s 人" % r.get("members"),
                      r.get("createdOn") or ""))
    im = eda_card.rank_card(CARD_W, items, "车队规模排行",
                            "共 %s 个车队｜%s" % (d.get("total"), d.get("updateTime")),
                            tag="每小时更新")
    return _png(im)


def _card_members(ctx: Ctx, args: List[str]):
    vid = _need(args, "成员 <VTCID>")
    data = ctx.api.vtc_members(vid)
    items = []
    for i, m in enumerate(data[:16]):
        items.append((i + 1, m.get("name") or "-", m.get("role") or "-",
                      "队长" if m.get("isOwner") else (m.get("joinDate") or "")))
    return _png(eda_card.rank_card(CARD_W, items, "车队成员",
                                   "共 %d 人｜VTC %s" % (len(data), vid), tag="VTC"))


def _card_news(ctx: Ctx, args: List[str]):
    if len(args) >= 2 and all(str(a).isdigit() for a in args[:2]):
        n = ctx.api.vtc_news_detail(int(args[1]), int(args[0]))
        return _png(eda_card.news_card(CARD_W, n, tag="新闻 %s" % args[1]))
    vid = _need(args, "新闻 <VTCID> [新闻ID]")
    data = ctx.api.vtc_news(vid)
    if not data:
        raise EdaError("该车队暂无新闻")
    items = []
    for i, n in enumerate(data[:12]):
        items.append((i + 1, ("📌 " if n.get("pinned") else "") + (n.get("title") or "-"),
                      str(n.get("publishedAt") or "")[:10], n.get("author") or ""))
    return _png(eda_card.rank_card(CARD_W, items, "车队新闻",
                                   "VTC %s｜%d 条" % (vid, len(data)), tag="新闻"))


def _card_dlc(ctx: Ctx, args: List[str]):
    t = int(args[0]) if args and str(args[0]).isdigit() else None
    data = ctx.api.dlc_list(dlc_type=t, is_published=1)
    sale = [d for d in data if d.get("discount")]
    items = []
    for i, d in enumerate((sale or data)[:12]):
        price = (d.get("finalPrice") or 0) / 100.0
        tagp = "%.2f 元" % price if price > 0 else "免费"
        sub = "原价 %.2f｜-%s%%" % ((d.get("originalPrice") or 0) / 100.0, d.get("discount")) \
            if d.get("discount") else (d.get("desc") or "")[:40]
        items.append((i + 1, d.get("name") or "-", tagp, sub))
    return _png(eda_card.rank_card(CARD_W, items, "DLC 与折扣",
                                   "共 %d 个｜促销 %d 个" % (len(data), len(sale))
                                   if sale else "共 %d 个" % len(data), tag="Steam"))


def _card_files(ctx: Ctx, args: List[str]):
    if args and args[0] in ("p", "p服", "promods"):
        data = ctx.api.promods_file_list()
        rows = []
        for v in data[:2]:
            rows.append(("版本", "%s（%s）" % (v.get("version"), v.get("releasedAt")), None))
            for c in (v.get("components") or [])[:8]:
                rows.append(("· %s" % c.get("name"), c.get("sizeText") or "", None))
        return _png(eda_card.rows_card(CARD_W, rows, "P服文件清单", "ProMods", tag="清单"))
    data = ctx.api.tmp_file_list()
    kinds = {1: "欧卡", 2: "美卡", 3: "系统", "1": "欧卡", "2": "美卡", "3": "系统"}
    cnt: Dict[Any, int] = {}
    for f in data:
        cnt[f.get("type")] = cnt.get(f.get("type"), 0) + 1
    rows = [("共 %d 项" % len(data), "更新 %s" % (data[0].get("updateTime") if data else "-"), None)]
    for k, n in sorted(cnt.items(), key=lambda x: str(x[0])):
        rows.append((kinds.get(k, str(k)), "%d 项" % n, None))
    for f in data[:8]:
        rows.append((os.path.basename(str(f.get("filePath") or "")),
                     "%s MB" % round(float(f.get("fileSize") or 0) / 1048576.0, 1), None))
    return _png(eda_card.rows_card(CARD_W, rows, "TMP 文件清单", "5 分钟刷新", tag="TMP"))

"""AstrBot 插件：CNTIR查询（复用 CNTIR 业务内核，纯查询，不含群管）。

设计原则：
- 业务逻辑、文案、绘图、数据库全部沿用内核 official_main，一行不改；
- 本插件只做「事件翻译」：把 AstrBot 的消息事件还原成 OneBot11 事件，
  交给 official_main 的 Client._reply 处理；
- 发送优先走 AstrBot 已连上的 aiocqhttp 连接（bot.call_action），不依赖任何本地 HTTP 端口；
  端口写错、3000 没开、协议端只开了反向 WS 都不影响出图；HTTP 仅作备用通道；
- 内核随插件自带在 _core/ 下，换服务器不用再单独带 official-cn 目录；
- 每条指令都单独注册成 AstrBot 命令，后台「功能帮助」里像 HMP / QQ群管
  那样逐条列出；实际回复仍由内核渲染成图片卡片。
"""
import asyncio
import base64
import importlib.util
import os
import re
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register

VERSION = "1.9.8"
DISPLAY_NAME = "CNTIR查询"

_HERE = os.path.dirname(os.path.abspath(__file__))
_LEGACY = "/home/user/Doubao/chats/38451987187867650/official-cn"
CN_DIR = os.environ.get("CN_DIR") or (
    os.path.join(_HERE, "_core") if os.path.isdir(os.path.join(_HERE, "_core")) else _LEGACY
)

_official = None
_client = None
_shim = None

# EDA（桃雾数据查询）独立模块，不进内核分发
_EDA = {"mod": None, "ctx": None, "step": ThreadPoolExecutor(max_workers=2)}



def _is_eda(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    low = t.lower()
    for p in ("桃雾eda", "eda", "e-"):
        if low.startswith(p):
            rest = t[len(p):]
            if rest == "" or rest[0] in " \u3000":
                return True
            if rest[0] in "服在定足玩排车成新文翻版帮":
                return True
            if rest.lower().startswith("dlc"):
                return True
            return False
    return False



# ---------------------------------------------------------------- 直发通道
# 内核原本通过 OneBot11 HTTP（127.0.0.1:3000）发消息，端口没开就整条回复发不出去。
# 这里改成借用 AstrBot 自己已经连上的 aiocqhttp 连接（bot.call_action），
# 也就是 AstrBot 平时回消息用的那条通道，不需要 3000、不需要额外端口。
# 万一拿不到 bot，再退回原来的 HTTP 通道。
_LIVE = {"bot": None}


def _num(x):
    d = re.sub(r"[^0-9]", "", str(x or ""))
    return int(d) if d else 0


def _set_bot(event=None):
    """记住当前 AstrBot 平台实例（同一进程里所有事件共用一个 bot）。"""
    try:
        bot = getattr(event, "bot", None)
        if bot is not None and hasattr(bot, "call_action"):
            _LIVE["bot"] = bot
    except Exception:
        pass
    return _LIVE.get("bot")


class AbApi:
    """冒充内核的 OneBot HTTP 客户端，实际走 AstrBot 的 aiocqhttp 连接。"""

    async def _call(self, action, params):
        bot = _LIVE.get("bot")
        if bot is not None:
            try:
                return await bot.call_action(action, **params)
            except Exception as e:
                logger.warning("[CN] 直发失败，转 HTTP 备用：%s", str(e)[:120])
        if _shim is not None:
            return await _shim._post(action, params)
        raise RuntimeError("没有可用的发送通道")

    async def post_group_message(self, group_openid=None, msg_type=0, msg_id=None, content="", **kw):
        await self._call("send_group_msg", {"group_id": _num(group_openid),
                                            "message": [{"type": "text", "data": {"text": content}}]})

    async def post_c2c_message(self, openid=None, msg_type=0, msg_id=None, content="", **kw):
        await self._call("send_private_msg", {"user_id": _num(openid),
                                              "message": [{"type": "text", "data": {"text": content}}]})

    async def call(self, action, **params):
        return await self._call(action, params)


async def _ab_send_card(session=None, group_openid=None, uid=None, msg_id=None, png=None, active=False):
    """替换内核的 send_card：图片走 AstrBot 直连，失败再走 HTTP。"""
    if not png:
        raise RuntimeError("空图片")
    raw_png = png
    png = _shim._enhance(png)
    seg = [{"type": "image", "data": {"file": "base64://" + base64.b64encode(png).decode()}}]
    bot = _LIVE.get("bot")
    if bot is None:
        return await _shim.onebot_send_card(session=session, group_openid=group_openid,
                                            uid=uid, msg_id=msg_id, png=raw_png, active=active)
    try:
        if group_openid:
            await bot.call_action("send_group_msg", group_id=_num(group_openid), message=seg)
        else:
            await bot.call_action("send_private_msg", user_id=_num(uid), message=seg)
        return True
    except Exception as e:
        logger.warning("[CN] 图片直发失败，转 HTTP 备用：%s", str(e)[:120])
        return await _shim.onebot_send_card(session=session, group_openid=group_openid,
                                            uid=uid, msg_id=msg_id, png=raw_png, active=active)


def _boot():
    """加载内核（相当于是 run.py 的插件版）。"""
    global _official, _client, _shim

    if CN_DIR not in sys.path:
        sys.path.insert(0, CN_DIR)

    import shim  # noqa: F401  安装伪 botpy

    spec = importlib.util.spec_from_file_location(
        "official_main", os.path.join(CN_DIR, "official_main.py")
    )
    official = importlib.util.module_from_spec(spec)
    sys.modules["official_main"] = official
    spec.loader.exec_module(official)

    # 字体：Windows 微软雅黑 / Linux Noto CJK / macOS 苹方，自动挑第一个存在的
    from PIL import ImageFont

    cache = {}
    _cands_r = [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf",
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
                "/System/Library/Fonts/PingFang.ttc"]
    _cands_b = [r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\msyh.ttc",
                r"C:\Windows\Fonts\simhei.ttf",
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                "/System/Library/Fonts/PingFang.ttc"]

    def _pick(cands):
        for p in cands:
            if os.path.exists(p):
                return p
        return None

    def _tt(path, size):
        key = (path, size)
        if key not in cache:
            cache[key] = ImageFont.truetype(path, size)
        return cache[key]

    def _font(size, _bold=False):
        path = _pick(_cands_b if _bold else _cands_r) or _pick(_cands_r + _cands_b)
        if path:
            try:
                return _tt(path, size)
            except Exception:
                pass
        try:
            return ImageFont.load_default(size)
        except Exception:
            return ImageFont.load_default()

    official._font = _font

    # 去 emoji（内置字体画不出彩 emoji，会变豆腐块）
    try:
        from PIL import ImageDraw

        _orig = ImageDraw.ImageDraw.text

        def _safe_text(self, xy, text, *a, **kw):
            try:
                if isinstance(text, str):
                    text = official._sani(text)
            except Exception:
                pass
            return _orig(self, xy, text, *a, **kw)

        ImageDraw.ImageDraw.text = _safe_text
    except Exception:
        logger.warning("[CN] 去 emoji 补丁失败\n" + traceback.format_exc(limit=2))

    # 发图走 AstrBot 直连（HTTP 仅备用）
    official.send_card = _ab_send_card

    # 初始化配置（等价于 official_main.main() 前半段）
    official.ensure_dirs()
    cfg = official.load_config()
    cntir = cfg.get("cntir") or {}
    if cntir.get("base"):
        official.API_BASE = str(cntir["base"]).rstrip("/")
    try:
        if cntir.get("ttl"):
            official.CACHE_TTL = int(cntir["ttl"])
    except Exception:
        pass

    _official, _shim = official, shim

    # EDA：独立模块（API + 地图 + 卡片 + 指令）
    try:
        import eda_card
        import eda_cmd

        eda_card.bind_font(_font)
        cache = os.path.join(_HERE, "data", "eda_cache")
        os.makedirs(cache, exist_ok=True)
        _EDA["mod"] = eda_cmd
        _EDA["layer"] = eda_card
        _EDA["ctx"] = eda_cmd.Ctx(cache)
        logger.info("[CN] EDA 模块已加载")
    except Exception:
        logger.warning("[CN] EDA 模块加载失败（不影响原功能）\n" + traceback.format_exc(limit=3))

    _client = official.build_client(cfg)
    _client.loop = None
    logger.info(
        "[CN] 内核已加载：%s（image_mode=%s，API=%s，发送=%s）",
        cfg.get("bot_name"),
        bool(cfg.get("image_mode")),
        _official.API_BASE,
        "AstrBot 直连（备用 %s）" % shim.ONEBOT_API,
    )
    return official, _client


def _raw_event(event: AstrMessageEvent) -> dict:
    """把 AstrBot 事件还原成 OneBot11 事件字典。"""
    raw = getattr(event.message_obj, "raw_message", None)
    if raw is not None:
        try:
            d = dict(raw)
            if d.get("post_type"):
                if not d.get("message_type"):
                    d["message_type"] = "group" if event.get_group_id() else "private"
                if d["message_type"] == "group" and not d.get("group_id"):
                    d["group_id"] = event.get_group_id()
                if not d.get("user_id"):
                    d["user_id"] = event.get_sender_id()
                return d
        except Exception:
            pass
    # 兜底：用 AstrBot 字段拼
    mtype = "group" if event.get_group_id() else "private"
    d = {
        "post_type": "message",
        "message_type": mtype,
        "self_id": event.get_self_id(),
        "user_id": event.get_sender_id(),
        "message_id": getattr(event.message_obj, "message_id", 0),
        "raw_message": event.message_str,
        "message": event.message_str,
        "sender": {"nickname": event.get_sender_name()},
    }
    if mtype == "group":
        d["group_id"] = event.get_group_id()
    return d


# 群管指令词：本插件已不含群管，命中就完全不管，让给专门的群管插件
_GROUP_ADMIN_RE = re.compile(
    r"^(?:群管配置|群管设置|群管重置|群管帮助|禁言|解禁|全禁|全员禁言|改名|改头衔|头衔|"
    r"申请头衔|我要头衔|踢了|群拉黑|上管|设置管理员|下管|取消管理员|设精|设为精华|移精|"
    r"移除精华|群精华|设置群头像|设置群名|撤回|发布群公告|群公告|禁词禁言|设置禁词|禁词|"
    r"违禁词|内置禁词|刷屏禁言|投票禁言|赞同禁言|反对禁言|开启宵禁|关闭宵禁|进群审核|"
    r"进群白词|进群黑词|未命中驳回|进群等级|进群次数|进群黑名单|批准|驳回|进群禁言|"
    r"进群欢迎|退群通知|退群拉黑|群友信息|清理群友|上传群文件|删除群文件|查看群文件)"
)


@register(
    "astrbot_plugin_cn",
    "商洛",
    "CNTIR查询 · CN 平台数据查询（图片卡片 · 自动推送）",
    VERSION,
)
class CNBridgePlugin(Star):
    def __init__(self, context: Context, config=None):
        super().__init__(context)
        self.cfg = config
        self._ready = False

    # ------------------------------------------------------------------ 配置
    def _apply_config(self):
        """把 WebUI 里的插件配置写进内核，改完重启插件即生效。"""
        c = self.cfg or {}
        get = c.get if hasattr(c, "get") else (lambda k, d=None: d)

        _official.CFG["image_mode"] = bool(get("image_mode", True))
        # 卡片落款：版本跟插件走，作者与交流群固定，避免内核 config.json 里的旧值
        _official.CFG["version"] = VERSION
        _official.CFG["author"] = "商洛"
        _official.CFG.setdefault("qq_group", "567883529")
        name = str(get("bot_name", "") or "").strip()
        if name:
            _official.CFG["bot_name"] = name
        _official.CFG["allow_all_groups"] = bool(get("allow_all_groups", True))
        wl = get("group_whitelist", []) or []
        _official.CFG["groups"] = [str(x).strip() for x in wl if str(x).strip()]

        base = str(get("api_base", "") or "").strip()
        if base:
            _official.API_BASE = base.rstrip("/")
        try:
            ttl = int(get("cache_ttl", 0) or 0)
            if ttl > 0:
                _official.CACHE_TTL = ttl
        except Exception:
            pass

        _official.CFG.setdefault("milestone", {})["enabled"] = bool(
            get("milestone_enabled", True)
        )

        # 名单 / 签到数据文件位置（留空走默认的 AstrBot/data 目录）
        _official.apply_paths(str(get("bind_file", "") or "").strip(),
                              str(get("checkin_file", "") or "").strip())

        # 备用发送通道：OneBot11 HTTP（只在 AstrBot 直连不可用时才会用到）
        api = str(get("http_api", "") or "").strip()
        if api:
            _shim.ONEBOT_API = api.rstrip("/")
        _client.api = AbApi()

        logger.info(
            "[CN] 配置已应用：image_mode=%s 全部群=%s 白名单=%d 个 发送=AstrBot直连（备用 %s）",
            _official.CFG["image_mode"],
            _official.CFG["allow_all_groups"],
            len(_official.CFG["groups"]),
            _shim.ONEBOT_API,
        )

    def _seed_config(self):
        """把 WebUI 面板里填的 appid / secret 落到 _core/config.json。

        面板升级插件时 AstrBot 会整目录替换，_core/config.json 不进包、必然丢失，
        所以这里每次启动都把面板值补回去，避免升级后机器人发不出消息。
        """
        c = self.cfg or {}
        get = c.get if hasattr(c, "get") else (lambda k, d=None: d)
        apid = str(get("appid", "") or "").strip()
        sec = str(get("secret", "") or "").strip()
        if not (apid or sec):
            return
        try:
            cur = _official.load_json(_official.CFG_PATH, {})
            if not isinstance(cur, dict):
                cur = {}
            changed = False
            if apid and cur.get("appid") != apid:
                cur["appid"] = apid
                changed = True
            if sec and cur.get("secret") != sec:
                cur["secret"] = sec
                changed = True
            if changed:
                _official.ensure_dirs()
                _official.save_json(_official.CFG_PATH, cur)
                logger.info("[CN] 已把面板里的 appid / secret 写入本地配置")
        except Exception:
            logger.warning("[CN] 写入 appid / secret 失败\n" + traceback.format_exc(limit=2))

    async def initialize(self):
        try:
            self._seed_config()
            _boot()
            self._apply_config()
            self._ready = True
        except Exception:
            logger.error("[CN] 内核加载失败\n" + traceback.format_exc())
            return
        logger.info("[CN] 插件就绪（纯查询模式，群管已移除，指令 28 条）")

    # ------------------------------------------------------------------ 指令
    # 下面每条都单独注册，只为在后台「功能帮助」里逐条可见；真正的回复统一走
    # on_any_event → _route → 内核，由内核渲染成图片卡片，所以这里不产出内容。

    @filter.command("菜单", alias={"cn菜单", "cn帮助", "cn指令", "指令表"})
    async def cn_menu(self, event: AstrMessageEvent):
        """CNTIR查询 · 指令表（图片卡片）"""
        if not self._ready:
            yield event.plain_result("CNTIR查询 还没就绪，稍等几秒再发一次。")
            return
        _set_bot(event)
        event.stop_event()
        asyncio.create_task(self._route(_raw_event(event)))
        if False:
            yield

    @filter.command("状态", alias={"统计", "平台", "总览", "CNTIR"})
    async def cn_status(self, event: AstrMessageEvent):
        """平台总览：在线、注册、车队、里程"""
        if False:
            yield

    @filter.command("服务器", alias={"服", "开服", "服列表"})
    async def cn_servers(self, event: AstrMessageEvent):
        """开服名单与人数"""
        if False:
            yield

    @filter.command("在线", alias={"在线人数"})
    async def cn_online(self, event: AstrMessageEvent):
        """在线人数与各服分布"""
        if False:
            yield

    @filter.command("地图", alias={"实时地图", "联运地图"})
    async def cn_map(self, event: AstrMessageEvent):
        """联运实时地图链接"""
        if False:
            yield

    @filter.command("车队")
    async def cn_team_list(self, event: AstrMessageEvent):
        """车队列表（发「车队 2」翻页）"""
        if False:
            yield

    @filter.command("车队排名", alias={"车队榜"})
    async def cn_team_rank(self, event: AstrMessageEvent):
        """按人数排序的车队榜"""
        if False:
            yield

    @filter.command("车队详情")
    async def cn_team_detail(self, event: AstrMessageEvent):
        """车队详情 <ID>：标语、成员、建队时间"""
        if False:
            yield

    @filter.command("找队")
    async def cn_team_find(self, event: AstrMessageEvent):
        """找队 <关键词>：搜索车队"""
        if False:
            yield

    @filter.command("活动", alias={"活动列表", "联运", "联运活动"})
    async def cn_event_list(self, event: AstrMessageEvent):
        """联运活动列表"""
        if False:
            yield

    @filter.command("活动详情")
    async def cn_event_detail(self, event: AstrMessageEvent):
        """活动详情 <ID>"""
        if False:
            yield

    @filter.command("公告", alias={"公告列表"})
    async def cn_notice(self, event: AstrMessageEvent):
        """平台公告"""
        if False:
            yield

    @filter.command("新闻", alias={"新闻列表"})
    async def cn_news(self, event: AstrMessageEvent):
        """新闻 / 新闻 <序号>"""
        if False:
            yield

    @filter.command("团队", alias={"职位", "职位分级"})
    async def cn_roles(self, event: AstrMessageEvent):
        """官方职位分级（含配色）"""
        if False:
            yield

    @filter.command("规则", alias={"服务器规则"})
    async def cn_rules(self, event: AstrMessageEvent):
        """服务器规则摘要"""
        if False:
            yield

    @filter.command("查询", alias={"玩家", "档案"})
    async def cn_query(self, event: AstrMessageEvent):
        """查询 <ID或名字>：玩家档案"""
        if False:
            yield

    @filter.command("绑定")
    async def cn_bind(self, event: AstrMessageEvent):
        """绑定 <CN编号>：以后发「我的」就行"""
        if False:
            yield

    @filter.command("我的", alias={"我的档案", "我的绑定", "查我", "我的查询"})
    async def cn_me(self, event: AstrMessageEvent):
        """查自己档案"""
        if False:
            yield

    @filter.command("我的车队", alias={"我的队", "车队我"})
    async def cn_my_team(self, event: AstrMessageEvent):
        """看自己所属车队档案，也可「我的车队 <车队名>」"""
        if False:
            yield

    @filter.command("解绑", alias={"取消绑定"})
    async def cn_unbind(self, event: AstrMessageEvent):
        """解除 CN 编号绑定"""
        if False:
            yield

    @filter.command("计算", alias={"算", "算一下", "calc"})
    async def cn_calc(self, event: AstrMessageEvent):
        """计算 <算式>：加减乘除、乘方"""
        if False:
            yield

    @filter.command("签到", alias={"打卡", "每日签到"})
    async def cn_checkin(self, event: AstrMessageEvent):
        """每日签到（连续天数）"""
        if False:
            yield

    @filter.command("签到榜", alias={"签到排名", "签到表"})
    async def cn_checkin_rank(self, event: AstrMessageEvent):
        """累计签到排行"""
        if False:
            yield

    @filter.command("运势", alias={"今日运势", "抽签", "运气"})
    async def cn_fortune(self, event: AstrMessageEvent):
        """今日运势"""
        if False:
            yield

    @filter.command("喜报", alias={"喜报测试", "测试喜报"})
    async def cn_xibao(self, event: AstrMessageEvent):
        """生成一张测试喜报（图片卡片）"""
        if False:
            yield

    @filter.command("检测开服", alias={"开服检测", "查开服", "开服状态"})
    async def cn_server_check(self, event: AstrMessageEvent):
        """检测开服变化：与上次比对开服增减"""
        if False:
            yield

    @filter.command("更新", alias={"更新日志", "版本更新"})
    async def cn_changelog(self, event: AstrMessageEvent):
        """插件版本与平台更新日志"""
        if False:
            yield

    @filter.command("版本", alias={"version", "版本号"})
    async def cn_version(self, event: AstrMessageEvent):
        """机器人版本与数据来源"""
        if False:
            yield
    @filter.command("eda", alias={"EDA", "桃雾EDA", "E"})
    async def eda_0(self, event: AstrMessageEvent):
        """EDA 数据查询总入口（eda帮助 看清单）"""
        if False:
            yield
    @filter.command("EDA定位", alias={"eda定位", "定位"})
    async def eda_1(self, event: AstrMessageEvent):
        """玩家实时定位地图卡（坐标+国家城市）"""
        if False:
            yield
    @filter.command("EDA足迹", alias={"eda足迹", "足迹"})
    async def eda_2(self, event: AstrMessageEvent):
        """玩家足迹轨迹卡（可选起止日期）"""
        if False:
            yield
    @filter.command("EDA玩家", alias={"eda玩家", "TMP资料"})
    async def eda_3(self, event: AstrMessageEvent):
        """玩家 TMP 资料（纯文本）"""
        if False:
            yield
    @filter.command("EDA服务器", alias={"eda服务器", "服务器列表"})
    async def eda_4(self, event: AstrMessageEvent):
        """在线服务器列表 / 单服详情"""
        if False:
            yield
    @filter.command("EDA在线", alias={"eda在线"})
    async def eda_5(self, event: AstrMessageEvent):
        """各服在线玩家"""
        if False:
            yield
    @filter.command("EDA排行", alias={"eda排行", "里程排行"})
    async def eda_6(self, event: AstrMessageEvent):
        """玩家里程排行（总/今日）"""
        if False:
            yield
    @filter.command("EDA车队", alias={"eda车队"})
    async def eda_7(self, event: AstrMessageEvent):
        """TMP 车队档案"""
        if False:
            yield
    @filter.command("EDA车队榜", alias={"eda车队榜", "车队排行"})
    async def eda_8(self, event: AstrMessageEvent):
        """车队规模排行"""
        if False:
            yield
    @filter.command("EDA成员", alias={"eda成员"})
    async def eda_9(self, event: AstrMessageEvent):
        """车队成员名单"""
        if False:
            yield
    @filter.command("EDA新闻", alias={"eda新闻"})
    async def eda_10(self, event: AstrMessageEvent):
        """车队新闻列表 / 单条详情"""
        if False:
            yield
    @filter.command("EDA版本", alias={"eda版本"})
    async def eda_11(self, event: AstrMessageEvent):
        """TMP 客户端版本（纯文本）"""
        if False:
            yield
    @filter.command("EDA翻译", alias={"eda翻译"})
    async def eda_12(self, event: AstrMessageEvent):
        """TMP 内置翻译（昵称/封禁理由，纯文本）"""
        if False:
            yield
    @filter.command("EDA文件", alias={"eda文件", "edaDLC"})
    async def eda_13(self, event: AstrMessageEvent):
        """TMP/P服文件清单与 DLC 折扣"""
        if False:
            yield

    # ------------------------------------------------------------------ 分发
    @filter.event_message_type(filter.EventMessageType.ALL)
    async def on_any_event(self, event: AstrMessageEvent):
        """接管所有消息事件，交给内核处理。"""
        if not self._ready:
            return
        raw_text = (event.message_str or "").strip()
        if _EDA["mod"] is not None and _is_eda(raw_text):
            _set_bot(event)
            event.stop_event()
            gid = event.get_group_id()
            uid = event.get_sender_id()
            mid = getattr(event.message_obj, "message_id", 0)
            asyncio.create_task(self._eda(raw_text, gid, uid, mid))
            return
        text = raw_text.lower()
        # tmp / hmp 指令交给对应插件处理，本插件不接管、也不阻断事件
        if re.match(r"^(?:查询)?(?:tmp|t(?![a-z])|hmp|h(?![a-z]))", text):
            return
        if text in ("帮助", "help", "菜单", "menu", "指令", "功能", "插件", "插件列表"):
            return
        if re.match(r"^(?:vtc排行榜|车队排行榜|历史车队|车队历史|排行榜|vtc榜|车队在线|玩家|查询|封禁|封|服务器|服|在线|版本|车队|成员|里程|菜单|帮助|指令|功能)\s*t(?:$|\s)", text):
            return
        if re.match(r"^(?:我的绑定|绑定|解绑|我的)\s*[ht](?:$|\s)", text):
            return
        # 中文词 + 结尾 H（HMP 老写法：服务器H / 版本H / 路况H / 注册H / 排行榜H …）
        if re.match(r"^[\u4e00-\u9fa5]{1,14}\s*[hH](?:$|\s)", text):
            return
        # HMP 无后缀纯中文指令
        if re.match(r"^(?:注册人数|注册|路况|里程榜|在线统计|haulmp)(?:$|\s)", text):
            return
        # 群管指令：本插件不再处理，直接放行
        if _GROUP_ADMIN_RE.match(text):
            return
        _set_bot(event)             # 记住平台实例，回复走 AstrBot 自己的连接
        event.stop_event()          # 不让事件继续流向 LLM
        ev = _raw_event(event)
        asyncio.create_task(self._route(ev))

    async def _eda(self, text: str, gid, uid, mid):
        """EDA 指令：查询类回文本，其余回图片。"""
        try:
            txt, png = await asyncio.get_event_loop().run_in_executor(
                _EDA["step"], _EDA["mod"].dispatch, _EDA["ctx"], text)
        except Exception as e:
            txt, png = "❌ %s" % e, None
        if png:
            try:
                await _ab_send_card(group_openid=gid, uid=uid, msg_id=mid, png=png)
                return
            except Exception as e:
                logger.warning("[CN] EDA 发图失败：%s", str(e)[:120])
                txt = "（图片发送失败）"
        if not txt:
            return
        seg = [{"type": "text", "data": {"text": txt}}]
        bot = _LIVE.get("bot")
        try:
            if bot is not None:
                if gid:
                    await bot.call_action("send_group_msg", group_id=_num(gid), message=seg)
                else:
                    await bot.call_action("send_private_msg", user_id=_num(uid), message=seg)
                return
        except Exception as e:
            logger.warning("[CN] EDA 文本发送失败：%s", str(e)[:120])
    async def _route(self, ev: dict):
        try:
            if ev.get("post_type") != "message":
                return
            if ev.get("self_id") and str(ev.get("self_id")) == str(ev.get("user_id")):
                return

            text = _shim.extract_text(ev)
            is_group = ev.get("message_type") == "group"

            # 记录发送者（业务卡片会用到昵称）
            try:
                sender = ev.get("sender") or {}
                _official.CUR_USER = {
                    "name": (sender.get("card") or sender.get("nickname") or "").strip(),
                    "uin": str(ev.get("user_id") or ""),
                }
            except Exception:
                pass

            if not text:
                return

            if is_group:
                gid = str(ev.get("group_id"))
                uid = str(ev.get("user_id"))
                message = SimpleNamespace(
                    id=str(ev.get("message_id")),
                    content=text,
                    group_openid=gid,
                    group_id=gid,
                    author=SimpleNamespace(member_openid=uid, user_openid=uid),
                )
                await _client._reply(message, group_openid=gid)
            else:
                uid = str(ev.get("user_id"))
                message = SimpleNamespace(
                    id=str(ev.get("message_id")),
                    content=text,
                    author=SimpleNamespace(member_openid=uid, user_openid=uid),
                )
                await _client._reply(message, group_openid=None)
        except Exception:
            logger.error("[CN] 事件处理异常\n" + traceback.format_exc(limit=4))

    async def terminate(self):
        self._ready = False
        logger.info("[CN] 插件已卸载")

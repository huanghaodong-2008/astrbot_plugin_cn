"""OneBot 传输层：把官方版 main.py 的 botpy 依赖换成 个人号 QQ + OneBot11。

官方版（CNTIR机器人-纯CN版）所有业务逻辑、文案、绘图、配置全部原样保留，
只把"消息从哪来""图怎么发"两件事换成 OneBot。
"""
import os
import sys
import types
import time
import asyncio
import base64
import traceback
import re

from types import SimpleNamespace

ONEBOT_API = os.environ.get("CN_ONEBOT_API") or "http://127.0.0.1:3000"
LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = 8790


def LOG(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def _digits(s):
    return int(re.sub(r"[^0-9]", "", str(s or "0")) or 0)


def extract_text(ev):
    """从 OneBot 消息里取纯文本（去掉 @、回复引用、CQ 码）"""
    msg = ev.get("message")
    if isinstance(msg, list):
        parts = []
        for seg in msg:
            t = seg.get("type")
            if t == "text":
                parts.append((seg.get("data") or {}).get("text") or "")
            # at / reply / image / face 全部忽略
        text = "".join(parts)
    else:
        text = str(msg or ev.get("raw_message") or "")
        text = re.sub(r"\[CQ:[^\]]+\]", "", text)
    text = text.replace("&#91;", "[").replace("&#93;", "]").replace("&#44;", ",")
    return text.strip()


async def _post(action, params, timeout=120):
    import aiohttp
    url = "%s/%s" % (ONEBOT_API.rstrip("/"), action)
    async with aiohttp.ClientSession() as s:
        async with s.post(url, json=params, timeout=aiohttp.ClientTimeout(total=timeout)) as r:
            j = await r.json(content_type=None)
    if not isinstance(j, dict) or j.get("status") != "ok":
        raise RuntimeError("OneBot %s 失败: %s" % (action, str(j)[:200]))
    return j


class OneBotApi:
    """冒充 botpy 的 self.api（文本回落路径）"""

    async def post_group_message(self, group_openid=None, msg_type=0, msg_id=None, content="", **kw):
        await _post("send_group_msg", {"group_id": _digits(group_openid), "message": content})
        LOG("群 %s 文本回复 %d 字" % (str(group_openid)[-6:], len(content or "")))

    async def call(self, action, **params):
        """通用 OneBot11 API 调用"""
        return await _post(action, params, timeout=20)

    async def post_c2c_message(self, openid=None, msg_type=0, msg_id=None, content="", **kw):
        await _post("send_private_msg", {"user_id": _digits(openid), "message": content})
        LOG("私聊 %s 文本回复 %d 字" % (str(openid)[-6:], len(content or "")))


def _enhance(png):
    """图片高清化：2x LANCZOS + 轻度锐化，让手机上看字更实"""
    try:
        import io
        from PIL import Image, ImageFilter
        im = Image.open(io.BytesIO(png)).convert("RGB")
        if im.width >= 1500:
            return png
        im = im.resize((im.width * 2, im.height * 2), Image.LANCZOS)
        im = im.filter(ImageFilter.UnsharpMask(radius=2, percent=85, threshold=2))
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=True)
        out = buf.getvalue()
        if len(out) > 9 * 1024 * 1024:
            return png
        return out
    except Exception:
        return png


async def onebot_send_card(session=None, group_openid=None, uid=None, msg_id=None, png=None, active=False):
    """替换官方版 send_card：base64 图片走 OneBot 发送"""
    if not png:
        raise RuntimeError("空图片")
    png = _enhance(png)
    b64 = base64.b64encode(png).decode()
    seg = [{"type": "image", "data": {"file": "base64://" + b64}}]
    target = "群" if group_openid else "私聊"
    try:
        if group_openid:
            await _post("send_group_msg", {"group_id": _digits(group_openid), "message": seg}, timeout=180)
        else:
            await _post("send_private_msg", {"user_id": _digits(uid), "message": seg}, timeout=180)
    except Exception:
        # 重试一次（图大时 CDN 上传偶发超时）
        if group_openid:
            await _post("send_group_msg", {"group_id": _digits(group_openid), "message": seg}, timeout=180)
        else:
            await _post("send_private_msg", {"user_id": _digits(uid), "message": seg}, timeout=180)
    LOG("图片已发送（%s，%d KB）" % (target, len(png) // 1024))
    return True


# ---------------- 伪造 botpy ----------------
class Intents:
    def __init__(self, **kw):
        self._kw = kw


class _BaseClient:
    """冒充 botpy.Client：提供 api，run() 改为 OneBot 事件服务"""

    def __init__(self, intents=None, **kw):
        self.api = OneBotApi()
        self.loop = None
        self._appid = None

    def run(self, appid=None, secret=None):
        self._appid = appid
        try:
            asyncio.run(self._serve())
        except KeyboardInterrupt:
            pass

    async def _serve(self):
        from aiohttp import web

        self.loop = asyncio.get_running_loop()
        app = web.Application()
        app.router.add_post("/onebot", self._on_event)
        app.router.add_get("/onebot", lambda r: web.json_response({"ok": True}))
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, LISTEN_HOST, LISTEN_PORT)
        await site.start()
        LOG("OneBot 事件服务已就绪：http://%s:%d/onebot（upstream %s）" % (LISTEN_HOST, LISTEN_PORT, ONEBOT_API))
        try:
            if hasattr(self, "on_ready"):
                await self.on_ready()
        except Exception:
            LOG("on_ready 异常：" + traceback.format_exc(limit=2))
        await asyncio.Event().wait()

    async def _on_event(self, request):
        from aiohttp import web

        try:
            ev = await request.json()
        except Exception:
            return web.json_response({})
        try:
            if ev.get("post_type") == "message":
                await self._dispatch_message(ev)
        except Exception:
            LOG("事件处理异常：" + traceback.format_exc(limit=4))
        return web.json_response({"ok": True})

    async def _dispatch_message(self, ev):
        try:
            om = sys.modules.get("official_main")
            if om is not None:
                sender = ev.get("sender") or {}
                om.CUR_USER = {"name": (sender.get("card") or sender.get("nickname") or "").strip(),
                               "uin": str(ev.get("user_id") or "")}
        except Exception:
            pass
        if ev.get("self_id") and str(ev.get("self_id")) == str(ev.get("user_id")):
            return
        text = extract_text(ev)
        if not text:
            return
        if ev.get("message_type") == "group":
            gid = str(ev.get("group_id"))
            uid = str(ev.get("user_id"))
            message = SimpleNamespace(
                id=str(ev.get("message_id")),
                content=text,
                group_openid=gid,
                group_id=gid,
                author=SimpleNamespace(member_openid=uid, user_openid=uid),
            )
            handler = getattr(self, "on_group_message_create", None) or getattr(self, "on_group_at_message_create", None)
            if handler:
                await handler(message)
        else:
            uid = str(ev.get("user_id"))
            message = SimpleNamespace(
                id=str(ev.get("message_id")),
                content=text,
                author=SimpleNamespace(member_openid=uid, user_openid=uid),
            )
            handler = getattr(self, "on_c2c_message_create", None)
            if handler:
                await handler(message)


# 注册伪模块，让官方版 import botpy 时拿到我们的实现
botpy_mod = types.ModuleType("botpy")
botpy_mod.Intents = Intents
botpy_mod.Client = _BaseClient
botpy_mod.__version__ = "onebot-shim"
sys.modules["botpy"] = botpy_mod

conn_mod = types.ModuleType("botpy.connection")
conn_mod.ConnectionState = type("ConnectionState", (), {})
sys.modules["botpy.connection"] = conn_mod

msg_mod = types.ModuleType("botpy.message")
msg_mod.GroupMessage = type("GroupMessage", (), {})
msg_mod.C2CMessage = type("C2CMessage", (), {})
sys.modules["botpy.message"] = msg_mod

for name in ("botpy.api", "botpy.utils", "botpy.logging", "botpy.errors"):
    mod = types.ModuleType(name)
    mod.__getattr__ = lambda k: (lambda *a, **kw: None)
    sys.modules[name] = mod

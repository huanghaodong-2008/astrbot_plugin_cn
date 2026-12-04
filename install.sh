#!/usr/bin/env bash
# CNTIR查询 · 一键安装 / 升级
# 作用：下载安装包 → 备份旧版 → 覆盖文件 → 清 __pycache__ → 热重载（不用重启 AstrBot）
# 用法：
#   bash install.sh                      # 默认从 GitHub Release 拉取
#   bash install.sh -z <zip或直链>       # 指定本地包或镜像直链（国内推荐）
#   ASTRBOT_DIR=/root/AstrBot bash install.sh
#   bash install.sh --no-reload          # 只换文件，不热重载
set -euo pipefail

PLUGIN=astrbot_plugin_cn
VER=1.9.8
ASTRBOT_DIR="${ASTRBOT_DIR:-/home/user/AstrBot}"
ZIP_URL="https://github.com/huanghaodong-2008/astrbot_plugin_cn/releases/download/v${VER}/${PLUGIN}-${VER}.zip"
ZIP_SRC=""
RELOAD=1

while [ $# -gt 0 ]; do
  case "$1" in
    -z|--zip) ZIP_SRC="$2"; shift 2 ;;
    --no-reload) RELOAD=0; shift ;;
    -d|--dir) ASTRBOT_DIR="$2"; shift 2 ;;
    *) echo "未知参数：$1"; exit 2 ;;
  esac
done

P="$ASTRBOT_DIR/data/plugins/$PLUGIN"
[ -d "$P" ] || { echo "找不到插件目录：$P（用 -d 指定 AstrBot 根目录）"; exit 1; }

T0=$(date +%s)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

echo "→ 获取安装包"
if [ -n "$ZIP_SRC" ] && [ -f "$ZIP_SRC" ]; then
  cp -f "$ZIP_SRC" "$TMP/pkg.zip"
else
  URL="${ZIP_SRC:-$ZIP_URL}"
  curl -fL --connect-timeout 10 --max-time 120 --retry 2 -o "$TMP/pkg.zip" "$URL" \
    || { echo "下载失败：$URL"; exit 1; }
fi
unzip -q "$TMP/pkg.zip" -d "$TMP/x"
SRC="$TMP/x/$PLUGIN"
[ -f "$SRC/metadata.yaml" ] || { echo "包结构不对：缺 $PLUGIN/metadata.yaml"; exit 1; }
NEWVER=$(cat "$SRC/VERSION" 2>/dev/null || echo "$VER")

echo "→ 备份当前版本"
BK="$ASTRBOT_DIR/plugin_backups/$PLUGIN.v$(cat "$P/VERSION" 2>/dev/null || echo old)-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$ASTRBOT_DIR/plugin_backups"
cp -a "$P" "$BK"

echo "→ 覆盖文件（保留 _core/config.json）"
cp -r "$SRC/." "$P/"
rm -rf "$P/__pycache__" "$P/_core/__pycache__"

echo "→ 安装地图渲染依赖（pmtiles / mapbox-vector-tile）"
"$ASTRBOT_DIR/.venv/bin/python" -m pip install -q --disable-pip-version-check \
  pmtiles mapbox-vector-tile >/dev/null 2>&1 \
  && echo "   矢量地图依赖已就绪" \
  || echo "   依赖装不上，定位图会退回低清光栅（不影响其它功能）"

if [ "$RELOAD" = "1" ]; then
  echo "→ 热重载"
  "$ASTRBOT_DIR/.venv/bin/python" - "$ASTRBOT_DIR" "$PLUGIN" <<'PY' || echo "   热重载失败，请到面板点一次「重载插件」（不影响已安装的文件）"
import json, sys, time, urllib.request, hmac, hashlib, base64
root, plugin = sys.argv[1], sys.argv[2]
cfg = json.load(open(root + "/data/cmd_config.json", encoding="utf-8-sig"))
d = cfg.get("dashboard", {}) or {}
port = d.get("port", 6185)
user = (d.get("username") or "astrbot")
secret = d["jwt_secret"].encode()

def b64(b): return base64.urlsafe_b64encode(b).rstrip(b"=")
h = b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
p = b64(json.dumps({"username": user, "exp": int(time.time()) + 600}, separators=(",", ":")).encode())
sig = b64(hmac.new(secret, h + b"." + p, hashlib.sha256).digest())
tok = (h + b"." + p + b"." + sig).decode()
req = urllib.request.Request(
    f"http://127.0.0.1:{port}/api/v1/plugins/{plugin}/reload",
    data=b"{}", method="POST",
    headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"})
print("   " + urllib.request.urlopen(req, timeout=90).read().decode()[:120])
PY
fi

echo "→ 完成：$PLUGIN $NEWVER（耗时 $(( $(date +%s) - T0 )) 秒）"
echo "   备份：$BK"

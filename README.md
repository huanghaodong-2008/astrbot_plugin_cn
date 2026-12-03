# CNTIR查询 · AstrBot 插件

CNTIR（欧洲卡车模拟2 联机平台）数据查询插件。纯查询，不含群管，回复一律图片卡片。

- 作者：商洛　·　交流群：**573384844**
- 版本：1.7.0　·　数据来源：https://cntir.ltchedui.com
- 适配：AstrBot 4.x（aiocqhttp / OneBot11）

---

## 一、安装

任选一种，装完**重启一次 AstrBot**：

1. 后台「插件市场」搜 `astrbot_plugin_cn` 点安装；
2. 「从链接安装」填 `https://github.com/huanghaodong-2008/astrbot_plugin_cn`（国内报「插件校验失败」就选镜像 `https://hk.gh-proxy.com`）；
3. 下载 zip 后「从文件安装」。

装好后群里发 **菜单** 或 **cn帮助**，能出图片卡片就说明通了。

---

## 二、指令（28 条）

指令不用带 `/`，`@机器人` 或直接发都行。

**平台**　状态 · 服务器 · 在线 · 地图 · 检测开服
**车队**　车队 · 车队排名 · 车队详情 ID · 找队 关键词 · 我的车队
**内容**　活动 · 活动详情 ID · 公告 · 新闻 · 新闻 序号 · 团队 · 规则 · 更新
**玩家**　查询 ID或名字 · 绑定 CN编号 · 我的 · 解绑
**工具**　计算 算式 · 签到 · 签到榜 · 运势 · 喜报

- **检测开服**：和上一次比对，告诉你新开/关了几个，附当前开服名单。
- **喜报**：按当前注册人数直接生成一张喜报图（测试用，不改里程碑状态）。

---

## 三、配置

后台 → 插件 → CNTIR查询 → 配置：

| 项 | 说明 |
|---|---|
| `image_mode` | 回复出图（默认开） |
| `bot_name` | 卡片落款名字 |
| `allow_all_groups` / `group_whitelist` | 全群可用 / 只在这些群可用 |
| `api_base` / `cache_ttl` | 接口地址与缓存秒数 |
| `milestone_enabled` | 注册人数喜报开不开 |
| `http_api` | 备用发送通道，一般不用改 |

回复默认走 AstrBot 已连上的 aiocqhttp，**不需要 3000 端口**。

---

## 四、数据在哪

全部在 `<AstrBot>/data/plugin_data/astrbot_plugin_cn/`：

```
bindings.json      QQ号 → CN 编号
checkin.json       签到
groups.json        见过的群
milestone.json     喜报档位
push_state.json    公告/新闻/开服推送基线
logs/bot.log       日志
```

插件包内**不带任何数据文件**；升级不丢数据，旧版 `_core/data` 会在首次启动时自动迁移。可用环境变量 `CN_DATA_DIR` 指定别的目录。

---

## 五、自动推送

后台每 10 分钟巡检一次，发现变化就推**图片卡片**到群里（`milestone.push_groups` 指定群，不填就用见过的群）：

- 注册人数跨 50 / 100 档 → 喜报卡
- 有新公告 → 公告卡
- 新闻 / 开发日志更新 → 新闻卡
- 开服数量变化 → 服务器卡

没有主动消息权限时，喜报会排队，等群里下一条消息带出去。

---

## 六、常见问题

| 现象 | 处理 |
|---|---|
| 发指令没反应 | 确认插件已启用、已重启；看 `logs/bot.log` 有没有 `[CN]` 行 |
| 只回文字不出图 | 检查 `image_mode` 是否为 true；日志里有没有「图片发送失败」 |
| 后台「功能帮助」没有 CNTIR查询 | 旧版本或没重启，重装 1.7.0 后重启 |
| 群里不 @ 就不理 | AstrBot 顶层 `wake_prefix` 改成 `[""]` |
| 群管指令没反应 | 本插件不含群管，另装群管插件 |

---

## 七、目录结构

```
astrbot_plugin_cn/
├── main.py              # AstrBot 桥接：28 条命令 + 事件翻译
├── metadata.yaml        # 插件元数据
├── logo.png             # 插件图标
├── _conf_schema.json    # 配置表单
├── VERSION              # 1.7.0
├── README.md
└── _core/
    ├── official_main.py # 业务内核：文案、绘图、数据
    ├── shim.py          # OneBot11 传输层
    ├── config.json      # 内核配置
    └── VERSION          # 内核版本
```

---

## 八、更新记录

**1.7.0**

- 新增「喜报」测试指令、「检测开服」增减比对、「更新」查看平台更新日志
- 公告 / 新闻 / 开服变化支持自动推送，和喜报一样发图片卡片
- 整理帮助菜单：按平台 / 车队 / 内容 / 玩家 / 工具分组，砍掉冗余文案
- 交流群 573384844 写进菜单、喜报与版本回复
- 版本号三处同步 1.7.0

**1.6.4**　作者改为 商洛

**1.6.3**　新增插件图标 `logo.png`

**1.6.2**　数据与日志迁到 `data/plugin_data/astrbot_plugin_cn/`（AstrBot Cloud 审核要求）

**1.6.1**　回复改走 AstrBot 已连的 aiocqhttp，不再依赖 3000 端口

---

问题反馈：QQ 群 573384844　·　仓库 https://github.com/huanghaodong-2008/astrbot_plugin_cn

# super-qoder

> **每天 10:00，Qoder 会发 100 Credits；到次日 10:00 没领，就没了。**
> super-qoder 让它变成一件不用你操心的事：装完，托盘常驻，到点自动领。

[![Release](https://img.shields.io/github/v/release/Serennity007/super-qoder?label=release)](https://github.com/Serennity007/super-qoder/releases)
[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D4)]()

**在线体验**：[super-qoder-y92fway1uml.qoder.zone](https://super-qoder-y92fway1uml.qoder.zone) —— 不用安装，点开就能玩演示面板

**三个它替你解决的问题**

1. **记不住时间**——计划任务每天 10:05 起跑 6 次，幂等，不会重复领
2. **切窗口太烦**——面板直接注入 Qoder 侧边栏，不用另外开软件
3. **不知道为啥没领到**——面板写清楚是"本轮已领""服务端无活动"还是"登录态过期"

**它不做什么**：不改官方安装包、不上传任何数据、不碰云端；账号快照与领取记录全部留在本机。

---

给 **Qoder CN** 和 **Qoder（国际版）** 用的每日 Credits 自动领取小工具：读本机客户端的登录态，每天 10:00 窗口一开就自动领；常驻托盘，点一下就能开面板看状态、补领、查记录。

- 双站点：`Qoder CN` + `Qoder`（国际版），各自独立判断
- 自动：Windows 计划任务，10:05 起 6 次尝试，幂等，重复跑不会多领
- 注入：像 WorkDaddy 那样在 **Qoder 侧边栏**加一个 `⚡ super-qoder` 条目，点开是悬浮面板（可拖、可收）
- 托盘：右下角一个图标，左键开面板，右键领取 / 注入 / 开关自动 / 退出，结果气泡提示
- 小窗：面板用 Chrome / Edge 的应用模式打开，独立窗口，没有地址栏和标签页
- 多账号：登录态快照/点切即用/加密导入导出（仿 WorkDaddy）
- 增强：防休眠、快捷短语、输入框插件（短语/暂存）、免打扰、自动续接、色调主题
- 更新：面板一键下载新版 zip 并解压到暂存区；托盘右键可查更新
- 推送：领取失败时发 Webhook / Server 酱到手机
- 只读：只读本机客户端的登录态文件，不上传、不打印 token

> 它不是一个浏览器扩展。Qoder 的领取接口只认桌面端的登录态，官方活动页也写明领取渠道仅限桌面端 / 移动端 / IDE，网页里拿不到可用的凭证，所以做成"本机小工具 + 注入面板 + 托盘"。

---

## 快速开始

**前提**：Windows 10/11、本机已安装并登录 Qoder 客户端（CN 版、国际版有几个装几个）、Python 3.8+。

```powershell
# 1. 进目录，先自检（只读，不领取）
python super_qoder.py doctor

# 2. 一键装好：计划任务 + 开始菜单快捷方式 + 开机自启
powershell -ExecutionPolicy Bypass -File .\install.ps1

# 3. 想立刻看看：托盘图标右键 → 打开面板
```

装完右下角会出现 super-qoder 的图标，开机自动起。想确认托盘能不能用：

```powershell
python super_qoder.py tray --test    # 图标注册成功会弹个气泡，2 秒后自动退出
```

也可以不装任何东西，直接跑命令：

```powershell
python super_qoder.py status      # 今天能不能领
python super_qoder.py claim       # 立刻领一次（幂等）
python super_qoder.py panel --window   # 开小窗
```

---

## 注入到 Qoder 界面

仿 WorkDaddy 的形态：Qoder 左侧导航里多一个 `⚡ super-qoder` 条目（和「扩展 / 更多」同款原生样式），点它在右侧弹出领取面板，可拖、可收。

```powershell
python super_qoder.py inject          # 所有已安装的目标都处理
python super_qoder.py inject --list   # 看有哪些目标、装没装
python super_qoder.py inject --site cn
```

或者直接点托盘菜单里的 **「注入到 Qoder 界面」**。

**扩展新目标**：`%LOCALAPPDATA%\super-qoder\targets.json` 里加一条就能接，不用改代码：

```json
{
  "qwen-office": {
    "label": "千问办公",
    "port": 9363,
    "app_dir": "Qwen Office",
    "exe_name": "Qwen Office.exe",
    "scheme": "qwen-office://"
  }
}
```

- `app_dir`：`%LOCALAPPDATA%\Programs\<app_dir>`，程序在版本子目录里也行（会扫 `.qoder-versions\*` 这类结构）
- `port`：调试端口，别和现有的撞
- `scheme`：页面 URL 前缀，用来在多个页面里认准主界面

侧边栏条目的挂载点目前按 Qoder 的 DOM 结构写死（`nav.px-2.pb-2` 里那组）。别的产品如果 DOM 不一样，注入会返回 `no-anchor`——到时候把结构发我，我加一套选择器。

**怎么实现的**：Qoder 是 Electron 应用，用 CDP（Chrome DevTools Protocol）连进渲染进程，用 `Runtime.evaluate` 往页面里插一个悬浮容器，容器里是本地面板的 iframe。Qoder 的 CSP 里 `frame-src` 放行了 `http://127.0.0.1:*`，所以能直接嵌，UI 和逻辑完全复用，不用重新画一遍。

**要注意的三点**：

1. **会重启客户端一次**。Qoder 平时启动不带调试端口，注入前需要带 `--remote-debugging-port` 重启。脚本会先温和关闭（有窗口发 `WM_CLOSE`，没有就按进程树结束），再用版本目录里的 `Qoder.exe` 带端口启动。有没保存的内容，先手动保存一下。
2. **客户端自动更新后注入会丢**。Qoder 会自己升级并重启，新进程不带调试端口，悬浮窗就没了——重新点一次注入即可。
3. **面板服务要活着**。悬浮窗里嵌的是托盘里的本地面板（`127.0.0.1:47821`），托盘退出了，悬浮窗就白屏。

---

## 托盘

| 操作 | 效果 |
|---|---|
| 左键单击 / 双击 | 打开面板小窗 |
| 右键 | 菜单：打开面板 / 注入到 Qoder 界面 / 立即领取 / 自动领取（勾选）/ 退出 |
| 注入到 Qoder 界面 | 后台把面板挂进 Qoder 窗口，完成/失败都会弹气泡 |
| 立即领取 | 后台线程跑两个站点，结果用气泡通知回显，不会卡界面 |
| 自动领取 | 只影响**下次自动领取要不要领**，不影响计划任务触发；关了以后任务只查询 |
| 退出 | 整个托盘进程退出（HTTP 面板一起停） |

托盘不可用时（受限会话、没有资源管理器）不会硬撑：自动降级成"常驻服务 + 开小窗"，并把原因写进日志。领取本身由计划任务兜底，不受影响。

---

## 面板

| 区域 | 说明 |
|---|---|
| 账号卡片 | 每个站点一张：今日 Credits、状态（已领 / 可领 / 无活动 / 未登录 / 过期待重登）、本轮窗口、登录态到期时间、上次领取 |
| 倒计时 | 可领时显示本轮剩余；已领/无活动时显示距下一轮开启还有多久 |
| 立即领取 | 只在真的可领时点亮；点一下走一次查询 + 领取 |
| 全部领取 | 两个站点依次跑一遍 |
| 自动领取开关 | 与托盘菜单里的勾选是同一份设置 |
| 领取记录 / 运行日志 | 最近 40 条记录和 30 行日志，排错用 |

面板只监听 `127.0.0.1`，启动时生成一次性 token 拼在地址里，API 不带 token 一律 401——本机其它网页没法顺手触发领取。没人用的时候（30 分钟无请求）面板进程会自己退出，不留后台残留。

---

## 命令行

| 命令 | 作用 |
|---|---|
| `python super_qoder.py tray` | 常驻托盘（开机自启用这个） |
| `python super_qoder.py tray --open` | 常驻托盘并立即打开面板 |
| `python super_qoder.py tray --test` | 自检托盘能否注册，2 秒后自动退出 |
| `python super_qoder.py inject` | 把面板注入 Qoder 窗口（必要时重启客户端） |
| `python super_qoder.py inject --no-relaunch` | 客户端已在调试端口上时直接注入 |
| `python super_qoder.py panel` | 打开面板（浏览器标签页） |
| `python super_qoder.py panel --window` | 打开面板（独立小窗） |
| `python super_qoder.py status` | 两个站点状态，`--json` 输出机器可读 |
| `python super_qoder.py claim` | 领取，`--site cn/global` 只领一个，`--quiet` 静默写日志，`--accounts` 按账号快照逐个切换领取 |
| `python super_qoder.py account ...` | 多账号快照：list / bind / use / unbind / export / import |
| `python super_qoder.py awake on\|off` | 防休眠开关 |
| `python super_qoder.py doctor` | 自检登录态、接口、解密能力 |
| `python super_qoder.py install [--dry-run]` | 等同跑 `install.ps1` |
| `python super_qoder.py uninstall [--all]` | 等同跑 `uninstall.ps1` |

双击也能用：`run_tray.cmd` 起托盘，`run_panel.cmd` 开小窗，`claim_now.cmd` 领一次。

---

## 自动领取

`install.ps1` 注册计划任务 **super-qoder 每日领取**，每天在这些时间点跑一次：

```
10:05  10:35  13:05  17:05  21:05  23:55
```

活动按 UTC+8 每天 **10:00** 刷新，窗口持续到次日 10:00。10:05 是主攻，后面几次是兜底——万一起床时没开机、网络没就绪，还有机会补上。接口幂等，已领过的只会返回"已领取"，不会多发。

- 任务以当前用户身份、最小权限运行（**必须**是登录 Qoder 的那个 Windows 账户，否则解不开 DPAPI）
- 错过触发时间会尽快补跑（`StartWhenAvailable`），单次超时 5 分钟
- 每次结果写进 `%LOCALAPPDATA%\super-qoder\claim.log`，一行一条 JSON

`install.ps1` 同时会：

- 在开始菜单放 `super-qoder`（启动托盘并开面板）
- 在启动目录放 `super-qoder`（开机自启托盘），不想自启就加 `-NoAutostart`
- 先跑一次 `status` 自检，读不到登录态会提示

卸载：

```powershell
powershell -ExecutionPolicy Bypass -File .\uninstall.ps1
```

会注销任务、删两个快捷方式、通知托盘退出；加 `-All` 连数据目录一起删。

---

## 原理

两个站点结构一致，只是 API 根和客户端数据目录不同：

| | Qoder CN | Qoder（国际版） |
|---|---|---|
| API 根 | `https://openapi.qoder.com.cn` | `https://openapi.qoder.sh` |
| 客户端数据 | `%APPDATA%\com.qodercn.app*` | `%APPDATA%\com.qoder.app*` |

领取流程：

1. 从 `Local State` 取加密密钥，DPAPI 解出主密钥
2. `auth.v1.dat`：`v10` + 12 字节 nonce + AES-256-GCM 密文，解出会话里的 token
3. `GET /sash/api/v1/me/campaigns` —— 列出活动，筛出 `actionType=CLAIM_BENEFIT` 且当前窗口内、状态 `CLAIMABLE` 的
4. `POST /sash/api/v1/me/campaigns/{campaignId}/claim` —— 逐个领取，正常返回 `status=CLAIMED`

请求头带 `Authorization: Bearer <token>`、`Cosy-ClientType: 10` 和客户端自己的机器标识（`auth.machine-id`）。整个过程不改写任何客户端文件，token 只在内存里用。

**领取资格以服务端为准**：每日 100 Credits 面向试用期、个人付费订阅（专业版 / 高级版 / 旗舰版）和会员卡用户；免费体验版自 2026-11-19 10:00（UTC+8）起不再开放，团队 / 企业订阅不适用。面板显示"本轮服务端未下发活动"就是这个原因，不是工具有问题。

---

## 数据与隐私

| 路径 | 内容 |
|---|---|
| `%LOCALAPPDATA%\super-qoder\state.json` | 自动领取开关、站点、时间点 |
| `%LOCALAPPDATA%\super-qoder\history.json` | 领取历史（最近 300 条） |
| `%LOCALAPPDATA%\super-qoder\claim.log` | 计划任务与托盘的运行日志 |
| `%LOCALAPPDATA%\super-qoder\panel.json` | 面板端口与本次会话 token |
| `%LOCALAPPDATA%\super-qoder\super-qoder.ico` | 托盘 / 快捷方式图标（自动生成） |
| `%LOCALAPPDATA%\super-qoder\accounts\` | 账号快照（DPAPI 原始登录态，别外传） |

- 不联网上传任何东西；除 Qoder 官方接口外不发请求
- 不打印、不落盘 token；日志里只有"成功领取 100 Credits"这类结果
- 写不进 `%LOCALAPPDATA%` 时会自动退到脚本旁的 `.data\`（受限环境用）
- 可用 `SUPER_QODER_HOME` 指定数据目录，`SUPER_QODER_CN_DIR` / `SUPER_QODER_GLOBAL_DIR` 指定客户端数据目录

---

## 和 WorkDaddy 的功能对照

WorkDaddy 是 WorkBuddy 的增强工具，功能很多；这里只搬能在 Qoder 上真跑通的部分。

| WorkDaddy 功能 | super-qoder | 说明 |
|---|---|---|
| 多账号独立备份、点切即用 | ✅ | `account bind/use`，快照存在 `accounts/`，切换会重启客户端 |
| 账号加密导入导出 | ✅ | `account export/import`，PBKDF2(200k) + AES-256-GCM |
| 自动领每日积分 | ✅ | 计划任务每天 6 次，幂等 |
| 面板（账号 / 增强 / 关于） | ✅ | 单页面板：状态卡片 + 领取记录 + 账号快照 + 快捷短语 + 防休眠 |
| 防电脑休眠 | ✅ | `SetThreadExecutionState`，面板开关或 `awake on` |
| 快捷短语 | ✅ | 面板里增删，点一下复制（Qoder 输入框是 React 受控组件，直接注入易被重渲染冲掉） |
| 暂存提示词 | ✅ 纯文本 | 输入框右上角「暂存」，队列存在页面 localStorage，不含图片/附件 |
| 主题 + 壁纸 | ✅ | 5 套色调（滤镜）+ 4 种壁纸（半透明渐变层）；毛玻璃没做 |
| 权限弹窗免打扰 | ✅ 默认关 | 观察 DOM，命中「允许/同意/确认」自动点；有风险，自己决定开不开 |
| 异常中断自动续接 | ✅ 默认关 | 命中「重试/重新生成」自动点，靠 DOM 观察 |
| 跨账号会话迁移 | ✅ 天然支持 | 查过库结构：`chat_sessions` 37 个字段里**没有账号归属**，会话存本地，切账号后列表照样在，直接接着开就是新账号在跑 |
| 模型管理 | ✅ | 通过 CDP 打开模型弹层：读列表（13 个）+ 精确点选切换，改完自动关闭弹层 |
| 输入框内嵌按钮 | ✅ | 注入到 `.chat-composer` 右上角，随 composer 重渲染自动重挂 |

---

## 会话（只读）

面板「增强」区点「刷新会话」：直接读 `main.sqlite` 的 `chat_sessions`，列出最近会话和消息数，点「导出」把整段会话（含 `payload_json` 原文）存成 JSON 到数据目录。

命令行同样可用：

```powershell
python super_qoder.py sessions list --limit 20
python super_qoder.py sessions export <会话id> --path .\s.json
```

> 只读：不会写库。
>
> **关于跨账号迁移**：我查了 `chat_sessions` 的全部 37 个字段（`session_id / title / cwd / workspace_id / model / extra_json / execution_target_json`…），**没有任何账号/uid 归属字段**。也就是说会话本来就存在本地库里，不在账号名下——切账号（换登录态）后会话列表照样在，打开就由新账号继续跑。WorkDaddy 要"复制会话"是因为 WorkBuddy 那边会话跟账号绑；Qoder 这边不需要复制，所以这项按"天然支持"处理，不写库。

## 模型

面板「增强」区点「读取列表」：后台通过 CDP 点开 Qoder 的模型弹层、抓取列表再关掉，不会打断你。

- 列表能读到 13 个模型和当前选择
- 点列表里的模型直接切换，实测 `Qwen4-Max 高 ↔ Qwen3.8-Flash` 往返都生效
- 点选走的是 `div[role=menuitem]` 里的 `span[data-model-label]` 精确匹配，不是按文本碰运气

## 主题

面板「增强」区的主题条，点一下就对运行中的客户端生效，不用重启：

| 预设 | 效果 |
|---|---|
| 默认 | 恢复 Qoder 原色 |
| 极光紫 | `hue-rotate(120deg) saturate(1.15)` |
| 深海青 | `hue-rotate(165deg) saturate(1.12)` |
| 暖阳 | `hue-rotate(-55deg) saturate(1.18)` |
| 灰阶 | `saturate(0) contrast(1.02)` |

> 做法是对 `#root` 加 CSS 滤镜——Qoder 的颜色变量是哈希命名（`--q59ee89` 这种）且大量走渐变/透明，逐变量替换太脆；滤镜方案不碰布局、随时可回退。毛玻璃和自定义壁纸还没做（需要改面板透明度，风险更高）。

## 更新与推送

**一键更新**：关于页「下载更新」→ 拉最新 Release 并解压到 `update\staged\`；「应用更新」→ 托盘自动退出、脱离的助手覆盖文件、自动重启。两道防护：暂存版本必须更新、程序目录不能有未提交改动。

**托盘检查更新**：右键菜单「检查更新」，气泡直接告诉你「已是最新 v1.6.0」或「发现新版本」。

**失败推送**：面板「失败推送」里填 Webhook（POST JSON：`{source, level, title, message, ts}`）或 Server 酱 SendKey（`SCT...`），勾上启用。只有**领取失败**才推，成功不打扰。

## 领取统计

面板中间多了一块柱状图：近 14 天每天领到多少 Credits，鼠标悬停看当天成功/失败次数；下方一行汇总「成功次数 + 总 Credits + 各站点贡献」。数据直接来自本机领取历史，不联网。

## 关于 / 检查更新

面板底部「关于」：显示当前版本、数据目录，点「检查更新」会查 GitHub 最新 Release 并比较版本号（离线时只报错、不影响其他功能）。

## 壁纸

主题条下面还有一排壁纸：无 / 极光 / 暖霞 / 森雾。做法是往页面塞一个 `position:fixed; pointer-events:none` 的半透明渐变层（`z-index` 低于我们的面板），不吃点击、不挡操作，随时切回「无」。

> 毛玻璃没做：需要把 Qoder 各层表面的背景改成半透明，层级太多，改坏会很难看。

## 输入框插件与自动化

面板「增强」区四个开关，改完会自动把运行中的客户端重注入一遍：

| 开关 | 效果 |
|---|---|
| 快捷短语 | 输入框右上角多一个「短语」按钮，点开选一条插入光标处 |
| 暂存草稿 | 多一个「暂存」按钮：一键把当前输入存进队列，随时恢复/删除，带角标计数 |
| 免打扰 | 自动点掉「允许 / 同意 / 确认」类权限按钮（默认关） |
| 自动续接 | 出现「重试 / 重新生成」时自动点（默认关） |

> 暂存只存纯文本（存在页面 localStorage），图片/附件不跟；免打扰和自动续接靠 DOM 观察，Qoder 改版后选择器可能失效。

## 多账号

![增强区](docs/tools.png)

Qoder 同一时刻只保存一个账号的登录态，所以做法是「快照 + 换文件 + 重启」：

```powershell
python super_qoder.py account bind work      # 把当前登录态存成 work
python super_qoder.py account list
python super_qoder.py account use work       # 切过去（会重启客户端）
python super_qoder.py account unbind work
python super_qoder.py account export --path .\accounts.json --password 你的密码
python super_qoder.py account import --path .\accounts.json --password 你的密码
```

面板的「增强」区也能做绑定/切换/删除，以及快捷短语和防休眠。

> 快照里是 DPAPI 加密的原始登录态，换电脑导入后仍需重新登录（DPAPI 密钥跟 Windows 用户绑定）；导出文件本身另有 AES-256-GCM 加密。

---

## 常见问题

**托盘图标不出现？**
先跑 `python super_qoder.py tray --test`：提示"托盘不可用"说明当前会话不允许注册通知区域图标（受限账户 / 资源管理器没起来），换成桌面登录会话再试；能通过但还是看不到，点任务栏的 `^` 展开隐藏图标即可。

**小窗为什么是浏览器？**
用的是 Chrome / Edge 的 `--app=` 应用模式：没有地址栏、没有标签页、独立窗口，但内核还是浏览器。没装这两个浏览器时会退回默认浏览器标签页。

**国际版一直显示"本轮服务端未下发活动"？**
正常。是否下发由服务端按账号决定，不少账号确实收不到这个活动（Qoder 论坛上有一堆同类反馈）。CN 能领、国际版领不到时，工具会如实显示，不会报错。

**"登录态已过期"？**
打开对应客户端重新登录一次即可。本工具不会自己刷新 token，避免和客户端抢刷新令牌。

**注册计划任务报"拒绝访问"？**
用登录 Qoder 的同一个 Windows 账户，以管理员身份重跑 `install.ps1`。任务本身仍以普通权限运行。

**面板上"账号"只显示"已登录"？**
客户端 `auth.v1.dat` 里的 token 是短字符串，不含邮箱 / 昵称，本工具不去翻客户端的聊天数据库猜账号。要确认是哪个账号，看一眼客户端里当前登录的那个就行。

**能同时管多个账号吗？**
一个站点对应一个客户端登录态，同时只能有一个。要换账号，在客户端里切号后重开面板即可。

**端口 47821 被占用？**
会自动往后试到 47840，实际端口打印在终端里。

**注入了但 Qoder 侧边栏里没有 super-qoder？**
先确认托盘在跑（`tasklist | findstr pythonw`），再重新点一次「注入到 Qoder 界面」。注入成功后左侧导航（最近任务下方、Repo Wiki 上方）会出现 `⚡ super-qoder`，点它才是面板。

**Qoder 更新后悬浮窗消失了？**
客户端自动升级会重启进程、丢掉调试端口，属于已知限制，重新注入一次即可。

---

## 目录结构

```
super-qoder/
├─ super_qoder.py      # 命令行入口
├─ skq/
│  ├─ auth.py          # 读本机登录态（DPAPI + AES-GCM）
│  ├─ api.py           # 活动查询与领取
│  ├─ service.py       # 状态汇总、领取编排、历史
│  ├─ store.py         # 设置 / 历史 / 日志
│  ├─ accounts.py      # 多账号快照 / 切换 / 加密导入导出
│  ├─ power.py         # 防休眠
│  ├─ watcher.py       # 注入守护（每 20 秒补一次侧边栏条目）
│  ├─ panel.py         # 本地 HTTP 面板 + 小窗启动
│  ├─ tray.py          # Win32 托盘（ctypes，零依赖）
│  ├─ cdp.py           # 极简 WebSocket + CDP 客户端（零依赖）
│  ├─ inject.py        # 把面板注入 Qoder 窗口
│  └─ icons.py         # 图标生成（ICO / PNG）
├─ web/                # 面板前端（原生 HTML/CSS/JS，无外链）
├─ docs/               # 截图
├─ install.ps1 / uninstall.ps1
├─ run_tray.cmd / run_panel.cmd / claim_now.cmd
└─ README.md
```

---

## 免责声明

非官方工具，与 Qoder / 阿里云无隶属关系。接口行为来自客户端与公开实现，服务端改版就可能失效。请自行遵守 Qoder 服务条款，风险自负。

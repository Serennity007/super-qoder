# super-qoder 交接文档

> 写给接手的人（或 AI IDE，如 Antigravity）。读完这一份，你应该能：跑起来、改得动、知道哪里是坑、知道还剩什么没做。
>
> 最后更新：2026-12-08 · 版本 v1.8.0 · HEAD `687b1ae`

---

## 1. 这是什么

super-qoder 是一个 **Windows 桌面增强工具**，围绕「Qoder 每天领 100 Credits」这件事：

- 常驻系统托盘
- 通过 CDP 把面板注入到 Qoder 客户端侧边栏
- 每天 10:00 窗口开启时自动领取（Qoder CN / 国际版各自判断）
- 一批增强功能：多账号快照、快捷短语、免打扰、自动续接、主题、壁纸、模型管理、失败推送、更新

另有一个**静态官网 + 可交互演示**（`site/index.html`），部署在 Qoder Sites 上，用于 2026 Qoder 高校创造力大赛。

## 2. 地址与位置

| 用途 | 地址 |
|---|---|
| 仓库 | https://github.com/Serennity007/super-qoder |
| 最新 Release | https://github.com/Serennity007/super-qoder/releases/tag/v1.8.0 |
| 线上官网（Qoder Sites） | https://super-qoder-y92fway1uml.qoder.zone |
| 开发目录（当前） | `C:\Users\ztl\AppData\Local\Temp\DeepSeek-Harness-Check\super-qoder` |
| 安装目录（正式） | `%LOCALAPPDATA%\Programs\super-qoder` |
| 数据目录 | `%LOCALAPPDATA%\super-qoder` |
| 本机面板端口 | `127.0.0.1:47821`（占用则递增到 47840） |
| Qoder CDP 端口 | 9361（国际版）/ 9362（CN） |

> ⚠️ 开发目录在 `Temp` 下，会被清理。**接手第一件事：把仓库 clone 到稳定路径**，别在 Temp 里继续开发。

## 3. 环境

- Windows 10/11
- Python 3.8+（本机 3.11.9，`C:\Users\ztl\AppData\Local\Programs\Python\Python311`）
- 可选：`cryptography`（有则用 AES-GCM 解登录态，没有则回退系统 CNG）
- Qoder 客户端需已登录（CN 版 / 国际版，有几个装几个）
- Node 仅用于 `node --check web/app.js`，运行时不依赖

## 4. 目录结构

```
super-qoder/
├─ super_qoder.py          # CLI 入口：panel/tray/status/claim/account/inject/sessions/awake/doctor/install/uninstall
├─ skq/
│  ├─ auth.py              # 读客户端登录态（DPAPI + AES-256-GCM）
│  ├─ api.py               # 活动查询与领取（openapi.qoder.com.cn / .sh）
│  ├─ service.py           # 状态汇总、领取编排、历史、统计
│  ├─ store.py             # 设置/历史/日志/面板会话（%LOCALAPPDATA%\super-qoder）
│  ├─ panel.py             # 本地 HTTP 面板 + 小窗启动 + 各 /api 路由
│  ├─ tray.py              # Win32 托盘（ctypes Shell_NotifyIcon，零依赖）
│  ├─ cdp.py               # 极简 WebSocket + CDP 客户端（RFC 6455 子集）
│  ├─ inject.py            # 把面板注入 Qoder 窗口（含侧边栏条目、输入框插件、主题、壁纸）
│  ├─ watcher.py           # 注入守护：每 20 秒补一次
│  ├─ accounts.py          # 多账号快照 / 切换 / 加密导入导出
│  ├─ power.py             # 防休眠（SetThreadExecutionState）
│  ├─ uia.py               # 模型列表与切换（CDP 点弹层）
│  ├─ sessions.py          # 会话只读（main.sqlite）
│  ├─ notify.py            # 失败推送（Webhook / Server 酱）
│  ├─ updater.py           # 一键更新：下载 / 解压 / 覆盖 / 自重启（带防护）
│  ├─ update.py            # 版本检查（GitHub Releases）
│  ├─ stats.py             # 领取统计（近 14 天聚合）
│  └─ icons.py             # 图标生成（ICO/PNG，纯 Python 画）
├─ web/                    # 面板前端：index.html / style.css / app.js（原生，无外链）
├─ site/index.html         # 参赛官网（单文件，Qoder Sites 部署）
├─ docs/                   # 截图（panel.png / tools.png / contest/*）
├─ install.ps1             # 计划任务 + 开始菜单 + 桌面 + 开机自启
├─ uninstall.ps1           # 卸载（-All 连数据一起删）
├─ run_tray.cmd / run_panel.cmd / claim_now.cmd
└─ .github/workflows/      # ci.yml（push/PR 自检）、release.yml（打 tag 自动发布）
```

## 5. 快速跑起来

```powershell
# 1. 自检（只读，不领取）
python super_qoder.py doctor

# 2. 打开面板（浏览器）
python super_qoder.py panel

# 3. 托盘（常驻）
python super_qoder.py tray

# 4. 装系统集成（计划任务 + 三个快捷方式）
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

## 6. 核心实现要点

### 6.1 登录态读取（`skq/auth.py`）

Qoder 是 Electron 应用，登录态落在 `%APPDATA%\com.qodercn.app.stable\`（CN）和 `com.qoder.app.stable\`（国际版）：

- `Local State` → `os_crypt.encrypted_key`（DPAPI 保护的 AES 主密钥）
- `auth.v1.dat` → `v10` + 12 字节 nonce + AES-256-GCM 密文 → JSON，取 `token`

只读，不改写，不打印 token。token 是短字符串（非 JWT），拿不到账号邮箱。

**接口**：
```
GET  {base}/sash/api/v1/me/campaigns
POST {base}/sash/api/v1/me/campaigns/{campaignId}/claim
```
CN base = `https://openapi.qoder.com.cn`，国际版 = `https://openapi.qoder.sh`。
请求头需 `Authorization: Bearer <token>`、`Cosy-ClientType: 10`、`Cosy-MachineId`（取自 `auth.machine-id`）。

### 6.2 UI 注入（`skq/inject.py`）

1. 带 `--remote-debugging-port=936x` 启动客户端（直接跑 `.qoder-versions\<ver>\Qoder.exe`，不是 Launcher）
2. 用 `skq/cdp.py` 连页面，`Runtime.evaluate` 注入
3. 注入内容：侧边栏条目（`#super-qoder-nav`，克隆原生条目的 Tailwind class）+ 悬浮面板容器（iframe 指向本地 HTTP 面板）+ 输入框插件 + 主题/壁纸
4. `Page.addScriptToEvaluateOnNewDocument` 保证刷新后自动恢复；`skq/watcher.py` 每 20 秒补一次

Qoder 的 CSP 允许 `frame-src http://127.0.0.1:*`，所以面板用 iframe 复用，逻辑不用重写。

### 6.3 面板（`skq/panel.py` + `web/`）

- `ThreadingHTTPServer` 只绑 `127.0.0.1`，启动生成随机 token 拼在 URL
- 所有 `/api/*` 校验 `X-SQ-Token` 头 + Origin
- 路由：`state / settings / claim / accounts / phrases / enhance / keep-awake / models / sessions / about / update / notify / theme / wallpaper / quit`
- 无请求 30 分钟自动退出（托盘模式关闭该行为）

### 6.4 托盘（`skq/tray.py`）

纯 ctypes：`RegisterClassExW` → `CreateWindowExW` → `Shell_NotifyIconW` → 消息循环。
菜单：打开面板 / 注入到界面 / 检查更新 / 立即同步界面 / 查看统计 / 立即领取 / 自动领取 / 退出。

### 6.5 自动更新（`skq/updater.py`）

下载 Release zip → 解压到 `%LOCALAPPDATA%\super-qoder\update\staged` → 写一个脱离的 Python 助手脚本，等当前进程退出后复制文件并重启托盘。

**两道防护（务必保留）**：
1. 暂存版本必须 **大于** 当前版本，否则拒绝
2. 程序目录 `git status --porcelain` 有未提交改动时拒绝

## 7. 已实现 / 未实现

| 功能 | 状态 |
|---|---|
| 自动领取（CN + 国际版，幂等） | ✅ |
| 托盘常驻 + 右键菜单 | ✅ |
| 侧边栏注入 + 悬浮面板 + 20s 守护 | ✅ |
| 多账号快照 / 切换 / 加密导入导出 | ✅ |
| 输入框插件（快捷短语 / 草稿暂存） | ✅ 文本级 |
| 免打扰（自动点权限弹窗） | ✅ 默认关 |
| 异常中断自动续接 | ✅ 默认关 |
| 防休眠 | ✅ |
| 主题（5 套）+ 壁纸（4 种） | ✅ |
| 模型管理（列表 + 切换） | ✅ |
| 会话只读（列表 / 导出 JSON） | ✅ |
| 失败推送（Webhook / Server 酱） | ✅ |
| 领取统计柱状图 | ✅ |
| 关于 + 检查更新 + 一键更新 | ✅ |
| **无感登录新账号** | ⚠️ 代码在（检测登录态变化自动快照），**没做真实双账号验证** |
| **暂存附件** | ❌ 只存文本，拿不到附件真实路径 |
| **毛玻璃** | ❌ 需改各层表面透明度，风险大于收益，暂不做 |
| **跨账号会话迁移** | ✅ 实测不需要：`chat_sessions` 无账号归属字段，会话本就本地共享 |

## 8. 踩过的坑（别再踩）

| 坑 | 现象 | 解法 |
|---|---|---|
| `ELECTRON_RUN_AS_NODE=1` | Qoder 被当 Node 启动，秒退 | 启动前从环境变量里剔除 |
| PowerShell `$Pid` 是保留变量 | 脚本参数无效、逻辑错乱 | 换名 `$TrayPid` |
| `creationflags` 互斥 | `DETACHED_PROCESS\|CREATE_NEW_CONSOLE` → WinError 87 | 只用一个 |
| Python `%` 格式化 | 渐变 `0%` 撞上 `%` 格式化，注入报 `not enough arguments` | 模板里避免 `%` 或写 `%%` |
| Tailwind 类名带点 | `div.space-y-0.5` 选择器非法 | 用 `div[class~="space-y-0.5"]` |
| 模型弹层 | `.click()` 打不开；弹层异步挂载 | 派发完整指针事件 + 等 1 秒再找新增 body 子节点 |
| 弹层残留 | 失败路径没关菜单，下次检测不到新节点 | 每次先按 Esc 收干净 |
| `git` 全局代理 | 指向 `127.0.0.1:7890`，代理没开时 push 失败 | `git -c http.proxy= -c https.proxy= ...` |
| 自动更新覆盖工作区 | 测试时用旧版包覆盖了未提交代码（曾导致一次错误 Release） | 两道防护 + 先 commit 再测 |
| Qoder 自动更新 | 重启后丢 `--remote-debugging-port`，注入消失 | 托盘「注入到界面」重新注入 |

## 9. 常用命令

```powershell
python super_qoder.py status                 # 两个站点状态
python super_qoder.py claim                  # 立即领取
python super_qoder.py claim --accounts       # 按账号快照逐个切换领取（会重启客户端）
python super_qoder.py account list           # 账号快照
python super_qoder.py account bind work      # 备份当前登录态
python super_qoder.py account use work       # 切换（会重启客户端）
python super_qoder.py inject --list          # 可注入目标及安装状态
python super_qoder.py inject                 # 注入面板
python super_qoder.py sessions list          # 会话只读
python super_qoder.py awake on               # 防休眠
python super_qoder.py doctor                 # 自检
```

数据目录：`%LOCALAPPDATA%\super-qoder\`
- `state.json`（设置）· `history.json`（领取历史）· `claim.log`（日志）
- `panel.json`（端口/token）· `accounts/`（账号快照）· `update/`（更新暂存）

## 10. 发布流程

```powershell
# 1. 改代码
python -m compileall -q skq super_qoder.py
node --check web/app.js

# 2. 提交推送
git add -A
git -c http.proxy= -c https.proxy= commit -m "feat: xxx"
git -c http.proxy= -c https.proxy= push origin main

# 3. 打 tag 触发自动发布（Actions 会打包 zip 并创建 Release）
#    记得先把 skq/__init__.py 的 __version__ 改掉
git tag v1.9.0
git -c http.proxy= -c https.proxy= push origin v1.9.0
```

## 11. 建议的下一步

1. **补齐无感登录的真实闭环**：需要第二个 Qoder 账号登录一次，验证「检测到登录态变化 → 自动快照 → 可切换」。
2. **官网升级成数据看板**：把 `site/index.html` 的示例数据换成「导入桌面工具导出的 JSON → 真实积分曲线与到期提醒」。
3. **暂存附件**：研究 Qoder 输入框附件的内部状态，能拿到路径后扩展 `showStash`。
4. **代码结构**：`skq/inject.py` 的 JS 是内嵌字符串，可以考虑拆成 `web/inject.js` 由构建时读入，便于维护。
5. **测试**：目前没有自动化测试，`auth`/`api`/`stats` 这几块纯函数很适合先补。

## 12. 交接检查清单

- [ ] 仓库 clone 到稳定路径，`python super_qoder.py doctor` 通过
- [ ] `python super_qoder.py panel` 能打开面板
- [ ] 本机已登录 Qoder 客户端，`status` 能读到活动
- [ ] 桌面 / 开始菜单 / 启动项三个快捷方式指向 `%LOCALAPPDATA%\Programs\super-qoder`
- [ ] 计划任务 `super-qoder 每日领取` 存在且 Ready
- [ ] 知道自动更新的两道防护，别关掉

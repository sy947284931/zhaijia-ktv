<div align="center">

# 🎤 宅家KTV by沈七

**原「麦动KTV 桌面版」的自定义增强版 · 同云端曲库（71 万首）的 Windows 桌面点歌播放器**

基于 [麦动KTV 桌面版](https://github.com/jj5437-commits/maidong-ktv-windows) 修改 · 原作者 [杨家三郎](https://github.com/ktv668899/maidong-ktv)

本仓库：[sy947284931/zhaijia-ktv](https://github.com/sy947284931/zhaijia-ktv)

</div>

> ⚠️ **声明**：本项目是个人学习、非商用的衍生修改版，**完全免费、开源、禁止商用**。
> 按原许可证要求，保留原作者署名与原项目地址（见文末「致谢与许可证」）。
> 曲库与歌曲源与原版一致，均来自原「麦动KTV」项目。

## 🌟 本版增强（宅家KTV by沈七）

在麦动KTV 桌面版 v1.5.7 基础上新增 / 改进（版本号 `1.5.7-custom`，不参与上游自动更新，避免自定义功能被覆盖）：

### 1. 「歌单导入」页签 —— 网易云 / QQ音乐 / 酷狗 / 汽水音乐

- **扫码登录**：选平台 → 点「扫码登录」→ 用对应手机 App 扫码并确认，自动读取该账号的歌单列表
- **分享链接导入**：不登录也能用。粘贴四大平台的歌单分享链接 / 分享口令 → 点「导入歌单」
- **多用户、多账号管理**：同一平台可登录多个账号，不同平台可共存；数据存在
  `%LOCALAPPDATA%\MaidongKTVWin\playlists.db`（按「用户 → 歌单」「🔗 链接导入的歌单」分组）
- **按用户折叠 / 展开**：点击左侧用户名（或「链接导入的歌单」分组行）即可折叠/展开其下的歌单，
  名字前有 `▾ / ▸` 箭头和歌单数；歌单太多时点左下角「折叠全部」一键收起，方便在多个用户之间切换；
  折叠状态写入配置，下次打开保持；定位到被折叠分组里的歌单时会自动展开该分组
- **曲库自动匹配**：导入后自动把歌单曲目与 71 万首曲库匹配，右侧列表标出「✓ 可点播 / 未收录」；
  双击或点「点歌」「立即播放」直接加入已点列表；「全部点歌（可点播）」一键把整张歌单加入排队
- **右键管理**：歌单可刷新歌曲、重命名、删除；用户可刷新歌单列表、删除（只删本软件记录，不影响音乐 App 账号）
- **网易云扫码已升级 eapi 加密协议 + `type=3`**（旧的明文扫码接口已过时）；若账号被风控（如返回 `8821`），
  可用「Cookie 登录」备用：浏览器登录 `music.163.com` 后按 F12，从任意请求的请求头复制整段 Cookie
  （必须包含 `MUSIC_U=...`）粘贴即可

> 说明：四平台接口来自公开网页端 / 客户端接口，官方改版后可能失效；匹配按「歌名 + 歌手」启发式判断，
> 曲库没有原唱但收了翻唱版时，会匹配到翻唱版并标为「✓ 可点播」。

### 2. 「我的缓存」页签 —— 右键管理缓存歌曲

- 缓存表右键菜单：**▶ 立即播放 / ＋ 点歌 / 🗑 从缓存删除 / 📂 打开所在文件夹 / 复制歌名**
- 支持按住 **Ctrl / Shift 多选** 后批量删除（多选时菜单显示「从缓存删除选中的 N 首」），表下方也有「删除选中缓存」按钮
- 删除前二次确认并提示可释放空间；同名 `.lrc` 歌词一并删除；删除正在播放的歌会先停止播放

### 3. 界面美化

- **按钮皮肤重做**：四套皮肤（深色金 / 浅色 / 护眼绿 / 深蓝）的按钮统一为渐变底 + 圆角 + 悬停/按下/焦点态
- **全屏播放信息浮层**：F11 全屏时顶部显示「▶ 正在播放 / ⏭ 下一首 + 当前歌词字幕」的半透明浮层，
  鼠标穿透不挡画面，随控制条 3 秒静止一起隐藏

### 4. 与原版的数据兼容

- 数据目录沿用 `%LOCALAPPDATA%\MaidongKTVWin\`（`muse.db` 曲库、`cloud-song\` 缓存、`config.json`、
  `played_history.json`、`playlists.db` 歌单），从麦动KTV 升级过来**原有缓存歌曲、已点列表、配置全部沿用不丢**
- 版本号带 `-custom` 后缀，程序会跳过上游自动更新，不会被覆盖回原版

## 📸 软件截图

> 截图来自原「麦动KTV 桌面版」，本版界面在此基础上增加了「歌单导入」页签与缓存右键菜单。

### 主界面与播放

![宅家KTV主界面与播放](docs/screenshots/01-main-playing.svg)

### 歌手分类筛选

![宅家KTV歌手分类筛选](docs/screenshots/02-singer-categories.svg)

### 四套皮肤

![宅家KTV四套皮肤](docs/screenshots/03-skins.svg)

### 播放画面分离

![宅家KTV播放画面分离](docs/screenshots/04-detached-video.svg)

## ✨ 原版功能（继承自麦动KTV 桌面版）

- **71 万首云端曲库**：首次启动自动下载曲库索引，之后搜歌点歌即下即唱
- **搜歌**：歌名 / 歌手 / 拼音首字母（如 `PA`）；歌手页签可搜歌手、按歌手列歌点歌
- **原唱 / 伴唱切换**：双音轨歌曲自动切轨；单音轨按声道切换（设置里可改声道模式）
- **全屏播放**：控制条「全屏」按钮 / F11 / 双击画面切换，Esc 退出；控制条鼠标静止自动隐藏
- **续播**：已点列表与播放进度自动保存，每次打开从上次歌曲和进度继续
- **闲置自动随机播放**：没人点歌、当前也没在播时，闲置 60 秒后自动从已点过的歌曲里随机播一首
- **皮肤**：深色金 / 浅色 / 护眼绿 / 深蓝四套，设置里切换，立即生效
- **歌手分类**：港台男 / 港台女 / 内地男 / 内地女 / 组合 / 外国 / 热门 / 其他·未分类
- **播放画面分离**：控制条「分离画面」可把视频画面独立成悬浮窗口，关掉即合回主窗口
- **本地曲库**：设置里填本地 MV 文件夹自动扫描入库（独立 `local.db`），「本地」页签搜歌点歌
- **历史记录**：「历史」页签按播放时间倒序显示播过的歌（云端/本地都记），双击或点「点歌」加入已点
- **歌词同步**：同名 `.lrc` 文件放进歌曲缓存目录即可同步显示（MV 画面自带字幕）
- **曲库下载断点续传**、**深色 KTV 风界面**等

## 🚀 使用

### Windows

1. 下载 [Releases 发布页](https://github.com/sy947284931/zhaijia-ktv/releases/latest) 的 `ZhaijiaKTV-byShenQi-v1.5.7-custom-r7.exe`（即「宅家KTV by沈七」）
2. 双击运行。若本机之前装过麦动KTV，会直接沿用 `%LOCALAPPDATA%\MaidongKTVWin\` 里的曲库、缓存与歌单；
   新机器首次启动会提示下载曲库（约 430MB，解压后约 1GB）
3. 搜歌 → 点歌 → 开唱；想导入自己的歌单 → 切到「歌单导入」页签

> 歌曲缓存默认在 `%LOCALAPPDATA%\MaidongKTVWin\cloud-song\`，设置里可改目录。
> 歌单数据在 `%LOCALAPPDATA%\MaidongKTVWin\playlists.db`。
> 自测：`宅家KTV by沈七.exe --selftest`，日志在 `%LOCALAPPDATA%\MaidongKTVWin\logs\selftest.log`

### macOS（Apple Silicon）

本自定义增强目前以 Windows 版为主构建与验证；macOS 版功能同上游，请到
[麦动KTV 桌面版](https://github.com/jj5437-commits/maidong-ktv-windows) 获取。

> ⚠️ 歌曲源有按出口 IP 的试用窗口风控，取址失败时程序会明确提示，稍后再试即可；
> 源站协议变更时需更新取址配置（见 `maidong_core.py` 顶部常量）。

## 📝 更新记录

**v1.5.7-custom · 汽水音乐 2046 二次验证闭环（r7）**：
- **根因**：手机确认后服务端返回 `error_code=2046「为保障你的账号安全，请完成二次验证」`（新设备登录保护，旧代码直接报错放弃）。官方 PC 客户端会弹出官方二次验证组件（短信/身份验证），用户在同一浏览器会话里完成后带原决策的 `biz_params` + `isResend=true` 重发 `check_qrconnect` 换取登录态
- **签名页窗口化**：`qishui_signer.py` 由无头模式改为普通窗口（平时放在屏幕外 `-32000,-32000`，不打扰使用；换成官方 SodaMusic UA、关闭 `navigator.webdriver`）；新增 `start_second_verify / mfa_state / show_window / hide_window / cancel_second_verify`，在安全页里调用随包附带的官方验证组件（`window.__qishuiSecondVerify`）并把窗口移到屏幕中央供用户操作，完成后自动移回屏幕外
- **适配器**：遇到 2046 自动显示验证窗口并提示「需要安全验证：请在打开的浏览器窗口中完成身份验证」；轮询期间只读本地窗口状态、不重复打接口；用户完成后自动带 `biz_params` 与 `isResend=true` 重发确认，重发仍 2046 会再次弹出验证窗口；取消/关闭窗口/组件加载失败给出明确报错并收起窗口；`biz_params` 兼容对象 / JSON 串 / 查询串三种形态
- **请求更贴近官方**：取码与轮询带页面采集的真实浏览器指纹 `account_sdk_source_info` 与 `x-tt-trace-id`（之前是占位值 `00`）
- 冒烟测试新增 14 项（共 206 项全部通过）；无 Chrome/Edge 时仍退回纯 HTTP 并提示使用歌单分享链接导入

**v1.5.7-custom · 汽水音乐扫码登录改用官方签名页（r6）**：
- **根因**：日志显示手机扫码后状态能到 `scanned`，但下一次轮询就被 `error_code=7 访问太频繁` 拦住、再也收不到 `confirmed`。汽水 passport 有强风控，纯 HTTP 直发（不带 `a_bogus` 签名）在扫码后会被一路限流；而且参数里的 `qrcode_index_url` 被改写成了 `scan_login`，手机端点确认后服务端永远不会推进到确认态（手机显示登录成功、电脑端一直转圈）
- **签名页**：新增 `qishui_signer.py`——用本机已装的 Chrome/Edge 无头模式开一个隔离页面，加载随包附带的官方安全组件（`qishui_sec/`：`security_host.html` + `bdms.js` 等），把 `get_qrcode` / `check_qrconnect` / 确认回调都交给页面里的 `window.__qishuiRequest` 发出，由官方脚本自动补 `a_bogus`；每个二维码一个独立浏览器上下文（独立 Cookie 罐），登录态直接从该上下文收割；结束/关窗即释放浏览器（不常驻内存）。没有 Chrome/Edge 时自动退回纯 HTTP 兜底
- **二维码内容**：改回服务端下发的 `qrcode_index_url` 原样（`sdk-next` 页）；有签名页后这条路才能走到 `confirmed`
- **限流提示**：`error_code=7` 不再显示「平台繁忙」，按临时限流自动冷却重试并保留已扫码状态（「已扫码，请在手机上确认登录（正在同步登录状态，请稍候…）」）
- 新增 `--qishui-signer-test` 自检参数；冒烟测试 192 项全部通过

**v1.5.7-custom · 修复汽水音乐扫码（r5）**：
- **二维码内容**：改回官方 PC 3.7.0 的专用扫码页 `bff-pc.qishui.com/light/invoke/scan_login`（服务端下发的 `qrcode_index_url` 指向已下线的 `sdk-next` 页，抖音/浏览器打开都是 404）；明确提示用「汽水音乐」App → 搜索页 → 搜索框右侧「扫一扫」
- **轮询风控**：按最新开源实现补齐 passport Web SDK 全套参数与请求头——`msToken`（88 字节 base64url+`==`）、`x-tt-passport-verify-portrait`、`x-tt-passport-trace-id`（每次随机 `biz_trace_id`）、`device_id/install_id/did/iid`、`request_host` 预转义、`is_frontier` 按取码响应原值回传（之前硬编码 `true` 与服务端返回的 `false` 不一致，易被判异常会话）
- **设备身份持久化**：`device_id`(16 位) / `install_id`(15 位) 存到 `MaidongKTVWin\qishui_device.json` 长期复用（之前每张二维码随机生成，被当成新设备，扫码后一路 `error_code=7`）
- **限流冷却**：`error_code=7` 按临时限流处理——冷却 5 秒后再轮询，期间保留「等待扫码/已扫码」状态，不再每 2.8 秒连续打接口把确认窗口打没；同一 token 最小轮询间隔 2.5 秒
- 冒烟测试新增 17 项（共 186 项全部通过）

**v1.5.7-custom · 修复「手机扫码显示登录成功，电脑端没反应」（r4）**：
- **QQ音乐**：之前把腾讯 `ptqrlogin` 的返回码语义写反了——`67` 实际是「已扫码，等待手机确认（二维码认证中）」，旧代码却当成了「二维码已失效」并把轮询停掉，所以手机确认成功后电脑端永远收不到通知。现已按正确语义处理：`66` 未扫码 / `67` 已扫码待确认 / `65` 已失效 / `68` 取消 / `0` 登录成功（并同时参考提示文案兜底）；已扫码后轮询提速到 0.9 秒，接住只出现一次的 `0`；换取音乐登录态时显式携带 `p_skey/uin` 等 Cookie（跨域不依赖 CookieJar 自动带），并合并各步下发的 Cookie
- **汽水音乐**：确认登录后按官方 `redirect_url` 跟一跳（仅允许 `api.qishui.com` / `bff-pc.qishui.com`）收割 `sessionid` 等 Cookie（之前只从响应体找，拿不到就报错）；轮询带上 `x-tt-passport-csrf-token` 与 `Accept: application/json`，间隔调为 2.8 秒防限流；数字状态 `1/2/3/4` 与 `new/scanned/confirmed/expired` 对齐
- 扫码弹窗：状态切换写入日志（`[playlist] qr ... status=...`），方便下次排查
- 冒烟测试新增 14 项（共 169 项全部通过）

**v1.5.7-custom · 修复 QQ音乐 / 汽水音乐 扫码登录（r3）**：
- **QQ音乐**：取码前先按浏览器流程访问 `xlogin` 拿 `pt_login_sig` 会话并在轮询时携带，解决扫码后直接报「二维码已失效（67）」；小尺寸二维码（123px）按整数倍放大显示便于扫码；登录被拒（如 QQ音乐登录设备超限）时不再当成功，改为提示具体原因与处理办法；确认「没换到音乐登录 Cookie」才算成功
- **汽水音乐**：二维码内容改为官方 PC 3.7+ 的 `bff-pc.qishui.com/light/invoke/scan_login` 页（原接口给的 `sdk-next` 页面已废弃，扫码 404），**改用「汽水音乐」App 搜索页的「扫一扫」**（抖音 App 扫无效）；确认后从 `session_cookie` / Set-Cookie 收割 `sessionid` 等登录 Cookie；对 2046（二次验证）、2156（风控）等错误码给出明确提示，并指引改用「导入歌单」粘贴分享链接
- 冒烟测试新增 23 项（共 155 项全部通过）

> 注：r3 里「67 = 二维码已失效」的解读有误，r4 已更正为「67 = 已扫码待确认」。

**v1.5.7-custom（宅家KTV by沈七）**：在麦动KTV 桌面版 v1.5.7 基础上新增：
①「歌单导入」页签——网易云 / QQ音乐 / 酷狗 / 汽水音乐 扫码登录（网易云走新版 eapi 加密协议 +
Cookie 登录备用）或分享链接导入，多用户 / 多歌单管理，用户分组可折叠 / 展开（折叠全部、状态持久化），
曲库自动匹配并标出「✓ 可点播 / 未收录」，双击 / 点歌 / 立即播放 / 全部点歌；
②「我的缓存」管理——缓存表右键菜单（立即播放 / 点歌 / 从缓存删除 / 打开所在文件夹 / 复制歌名），
Ctrl/Shift 多选批量删除、二次确认、连带删同名 `.lrc`、删正在播先停播；
③ 按钮皮肤重做（四套皮肤渐变按钮）、全屏顶部播放信息浮层；版本号带 `-custom` 不参与上游自动更新。

**v1.5.7**：新增本地曲库（Windows 版跟进 Mac 版：设置里填本地 MV
文件夹自动扫描入库，「本地」页签搜歌点歌连播，单音轨伴唱置灰）；
新增历史记录页签（按播放时间倒序，云端/本地都记，双击点歌，可清空，
旧历史自动兼容）；新增软件自动更新（启动后台查 GitHub 新版，弹窗确认
后下载新 EXE 并启动新版，下载带进度可取消、校验大小，设置里可关）；
曲库下载支持断点续传（中断自动重试、重启软件接着下、MD5 校验不过
自动重下，失败提示改大白话）。另：歌曲源主源 2026-12-27 起把任何歌
换成 demo 文件，换同后台入口为新主源并保留后备，取址校验继续挡
公告/demo 地址。

**v1.2（macOS 版）**：与 Windows v1.5.6 同步修复「版本停用公告」
（换新源站、取址校验拒公告、启动清公告污染缓存、下载失败大白话+
自动换源重试+失败跳歌）。另：本地曲库功能首次随 Mac 版公开——
扫描本地 MV 文件夹入库（独立 `local.db`），「本地」页签点歌连播，
单音轨文件伴唱置灰。

**v1.5.6**：修复点歌播出「版本停用公告」。根因：旧歌曲源站陆续失效，
部分源把任何歌曲都换成同一段停用公告文件，取址层又不校验返回地址，
把公告当真歌下载、播放并缓存。修复：主源改电视版当前使用的新源站，
只保留一个实测仍返回真歌的旧源作后备，其余失效/封禁/发公告的旧源
全部去掉；取址结果加校验（文件名必须与歌曲编号一致、拒绝公告域名），
校验不过自动换源且不把该源当成功源；下载回来的文件若正是公告文件
（精确大小命中）直接拒绝并换源重试；启动时自动清理缓存里已被公告
污染的文件。另：下载超时自动换源站重试（最多 3 次），失败提示改
大白话（不再弹技术报错原文），当前歌最终下载不了时自动跳到下一首，
不再弹模态框打断唱歌。

**v1.5.5.1**：修复热门歌手前排脏数据。曲库里 120 位歌手的热度分是
异常满分值，其中既有邓丽君、刀郎、刘德华、伍佰等真热门，也混着
“94836部队”“一生有你”等脏名字，原排序会把这 120 行整组顶在
热门/全部歌手最前面。现改为有效热度排序：普通歌手用原热度分，
异常满分歌手改用本人非异常歌曲的热度汇总封顶；真热门仍在前排，
脏行沉底，有效热度不足的歌手也不再混进“热门歌手”分类。所有歌手
分类下都生效，搜歌和翻页速度不受影响。

**v1.5.5**：闲置自动随机播放已点歌曲（无人点歌时 60 秒后随机播一首已点过的歌，
一点歌立刻切过去）；界面加四套皮肤（深色金/浅色/护眼绿/深蓝，设置里切换）；
歌手页签加分类筛选（港台男/港台女/内地男/内地女/组合/外国/热门/其他·未分类，
按 singers 表真实的 area/type 字段分，热门按热度排前面，库里没有“网络歌手”
标签、分不出的进“其他·未分类”）；播放画面可分离成独立悬浮窗口（可拖动、
改大小，关掉即合回）。只加功能，解密 / 打包 / 大屏布局 / 搜歌提速逻辑未改。

**v1.0（macOS 版）**：macOS 版（Apple Silicon，M4 实测），独立编号从 v1.0 起
（功能与 Windows v1.5.4 对齐）。数据目录改为
`~/Library/Application Support/MaidongKTVWin`，歌曲缓存默认
`~/Movies/MaidongKTV`；mpv 用 Homebrew 的 libmpv（`brew install mpv`），
用 `build_mac.sh` 打 `.app`（onedir）。macOS 专属修复：mpv 的 Cocoa
视频输出在创建/重配置视频链时，VO 线程 `dispatch_sync` 等主线程跑
runloop，而核心线程等 VO 线程，此时主线程再调任何 mpv API 会永久死
锁——改为主线程只读属性观察者缓存，所有 mpv 调用走专用线程执行；
另修冻结包内 libmpv 符号链接重复导致的 ObjC 类重复、构建后重签名。
GUI 冒烟全过：搜歌、点歌播放、切原唱/伴唱、全屏、自动连播、关窗重开
续播（`smoke_test.py`，`SMOKE PASS`）。

**v1.5.4**：搜歌与翻页提速。根因：歌手模式搜索用 EXISTS 关联子查询逐首歌
查歌手（serpro 实测 14 秒/页），某歌手歌曲同理（5.3 秒/页），歌手列表逐行
COUNT（首屏约 1 秒、翻到 50 页 7.6 秒），且每次翻页都重算一次 COUNT（歌名
搜索约 0.2–0.3 秒、分类总数 3.6 秒）。修复：歌手搜歌改歌手驱动 IN 查询
（14 秒→20 毫秒），某歌手歌曲改 JOIN（5.3 秒→0 毫秒），歌手列表加
(hot_score, local_hot_score, name) 索引（首屏 18 毫秒、50 页 4 毫秒），总数
按关键词/分类缓存（翻页不再重算，之后 0 毫秒）；读连接加 64MB 页缓存 +
256MB mmap。索引建在 muse.db 文件本身，启动时后台建一次（约 0.2 秒），
曲库同步换新库后按版本重建；结果与改前逐行对照一致。只动查询层，播放 /
连播 / 解密 / 同步逻辑未改。

**v1.5.3**：修复 4K 大屏（300% 缩放、逻辑尺寸 1280x720）下搜索列表只显示
1 行。根因：行高 42px + 各区固定开销在 720 高窗口里把列表区挤死，与缩放
本身无关。行高 42->34、收紧各区内边距、主分隔条改为视频:列表 2:3（高窗口
初始再按 40%:60% 分）、视频最小高度 270->180、右侧标题与按钮并成一行。
300% 下 6 行、1920x1080 下 12 行。只动布局，播放/连播/解密逻辑未改。

**v1.5.2**：修复干净 Windows 上「mpv 播放器初始化失败」。根因：mpv-2.dll
（shinchiro mingw/UCRT 构建）唯一非系统直接导入是 vulkan-1.dll（显卡驱动 /
Vulkan Runtime 提供，Windows 不自带），干净系统或精简学校镜像上缺失会
导致加载失败。现随 EXE 内置 vulkan-1.dll（与 mpv-2.dll 同目录，干净
Windows 也能直接运行），另补 MSVCP140(_1).dll 到根目录作兜底；mpv 初始化
失败时弹窗改为友好提示（含官方 VC++ 运行库链接）。

**v1.5.1**：新增软件图标（金色话筒+音符，深底金色，与深色 KTV 界面同风格）；
窗口/任务栏图标同步生效。图标文件（icon.png / icon.ico）为二进制，未随源码
推送，本地构建时把 icon.ico、icon.png 放到源码目录即可自动嵌入，缺失也能构建。

**v1.5**：修复播放花屏——源站下发的是加密 TS（512 字节头 + AES-256-ECB
分段加密），安卓版下载后有解密步骤，Windows 版此前漏了解密直接播放加密
文件导致周期性花屏。现移植 TsDecryptor：下载完成后自动解密，旧缓存打开
时自动解密修复（无需重下）。v1.4「源站文件损坏」结论更正：文件本身完好。

**v1.4**：全部列表分页加「第 X 页 / 共 Y 页」（搜索另加总条数）；
播放日志加解码错误计数；保持 v1.3 软解参数（硬解回拷实测更差）。

**v1.3**：修复进度条量程错误（0–99 按 0–1000 赋值，显示与拖动都准了）；
修复歌曲不能连播（播完信号类型比对恒假）；
全屏卡顿改软解 + gpu-api=d3d11 + framedrop=vo（720 源软解 CPU 约 9%）；
界面按电视版深色 KTV 风重做。

**v1.2**：修复播放卡顿——硬解改 d3d11va 零拷贝 + framedrop=no
（三首实播歌 90 秒实测：修复前丢 17/47/34 帧，修复后 0 帧）；
播放日志指标修复；续播状态写盘改后台线程节流。

**v1.1**：去掉手机扫码遥控；窗口可缩放并记住大小位置；歌曲全屏；
分类新增歌手列表；已点列表持久化 + 续播；点歌界面改深色 KTV 风。

## 🔨 从源码构建（Windows）

需要 Python 3.10+、`mpv-2.dll`（shinchiro/mpv-winbuild-cmake 的
mpv-dev-x86_64 包内 libmpv-2.dll 改名），以及 `bundled_dlls\` 里的
vulkan-1.dll、msvcp140.dll、msvcp140_1.dll（见 `build_exe.bat` 顶部说明；
缺失会明确报错，不静默打包）。

依赖见 `requirements.txt`（PySide6、python-mpv、requests、cryptography、
qrcode、pycryptodome、pyinstaller）。运行 `build_exe.bat` 一键装依赖、打包、
自测（脚本保持纯 ASCII + CRLF，产物为 `dist\ZhaiJiaKTV.exe`，发布时重命名为
`宅家KTV by沈七.exe`）；也可以直接执行：

```bash
python -m PyInstaller --noconfirm --onefile --windowed --name "宅家KTV by沈七" ^
  --runtime-tmpdir "C:\ProgramData\MaidongKTVWin" ^
  --add-binary "mpv-2.dll;." --add-binary "bundled_dlls\vulkan-1.dll;." ^
  --add-binary "bundled_dlls\msvcp140.dll;." --add-binary "bundled_dlls\msvcp140_1.dll;." ^
  --add-data "icon.png;." --add-data "LICENSE.txt;." ^
  --hidden-import mpv --hidden-import qrcode --collect-submodules qrcode ^
  --hidden-import Crypto.Cipher.AES --hidden-import Crypto.Cipher.PKCS1_v1_5 ^
  --hidden-import Crypto.PublicKey.RSA maidong_win.py
```

> PyInstaller onefile 必须带 `--runtime-tmpdir C:\ProgramData\MaidongKTVWin`
> （中文用户名 TEMP 路径会让内嵌原生 DLL 失效，已实测）。

源码结构：

- `maidong_core.py` — 协议 / 曲库同步 / 取址 / 心跳 / 下载 / 歌手查询
- `maidong_win.py` — 界面 / 播放 / 状态持久化 / 歌单与缓存页签 / 自测
- `playlist_import.py` — 四大平台歌单适配器（扫码 / 链接导入）/ 本地歌单库 / 曲库匹配
- `smoke_custom.py` — 自定义功能冒烟测试（皮肤 / 缓存 / 浮层）
- `smoke_custom2.py` — 缓存右键删除 + 歌单导入（含折叠 / 扫码 / Cookie 登录）冒烟测试
- `smoke_test.py` — GUI 冒烟测试；`test_core.py` — 核心逻辑测试
- `build_exe.bat` — Windows 打包脚本；`build_mac.sh` — macOS 构建脚本

## 🙏 致谢与许可证

- **原作者**：杨家三郎（麦动开发者）
- **原项目（安卓开源版）**：[GitHub](https://github.com/ktv668899/maidong-ktv) · [Gitee](https://gitee.com/weishilong/maidong-ktv)
- **麦动KTV 桌面版（Windows / macOS 衍生版）**：[jj5437-commits/maidong-ktv-windows](https://github.com/jj5437-commits/maidong-ktv-windows)
- **本修改版**：宅家KTV by沈七 —— [sy947284931/zhaijia-ktv](https://github.com/sy947284931/zhaijia-ktv)（在桌面版 v1.5.7 基础上做自定义增强，仅个人学习与非商用）
- **许可证**：见 [LICENSE.txt](LICENSE.txt)（衍生版须继续免费、开源、禁止商用，并注明原作者）

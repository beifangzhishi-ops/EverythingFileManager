# EverythingFileManager

面向手机浏览器及 Android App 的 Windows 文件管理器，利用 [Everything](https://www.voidtools.com/) 索引快速搜索文件，通过 Tailscale 内网访问。Python 后端，无需前端构建；基础功能使用标准库。

## 功能

- 支持页面内前进、后退按钮及浏览器历史导航，恢复收藏、搜索和目录的搜索框、排序与滚动位置；排序和自动刷新不新增历史记录。
- 首次打开默认显示收藏；关闭后重新打开时进入该设备上次成功打开的实际目录，目录失效时回到收藏；同一标签页刷新时恢复收藏、搜索结果或当前目录，以及搜索框、排序和滚动位置。
- 「桌面」通过 Windows Known Folder 接口发现服务运行账户的桌面目录，并沿用现有浏览、上传和导航逻辑。
- 安装后的 Android Chromium PWA 可从系统分享菜单接收多个文件，文件先暂存在设备浏览器中。接收面板提供「上传到桌面」「选择上传目录」「取消上传」：桌面直接上传至服务端识别的系统桌面；选择目录可浏览、搜索或使用收藏，确认后批量上传。成功上传的文件从待处理列表移除。
- 支持 Web Share API 的浏览器可从详情、多选操作栏和已完成的打包任务分享文件；单文件直接分享，文件夹及多项选择生成 ZIP 后分享。准备完成后打开系统分享菜单，支持的文件类型与大小由浏览器决定。已有安装未显示接收入口时重新安装应用。
- Everything 查询语法（不支持引号或类似命令行开关的查询），最多 200 条结果。
- 紧凑列表：文件名、绝对路径、修改日期，文件夹保留打开按钮；文件与文件夹统一按名称、修改日期、扩展名升序或降序排序。下载、分享、收藏、复制路径及所在目录操作移至详情。
- 长按文件信息区域约半秒或点击顶部「多选」进入多选模式；长按自动选中该项，滑动不触发。支持跨目录、搜索和收藏选择、全选本页、查看并移除已选项，以及底部批量下载和分享。
- 点击文件信息区域打开详情，手机和电脑均采用居中弹窗，长内容在弹窗内滚动；即时显示列表记录，按需获取实时大小、时间、设备和媒体属性，关闭后保留浏览位置。支持复制路径、收藏及原有文件操作；文件夹可主动计算递归大小、文件及子目录数量，显示增量统计并可取消。
- 详情提供文本预览（前 128 KiB）、图片、浏览器支持的音视频播放和 PDF 逐页预览。安装 Pillow 和 PyMuPDF 可读取图片分辨率和 PDF 页数、渲染 PDF；安装 FFmpeg 并将 ffprobe 加入 PATH 可读取音视频时长、码率和分辨率。
- 目录浏览、定位所在目录、下载、上传、新建文件夹和文本文件。支持一次选择多个文件，最多同时上传 3 个文件，显示已处理数量和各文件状态；重名时可重命名重试或跳过，单个文件失败不影响后续上传。全部结束后统一刷新目标目录（仍在该目录时），自动弹出成功、失败、跳过数量，状态栏保留失败原因。
- 上传过程中显示独立进度面板，可一次取消所有正在上传的文件并停止剩余队列；已成功上传的文件保留，未完成的分享文件保留在待上传列表中。按钮具有按压反馈，目录和搜索显示加载状态，上传、复制、收藏及创建操作显示结果，下载显示请求提示。
- 文件夹和多项选择的下载、分享统一提交后台 ZIP 任务，保留目录结构、包含隐藏文件、自动去除重复的子项，不同来源的同名项添加序号。单个文件夹的详情保留高级打包（可选 Git 精简模式）。扫描后显示打包进度，支持取消；切换目录、刷新或关闭页面不会中断任务。完成后任务面板提供下载和分享，不自动跳转，压缩包保留一小时；同时只运行一个打包任务。服务端重启会中断任务，不修改原文件。
- 文件和文件夹可收藏、取消收藏、从收藏列表打开或下载；收藏统一保存在服务端，同一服务的所有访问设备共享，页面可见时每 10 秒同步，并显示收藏时保存的文件信息。每项可复制完整绝对路径。
- 支持本地磁盘、WSL UNC 路径及 Windows 已有凭据的 SMB 共享；远端文件需先被本机 Everything 索引，或直接浏览共享目录。
- 不支持删除、移动、覆盖以及独立多节点索引联邦搜索。上传上限 20 GiB。

## 安装与运行

### Android App

Android 10+ 可安装 `android/app/build/outputs/apk/debug/app-debug.apk`，首次打开填写现有 Tailscale HTTPS 页面地址（含 `/efm/`）。服务器地址可在 App 中修改；刷新直接加载服务端最新网页。

原生 WebView 壳不内置前端。支持从其他 App 分享一个或多个文件、直接上传到桌面或选择目录后确认上传、取消上传、选择本机文件、直接分享任意文件类型、调用其他 App 打开文件、下载至 `Download/EverythingFileManager`。收发通过磁盘流式传输，待上传文件保存在 App 私有目录，成功上传后移除；分享缓存保留一天。文件下载、打开和分享显示进度并可取消。

原生接口仅开放给所配置的 HTTPS 页面主框架，文件传输限定到该服务的上传、下载和打包下载 API。网页/PWA 仍可独立使用。

Windows 构建使用与 CodexMobileUI 共用的 JDK 17、Android SDK（API 36）及 Gradle 9.4.1：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File android/build-apk.ps1 -Offline
```

首次依赖未缓存时去掉 `-Offline`。保留同一构建用户的 `~/.android/debug.keystore` 以便覆盖安装。只有 Android 原生源码、依赖或版本变更时才需重新构建；网页和 Python 服务更新无需重新安装 APK。

### Windows 服务

需要 Windows、Python 3.10+、Everything 1.4 和其命令行工具 [ES](https://www.voidtools.com/downloads/)。确保 Everything 已运行、索引可用，且 es.exe 在 PATH 中。

```powershell
git clone https://github.com/beifangzhishi-ops/EverythingFileManager.git
cd EverythingFileManager
python -m unittest -v
python server.py
```

扩展预览依赖：`python -m pip install Pillow PyMuPDF`，音视频属性使用 FFmpeg 的 ffprobe。

打开 http://127.0.0.1:8765/。默认仅访问项目内的 sandbox 测试目录。

正式使用时：

```powershell
Copy-Item mounts.example.json mounts.local.json
# 按实际 WSL 发行版、SMB 共享及映射盘编辑 mounts.local.json
python server.py --full --device local --port 8765 --public-origin https://your-host.your-tailnet.ts.net --log server.log
```

--full 自动枚举本地非网络盘符，并读取 mounts.local.json 中指定设备的 mounts 和 aliases。aliases 将旧 Everything 索引中的映射盘符对应到 UNC 挂载；共享凭据由 Windows 管理，不写入项目。无需挂载网络盘符，也无需在 WSL 内安装 Tailscale。没有本地配置文件时只枚举本地磁盘。

## Tailscale 内网 HTTPS

手机安装：通过 Chrome 或 Edge 打开现有 Tailscale HTTPS 地址，点击页面右上角「安装到桌面」（浏览器提供安装事件时显示），或使用浏览器菜单中的安装应用/添加到主屏幕。iPhone 使用 Safari 分享菜单的「添加到主屏幕」。安装后以独立窗口启动，仍通过内网访问服务；不缓存文件内容，不提供离线文件操作。

在 Windows 主机安装并登录 Tailscale，启用 MagicDNS 和 HTTPS。使用管理员终端执行：

```powershell
tailscale serve --bg --https=443 --set-path=/efm/ http://127.0.0.1:8765
tailscale serve status
```

打开 Serve 输出的 HTTPS 地址 `/efm/`，`--public-origin` 填写其协议和主机（不含路径和末尾斜杠）。PWA、分享入口、静态资源和 API 均限定在应用路径内。443 为内网 HTTPS 端口，8765 为本机后端端口。不要启用 Funnel；不要覆盖其他应用的 Serve 映射。

仅撤销本项目入口：`tailscale serve --https=443 --set-path=/efm/ off`。可用 Windows 任务计划程序以当前普通用户身份在登录时启动上述 Python 命令，并将工作目录设为本项目。

## 代理与内网分流

参考 [CodexMobileUI](https://github.com/beifangzhishi-ops/CodexMobileUI) 的 [Windows FlClash + Tailscale DNS](https://github.com/beifangzhishi-ops/CodexMobileUI/blob/HEAD/docs/desktop-flclash-tailnet.md) 与 [Android FlClash 内置 Tailscale](https://github.com/beifangzhishi-ops/CodexMobileUI/blob/HEAD/docs/mobile-flclash-tailscale.md)。

- Windows：使用独立 Tailscale 客户端；FlClash 的规则在 MATCH 前加一条 `DOMAIN-SUFFIX,your-tailnet.ts.net,DIRECT`，DNS Nameserver Policy 中合并 `"+.your-tailnet.ts.net": "100.100.100.100"`。仅 DIRECT 可能仍发生 TLS 超时。用自己的实际 Tailnet 后缀替换示例。
- Android：如果 FlClash/Mihomo 支持内置 Tailscale 出站，按参考文档添加出站，并在 MATCH 前添加 `IP-CIDR,100.x.y.z/32,Tailscale,no-resolve`（替换为服务主机的 Tailscale IP）。使用独立手机 Tailscale 时则按客户端实际路由配置。
- 保留订阅原有 fake-ip-filter 及 DNS 规则，不要用简化配置覆盖整个订阅。Windows 不照搬手机版 type: tailscale 脚本。
- 同一主机域名的 HTTPS 路径与其他端口可共用已有域名分流规则。本项目不自动修改系统代理、FlClash 或其他应用的网络配置。

## 权限与限制

服务默认绑定 127.0.0.1；没有应用级登录或额外密码。**全盘模式下，能访问 Tailnet HTTPS 入口的设备可以使用运行账户的文件权限。** 只在可信私有网络使用，并按需通过 Tailscale ACL/grants 限制访问。路径检查拒绝链接/重解析点和路径穿越，创建和上传不覆盖现有文件；写请求检查同源。SMB 只读共享无法写入。

公开仓库仅包含源码、测试、配置样例与文档；本地配置、日志、临时文件和测试数据不提交。

## 测试

```powershell
python -m unittest -v
node test_upload.js
node test_view.js
```

Python 单元测试覆盖基本文件操作、路径及同源检查、文件和文件夹混合排序以及收藏。Node.js 前端逻辑测试覆盖单文件和多文件上传、自动关闭提示、重名重试、跳过、失败后继续、批次结束刷新及复制路径成功反馈。
打包测试覆盖 ZIP 内容、中文路径、空目录、隐藏文件、重复下载、权限校验与 Git 精简模式。
页面状态测试覆盖默认收藏、刷新恢复、跨会话目录记忆、桌面快捷入口、失效目录回退、分享文件确认上传与向外分享、排序、搜索框、滚动位置和前进后退历史。
详情测试覆盖即时属性、文件夹递归统计、预览限制、媒体 Range 请求、图片及 PDF 属性、关闭面板保持导航和滚动位置。

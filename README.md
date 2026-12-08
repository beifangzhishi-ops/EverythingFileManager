# EverythingFileManager

面向手机浏览器的 Windows 文件管理器，利用 [Everything](https://www.voidtools.com/) 索引快速搜索文件，通过 Tailscale 内网访问。纯 Python 标准库后端，无需前端构建。

## 功能

- 支持页面内前进、后退按钮及浏览器历史导航，恢复收藏、搜索和目录的搜索框、排序与滚动位置；排序和自动刷新不新增历史记录。
- 首次打开默认显示收藏；关闭后重新打开时进入该设备上次成功打开的实际目录，目录失效时回到收藏；同一标签页刷新时恢复收藏、搜索结果或当前目录，以及搜索框、排序和滚动位置。
- 「桌面」通过 Windows Known Folder 接口发现服务运行账户的桌面目录，并沿用现有浏览、上传和导航逻辑。
- 安装后的 Android Chromium PWA 可从系统分享菜单接收多个文件，文件先暂存在设备浏览器中，默认进入上次打开的目录，确认后批量上传；也可搜索、选择收藏或桌面来切换目标。成功上传的文件从待处理列表移除。
- 支持 Web Share API 的浏览器可从文件列表分享文件，文件夹可打包并分享 ZIP；准备完成后打开系统分享菜单，支持的文件类型与大小由浏览器决定。已有安装未显示接收入口时重新安装应用。
- Everything 查询语法（不支持引号或类似命令行开关的查询），最多 200 条结果。
- 紧凑列表：文件名、绝对路径、修改日期；文件与文件夹统一按名称、修改日期、扩展名升序或降序排序。
- 目录浏览、定位所在目录、下载、上传、新建文件夹和文本文件。支持一次选择多个文件，按顺序上传并显示当前文件及进度；重名时可重命名重试或跳过，单个文件失败不影响后续上传。全部结束后统一刷新目标目录（仍在该目录时），自动弹出成功、失败、跳过数量，状态栏保留失败原因。
- 按钮具有按压反馈，目录和搜索显示加载状态，上传、复制、收藏及创建操作显示结果，下载显示请求提示。
- 文件夹旁的「打包」可在服务端后台生成 ZIP，保留原文件夹及内部目录结构，默认包含隐藏文件；可选 Git 精简模式（跟踪及未忽略文件，不含 Git 元数据）。扫描后显示按未压缩字节计算的打包进度、当前文件和数量，支持取消；切换目录、刷新或关闭页面不会中断任务。完成后发起浏览器下载，浏览器阻止自动下载时可手动下载，压缩包保留一小时供重复下载；同时只运行一个打包任务。服务端重启会中断任务，不修改原文件。
- 文件和文件夹可收藏、取消收藏、从收藏列表打开或下载；收藏统一保存在服务端，同一服务的所有访问设备共享，页面可见时每 10 秒同步，并显示收藏时保存的文件信息。每项可复制完整绝对路径。
- 支持本地磁盘、WSL UNC 路径及 Windows 已有凭据的 SMB 共享；远端文件需先被本机 Everything 索引，或直接浏览共享目录。
- 不支持删除、移动、覆盖以及独立多节点索引联邦搜索。上传上限 20 GiB。

## 安装与运行

需要 Windows、Python 3.10+、Everything 1.4 和其命令行工具 [ES](https://www.voidtools.com/downloads/)。确保 Everything 已运行、索引可用，且 es.exe 在 PATH 中。

```powershell
git clone https://github.com/beifangzhishi-ops/EverythingFileManager.git
cd EverythingFileManager
python -m unittest -v
python server.py
```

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

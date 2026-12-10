# AGENTS.md

- 内网、Tailscale、FlClash DNS 和代理配置优先参考同级 CodexMobileUI 仓库的 `docs/desktop-flclash-tailnet.md`、`docs/mobile-flclash-tailscale.md`；保留现有代理与其他 Serve 映射，不自动修改系统代理。
- 仅提交源码、测试、通用配置与文档；本地凭据、实际挂载配置、日志和运行数据不得提交。
- Android 采用远程网页 WebView 薄壳，共用 CodexMobileUI 的 JDK、SDK 与 Gradle 工具链。网页和服务端改动不触发 APK 构建；保持原生接口稳定、签名一致，仅原生代码或依赖变化时更新 APK。

# OpenWrt 25.12.7 安全升级

## 为什么升级整套底包

[OpenWrt 25.12.7 官方公告](https://lists.openwrt.org/pipermail/openwrt-announce/2026-December/000092.html)
修复了 LuCI 所用 uhttpd 的严重漏洞，以及 DNS/DHCP、Dropbear、无线组件和内核等多处问题。
本项目的正式镜像保留 LuCI、dnsmasq-full、Dropbear、wpad 和 DDNS。MosDNS 不替代 dnsmasq 的 DHCP
和全部本地 DNS 职责。只升级 PassWall 2、MosDNS 或 LuCI 界面，不能修复这些系统组件。

仓库配置不代表正在运行的路由器。LuCI 仅在可信管理网可达时能缩小暴露面，不代替升级；
确认 WAN、访客网络和不受信任的 VPN 无法到达管理面。项目默认 ttyd 在家庭 LAN 无二次认证；
如不需要网页终端，应在设备侧关闭它，并更改首次启动使用的 Wi-Fi 密码。

DDNS 包随 25.12.7 的官方 packages feed 更新到 2.8.7-r3；该 feed 的提交包含
[25.12 稳定分支修复](https://github.com/openwrt/packages/security/advisories/GHSA-69pg-g68q-w734)。
安装不等于已暴露：该公告规定旧版本需启用 DDNS 且使用 bind-host、knot-host 或 drill。
无需 DDNS 时可停用，不能把它的风险不加区分地归给所有启用普通 DNS 的路由器。

## 此次更新边界

锁定 25.12.7 正式标签解析出的提交，并使用该版本自带的五个官方 feed。
PassWall 2 和 MosDNS 与各自已审核上游一致。PassWall packages 的候选提交不更新 Xray，
包含已选 Hysteria 的普通版本变动及未选软件包变动；Argon 3.2.3 的发布说明是界面及兼容性改进。
两项另行验证，不与紧急底包更新混合。本次不改变 LAN、DNS 串联、代理、无线或引导布局。

## 验证与部署

- 构建时检查 stock、ubootmod 和精简 recovery，分别验证最终包清单、校验和、分区容量及镜像内服务。
  现有的 stock 8 MiB、ubootmod 16 MiB 逻辑数据容量门槛不得放宽。
- 设备升级前先读取设备标识、固件版本和已安装包清单，备份到电脑。
  在已验证的正式包内选与当前布局对应的 sysupgrade 镜像并校验哈希，再执行 `sysupgrade -T` 预检。
  不跨布局、不刷引导、不强制跳过检查；官方通用镜像不等同于本项目定制镜像。
- 完整构建、预检和实机无线、WAN、DHCP/DNS/代理验证是不同步骤。不要用旧版容量或静态测试代替新镜像验收。

### Apple Silicon 本地验收

`scripts/ci-local.sh all` 使用 amd64 容器编译，复用已下载的工具链和软件包；
每个镜像另由禁网容器使用 Linux 内核直接运行 ARM64 程序，保留原有运行和容量门槛。
Docker 虚拟机预置但未启用的隧道接口不影响验收，验收只允许回环接口处于启用状态。
切换阶段时会检查镜像配置指纹及 profile，避免把上一次构建的镜像当作本次输出。
25.12.7 锁定的 Go 编译器实际为 1.27.5，Xray 和 v2ray-plugin 的运行验收均校验该版本。

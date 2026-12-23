# Redmi AX6000 OpenWrt

适用于 **MediaTek Redmi Router AX6000（RB06）**。基于 OpenWrt 25.12.7，PassWall 2 使用 Xray。
[下载正式发布](https://github.com/Zander-1024/Redmi-AX6000-Openwrt/releases/latest) ·
[优化计划与测试数据](docs/optimization.md) · [首次启动](#首次启动与无网线初始化) ·
[配置代理](#启用代理) · [设备验收](#设备验收清单)。

## 已经在用 U-Boot，如何选包

先在当前 OpenWrt 运行 `cat /tmp/sysinfo/board_name`，按完整标识选包。**仅知道安装过 U-Boot 不足以判断布局。**

| 当前设备标识 | 下载归档 | 解压后供 LuCI 升级的文件 |
| --- | --- | --- |
| `xiaomi,redmi-router-ax6000-ubootmod` | `ax6000-ubootmod.tar.gz` | `*-ubootmod-squashfs-sysupgrade.itb` |
| `xiaomi,redmi-router-ax6000-stock` | `ax6000-stock.tar.gz` | `*-stock-squashfs-sysupgrade.bin` |

已使用官方 ubootmod 只需正常升级，**无需重写 BL2、FIP 或 recovery**。先做离机备份，再校验归档和内容。
下面以只下载了 ubootmod 归档及同一 Release 的 `SHA256SUMS` 为例，在电脑执行以下命令。

```sh
grep '  ax6000-ubootmod\.tar\.gz$' SHA256SUMS | sha256sum -c - &&
mkdir ax6000-ubootmod &&
tar -xzf ax6000-ubootmod.tar.gz -C ax6000-ubootmod &&
(cd ax6000-ubootmod && sha256sum -c SHA256SUMS)
```

向 LuCI 上传表中的正式镜像。使用命令行时，先在路由器上用 `sysupgrade -T /tmp/实际文件名` 检查。
标识不符、布局不明或检查失败时停止，禁止跨布局互刷或强制升级。第三方 U-Boot、其他扩容方案和小米 OEM 不在支持范围。
保留配置升级会重新应用 LAN、无线、代理和 DNS 策略，详见[升级差异](#旧配置与升级差异)。

只有需要变更布局或救援时才使用 `ax6000-migration.tar.gz`，先阅读[迁移与恢复指导](docs/ubootmod.md)。
构建默认配置仍为 stock。参阅[官方文档快照](docs/reference/openwrt/README.md)及[项目维护原则](AGENTS.md)。

## 版本与依赖

[`sources.lock`](sources.lock) 固定上游版本，采用正式稳定版自带的五组官方 feeds。
表中列出 2026-12-22 核对的版本。安全修复与实机核对见[安全升级说明](docs/security-25.12.7.md)。两个正式归档的 `build-sources.json` 和 manifest 记录实际提交和软件包。

| 来源 | 版本或主要组件 | 锁定提交 |
| --- | --- | --- |
| [OpenWrt](https://github.com/openwrt/openwrt/releases/tag/v25.12.7) | 25.12.7，内核 6.12.122 | `9b2171e9c4934faed2e074f9075c26686b55b505` |
| [PassWall 2](https://github.com/Openwrt-Passwall/openwrt-passwall2/releases/tag/26.12.1-1) | 26.12.1-1 | `73964c0cc6e7adddfa96a728515c5a7eb936dd0c` |
| [PassWall packages](https://github.com/Openwrt-Passwall/openwrt-passwall-packages/commit/21737c8705fee0f8deaf95acc024fce5038b68cd) | Xray 26.11.9、Hysteria 2.14.0、V2Ray plugin 5.57.0、Geoview 0.2.9 | `21737c8705fee0f8deaf95acc024fce5038b68cd` |
| [MosDNS](https://github.com/sbwml/luci-app-mosdns/commit/a8a6caffe04167dbb17407a63463eb4ce7243873) | 核心 5.3.4-r15、LuCI 1.7.15-r1、geo2txt 1.0.1 | `a8a6caffe04167dbb17407a63463eb4ce7243873` |
| [Argon](https://github.com/jerrykuku/luci-theme-argon/releases/tag/v3.2.1) | 3.2.1，已集成设置界面 | `2d62d7f50fbb7c2d9bac7c1065fed5b0661e0658` |
| [官方 packages](https://github.com/openwrt/packages/tree/68f46d5b72031fee03fb43cce1ec09899c4e7dc2) | ddns-scripts 2.8.7-r3、V2Ray core 5.53.0、nlbwmon 2025.06.02、wget-ssl 1.25.0 | `68f46d5b72031fee03fb43cce1ec09899c4e7dc2` |

PassWall 2 仅选择 `Basic_Core_Xray`，未打包 Sing-box。保留独立 Hysteria、V2Ray core 和 plugin，
V2Ray 独立服务维持上游禁用默认值。GeoIP / GeoSite 数据版本为 `202612100020` / `202612102204`。
DDNS、ttyd、UPnP、nlbwmon、完整 `wpad-mbedtls` 和系统组件仍走官方来源。DDNS 服务商保留，
Gandi 继续使用 API key 后端，升级不会自动切换认证协议。

`diy-part1.sh` 根据两个配置文件安装所需的 feed 源码及其依赖，再核对实际提供方。
仅对锁定的 Xray 和 V2Ray plugin 编译依赖应用带版本检查的修正，选用官方 Go 1.27.1。
Argon 新版依赖 `wget-ssl`，同时引入 `libpcre2`，无需新增常驻服务。

## 家庭路由器资源预算

该机型为 [512 MiB RAM、128 MiB NAND](https://openwrt.org/toh/hwdata/xiaomi/xiaomi_redmi_ax6000)。
以下为 25.12.6 的历史构建基线，不代表 25.12.7 实测。新镜像以对应归档的 `capacity.json` 为准。逻辑余量已扣除 UBI 元数据和整片 NAND 的坏块预算，实机还要考虑 UBIFS 和实际坏块。

| 布局 | sysupgrade | 逻辑数据余量 | 最低门槛 |
| --- | ---: | ---: | ---: |
| ubootmod，122.5 MiB UBI，另留两个 1 MiB 环境卷及 16 MiB recovery | 57.52 MiB | 39.60 MiB | 16 MiB |
| stock，30 MiB `ubi_kernel` 和 80 MiB `ubi` | 55.96 MiB | 22.64 MiB | 8 MiB |

新增大型插件时 stock 仍以至少 16 MiB 为目标。优先修改源码锁重编固件，避免在线替换大型核心和规则库占满 overlay。
[优化与预算记录](docs/optimization.md)包含压缩对照、内存测量及实机验收计划。[10 月历史记录](docs/history.md)单独存档。

## GitHub Actions 构建

1. 合入或推送到 `main` 后，GitHub Actions 自动构建。全部验收通过后上传 Artifacts，并自动发布正式 Release。
2. 需要发布时，在 Actions 选择 **Build OpenWrt** 手动运行；默认不启用 SSH 调试。
3. 构建使用 `ubuntu-24.04`，checkout release 后校验 SHA；所有 Actions 固定完整提交。
4. 两种正式固件及精简 recovery 的编译、manifest、校验和及独立分区容量检查全部成功后，才上传产物。
   Release 先上传草稿，全部成功后公开；失败不会发布固件或清理旧 Release。

也可显式推送 `build-ax6000-*` tag 触发同一构建，适用于已有 Git 推送权限但未配置 GitHub API 登录的环境：

```sh
build_tag="build-ax6000-$(date -u +%Y%m%dT%H%M%SZ)"
git tag "$build_tag" HEAD
git push origin "$build_tag"
```

tag 固定本次构建的配置提交；先提交并推送要构建的修改，再创建 tag。除 `main` 外，普通分支推送不触发此工作流。
该入口同样在全部门禁通过后自动发布 Release，并执行既有的三份 Release 保留策略。

Artifact / Release 分发三个独立归档：stock 正式固件、ubootmod 正式固件、迁移与恢复包。
迁移包中的精简 recovery 单独编译，不把完整插件 initramfs 塞入 stock 的 30 MiB 分区。
可打开 `UPLOAD_BIN_DIR` 获取原始构建树产物；其中未分发的文件没有经过全部交付门禁。
已移除 Cowtransfer/WeTransfer 远程脚本。Release tag 为
`ax6000-passwall2-<release>-<UTC时间>-<run ID>-<run attempt>`，避免被重试覆盖。
公开成功后保留最近三份非草稿、非预发布的 `ax6000-passwall2-` Release，并删除被清理 Release 的对应 tag；
不处理其他前缀或旧命名历史产物。main 的自动发布不删工作流运行记录；其他发布入口的运行记录清理单独授予 `actions: write`。

各正式固件归档内含 `sources.lock`、实际源码 SHA 的 `build-sources.json`、输入 `requested.config`、
最终 `final.config`、包 manifest、上游 buildinfo、`capacity.json`、镜像内配置执行的 `runtime.json`、
原始 `upstream-sha256sums` 和包含附加文件的 `SHA256SUMS`。
本地构建还记录配置仓库提交、工作树改动状态和输入摘要，便于核对提交前编译的产物。
运行报告绑定镜像与测试文件系统的 SHA-256，`passwall2_shunt` 记录实测分流选项。
正式镜像还要核对 ARM64 程序实际报告的 Xray、V2Ray plugin、MosDNS 版本和 nftables 模块。
先校验归档顶层清单，解压后再次 `sha256sum -c SHA256SUMS`；原始上游清单仅供追溯，
其中未分发的文件可用 `--ignore-missing` 跳过。
stock 按 30 MiB / 80 MiB 分区保留至少 8 MiB 逻辑数据容量；ubootmod 按 122.5 MiB UBI，
在两个 1 MiB 环境卷和 16 MiB recovery 卷之外，保留至少 16 MiB。
模型扣除 UBI 元数据和默认坏块预留，不能代替刷机后 UBIFS `df` 或实机坏块检查。

**Update Checker** 仅手动运行。勾选 `audit_only` 可只核对版本，无需 dispatch 凭据。
也可运行 `python3 scripts/check-updates.py`，比较三个正式编号标签、PassWall packages 和 MosDNS 分支，
校验已锁定标签解析出的提交。发现新版本只报告，修改锁文件后再编译。
跨工作流 dispatch 需要仓库 secret `ACTIONS_TRIGGER_PAT`，具备目标仓库 dispatch 权限。
事件仅接受 `Source Code Update`，payload 的 SHA 必须等于当前锁定 SHA，不能指定任意 ref。
缓存 key 包含锁文件、配置、补丁和测试；命中只代表曾成功触发，**不是编译成功证明**。
同一配置构建失败时，直接手动运行 Build OpenWrt 重试，不需要修改源码锁。

## Docker 本地构建

建议使用 Linux Docker 或启用了当前发行版 WSL Integration 的 Docker Desktop。
构建依赖只安装进容器；源码、下载与工具链保存在独立 Docker 卷 `ax6000-openwrt-build`，
宿主目录 `build-output` 保存结果，不向宿主安装编译器、QEMU 或包管理依赖。

```bash
./scripts/ci-local.sh check       # 容器内静态检查与安全门禁测试
./scripts/ci-local.sh ubootmod    # 仅验证官方 U-Boot 布局
./scripts/ci-local.sh all         # 依次构建 ubootmod、stock、recovery 并打包
./scripts/ci-local.sh package     # 已有同一输入的三种产物时重新打包
./scripts/test-dhcp.sh ubootmod   # 隔离 veth 上实测 DHCP，也支持 stock、recovery
./scripts/test-services.sh ubootmod  # 验证 Xray、MosDNS、LuCI，也支持 stock
```

服务测试需要 Docker 能直接运行 ARM64 程序（如已启用 ARM64 binfmt 的 Docker Desktop）。
测试使用本地样例检查五类节点导入和 Xray 配置生成，模拟的旧订阅偏好为 Sing-box。
两个附加测试均使用 `--network none` 并核对镜像根文件系统摘要。本地 Docker 编译主流程仍使用 QEMU/PRoot，无需注册 binfmt。
GitHub 托管构建机使用 Ubuntu 自带的 QEMU ARM64 解释器和 binfmt，在独立网络、挂载和进程空间内执行镜像检查。
只在验证时提供回环接口与临时终端，不接入宿主的块设备。两条路径使用同一份 UCI、失败重试与登录测试。
也可单独使用 `./scripts/ci-local.sh stock` 或 `./scripts/ci-local.sh recovery` 重编一个目标。
补齐三种产物后再打包；源码不一致时会拒绝混包。默认 8 路并发，可通过 `BUILD_JOBS` 调整。
完整首次构建可能持续数小时，后两种布局会复用同一锁定源码、下载和大部分编译缓存。
构建和打包共享卷锁。打包时要求文件集合、输入摘要、源码版本及正式镜像包清单匹配，
校验归档每个成员后才替换 `build-output/release/`。对同一批文件重复打包得到相同的归档摘要。
GitHub Actions 使用相同的 `scripts/build.sh`，在隔离 runner 上安装 Ubuntu 官方构建依赖。
本地缓存不会在发布前自动升级 source lock；不支持混入来源不明的旧构建树。

## 首次启动与无网线初始化

| 项目 | 默认值 |
| --- | --- |
| LAN / LuCI | `192.168.10.1/24`（浏览器访问 `192.168.10.1`） |
| DHCPv4 | 开启，`192.168.10.100` 起，共 150 个地址，租期 12 小时 |
| SSH | 默认启动，LAN `22` 端口，`ssh -p 22 root@192.168.10.1` |
| ttyd | 默认启动，LAN `7681` 端口，自动登录 root |
| 2.4 GHz SSID | `Openwrt` |
| 5 GHz SSID | `Openwrt5G` |
| 干净初始化的双频密码 | `12345678`，保留配置升级优先沿用有效的个人 Wi-Fi 密码 |
| 无线参数 | 双频开启、CN、自动信道、WPA2-CCMP；5 GHz HE160 |
| 快速漫游 | 保留 802.11r、mobility domain `1111`、原有 FT 参数 |
| 系统 | 上海时区、简体中文、软硬件流量卸载 |

**用户为局域网、无网线首次初始化便利，明确保留固定密码 `12345678`。**
维护时不得擅自关闭无线、改成必须接网线初始化，或默认降为 HE80 / 关闭 802.11r。
固定密码并非安全部署建议，初始化后应自行改密；无线可用性仍须实机验证。
Wi-Fi 密码不是管理密码；本项目不硬编码 root 管理密码。
首次登录后应立即设置独立的 LuCI / SSH root 密码，不要把 LuCI、SSH 或 ttyd 映射到 WAN。

访问初始化脚本明确写入 `network.lan.ipaddr=192.168.10.1/24`、删除旧 netmask 并开启 DHCP，
修复裸地址在缺少掩码时按 /32 处理的问题。SSH 保留密码/密钥认证，不写入共享密码；
恢复配置中已有的 Dropbear/ttyd 实例会统一限制在 LAN，只启用第一个，避免多个相同端口实例冲突。

**ttyd 自动登录使用 `/bin/login -f root`，LAN 内任何客户端都能直接访问 7681 获取 root，
不受 LuCI 登录保护。** 只在可信家庭 LAN 使用；如需恢复终端二次登录，在 ttyd 设置将命令改为 `/bin/login`。
默认关闭 URL 参数并检查 WebSocket Origin；这些选项不能代替用户认证。

LAN 还没有可用地址时，Dropbear 与 ttyd 不启动开放监听，接口就绪后由 procd 触发重试。
初始化先设置 LAN，再按 `band`、`network`、`device` 和 `mode` 选出各频段的主 LAN AP。
优先使用 `default_<radio>`，否则取该频段首个 LAN AP，保留其他 SSID、访客网络和无线客户端。
缺少任一频段的 AP、必要 UCI 写入或提交失败时返回非零，
保留脚本供下次启动重试。没有提前写入的“已初始化”标记；全部成功才由 OpenWrt 删除脚本。
Argon 背景保留路径只追加一次。cron 日志级别和稳定版软件仓库使用上游默认值。
NTP 通过 UCI 明确设置 `ntp.tencent.com`、`ntp1.tencent.com`、`ntp2.tencent.com` 三个腾讯公网时间源，
启用校时客户端、关闭对外 NTP 服务，保留上海时区（UTC+8）。不使用云厂商内网地址，不再替换上游源码中的域名子串。
这也会替换保留配置中残留的旧 NTP 列表；不依赖尚未配置好的代理进行首次校时。
编译选择 `CONFIG_LUCI_LANG_zh_Hans=y`，但 LuCI 运行时语言键为 `zh_cn`；
不能把编译语言名直接写入 `luci.main.lang`，否则中文目录加载失败而显示英文。

## PassWall 2 配置与迁移

仅安装 `luci-app-passwall2`，不同时安装/启用旧 PassWall。两者虽然使用不同 nftables 表，
但共享 TPROXY 路由表 `999`；一个服务清理路由可能破坏另一个服务，因此不能并行接管流量。
初始化会关闭备份中旧 PassWall 的主开关、Socks 和 ACL 开关，移除它原有的
`firewall.passwall` include 和 `ucitrack` 跟踪项，**不删除旧节点资料**。
新固件不包含旧客户端运行包，不会在新 rootfs 上执行缺少旧依赖的 init 脚本。

PassWall 2 的上游配置含 `passwall2.github:1080` 示例节点，本项目仅删除与该示例身份匹配的节点，
不会删除复用 `examplenode` 名称但已改为真实地址的用户节点。实际初始化策略：

| 项目 | 设置 |
| --- | --- |
| 服务状态 | 主开关、Socks、ACL 均关闭，用户配置真实节点后再启用 |
| 主节点 | `rulenode`，界面备注 `AX6000 GFW`；这是有效的内部“分流节点”，不是代理服务器 |
| 分流规则组 | `AX6000`，隔离上游示例规则，避免 Steam 等预置规则改变本项目策略 |
| 规则顺序 | 私网直连 → GFW 名单 → 国内直连 → 默认直连 |
| GFW 名单 | `geosite:gfw`，匹配 TCP 和 UDP；未指定真实出站前暂为直连，升级可沿用仍有效的 Xray 节点 |
| 透明代理端口范围 | 保留旧实现的 TCP `80,443`、UDP `1:65535`，不因迁移扩大 TCP 接管范围 |
| 未命中流量 | TCP / UDP 默认均直连，不是默认全代理 |
| 防火墙后端 | firewall4 / nftables，`prefer_nft=1` |

**同一 IP 可能承载多个域名。** 项目分流节点关闭“直连 DNS 解析结果写入到 IPSet”和“开启 GeoIP 数据解析”
（`write_ipset_direct=0`、`enable_geoview_ip=0`）。这两项在防火墙提前放行整个 IP，可能导致 GFW 域名绕过 Xray。
Xray 内部仍使用 GeoIP 和 GeoSite。保留配置升级会重新应用这两个选项，其他自建分流节点不受影响。

开启代理时，更多连接需要交给 Xray，CPU 负载可能增加，国内直连吞吐需实机验证。
流量卸载开关保持启用。域名分流依赖可识别的域名信息，纯 IP、加密客户端问候（ECH）等场景需另测。

旧 `udp_proxy_mode=disable` 指的是**未命中规则的默认策略**，不是禁止所有 UDP 代理；
本项目保留 GFW 名单命中 UDP 的行为。规则数据现使用打包的 GeoSite `gfw` 分类，
来源与旧文本 GFW 名单不同，不保证逐域名完全相同。`dns_mode`、`use_gfw_list`、`chn_list`、
`tcp_proxy_mode`、`udp_proxy_mode` 不能直接搬进 `passwall2` 命名空间，初始化会清除这些无效键。

### 启用代理

1. 在 **服务 → PassWall 2 → 节点列表** 添加或订阅支持 Xray 的真实节点。新装时，基本设置可能显示“没有可用节点”，
   此时主开关保持关闭。旧的 Sing-box 节点不会自动转换，请先备份，按协议重新导入支持 Xray 的节点。
   不要直接复制整个旧 `/etc/config/passwall`。
2. 回到 **基本设置**，确认主节点是 **Xray 分流 [AX6000 GFW]**。打开 **分流规则**，
   将 **GFW proxy - select a real node** 这一行的出站改为真实节点。私网、国内和默认出站保持直连。
3. 保存后再打开 PassWall 2 主开关。直接将主节点换成普通代理节点会改变上述分流策略。
4. Xray 自签证书节点需要正确的 `pinnedPeerCertSha256` / `pcs`；不通过关闭校验或降级规避证书问题。

### MosDNS 与 DNS 接管

MosDNS 启用并监听 `127.0.0.1:5335`，保留 pipeline 和 geosite 广告过滤，
但 `redirect=0`、`local_dns_redirect=0`，不与 PassWall 2 争抢 dnsmasq 设置或 DNS 劫持。
PassWall 2 使用 `remote_dns_protocol=udp`、`remote_dns=127.0.0.1:5335`、
**`remote_dns_detour=direct`**：这是访问路由器本机的 MosDNS，不能把该回环地址经代理送到远端服务器。
直连 DNS 保留上游自动选择，与远程 DNS 是两项独立设置。
**过滤只覆盖送到 MosDNS 的 DNS 查询，不是全局 LAN 广告过滤。**
PassWall 2 未启用时系统仍使用普通 DNS，不会自动把客户端查询送到 MosDNS。

DNS 查询统计保留 512 条，缓存 4,096 项，过期缓存可复用时间设为 24 小时，关闭预取和缓存、统计落盘。
API 仅监听 `127.0.0.1:9091`。错误日志写入 `/var/log/mosdns.log`，按 1 MiB 轮转并保留三份备份。
关闭 MosDNS 和 PassWall 2 的 geodata 定时更新，优先使用镜像内的规则。

### 其他配置冲突检查

- 保留软硬件流量卸载。FW4 在 forward 链加速转发流量，REDIRECT/TPROXY 接管的流量走本地代理。
  初始化移除 PassWall 2 因兼容链接 `/sbin/fw3` 误加的 `reload` 选项，保留其防火墙 include。
- 保留 UPnP 包及上游默认配置，不擅自启用服务；没有发现必须卸载它的源码级冲突。
  ttyd 仅绑定 LAN，按用户选择使用 `/bin/login -f root` 自动登录；其访问权限见上文。
- Argon 背景保留项只追加一次，即使原 `/etc/sysupgrade.conf` 最后一行没有换行，也不会合并破坏旧保留项。

## nlbwmon 流量统计

在 **服务 → 带宽监控** 查看按主机/协议统计；附带配置、备份/恢复和中文页面。
它复用 conntrack 计数，不争抢 DNS 端口，不修改现有代理或卸载策略。

- 数据目录为 `/var/lib/nlbwmon`（OpenWrt 的 RAM/tmpfs），每月一个周期，最多保留 3 代、每库最多 10,000 条记录。
- 使用压缩归档、不预分配全库，接收缓冲为 512 KiB；30 秒刷新连接计数，24 小时提交到 RAM 数据目录。
- **重启会丢失这些临时历史**；需要时在备份页手动导出。若改成内置闪存或外置盘，须另外预算空间、留存和写入频率。
- 记录数/缓冲限制不是进程 RSS 硬上限。达到记录数上限会影响新增统计；流量卸载也可能使统计不准确，
  保留现有卸载配置并以真机观察为准，不将该统计当作运营商精确计费依据。

## 旧配置与升级差异

- 25.12 使用 **APK** 和 `luci-app-package-manager`，不再修改 `/etc/opkg/distfeeds.conf`。
  三个自定义源码 feed 没有本项目发布的在线 APK 仓库，已关闭其运行时仓库生成，
  不影响编译入固件；这些插件的升级应更新源码锁并重编固件，不要添加不存在的官方 feed URL。
- Argon 3.x 已包含设置页，不再安装旧独立 `luci-app-argon-config`。
- 不再强制 `cronloglevel=8`；已删除会拼坏 NTP 域名的旧 `diy-part2.sh`，改由首次启动 UCI 设置腾讯公网时间源。
- 保留配置升级前，备份配置、节点及必要的流量统计，确认有所用布局的恢复手段。新固件会重新应用 LAN 和双频名称、
  WPA2-CCMP、802.11r 等策略，有效的个人 PSK 会保留，缺失或不兼容时使用初始化密码。
- PassWall 2 的主开关、ACL 和 Socks 重新关闭。已有 GFW 出站若指向带地址的 Xray 节点，保留该关联。
  指向已移除的 Sing-box、无地址或已删除节点时回退直连，节点资料保留。使用前检查订阅和分流，按需重新选择 Xray 出站。
- MosDNS 切回生成配置，停用重定向。清理 dnsmasq 中旧的 `127.0.0.1#5335` 直转，保留其他上游。
  清理后若没有普通上游或只剩指定域名的转发规则，则恢复 WAN 自动解析。手工配置的其他转发链仍需单独核对。
- 请勿还原旧 feeds、独立 Argon 插件或跨版本的内核模块。模块 ABI 以本次 manifest 中完整的 `kernel` 版本为准。

## 设备验收清单

确认分区匹配、备份完成且具备恢复手段后，使用干净配置分别验收：

1. 不插网线连接两个既定 SSID，访问 `192.168.10.1` / LuCI；核对实际 HE160、802.11r 和连接状态。
2. 完成 WAN 上网与普通 DNS 查询。
3. 按上面的步骤配置真实节点，验证 GFW 命中/未命中、国内直连，以及 TCP 80/443、其他 TCP 端口和 UDP 的行为。
4. 检查 MosDNS 5335 监听、广告过滤、无 DNS 循环；再重启确认无线和配置持续正常。
5. 单独验证保留配置升级，不把它与干净初始化混为一谈。
6. 在代理未配置时通过 WAN 完成腾讯公网 NTP 校时，核对上海时区，并检查重启后的首次校时。
7. 核对实际 `/overlay` 容量、正常使用/加载规则后的 RAM 和 nlbwmon 进程；对照客户端传输量检查卸载下的统计偏差。
   验证手动导出历史，并确认接受默认 RAM 数据在重启后丢失。

## 致谢与许可

基于 [P3TERX/Actions-OpenWrt](https://github.com/P3TERX/Actions-OpenWrt)，感谢 OpenWrt、
PassWall 2、MosDNS、Argon 及所用 GitHub Actions 的维护者。
本仓库脚本沿用 [MIT](LICENSE) 许可；固件内各组件遵循各自许可证。

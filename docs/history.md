# 2026 年 10 月历史验证记录

以下为当时的功能组合和测试结论，当前版本见 [README](../README.md) 和 [优化记录](optimization.md)。旧链接可能因发布保留策略失效。

## 访问修复与双布局交付（2026-10-24）

- 将裸 LAN IP 改为明确的 `/24`，删除可能残留的错误掩码并明确 DHCP 服务。
- Dropbear 默认启用、LAN 22；ttyd 默认启用、LAN 7681、root 自动登录，均检查必要 UCI 提交与开机启用失败。
- stock、完整 ubootmod、精简 recovery 分别解析依赖、检查实际 manifest、校验镜像身份和独立资源预算。
- 新增分阶段迁移、原始分区备份与 ubootmod 救援脚本；默认只检查，写入需显式参数。
- [迁移与恢复指导](ubootmod.md) 说明适用条件、TFTP、内存/闪存预算与无法保证一键回原厂的限制。

2026-10-24 已在 Docker 内完成真实 feeds/defconfig、完整 stock、完整 ubootmod 和精简 recovery 构建。
实际 manifest、设备标识、镜像内初始化脚本、UBI 容量模型及全部 SHA-256 检查通过。
三个 profile 的配置输入摘要一致；本地固件在提交前编译，`build-sources.json` 如实记录工作树有改动的状态。

| 镜像 | 实际文件大小 | 扣除 UBI 预留后的逻辑数据容量 |
| --- | ---: | ---: |
| stock sysupgrade `.bin` | 72,714,544 字节，69.35 MiB | 9,650,176 字节，9.20 MiB（按现行模型重算） |
| ubootmod sysupgrade `.itb` | 74,354,998 字节，70.91 MiB | 27,553,792 字节，26.28 MiB（按现行模型重算），已计入两个 1 MiB 环境卷及 16 MiB recovery，门槛 16 MiB |
| 精简 recovery FIT | 8,912,896 字节，8.50 MiB | 放入预留的 16 MiB 恢复卷 |
| 精简 factory UBI | 10,223,616 字节，9.75 MiB | 通过 stock 30 MiB 迁移分区的独立检查 |

这些数据容量**尚未扣除 UBIFS 文件系统开销，也不是实机 `df`**。ubootmod 的空间增加来自分区布局；
其 FIT 使用 gzip 内核封装，文件本身略大于 stock。stock 的 root 负载仍为 68,198,400 字节，
本轮没有增加日常插件或删减原先保留的核心。精简恢复环境的普通文件合计 21,803,109 字节（解压后），
其中 `mtd-rw.ko` 为 5,312 字节；其独立压缩增量及实机加载内存尚未单独测量，不将解压文件大小当作启动 RAM 峰值。

本轮实际验证：

- ShellCheck、actionlint 和 14 项离线容量/迁移测试通过。覆盖错位分区、损坏或异机备份、缺少确认、
  格式化失败、持久根文件系统、错误升级镜像、BL2 回读失败后停止，以及救援仅执行正式升级的边界。
- 从两种正式镜像和实际 recovery FIT ramdisk 运行真实 BusyBox/UCI；验证 `/24`、DHCP、倒序双频、
  LAN 监听设置、重复执行幂等、必要提交失败及重试。完整镜像覆盖 network/dhcp/dropbear/ttyd/system/wireless 六组，
  recovery 覆盖除 ttyd 外的五组。三种镜像 BusyBox 二进制的 SHA-256 相同，实际验证迁移所用 hexdump/head 参数可用。
- 真实 Dropbear 完成密钥认证及远程命令；两种正式镜像的 ttyd WebSocket 完成自动 root 登录和命令执行。
  服务测试使用容器内回环高端口，UCI 中默认端口仍为 LAN SSH 22、ttyd 7681。
- 三种镜像各用实际 dnsmasq 与 BusyBox udhcpc 完成广播 DHCPv4 的 DISCOVER → OFFER → REQUEST → ACK，
  核对租约位于 `192.168.10.100–249`、掩码 `255.255.255.0`、网关 `192.168.10.1`。
  测试使用 `--network none` 容器内的 veth；为让 QEMU 的原始套接字收到完整校验和，关闭该测试 veth 的校验和卸载。
  固件原有的软硬件流量卸载配置保留。可用 `./scripts/test-dhcp.sh stock`（或 `ubootmod` / `recovery`）复验。
- 三份交付归档及各自内部校验清单均已核验；构建产物位于忽略提交的 `build-output/release`。

未连接或刷写路由器；无线、WAN、PPE、UBIFS 实际余量、峰值 RAM、长期稳定性、BL2/FIP 写入和 TFTP 救砖仍须真机验收。
迁移脚本的离线测试不等于已经在 NAND 上验证写入或回滚。下方链接和旧镜像数据为历史记录。

当次 stock SHA-256：`86c9f2448a6376b00ebbaf118509e50edade0003cbce2f850791cba587a5039f`。
ubootmod SHA-256：`1765829f01bd47360c63ee0ffed453fb605c57201067f49868c33200fbf6b8ee`。

## 2026 年 10 月 23 日及之前的验证

本次修改针对已复现的构建/配置错误与升级兼容性。此前使用中的未知现象没有日志或实机证据，
不能据此声称找到根因或“稳定性已修复”。

### 家庭资源约束、腾讯公网 NTP、nlbwmon（2026-10-23）

- 保留原代理核心与 MosDNS，新增 nlbwmon，并补充项目维护与资源验收原则。
- shell 语法、ShellCheck、actionlint、真实 Linux feeds/defconfig 和工作流原样依赖检查已通过；
  实际 manifest 包含 nlbwmon、官方 LuCI/中文包，不含旧 PassWall。
  锁定 feeds 中未选中 WeeChat 的递归依赖诊断和 Prosody 缺失依赖警告仍存在，未通过隐藏警告冒充修复。
- [完整 stock 构建 #39947267273](https://github.com/Zander-1024/Redmi-AX6000-Openwrt/actions/runs/39947267273)
  已通过，并公开 [本轮固件 Release](https://github.com/Zander-1024/Redmi-AX6000-Openwrt/releases/tag/ax6000-passwall2-v25.12.6-20261023T130538Z-39947267273-1)。
  全部 12 个文件的 SHA-256、两份校验清单中对应项、与 Actions Artifact 的逐文件一致性均已核对。
  实际镜像通过包清单及新增的 8 MiB 数据容量门禁；构建输入配置、源码锁和镜像内初始化脚本与提交内容一致。
- 从该新镜像提取真实 UCI/BusyBox，验证旧 NTP 列表替换、上海时区、客户端启用/服务端关闭、
  倒序双频配置、连续执行幂等，以及 system/nlbwmon 提交失败、nlbwmon 配置缺失后的保留和重试。
  三个腾讯公网时间源均收到有效 NTP 回包；这不是用户路由器 WAN 首次校时的实测。
- 新镜像内的 nlbwmon 在隔离的 LAN → 路由/NAT → 测试 WAN 中统计真实 1 MiB HTTP 传输：
  客户端下载计数为 1,058,906 字节（含网络开销），实际执行数据库提交；不是伪造记录或只记录调用。
  单独运行时 RSS 为 956 KiB；上方组合负载快照不等于整机或峰值。
- 实际运行新镜像的 ubus/rpcd/uhttpd 和中文 LuCI/Argon：带宽监控显示对应客户端 MAC、下载量和图表；
  配置页显示 10,000 条、3 代、RAM 数据路径及 30 秒/24 小时间隔。
  点击“生成备份”所得归档与真实已提交数据库逐字节一致。浏览器仅允许本机地址；
  可选的 GitHub OUI 厂商库请求被拦截时，统计和图表仍正常显示。
- 新 manifest 门禁实际拒绝缺少 nlbwmon 的上一轮镜像；隔离的容量边界样本超出预算 1 字节时被拒绝。

### 既有 PassWall 2 / MosDNS 验证范围

2026-10-23 构建中的 Xray、Sing-box、V2Ray、Hysteria、MosDNS 二进制分别与[更早构建](https://github.com/Zander-1024/Redmi-AX6000-Openwrt/actions/runs/39916403287)
逐一核对 SHA-256 一致。以下为当时已执行的代理与 DNS 行为验证；本次访问修复没有重跑整套代理流量场景：

- 真实初始化器通过正常/倒序双频、无末尾换行保留项、缺失频段/服务配置、九个包提交失败、
  重试和连续执行；旧节点资料及同名真实节点保留，旧客户端/firewall/tracker 接管项被禁用或移除。
- 使用打包的 Lua 生成器、真实 GeoSite/GeoIP 和 geoview 生成配置/SRS，分别通过 Xray 与 Sing-box 配置检查；
  隔离 HTTP/SOCKS 场景验证 GFW 走代理、国内/私网/未命中走直连。
  本机 DNS 改为 `remote` 时实际解析超时，恢复 `direct` 后解析和访问恢复。
- 用实际 MosDNS 初始化器和 geo2txt 生成默认 profile，真实核心验证本地 hosts、
  GeoSite 广告域名及子域名返回 `0.0.0.0`，未以简化 DNS fixture 代替广告过滤。
- 实际中文 LuCI/Argon 页面验证默认关闭的代理主开关、AX6000 分流、本机 DNS 直连及旧菜单移除。
  容器缺少路由器内核模块，页面的组件提示不能据此判定实机模块状态。
- Update Checker 此前实际运行已验证源码 SHA，但因缺少专用 `ACTIONS_TRIGGER_PAT` 失败且未保存触发缓存；
  未宣称跨工作流 dispatch 已通过。

### 上一轮发布镜像与容量

文件：`openwrt-mediatek-filogic-xiaomi_redmi-router-ax6000-stock-squashfs-sysupgrade.bin`。

| 度量 | 数值 | 口径 |
| --- | ---: | --- |
| sysupgrade 文件 | 72,714,544 字节，约 69.35 MiB | 比上一轮增加 40,960 字节（40 KiB），是整轮改动而非 nlbwmon 单包增量 |
| kernel 负载 | 4,507,520 字节 | stock 30 MiB `ubi_kernel` |
| root 负载 | 68,198,400 字节 | stock 80 MiB `ubi` |
| 剩余逻辑数据容量估算 | 9,650,176 字节，约 9.20 MiB | 按整片 128 MiB NAND 预留 20 个坏块及 6 个 UBI 元数据块，尚未扣除 UBIFS 文件系统开销 |

SHA-256：

```text
02399fadc10c0ec9bb575e9fabcfb941bd7bfb019549bd50b63d55e8b1d4d593
```

容量门禁保留的是 UBI 逻辑数据容量，不是刷机后 `df` 的可用空间；实机坏块、UBIFS 格式化和后续配置会继续影响余量。
本轮未连接或刷写路由器，未提供真实外部代理节点；这些编译、容器和网页证据不能替代实机 WAN、无线、
硬件卸载准确性、峰值内存或长期稳定性验收。

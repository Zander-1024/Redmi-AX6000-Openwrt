#!/usr/bin/env python3
"""Generate the release description from the two validated images."""
import json
import os
import sys
from pathlib import Path

from artifacts import profile_files, sha256
from firmware import MIB


def notes(output):
    full = output / 'ubootmod'
    manifest = full / profile_files('ubootmod')['manifest']
    packages = dict(line.split(' - ', 1) for line in manifest.read_text().splitlines())
    versions = [('luci-app-passwall2', 'PassWall 2'), ('xray-core', 'Xray'), ('hysteria', 'Hysteria'),
                ('v2ray-core', 'V2Ray'), ('v2ray-plugin', 'V2Ray plugin'), ('mosdns', 'MosDNS'),
                ('luci-theme-argon', 'Argon'), ('v2ray-geoip', 'GeoIP'), ('v2ray-geosite', 'GeoSite')]
    lock = dict(line.split('=', 1) for line in (full / 'sources.lock').read_text().splitlines()
                if line and not line.startswith('#'))
    sources = json.loads((full / 'build-sources.json').read_text())
    commit = sources['configuration_git_commit']
    if os.getenv('GITHUB_ACTIONS') == 'true' and (sources['configuration_dirty'] or commit != os.getenv('GITHUB_SHA')):
        raise ValueError('Refusing to publish firmware built from a different configuration than the workflow commit')
    print(f"## Redmi Router AX6000 (RB06) · OpenWrt {lock['OPENWRT_REF']}\n")
    print("先用 `cat /tmp/sysinfo/board_name` 核对当前 OpenWrt 布局，备份后再操作。")
    print("已使用官方 ubootmod 请只下载 **ax6000-ubootmod.tar.gz**，解压后选其中的 sysupgrade.itb。")
    print("第三方 U-Boot 不一定兼容。标识不符或 `sysupgrade -T` 检查失败请停止，切勿强刷。\n")
    print("| 设备标识 | 归档 | 镜像大小 | 逻辑数据余量 |")
    print("| --- | --- | ---: | ---: |")
    checksums = []
    for mode, key in [('ubootmod', 'ubi'), ('stock', 'root')]:
        image = output / mode / profile_files(mode)['sysupgrade']
        capacity = json.loads((output / mode / 'capacity.json').read_text())[key]
        print(f'| `xiaomi,redmi-router-ax6000-{mode}` | ax6000-{mode}.tar.gz | '
              f'{image.stat().st_size / MIB:.2f} MiB | {capacity["logical_data_bytes"] / MIB:.2f} MiB |')
        checksums.append(f'{sha256(image)}  {image.name}')
    print('\n容量已扣除 UBI 元数据与坏块预留，尚未扣除实机 UBIFS 开销。迁移与救援请先阅读 migration-and-recovery.md。')
    print('\n### 正式镜像内的软件包\n')
    print('、'.join(f'{label} `{packages[name]}`' for name, label in versions) + '。')
    print('PassWall 2 选用 Xray，不含 Sing-box。升级后主开关、ACL 和 Socks 关闭。')
    print('如果原 GFW 出站依赖 Sing-box 或对应节点已删除，此规则会恢复直连。启用前请重新选择可用的 Xray 节点。')
    print('关闭按直连 DNS 结果和国内 IP 提前放行的两项优化，避免共享地址的域名跳过 Xray 分流。启用代理时 CPU 负载可能增加。')
    print('普通 DNS 保留独立解析，MosDNS 只处理转给它的查询。')
    print('\n首次初始化请修改 Wi-Fi 和 root 密码。**LAN 内的 ttyd 自动登录 root，可绕过 LuCI 认证。**')
    print('镜像已通过构建与 QEMU 测试，无线、WAN、硬件卸载和长期稳定性仍待实机验证。')
    print('\n### 升级镜像 SHA-256\n')
    print('```text\n' + '\n'.join(checksums) + '\n```')
    print('\n下载后请先用 Release 的 SHA256SUMS 校验归档，再核对归档内的校验清单。')
    print(f"\nOpenWrt `{sources['openwrt']}` · 配置基线 `{commit}`")
    if sources['configuration_dirty']:
        print(f"\n本地构建包含未提交的修改。构建输入摘要为 `{sources['configuration_inputs_sha256']}`。")
        return
    if os.getenv('GITHUB_REPOSITORY'):
        server = os.getenv('GITHUB_SERVER_URL', 'https://github.com')
        base = f"{server}/{os.environ['GITHUB_REPOSITORY']}/blob/{commit}"
        print(f'\n[升级与节点配置]({base}/README.md) · [优化与测试记录]({base}/docs/optimization.md)')


if __name__ == '__main__':
    notes(Path(sys.argv[1]))

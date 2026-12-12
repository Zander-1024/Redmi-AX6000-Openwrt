#!/usr/bin/env python3
"""Generate one exact device configuration; .config remains the stock baseline."""
import subprocess
import sys
from pathlib import Path

root, tree, mode = Path(__file__).resolve().parent.parent, Path(sys.argv[1]), sys.argv[2]
if mode not in {'stock', 'ubootmod', 'recovery'}:
    raise SystemExit('Unknown build mode')
config = (root / ('configs/recovery.config' if mode == 'recovery' else '.config')).read_text()
if mode == 'ubootmod':
    config = config.replace('DEVICE_xiaomi_redmi-router-ax6000-stock=y',
                            'DEVICE_xiaomi_redmi-router-ax6000-ubootmod=y')
(tree / '.config').write_text(config)
(tree / 'requested.config').write_text(config)

# Apply minimal changes to copies of the locked init scripts. Leave the source
# feeds pristine and never install ttyd into the recovery overlay.
init = tree / 'files/etc/init.d'
init.mkdir(parents=True, exist_ok=True)
services = {'dropbear': ('package/network/services/dropbear/files/dropbear.init', 'dropbear-lan')}
if mode != 'recovery':
    services['ttyd'] = ('feeds/packages/utils/ttyd/files/ttyd.init', 'ttyd-lan')
    services['mosdns'] = ('feeds/mosdns/luci-app-mosdns/root/etc/init.d/mosdns', 'mosdns-writes')
for service, (source, patch_name) in services.items():
    dest = init / service
    with (root / f'patches/{patch_name}.patch').open('rb') as patch:
        subprocess.run(['patch', '--batch', '--forward', '--fuzz=0', '-o', str(dest),
                        str(tree / source)], stdin=patch, check=True)
    dest.chmod(0o755)

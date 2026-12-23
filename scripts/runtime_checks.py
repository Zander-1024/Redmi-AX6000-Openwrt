"""Checks run against the extracted image, with no network or device writes."""
import json
import shlex

# The Go version selected by golang1.27 in the pinned OpenWrt packages feed.
PROXY_GO_VERSION = "go1.27.5"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_options(run, expected, absent=()):
    for key, value in expected.items():
        actual = run('uci -q get ' + shlex.quote(key)).stdout.strip()
        require(actual == value, f'Unexpected value for {key}')
    for key in absent:
        result = run('uci -q get ' + shlex.quote(key), success=False)
        require(result.returncode == 1, f'Expected absent option: {key}')


def check_proxy_components(run, root):
    """Verify actual ARM64 binaries and nftables modules used by PassWall 2."""
    for package, module in [('nft-core', 'nft_redir'), ('nft-tproxy', 'nft_tproxy')]:
        files = list((root / 'lib/modules').glob(f'*/{module}.ko'))
        autoload = (root / 'etc/modules.d' / package).read_text().splitlines()
        require(len(files) == 1 and files[0].stat().st_size and module in autoload,
                f'Missing {module} module or autoload entry')
    xray = run('xray version').stdout.splitlines()[0]
    plugin = run('v2ray-plugin -version').stdout.splitlines()
    require(xray.startswith('Xray ') and xray.endswith(f'({PROXY_GO_VERSION} linux/arm64)'),
            f'Unexpected Xray build: {xray}')
    require(plugin[0].startswith('v2ray-plugin v') and f'- go/version: {PROXY_GO_VERSION}' in plugin,
            f'Unexpected v2ray-plugin build: {plugin}')
    return {'xray-core': xray.split()[1], 'v2ray-plugin': plugin[0].split()[1].removeprefix('v'),
            'mosdns': run('mosdns version').stdout.strip().removeprefix('v')}


def check_lan_bindings(run, full):
    # Exercise the shipped service functions and real network.sh/jsonfilter.
    # Only netifd status and the procd command receiver are fixtures.
    common = """
. /lib/functions.sh
. /lib/functions/network.sh
extra_command() { :; }
procd_open_instance() { echo OPEN; }
procd_close_instance() { :; }
procd_add_mdns() { :; }
procd_set_param() { echo "$*"; }
procd_append_param() { echo "$*"; }
procd_add_reload_trigger() { :; }
procd_add_interface_trigger() { echo "TRIGGER $*"; }
enable=1
"""
    commands = {
        'dropbear': ("""
. /etc/init.d/dropbear
Interface=$(uci get dropbear.main.Interface)
Port=$(uci get dropbear.main.Port)
PasswordAuth=1 RootPasswordAuth=1 RootLogin=1 GatewayPorts=0
LocalPortForward=1 RemotePortForward=1 IdleTimeout=0 SSHKeepAlive=0
MaxAuthTries=0 RecvWindowSize=0 mdns=0
dropbear_instance main 0
""", 'command -p 192.168.10.1:22')
    }
    if full:
        commands['ttyd'] = ("""
. /etc/init.d/ttyd
interface=$(uci get ttyd.main.interface)
port=$(uci get ttyd.main.port)
command=$(uci get ttyd.main.command)
readonly=0 check_origin=1
ttyd_instance main 0
""", 'command /usr/bin/ttyd -p 7681 -i br-lan -W -O')
        trigger = run(common + '. /etc/init.d/ttyd; service_triggers')
        require('TRIGGER interface.* lan /etc/init.d/ttyd reload' in trigger.stdout,
                'ttyd is missing the LAN retry trigger')
    lan = {'interface': 'lan', 'up': True, 'l3_device': 'br-lan',
           'ipv4-address': [{'address': '192.168.10.1', 'mask': 24}]}
    wan = {'interface': 'wan', 'up': True, 'l3_device': 'wan',
           'ipv4-address': [{'address': '192.0.2.1', 'mask': 24}]}
    for service, (command, expected) in commands.items():
        scenarios = [([wan], False), ([wan, dict(lan, **{'ipv4-address': []})], False), ([wan, lan], True)]
        if service == 'ttyd':
            scenarios.extend([([dict(lan, up=False)], False), ([dict(lan, l3_device='')], False)])
        for interfaces, ready in scenarios:
            status = shlex.quote(json.dumps({'interface': interfaces}))
            result = run(common + f'__NETWORK_CACHE={status}\n' + command, success=False)
            if ready:
                require(result.returncode == 0 and expected in result.stdout.splitlines()
                        and '192.0.2.1' not in result.stdout,
                        f'{service}: invalid LAN command: {result.stdout} {result.stderr}')
            else:
                require(result.returncode == 1 and 'OPEN' not in result.stdout,
                        f'{service}: unexpected instance without LAN: {result.stdout} {result.stderr}')


def check_defaults(run, root, full, quick):
    access = '/bin/sh /etc/uci-defaults/90-ax6000-access'
    custom = '/bin/sh /etc/uci-defaults/zzz-custom'
    expected = {
        'network.lan.ipaddr': '192.168.10.1/24', 'network.lan.proto': 'static',
        'dhcp.lan.ignore': '0', 'dhcp.lan.start': '100', 'dhcp.lan.limit': '150',
        'dhcp.lan.leasetime': '12h', 'dhcp.@dnsmasq[0].local': '/lan/',
        'dhcp.@dnsmasq[0].resolvfile': '/tmp/resolv.conf.d/resolv.conf.auto',
        'dropbear.main.enable': '1', 'dropbear.main.Port': '22', 'dropbear.main.Interface': 'lan',
        'dropbear.main.PasswordAuth': 'on', 'dropbear.main.RootPasswordAuth': 'on',
        'dropbear.extra.enable': '0', 'dropbear.extra.Interface': 'lan',
        'system.@system[0].zonename': 'Asia/Shanghai', 'system.@system[0].timezone': 'CST-8',
        'system.ntp.enabled': '1', 'system.ntp.enable_server': '0',
        'system.ntp.server': 'ntp.tencent.com ntp1.tencent.com ntp2.tencent.com',
        'wireless.ap2.ssid': 'Openwrt', 'wireless.default_radio5.ssid': 'Openwrt5G',
        'wireless.radio5.htmode': 'HE160', 'wireless.guest.ssid': 'Guest',
        'wireless.guest.disabled': '1', 'wireless.secondary.ssid': 'Existing',
        'wireless.client.mode': 'sta', 'wireless.client.ssid': 'Upstream',
    }
    for radio, ap in [('radio2', 'ap2'), ('radio5', 'default_radio5')]:
        for field, value in [('country', 'CN'), ('channel', 'auto'), ('disabled', '0')]:
            expected[f'wireless.{radio}.{field}'] = value
        for field, value in [('key', '12345678'), ('encryption', 'psk2+ccmp'), ('disabled', '0'),
                             ('ieee80211r', '1'), ('mobility_domain', '1111'), ('ft_over_ds', '0'),
                             ('ft_psk_generate_local', '1'), ('reassociation_deadline', '20000')]:
            expected[f'wireless.{ap}.{field}'] = value
    absent = ['network.lan.netmask', 'dropbear.main.DirectInterface', 'wireless.guest.key',
              'wireless.secondary.key', 'dhcp.@dnsmasq[0].server', 'dhcp.@dnsmasq[0].noresolv']
    if full:
        expected.update({
            'ttyd.main.enable': '1', 'ttyd.main.interface': '@lan', 'ttyd.main.port': '7681',
            'ttyd.main.command': '/bin/login -f root', 'ttyd.main.url_arg': '0',
            'ttyd.main.check_origin': '1', 'ttyd.extra.enable': '0', 'ttyd.extra.interface': '@lan',
        })
        absent.extend(['ttyd.main.credential', 'ttyd.main.url_override'])
        run('[ -L /etc/rc.d/S99ttyd ]')
    run('[ -L /etc/rc.d/S19dropbear ]')
    check_options(run, expected, absent)
    check_lan_bindings(run, full)
    failed = []

    def retry(script, packages, setting):
        before = run('uci export').stdout
        run(script)
        require(run('uci export').stdout == before, f'Not idempotent: {script}')
        if quick:
            return
        flag = root / 'tmp/fail-set'
        flag.write_text(setting)
        result = run(script, success=False)
        flag.unlink()
        require(result.returncode == 1 and setting in result.stderr, f'Write failure not handled: {setting}')
        run(script)
        for package in packages:
            flag = root / 'tmp/fail-commit'
            flag.write_text(package)
            result = run(script, success=False)
            flag.unlink()
            require(result.returncode == 1, f'Commit failure not handled: {package}')
            run(script)
            failed.append(package)
        require(run('uci export').stdout == before, f'Retry changed defaults: {script}')

    access_packages = ['network', 'dhcp', 'dropbear', 'system', 'wireless']
    if full:
        access_packages.append('ttyd')
    retry(access, access_packages, 'wireless.ap2.key')
    # A guest-only band must not qualify as a LAN AP. A changed passphrase
    # must survive a retry or config-preserving upgrade, including shell spaces.
    run("uci set wireless.ap2.network=guest; uci set 'wireless.ap2.key=retained test passphrase'; uci commit wireless")
    require(run(access, success=False).returncode == 1, 'Missing LAN AP accepted')
    run('uci set wireless.ap2.network=lan; uci commit wireless')
    run(access)
    check_options(run, {'wireless.ap2.key': 'retained test passphrase', 'wireless.guest.ssid': 'Guest'})
    if not full:
        require(not (root / 'etc/uci-defaults/zzz-custom').exists(), 'Unexpected plugin defaults in recovery')
        return failed

    keep = root / 'etc/sysupgrade.conf'
    keep.write_text('/etc/existing')
    (root / 'etc/config/passwall').write_text("""config global
 option enabled '1'
config nodes 'retained'
 option address 'node.invalid'
""")
    run("""uci set firewall.passwall=include
uci set firewall.passwall.path=/var/etc/passwall.include
uci set firewall.passwall2.reload=1
uci commit firewall
uci set 'passwall2.@global_rules[0].update_week_mode=7'
uci set passwall2.rulenode.write_ipset_direct=1
uci set passwall2.rulenode.enable_geoview_ip=1
uci set passwall2.rulenode.ax6000_gfw=missing
uci set passwall2.rulenode.type=sing-box
uci commit passwall2
uci set 'dhcp.@dnsmasq[0].noresolv=1'
uci add_list 'dhcp.@dnsmasq[0].server=127.0.0.1#5335'
uci commit dhcp
uci set mosdns.config.stats_dump_file=1
uci set mosdns.config.dump_file=1
uci set mosdns.config.geo_auto_update=1
uci commit mosdns
""")
    run(custom)
    check_options(run, {
        'luci.main.lang': 'zh_cn', 'luci.main.mediaurlbase': '/luci-static/argon',
        'firewall.@defaults[0].flow_offloading': '1', 'firewall.@defaults[0].flow_offloading_hw': '1',
        'firewall.passwall2.path': '/var/etc/passwall2.include',
        'passwall.@global[0].enabled': '0', 'passwall.retained.address': 'node.invalid',
        'passwall2.@global[0].enabled': '0', 'passwall2.@global[0].acl_enable': '0',
        'passwall2.@global[0].socks_enabled': '0', 'passwall2.@global[0].log_node': '0',
        'passwall2.@global[0].node': 'rulenode', 'passwall2.rulenode.type': 'Xray',
        'passwall2.rulenode.default_node': '_direct',
        'passwall2.rulenode.write_ipset_direct': '0',
        'passwall2.rulenode.enable_geoview_ip': '0',
        'passwall2.rulenode.ax6000_gfw': '_direct', 'passwall2.ax6000_gfw.domain_list': 'geosite:gfw',
        'passwall2.@global_forwarding[0].tcp_redir_ports': '80,443',
        'passwall2.@global_forwarding[0].udp_redir_ports': '1:65535',
        'passwall2.@global[0].remote_dns_protocol': 'udp',
        'passwall2.@global[0].remote_dns': '127.0.0.1:5335', 'passwall2.@global[0].remote_dns_detour': 'direct',
        'mosdns.config.enabled': '1', 'mosdns.config.listen_address': '127.0.0.1',
        'mosdns.config.listen_port': '5335', 'mosdns.config.redirect': '0', 'mosdns.config.local_dns_redirect': '0',
        'mosdns.config.geo_auto_update': '0', 'mosdns.config.ad_source': 'geosite.dat',
        'nlbwmon.@nlbwmon[0].database_directory': '/var/lib/nlbwmon',
        'nlbwmon.@nlbwmon[0].database_limit': '10000', 'nlbwmon.@nlbwmon[0].database_generations': '3',
        'nlbwmon.@nlbwmon[0].database_prealloc': '0', 'nlbwmon.@nlbwmon[0].database_compress': '1',
        'nlbwmon.@nlbwmon[0].refresh_interval': '30s', 'nlbwmon.@nlbwmon[0].commit_interval': '24h',
    }, ['firewall.passwall', 'firewall.passwall2.reload', 'passwall2.examplenode',
        'passwall2.@global_rules[0].update_week_mode',
        'dhcp.@dnsmasq[0].noresolv', 'dhcp.@dnsmasq[0].server'])
    plugin_packages = ['luci', 'firewall', 'passwall', 'passwall2', 'mosdns', 'nlbwmon']
    if (root / 'etc/config/ucitrack').exists():
        plugin_packages.append('ucitrack')
    retry(custom, plugin_packages, 'mosdns.config.listen_address')
    run("""uci set passwall2.saved=nodes
uci set passwall2.saved.type=Xray
uci set passwall2.saved.address=node.invalid
uci set passwall2.rulenode.ax6000_gfw=saved
uci commit passwall2
uci set 'dhcp.@dnsmasq[0].noresolv=1'
uci set 'dhcp.@dnsmasq[0].resolvfile=/tmp/old'
uci add_list 'dhcp.@dnsmasq[0].server=127.0.0.1#5335'
uci add_list 'dhcp.@dnsmasq[0].server=127.0.0.1#5335'
uci add_list 'dhcp.@dnsmasq[0].server=/lan.test/192.0.2.1'
uci commit dhcp""")
    run(custom)
    check_options(run, {'passwall2.rulenode.ax6000_gfw': 'saved',
                        'dhcp.@dnsmasq[0].resolvfile': '/tmp/resolv.conf.d/resolv.conf.auto',
                        'dhcp.@dnsmasq[0].server': '/lan.test/192.0.2.1'}, ['dhcp.@dnsmasq[0].noresolv'])
    run("""uci set passwall2.saved.type=sing-box
uci commit passwall2
uci set 'dhcp.@dnsmasq[0].noresolv=1'
uci add_list 'dhcp.@dnsmasq[0].server=127.0.0.1#5335'
uci add_list 'dhcp.@dnsmasq[0].server=192.0.2.53'
uci commit dhcp""")
    run(custom)
    check_options(run, {'passwall2.rulenode.ax6000_gfw': '_direct', 'passwall2.saved.address': 'node.invalid',
                        'dhcp.@dnsmasq[0].noresolv': '1',
                        'dhcp.@dnsmasq[0].server': '/lan.test/192.0.2.1 192.0.2.53'})
    require(keep.read_text().splitlines() == ['/etc/existing', '/www/luci-static/argon/background/'],
            'Invalid or duplicate sysupgrade keep path')
    return failed


def dns_answer(name):
    """Send an A query to the packaged MosDNS, using only local rule matches."""
    import socket
    import struct

    labels = b''.join(bytes([len(part)]) + part.encode() for part in name.split('.'))
    request = bytes.fromhex('a61201000001000000000000') + labels + bytes.fromhex('0000010001')
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(8)
        sock.connect(('127.0.0.1', 5335))
        sock.send(request)
        response = sock.recv(2048)
    ident, flags, questions, answers, auth, extra = struct.unpack('!6H', response[:12])
    require(ident == 0xa612 and flags & 0x820f == 0x8000 and (questions, answers, auth, extra) == (1, 1, 0, 0)
            and response[12:len(request)] == request[12:] and response[-14:-10] == b'\0\1\0\1'
            and response[-6:-4] == b'\0\4', f'Invalid MosDNS A response for {name}')
    return socket.inet_ntoa(response[-4:])


def check_mosdns(run, root, start_service, stop_service):
    """Generate the real profile with the shipped geo databases, then serve DNS."""
    cron = root / 'etc/crontabs/root'
    other = '0 1 * * * /bin/true\n'
    cron.write_text(other + '0 2 * * * /usr/share/mosdns/mosdns.uc update\n')
    setup = """
. /lib/functions.sh
. /etc/init.d/mosdns
config_load mosdns
config_foreach get_config mosdns
crontab() { echo CRONTAB; }
delcron
setcron
"""
    require(run(setup).stdout.strip() == 'CRONTAB' and cron.read_text() == other,
            'Stale MosDNS schedule was not removed cleanly')
    require(not run(setup).stdout.strip(), 'Redundant crontab update')
    (root / 'etc/mosdns/rule/hosts.txt').write_text('full:ax6000.test 192.0.2.10\n')
    run(setup + """
mkdir -p /var/etc
"$MOSDNS_SCRIPT" v2dat_dump || exit 1
generate_config || exit 1
""")
    config = json.loads((root / 'tmp/etc/mosdns.json').read_text())
    require(config['api']['http'] == '127.0.0.1:9091' and config['log'] == {
        'level': 'error', 'file': '/var/log/mosdns.log', 'size': '1'}, 'Unexpected MosDNS API or log limits')
    plugins = {p['tag']: p['args'] for p in config['plugins'] if 'tag' in p}
    require(plugins['lazy_cache'] == {'size': 4096, 'lazy_cache_ttl': 86400}
            and plugins['stats_collector'] == {'capacity': 512}, 'Unexpected DNS cache, stats or dumps')
    for protocol in ('tcp_server', 'udp_server'):
        require(plugins[protocol]['listen'] == '127.0.0.1:5335', 'MosDNS must be loopback only')
    rules = root / 'tmp/mosdns'
    ads = (rules / 'geosite_category-ads-all.txt').read_bytes().count(b'\n')
    for name in ('geoip_cn.txt', 'geosite_cn.txt', 'geosite_geolocation-!cn.txt', 'geosite_apple.txt'):
        require((rules / name).stat().st_size > 0, f'Empty MosDNS rule file: {name}')
    service = start_service('/usr/bin/mosdns start -c /var/etc/mosdns.json -d /etc/mosdns', 5335)
    try:
        replies = {name: dns_answer(name) for name in ('ax6000.test', 'doubleclick.net', 'a.doubleclick.net')}
        require(replies == {'ax6000.test': '192.0.2.10', 'doubleclick.net': '0.0.0.0',
                            'a.doubleclick.net': '0.0.0.0'}, f'Unexpected DNS responses: {replies}')
    finally:
        stop_service(service)
    return {'ad_rule_lines': ads, 'rule_file_bytes': sum(p.stat().st_size for p in rules.glob('geo*.txt')),
            'udp_answers': replies, 'cache_entries': 4096, 'stats_entries': 512}

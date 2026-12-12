#!/usr/bin/env python3
"""Optional isolated Docker smoke test. Requires ARM64 binfmt for chroot."""
import base64
import contextlib
import http.client
import json
import os
import re
import secrets
import shlex
import signal
import socket
import subprocess
import sys
import time
import urllib.parse
import uuid
from pathlib import Path

from artifacts import sha256
from runtime_checks import require, dns_answer

ROOT = Path('/tmp/ax6000-root')
CHROOT = ['chroot', str(ROOT)]


def run(cmd):
    return subprocess.run(CHROOT + ['/bin/sh', '-ec', cmd], capture_output=True,
                          text=True, timeout=90, check=True).stdout


@contextlib.contextmanager
def service(command, port=None):
    process = subprocess.Popen(CHROOT + shlex.split(command), start_new_session=True)
    try:
        if port:
            for _ in range(300):
                require(process.poll() is None, f'Service failed: {command}')
                try:
                    with socket.create_connection(('127.0.0.1', port), timeout=.2):
                        break
                except OSError:
                    time.sleep(.1)
            else:
                raise TimeoutError(command)
        yield process
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)


def prepare(profile):
    require(profile in ('stock', 'ubootmod'), 'Expected a full profile')
    subprocess.run(['sha256sum', '-c', '--quiet', 'SHA256SUMS'], check=True, cwd='/evidence')
    evidence = json.loads(Path('/evidence/runtime.json').read_text())
    image = Path('/build/openwrt') / f'{profile}-verified-root.squashfs'
    require(sha256(image) == evidence['tested_root_sha256'], 'Wrong cached root filesystem')
    subprocess.run(['unsquashfs', '-no-progress', '-processors', '2', '-d', str(ROOT),
                    '-excludes', str(image), 'dev'], check=True, stdout=subprocess.DEVNULL)
    for folder in ('dev', 'tmp/lock', 'tmp/log', 'tmp/etc/passwall2', 'tmp/etc/passwall2_tmp',
                   'tmp/state', 'tmp/run/ubus', 'tmp/sysinfo'):
        (ROOT / folder).mkdir(exist_ok=True, parents=True)
    for name in ('null', 'zero', 'random', 'urandom'):
        node = (Path('/dev') / name).stat()
        os.mknod(ROOT / 'dev' / name, node.st_mode, node.st_rdev)
    (ROOT / 'tmp/sysinfo/board_name').write_text(f'xiaomi,redmi-router-ax6000-{profile}\n')
    (ROOT / 'etc/config/network').write_text("""config interface 'lan'
 option proto 'static'
 option ipaddr '192.168.10.1/24'
 option device 'br-lan'
config interface 'wan'
 option proto 'dhcp'
""")
    (ROOT / 'etc/config/system').write_text("config system\n option hostname 'OpenWrt'\n")
    try:
        run('true')
    except subprocess.CalledProcessError as error:
        raise RuntimeError(f'Check Docker ARM64 binfmt support: {error.stderr}') from error
    run("""for f in 30_luci-theme-argon 30_luci-theme-bootstrap luci-app-passwall2 luci-mosdns zzz-custom; do
    sh /etc/uci-defaults/$f
done""")
    run("""set +e
. /lib/functions.sh
. /etc/init.d/mosdns
config_load mosdns
config_foreach get_config mosdns
"$MOSDNS_SCRIPT" v2dat_dump || exit 1
generate_config || exit 1""")


def loopback_proxy():
    """Forward a real SOCKS request through Xray to a local test socket."""
    with socket.socket() as dest, socket.create_connection(('127.0.0.1', 11070), timeout=10) as client:
        dest.settimeout(10)
        dest.bind(('127.0.0.1', 0))
        dest.listen()
        with client.makefile('rb') as reply:
            client.sendall(bytes.fromhex('050100'))
            require(reply.read(2) == bytes.fromhex('0500'), 'SOCKS negotiation failed')
            client.sendall(bytes.fromhex('050100017f000001') + dest.getsockname()[1].to_bytes(2, 'big'))
            require(reply.read(4) == bytes.fromhex('05000001'), 'SOCKS connect failed')
            reply.read(6)
            with dest.accept()[0] as peer:
                peer.sendall(b'ax6000')
                require(reply.read(6) == b'ax6000', 'Xray loopback forwarding failed')


def generate_xray():
    # Exercise the same shell wrapper, Lua generator and Xray config check
    # as PassWall 2. Intercept process creation so Python owns the test server.
    run("""set +e
set -- probe
. /usr/share/passwall2/app.sh || exit 1
set -- probe
. /usr/share/passwall2/nftables.sh || exit 1
QUEUE_RUN=1
nftflag=1
DIRECT_DNS_PROTO=udp
DIRECT_DNS_SERVER=127.0.0.1
DIRECT_DNS_PORT=15354
ln_run() { [ "$3" = xray ] || exit 1; }
run_ipset_dns_server() { echo 'Unexpected direct DNS IP whitelist' >&2; exit 1; }
gen_nftset() { echo 'Unexpected early IP bypass rule' >&2; exit 1; }
run_xray flag=acl_default node=rulenode config_file=/tmp/xray.json socks_address=127.0.0.1 socks_port=11070 \\
    dns_listen_port=15353 direct_dns_query_strategy=UseIP remote_dns_protocol=udp \\
    remote_dns_udp_server=127.0.0.1 remote_dns_udp_port=5335 remote_dns_query_strategy=UseIPv4 remote_dns_detour=direct || exit 1
gen_shunt_list rulenode test4 test6 || exit 1
[ -z "$test4$test6" ]
""")
    return json.loads((ROOT / 'tmp/xray.json').read_text())


def selected_outbound(config):
    tags = [rule['outboundTag'] for rule in config['routing']['rules'] if rule.get('domains') == ['geosite:gfw']]
    require(len(tags) == 1 and tags[0].startswith('ax6000_gfw:'), 'Selected Xray server was lost')
    matches = [out for out in config['outbounds'] if out['tag'] == tags[0]]
    require(len(matches) == 1, 'Expected exactly one selected outbound')
    return matches[0]


def check_import():
    """Reimport local samples when saved subscription preferences name the removed core."""
    run("""for key in vmess_type vless_type trojan_type ss_type hysteria2_type; do
    uci set "passwall2.@global_subscribe[0].$key=sing-box"
done
uci commit passwall2""")
    ident = str(uuid.uuid4())
    password = secrets.token_urlsafe(16)
    vmess = json.dumps(dict(v='2', ps='vmess', add='192.0.2.111', port='1443', id=ident,
                            aid='0', net='tcp', type='none', host='', path='', tls=''))
    cred = base64.b64encode(f'aes-128-gcm:{password}'.encode()).decode()
    samples = {
        'vmess': 'vmess://' + base64.b64encode(vmess.encode()).decode(),
        'vless': f'vless://{ident}@192.0.2.112:1443?encryption=none&security=tls&sni=sample.example.org&type=tcp#vless',
        'trojan': f'trojan://{password}@192.0.2.113:443?security=tls&sni=sample.example.org#trojan',
        'shadowsocks': f'ss://{cred}@192.0.2.114:8388#ss',
        'hysteria2': f'hysteria2://{password}@192.0.2.115:443?sni=sample.example.org#hy2',
    }
    (ROOT / 'tmp/links.conf').write_text('\n'.join(samples.values()) + '\n')
    run('lua /usr/share/passwall2/subscribe.lua add offline')
    expected = {f'192.0.2.{i}': proto for i, proto in enumerate(samples, 111)}
    nodes = re.findall(r"^passwall2\.(\w+)\.address='(192\.0\.2\.\d+)'", run('uci show passwall2'), re.M)
    require(len(nodes) == len(samples) and {ip for _, ip in nodes} == expected.keys(), 'Incomplete node import')
    for node, address in nodes:
        require(run(f'uci get passwall2.{node}.type').strip() == 'Xray', 'Unexpected imported core')
        require(run(f'uci get passwall2.{node}.protocol').strip() == expected[address], 'Wrong imported protocol')
        run(f'uci set passwall2.rulenode.ax6000_gfw={node}; uci commit passwall2')
        outbound = selected_outbound(generate_xray())
        require(json.dumps(address) in json.dumps(outbound), 'Wrong imported outbound address')
    print('Xray import and configuration tests passed:', ', '.join(samples))


def check_selected_node():
    """A local SOCKS responder proves the GFW rule actually takes the selected outbound."""
    with socket.socket() as dest:
        dest.settimeout(15)
        dest.bind(('127.0.0.1', 0))
        dest.listen()
        run(f"""uci set passwall2.localtest=nodes
uci set passwall2.localtest.type=Xray
uci set passwall2.localtest.remarks=LocalTest
uci set passwall2.localtest.protocol=socks
uci set passwall2.localtest.address=127.0.0.1
uci set passwall2.localtest.port={dest.getsockname()[1]}
uci set passwall2.rulenode.ax6000_gfw=localtest
uci commit passwall2
/bin/sh /etc/uci-defaults/zzz-custom""")
        selected_outbound(generate_xray())
        with service('/usr/bin/xray run -c /tmp/xray.json', 11070):
            loopback_proxy()
            with socket.create_connection(('127.0.0.1', 11070), timeout=15) as client, client.makefile('rb') as reply:
                client.sendall(bytes.fromhex('050100'))
                require(reply.read(2) == bytes.fromhex('0500'), 'SOCKS negotiation failed')
                request = bytes.fromhex('050100030e') + b'www.google.com' + bytes.fromhex('01bb')
                client.sendall(request)
                require(reply.read(10).startswith(bytes.fromhex('05000001')), 'SOCKS connect failed')
                client.sendall(b'ax6000')
                with dest.accept()[0] as peer, peer.makefile('rb') as received:
                    peer.settimeout(10)
                    require(received.read(3) == bytes.fromhex('050100'), 'Missing SOCKS handshake')
                    peer.sendall(bytes.fromhex('0500'))
                    require(received.read(len(request)) == request, 'Unexpected outbound destination')
                    peer.sendall(bytes.fromhex('050000017f00000101bb'))
                    require(received.read(6) == b'ax6000', 'No proxied data')
                    peer.sendall(b'ok')
                    require(reply.read(2) == b'ok', 'No response through selected server')
        print('Saved GFW outbound and private direct route passed with a loopback test node')


def check_xray():
    rules = generate_xray()['routing']['rules']
    geo = [(key, r[key], r['outboundTag']) for r in rules for key in ('ip', 'domains') if key in r]
    require(geo == [('ip', ['geoip:private'], 'direct'), ('domains', ['geosite:gfw'], 'direct'),
                    ('domains', ['geosite:cn'], 'direct'), ('ip', ['geoip:cn'], 'direct')]
            and rules[-1]['outboundTag'] == 'direct', f'Unexpected shunt rules: {geo}')
    print(run('xray run -test -c /tmp/xray.json'))
    with service('/usr/bin/xray run -c /tmp/xray.json', 11070) as xray:
        loopback_proxy()
        print('Xray shunt rules and SOCKS loopback passed')
        rss(xray, 'Xray')


def rss(process, name):
    lines = Path(f'/proc/{process.pid}/status').read_text().splitlines()
    print(name, 'QEMU/guest', *(line for line in lines if line.startswith(('VmHWM:', 'VmRSS:'))))


def check_luci():
    password = secrets.token_urlsafe(24)
    hashed = subprocess.check_output(['openssl', 'passwd', '-6', '-stdin'], input=password + '\n', text=True).strip()
    shadow = ROOT / 'etc/shadow'
    shadow.write_text(re.sub(r'^root:[^:]*:', f'root:{hashed}:', shadow.read_text(), flags=re.M))
    conn = http.client.HTTPConnection('127.0.0.1', 18080, timeout=60)
    with contextlib.closing(conn):
        conn.request('GET', '/cgi-bin/luci/')
        login = conn.getresponse()
        require(login.status == 403 and '用户名' in login.read().decode(), 'Missing LuCI login page')
        conn.request('POST', '/cgi-bin/luci/', urllib.parse.urlencode(
            {'luci_username': 'root', 'luci_password': password}), {'Content-Type': 'application/x-www-form-urlencoded'})
        response = conn.getresponse()
        response.read()
        cookie = response.getheader('set-cookie', '').split(';')[0]
        require(response.status == 302 and cookie, 'LuCI authentication failed')
        for path in ('system/argon-config', 'services/passwall2/client', 'services/passwall2/node_list',
                     'services/passwall2/node_config/rulenode', 'services/mosdns/basic', 'services/mosdns/statistics',
                     'services/nlbw/display', 'services/nlbw/config', 'services/nlbw/backup', 'services/ttyd/ttyd'):
            conn.request('GET', '/cgi-bin/luci/admin/' + path, headers={'Cookie': cookie})
            page = conn.getresponse()
            body = page.read().decode()
            require(page.status == 200 and 'lang="zh-cn"' in body and 'luci-static/argon' in body,
                    f'LuCI failed on {path}: HTTP {page.status}')
            if 'passwall2' in path:
                require('Xray' in body, f'Missing Xray on {path}')
            print(f'LuCI zh-cn HTTP 200: {path}')


def main(profile):
    prepare(profile)
    # Resolve the fixture locally. No packet can leave this Docker network namespace.
    (ROOT / 'etc/mosdns/rule/hosts.txt').write_text('full:www.google.com 8.8.8.8\n')
    with service('/usr/bin/mosdns start -c /var/etc/mosdns.json -d /etc/mosdns', 5335) as dns, service('/sbin/ubusd'):
        require(dns_answer('doubleclick.net') == '0.0.0.0', 'MosDNS ad filtering failed')
        with service('/sbin/rpcd -t 30'):
            run('ubus -t 20 wait_for uci')
            check_xray()
            rss(dns, 'MosDNS')
            with service('/usr/sbin/uhttpd -f -h /www -p 127.0.0.1:18080 -x /cgi-bin -u /ubus -t 60', 18080):
                check_luci()
            check_selected_node()
            check_import()


if __name__ == '__main__':
    main(sys.argv[1])

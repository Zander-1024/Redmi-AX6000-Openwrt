#!/usr/bin/env python3
"""Execute image BusyBox/UCI and first-boot scripts under user-mode QEMU.

Fixtures stand in for board-generated config only. They do not prove radio or WAN.
"""
import contextlib
import json
import os
import pty
import select
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from runtime_checks import check_defaults, check_mosdns, check_proxy_components, require


def guest_command(root, stack):
    native = '--native-chroot' in sys.argv[3:]
    if not native and '--binfmt' not in sys.argv[3:]:
        return ['proot', '-0', '-r', str(root), '-b', '/dev', '-b', '/proc', '-w', '/',
                '-q', '/usr/bin/qemu-aarch64-static', '/bin/sh', '-c']

    # CI uses a private namespace; the local collector runs with --network none.
    # Docker's Linux VM may register disabled tunnel devices in each namespace.
    interfaces = {name for _, name in socket.if_nameindex()}
    if native:
        interfaces = {name for name in interfaces
                      if int((Path('/sys/class/net') / name / 'flags').read_text(), 16) & 1}
    require(os.geteuid() == 0 and interfaces == {'lo'},
            'chroot test requires an isolated network namespace with only loopback active')
    # Use a private PTY filesystem and no host block devices.
    subprocess.run(['mount', '-t', 'tmpfs', '-o', 'mode=755,nosuid,noexec', 'tmpfs', str(root / 'dev')], check=True)
    stack.callback(subprocess.run, ['umount', str(root / 'dev')], check=True)
    for name in ('null', 'zero', 'random', 'urandom', 'tty'):
        device = (Path('/dev') / name).stat()
        os.mknod(root / 'dev' / name, device.st_mode, device.st_rdev)
    pts = root / 'dev/pts'
    pts.mkdir()
    (root / 'dev/ptmx').symlink_to('pts/ptmx')
    (root / 'proc').mkdir(exist_ok=True)
    subprocess.run(['mount', '-t', 'devpts', '-o', 'newinstance,ptmxmode=0666,mode=620',
                    'devpts', str(pts)], check=True)
    stack.callback(subprocess.run, ['umount', str(pts)], check=True)
    return ['unshare', '--pid', '--fork', '--kill-child', '--mount-proc=' + str(root / 'proc'),
            'setpriv', '--no-new-privs', '--bounding-set=-all,+sys_chroot,+setuid,+setgid,+dac_override,+chown,+fowner',
            'chroot', str(root), '/bin/sh', '-c']


image, report = Path(sys.argv[1]), Path(sys.argv[2])
with tempfile.TemporaryDirectory(prefix='ax6000-runtime-') as temp, contextlib.ExitStack() as stack:
    root = Path(temp) / 'root'
    # The test runner supplies /dev. All other extraction errors remain fatal.
    subprocess.run(['unsquashfs', '-no-progress', '-processors', '1', '-d', str(root),
                    '-excludes', str(image), 'dev'],
                   check=True, stdout=subprocess.DEVNULL)
    (root / 'dev').mkdir(exist_ok=True)
    if (root / 'usr/bin/sing-box').exists() or (root / 'usr/bin/sing-box').is_symlink():
        raise ValueError('Unexpected Sing-box binary in image')
    ttyd_present = (root / 'usr/bin/ttyd').exists()
    config = root / 'etc/config'
    (root / 'tmp').mkdir(exist_ok=True)
    for name in ('lock', 'run', 'state', 'log'):
        (root / 'tmp' / name).mkdir(exist_ok=True)
    (config / 'network').write_text("""config interface 'lan'
 option proto 'static'
 option device 'br-lan'
 option ipaddr '192.168.10.1'
 option netmask '255.255.255.255'
""")
    (config / 'system').write_text("""config system
 option hostname 'OpenWrt'
config timeserver 'ntp'
 option enabled '1'
 list server 'old.invalid'
""")
    (config / 'wireless').write_text("""config wifi-device 'radio5'
 option band '5g'
config wifi-iface 'secondary'
 option device 'radio5'
 option network 'lan'
 option mode 'ap'
 option ssid 'Existing'
config wifi-iface 'default_radio5'
 option device 'radio5'
 option mode 'ap'
 option network 'lan'
 option disabled '1'
config wifi-device 'radio2'
 option band '2g'
config wifi-iface 'guest'
 option device 'radio2'
 option mode 'ap'
 option network 'guest'
 option ssid 'Guest'
 option disabled '1'
config wifi-iface 'client'
 option device 'radio2'
 option mode 'sta'
 option network 'lan'
 option ssid 'Upstream'
config wifi-iface 'ap2'
 option device 'radio2'
 option mode 'ap'
 option network 'lan'
""")
    (config / 'dropbear').write_text("""config dropbear 'main'
 option enable '0'
 option Port '2222'
 option Interface 'wan'
 option DirectInterface 'wan'
 option PasswordAuth 'off'
 option RootPasswordAuth 'off'
config dropbear 'extra'
 option enable '1'
 option Interface 'wan'
 option Port '22'
""")
    (config / 'ttyd').write_text("""config ttyd 'main'
 option enable '0'
 option interface '@wan'
 option port '9999'
 option command '/bin/login'
 option credential 'obsolete:obsolete'
 option url_override 'http://invalid.local'
config ttyd 'extra'
 option enable '1'
 option interface '@wan'
""")
    # Wrap only failure injection; every successful operation uses the image UCI.
    uci = root / 'sbin/uci'
    uci.rename(root / 'sbin/uci.real')
    uci.write_text("""#!/bin/sh
if [ -f /tmp/fail-commit ] && [ "$1" = commit ] && [ "$2" = "$(cat /tmp/fail-commit)" ]; then
    exit 97
fi
if [ -f /tmp/fail-set ] && [ "$1" = set ] && [ "${2%%=*}" = "$(cat /tmp/fail-set)" ]; then
    exit 97
fi
exec /sbin/uci.real "$@"
""")
    uci.chmod(0o755)
    # Keep runner paths, credentials and build variables out of the guest.
    env = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'HOME': '/root', 'LANG': 'C', 'PROOT_NO_SECCOMP': '1'}
    prefix = guest_command(root, stack)

    def run(command, success=True):
        result = subprocess.run(prefix + [command], env=env, capture_output=True, text=True, timeout=90)
        if success and result.returncode:
            raise RuntimeError(f'{command}\n{result.stdout}\n{result.stderr}')
        return result

    versions = {}
    if ttyd_present:
        versions = check_proxy_components(run, root)
        for name in ('30_luci-theme-argon', '30_luci-theme-bootstrap', 'luci-app-passwall2', 'luci-mosdns'):
            run('/bin/sh /etc/uci-defaults/' + name)
    access = '/bin/sh /etc/uci-defaults/90-ax6000-access'
    run(access)
    # Use OpenWrt's existing hexdump; its default BusyBox does not include od.
    run('for tool in hexdump head sha256sum jsonfilter mtd ubiformat ubidetach ubiattach ubimkvol ubiupdatevol fw_printenv; do command -v "$tool" >/dev/null || exit 1; done')
    (root / 'tmp/format-probe').write_bytes(b'UBI#payload')
    require(run("hexdump -n 4 -v -e '1/1 \"%02x\"' /tmp/format-probe").stdout == '55424923', 'hexdump')
    require(run('head -c 4 /tmp/format-probe').stdout == 'UBI#', 'head')
    quick = '--quick' in sys.argv[3:]
    failed = check_defaults(run, root, ttyd_present, quick)
    shunt = {}
    if ttyd_present:
        for key in ('type', 'protocol', 'write_ipset_direct', 'enable_geoview_ip'):
            shunt[key] = run('uci get passwall2.rulenode.' + key).stdout.strip()
    # A random password in the disposable fixture prevents Dropbear's stock
    # empty-root-password exception from making a key-login test meaningless.
    hashed = subprocess.check_output(['openssl', 'passwd', '-6', '-stdin'],
                                     input=os.urandom(32).hex() + '\n', text=True).strip()
    shadow = root / 'etc/shadow'
    lines = shadow.read_text().splitlines()
    for i, line in enumerate(lines):
        if line.startswith('root:'):
            fields = line.split(':')
            fields[1] = hashed
            lines[i] = ':'.join(fields)
    shadow.write_text('\n'.join(lines) + '\n')
    # Prove the selected login command accepts -f; no shared firmware password.
    pid, master = pty.fork()
    if pid == 0:
        os.execvpe(prefix[0], prefix + ['exec /bin/login -f root'], env)
    transcript = b''
    sent = False
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if select.select([master], [], [], 1)[0]:
                try:
                    block = os.read(master, 65536)
                except OSError:
                    break
                if not block:
                    break
                transcript += block
                if b'#' in transcript and not sent:
                    os.write(master, b"printf 'AX6000_%s\\n' AUTOLOGIN_OK; exit\n")
                    sent = True
                if b'AX6000_AUTOLOGIN_OK' in transcript:
                    break
    finally:
        os.close(master)
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        os.waitpid(pid, 0)
    require(b'AX6000_AUTOLOGIN_OK' in transcript, transcript.decode(errors='replace'))

    def start_service(command, port):
        process = subprocess.Popen(prefix + ['exec ' + command], env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   start_new_session=True)
        for _ in range(300):
            if process.poll() is not None:
                raise RuntimeError(f'Service exited: {command}')
            try:
                with socket.create_connection(('127.0.0.1', port), timeout=.1):
                    return process
            except OSError:
                time.sleep(.1)
        stop_service(process)
        raise RuntimeError(f'Service did not listen: {command}')

    def stop_service(process):
        # proot does not forward every signal to a traced QEMU child. Stop the
        # disposable service group, including login/session descendants.
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)

    # Isolated high loopback ports test actual packaged service binaries. LAN
    # addresses and port 22 are verified in UCI; no router hardware is implied.
    key = Path(temp) / 'client-key'
    subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(key)], check=True)
    auth = root / 'etc/dropbear/authorized_keys'
    auth.parent.mkdir(exist_ok=True)
    auth.write_bytes(Path(str(key) + '.pub').read_bytes())
    auth.chmod(0o600)
    run('dropbearkey -t ed25519 -f /tmp/test-hostkey')
    sshd = start_service('/usr/sbin/dropbear -F -E -p 127.0.0.1:22222 -r /tmp/test-hostkey', 22222)
    try:
        result = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=accept-new',
                                 '-o', 'UserKnownHostsFile=' + str(Path(temp) / 'known_hosts'),
                                 '-o', 'ConnectTimeout=10', '-i', str(key), '-p', '22222',
                                 'root@127.0.0.1', "printf 'AX6000_SSH_OK'"],
                                capture_output=True, text=True, timeout=30)
        require(result.returncode == 0 and 'AX6000_SSH_OK' in result.stdout, (result.stdout, result.stderr))
    finally:
        stop_service(sshd)

    dns = None
    if ttyd_present:
        dns = check_mosdns(run, root, start_service, stop_service)
        import websocket
        ttyd = start_service('/usr/bin/ttyd -i lo -p 17681 -W -O /bin/login -f root', 17681)
        try:
            ws = websocket.create_connection('ws://127.0.0.1:17681/ws', subprotocols=['tty'],
                                             origin='http://127.0.0.1:17681', timeout=15)
            try:
                ws.send(json.dumps({'AuthToken': '', 'columns': 80, 'rows': 24}))
                output = b''
                sent = False
                for _ in range(100):
                    packet = ws.recv()
                    if isinstance(packet, str):
                        packet = packet.encode()
                    if not packet:
                        break
                    if packet[:1] == b'0':
                        output += packet[1:]
                    if b'#' in output and not sent:
                        ws.send_binary(b"0printf 'AX6000_%s\\n' TTYD_OK; exit\n")
                        sent = True
                    if b'AX6000_TTYD_OK' in output:
                        break
                require(b'AX6000_TTYD_OK' in output, output.decode(errors='replace'))
            finally:
                ws.close()
        finally:
            stop_service(ttyd)
    backend = ('native chroot' if '--native-chroot' in sys.argv[3:]
               else 'binfmt chroot' if '--binfmt' in sys.argv[3:] else 'PRoot and QEMU')
    report.write_text(json.dumps({'image_binaries': f'BusyBox and UCI via {backend}',
                                 'lan': {'ipaddr': run('uci get network.lan.ipaddr').stdout.strip(),
                                         'dhcp_start': int(run('uci get dhcp.lan.start').stdout.strip()),
                                         'dhcp_limit': int(run('uci get dhcp.lan.limit').stdout.strip())},
                                 'quick': quick,
                                 'binary_versions': versions,
                                 'passwall2_shunt': shunt,
                                 'mosdns': dns,
                                 'defaults': 'LAN AP selection, saved PSK, idempotence, NTP and DHCP',
                                 'bindings': 'init commands checked with and without LAN (simulated netifd/procd)',
                                 'commit_failures_rejected': failed, 'login_f_root': 'executed',
                                 'ssh': 'packaged Dropbear: authenticated key login and command on loopback',
                                 'ttyd': ('packaged ttyd: WebSocket, automatic root login and command on loopback'
                                          if ttyd_present else 'not packaged in minimal recovery'),
                                 'hardware': 'not tested'}, indent=2) + '\n')
print('Image runtime defaults, SSH and autologin verified' + (' (quick check)' if '--quick' in sys.argv[3:] else ', including commit failure/retry'))

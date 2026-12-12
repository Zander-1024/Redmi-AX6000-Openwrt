"""Partition budgets from the locked DTS, using 128 KiB PEB / 124 KiB LEB."""
import hashlib
import math
import shutil
import stat
import struct
import subprocess
import tarfile
import tempfile
import zlib
from pathlib import Path, PurePosixPath

MIB = 1024**2
PEB, LEB = 128 * 1024, 124 * 1024
RECOVERY_SIZE = 16 * MIB
ENV_SIZE = MIB
# Linux get_bad_peb_limit() uses the entire MTD master, not this partition.
# Budget against all 128 MiB even on stock, whose NMBM master is smaller.
# CONFIG_MTD_UBI_FASTMAP=y reserves two fastmap LEBs even with autoconvert off.
NAND_SIZE = 128 * MIB
BAD_BLOCK_RESERVE = math.ceil((NAND_SIZE // PEB) * 20 / 1024)
UBI_METADATA_RESERVE = 4 + 2  # layout table, WL, atomic LEB change, fastmaps
STOCK_KERNEL = 30 * MIB
STOCK_ROOT = 80 * MIB
UBOOTMOD_UBI = 0x7a80000
FIT_MAGIC = bytes.fromhex('d00dfeed')
# The factory file already includes the two layout PEBs. Keep the remaining
# metadata and whole-chip bad block reserves outside the file, even if padded.
FACTORY_LIMIT = STOCK_KERNEL - (BAD_BLOCK_RESERVE + UBI_METADATA_RESERVE - 2) * PEB


def budget(partition, payloads, minimum_data=0):
    if not payloads or partition <= 0 or partition % PEB or minimum_data < 0:
        raise ValueError('Invalid UBI geometry or payload list')
    blocks = partition // PEB
    reserve = UBI_METADATA_RESERVE + BAD_BLOCK_RESERVE
    used = sum(math.ceil(size / LEB) for size in payloads)
    available = (blocks - reserve - used) * LEB
    if any(size <= 0 for size in payloads) or available < minimum_data:
        raise ValueError(f'Capacity gate: {payloads=}, {available=}, {minimum_data=}')
    # Account for the partly occupied last LEB and round the floor up to a
    # whole LEB. This is the maximum safe *growth of payload 0*, not free space.
    growth = (available // LEB - math.ceil(minimum_data / LEB)) * LEB + (-payloads[0] % LEB)
    return dict(partition_bytes=partition, payload_bytes=payloads, reserve_pebs=reserve,
                master_budget_bytes=NAND_SIZE, bad_block_reserve_pebs=BAD_BLOCK_RESERVE,
                metadata_reserve_pebs=UBI_METADATA_RESERVE,
                payload_growth_limit_bytes=growth,
                logical_data_bytes=available, minimum_data_bytes=minimum_data)


def stock_budget(image, rootfs=None):
    """Only accept the stock sysupgrade directory and its exact payload set."""
    device = 'xiaomi_redmi-router-ax6000-stock'
    prefix = f'sysupgrade-{device}'
    files = {f'{prefix}/{name}' for name in ('CONTROL', 'kernel', 'root')}
    with tarfile.open(image, mode='r:') as archive:
        members = archive.getmembers()
        if (len(members) != 4 or {m.name for m in members if m.isfile()} != files
                or not any(m.isdir() and m.name == prefix for m in members)):
            raise ValueError('Unexpected stock sysupgrade contents')
        control = archive.extractfile(f'{prefix}/CONTROL').read(128)
        if control != f'BOARD={device}\n'.encode() or archive.extractfile(f'{prefix}/kernel').read(4) != FIT_MAGIC:
            raise ValueError('Invalid stock board or kernel')
        kernel = budget(STOCK_KERNEL, [archive.getmember(f'{prefix}/kernel').size])
        root = budget(STOCK_ROOT, [archive.getmember(f'{prefix}/root').size], 8 * MIB)
        with tempfile.TemporaryDirectory() as temp:
            fit = Path(temp) / 'kernel.itb'
            fit.write_bytes(archive.extractfile(f'{prefix}/kernel').read())
            verify_fit(fit, 'stock')
        if rootfs is not None:
            with rootfs.open('wb') as dest:
                shutil.copyfileobj(archive.extractfile(f'{prefix}/root'), dest)
        return {'kernel': kernel, 'root': root}


def ubootmod_budget(image):
    return budget(UBOOTMOD_UBI, [image.stat().st_size, ENV_SIZE, ENV_SIZE, RECOVERY_SIZE], 16 * MIB)


def verify_factory(factory, recovery):
    """Validate the locked ubinize format and match its kernel volume to the FIT."""
    size = factory.stat().st_size
    if not 0 < size <= FACTORY_LIMIT or size % PEB:
        raise ValueError('Invalid factory size or eraseblock alignment')
    if not 0 < recovery.stat().st_size <= RECOVERY_SIZE:
        raise ValueError('Invalid recovery size')
    fit = recovery.read_bytes()
    if not fit.startswith(FIT_MAGIC):
        raise ValueError('Invalid recovery FIT')

    def check_crc(record):
        if zlib.crc32(record[:-4]) ^ 0xffffffff != int.from_bytes(record[-4:], 'big'):
            raise ValueError('Invalid UBI header or volume table CRC')

    blocks = math.ceil(len(fit) / LEB)
    if size < (blocks + 2) * PEB:
        raise ValueError('Truncated factory UBI')
    with factory.open('rb') as stream:
        for peb in range(size // PEB):
            block = stream.read(PEB)
            check_crc(block[:64])
            if block[:5] != b'UBI#\x01' or struct.unpack_from('>II', block, 16) != (2048, PEB - LEB):
                raise ValueError(f'Unexpected factory EC header at PEB {peb}')
            vid, data = block[2048:2112], block[-LEB:]
            if peb >= blocks + 2:
                if block[2048:] != b'\xff' * (PEB - 2048):
                    raise ValueError('Unexpected additional factory payload')
                continue
            check_crc(vid)
            expected = (0x7fffefff, peb) if peb < 2 else (0, peb - 2)
            if vid[:6] != b'UBI!\x01\x01' or struct.unpack_from('>II', vid, 8) != expected:
                raise ValueError(f'Unexpected factory volume or LEB at PEB {peb}')
            if peb < 2:
                # The locked DTS boots a single dynamic "kernel" volume.
                for pos in range(0, 172 * 128, 172):
                    check_crc(data[pos:pos + 172])
                    reserved = int.from_bytes(data[pos:pos + 4], 'big')
                    if reserved != (blocks if pos == 0 else 0):
                        raise ValueError('Unexpected factory volume reservation')
                if data[12:22] != b'\x01\x00\x00\x06kernel':
                    raise ValueError('Expected factory kernel volume')
                if peb == 0:
                    layout = data
                elif layout != data:
                    raise ValueError('Factory volume tables disagree')
            elif data != fit[(peb - 2) * LEB:(peb - 1) * LEB].ljust(LEB, b'\xff'):
                raise ValueError('Factory UBI does not contain the supplied recovery FIT')
    return dict(recovery_bytes=len(fit), factory_bytes=size, factory_limit_bytes=FACTORY_LIMIT,
                kernel=budget(STOCK_KERNEL, [len(fit)]))


def fdt(tree, node, key, kind='s'):
    return subprocess.check_output(['fdtget', '-t', kind, str(tree), node, key], text=True).strip()


def check_dtb(dtb, layout):
    compatible = fdt(dtb, '/', 'compatible').split()
    if not compatible or compatible[0] != f'xiaomi,redmi-router-ax6000-{layout}':
        raise ValueError(f'Wrong {layout} device tree: {compatible}')
    partitions = ([(0x600000, 'ubi_kernel', STOCK_KERNEL), (0x2400000, 'ubi', STOCK_ROOT)]
                  if layout == 'stock' else [(0x580000, 'ubi', UBOOTMOD_UBI)])
    for offset, label, size in partitions:
        node = f'/soc/spi@1100a000/flash@0/partitions/partition@{offset:x}'
        if fdt(dtb, node, 'label') != label:
            raise ValueError(f'Wrong {layout} partition label at {offset:#x}')
        if tuple(map(int, fdt(dtb, node, 'reg', 'u').split())) != (offset, size):
            raise ValueError(f'Wrong {layout} partition geometry for {label}')


def verify_fit(image, mode, payload=None):
    """Check the selected FIT configuration, inner hashes and actual flash map.

    dumpimage understands both inline and external data. The upstream CRC32
    and SHA-1 fields detect corruption, they do not authenticate releases.
    """
    parts = {'kernel': 'kernel', 'fdt': 'flat_dt'}
    if mode == 'ubootmod':
        parts['loadables'] = 'filesystem'
    elif mode == 'recovery':
        parts['ramdisk'] = 'ramdisk'
    elif mode != 'stock':
        raise ValueError(f'Unexpected FIT profile: {mode}')
    config = '/configurations/' + fdt(image, '/configurations', 'default')
    chosen = {fdt(image, config, key): kind for key, kind in parts.items()}
    nodes = subprocess.check_output(['fdtget', '-l', str(image), '/images'], text=True).split()
    if len(nodes) != len(parts) or set(nodes) != set(chosen):
        raise ValueError(f'Unexpected {mode} FIT nodes: {nodes}')
    with tempfile.TemporaryDirectory() as temp:
        for i, name in enumerate(nodes):
            node = '/images/' + name
            kind = chosen[name]
            if fdt(image, node, 'type') != kind or fdt(image, node, 'arch') != 'arm64':
                raise ValueError(f'Wrong {mode} FIT component: {name}')
            if mode == 'ubootmod':
                pos = int(fdt(image, node, 'data-position', 'u'))
                size = int(fdt(image, node, 'data-size', 'u'))
                if pos < 4096 or size <= 0 or pos + size > image.stat().st_size:
                    raise ValueError(f'Invalid FIT bounds: {name}')
            part = Path(temp) / kind
            subprocess.run(['dumpimage', '-T', 'flat_dt', '-p', str(i), '-o', str(part), str(image)],
                           check=True, stdout=subprocess.DEVNULL)
            data = part.read_bytes()
            hashes = {'crc32': struct.pack('>I', zlib.crc32(data)),
                      'sha1': hashlib.sha1(data, usedforsecurity=False).digest()}
            for index in (1, 2):
                check = f'{node}/hash-{index}'
                algo = fdt(image, check, 'algo')
                value = bytes(int(b, 16) for b in fdt(image, check, 'value', 'bx').split())
                if hashes.pop(algo, None) != value:
                    raise ValueError(f'Wrong {mode} FIT hash: {name} {algo}')
            if kind == 'flat_dt':
                check_dtb(part, 'stock' if mode == 'stock' else 'ubootmod')
            elif payload is not None and kind in ('filesystem', 'ramdisk'):
                shutil.copyfile(part, payload)


def extract_initrd(image, destination):
    """Extract the actual FIT ramdisk, without needing root to create /dev nodes."""
    import gzip
    import lzma

    with tempfile.TemporaryDirectory() as temp:
        archive = Path(temp) / 'initrd'
        verify_fit(image, 'recovery', archive)
        data = archive.read_bytes()
    if data.startswith(b'\x1f\x8b'):
        data = gzip.decompress(data)
    elif not data.startswith((b'070701', b'070702')):
        data = lzma.decompress(data)
    destination.mkdir(parents=True)
    offset = 0
    while offset + 110 <= len(data):
        header = data[offset:offset + 110]
        if header[:6] not in (b'070701', b'070702'):
            raise ValueError('Unexpected initrd CPIO format')
        fields = [int(header[6 + i * 8:14 + i * 8], 16) for i in range(13)]
        mode, size, namesize = fields[1], fields[6], fields[11]
        name_end = offset + 110 + namesize
        if namesize < 2 or name_end > len(data) or data[name_end - 1] != 0:
            raise ValueError('Invalid initrd filename')
        name = data[offset + 110:name_end - 1].decode()
        offset = (offset + 110 + namesize + 3) & ~3
        if offset + size > len(data):
            raise ValueError('Truncated initrd member')
        payload = data[offset:offset + size]
        offset = (offset + size + 3) & ~3
        if name == 'TRAILER!!!':
            return
        path = PurePosixPath(name)
        if path.is_absolute() or '..' in path.parts:
            raise ValueError('Unsafe initrd path')
        target = destination / path
        if not target.resolve().is_relative_to(destination.resolve()):
            raise ValueError('Unsafe initrd symlink traversal')
        target.parent.mkdir(parents=True, exist_ok=True)
        if stat.S_ISDIR(mode):
            target.mkdir(exist_ok=True)
        elif stat.S_ISLNK(mode):
            target.symlink_to(payload.decode())
        elif stat.S_ISREG(mode):
            target.write_bytes(payload)
            target.chmod(stat.S_IMODE(mode))
        # Device nodes are supplied by proot's explicit /dev bind during tests.
    raise ValueError('Truncated initrd')

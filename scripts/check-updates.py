#!/usr/bin/env python3
"""Compare pinned inputs to upstream Git refs without modifying sources.lock."""
import concurrent.futures
import re
import subprocess
from pathlib import Path

LOCK = Path(__file__).resolve().parents[1] / 'sources.lock'
TAGS = {'OPENWRT': r'v\d+\.\d+\.\d+', 'PASSWALL2': r'\d+\.\d+\.\d+-\d+', 'ARGON': r'v\d+\.\d+\.\d+'}


def release(refs, pattern, current, expected):
    tags = {}
    for ref, sha in refs.items():
        name = ref.removeprefix('refs/tags/').removesuffix('^{}')
        if re.fullmatch(pattern, name):
            tags[name] = refs.get(f'refs/tags/{name}^{{}}', sha)
    if tags.get(current) != expected:
        raise ValueError(f'Upstream tag {current} no longer matches the lock')
    return max(tags, key=lambda tag: tuple(map(int, re.findall(r'\d+', tag))))


def check(source, lock):
    url = lock[source + '_URL']
    sha = lock[source + '_COMMIT']
    tag = lock.get(source + '_REF')
    ref = 'refs/tags/*' if source in TAGS else ('refs/heads/' + tag if tag else 'HEAD')
    output = subprocess.check_output(['git', 'ls-remote', '--exit-code', url, ref], text=True, timeout=90)
    refs = {name: commit for commit, name in (line.split() for line in output.splitlines())}
    if source in TAGS:
        current, latest = tag, release(refs, TAGS[source], tag, sha)
    else:
        current, latest = sha, refs[ref]
    status = '一致' if current == latest else '需审查'
    return f'| {source} | `{current[:12]}` | `{latest[:12]}` | {status} |'


def main():
    lock = dict(s.split('=', 1) for s in LOCK.read_text().splitlines() if s and not s.startswith('#'))
    sources = [k.removesuffix('_URL') for k in lock if k.endswith('_URL')]
    print('### 源码锁核对\n')
    print('| 来源 | 当前锁定 | 远程版本或提交 | 状态 |')
    print('| --- | --- | --- | --- |')
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        for line in pool.map(lambda name: check(name, lock), sources):
            print(line)
    print('\n对比正式编号的标签、PassWall packages 默认分支和 MosDNS v5 分支。仅供审查，构建始终使用锁定提交。')


if __name__ == '__main__':
    main()

import json
import os
from pathlib import Path
import subprocess
import tempfile

repo = Path('/home/davi/projects/dotfiles')
install_hook = repo / 'kernel-hooks/post-install/50-efistub-nvram'
remove_hook = repo / 'kernel-hooks/post-remove/50-efistub-nvram'

mock_efibootmgr = r'''#!/usr/bin/env python3
import json
import os
import sys

path = os.environ['MOCK_EFIBOOTMGR_STATE']
with open(path) as f:
    state = json.load(f)
args = sys.argv[1:]

def show(verbose=False):
    if state['order']:
        print('BootOrder: ' + ','.join(state['order']))
    for number in sorted(state['entries']):
        entry = state['entries'][number]
        line = f"Boot{number}* {entry['label']}"
        if verbose:
            line += f"\tHD(1,GPT,mock)/{entry['loader']}{entry['options']}"
        print(line)

if not args or args == ['-v']:
    show(args == ['-v'])
elif '-b' in args:
    number = args[args.index('-b') + 1]
    state['entries'].pop(number, None)
    state['order'] = [item for item in state['order'] if item != number]
elif '-L' in args:
    number = f"{state['next']:04X}"
    state['next'] += 1
    state['entries'][number] = {
        'label': args[args.index('-L') + 1],
        'loader': args[args.index('-l') + 1],
        'options': args[args.index('-u') + 1],
    }
    state['order'].insert(0, number)
elif '-qo' in args:
    state['order'] = args[args.index('-qo') + 1].split(',')
else:
    raise SystemExit('unsupported arguments: ' + repr(args))

with open(path, 'w') as f:
    json.dump(state, f)
'''

with tempfile.TemporaryDirectory(prefix='efistub-hooks-') as tmp:
    tmp = Path(tmp)
    root = tmp / 'root'
    esp = root / 'boot/efi/EFI/void'
    esp.mkdir(parents=True)
    config = root / 'etc/default'
    config.mkdir(parents=True)
    (config / 'efibootmgr-kernel-hook').write_text(
        'MODIFY_EFI_ENTRIES=0\nDISK="/dev/mock"\nPART=1\nOPTIONS="root=/dev/mock rw"\n'
    )
    bindir = tmp / 'bin'
    bindir.mkdir()
    (bindir / 'efibootmgr').write_text(mock_efibootmgr)
    (bindir / 'efibootmgr').chmod(0o755)
    (bindir / 'mountpoint').write_text('#!/bin/sh\nexit "${MOCK_MOUNTPOINT_STATUS:-0}"\n')
    (bindir / 'mountpoint').chmod(0o755)
    state_path = tmp / 'state.json'
    env = os.environ.copy()
    env.update({
        'PATH': str(bindir) + os.pathsep + env['PATH'],
        'ROOTDIR': str(root),
        'MOCK_EFIBOOTMGR_STATE': str(state_path),
    })

    def set_state(entries=None, order=None, next_number=0):
        state_path.write_text(json.dumps({
            'entries': entries or {}, 'order': order or [], 'next': next_number,
        }))

    def state():
        return json.loads(state_path.read_text())

    def add_kernel(version):
        (esp / f'vmlinuz-{version}.efi').write_bytes(b'kernel')
        (esp / f'initramfs-{version}.img').write_bytes(b'initramfs')

    def drop_kernel(version):
        (esp / f'vmlinuz-{version}.efi').unlink(missing_ok=True)
        (esp / f'initramfs-{version}.img').unlink(missing_ok=True)

    def run(hook, package, version, extra_env=None):
        subprocess.run(
            [str(hook), package, version], env=env | (extra_env or {}),
            check=True, capture_output=True, text=True,
        )

    def entry(label, version):
        return {
            'label': label,
            'loader': rf'\EFI\void\vmlinuz-{version}.efi',
            'options': 'root=/dev/mock rw nvme.noacpi=1 ' + rf'initrd=\EFI\void\initramfs-{version}.img',
        }

    LATEST = 'Void Linux - Latest'
    FALLBACK = 'Void Linux - Fallback'

    def esp_files():
        return sorted(p.name for p in esp.iterdir())

    print('create: single kernel gets only the Latest entry')
    add_kernel('7.3.8_1')
    set_state()
    run(install_hook, 'linux7.3', '7.3.8_1')
    result = state()
    assert result['entries'] == {'0000': entry(LATEST, '7.3.8_1')}, result
    assert result['order'] == ['0000'], result

    print('update: previous kernel becomes the Fallback entry')
    add_kernel('7.3.9_1')
    run(install_hook, 'linux7.3', '7.3.9_1')
    result = state()
    assert result['entries'] == {
        '0001': entry(FALLBACK, '7.3.8_1'), '0002': entry(LATEST, '7.3.9_1'),
    }, result
    assert result['order'] == ['0002', '0001'], result  # latest stays default

    print('update again: fallback shifts forward, ESP is pruned')
    add_kernel('7.3.10_1')
    run(install_hook, 'linux7.3', '7.3.10_1')
    result = state()
    assert result['entries'] == {
        '0003': entry(FALLBACK, '7.3.9_1'), '0004': entry(LATEST, '7.3.10_1'),
    }, result
    assert result['order'] == ['0004', '0003'], result
    assert esp_files() == [
        'initramfs-7.3.10_1.img', 'initramfs-7.3.9_1.img',
        'vmlinuz-7.3.10_1.efi', 'vmlinuz-7.3.9_1.efi',
    ], esp_files()

    print('remove latest: fallback is promoted, Fallback entry deleted')
    drop_kernel('7.3.10_1')
    run(remove_hook, 'linux7.3', '7.3.10_1')
    result = state()
    assert result['entries'] == {'0005': entry(LATEST, '7.3.9_1')}, result
    assert result['order'] == ['0005'], result

    print('remove last: both entries are deleted')
    drop_kernel('7.3.9_1')
    run(remove_hook, 'linux7.3', '7.3.9_1')
    result = state()
    assert result['entries'] == {}, result
    assert result['order'] == [], result

    print('migration: stale per-series entries are replaced')
    add_kernel('7.3.9_1')
    add_kernel('7.3.10_1')
    set_state(
        {
            '0000': entry('Void Linux with kernel 7.3', '7.3.9_1'),
            '0001': entry('Other OS', 'other'),
        },
        ['0001', '0000'], 2,
    )
    run(install_hook, 'linux7.3', '7.3.10_1')
    result = state()
    assert result['entries'] == {
        '0001': entry('Other OS', 'other'),
        '0002': entry(FALLBACK, '7.3.9_1'),
        '0003': entry(LATEST, '7.3.10_1'),
    }, result
    assert result['order'] == ['0003', '0002', '0001'], result

    print('unmounted: nothing is touched')
    set_state()
    run(install_hook, 'linux7.3', '7.3.10_1', {'MOCK_MOUNTPOINT_STATUS': '1'})
    assert state()['entries'] == {}, state()

print('All 7 mocked NVRAM scenarios passed.')

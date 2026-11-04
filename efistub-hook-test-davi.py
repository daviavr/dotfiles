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
            'options': 'root=/dev/mock rw ' + rf'initrd=\EFI\void\initramfs-{version}.img',
        }

    label6 = 'Void Linux with kernel 6.18'
    label7 = 'Void Linux with kernel 7.0'

    print('create')
    add_kernel('6.18.60_1')
    set_state()
    run(install_hook, 'linux6.18', '6.18.60_1')
    result = state()
    assert list(result['entries'].values()) == [entry(label6, '6.18.60_1')], result
    assert result['order'] == ['0000'], result

    print('refresh')
    add_kernel('6.18.61_1')
    set_state(
        {'0000': entry(label6, '6.18.60_1'), '0001': entry('Other OS', 'other')},
        ['0000', '0001'], 2,
    )
    run(install_hook, 'linux6.18', '6.18.61_1')
    result = state()
    assert result['entries'] == {
        '0001': entry('Other OS', 'other'), '0002': entry(label6, '6.18.61_1'),
    }, result
    assert result['order'] == ['0002', '0001'], result

    print('major upgrade')
    drop_kernel('6.18.61_1')
    add_kernel('7.0.0_1')
    set_state({'0000': entry(label6, '6.18.60_1')}, ['0000'], 1)
    run(install_hook, 'linux7.0', '7.0.0_1')
    result = state()
    assert result['order'] == ['0001', '0000'], result
    assert result['entries']['0001'] == entry(label7, '7.0.0_1'), result
    drop_kernel('6.18.60_1')
    run(remove_hook, 'linux6.18', '6.18.60_1')
    result = state()
    assert result['entries'] == {'0001': entry(label7, '7.0.0_1')}, result
    assert result['order'] == ['0001'], result

    print('remove old')
    add_kernel('6.18.59_1')
    add_kernel('6.18.60_1')
    set_state({'0000': entry(label6, '6.18.60_1')}, ['0000'], 1)
    drop_kernel('6.18.59_1')
    run(remove_hook, 'linux6.18', '6.18.59_1')
    assert state()['entries'] == {'0000': entry(label6, '6.18.60_1')}, state()

    print('fallback')
    add_kernel('6.18.59_1')
    drop_kernel('6.18.60_1')
    run(remove_hook, 'linux6.18', '6.18.60_1')
    result = state()
    assert result['entries'] == {'0001': entry(label6, '6.18.59_1')}, result
    assert result['order'] == ['0001'], result

    print('unmounted')
    set_state()
    run(install_hook, 'linux7.0', '7.0.0_1', {'MOCK_MOUNTPOINT_STATUS': '1'})
    assert state()['entries'] == {}, state()

print('All 6 mocked NVRAM scenarios passed.')

"""Fail closed on a different installation, driver, boot target or image."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def inputs(original):
    old = read(original / 'images/package.manifest.json')
    meta = read(original / 'seed/inputs.json')
    require(old['revisions']['package:device'] == 'd76a86e70091e7f357347296bc51b09cfca26ac0',
            'Unexpected original device revision')
    require(old['revisions']['package:main'] == os.environ['CORE_REV'], 'Unexpected original core')
    require(old['device'] == 'sheng' and old['os_profile'] == 'macos-27.3-26C5035r',
            'Incorrect target')
    require(meta['data_volume_uuid'] == old['runtime']['data_volume_uuid'], 'Wrong Data UUID')
    require(digest(original / 'seed/data.dbr') == old['runtime']['inputs']['data_ramdisk'],
            'The installation seed differs from the original manifest')
    require(digest(original / 'images/boot/boot-12gb.img') == old['outputs']['boot.img']['sha256'],
            'Unexpected original 12 GB boot image')
    return old


def check_manifest(old, new):
    for field in ('device', 'configuration', 'os_profile'):
        require(new[field] == old[field], 'Changed target: ' + field)
    for field in ('package:main', 'driver:ShengUfs', 'soc:sm8550'):
        require(new['revisions'][field] == old['revisions'][field], 'Unexpected revision: ' + field)
    require(new['revisions']['driver:AppleKeyStoreState'] == os.environ['AKS_REV'], 'Wrong driver')
    require(new['revisions']['package:device'] == os.environ['GITHUB_SHA'], 'Wrong device commit')
    require(old['runtime']['data_volume_uuid'] == new['runtime']['data_volume_uuid'], 'Data UUID changed')
    require(old['runtime']['inputs']['data_ramdisk'] == new['runtime']['inputs']['data_ramdisk'],
            'Data seed changed')
    args = new['kernel_command_line'].split()
    expected = old['kernel_command_line'].replace('aks-data-identity=2', 'aks-data-identity=1').split()
    require(args == expected and 'aks-data-identity=1' in args and 'aks-keybag=1' in args
            and 'data-persist=2' in args, 'Invalid upgrade boot arguments')
    require(not any(a.startswith(('data-reset=', 'passcode-reset=')) for a in args),
            'Unexpected reset argument')


def outputs(work, old):
    new = read(work / 'package.manifest.json')
    check_manifest(old, new)
    drivers = work / 'tree/drivers'
    aks = drivers / 'AppleKeyStoreState'
    require(aks.samefile('AppleKeyStoreState'), 'Build tree points to a different driver')
    head = subprocess.check_output(['git', '-C', str(aks), 'rev-parse', 'HEAD'], text=True).strip()
    require(head == os.environ['AKS_REV'], 'Driver checkout changed')
    layout = (drivers / 'ShengUfs/RootLayout.h').read_text()
    require(layout.count('static const char wanted[] = "unixnu";') == 1 and
            'static const char wanted[] = "userdata";' not in layout, 'Wrong dual-boot partition')
    for path in ('boot/boot.img', 'payload/payload.img', 'kernel/kernel.macho'):
        require(digest(work / path) == new['outputs'][Path(path).name]['sha256'], 'Hash mismatch: ' + path)
    boot_hash = digest(work / 'boot/boot-12gb.img')
    require(boot_hash == new['outputs']['boot.img']['sha256'], 'Wrong 12 GB image')
    print('Verified driver', head, 'and unchanged Data identity inputs. Boot SHA-256:', boot_hash)


if __name__ == '__main__':
    require(sys.argv[1:] in (['before'], ['after']), 'Expected before or after')
    baseline = inputs(Path('original'))
    if sys.argv[1] == 'after':
        outputs(Path(os.environ['WORK_DIR']), baseline)
    print('Passed', sys.argv[1], 'checks')

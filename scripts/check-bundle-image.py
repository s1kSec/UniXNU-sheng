"""Fail-closed verification for the 12 GB dual-boot v1.0.1 + PR bundle build."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


EXPECTED_DATA_UUID = '99A10AD4-1AC8-4477-8EF7-11C12344A4D9'
EXPECTED_SEED_SHA256 = 'e9535245f607f5b860587c203e5bc344a6eddd5c08734ce47f561a78cbfe6148'


def require(ok, message):
    if not ok:
        raise SystemExit('CHECK FAILED: ' + message)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def check_before(original):
    meta = read(original / 'seed/inputs.json')
    require(meta['data_volume_uuid'] == EXPECTED_DATA_UUID,
            f"Wrong Data UUID: {meta['data_volume_uuid']}")
    seed_hash = digest(original / 'seed/data.dbr')
    require(seed_hash == EXPECTED_SEED_SHA256,
            f'Installation seed SHA-256 mismatch: {seed_hash}')
    print('Verified original seed SHA-256 and Data UUID:', EXPECTED_DATA_UUID)


def check_after(work):
    manifest = read(work / 'package.manifest.json')
    require(manifest['device'] == 'sheng', 'Wrong device')
    require(manifest['os_profile'] == 'macos-27.3-26C5035r', 'Wrong os_profile')
    require(manifest['configuration'] == 'sheng_macos_defconfig', 'Wrong configuration')
    require(manifest['revisions']['package:main'] == os.environ['CORE_REV'],
            f"Wrong core rev: {manifest['revisions']['package:main']}")
    require(manifest['revisions']['driver:AppleKeyStoreState'] == os.environ['AKS_REV'],
            f"Wrong AKS rev: {manifest['revisions']['driver:AppleKeyStoreState']}")
    require(manifest['revisions']['driver:QcomDwc3'] == os.environ['DWC3_REV'],
            f"Wrong DWC3 rev: {manifest['revisions']['driver:QcomDwc3']}")
    require(manifest['runtime']['data_volume_uuid'] == EXPECTED_DATA_UUID,
            f"Data UUID changed: {manifest['runtime']['data_volume_uuid']}")
    require(manifest['runtime']['inputs']['data_ramdisk'] == EXPECTED_SEED_SHA256,
            'Data ramdisk seed hash changed')

    args = manifest['kernel_command_line'].split()
    require(len(manifest['kernel_command_line']) < 1000,
            f"kernel_command_line too long: {len(manifest['kernel_command_line'])}")
    require('aks-data-identity=1' in args and 'aks-keybag=1' in args and 'data-persist=2' in args,
            'Missing required AKS/Data persistence boot args')
    require('aks-data-identity=2' not in args, 'Unexpected aks-data-identity=2')
    require(not any(a.startswith(('data-reset=', 'passcode-reset=')) for a in args),
            'Unexpected reset boot argument')

    drivers = work / 'tree/drivers'
    aks = drivers / 'AppleKeyStoreState'
    require(aks.samefile('AppleKeyStoreState'), 'Tree AKS does not match checkout')
    aks_head = subprocess.check_output(['git', '-C', str(aks), 'rev-parse', 'HEAD'], text=True).strip()
    require(aks_head == os.environ['AKS_REV'], f'AKS HEAD mismatch: {aks_head}')

    dwc3 = drivers / 'QcomDwc3'
    require(dwc3.samefile('QcomDwc3'), 'Tree QcomDwc3 does not match checkout')
    dwc3_head = subprocess.check_output(['git', '-C', str(dwc3), 'rev-parse', 'HEAD'], text=True).strip()
    require(dwc3_head == os.environ['DWC3_REV'], f'DWC3 HEAD mismatch: {dwc3_head}')
    dwc3_src = (dwc3 / 'QcomDwc3.cpp').read_text(encoding='utf-8', errors='replace')
    require('QcomDwc3HostTracker gUsbHostTracker' in dwc3_src, 'Missing QcomDwc3 PR #7 host guard')

    iris = drivers / 'QcomIris'
    require(iris.samefile('QcomIris'), 'Tree QcomIris does not match checkout')
    iris_head = subprocess.check_output(['git', '-C', str(iris), 'rev-parse', 'HEAD'], text=True).strip()
    require(manifest['revisions']['driver:QcomIris'] == iris_head,
            f"Wrong Iris rev: {manifest['revisions']['driver:QcomIris']} != {iris_head}")
    require((iris / 'kernel/VtHevcCapabilities.h').is_file(), 'Missing QcomIris PR #8 header')
    vthost = (iris / 'kernel/VtHost.cpp').read_text(encoding='utf-8', errors='replace')
    require('vt %u idle close (replay %u)' in vthost, 'Missing QcomIris PR #6 fix')
    require('SurfaceTrapRelease' in vthost, 'Missing QcomIris PR #4 macOS IOSurface fix')

    layout = (drivers / 'ShengUfs/RootLayout.h').read_text(encoding='utf-8')
    require(layout.count('static const char wanted[] = "unixnu";') == 1 and
            'static const char wanted[] = "userdata";' not in layout,
            'ShengUfs RootLayout does not target unixnu partition!')

    for rel in ('boot/boot.img', 'payload/payload.img', 'kernel/kernel.macho'):
        h = digest(work / rel)
        require(h == manifest['outputs'][Path(rel).name]['sha256'], f'Hash mismatch: {rel}')
    boot12 = digest(work / 'boot/boot-12gb.img')
    require(boot12 == manifest['outputs']['boot.img']['sha256'], 'boot-12gb.img hash mismatch')
    pay_hash = manifest['outputs']['payload.img']['sha256']
    print('VERIFIED ALL CHECKS! boot-12gb.img:', boot12, 'payload.img:', pay_hash)


if __name__ == '__main__':
    require(sys.argv[1:] in (['before'], ['after']), 'Expected before or after')
    check_before(Path('original'))
    if sys.argv[1] == 'after':
        check_after(Path(os.environ['WORK_DIR']))
    print('Passed', sys.argv[1], 'checks')

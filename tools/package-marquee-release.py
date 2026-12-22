#!/usr/bin/env python3
"""Build a signed app-only GitHub release asset. No image or user data."""

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from tools.build_check import GateError, git_bytes, preflight, tree_blobs

# Contract consumed by the installed immutable updater.
ABI = 'nachtzaal-app-1'
ZIP = f'marquee-{ABI}.zip'
SIG = ZIP + '.sig'
MAX_ZIP = 24 * 1024**2
TAG_RE = re.compile(r'v?[0-9][A-Za-z0-9.+-]{0,63}')


def git_literal(tree, filename, constant):
    return next(
        ast.literal_eval(node.value)
        for node in ast.parse(git_bytes(root, 'cat-file', 'blob', f'{tree}:{filename}')).body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == constant for target in node.targets)
    )


def checked_assets(tree):
    allowed = {'.py', '.qml', '.qm', '.ts', '.svg', '.png', '.jpg', '.jpeg', '.webp', '.ttf', '.otf', '.txt', ''}
    assets = []
    for path, _, object_id in tree_blobs(root, tree, 'app/'):
        if '__pycache__' in path.parts or path.suffix not in allowed:
            raise GateError(f'Unexpected tracked Marquee asset: {path}')
        assets.append((path, object_id))
    return assets


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('tag')
    cli.add_argument('out', type=Path)
    cli.add_argument('--key', required=True, type=Path)
    cli.add_argument('--demo-dir', type=Path, default=os.environ.get('NACHTZAAL_DEMO_DIR'))
    cli.add_argument('--os-source', type=Path, default=os.environ.get('NACHTZAAL_OS_SOURCE'))
    args = cli.parse_args()
    if args.demo_dir is None:
        cli.error('--demo-dir or NACHTZAAL_DEMO_DIR is mandatory for a release build')
    try:
        tree = preflight(root, args.demo_dir, args.os_source)
        asset_paths = checked_assets(tree)
        version = git_literal(tree, 'app/version.py', 'APP_VERSION')
        if git_literal(tree, 'app/releases.py', 'ABI') != ABI:
            raise ValueError('validated app tree does not support the installed updater ABI')
    except (GateError, OSError, subprocess.SubprocessError) as error:
        cli.error(f'Build gate failed: {error}')
    except (ValueError, StopIteration, SyntaxError) as error:
        cli.error(f'Invalid release tree: {error}')
    if not TAG_RE.fullmatch(args.tag) or args.tag.removeprefix('v') != version:
        cli.error('tag must match app/version.py in the validated Git tree')
    args.out.mkdir(parents=True, exist_ok=True)
    asset = args.out / ZIP
    sig = args.out / SIG
    # Archive only immutable blobs from the validated tree, never the active checkout.
    with zipfile.ZipFile(asset, 'x', compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr('release.json', json.dumps({'tag': args.tag, 'abi': ABI}))
        for path, object_id in asset_paths:
            bundle.writestr(path.as_posix(), git_bytes(root, 'cat-file', 'blob', object_id))
    if asset.stat().st_size > MAX_ZIP:
        raise ValueError('Release asset is too large')
    if sig.exists():
        raise FileExistsError(sig)
    subprocess.run(
        ['openssl', 'pkeyutl', '-sign', '-rawin', '-inkey', str(args.key), '-in', str(asset), '-out', str(sig)],
        check=True,
    )
    if sig.stat().st_size != 64:
        raise ValueError('Expected an Ed25519 signing key')


if __name__ == '__main__':
    main()

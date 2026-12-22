#!/usr/bin/env python3
"""Build a signed app-only GitHub release asset. No image or user data."""

import argparse
import ast
import json
import subprocess
import sys
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from app.releases import ABI, MAX_ZIP, SIG, TAG_RE, ZIP


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('tag')
    cli.add_argument('out', type=Path)
    cli.add_argument('--key', required=True, type=Path)
    args = cli.parse_args()
    version = next(
        ast.literal_eval(node.value)
        for node in ast.parse((root / 'app/version.py').read_text()).body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == 'APP_VERSION' for target in node.targets)
    )
    if not TAG_RE.fullmatch(args.tag) or args.tag.removeprefix('v') != version:
        cli.error('tag must match app/version.py')
    args.out.mkdir(parents=True, exist_ok=True)
    asset = args.out / ZIP
    sig = args.out / SIG
    # Export only files tracked by Git, not local config, credentials or bytecode.
    tracked = subprocess.check_output(['git', 'ls-files', '-z', '--', 'app/'], cwd=root).split(b'\0')
    with zipfile.ZipFile(asset, 'x', compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr('release.json', json.dumps({'tag': args.tag, 'abi': ABI}))
        for raw in sorted(filter(None, tracked)):
            path = Path(raw.decode())
            src = root / path
            if (
                src.is_symlink()
                or '__pycache__' in path.parts
                or path.suffix
                not in {
                    '.py',
                    '.qml',
                    '.qm',
                    '.ts',
                    '.svg',
                    '.png',
                    '.jpg',
                    '.jpeg',
                    '.webp',
                    '.ttf',
                    '.otf',
                    '.txt',
                    '',
                }
            ):
                raise ValueError(f'Unexpected tracked Marquee asset: {path}')
            bundle.write(src, arcname=path.as_posix())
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

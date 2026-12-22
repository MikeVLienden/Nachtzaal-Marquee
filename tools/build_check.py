#!/usr/bin/env python3
"""Fail-closed preflight for official Nachtzaal app and USB image builds."""

import argparse
import os
from pathlib import Path
import runpy
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
MINIMUM_DEMOS = 19


class GateError(RuntimeError):
    """No release artifacts should be produced after this error."""


def git_tree(root):
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=root, text=True, timeout=15).strip()

    if git('status', '--porcelain', '--untracked-files=normal'):
        raise GateError('Release source must be a clean Git checkout')
    return git('rev-parse', 'HEAD^{tree}')


def validate_demos(root, directory):
    if not directory.is_dir():
        raise GateError('The real-media demo directory is missing')
    try:
        cases = runpy.run_path(str(root / 'tests/demo_regression.py'))['CASES']
    except (OSError, KeyError) as error:
        raise GateError('The required real-media test manifest is unavailable') from error
    if len(cases) < MINIMUM_DEMOS:
        raise GateError(f'The release manifest must require at least {MINIMUM_DEMOS} demos')
    missing = [name for name in cases if (directory / name).is_symlink() or not (directory / name).is_file()]
    if missing:
        raise GateError('Missing required real-media fixtures: ' + ', '.join(missing))


def run_step(label, command, root):
    print(f'BUILD GATE: {label}', flush=True)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    env.pop('PYTHONOPTIMIZE', None)
    try:
        subprocess.run(command, cwd=root, env=env, check=True, timeout=900)
    except (OSError, subprocess.SubprocessError) as error:
        raise GateError(f'{label} failed; release blocked') from error


def preflight(root, demo_dir, os_source=None):
    """Require real clips, the full test runner, lint, and OS tests if supplied."""
    root = Path(root).resolve()
    demo_dir = Path(demo_dir).resolve()
    if os_source is not None:
        os_source = Path(os_source).resolve()
        if not (os_source / 'tests/alpha3').is_dir():
            raise GateError('Nachtzaal OS test directory not found')
    before = git_tree(root)
    os_before = git_tree(os_source) if os_source and (os_source / '.git').exists() else None
    validate_demos(root, demo_dir)
    run_step(
        'Marquee full regression (including real demo clips)',
        [sys.executable, str(root / 'run-tests.py'), '--demo-dir', str(demo_dir)],
        root,
    )
    run_step('Marquee lint and formatting', [sys.executable, str(root / 'run-lint.py')], root)
    if os_source is not None:
        run_step(
            'Nachtzaal OS regressions',
            [sys.executable, '-m', 'unittest', 'discover', '-s', str(os_source / 'tests/alpha3')],
            os_source,
        )
    if git_tree(root) != before or (os_before is not None and git_tree(os_source) != os_before):
        raise GateError('Release source changed during validation; release blocked')
    print(f'BUILD GATE PASSED: {before}', flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo-dir', type=Path, required=True)
    parser.add_argument('--os-source', type=Path)
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    try:
        preflight(ROOT, args.demo_dir, args.os_source)
    except (GateError, OSError, subprocess.SubprocessError) as error:
        print(f'BUILD GATE FAILED: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

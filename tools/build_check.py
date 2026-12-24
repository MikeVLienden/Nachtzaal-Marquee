#!/usr/bin/env python3
"""Fail-closed preflight for official Nachtzaal app and USB image builds."""

import argparse
import ast
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.demo_budget import MINIMUM_DEMOS

OS_TEST_RUNNER = """
import sys
import unittest

suite = unittest.defaultTestLoader.discover(sys.argv[1])
if not suite.countTestCases():
    sys.exit('Nachtzaal OS test discovery found zero tests')
sys.exit(not unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful())
"""


class GateError(RuntimeError):
    """No release artifacts should be produced after this error."""


def git_bytes(root, *args):
    return subprocess.check_output(
        ['git', '--no-replace-objects', *args],
        cwd=root,
        timeout=15,
    )


def git_tree(root):
    # Status does not see changes to index entries marked with either hint.
    entries = git_bytes(root, 'ls-files', '-v', '-z').split(b'\0')
    if any(entry and (entry[:1] == b'S' or entry[:1].islower()) for entry in entries):
        raise GateError('Release source cannot use assume-unchanged or skip-worktree index entries')
    if git_bytes(root, 'status', '--porcelain', '--untracked-files=normal'):
        raise GateError('Release source must be a clean Git checkout')
    return git_bytes(root, 'rev-parse', 'HEAD^{tree}').decode().strip()


def tree_blobs(root, tree, prefix=None):
    command = ['ls-tree', '-r', '-z', tree]
    if prefix is not None:
        command.extend(['--', prefix])
    for entry in filter(None, git_bytes(root, *command).split(b'\0')):
        metadata, raw_path = entry.split(b'\t', 1)
        mode, kind, object_id = metadata.decode().split()
        path = Path(raw_path.decode())
        if kind != 'blob' or mode not in ('100644', '100755'):
            raise GateError(f'Unexpected non-regular release source entry: {path}')
        if path.is_absolute() or any(part in ('..', '.git') for part in path.parts):
            raise GateError(f'Unexpected release source path: {path}')
        yield path, mode, object_id


def write_tree(root, tree, destination):
    # Materialize actual blobs: do not run working-tree filters or git archive export rules.
    for path, mode, object_id in tree_blobs(root, tree):
        target = destination / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(git_bytes(root, 'cat-file', 'blob', object_id))
        if mode == '100755':
            target.chmod(0o755)


def validate_demos(root, directory):
    if not directory.is_dir():
        raise GateError('The real-media demo directory is missing')
    try:
        manifest = ast.parse((root / 'tests/demo_regression.py').read_bytes())
        cases = next(
            ast.literal_eval(node.value)
            for node in manifest.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == 'CASES' for target in node.targets)
        )
    except (OSError, SyntaxError, ValueError, StopIteration) as error:
        raise GateError('The required real-media test manifest is unavailable') from error
    if not isinstance(cases, dict) or len(cases) < MINIMUM_DEMOS:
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


def preflight(root, demo_dir, os_source=None, *, expected_tree=None):
    """Require real clips, the full test runner, lint, and OS tests if supplied."""
    root = Path(root).resolve()
    demo_dir = Path(demo_dir).resolve()
    if os_source is not None:
        os_source = Path(os_source).resolve()
        if not (os_source / 'tests/alpha3').is_dir():
            raise GateError('Nachtzaal OS test directory not found')
    before = git_tree(root)
    if expected_tree is not None and before != expected_tree:
        raise GateError('Release source differs from the requested tree; release blocked')
    os_before = git_tree(os_source) if os_source and (os_source / '.git').exists() else None
    # Run the gate against the same immutable commit tree the packager consumes.
    # A working-tree edit followed by a revert during validation cannot change it.
    with tempfile.TemporaryDirectory(prefix='nachtzaal-gate-') as directory:
        snapshot = Path(directory)
        write_tree(root, before, snapshot)
        validate_demos(snapshot, demo_dir)
        run_step(
            'Marquee full regression (including real demo clips)',
            [sys.executable, str(snapshot / 'run-tests.py'), '--demo-dir', str(demo_dir)],
            snapshot,
        )
        run_step('Marquee lint and formatting', [sys.executable, str(snapshot / 'run-lint.py')], snapshot)
        if os_source is not None:
            if os_before is not None:
                os_snapshot = snapshot / 'os-source'
                os_snapshot.mkdir()
                write_tree(os_source, os_before, os_snapshot)
            else:
                os_snapshot = os_source
            run_step(
                'Nachtzaal OS regressions',
                [sys.executable, '-c', OS_TEST_RUNNER, str(os_snapshot / 'tests/alpha3')],
                os_snapshot,
            )
    if git_tree(root) != before or (os_before is not None and git_tree(os_source) != os_before):
        raise GateError('Release source changed during validation; release blocked')
    print(f'BUILD GATE PASSED: {before}', flush=True)
    return before


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo-dir', type=Path, required=True)
    parser.add_argument('--os-source', type=Path)
    parser.add_argument('--expected-tree', help='require this exact tree for image packaging')
    args = parser.parse_args(argv)
    try:
        preflight(ROOT, args.demo_dir, args.os_source, expected_tree=args.expected_tree)
    except (GateError, OSError, subprocess.SubprocessError) as error:
        print(f'BUILD GATE FAILED: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

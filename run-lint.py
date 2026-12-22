#!/usr/bin/env python3
"""Check Marquee source files for lint and whitespace errors."""

import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SOURCE_DIRS = (ROOT / 'app', ROOT / 'tests', ROOT / 'tools')


def files(suffix):
    paths = list(ROOT.glob(f'*{suffix}'))
    for directory in SOURCE_DIRS:
        if directory.is_dir():
            paths.extend(directory.rglob(f'*{suffix}'))
    return sorted(set(paths))


def executable(name):
    sibling = Path(sys.executable).with_name(name)
    if sibling.is_file():
        return str(sibling)
    return shutil.which(name)


def whitespace(paths):
    failures = []
    for path in paths:
        text = path.read_text(encoding='utf-8')
        for number, line in enumerate(text.splitlines(keepends=True), 1):
            content = line.rstrip('\r\n')
            if '\t' in content:
                failures.append(f'{path.relative_to(ROOT)}:{number}: tab character')
            if content.endswith((' ', '\t')):
                failures.append(f'{path.relative_to(ROOT)}:{number}: trailing whitespace')
        if text and not text.endswith('\n'):
            failures.append(f'{path.relative_to(ROOT)}: missing final newline')
    return failures


def run(command, description):
    print(f'RUN  {description}', flush=True)
    return subprocess.run(command, cwd=ROOT, check=False).returncode


def main():
    python_files = files('.py')
    qml_files = files('.qml')
    failures = whitespace([*python_files, *qml_files])
    for failure in failures:
        print(failure)

    ruff = executable('ruff')
    qmllint = executable('pyside6-qmllint')
    if not ruff:
        print('ruff is missing; install requirements-test.txt', file=sys.stderr)
        failures.append('ruff')
    elif run([ruff, 'check', *map(str, python_files)], f'Ruff ({len(python_files)} Python files)'):
        failures.append('ruff')
    if not qmllint:
        print('pyside6-qmllint is missing; install requirements.txt', file=sys.stderr)
        failures.append('qmllint')
    elif run([qmllint, *map(str, qml_files)], f'qmllint ({len(qml_files)} QML files)'):
        failures.append('qmllint')

    if failures:
        print(f'Lint failed with {len(failures)} issue(s).', file=sys.stderr)
        return 1
    print(f'Lint passed for {len(python_files)} Python and {len(qml_files)} QML files.')
    return 0


if __name__ == '__main__':
    sys.exit(main())

#!/usr/bin/env python3
"""Check Marquee source files for lint, formatting and whitespace errors."""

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


def qml_format(qmlformat, paths):
    print(f'RUN  qmlformat ({len(paths)} QML files)', flush=True)
    failures = []
    for path in paths:
        result = subprocess.run([qmlformat, str(path)], cwd=ROOT, check=False, capture_output=True)
        name = path.relative_to(ROOT)
        if result.returncode:
            sys.stderr.write(result.stderr.decode(errors='replace'))
            failures.append(f'{name}: qmlformat failed with exit code {result.returncode}')
        elif result.stdout != path.read_bytes():
            failures.append(f'{name}: not formatted; run pyside6-qmlformat --inplace {name}')
    return failures


def main():
    python_files = files('.py')
    qml_files = files('.qml')
    failures = whitespace([*python_files, *qml_files])
    for failure in failures:
        print(failure)

    ruff = executable('ruff')
    qmllint = executable('pyside6-qmllint')
    qmlformat = executable('pyside6-qmlformat')
    if not ruff:
        print('ruff is missing; install requirements-test.txt', file=sys.stderr)
        failures.append('ruff')
    else:
        if run([ruff, 'check', *map(str, python_files)], f'Ruff ({len(python_files)} Python files)'):
            failures.append('ruff')
        if run([ruff, 'format', '--check', *map(str, python_files)], f'Ruff format ({len(python_files)} Python files)'):
            failures.append('ruff format')
    if not qmllint:
        print('pyside6-qmllint is missing; install requirements.txt', file=sys.stderr)
        failures.append('qmllint')
    elif run([qmllint, *map(str, qml_files)], f'qmllint ({len(qml_files)} QML files)'):
        failures.append('qmllint')
    if not qmlformat:
        print('pyside6-qmlformat is missing; install requirements.txt', file=sys.stderr)
        failures.append('qmlformat')
    else:
        format_failures = qml_format(qmlformat, qml_files)
        for failure in format_failures:
            print(failure)
        failures.extend(format_failures)

    if failures:
        print(f'Lint failed with {len(failures)} issue(s).', file=sys.stderr)
        return 1
    print(f'Lint passed for {len(python_files)} Python and {len(qml_files)} QML files.')
    return 0


if __name__ == '__main__':
    sys.exit(main())

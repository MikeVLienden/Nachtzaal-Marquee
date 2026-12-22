#!/usr/bin/env python3
"""Run the automated Marquee regressions, each in a fresh process."""

import argparse
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from tools.demo_budget import PARENT_TIMEOUT_SECONDS

ROOT = Path(__file__).resolve().parent
# These suites use unittest discovery rather than a standalone entry point.
UNIT_ONLY = {
    'test_artwork.py',
    'test_episode_order.py',
    'test_intro_segments.py',
    'test_link_guard.py',
    'test_quality_preview.py',
    'test_sdr_video_output.py',
    'test_subtitles.py',
}
MEDIA = {
    'test_film_os_sdr.py': 'sdr',
    'test_embedded_subtitles.py': 'sdr',
    'test_subtitle_menu.py': 'sdr',
    'test_hdr_preview.py': 'pq',
}


def fixtures(directory, ffmpeg):
    srt = directory / 'fixture.srt'
    srt.write_text('1\n00:00:00,000 --> 00:00:07,900\nFilm-OS SDR test subtitles\n')
    sdr, pq = directory / 'sdr.mkv', directory / 'pq.mkv'
    subprocess.run(
        [
            ffmpeg,
            '-nostdin',
            '-v',
            'error',
            '-f',
            'lavfi',
            '-i',
            'testsrc2=size=320x180:rate=24:duration=8',
            '-f',
            'lavfi',
            '-i',
            'sine=frequency=440:duration=8',
            '-f',
            'lavfi',
            '-i',
            'sine=frequency=660:duration=8',
            '-i',
            str(srt),
            '-map',
            '0:v',
            '-map',
            '1:a',
            '-map',
            '2:a',
            '-map',
            '3:s',
            '-c:v',
            'libx264',
            '-threads:v',
            '2',
            '-g',
            '24',
            '-pix_fmt',
            'yuv420p',
            '-c:a',
            'aac',
            '-c:s',
            'srt',
            '-metadata:s:s:0',
            'language=eng',
            str(sdr),
        ],
        check=True,
        timeout=90,
    )
    subprocess.run(
        [sys.executable, str(ROOT / 'tests/make_pq_fixture.py'), str(sdr), str(pq)],
        check=True,
        timeout=90,
    )
    return {'sdr': sdr, 'pq': pq}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    media_options = parser.add_mutually_exclusive_group()
    media_options.add_argument('--no-media', action='store_true', help='explicitly skip media regression tests')
    media_options.add_argument(
        '--demo-dir', type=Path, help='also validate the optional real demo clips in this directory'
    )
    args = parser.parse_args()
    ffmpeg = shutil.which('ffmpeg')
    if args.demo_dir is not None and not (args.demo_dir.is_dir() and ffmpeg and shutil.which('ffprobe')):
        parser.error('--demo-dir requires an existing directory and ffmpeg/ffprobe on PATH')
    if importlib.util.find_spec('PySide6') is None:
        parser.error('install Python dependencies: python3 -m pip install -r requirements.txt')
    if not args.no_media and (
        not ffmpeg or any(importlib.util.find_spec(dependency) is None for dependency in ('av', 'numpy'))
    ):
        parser.error(
            'media tests need FFmpeg with libx264 and requirements-test.txt; use --no-media to explicitly skip them'
        )
    tests = sorted([*(ROOT / 'tests').rglob('test*.py'), ROOT / 'tests/film_os_player_smoke.py'])
    failures = []
    skipped = passed = 0
    with tempfile.TemporaryDirectory(prefix='marquee-tests-') as work:
        directory = Path(work)
        try:
            media = {} if args.no_media else fixtures(directory, ffmpeg)
        except (OSError, subprocess.SubprocessError) as error:
            print(f'Could not generate test media: {error}', file=sys.stderr)
            return 1
        for i, test in enumerate(tests):
            name = test.relative_to(ROOT).as_posix()
            kind = MEDIA.get(test.name)
            if kind and args.no_media:
                print(f'SKIP {name} (--no-media)', flush=True)
                skipped += 1
                continue
            sandbox = directory / str(i)
            env = dict(
                os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', PYTHONDONTWRITEBYTECODE='1'
            )
            env.pop('PYTHONOPTIMIZE', None)  # Assertions are part of the test suite.
            # Put this checkout first, while preserving paths to virtualenv dependencies.
            env['PYTHONPATH'] = os.pathsep.join(filter(None, (str(ROOT), env.get('PYTHONPATH'))))
            for var in ('XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME', 'XDG_RUNTIME_DIR', 'XDG_STATE_HOME'):
                target = sandbox / var.lower()
                target.mkdir(parents=True, mode=0o700)
                env[var] = str(target)
            if test.name == 'film_os_player_smoke.py':
                env['NACHTZAAL_HIDE_MARQUEE_PLAYER'] = '1'
            if test.name in UNIT_ONLY:
                command = ['-m', 'unittest', 'discover', '-s', str(test.parent), '-p', test.name]
            else:
                command = [str(test)] + ([str(media[kind])] if kind else [])
            print(f'RUN  {name}', flush=True)
            commands = [command]
            if name == 'tests/alpha3/test-playback-source.py':
                # A new process must read the state written by the previous one.
                commands.append([*command, '--restart'])
            for invocation in commands:
                try:
                    result = subprocess.run([sys.executable, *invocation], cwd=ROOT, env=env, timeout=90)
                except subprocess.TimeoutExpired:
                    print(f'FAIL {name}: timeout', flush=True)
                    failures.append(name)
                    break
                if result.returncode:
                    print(f'FAIL {name}: exit {result.returncode}', flush=True)
                    failures.append(name)
                    break
            else:
                passed += 1
        demo_name = 'tests/demo_regression.py'
        if args.demo_dir is None:
            print(f'SKIP {demo_name} (--demo-dir not supplied)', flush=True)
            skipped += 1
        else:
            print(f'RUN  {demo_name}', flush=True)
            demo_env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE='1')
            demo_env.pop('PYTHONOPTIMIZE', None)
            try:
                result = subprocess.run(
                    [sys.executable, str(ROOT / demo_name), str(args.demo_dir.resolve())],
                    cwd=ROOT,
                    env=demo_env,
                    timeout=PARENT_TIMEOUT_SECONDS,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                print(f'FAIL {demo_name}: runner timeout after {PARENT_TIMEOUT_SECONDS}s', flush=True)
                failures.append(demo_name)
            except OSError:
                print(f'FAIL {demo_name}: could not start', flush=True)
                failures.append(demo_name)
            else:
                if result.returncode:
                    print(f'FAIL {demo_name}: exit {result.returncode}', flush=True)
                    failures.append(demo_name)
                else:
                    passed += 1
    print(f'Suites: {passed} passed, {len(failures)} failed, {skipped} skipped.', flush=True)
    for name in failures:
        print(f'  {name}')
    return int(bool(failures) or not tests)


if __name__ == '__main__':
    sys.exit(main())

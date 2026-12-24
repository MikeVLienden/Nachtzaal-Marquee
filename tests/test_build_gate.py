#!/usr/bin/env python3
"""Exercise release-gate integrity and media test fail-closed behavior."""

import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from tests import demo_regression
from tools import build_check
from tools.demo_budget import MAX_SUITE_SECONDS, PARENT_TIMEOUT_SECONDS, suite_seconds


def load_packager():
    path = build_check.ROOT / 'tools/package-marquee-release.py'
    spec = importlib.util.spec_from_file_location('release_packager', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BuildGate(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.repo = self.temp / 'repo'
        self.repo.mkdir()
        (self.repo / 'app').mkdir()
        (self.repo / 'app/version.py').write_text("APP_VERSION = '0.4.0-beta.7'\n")
        (self.repo / 'app/releases.py').write_text("ABI = 'nachtzaal-app-1'\n")
        (self.repo / 'app/payload.py').write_text('validated = True\n')
        self.git('init', '-q')
        self.git('add', '.')
        self.git('-c', 'user.name=Tests', '-c', 'user.email=tests@example.invalid', 'commit', '-qm', 'Fixture')

    def test_build_gate_standalone_import_outside_checkout(self):
        env = dict(os.environ, PYTHONPATH=str(build_check.ROOT / 'tools'))
        subprocess.run(
            [sys.executable, '-c', 'import build_check; assert build_check.MINIMUM_DEMOS == 19'],
            cwd=self.temp,
            env=env,
            check=True,
            timeout=10,
        )

    def git(self, *args):
        return build_check.git_bytes(self.repo, *args)

    def test_hidden_index_entries_rejected(self):
        for flag in ('assume-unchanged', 'skip-worktree'):
            with self.subTest(flag=flag):
                self.git('update-index', '--' + flag, 'app/payload.py')
                payload = self.repo / 'app/payload.py'
                payload.write_text('validated = False\n')
                self.assertFalse(self.git('status', '--porcelain'))
                with self.assertRaisesRegex(build_check.GateError, flag):
                    build_check.git_tree(self.repo)
                self.git('update-index', '--no-' + flag, 'app/payload.py')
                payload.write_text('validated = True\n')

    def test_packager_uses_snapshot_even_after_new_commit(self):
        packager = load_packager()
        before = build_check.git_tree(self.repo)
        expected = {p.as_posix(): (self.repo / p).read_bytes() for p, _, _ in build_check.tree_blobs(self.repo, before)}
        out = self.temp / 'out'

        def gate_then_change(root, *_):
            self.assertEqual(root, self.repo)
            self.assertEqual(build_check.git_tree(self.repo), before)
            (self.repo / 'app/payload.py').write_text('validated = False\n')
            (self.repo / 'app/version.py').write_text("APP_VERSION = '0.4.0-beta.8'\n")
            (self.repo / 'app/unvalidated.py').touch()
            self.git('add', '.')
            self.git('-c', 'user.name=Tests', '-c', 'user.email=tests@example.invalid', 'commit', '-qm', 'Changed')
            return before

        def sign(command, *, check):
            self.assertEqual(command[:2], ['openssl', 'pkeyutl'])
            self.assertTrue(check)
            Path(command[-1]).write_bytes(bytes(64))

        argv = ['packager', 'v0.4.0-beta.7', str(out), '--key', 'mock', '--demo-dir', str(self.temp)]
        with patch.object(packager, 'root', self.repo), patch.object(packager, 'preflight', gate_then_change):
            signer = Mock(wraps=subprocess)
            signer.run.side_effect = sign
            with patch.object(sys, 'argv', argv), patch.object(packager, 'subprocess', signer):
                packager.main()
        with zipfile.ZipFile(out / packager.ZIP) as archive:
            self.assertEqual(set(archive.namelist()), {'release.json', *expected})
            for name, blob in expected.items():
                self.assertEqual(archive.read(name), blob)

    def test_gate_executes_snapshot_and_rejects_empty_os_tests(self):
        os_source = self.temp / 'os'
        test_dir = os_source / 'tests/alpha3'
        test_dir.mkdir(parents=True)
        actual_step = build_check.run_step
        gate_tree = build_check.git_tree(self.repo)

        def step(label, command, cwd):
            if label == 'Nachtzaal OS regressions':
                actual_step(label, command, cwd)
            else:
                self.assertNotEqual(cwd, self.repo)
                self.assertEqual((cwd / 'app/payload.py').read_text(), 'validated = True\n')
                self.assertEqual(Path(command[1]).parent, cwd)

        with patch.object(build_check, 'validate_demos'), patch.object(build_check, 'run_step', side_effect=step):
            with self.assertRaisesRegex(build_check.GateError, 'Nachtzaal OS regressions failed'):
                build_check.preflight(self.repo, self.temp, os_source)
            (test_dir / 'test_sample.py').write_text(
                'import unittest\nclass OS(unittest.TestCase):\n    def test_passes(self): pass\n'
            )
            self.assertEqual(build_check.preflight(self.repo, self.temp, os_source), gate_tree)


class DemoGate(unittest.TestCase):
    def test_vfr_requires_complete_positive_adjacent_timestamps(self):
        def frames(stamps):
            return [{} if stamp is None else {'best_effort_timestamp': stamp} for stamp in stamps]

        with self.assertRaisesRegex(ValueError, 'incomplete frame timestamps'):
            demo_regression.check_variable_cadence(frames([0, 100, None, 300, 400]))
        for stamps in ([0, 100, 200], [0, 100, 100, 300], [200, 100, 300]):
            with self.subTest(stamps=stamps), self.assertRaises(ValueError):
                demo_regression.check_variable_cadence(frames(stamps))
        demo_regression.check_variable_cadence(frames([0, 100, 220, 320, 460]))

    def test_demo_budget_scales_and_reports_exhaustion_once(self):
        budget = demo_regression.demo_budget_seconds()
        self.assertGreater(budget, 12 * len(demo_regression.CASES))
        self.assertLessEqual(budget, MAX_SUITE_SECONDS)
        self.assertLess(MAX_SUITE_SECONDS, PARENT_TIMEOUT_SECONDS)
        self.assertGreater(suite_seconds(19), suite_seconds(11))
        with tempfile.TemporaryDirectory() as directory:
            for name in demo_regression.CASES:
                (Path(directory) / name).touch()
            output = io.StringIO()
            with (
                patch.object(demo_regression.shutil, 'which', return_value='/usr/bin/ffmpeg'),
                patch.object(demo_regression.time, 'monotonic', side_effect=(0, 0, budget + 1)),
                patch.object(demo_regression, 'check_demo', return_value=3) as check,
                contextlib.redirect_stdout(output),
            ):
                self.assertEqual(demo_regression.main([directory]), 1)
            self.assertEqual(check.call_count, 1)
            self.assertEqual(output.getvalue().count('wall-clock budget exhausted'), 1)
            self.assertIn(f'{len(demo_regression.CASES) - 1} fixture check(s) incomplete', output.getvalue())

    def test_runtime_manifest_cannot_run_fewer_than_static_release_count(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tests = root / 'tests'
            tests.mkdir()
            fixtures = root / 'fixtures'
            fixtures.mkdir()
            for name in demo_regression.CASES:
                (fixtures / name).touch()
            source = (build_check.ROOT / 'tests/demo_regression.py').read_text()
            main_guard = "if __name__ == '__main__':"
            script = tests / 'demo_regression.py'
            script.write_text(source.replace(main_guard, 'CASES.clear()\n\n' + main_guard))
            build_check.validate_demos(root, fixtures)  # The initial literal still declares 19 clips.
            run = subprocess.run(
                [sys.executable, str(script), str(fixtures)],
                env=dict(os.environ, PYTHONPATH=str(build_check.ROOT)),
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertNotEqual(run.returncode, 0)
            self.assertIn('runtime demo manifest must require at least 19 demos; found 0', run.stderr)
            self.assertNotIn('demo checks passed', run.stdout)

    def test_command_timeout_reports_the_limiting_budget(self):
        command = ['ffprobe']
        with (
            patch.object(demo_regression.time, 'monotonic', return_value=0),
            patch.object(demo_regression.subprocess, 'run', side_effect=subprocess.TimeoutExpired(command, 1)),
        ):
            with self.assertRaises(demo_regression.SuiteBudgetExceeded):
                demo_regression.run(command, deadline=1)
            with self.assertRaises(subprocess.TimeoutExpired):
                demo_regression.run(command, deadline=demo_regression.CASE_COMMAND_SECONDS + 1)


if __name__ == '__main__':
    unittest.main()

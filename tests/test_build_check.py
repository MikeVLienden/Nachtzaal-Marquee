import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.build_check import GateError, preflight, validate_demos


class BuildGateTests(unittest.TestCase):
    def test_requires_real_media_folder_and_manifest(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            with self.assertRaises(GateError):
                validate_demos(folder, folder / 'missing')
            tests = folder / 'tests'
            tests.mkdir()
            manifest = tests / 'demo_regression.py'
            manifest.write_text("CASES = {'one.mkv': ()}\n")
            with self.assertRaisesRegex(GateError, 'at least 19'):
                validate_demos(folder, folder)
            cases = {f'fixture{i}.mkv': () for i in range(19)}
            manifest.write_text(f'CASES = {cases!r}\n')
            with self.assertRaisesRegex(GateError, 'Missing required'):
                validate_demos(folder, folder)

    def test_demo_failure_stops_next_steps(self):
        with (
            patch('tools.build_check.git_tree', return_value='tree'),
            patch('tools.build_check.validate_demos'),
            patch('tools.build_check.write_tree'),
            patch('tools.build_check.run_step', side_effect=GateError('demo failed')) as run,
        ):
            with self.assertRaises(GateError):
                preflight(Path.cwd(), Path.cwd())
            self.assertEqual(run.call_count, 1)

    def test_success_includes_full_tests_lint_and_os(self):
        with tempfile.TemporaryDirectory() as work:
            os_source = Path(work)
            (os_source / 'tests/alpha3').mkdir(parents=True)
            with (
                patch('tools.build_check.git_tree', return_value='tree'),
                patch('tools.build_check.validate_demos'),
                patch('tools.build_check.write_tree'),
                patch('tools.build_check.run_step') as run,
            ):
                preflight(Path.cwd(), Path.cwd(), os_source)
                self.assertEqual(run.call_count, 3)
                self.assertIn('--demo-dir', run.call_args_list[0].args[1])
                self.assertIn('unittest', run.call_args_list[2].args[1][2])

    def test_image_requested_tree_must_match_before_running_tests(self):
        with (
            patch('tools.build_check.git_tree', return_value='actual'),
            patch('tools.build_check.run_step') as run,
        ):
            with self.assertRaisesRegex(GateError, 'requested tree'):
                preflight(Path.cwd(), Path.cwd(), expected_tree='other')
            run.assert_not_called()

    def test_changed_tree_fails_even_after_success(self):
        with (
            patch('tools.build_check.git_tree', side_effect=['old', 'new']),
            patch('tools.build_check.validate_demos'),
            patch('tools.build_check.write_tree'),
            patch('tools.build_check.run_step'),
        ):
            with self.assertRaisesRegex(GateError, 'source changed'):
                preflight(Path.cwd(), Path.cwd())


if __name__ == '__main__':
    unittest.main()

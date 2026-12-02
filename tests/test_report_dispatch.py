"""Protocol selection, file discovery and GUI analysis messages."""

import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from app.cli import main
from app.main import JumputilsApp
from app.protocols.common import TRIAL_DJ, TRIAL_SDJ_L, TRIAL_SDJ30_R


class ReportDispatchTests(unittest.TestCase):
    def test_trial_discovery_and_dispatch_by_selection(self):
        dj_files = ('DJ_1.C3D', 'SDJ_L_1.c3d', 'SDJ30_R_1.c3d')
        dj_trials = dict(zip(dj_files, (TRIAL_DJ, TRIAL_SDJ_L, TRIAL_SDJ30_R)))
        cmj_files = ('CMJ_1.C3D', 'cmj_1.CSV', 'CMJ_2.csv')
        cmj_csvs = ['cmj_1.csv', 'cmj_2.csv']
        cases = (
            ('DJ-only', 'auto', dj_files, dj_trials, [], ['CMJ']),
            ('DJ-only', 'dj', dj_files, dj_trials, [], []),
            ('DJ-only', 'cmj', dj_files, {}, [], ['CMJ']),
            ('CMJ-only', 'auto', cmj_files, {}, cmj_csvs, ['DJ/SDJ']),
            ('CMJ-only', 'cmj', cmj_files, {}, cmj_csvs, []),
            ('CMJ-only', 'dj', cmj_files, {}, [], ['DJ/SDJ']),
            ('mixed', 'auto', dj_files + cmj_files, dj_trials, cmj_csvs, []),
            ('mixed', 'dj', dj_files + cmj_files, dj_trials, [], []),
            ('mixed', 'cmj', dj_files + cmj_files, {}, cmj_csvs, []),
            ('empty', 'auto', (), {}, [], ['DJ/SDJ', 'CMJ']),
        )
        for folder_kind, selection, files, expected_dj, expected_cmj, skipped in cases:
            with self.subTest(folder=folder_kind, selection=selection), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp) / 'nested'
                folder.mkdir()
                for name in (*files, 'unrelated.c3d', 'DJ_9.csv'):
                    (folder / name).touch()
                (folder / 'CMJ_99.csv').mkdir()
                argv = ['jumputils', tmp, '--recursive', '--protocol', selection]
                if not expected_cmj and selection != 'cmj':
                    # The otherwise incompatible CMJ option is irrelevant here.
                    argv.extend(['--cmj-force-source', 'c3d'])
                with (
                    patch('sys.argv', argv),
                    patch('app.cli.read_c3d_trial', side_effect=ValueError('DJ force unavailable')) as dj_reader,
                    patch('app.cli.read_cmj_csv', side_effect=ValueError('CMJ force unavailable')) as cmj_reader,
                    patch('app.cli.read_cmj_trial') as cmj_c3d_reader,
                    redirect_stdout(io.StringIO()) as log,
                    self.assertRaises(SystemExit) as failure,
                ):
                    main()

                self.assertEqual({call.args[0].name: call.args[1] for call in dj_reader.call_args_list}, expected_dj)
                self.assertEqual([call.args[0].name.casefold() for call in cmj_reader.call_args_list], expected_cmj)
                cmj_c3d_reader.assert_not_called()
                for name in ('DJ/SDJ', 'CMJ'):
                    self.assertEqual(f'Skipped {name}:' in log.getvalue(), name in skipped)
                self.assertIn('No trials were processed' if expected_dj or expected_cmj else 'No trials found', str(failure.exception))
                self.assertNotIn('quiet standing', str(failure.exception).lower())


class GuiAnalysisMessageTests(unittest.TestCase):
    def test_failed_report_includes_trial_errors_from_stdout(self):
        gui = JumputilsApp.__new__(JumputilsApp)
        gui.root = Mock()
        reason = 'DJ_1.c3d: Raw force CSV not found: DJ_1.csv'
        result = subprocess.CompletedProcess([], 1, stdout=f'Warnings / skipped files:\n - {reason}\n',
                                             stderr='No trials were processed successfully.\n')
        with patch('app.main.subprocess.run', return_value=result):
            gui._run_report([], Path('report.html'))
        delay, callback, details = gui.root.after.call_args.args
        self.assertEqual((delay, callback), (0, gui._report_failed))
        self.assertIn(reason, details)
        self.assertIn(result.stderr.strip(), details)

    def test_successful_report_shows_missing_selected_type(self):
        gui = JumputilsApp.__new__(JumputilsApp)
        gui.root = Mock()
        note = 'Skipped CMJ: no CMJ C3D or force CSV trials found.'
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'report.html'
            output.touch()
            result = subprocess.CompletedProcess([], 0, stdout=f'{note}\nWrote HTML report\n', stderr='')
            with patch('app.main.subprocess.run', return_value=result):
                gui._run_report([], output)
            gui.root.after.assert_called_once_with(0, gui._report_finished, output, note)


if __name__ == '__main__':
    unittest.main()

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ollama_ngrok.config import install


class Installation(unittest.TestCase):
    def test_missing_tools_before_network(self):
        with patch('shutil.which', return_value=None), patch('subprocess.run') as run, \
                patch('ollama_ngrok.config.binary_path', return_value=None):
            with self.assertRaisesRegex(RuntimeError, 'curl, tar, zstd'):
                install()
            run.assert_not_called()

    def test_existing_install_is_reused(self):
        with patch('ollama_ngrok.config.binary_path', return_value='/existing/ollama'), \
                patch('subprocess.run') as run:
            self.assertEqual(install(), '/existing/ollama')
            run.assert_not_called()

    def test_failed_update_preserves_previous_install(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path, 'home', return_value=Path(tmp)), \
                patch('shutil.which', return_value='/mock'), \
                patch('subprocess.run', side_effect=subprocess.CalledProcessError(1, 'curl')):
            base = Path(tmp, '.local/share/ollama-ngrok')
            base.mkdir(parents=True)
            (base / 'current').symlink_to('prior')
            with self.assertRaises(RuntimeError):
                install(update=True)
            self.assertEqual(list(base.iterdir()), [base / 'current'])
            self.assertEqual((base / 'current').readlink(), Path('prior'))

    def test_mocked_install_then_reuse(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path, 'home', return_value=Path(tmp)), \
                patch('shutil.which', side_effect=lambda name: None if name == 'ollama' else '/mock'), \
                patch('subprocess.run') as run:
            def simulate(args, **kwargs):
                self.assertGreater(kwargs['timeout'], 0)
                if args[0] == 'tar':
                    binary = Path(args[-1], 'bin/ollama')
                    binary.parent.mkdir()
                    binary.touch(mode=0o700)
            run.side_effect = simulate
            binary = install()
            self.assertTrue(Path(binary).is_file())
            self.assertEqual(install(), binary)
            self.assertEqual(run.call_count, 3)

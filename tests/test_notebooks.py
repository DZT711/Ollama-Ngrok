import glob
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from IPython.core.inputtransformer2 import TransformerManager
import nbformat


class Exports(unittest.TestCase):
    def test_syntax_and_safety(self):
        for name in glob.glob('*.ipynb'):
            nb = nbformat.read(name, as_version=4)
            nbformat.validate(nb)
            for cell in nb.cells:
                if cell.cell_type == 'code':
                    compile(TransformerManager().transform_cell(cell.source), name, 'exec')
                    self.assertFalse(cell.outputs)
                    self.assertNotRegex(cell.source, r'pkill|killall|ngrok\.(kill|connect)|0\.0\.0\.0')

    def test_standalone(self):
        for name in ['agent-ready-ollama.ipynb', 'agent-server.ipynb']:
            cells = json.loads(Path(name).read_text())['cells']
            cell, = [c for c in cells if 'runtime-core' in c['metadata'].get('tags', [])]
            code = ''.join(cell['source']).split('# End generated core')[0]
            playground = name == 'agent-ready-ollama.ipynb'
            code += f"\nassert ('ManagedSession' in globals()) == {playground!r}"
            if playground:
                code += "\nassert ManagedSession.__module__.endswith('.agent') and callable(evaluate_installed)"
            with tempfile.TemporaryDirectory() as cwd:
                subprocess.run([sys.executable, '-IS', '-'], input=code + '\nassert Runtime and not Runtime().running()', text=True,
                               cwd=cwd, check=True)

    def test_playground_full_setup_and_no_automatic_evaluation(self):
        cells = {c['id']: ''.join(c['source']) for c in
                 json.loads(Path('agent-ready-ollama.ipynb').read_text())['cells']}
        code = cells['b92b5f66']
        before, after = code.split('# End generated core')
        # Exercise the real shell without installing Ollama, packages or a model.
        code = before + """
from unittest.mock import Mock, patch
with patch.object(Runtime, "start", return_value={"version":"fixture"}) as start, patch("importlib.util.find_spec",return_value=True):
    exec(SETUP)
    exec(SETUP)
    assert start.call_count == 2
probe = Mock()
with patch.dict(globals(), {"evaluate_installed":probe}):
    exec(PROBE)
    probe.assert_not_called()
    assert evaluation_json is None
"""
        with tempfile.TemporaryDirectory() as cwd:
            subprocess.run([sys.executable, '-IS', '-'], cwd=cwd, check=True, text=True,
                           input=f'SETUP={after!r}\nPROBE={cells["evaluation"]!r}\n'+code)

    def test_drift(self):
        subprocess.run([sys.executable, 'scripts/build_notebook.py', '--check'], check=True)

    def test_catalogue_bootstrap_and_chat(self):
        from unittest.mock import Mock
        import io
        cells = [''.join(c['source']) for c in json.loads(Path('agent-ready-ollama.ipynb').read_text())['cells']
                 if c['cell_type']=='code']
        from ollama_ngrok.backend import Ollama
        ns = {'Ollama': Ollama, '_runtime': Mock(port=11434, settings={'APP_CACHE_ENTRIES': 2}), 'run': Mock(), 're': __import__('re')}
        from contextlib import nullcontext
        ns["_runtime"].model_mutation.return_value = nullcontext()
        ns["_runtime"].adapter.return_value = Ollama(ns["_runtime"])
        setup, pull = cells[3].split('LATEST_LLAMA_MODEL =', 1)
        exec(setup, ns)
        ns['library_models'] = lambda: ('llama2', 'llama3.2', 'llama3.10', 'unrelated')
        exec('LATEST_LLAMA_MODEL ='+pull, ns)
        ns['_runtime'].model_mutation.assert_called_once_with()
        self.assertEqual(ns['run'].call_args.args[0][1:], ['pull', 'llama3.10'])
        exec(cells[4].split('def open_model_catalogue')[0], ns)
        with unittest.mock.patch('ollama_ngrok.backend.urlopen') as send:
            send.return_value = io.BytesIO(b'{"models":[{"name":"example:tag"}]}')
            self.assertEqual(ns['installed_model_tags'](), ['example:tag'])
        import ast
        import textwrap
        fn = next(x for x in ast.walk(ast.parse(cells[5]))
                  if isinstance(x, ast.FunctionDef) and x.name=='request_api')
        exec(textwrap.dedent(ast.get_source_segment(cells[5], fn)), ns)
        ns['_runtime'].require_owner.side_effect = RuntimeError('detached')
        with self.assertRaisesRegex(RuntimeError, 'detached'):
            ns['request_api']('chat', {})
        send.assert_called_once()

    def test_legacy_variants(self):
        cells = [c for c in json.loads(Path('ollamaNgrokDemo.ipynb').read_text())['cells']
                 if c['cell_type']=='code']
        self.assertEqual(len(cells[2:]), 7)
        for cell in cells[2:]:
            s = ''.join(cell['source'])
            self.assertEqual(s.count('@_runtime.model_mutation()'), 2)
            for command in ('stop ngrok', 'stop server', 'def pull_model', 'def delete_model',
                            'def process_command', '_runtime.require_owner()'):
                self.assertIn(command, s, command)

    def test_generated_edit_rejected(self):
        from scripts.build_notebook import render
        raw = Path('agent-server.ipynb').read_text()
        self.assertEqual(raw, render(render(raw)))
        with self.assertRaises(ValueError):
            render(raw.replace('from types import ModuleType', '# unexpected edit'))

    def test_old_widget_cannot_start(self):
        # Exercise the actual closure with a stale panel identity.
        import ast
        import textwrap
        cells = json.loads(Path('agent-ready-ollama.ipynb').read_text())['cells']
        src = ''.join(next(c['source'] for c in cells if 'def open_model_catalogue():' in ''.join(c['source'])))
        fn = next(n for n in ast.walk(ast.parse(src))
                  if isinstance(n, ast.FunctionDef) and n.name == 'change_server')
        ns = {'token': object(), '_panel_token': None}
        exec('def bind():\n    busy = False\n' + textwrap.indent(textwrap.dedent(ast.get_source_segment(src, fn)), '    ') + '\n    return change_server', ns)
        ns['change_server'] = ns['bind']()
        ns['change_server'](True)

"""demo 端到端：scan → render → lint → --verify-moc，并检查渲染确定性。"""

import json
import os
import shutil
import tempfile
import unittest

from helpers import DEMO, run_tool


def _snapshot(root):
    out = {}
    for base, _dirs, files in os.walk(root):
        for name in files:
            p = os.path.join(base, name)
            with open(p, 'rb') as f:
                out[os.path.relpath(p, root).replace(os.sep, '/')] = f.read()
    return out


class DemoPipelineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='qcwg-demo-')
        cls.repo = os.path.join(cls.tmp, 'demo-qt-app')
        shutil.copytree(DEMO, cls.repo, ignore=shutil.ignore_patterns('code_wiki'))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_pipeline(self):
        repo = self.repo
        r = run_tool('scan_signal_graph.py', '--repo', repo, '--include-untracked')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('sender解析率=100.0%', r.stdout)
        self.assertIn('receiver解析率=100.0%', r.stdout)

        graph_path = os.path.join(repo, 'code_wiki', 'signal_graph.json')
        with open(graph_path, encoding='utf-8') as f:
            graph = json.load(f)
        names = {c['name'] for c in graph['nodes']['classes']}
        self.assertTrue({'MainWindow', 'DataProcessor', 'SettingsDialog', 'WorkerThread'} <= names, names)
        self.assertGreater(len(graph['edges']['signal_connection']), 0)

        r = run_tool('render_wiki.py', '--repo', repo, '--html', 'all')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(os.path.exists(os.path.join(repo, 'code_wiki', 'index.md')))
        first = _snapshot(os.path.join(repo, 'code_wiki'))

        r = run_tool('render_wiki.py', '--repo', repo, '--lint')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

        # 确定性：再次 scan + render，产物逐字节一致
        with open(graph_path, 'rb') as f:
            graph_bytes = f.read()
        r = run_tool('scan_signal_graph.py', '--repo', repo, '--include-untracked')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(graph_path, 'rb') as f:
            self.assertEqual(f.read(), graph_bytes)
        r = run_tool('render_wiki.py', '--repo', repo, '--html', 'all')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(_snapshot(os.path.join(repo, 'code_wiki')), first)

        # moc 对账（demo 自带合成 Qt5 moc）
        build = os.path.join(repo, 'build')
        r = run_tool('scan_signal_graph.py', '--repo', repo, '--include-untracked',
                     '--verify-moc', build)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('[verify-moc] PASS', r.stdout)
        r = run_tool('verify_moc.py', '--repo', repo, '--build', build)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('[verify-moc] PASS', r.stdout)


if __name__ == '__main__':
    unittest.main()

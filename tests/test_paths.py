"""路径安全：Windows 设备保留名、路径分隔符归一化。"""

import os
import unittest

import helpers  # noqa: F401
from helpers import TempProject
import wiki_config


class ReservedNameTest(unittest.TestCase):
    def test_reserved_stems(self):
        for name in ('nul', 'NUL', 'con', 'aux', 'prn', 'COM1', 'lpt9', 'nul.txt', 'Aux.h'):
            with self.subTest(name=name):
                self.assertTrue(wiki_config.is_windows_reserved(name))
        for name in ('null', 'console', 'com0', 'com10', 'main.cpp', 'auxiliary.h', ''):
            with self.subTest(name=name):
                self.assertFalse(wiki_config.is_windows_reserved(name))

    def test_safe_relpath_never_raises(self):
        rel = wiki_config.safe_relpath(os.path.join('a', 'b.h'), 'a')
        self.assertEqual(rel, 'b.h')


@unittest.skipIf(os.name == 'nt', 'Windows 无法创建名为 nul 的文件/目录')
class ReservedPathScanTest(unittest.TestCase):
    def test_scan_skips_reserved_entries(self):
        proj = TempProject({
            'src/ok.h': 'class Ok : public QObject {\n    Q_OBJECT\nsignals:\n    void okSig();\n};\n',
            'nul/bad.h': 'class Bad : public QObject {\n    Q_OBJECT\n};\n',
            'src/aux.h': 'class Aux : public QObject {\n    Q_OBJECT\n};\n',
        })
        self.addCleanup(proj.cleanup)
        r = proj.scan('--include-untracked')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        names = {c['name'] for c in proj.graph()['nodes']['classes']}
        self.assertIn('Ok', names)
        self.assertNotIn('Bad', names)
        self.assertNotIn('Aux', names)


class PathSeparatorTest(unittest.TestCase):
    def test_graph_paths_use_forward_slashes(self):
        proj = TempProject({
            'src/deep/nested/ok.h': 'class Ok : public QObject {\n    Q_OBJECT\nsignals:\n    void okSig();\n};\n',
            'src/deep/nested/ok.cpp': '#include "ok.h"\n',
        })
        self.addCleanup(proj.cleanup)
        r = proj.scan()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        g = proj.graph()
        headers = [c.get('header', '') for c in g['nodes']['classes']]
        self.assertIn('src/deep/nested/ok.h', headers)
        self.assertFalse(any('\\' in h for h in headers), headers)


if __name__ == '__main__':
    unittest.main()

"""verify_moc：真实 Qt5 / Qt6 moc 产物对账。"""

import os
import unittest

from helpers import DEMO, FIXTURES, TempProject, run_tool

MOC = os.path.join(FIXTURES, 'moc')


def _read(name):
    with open(os.path.join(MOC, name), encoding='utf-8') as f:
        return f.read()


class VerifyMocTest(unittest.TestCase):
    def _project(self, header, moc_name, moc_text=None):
        proj = TempProject({header: _read(header)})
        self.addCleanup(proj.cleanup)
        if moc_text is None:
            proj.copy_in(os.path.join(MOC, moc_name), 'build/' + moc_name)
        else:
            proj.write('build/' + moc_name, moc_text)
        r = proj.scan()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return proj

    def _verify(self, proj, *extra):
        return run_tool('verify_moc.py', '--repo', proj.dir, '--build',
                        os.path.join(proj.dir, 'build'), *extra)

    def test_qt5_namespace_and_long_method_name(self):
        proj = self._project('widgets.h', 'moc_widgets_qt5.cpp')
        g = proj.graph()
        sigs = [s['name'] for s in g['class_details']['MainWindow']['signals']]
        self.assertIn('aVeryLongSignalNameThatExceedsThirtyOneCharacters', sigs)
        r = self._verify(proj)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('PASS', r.stdout)

    def test_qt5_multiple_classes_per_file(self):
        proj = self._project('multi.h', 'moc_multi_qt5.cpp')
        r = self._verify(proj)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('checked=2', r.stdout)

    def test_qt5_multiple_classes_detects_mismatch(self):
        # 把 Beta 的 moc 槽名改掉，确认多类文件里每个类各自对账（不会串池）
        text = _read('moc_multi_qt5.cpp').replace('betaSlot', 'betaSl0t')
        proj = self._project('multi.h', 'moc_multi_qt5.cpp', moc_text=text)
        r = self._verify(proj)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('Beta::betaSl0t', r.stdout)
        self.assertNotIn('Alpha::', r.stdout)

    def test_same_bare_name_in_two_namespaces_not_merged(self):
        proj = self._project('collide.h', 'moc_collide_qt5.cpp')
        r = self._verify(proj)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn('moc_only_signal', r.stdout)
        self.assertIn('PASS', r.stdout)

    def test_same_bare_name_reports_ambiguity_without_merging(self):
        proj = self._project('collide.h', 'moc_collide_qt5.cpp')
        import json
        gp = os.path.join(proj.dir, 'code_wiki', 'signal_graph.json')
        with open(gp, encoding='utf-8') as f:
            g = json.load(f)
        g['class_details']['View']['signals'][0]['name'] = 'otherSig'
        with open(gp, 'w', encoding='utf-8') as f:
            json.dump(g, f)
        r = self._verify(proj)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('moc_ambiguous_class', r.stdout)
        self.assertNotIn('moc_only_signal', r.stdout)

    def test_qt6_moc_fails_instead_of_false_pass(self):
        for header, moc in (('multi.h', 'moc_multi_qt6.cpp'), ('widgets.h', 'moc_widgets_qt6.cpp')):
            with self.subTest(moc=moc):
                proj = self._project(header, moc)
                r = self._verify(proj)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn('moc_zero_matched', r.stdout)
                r = self._verify(proj, '--class', 'Alpha' if header == 'multi.h' else 'Plain')
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn('moc_zero_matched', r.stdout)

    def test_unrelated_moc_reports_zero_matched(self):
        proj = self._project('multi.h', 'moc_widgets_qt5.cpp')
        r = self._verify(proj)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('moc_zero_matched', r.stdout)


class DemoClassFilterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import shutil
        import tempfile
        cls.tmp = tempfile.mkdtemp(prefix='qcwg-demo-')
        cls.repo = os.path.join(cls.tmp, 'demo-qt-app')
        shutil.copytree(DEMO, cls.repo, ignore=shutil.ignore_patterns('code_wiki'))
        r = run_tool('scan_signal_graph.py', '--repo', cls.repo, '--include-untracked')
        assert r.returncode == 0, r.stdout + r.stderr

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _verify(self, *extra):
        return run_tool('verify_moc.py', '--repo', self.repo, '--build',
                        os.path.join(self.repo, 'build'), *extra)

    def test_class_without_moc_does_not_fail(self):
        # demo 只有合成的 moc_MainWindow.cpp；DataProcessor 虽是 Q_OBJECT 但没有 moc 产物
        r = self._verify('--class', 'DataProcessor')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn('moc_zero_matched', r.stdout)

    def test_class_with_moc_passes(self):
        r = self._verify('--class', 'MainWindow')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('checked=1', r.stdout)

    def test_unknown_class_does_not_fail(self):
        r = self._verify('--class', 'NoSuchClass')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == '__main__':
    unittest.main()

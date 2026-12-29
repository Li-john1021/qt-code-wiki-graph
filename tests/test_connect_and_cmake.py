"""connect 解析（命名空间 PMF、常见 ui 指针名）与 CMake 工程 .ui 自动发现。"""

import os
import unittest

from helpers import FIXTURES, TempProject, git

PANEL_H = '''#pragma once
#include <QWidget>
namespace Ui { class Panel; }
namespace app {
class Panel final : public QWidget
{
    Q_OBJECT
public:
    explicit Panel(QWidget *parent = nullptr);
    Ui::Panel *%s;
signals:
    void panelClicked();
public slots:
    void onGo();
};
}
'''

PANEL_CPP = '''#include "panel.h"
namespace app {
Panel::Panel(QWidget *parent) : QWidget(parent) {
    connect(%s->btnGo, &QPushButton::clicked, this, &app::Panel::onGo);
    connect(this, &app::Panel::panelClicked, this, &app::Panel::onGo);
}
void Panel::onGo() {}
}
'''

PANEL_UI = '''<?xml version="1.0" encoding="UTF-8"?>
<ui version="4.0">
 <class>Panel</class>
 <widget class="QWidget" name="Panel">
  <widget class="QPushButton" name="btnGo"/>
 </widget>
</ui>
'''


class NamespacedConnectTest(unittest.TestCase):
    def _scan_panel(self, ui_ptr):
        proj = TempProject({
            'CMakeLists.txt': 'project(panel)\n',
            'src/panel.h': PANEL_H % ui_ptr,
            'src/panel.cpp': PANEL_CPP % ui_ptr,
            'src/panel.ui': PANEL_UI,
        })
        self.addCleanup(proj.cleanup)
        r = proj.scan()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return proj.graph()

    def test_namespaced_pmf_and_ui_pointer_names(self):
        for ui_ptr in ('m_ui', 'ui_', 'm_pUi', 'ui'):
            with self.subTest(ui_ptr=ui_ptr):
                g = self._scan_panel(ui_ptr)
                edges = g['edges']['signal_connection']
                self.assertEqual(len(edges), 2, edges)
                btn = [e for e in edges if e['signal'] == 'clicked']
                self.assertEqual(len(btn), 1, edges)
                e = btn[0]
                self.assertEqual(e['senderExpr'], ui_ptr + '->btnGo')
                self.assertEqual(e['senderKind'], 'ui_widget')
                self.assertEqual(e['sender'], 'btnGo')
                self.assertEqual(e['slot'], 'onGo')
                self.assertEqual(e['slotOwner'], 'Panel')
                own = [e for e in edges if e['signal'] == 'panelClicked']
                self.assertEqual(len(own), 1, edges)
                self.assertEqual(own[0]['sender'], 'Panel')
                self.assertEqual(own[0]['slot'], 'onGo')


class CmakeUiDiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.proj = TempProject({
            'CMakeLists.txt': 'project(panel)\n',
            'src/panel.h': PANEL_H % 'm_ui',
            'src/panel.cpp': PANEL_CPP % 'm_ui',
            'src/panel.ui': PANEL_UI,
            'build/generated.ui': PANEL_UI.replace('btnGo', 'btnGenerated'),
            'tests/t.ui': PANEL_UI.replace('btnGo', 'btnTest'),
        }, tracked=['CMakeLists.txt', 'src/panel.h', 'src/panel.cpp', 'src/panel.ui', 'tests/t.ui'])
        self.addCleanup(self.proj.cleanup)
        self.proj.write('src/untracked.ui', PANEL_UI.replace('btnGo', 'btnUntracked'))
        git(self.proj.dir, 'add', '--', 'build/generated.ui')

    def _ui_widgets(self, graph):
        text = str(graph)
        return text

    def test_discovers_tracked_ui_and_skips_build_tests_untracked(self):
        r = self.proj.scan()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('自动发现 .ui 文件: 1', r.stdout)
        g = self.proj.graph()
        blob = self._ui_widgets(g)
        self.assertIn('btnGo', blob)
        self.assertNotIn('btnGenerated', blob)
        self.assertNotIn('btnTest', blob)
        self.assertNotIn('btnUntracked', blob)
        edges = g['edges']['signal_connection']
        self.assertTrue(any(e['sender'] == 'btnGo' and e['senderKind'] == 'ui_widget' for e in edges), edges)

    def test_include_untracked_still_skips_build_and_tests(self):
        r = self.proj.scan('--include-untracked')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        blob = self._ui_widgets(self.proj.graph())
        self.assertIn('btnUntracked', blob)
        self.assertNotIn('btnGenerated', blob)
        self.assertNotIn('btnTest', blob)


if __name__ == '__main__':
    unittest.main()

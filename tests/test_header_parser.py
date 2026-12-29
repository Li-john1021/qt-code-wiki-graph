"""C++ 头文件类解析边界。"""

import unittest

import helpers  # noqa: F401  (把 tools/ 加入 sys.path)
import scan_signal_graph as scan


def parse(text):
    return {c['name']: c for c in scan.parse_header(text, 'x.h')}


def names(cls, bucket):
    return [x['name'] for x in cls[bucket]]


class HeaderParserTest(unittest.TestCase):
    def test_final_class_and_same_line_brace(self):
        cs = parse('''
class F final : public QObject {
    Q_OBJECT
signals:
    void fSig();
};
class G final : public QObject
{
    Q_OBJECT
public slots:
    void onG();
};
class H : public QObject
{
    Q_OBJECT
signals:
    void hSig();
};
''')
        self.assertEqual(set(cs), {'F', 'G', 'H'})
        self.assertEqual(names(cs['F'], 'signals'), ['fSig'])
        self.assertEqual(names(cs['G'], 'slots'), ['onG'])
        self.assertEqual(names(cs['H'], 'signals'), ['hSig'])
        self.assertTrue(all(c['qobject'] for c in cs.values()))

    def test_single_line_class_definition_is_kept(self):
        cs = parse('''
class A : public QObject { Q_OBJECT };
class B : public QObject {
    Q_OBJECT
signals:
    void bSig();
};
''')
        self.assertEqual(set(cs), {'A', 'B'})
        self.assertTrue(cs['A']['qobject'])
        self.assertEqual(cs['A']['bases'], 'public QObject')
        self.assertEqual(names(cs['B'], 'signals'), ['bSig'])

    def test_single_line_class_with_inline_members(self):
        cs = parse('class A : public QObject { Q_OBJECT signals: void aSig(); public slots: void onA(); };\n')
        self.assertIn('A', cs)
        self.assertTrue(cs['A']['qobject'])
        self.assertEqual(names(cs['A'], 'signals'), ['aSig'])
        self.assertEqual(names(cs['A'], 'slots'), ['onA'])

    def test_forward_declarations(self):
        cs = parse('''
class QCloseEvent;
class Plain : public QObject;
class LineComment : public QObject; // fwd
class BlockComment : public QObject; /* fwd */
class Real : public QObject {
    Q_OBJECT
signals:
    void realSig();
};
''')
        self.assertEqual(set(cs), {'Real'})
        self.assertEqual(names(cs['Real'], 'signals'), ['realSig'])

    def test_multiline_declaration_stops_before_access_label(self):
        cs = parse('''
class C : public QObject {
    Q_OBJECT
public:
    void foo(int a,
             int b
public slots:
    void onX();
    void onY();
signals:
    void sig();
};
''')
        self.assertEqual(names(cs['C'], 'slots'), ['onX', 'onY'])
        self.assertEqual(names(cs['C'], 'signals'), ['sig'])
        self.assertNotIn('onX', names(cs['C'], 'functions'))

    def test_multiline_declaration_stops_before_inline_access_label(self):
        cs = parse('''
class C : public QObject {
    Q_OBJECT
public:
    void foo(int a,
             int b
public slots: void onX();
    void onY();
};
''')
        self.assertEqual(names(cs['C'], 'slots'), ['onX', 'onY'])

    def test_multiline_declaration_with_default_call(self):
        cs = parse('''
class C : public QObject {
    Q_OBJECT
public:
    void foo(int a,
             double b = quietNaN(),
             int c = compute(1, 2));
    void bar(int x,
             int y);
public slots:
    void onX();
signals:
    void sig();
};
''')
        self.assertEqual(names(cs['C'], 'functions'), ['foo', 'bar'])
        self.assertEqual(names(cs['C'], 'slots'), ['onX'])
        self.assertEqual(names(cs['C'], 'signals'), ['sig'])

    def test_namespaced_class_is_recorded(self):
        cs = parse('''
namespace md {
class MainWindow : public QObject
{
    Q_OBJECT
signals:
    void shortSig();
};
}
''')
        self.assertIn('MainWindow', cs)
        self.assertEqual(names(cs['MainWindow'], 'signals'), ['shortSig'])


if __name__ == '__main__':
    unittest.main()

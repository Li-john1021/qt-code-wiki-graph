"""测试公共工具：临时 git 工程、运行 CLI。仅依赖标准库。"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, 'tools')
FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures')
DEMO = os.path.join(ROOT, 'examples', 'demo-qt-app')

sys.path.insert(0, TOOLS)


def run_tool(script, *args, cwd=None):
    """运行 tools/ 下脚本，返回 CompletedProcess（文本输出，UTF-8）。"""
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    return subprocess.run(
        [sys.executable, os.path.join(TOOLS, script), *args],
        cwd=cwd or ROOT, capture_output=True, text=True,
        encoding='utf-8', errors='replace', env=env,
    )


def git(repo, *args):
    return subprocess.run(
        ['git', '-c', 'user.name=test', '-c', 'user.email=test@example.com',
         '-c', 'commit.gpgsign=false', *args],
        cwd=repo, capture_output=True, text=True, encoding='utf-8', errors='replace',
    )


class TempProject:
    """临时目录中的 git 工程；退出时删除。"""

    def __init__(self, files=None, tracked=None):
        self.dir = tempfile.mkdtemp(prefix='qcwg-test-')
        for rel, content in (files or {}).items():
            self.write(rel, content)
        git(self.dir, 'init', '-q')
        if tracked is None:
            git(self.dir, 'add', '-A')
        elif tracked:
            git(self.dir, 'add', '--', *tracked)

    def write(self, rel, content):
        path = os.path.join(self.dir, *rel.split('/'))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        mode = 'wb' if isinstance(content, bytes) else 'w'
        with open(path, mode, **({} if mode == 'wb' else {'encoding': 'utf-8', 'newline': '\n'})) as f:
            f.write(content)
        return path

    def copy_in(self, src, rel):
        dst = os.path.join(self.dir, *rel.split('/'))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
        return dst

    def scan(self, *extra):
        return run_tool('scan_signal_graph.py', '--repo', self.dir, *extra)

    def graph(self):
        with open(os.path.join(self.dir, 'code_wiki', 'signal_graph.json'), encoding='utf-8') as f:
            return json.load(f)

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)

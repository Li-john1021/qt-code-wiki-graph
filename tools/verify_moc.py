#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verify_moc.py — 用 moc 产物对账扫描器的信号/槽清单（可选校验层）

定位（不是事实源）：
  - 事实源仍是 .h/.cpp 源码扫描（scan_signal_graph.py）
  - moc_*.cpp 是构建产物，只作 oracle：抓「声明漏收 / 多收」
  - 无 build 目录或无 moc 文件时跳过，不阻塞编译

解析策略（跨 Qt5/Qt6 尽量稳）：
  1. 从 QT_MOC_LITERAL 行尾 // "Name" 注释提字符串池
  2. 解析 qt_meta_data_<Class>[] 数组（header + method 表）
  3. method type: (flags>>2)&3 → 0 method / 1 signal / 2 slot / 3 ctor

用法：
  python tools/verify_moc.py --repo /path/to/qt-project --build build
  python tools/scan_signal_graph.py --repo ... --verify-moc build
"""

import argparse
import os
import re
import sys
from collections import defaultdict


def read_text(path):
    raw = open(path, 'rb').read()
    if raw.startswith(b'\xef\xbb\xbf'):
        return raw.decode('utf-8-sig')
    for enc in ('utf-8', 'gbk'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode('utf-8', errors='replace')


# QT_MOC_LITERAL(idx, offset, size) // "Name"
LITERAL_RE = re.compile(
    r'QT_MOC_LITERAL\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)\s*'
    r'(?:,\s*)?//\s*"([^"]*)"')

# static const qt_meta_stringdata_ClassName_t qt_meta_stringdata_ClassName = { ... };
STRINGDATA_BLOCK_RE = re.compile(
    r'qt_meta_stringdata_(\w+)\s*=\s*\{(.*?)\n\};',
    re.S)

C_STR_LIT_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')

# static const uint qt_meta_data_ClassName[] = { ... };
META_DATA_RE = re.compile(
    r'(?:static\s+)?(?:const\s+)?uint\s+qt_meta_data_(\w+)\s*\[\s*\]\s*=\s*\{',
    re.M)

UINT_TOKEN_RE = re.compile(r'0x[0-9a-fA-F]+|\d+')


def _decode_c_string_blob(section):
    """把 qt_meta_stringdata 尾部的拼接 C 字符串字面量还原为原始字符序列（保留 \\0 分隔）。"""
    # 去掉 // 注释，避免误采注释里的引号串
    no_cmt = re.sub(r'//[^\n]*', '', section)
    parts = []
    for m in C_STR_LIT_RE.finditer(no_cmt):
        s = m.group(1)
        s = s.replace('\\0', '\x00').replace('\\n', '\n').replace('\\t', '\t')
        s = s.replace('\\"', '"').replace('\\\\', '\\')
        parts.append(s)
    return ''.join(parts)


def parse_string_pools_by_class(text):
    """按类解析 string pool：优先从 stringdata 字节偏移取完整名（防 >31 字符注释截断），
    并按类名隔离（防单文件多 Q_OBJECT 类相互覆盖 index）。"""
    pools = {}
    for bm in STRINGDATA_BLOCK_RE.finditer(text):
        cls = bm.group(1)
        body = bm.group(2)
        # Qt5 结构：{ { QT_MOC_LITERAL... }, "str0\0str1\0" }
        split_idx = body.find('},')
        lit_part = body[:split_idx] if split_idx >= 0 else body
        str_part = body[split_idx + 2:] if split_idx >= 0 else ''
        blob = _decode_c_string_blob(str_part)
        # QT_MOC_LITERAL(idx, offset, len) 的 offset 相对 blob 起始（含前导 NUL/结构偏置，
        # 按 \0 切分恰好与 idx 一一对应）
        blob_items = blob.split('\x00') if blob else []
        pool = {}
        for m in LITERAL_RE.finditer(lit_part):
            idx = int(m.group(1))
            cmt_name = m.group(4)
            if idx < len(blob_items) and (cmt_name.endswith('...') or blob_items[idx]):
                pool[idx] = blob_items[idx]
            else:
                pool[idx] = cmt_name
        pools[cls] = pool
    return pools


def parse_string_pool(text):
    """兼容旧接口：单文件汇总池。"""
    pool = {}
    for m in LITERAL_RE.finditer(text):
        pool[int(m.group(1))] = m.group(4)
    return pool


def extract_meta_data_arrays(text):
    """产出 (class_name, [uint, ...]) 列表。"""
    out = []
    for m in META_DATA_RE.finditer(text):
        cls = m.group(1)
        start = m.end()
        # 找到匹配的 } ; （数组字面量内无嵌套 {}，Qt6 偶发 QMetaType::Void 等标识符）
        end = text.find('};', start)
        if end < 0:
            continue
        body = text[start:end]
        # 只取独立数字 token；跳过注释
        body_nc = re.sub(r'//[^\n]*', '', body)
        body_nc = re.sub(r'/\*.*?\*/', '', body_nc, flags=re.S)
        nums = []
        for tok in UINT_TOKEN_RE.findall(body_nc):
            nums.append(int(tok, 0))
        if nums:
            out.append((cls, nums))
    return out


def parse_methods_from_meta(cls, nums, pool):
    """
    Qt5: header 14 uints；method 5 uints（name,argc,params,tag,flags）
    Qt6: header 可能 14+；部分版本 method 6 uints（多 revision）
    用 revision 启发式：rev>=10 可能 6 字段。
    """
    if len(nums) < 14:
        return {'signals': [], 'slots': [], 'methods': [], 'class': cls}

    revision = nums[0]
    methods_count = nums[4]
    methods_index = nums[5]
    signal_count = nums[13]

    entry_size = 6 if revision >= 10 else 5
    # 校验：若按 5 解析越界且 6 能整除则改 6
    need = methods_index + methods_count * entry_size
    if need > len(nums) and entry_size == 5:
        alt = methods_index + methods_count * 6
        if alt <= len(nums):
            entry_size = 6

    signals, slots, plain = [], [], []
    for i in range(methods_count):
        base = methods_index + i * entry_size
        if base + 4 >= len(nums):
            break
        name_idx = nums[base]
        argc = nums[base + 1]
        flags = nums[base + 4]
        name = pool.get(name_idx, f'__idx_{name_idx}')
        mtype = (flags >> 2) & 0x3
        rec = {'name': name, 'argc': argc, 'flags': flags}
        if mtype == 1:
            signals.append(rec)
        elif mtype == 2:
            slots.append(rec)
        elif mtype != 3:
            plain.append(rec)

    # signalCount 交叉校验（不强制一致，仅记录）
    return {
        'class': cls,
        'revision': revision,
        'signalCount_meta': signal_count,
        'signals': signals,
        'slots': slots,
        'methods': plain,
    }


def find_moc_files(build_dir):
    """递归找 moc_*.cpp（排除 moc_predefs）。"""
    found = []
    if not build_dir or not os.path.isdir(build_dir):
        return found
    for root, dirs, files in os.walk(build_dir):
        # 常见无用目录
        dirs[:] = [d for d in dirs if d not in {'.git', 'CMakeFiles', '.qmake.stash'}]
        for fn in files:
            if fn.startswith('moc_') and fn.endswith('.cpp') and fn != 'moc_predefs.h':
                found.append(os.path.join(root, fn))
    return sorted(found)


def load_moc_index(build_dir):
    """class → moc 解析结果。同名类多文件时合并（取并集信号/槽名）。"""
    by_class = {}
    files = find_moc_files(build_dir)
    for fp in files:
        text = read_text(fp)
        pools_by_class = parse_string_pools_by_class(text)
        fallback_pool = parse_string_pool(text)
        arrays = extract_meta_data_arrays(text)
        if not arrays:
            # 文件名回退：moc_Foo.cpp
            bn = os.path.basename(fp)
            stem = bn[4:-4] if bn.startswith('moc_') and bn.endswith('.cpp') else ''
            if not stem:
                continue
            arrays = [(stem, [])]
        for cls, nums in arrays:
            if not nums:
                continue
            pool = pools_by_class.get(cls) or fallback_pool
            parsed = parse_methods_from_meta(cls, nums, pool)
            # 只按 moc 符号名登记（namespace 编码为 ns__Class，如 md__MainWindow）；
            # 裸类名在查找时再解析，且仅在唯一对应一个 moc 类时才作为别名，
            # 避免 a::View 与 b::View 被合并成一个 View。
            if cls not in by_class:
                by_class[cls] = {
                    'class': cls,
                    'signals': list(parsed['signals']),
                    'slots': list(parsed['slots']),
                    'methods': list(parsed['methods']),
                    'moc_files': [fp],
                }
            else:
                if fp not in by_class[cls]['moc_files']:
                    by_class[cls]['moc_files'].append(fp)
                have_s = {x['name'] for x in by_class[cls]['signals']}
                have_l = {x['name'] for x in by_class[cls]['slots']}
                for s in parsed['signals']:
                    if s['name'] not in have_s:
                        by_class[cls]['signals'].append(s)
                for s in parsed['slots']:
                    if s['name'] not in have_l:
                        by_class[cls]['slots'].append(s)
    return by_class, files


def moc_candidates(by_class, cls):
    """图谱类名 → 对应的 moc 符号名列表。

    - 符号名完全一致时直接命中；
    - 否则按裸类名匹配 namespace 编码符号（ns__Class）：唯一命中才作为别名；
    - 多个 namespace 下同名类（a__View / b__View）时返回全部候选，由调用方逐个比对，
      绝不把它们的信号/槽合并。
    """
    if cls in by_class:
        return [cls]
    return sorted(k for k in by_class if '__' in k and k.split('__')[-1] == cls)


def _norm_names(decls):
    """扫描器 funcDecl 列表 → name 集合。"""
    return {d.get('name') for d in decls or [] if d.get('name')}


def compare_class(cls, scanned_signals, scanned_slots, moc_entry):
    """
    返回 issues 列表。键用方法名（跨源签名格式不一致时 name 更稳）。
    约定：扫描清单 ⊆ moc 清单 → 扫描漏收；moc ⊄ 扫描 → 扫描漏声明或多行漏收。
    """
    issues = []
    sig_scan = _norm_names(scanned_signals)
    slot_scan = _norm_names(scanned_slots)
    sig_moc = {x['name'] for x in moc_entry.get('signals', [])}
    slot_moc = {x['name'] for x in moc_entry.get('slots', [])}

    # 扫描有、moc 无（信号）：可能解析过度（把非 signal 收进 signal 区）
    for n in sorted(sig_scan - sig_moc):
        issues.append({
            'kind': 'scan_only_signal', 'class': cls, 'name': n,
            'detail': '扫描器有该 signal，moc 无（疑解析过度或 moc 过期）',
        })
    # moc 有、扫描无（信号）：多行声明/宏拼接漏收
    for n in sorted(sig_moc - sig_scan):
        issues.append({
            'kind': 'moc_only_signal', 'class': cls, 'name': n,
            'detail': 'moc 有该 signal，扫描器漏收（多行声明/宏？）',
        })
    for n in sorted(slot_scan - slot_moc):
        issues.append({
            'kind': 'scan_only_slot', 'class': cls, 'name': n,
            'detail': '扫描器有该 slot，moc 无（疑解析过度或 moc 过期）',
        })
    for n in sorted(slot_moc - slot_scan):
        issues.append({
            'kind': 'moc_only_slot', 'class': cls, 'name': n,
            'detail': 'moc 有该 slot，扫描器漏收（多行声明/宏？）',
        })
    return issues


def _moc_matches_any_graph_class(by_class, details, qobject, classes):
    """moc 解析结果是否能对上图谱里的任意类。

    `--class` 过滤到没有对应 moc 的类（未构建的 TU / 非 Q_OBJECT）时 checked 也为 0，
    但只要 moc 本身可解析且能对上图谱中的某个类，就不应报 moc_zero_matched；
    反之 moc 文件存在却解析不出任何能对上的类（如 Qt6 moc 的 mangled 符号名）仍要报。
    """
    if not classes:
        return False
    names = set(details.keys()) | set(qobject)
    return any(moc_candidates(by_class, n) for n in names)


def verify_against_graph(graph, build_dir, classes=None):
    """
    graph: signal_graph.json dict
    build_dir: 含 moc_*.cpp 的目录
    classes: 可选，只校验这些类
    返回 dict: {ok, moc_files, checked, issues, skipped}
    """
    by_class, files = load_moc_index(build_dir)
    if not files:
        return {
            'ok': True, 'skipped': True,
            'reason': f'no moc_*.cpp under {build_dir}',
            'moc_files': [], 'checked': 0, 'issues': [],
        }

    details = graph.get('class_details') or {}
    qobject = {
        c['name'] for c in (graph.get('nodes') or {}).get('classes', [])
        if c.get('qobject')
    }
    target = set(classes) if classes else set(details.keys()) & qobject

    issues = []
    checked = 0
    for cls in sorted(target):
        cands = moc_candidates(by_class, cls)
        if not cands:
            # 有源码类但 build 里无对应 moc：可能未构建该 TU，跳过不报警
            continue
        checked += 1
        det = details.get(cls) or {}
        if len(cands) == 1:
            issues.extend(compare_class(
                cls, det.get('signals'), det.get('slots'), by_class[cands[0]]))
            continue
        # 跨 namespace 同名类：图谱只记裸类名，无法区分是哪一个；
        # 只要与任一候选完全一致即视为对上，否则报告歧义而不合并候选。
        per_cand = [
            compare_class(cls, det.get('signals'), det.get('slots'), by_class[k])
            for k in cands
        ]
        if not any(not diff for diff in per_cand):
            issues.append({
                'kind': 'moc_ambiguous_class', 'class': cls, 'name': '*',
                'detail': 'moc 中有多个同名类（' + ', '.join(cands)
                          + '），扫描清单与其中任何一个都不一致',
            })

    if files and checked == 0 and not _moc_matches_any_graph_class(
            by_class, details, qobject, classes):
        issues.append({
            'kind': 'moc_zero_matched', 'class': '*', 'name': '*',
            'detail': f'发现 {len(files)} 个 moc 文件但 0 个类命中（检查命名空间/Q_OBJECT 解析，防假绿灯）',
        })

    return {
        'ok': len(issues) == 0,
        'skipped': False,
        'moc_files': files,
        'moc_classes': sorted(by_class.keys()),
        'checked': checked,
        'issues': issues,
    }


def print_report(result):
    if result.get('skipped'):
        print(f'[verify-moc] skip: {result.get("reason")}')
        return
    print(f'[verify-moc] moc_files={len(result["moc_files"])} '
          f'classes_in_moc={len(result.get("moc_classes") or [])} '
          f'checked={result["checked"]} issues={len(result["issues"])}')
    by_kind = defaultdict(list)
    for it in result['issues']:
        by_kind[it['kind']].append(it)
    for kind in sorted(by_kind):
        items = by_kind[kind]
        print(f'  [{kind}] x{len(items)}')
        for it in items[:20]:
            print(f'    - {it["class"]}::{it["name"]}  {it["detail"]}')
        if len(items) > 20:
            print(f'    ... 另有 {len(items) - 20} 条')
    if result['ok']:
        print('[verify-moc] PASS（扫描清单与 moc 对账一致）')
    else:
        print('[verify-moc] FAIL（存在差集，见上；事实源仍以源码扫描为准）')


def main():
    ap = argparse.ArgumentParser(description='moc 产物对账扫描器信号/槽清单')
    ap.add_argument('--repo', default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument('--build', default=None, help='含 moc_*.cpp 的构建目录')
    ap.add_argument('--graph', default=None, help='signal_graph.json 路径（默认 <repo>/code_wiki/...）')
    ap.add_argument('--class', dest='only', default='', help='只校验指定类，逗号分隔')
    ns = ap.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')

    import json
    graph_path = ns.graph or os.path.join(ns.repo, 'code_wiki', 'signal_graph.json')
    if not os.path.exists(graph_path):
        print(f'[verify-moc] graph 不存在: {graph_path}（请先 scan）', file=sys.stderr)
        sys.exit(2)
    if not ns.build:
        print('[verify-moc] 需要 --build <dir>', file=sys.stderr)
        sys.exit(2)

    with open(graph_path, encoding='utf-8') as f:
        graph = json.load(f)
    only = [c.strip() for c in ns.only.split(',') if c.strip()] or None
    result = verify_against_graph(graph, ns.build, classes=only)
    print_report(result)
    sys.exit(0 if result['ok'] or result.get('skipped') else 1)


if __name__ == '__main__':
    main()

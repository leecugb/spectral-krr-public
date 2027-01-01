# -*- coding: utf-8 -*-
"""CLI: python -m spectral_analyst <command>
  explain <波长µm>        单带解释（机理/候选/标定/置信度）
  bands --mineral <名>    矿物已知诊断带清单（从专家条目检索）
  analyze <谱文件>        全谱自动解释报告（markdown）
  info                    知识库概况
"""
import argparse
import sys

from .kb import BandKB
from .explain import explain_band
from .analyze import load_spectrum, analyze_spectrum, format_report


def cmd_info(kb, args=None):
    m = kb.data['meta']
    print(f"band_kb v{m['version']}  范围: {m['scope']}")
    print(f"机制规则 {len(kb.mechanisms)} 条 / 专家带位条目 {len(kb.entries)} 条 / "
          f"化学条目 {len(kb.chemistry)} 个 / 标定模型 {len(kb.calibrations)} 个 / "
          f"质量规则 {len(kb.quality)} 条")


def cmd_explain(kb, args):
    wl = float(args.wavelength)
    r = explain_band(wl, kb=kb)
    print(f"== 带位 {r['wavelength']} µm ==")
    if r['mechanism']:
        for m in r['mechanism']:
            print(f"机理: {m['mechanism']}  [{m['id']}]")
            if m['mineral_families']:
                print(f"  矿物族: {'、'.join(m['mineral_families'])}")
            print(f"  注: {m['notes']}")
    else:
        print("机理: 未命中规则（0.3–2.5 µm 规则外）")
    for c in r['calibrations']:
        print(f"⚖️ 定版标定: {c['model']}  ({c['stats']})")
        print(f"   适用: {c['validity']}")
    print(f"置信度: {r['confidence']['score']}/100  {'; '.join(r['confidence']['parts'])}")
    print(f"候选条目 ({len(r['candidates'])}):")
    for c in r['candidates'][:10]:
        chem = ' [有化学]' if c.get('chemistry') else ''
        print(f"  Δ{c['distance_nm']:>5}nm  {c['entry']}  ({c['group']}){chem}")
        print(f"         {c['quote'][:90]}")
    for w_ in r['warnings']:
        print(f"⚠️ {w_}")


def cmd_bands(kb, args):
    key = args.mineral.lower()
    rows = []
    for e in kb.entries:
        if key in e['entry'].lower() or key in e['group'].lower():
            rows.append(e)
    if not rows:
        print(f"未找到 '{args.mineral}' 的带位条目")
        return
    rows.sort(key=lambda e: e['wavelength'])
    print(f"== {args.mineral} 相关带位（{len(rows)} 条）==")
    for e in rows:
        print(f"  {e['wavelength']} µm  {e['entry']}: {e['quote'][:80]}")


def cmd_analyze(kb, args):
    wl, refl = load_spectrum(args.file)
    rep = analyze_spectrum(wl, refl, kb=kb)
    print(format_report(rep, path=args.file))


def main(argv=None):
    ap = argparse.ArgumentParser(prog='spectral_analyst',
                                 description='知识增强光谱分析（VNIR-SWIR 0.3-2.5 µm）')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('info', help='知识库概况')
    p = sub.add_parser('explain', help='单带解释')
    p.add_argument('wavelength')
    p = sub.add_parser('bands', help='矿物带位清单')
    p.add_argument('--mineral', required=True)
    p = sub.add_parser('analyze', help='全谱解释')
    p.add_argument('file')
    args = ap.parse_args(argv)
    kb = BandKB()
    {'info': cmd_info, 'explain': cmd_explain,
     'bands': cmd_bands, 'analyze': cmd_analyze}[args.cmd](kb, args)


if __name__ == '__main__':
    main()

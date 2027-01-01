"""Command-line interface: python -m ecospeclib <cmd> ...

  info                              library summary
  search <keyword> [--with-chemistry] [--grain G] [--wrange R]
  group <name> [--grain G] [--wrange R]   mineral-group expansion search
  band <sample> <grain> [--window L H] [--valid L H] [--cr]
"""
from __future__ import annotations

import argparse

from .core import EcoLibrary


def main() -> None:
    ap = argparse.ArgumentParser(prog='ecospeclib')
    sub = ap.add_subparsers(dest='cmd', required=True)

    sub.add_parser('info')

    sp = sub.add_parser('search')
    sp.add_argument('keyword')
    sp.add_argument('--with-chemistry', action='store_true')
    sp.add_argument('--grain')
    sp.add_argument('--wrange')

    gp = sub.add_parser('group')
    gp.add_argument('group')
    gp.add_argument('--grain')
    gp.add_argument('--wrange')

    bp = sub.add_parser('band')
    bp.add_argument('sample')
    bp.add_argument('grain')
    bp.add_argument('--window', nargs=2, type=float, default=[8.0, 12.0])
    bp.add_argument('--valid', nargs=2, type=float, default=[9.0, 11.5])
    bp.add_argument('--cr', action='store_true')

    args = ap.parse_args()
    lib = EcoLibrary()

    if args.cmd == 'info':
        total = 0
        for cat, n in sorted(lib.summary().items()):
            print(f'{cat:30s} {n:6d}')
            total += n
        print(f'{"TOTAL":30s} {total:6d}')
        print(f'root: {lib.root}')

    elif args.cmd == 'search':
        recs = lib.search(args.keyword, grain=args.grain, wrange=args.wrange)
        for r in recs:
            line = (f'{r.sample_no:16s} {r.category:9s} {r.grain:7s} '
                    f'{r.wrange:6s} {r.owner:5s} {r.name[:48]}')
            if args.with_chemistry:
                chem = lib.chemistry(r)
                line += '  | ' + (' '.join(f'{k}={v}' for k, v in
                                          sorted(chem.items())) if chem else '--')
            print(line)
        lib.save()
        print(f'{len(recs)} records')

    elif args.cmd == 'group':
        recs = lib.search(group=args.group, grain=args.grain, wrange=args.wrange)
        for r in recs:
            print(f'{r.sample_no:16s} {r.category:9s} {r.grain:7s} '
                  f'{r.wrange:6s} {r.owner:5s} {r.name[:48]}')
        print(f'{len(recs)} records')

    elif args.cmd == 'band':
        rec = lib.get(args.sample, grain=args.grain)
        if rec is None:
            raise SystemExit(f'no record: sample={args.sample} grain={args.grain}')
        spec = lib.load(rec)
        f = spec.absorption_feature(*args.window, valid=tuple(args.valid),
                                    continuum=args.cr)
        print(f'{rec.name} [{rec.grain}/{rec.wrange}]')
        print(f'center = {f.center * 1:.4f} um ({f.center:.4f})')
        print(f'discrete = {f.discrete:.4f} um, correction = {f.correction * 1000:.2f} nm')
        print(f'reliable = {f.reliable} (vertex={f.vertex_used}, '
              f'edge_pinned={f.edge_pinned}, sampling={f.sampling * 1000:.1f} nm)')
        if f.depth is not None:
            print(f'depth = {f.depth:.3f}')


if __name__ == '__main__':
    main()

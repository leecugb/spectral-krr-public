"""CLI: python -m relablib info | search <text> | band <spec_id> ..."""
from __future__ import annotations

import argparse
import sys

from .core import RelabLibrary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='relablib')
    sub = ap.add_subparsers(dest='cmd', required=True)

    sub.add_parser('info', help='library overview')

    sp = sub.add_parser('search', help='substring search over all metadata')
    sp.add_argument('text')
    sp.add_argument('--mineral', action='store_true',
                    help='restrict to material_type=Mineral')
    sp.add_argument('--geometry', default='', help='Bidirectional | Biconical')
    sp.add_argument('--subdir', default='', help='bdr2 | bdr3 | ftir1 | ftir2')
    sp.add_argument('--group', default='',
                    help="category label: 'mica', 'basalt', 'meteorite-cm', ...")
    sp.add_argument('--with-chemistry', action='store_true')

    gp = sub.add_parser('group', help='expand a group / reverse-lookup a name')
    gp.add_argument('name', help="group ('chlorite') or species ('muscovite')")

    bp = sub.add_parser('band', help='absorption band of one spectrum')
    bp.add_argument('spec_id')
    bp.add_argument('--window', nargs=2, type=float, required=True,
                    metavar=('LO', 'HI'), help='truncation window (µm)')
    bp.add_argument('--valid', nargs=2, type=float, default=(),
                    metavar=('LO', 'HI'), help='valid band-ownership range (µm)')
    bp.add_argument('--cr', action='store_true', help='continuum removal')

    args = ap.parse_args(argv)
    lib = RelabLibrary()

    if args.cmd == 'info':
        from collections import Counter
        c_sub = Counter(r.subdir for r in lib)
        c_mat = Counter(r.material_type for r in lib)
        print(f'root   : {lib.root}')
        print(f'TOTAL  : {len(lib)}')
        for k, v in sorted(c_sub.items()):
            print(f'  {k:8s} {v}')
        print('material types:', dict(c_mat.most_common(8)))
        return 0

    if args.cmd == 'search':
        recs = lib.search(args.text, mineral=args.mineral,
                          geometry=args.geometry, subdir=args.subdir,
                          group=args.group)
        shown = 0
        for r in recs:
            if args.with_chemistry and lib.chemistry(r) is None:
                continue
            print(f'{r.spec_id:16s} {r.subdir:6s} {r.material_type:8s} '
                  f'{r.mineral_subtype or r.rock_type:20s} {r.name[:50]}')
            shown += 1
            if shown >= 50:
                print(f'... ({len(recs)} total, truncated)')
                break
        else:
            print(f'({len(recs)} match(es))')
        return 0

    if args.cmd == 'group':
        from .groups import expand, group_of
        members = expand(args.name)
        if members:
            recs = lib.search(group=args.name)
            print(f'{args.name}: {len(members)} member keywords, '
                  f'{len(recs)} spectra in library')
            print('  ' + ' '.join(members))
            return 0
        groups = group_of(args.name)
        if groups:
            print(f'{args.name} ∈ {groups}')
            return 0
        print(f"unknown group/species: {args.name}")
        return 1

    if args.cmd == 'band':
        rec = lib.get(args.spec_id)
        spec = lib.load(rec)
        f = spec.absorption_feature(*args.window,
                                    valid=tuple(args.valid) if args.valid else (),
                                    continuum=args.cr)
        print(f'{rec.spec_id}  {rec.name}')
        print(f'center={f.center:.4f} µm  discrete={f.discrete:.4f}  '
              f'correction={f.correction:+.4f}  depth={f.depth:.3f}  '
              f'reliable={f.reliable}  edge_pinned={f.edge_pinned}')
        return 0
    return 1


if __name__ == '__main__':
    sys.exit(main())

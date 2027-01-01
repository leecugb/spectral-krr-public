# -*- coding: utf-8 -*-
"""CLI for usgs_splib — usable immediately after install, no scripts needed.

    python -m usgs_splib info
    python -m usgs_splib search muscovite [--sensor NIC4] [--with-chemistry]
    python -m usgs_splib band GDS113 NIC4 [--window 2.10 2.30] [--valid 2.19 2.23] [--cr]
"""
from __future__ import annotations

import argparse
import sys

from .core import USGSLibrary


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog='usgs_splib',
                                description='USGS splib07 reader CLI')
    p.add_argument('--lib', default=None,
                   help='library path (default: $USGS_SPLIB or built-in)')
    sub = p.add_subparsers(dest='cmd', required=True)

    sub.add_parser('info', help='library summary')

    ps = sub.add_parser('search', help='search records by name keyword')
    ps.add_argument('name', nargs='?', default=None)
    ps.add_argument('--sensor', default=None)
    ps.add_argument('--group', default=None,
                    help='mineral group, archive-native (e.g. Mica, Chlorite)')
    ps.add_argument('--with-chemistry', action='store_true',
                    help='only samples with XRF chemistry')
    ps.add_argument('--exclude', nargs='*', default=[])

    sub.add_parser('groups', help='list distinct mineral groups')

    pb = sub.add_parser('band', help='absorption band centre for one sample')
    pb.add_argument('name', help='e.g. GDS113')
    pb.add_argument('sensor', help='e.g. NIC4 / BECK / ASDNG')
    pb.add_argument('--window', nargs=2, type=float, default=[2.10, 2.30],
                    metavar=('LO', 'HI'))
    pb.add_argument('--valid', nargs=2, type=float, default=[2.19, 2.23],
                    metavar=('VLO', 'VHI'))
    pb.add_argument('--cr', action='store_true',
                    help='continuum-removed mode')

    args = p.parse_args(argv)
    lib = USGSLibrary(args.lib) if args.lib else USGSLibrary()

    if args.cmd == 'info':
        from collections import Counter
        print(f'library : {lib.path}')
        print(f'records : {len(lib.records)}')
        print(f'sensors : {dict(Counter(r.sensor for r in lib.records))}')
        print(f'wavelength tables: {sorted(lib.sensor_wavelengths)}')
        return 0

    if args.cmd == 'groups':
        from collections import Counter
        cnt = Counter(r.group for r in lib.records if r.group)
        for g, n in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0])):
            print(f'{g:<28} {n}')
        print(f'{len(cnt)} groups')
        return 0

    if args.cmd == 'search':
        recs = lib.search(name=args.name, sensor=args.sensor, group=args.group,
                          exclude=args.exclude or None)
        if args.with_chemistry:
            recs = [r for r in recs
                    if lib.metadata.composition(r.meta_filename, 'Al2O3')
                    is not None]
        for r in sorted(recs, key=lambda r: (r.name, r.sensor)):
            al = lib.metadata.composition(r.meta_filename, 'Al2O3')
            print(f'{r.name:<36} {r.sensor:<6} {r.quality:<4} {r.mtype:<5} '
                  f'{r.group:<22} Al2O3={al if al is not None else "—"}')
        print(f'{len(recs)} records')
        return 0

    if args.cmd == 'band':
        rec = lib.get(args.name, args.sensor, exact=True) \
            or lib.get(args.name, args.sensor)
        if rec is None:
            print(f'no record: {args.name} / {args.sensor}', file=sys.stderr)
            return 1
        f = lib.load(rec).absorption_feature(
            args.window[0], args.window[1],
            valid=(args.valid[0], args.valid[1]), continuum=args.cr)
        mode = 'CR' if args.cr else 'raw'
        print(f'{rec.name} [{rec.sensor}] ({mode}, '
              f'w={tuple(args.window)}, v={tuple(args.valid)})')
        print(f'  center    = {f.center*1000:.1f} nm')
        print(f'  discrete  = {f.discrete*1000:.1f} nm')
        print(f'  correction= {f.correction*1000:+.2f} nm')
        print(f'  depth     = {f.depth:.3f}')
        print(f'  reliable  = {f.reliable}'
              + ('' if f.reliable else
                 f'  (edge_pinned={f.edge_pinned}, vertex_used={f.vertex_used})'))
        return 0
    return 1


if __name__ == '__main__':
    sys.exit(main())

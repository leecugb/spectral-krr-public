"""Mineral-group taxonomy, baked into the package (no external files).

Source: RRUFF group table (legacy ``E:\\rruff_group`` pickle, 2021),
converted to ``groups.json`` shipped next to this module. Keys are
normalised to lowercase; every group keyword is also its own member so
that expansion never loses the plain keyword behaviour.

A hand-curated ``OVERLAY`` fills RRUFF gaps found during ECOSTRESS
retrieval (e.g. RRUFF 'chlorite' lists only 4 members — daphnite,
ripidolite, amesite etc. were missing).
"""
from __future__ import annotations

import json
from pathlib import Path

_DATA = Path(__file__).with_name('groups.json')

# Gap-filling overlay (lowercase). Merged into the RRUFF table at load.
OVERLAY: dict[str, list[str]] = {
    'chlorite': ['daphnite', 'ripidolite', 'pennine', 'penninite',
                 'thuringite', 'sudoite', 'amesite', 'nimite',
                 'diabantite', 'brunsvigite', 'sheridanite', 'prochlorite'],
}


def _load() -> dict[str, list[str]]:
    raw = json.loads(_DATA.read_text(encoding='utf-8'))
    groups: dict[str, set[str]] = {}
    for key, members in raw.items():
        k = key.strip().lower()
        groups.setdefault(k, set()).update(m.strip().lower() for m in members)
    for k, extra in OVERLAY.items():
        groups.setdefault(k, set()).update(extra)
    for k in groups:
        groups[k].add(k)          # the group keyword itself always matches
    return {k: sorted(v) for k, v in groups.items()}


GROUPS: dict[str, list[str]] = _load()


def expand(group: str) -> list[str] | None:
    """Member keywords of a mineral group, or None for unknown groups."""
    return GROUPS.get(group.strip().lower())


def group_of(name: str) -> list[str]:
    """Reverse lookup: which groups contain a member appearing in `name`."""
    n = name.strip().lower()
    return sorted(k for k, members in GROUPS.items()
                  if any(m in n for m in members))

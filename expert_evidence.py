"""Evidence scope shared by known-card synthesis and checked-reference queries."""
import re

import chalcedony_opal as CO
import illite_fe_rich as IFR
import jarosite_defect as JD

# Exact specialist identities, never transferred by mineral name alone.
SPECIALIST_PARENTS = {
    (IFR.ENTRY, IFR.SHOULDER_UID): (IFR.PARENT_UID, IFR.RULE_ID),
    (CO.ENTRY, CO.FEATURE_UID): (CO.PARENT_UID, CO.RULE_ID),
    (JD.ENTRY, JD.FEATURE_UID): (JD.PARENT_UID, JD.RULE_ID),
}
UNASSIGNED = re.compile(
    r"\b(?:unassigned|unattributed)\s+(?:absorption|band|feature|peak|shoulder)\b"
    r"|\b(?:absorption|band|feature|peak|shoulder)\s+(?:is\s+)?(?:unassigned|not assigned)\b"
    r"|未归属|归属未定", re.I,
)


def scope(feature):
    """Preserve explicit alternatives and row-local disclaimers without parsing unrelated sentences."""
    labels = list(dict.fromkeys(str(a).strip() for a in feature.get("attributions") or [] if str(a).strip()))
    modes = list(feature.get("attribution_modes") or [])
    text = str(feature.get("semantic") or "").split("[attribution:", 1)[0]
    if UNASSIGNED.search(text):
        kind = "explicitly_unassigned"
    elif any(str(m).strip().lower() in {"or", "或"} for m in modes):
        kind = "alternative_sources"
    elif modes and any(str(m).strip().lower() not in {"and", "且"} for m in modes):
        kind = "unresolved_connector"
    elif not labels:
        kind = "no_direct_attribution"
    elif len(labels) > 1:
        kind = "shared_observation"
    else:
        kind = "single_source_candidate"
    return {
        "kind": kind, "labels": labels, "connectors": modes,
        "source_support_allowed": kind not in {"explicitly_unassigned", "alternative_sources", "unresolved_connector"},
        "coexistence_proven": False,
    }


def structure_parent(sample, feature):
    parent, _ = SPECIALIST_PARENTS.get((sample["entry"], feature["uid"]), (None, None))
    return parent


def model_coverage(model, members, features):
    """List represented roles separately from evidence of the proposed mechanism."""
    if not model:
        return None
    roles = model.get("diagnostic_combination") or []
    by_role = {role: [] for role in roles}
    for member in members:
        if not member["attribution_scope"]["source_support_allowed"]:
            continue
        uid = member["uid"]
        for role in roles:
            if uid == role or role in (features[uid].get("sentence_ids") or []):
                by_role[role].append(uid)
    return {
        "model_id": model["model_id"],
        "represented_by_uid": {r: sorted(uids) for r, uids in by_role.items() if uids},
        "missing_on_this_record": [r for r, uids in by_role.items() if not uids],
        "role_coverage_complete": bool(roles) and all(by_role.values()),
        "mechanism_proven": False,
    }

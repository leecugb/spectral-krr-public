#!/usr/bin/env python3
"""Structured attribution and dual-axis origin validation for user-created features."""
import html
import re

from apply_dual_origin_axes import origin_badge
from normalize_feature_semantic_tables import split_attribution

TAXONOMY_FIELDS = ("attributions", "attribution_modes", "origin_classes", "clark_origin_classes")
TOKEN_FORBIDDEN = re.compile(r"[\[\]|<>\"&\r\n]")


def _string_list(value, field):
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError(f"{field} must be a list of strings")
    output = []
    for item in value:
        token = item.strip()
        if not token or len(token) > 100 or TOKEN_FORBIDDEN.search(token):
            raise ValueError(f"invalid {field} token")
        if token.casefold() == "complex" and field in {"origin_classes", "clark_origin_classes"}:
            raise ValueError("complex is band morphology, not an origin class")
        if token in output:
            raise ValueError(f"duplicate {field} token: {token}")
        output.append(token)
    return output


def validate_taxonomy(attributions, attribution_modes, origin_classes, clark_origin_classes):
    attributions = _string_list(attributions, "attributions")
    origin_classes = _string_list(origin_classes, "origin_classes")
    clark_origin_classes = _string_list(clark_origin_classes, "clark_origin_classes")
    if not isinstance(attribution_modes, list) or any(not isinstance(item, str) for item in attribution_modes):
        raise ValueError("attribution_modes must be a list of strings")
    if attributions:
        if len(attribution_modes) != 1 or attribution_modes[0] not in {"and", "or"}:
            raise ValueError("attributed features require one and/or attribution mode")
    elif attribution_modes:
        raise ValueError("attribution_modes must be empty without attributions")
    return {
        "attributions": attributions,
        "attribution_modes": list(attribution_modes),
        "origin_classes": origin_classes,
        "clark_origin_classes": clark_origin_classes,
    }


def taxonomy_from_feature(feature):
    clark = feature.get("clark_origin_classes")
    if clark is None:
        clark = feature.get("origin_classes") or []
    return validate_taxonomy(
        feature.get("attributions") or [],
        feature.get("attribution_modes") or (["and"] if feature.get("attributions") else []),
        feature.get("origin_classes") or [],
        clark,
    )


def with_attribution(semantic, attributions):
    narrative, _ = split_attribution(semantic)
    narrative = narrative.strip()
    if not narrative:
        raise ValueError("expert semantic narrative is required")
    return narrative + (" [attribution: " + "|".join(attributions) + "]" if attributions else "")


def taxonomy_badges(feature):
    attributions = feature.get("attributions") or []
    modes = feature.get("attribution_modes") or []
    badges = []
    if attributions and modes == ["or"] and len(attributions) > 1:
        label = "|".join(attributions)
        badges.append('<span class="badge" style="background:#e0f2e6" title="专家矿物/物相归属（析取：或）">→' + html.escape(label) + "</span>")
    else:
        for value in attributions:
            badges.append('<span class="badge" style="background:#e0f2e6" title="专家矿物/物相归属">→' + html.escape(value) + "</span>")
    clark = feature.get("clark_origin_classes")
    if clark is None:
        clark = feature.get("origin_classes") or []
    origin = origin_badge(feature.get("origin_classes") or [], clark)
    shape = ' <span class="badge" style="background:#fdf6e3" title="谱带形态（非独立成因）" data-shape="complex">形态:复合带</span>' if "complex" in (feature.get("shape_notes") or []) else ""
    return " ".join(badges) + (" " if badges and origin else "") + origin + shape

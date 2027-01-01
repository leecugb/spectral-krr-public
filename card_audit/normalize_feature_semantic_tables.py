#!/usr/bin/env python3
"""Normalize feature–semantic tables for safe, field-level user editing.

The migration is additive and idempotent. It preserves every visible cell text,
UID, badge, and runtime data block while separating editable prose from read-only
attribution suffixes and badges.
"""
import argparse
import hashlib
import html
import json
import re
from html.parser import HTMLParser
from pathlib import Path

FIELD_NAMES = (
    "wavelength", "feature_type", "role", "sentence_ids",
    "semantic", "computed_semantic", "geometry", "status_risks",
)

EDITOR_CSS = """
#feature-semantic-table .semantic-text[contenteditable],#feature-semantic-table .computed-text[contenteditable]{display:inline-block;min-width:2em;min-height:1.2em;vertical-align:baseline;white-space:pre-wrap;border-bottom:1px dashed #aab;outline:none;cursor:text}
#feature-semantic-table .semantic-text[contenteditable]:focus,#feature-semantic-table .computed-text[contenteditable]:focus{background:#fff8e1;border-bottom-color:#2a78d6;box-shadow:0 0 0 2px #dbeafe}
#feature-semantic-table .semantic-text[contenteditable]:empty:before,#feature-semantic-table .computed-text[contenteditable]:empty:before{content:'单击编辑';color:#999;pointer-events:none}
#feature-semantic-table .semantic-attribution,#feature-semantic-table .semantic-badges{cursor:default}
#feature-semantic-table .feature-edit-dirty{background:#fff3cd}
#reset_feature_edits{margin-left:6px}
""".strip()

ATTRIBUTION_RE = re.compile(r"(\s*\[attribution: [^\]]*\]\s*)$")
ROW_RE = re.compile(r'<tr data-fk="[^"]+"[^>]*>.*?</tr>', re.S)
CELL_RE = re.compile(r"<td(?:\s[^>]*)?>(.*?)</td>", re.S)
RUNTIME_RE = re.compile(r"var (?:SPECTRA|HANDLES|BOUNDS) = .*?;", re.S)


def split_attribution(text):
    match = ATTRIBUTION_RE.search(text)
    if not match:
        return text, ""
    return text[:match.start()], match.group(1)


class VisibleCardParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self._row = None
        self._cell = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "tr" and attrs.get("data-fk"):
            self._row = {"uid": attrs["data-fk"], "cells": [], "spans": []}
        elif tag == "td" and self._row is not None:
            self._cell = []
        elif tag == "span" and self._row is not None:
            watched = {key: value for key, value in attrs.items()
                       if key in {"class", "title", "data-s", "data-origin", "data-clark-origin", "data-shape", "data-caution"}}
            if watched:
                self._row["spans"].append(watched)

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag == "td" and self._cell is not None:
            self._row["cells"].append("".join(self._cell))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None
            self._cell = None


def visible_rows(text):
    parser = VisibleCardParser()
    parser.feed(text)
    parser.close()
    return parser.rows


def _plain_fragment(value):
    return html.unescape(re.sub(r"<[^>]+>", "", value))


def normalize_row(row):
    if 'data-field="semantic"' in row:
        return row
    matches = list(CELL_RE.finditer(row))
    if len(matches) != 8:
        raise ValueError(f"expected 8 cells, found {len(matches)}")
    pieces = []
    cursor = 0
    for index, match in enumerate(matches):
        pieces.append(row[cursor:match.start()])
        content = match.group(1)
        field = FIELD_NAMES[index]
        opening = row[match.start():match.start() + row[match.start():].find(">") + 1]
        if opening == "<td>":
            opening = f'<td data-field="{field}">'
        else:
            opening = opening[:-1] + f' data-field="{field}">'
        if index == 4:
            badge_match = re.search(r"<span\b", content)
            badge_start = badge_match.start() if badge_match else -1
            prose_html = content if badge_start < 0 else content[:badge_start]
            badges_html = "" if badge_start < 0 else content[badge_start:]
            prose = _plain_fragment(prose_html)
            narrative, suffix = split_attribution(prose)
            content = (
                '<span class="semantic-text" contenteditable="plaintext-only" spellcheck="false">'
                + html.escape(narrative)
                + '</span>'
                + ('<span class="semantic-attribution">' + html.escape(suffix) + "</span>" if suffix else "")
                + ('<span class="semantic-badges">' + badges_html + "</span>" if badges_html else "")
            )
        elif index == 5:
            computed = _plain_fragment(content)
            content = (
                '<span class="computed-text" contenteditable="plaintext-only" spellcheck="false">'
                + html.escape(computed)
                + "</span>"
            )
        pieces.append(opening + content + "</td>")
        cursor = match.end()
    pieces.append(row[cursor:])
    return "".join(pieces)


def normalize_card_html(text):
    if 'id="feature-semantic-table"' not in text:
        text = text.replace(
            "<h3>特征–语义解析表</h3>\n<table>",
            '<h3>特征–语义解析表</h3>\n<table id="feature-semantic-table">',
            1,
        )
        text = text.replace(
            "<h3>特征–语义解析表</h3><table>",
            '<h3>特征–语义解析表</h3><table id="feature-semantic-table">',
            1,
        )
    if ".semantic-text[contenteditable]" not in text:
        text = text.replace("</style>", EDITOR_CSS + "\n</style>", 1)
    return ROW_RE.sub(lambda match: normalize_row(match.group(0)), text)


def assert_migration_invariants(before, after):
    before_rows = visible_rows(before)
    after_rows = visible_rows(after)
    if before_rows != after_rows:
        raise ValueError("visible feature-table content changed during normalization")
    if RUNTIME_RE.findall(before) != RUNTIME_RE.findall(after):
        raise ValueError("runtime SPECTRA/HANDLES/BOUNDS changed during normalization")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cards", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    card_paths = sorted(path for path in args.cards.glob("[0-9][0-9][0-9]_*.html"))
    if len(card_paths) != 415:
        raise ValueError(f"expected 415 cards, found {len(card_paths)}")
    report = {"mode": "applied" if args.apply else "dry-run", "cards": len(card_paths), "changed": 0, "files": []}
    for path in card_paths:
        original = path.read_text(encoding="utf-8")
        normalized = normalize_card_html(original)
        assert_migration_invariants(original, normalized)
        if normalize_card_html(normalized) != normalized:
            raise ValueError(f"normalization is not idempotent: {path.name}")
        if normalized == original:
            continue
        report["changed"] += 1
        report["files"].append({
            "file": path.name,
            "before_sha256": hashlib.sha256(original.encode("utf-8")).hexdigest(),
            "after_sha256": hashlib.sha256(normalized.encode("utf-8")).hexdigest(),
        })
        if args.apply:
            path.write_text(normalized, encoding="utf-8", newline="")
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "files"}, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Embed each feature's measured spectral-fingerprint JSON in its table row."""
import argparse
import hashlib
import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from normalize_feature_semantic_tables import CELL_RE, RUNTIME_RE

FINGERPRINT_CSS = """
.fingerprint-details{margin-top:3px;font-size:10px}.fingerprint-details summary{cursor:pointer;color:#2a78d6;user-select:none}.fingerprint-json{max-height:220px;overflow:auto;white-space:pre-wrap;word-break:break-all;font-size:10px;line-height:1.35;background:#f7f7f5;padding:4px;border:1px solid #ddd}.fingerprint-details[data-modified="true"] summary{color:#b26a00}
""".strip()


def ensure_fingerprint_css(text):
    if ".fingerprint-details{" not in text:
        text = text.replace("</style>", FINGERPRINT_CSS + "\n</style>", 1)
    return text


def details_html(feature):
    fingerprint = feature["spectral_fingerprint"]
    points = sum(part["point_count"] for part in fingerprint["parts"])
    if fingerprint["status"] == "recorded":
        summary = f"指纹 JSON（{points} 点）"
    else:
        summary = "指纹不可用（" + fingerprint["reason"] + "）"
    payload = html.escape(json.dumps(fingerprint, ensure_ascii=False, separators=(",", ":")), quote=False)
    uid = feature["uid"]
    return (f'<details class="fingerprint-details" data-uid="{uid}"><summary>{summary}</summary>'
            f'<pre class="fingerprint-json" data-uid="{uid}">{payload}</pre></details>')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    root = args.root
    library = json.loads((root / "sample_parse_library.json").read_text(encoding="utf-8"))
    samples = {s["entry"]: s for s in library["samples"]}
    cards_dir = root / "sample_parse_cards_20261022" / "sample_parse_cards"
    report = {"mode": "applied" if args.apply else "dry-run", "cards": 0, "changed": 0, "rows": 0, "bytes_added": 0, "files": []}
    for path in sorted(cards_dir.glob("[0-9][0-9][0-9]_*.html")):
        original = path.read_text(encoding="utf-8")
        text = ensure_fingerprint_css(original)
        entry = re.search(r'<body data-sample="([^"]+)"', text).group(1)
        features = {f["uid"]: f for f in samples[entry]["features"]}
        row_count = 0

        def embed(match):
            nonlocal row_count
            row = match.group(0)
            uid = re.search(r'data-fk="([^"]+)"', row).group(1)
            feature = features[uid]
            cells = list(CELL_RE.finditer(row))
            if len(cells) != 8:
                raise ValueError(f"{path.name} {uid}: expected 8 cells")
            content = cells[6].group(1)
            content = re.sub(r'<details class="fingerprint-details".*?</details>', "", content, flags=re.S)
            new_cell = '<td data-field="geometry">' + content + details_html(feature) + "</td>"
            new_row = row[:cells[6].start()] + new_cell + row[cells[6].end():]
            if new_row != row:
                row_count += 1
            return new_row

        text = re.sub(r'<tr data-fk="[^"]+"[^>]*>.*?</tr>', embed, text, flags=re.S)
        if RUNTIME_RE.findall(original) != RUNTIME_RE.findall(text):
            raise ValueError(f"runtime data changed: {path.name}")
        report["cards"] += 1
        report["rows"] += row_count
        if text != original:
            report["changed"] += 1
            report["bytes_added"] += len(text.encode("utf-8")) - len(original.encode("utf-8"))
            report["files"].append({"file": path.name, "after_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()})
            if args.apply:
                path.write_text(text, encoding="utf-8", newline="")
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "files"}, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
